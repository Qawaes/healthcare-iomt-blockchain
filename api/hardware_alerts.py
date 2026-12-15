"""Security-event audit trail and hardware (LED + buzzer) alert queue.

* Every security event is recorded as a row in ``hardware_alerts``. Rows are
  hash-chained (each row's hash covers the previous row's hash), so editing
  or deleting a row is detected by ``verify_audit_chain``.
* Failures (kinds in ``ALARM_KINDS``) raise the red LED + buzzer on the ESP32;
  a successful login (``LOGIN_SUCCESS``) lights the green LED only.
* Rows hold only a kind, reason category and timing: never usernames,
  passwords, TOTP codes, tokens or client addresses.
* ``emit_hardware_alert`` never raises into authentication code.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from models.healthcare import HardwareAlert

logger = logging.getLogger("iomt.hardware_alerts")

KIND_PASSWORD_FAILURE = "LOGIN_PASSWORD_FAILURE"
KIND_TOTP_FAILURE = "LOGIN_TOTP_FAILURE"
KIND_RATE_LIMITED = "LOGIN_RATE_LIMITED"
KIND_DEVICE_AUTH_FAILURE = "DEVICE_AUTH_FAILURE"
KIND_LOGIN_SUCCESS = "LOGIN_SUCCESS"

ALARM_KINDS = frozenset(
    {
        KIND_PASSWORD_FAILURE,
        KIND_TOTP_FAILURE,
        KIND_RATE_LIMITED,
        KIND_DEVICE_AUTH_FAILURE,
    }
)
VALID_KINDS = ALARM_KINDS | {KIND_LOGIN_SUCCESS}

REASON = {
    KIND_PASSWORD_FAILURE: "PASSWORD_INCORRECT",
    KIND_TOTP_FAILURE: "TOTP_INCORRECT",
    KIND_RATE_LIMITED: "TOO_MANY_ATTEMPTS",
    KIND_DEVICE_AUTH_FAILURE: "DEVICE_CREDENTIALS_REJECTED",
    KIND_LOGIN_SUCCESS: "LOGIN_OK",
}

# Hard ceilings, independent of environment configuration. The firmware
# enforces its own caps as well so a lost message cannot leave an output on.
MAX_LED_MS = 10_000
MAX_BEEPS = 5
MAX_BEEP_MS = 5_000
MAX_DELIVERED_PER_POLL = 5
# Flood guard for the audit table itself: at most this many rows per kind per
# minute (the login rate limiter already bounds the legitimate cases).
MAX_AUDIT_ROWS_PER_KIND_PER_MINUTE = 60

GENESIS_HASH = "0" * 64
_chain_lock = threading.Lock()


def _int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def alerts_enabled() -> bool:
    return os.environ.get("HARDWARE_ALERTS_ENABLED", "true").lower() not in {
        "0", "false", "no", "off",
    }


def cooldown_seconds() -> int:
    return _int_env("HARDWARE_ALERT_COOLDOWN_SECONDS", 10, 1, 3600)


def ttl_seconds() -> int:
    return _int_env("HARDWARE_ALERT_TTL_SECONDS", 30, 5, 600)


def led_ms() -> int:
    return _int_env("HARDWARE_ALERT_LED_MS", 5000, 500, MAX_LED_MS)


def success_led_ms() -> int:
    return _int_env("HARDWARE_SUCCESS_LED_MS", 3000, 500, MAX_LED_MS)


def beep_pattern() -> dict[str, int]:
    """Security alarm: one prolonged buzz (default 3 s)."""
    return {
        "beeps": _int_env("HARDWARE_ALERT_BEEPS", 1, 1, MAX_BEEPS),
        "on_ms": _int_env("HARDWARE_ALERT_BEEP_ON_MS", 3000, 50, MAX_BEEP_MS),
        "off_ms": _int_env("HARDWARE_ALERT_BEEP_OFF_MS", 200, 50, MAX_BEEP_MS),
    }


def success_beep_pattern() -> dict[str, int]:
    """Correct login: one short confirmation beep (default 0.2 s)."""
    return {
        "beeps": 1,
        "on_ms": _int_env("HARDWARE_SUCCESS_BEEP_MS", 200, 50, 1000),
        "off_ms": 100,
    }


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def compute_entry_hash(
    prev_hash: str, row_id: int, kind: str, reason: str, created_at: datetime, suppressed: bool
) -> str:
    material = "|".join(
        [
            prev_hash,
            str(row_id),
            kind,
            reason,
            _utc(created_at).strftime("%Y-%m-%dT%H:%M:%S.%f"),
            "1" if suppressed else "0",
        ]
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _append(db, kind: str, reason: str, now: datetime, expires_at: datetime, suppressed: bool):
    """Insert one hash-chained audit row (caller holds ``_chain_lock``)."""
    last = db.query(HardwareAlert).order_by(HardwareAlert.id.desc()).first()
    prev_hash = (last.entry_hash if last is not None and last.entry_hash else GENESIS_HASH)
    row = HardwareAlert(
        kind=kind,
        reason_category=reason,
        created_at=now,
        expires_at=expires_at,
        suppressed=suppressed,
        prev_hash=prev_hash,
        entry_hash="",
    )
    db.add(row)
    db.flush()  # assigns row.id
    row.entry_hash = compute_entry_hash(prev_hash, row.id, kind, reason, now, suppressed)
    return row


# Optional callback registered by api.main: records the incident in the
# security_events table and anchors it on the blockchain. Signature:
#   sink(kind, outcome, actor_id, device_id)
_incident_sink = None


def set_incident_sink(sink) -> None:
    global _incident_sink
    _incident_sink = sink


def _record_audit_and_queue(session_factory, kind: str, now: datetime) -> str:
    """Hash-chained audit row + ESP32 delivery queue. Never raises."""
    if not alerts_enabled():
        return "disabled"
    reason = REASON[kind]
    db = session_factory()
    try:
        with _chain_lock:
            minute_ago = now - timedelta(seconds=60)
            recent_rows = (
                db.query(func.count(HardwareAlert.id))
                .filter(HardwareAlert.kind == kind, HardwareAlert.created_at > minute_ago)
                .scalar()
            )
            if recent_rows >= MAX_AUDIT_ROWS_PER_KIND_PER_MINUTE:
                return "dropped"

            window_start = now - timedelta(seconds=cooldown_seconds())
            recently_delivered = (
                db.query(func.count(HardwareAlert.id))
                .filter(
                    HardwareAlert.kind == kind,
                    HardwareAlert.suppressed.is_(False),
                    HardwareAlert.created_at > window_start,
                )
                .scalar()
            )
            if recently_delivered:
                # Still audited: every event is recorded, just not re-delivered.
                _append(db, kind, reason, now, now, True)
                db.commit()
                return "suppressed"

            _append(db, kind, reason, now, now + timedelta(seconds=ttl_seconds()), False)
            db.commit()
            return "queued"
    except Exception:  # noqa: BLE001
        try:
            db.rollback()
        except Exception:  # noqa: BLE001
            pass
        logger.warning("Could not record hardware alert (kind=%s).", kind)
        return "error"
    finally:
        try:
            db.close()
        except Exception:  # noqa: BLE001
            pass


def emit_hardware_alert(
    session_factory,
    kind: str,
    now: datetime | None = None,
    actor_id: str | None = None,
    device_id: str | None = None,
):
    """Record a security event. NEVER raises into authentication code.

    1. hash-chained audit row + ESP32 alarm queue (``hardware_alerts``);
    2. via the registered sink: a ``security_events`` row (shown on the
       Security Events page) and, for events that are not suppressed by the
       cooldown, a SECURITY_INCIDENT blockchain transaction.

    Returns ``"queued"``, ``"suppressed"``, ``"disabled"``, ``"dropped"`` or
    ``"error"``. Turning the hardware alarm off does not stop recording.
    """
    if kind not in VALID_KINDS:
        return "error"
    outcome = _record_audit_and_queue(session_factory, kind, now or datetime.now(timezone.utc))
    sink = _incident_sink
    if sink is not None and outcome != "dropped":
        try:
            sink(kind, outcome, actor_id, device_id)
        except Exception:  # noqa: BLE001
            logger.warning("Could not record security incident (kind=%s).", kind)
    return outcome


def verify_audit_chain(db) -> dict:
    """Walk the audit table in id order and verify every link and hash.

    Rows written before hash-chaining existed (empty ``entry_hash``) are
    counted as ``unchained`` and skipped until the first chained row.
    """
    rows = db.query(HardwareAlert).order_by(HardwareAlert.id.asc()).all()
    prev = GENESIS_HASH
    checked = 0
    unchained = 0
    for row in rows:
        if not row.entry_hash:
            unchained += 1
            continue
        expected = compute_entry_hash(
            row.prev_hash or "", row.id, row.kind, row.reason_category,
            row.created_at, bool(row.suppressed),
        )
        if row.prev_hash != prev or row.entry_hash != expected:
            return {"valid": False, "checked": checked, "unchained": unchained,
                    "first_invalid_id": row.id}
        prev = row.entry_hash
        checked += 1
    return {"valid": True, "checked": checked, "unchained": unchained,
            "first_invalid_id": None}


def pending_alerts_for_device(
    db, device_id: str, after_id: int, now: datetime | None = None
) -> dict:
    """Return unexpired, unsuppressed events with id > after_id.

    ``latest_id`` is the highest id of any row so a device cursor moves past
    suppressed/expired rows and can never be re-triggered by them.
    Marks first delivery for the audit trail (outside the hash).
    """
    now = now or datetime.now(timezone.utc)
    after_id = max(0, int(after_id))

    rows = (
        db.query(HardwareAlert)
        .filter(
            HardwareAlert.id > after_id,
            HardwareAlert.suppressed.is_(False),
            HardwareAlert.expires_at > now,
        )
        .order_by(HardwareAlert.id.asc())
        .limit(MAX_DELIVERED_PER_POLL)
        .all()
    )
    latest_id = db.query(func.max(HardwareAlert.id)).scalar() or 0

    pattern = beep_pattern()
    alerts = []
    for row in rows:
        created = _utc(row.created_at)
        expires = _utc(row.expires_at)
        success = row.kind == KIND_LOGIN_SUCCESS
        alerts.append(
            {
                "id": row.id,
                "kind": row.kind,
                "led": "green" if success else "red",
                "led_ms": success_led_ms() if success else led_ms(),
                "buzzer": dict(success_beep_pattern()) if success else dict(pattern),
                "age_ms": max(0, int((now - created).total_seconds() * 1000)),
                "ttl_ms": max(0, int((expires - now).total_seconds() * 1000)),
            }
        )
        if row.first_delivered_at is None:
            row.first_delivered_at = now
            row.first_delivered_to = device_id

    if rows:
        db.commit()
    return {"alerts": alerts, "latest_id": int(latest_id)}
