"""Backend tests for ESP32 ingestion, idempotency, live readings and the
failed-login hardware alert pipeline.

Run in a subprocess against a temporary SQLite database, using the same raw
ASGI harness as tests/test_api_authentication.py. All data is synthetic.
These are SIMULATED device tests: no physical ESP32 is involved.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
import asyncio
import base64
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import time
import pyotp

from api.auth import hash_password
from api.totp import encrypt_totp_secret
from config.database import Base, SessionLocal, engine
from models.healthcare import (
    BlockchainTransaction, HardwareAlert, HealthcareWorker, IoMTDevice, Patient,
    SecurityEvent, SensorReading,
)

ADMIN_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    db.add_all([
        HealthcareWorker(
            actor_id="HW_ADMIN", username="hw-admin", role="ADMIN",
            password_hash=hash_password("correct-admin-password"),
            authorized=True, totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret("HW_ADMIN", ADMIN_SECRET),
        ),
        HealthcareWorker(
            actor_id="HW_NURSE", username="hw-nurse", role="CLINICIAN",
            password_hash=hash_password("correct-nurse-password"),
            authorized=True, totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret("HW_NURSE", ADMIN_SECRET),
        ),
        IoMTDevice(device_id="ESP32_TEST", device_type="ESP32", authorized=True),
        IoMTDevice(device_id="ESP32_OFF", device_type="ESP32", authorized=False),
        Patient(patient_id="HW_PATIENT"),
    ])
    db.commit()

Path("aes.key").write_bytes(base64.b64encode(b"0123456789abcdef0123456789abcdef"))

from api.main import app, blockchain

counter = 0

def request(method, path, body=None, headers=None, query=None):
    global counter
    counter += 1
    payload = b"" if body is None else json.dumps(body).encode()
    hdrs = [(b"host", b"testserver")]
    if body is not None:
        hdrs += [(b"content-type", b"application/json"),
                 (b"content-length", str(len(payload)).encode())]
    for k, v in (headers or {}).items():
        hdrs.append((k.lower().encode(), v.encode()))
    messages, sent = [], False
    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}
    async def send(m):
        messages.append(m)
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": path,
        "raw_path": path.encode(),
        "query_string": urlencode(query or {}).encode(),
        "root_path": "", "headers": hdrs, "server": ("testserver", 80),
        "client": (f"198.51.100.{(counter % 250) + 1}", 12345),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in messages if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], (json.loads(raw) if raw else None)

def expect(label, got, want):
    assert got == want, f"{label}: expected {want!r}, got {got!r}"

def totp_code(offset):
    # The server accepts counters now-1..now+1 and rejects any counter that
    # is not strictly greater than the last one used (replay protection), so
    # successive logins use increasing offsets.
    return pyotp.TOTP(ADMIN_SECRET).generate_otp(int(time.time() // 30) + offset)

def login_admin(offset=-1):
    status, body = request("POST", "/auth/login",
        {"username": "hw-admin", "password": "correct-admin-password"})
    expect("admin login", status, 200)
    code = totp_code(offset)
    status, body = request("POST", "/auth/totp/verify",
        {"challenge_token": body["challenge_token"], "code": code})
    expect("admin totp", status, 200)
    return {"Authorization": "Bearer " + body["access_token"]}

DEV = {"X-Device-ID": "ESP32_TEST", "X-Device-Token": "esp32-test-token-0123456789-abcdefghij"}
OFF = {"X-Device-ID": "ESP32_OFF", "X-Device-Token": "esp32-off-token-0123456789-abcdefghijk"}
READING = {"patient_id": "HW_PATIENT", "device_id": "ESP32_TEST",
           "actor_id": "HW_NURSE", "temperature": 36.6, "heart_rate": 72}

# ---------------- liveness ----------------
status, body = request("GET", "/health")
expect("health is public", (status, body), (200, {"status": "ok"}))

# ---------------- ingestion, validation, idempotency ----------------
status, _ = request("POST", "/sensor-readings", READING)
expect("no device credentials", status, 401)

rid = "esp32-test-000001"
status, first = request("POST", "/sensor-readings", {**READING, "client_reading_id": rid}, DEV)
expect("first reading", (status, first["status"]), (200, "accepted"))
blocks_after_first = len(blockchain.chain)

status, retry = request("POST", "/sensor-readings", {**READING, "client_reading_id": rid}, DEV)
expect("retry accepted", (status, retry["status"], retry.get("duplicate")), (200, "accepted", True))
expect("retry same reading id", retry["reading_id"], first["reading_id"])
expect("retry same tx", retry["blockchain_transaction_id"], first["blockchain_transaction_id"])
expect("no new block on retry", len(blockchain.chain), blocks_after_first)
with SessionLocal() as db:
    expect("one row for retried id", db.query(SensorReading).filter_by(client_reading_id=rid).count(), 1)
    row = db.query(SensorReading).filter_by(client_reading_id=rid).one()
    assert row.temperature is None and row.heart_rate is None, "plaintext must be NULL"
    assert row.encrypted_temperature and row.encrypted_heart_rate, "ciphertext missing"
    assert "36.6" not in row.encrypted_temperature

with SessionLocal() as db:
    tx = db.query(BlockchainTransaction).filter_by(transaction_id=first["blockchain_transaction_id"]).one()
    expect("sensor tx type", tx.transaction_type, "SENSOR_READING")
    expect("sensor tx hash stored", len(tx.transaction_hash) > 10, True)

# a different id from the same device is a new record
status, second = request("POST", "/sensor-readings",
    {**READING, "client_reading_id": "esp32-test-000002", "heart_rate": None}, DEV)
expect("second reading", second["status"], "accepted")
assert second["reading_id"] != first["reading_id"]
expect("blocks grew by one", len(blockchain.chain), blocks_after_first + 1)

# readings without an id still work (legacy clients)
status, legacy = request("POST", "/sensor-readings", READING, DEV)
expect("legacy no-id reading", legacy["status"], "accepted")

# validation
status, _ = request("POST", "/sensor-readings", {**READING, "heart_rate": 500}, DEV)
expect("heart rate too high", status, 422)
status, _ = request("POST", "/sensor-readings", {**READING, "heart_rate": 5}, DEV)
expect("heart rate too low", status, 422)
status, _ = request("POST", "/sensor-readings", {**READING, "spo2": 98}, DEV)
expect("spo2 field rejected", status, 422)
status, _ = request("POST", "/sensor-readings", {**READING, "client_reading_id": "bad id!"}, DEV)
expect("bad client id", status, 422)
status, body = request("POST", "/sensor-readings", {**READING, "temperature": 60.0}, DEV)
expect("temperature out of range", (status, body["status"]), (200, "rejected"))
status, body = request("POST", "/sensor-readings", {**READING, "patient_id": "NOPE"}, DEV)
expect("unknown patient", body["status"], "rejected")
status, _ = request("POST", "/sensor-readings", {**READING, "device_id": "ESP32_OFF"}, OFF)
expect("disabled device", status, 403)
status, _ = request("POST", "/sensor-readings", READING,
    {"X-Device-ID": "ESP32_TEST", "X-Device-Token": "wrong-token-0123456789-abcdefghijklmn"})
expect("wrong token", status, 401)

# ---------------- latest readings ----------------
admin = login_admin()
status, _ = request("GET", "/sensor-readings/latest")
expect("latest requires auth", status, 401)
status, _ = request("GET", "/sensor-readings/latest", headers=DEV)
expect("device creds cannot read latest", status, 401)

status, latest = request("GET", "/sensor-readings/latest", headers=admin,
                         query={"patient_id": "HW_PATIENT"})
expect("latest ok", (status, latest["status"]), (200, "ok"))
expect("latest unit/temp", (latest["temperature"]["value"], latest["temperature"]["unit"]), (36.6, "C"))
expect("latest bpm", (latest["heart_rate"]["value"], latest["heart_rate"]["unit"]), (72, "BPM"))
assert latest["temperature"]["recorded_at"]

status, none = request("GET", "/sensor-readings/latest", headers=admin,
                       query={"patient_id": "UNKNOWN"})
expect("no data", (status, none["status"], none["temperature"]), (200, "no_data", None))

# recorded_at is authenticated metadata of the ciphertext, so staleness is
# simulated by shrinking the server's stale threshold, not by editing rows.
import api.main as api_main
api_main.LIVE_STALE_AFTER_SECONDS = -1
status, stale = request("GET", "/sensor-readings/latest", headers=admin)
expect("stale status code", status, 200)
expect("stale", stale["status"], "stale")
api_main.LIVE_STALE_AFTER_SECONDS = 30

with SessionLocal() as db:
    victim = db.query(SensorReading).order_by(SensorReading.id.desc()).first()
    saved = victim.encrypted_temperature
    victim.encrypted_temperature = saved[:-6] + "AAAAAA" if len(saved) > 8 else "garbage"
    db.commit()
status, bad = request("GET", "/sensor-readings/latest", headers=admin)
expect("tampered ciphertext http", status, 200)
expect("tampered ciphertext not displayed",
       (bad["status"], bad["temperature"], bad["heart_rate"]), ("integrity_error", None, None))
with SessionLocal() as db:
    victim = db.query(SensorReading).order_by(SensorReading.id.desc()).first()
    victim.encrypted_temperature = saved
    db.commit()

# ---------------- blockchain status reflects real verification ----------------
status, chain = request("GET", "/blockchain/status", headers=admin)
expect("chain status", (status, chain["chain_valid"]), (200, True))
status, verify = request("POST", "/blockchain/verify", headers=admin)
expect("chain verify", (status, verify["valid"]), (200, True))

# ---------------- security events and hardware alerts ----------------
def poll(after=0, headers=DEV):
    return request("GET", "/device/alerts", headers=headers, query={"after_id": after})

def kinds(body):
    return [a["kind"] for a in body["alerts"]]

status, _ = request("GET", "/device/alerts")
expect("alerts need creds", status, 401)
status, _ = request("GET", "/device/alerts", headers=admin)
expect("worker bearer cannot poll device alerts", status, 401)
status, _ = poll(headers=OFF)
expect("disabled device cannot poll", status, 403)
status, _ = poll(headers={"X-Device-ID": "ESP32_TEST", "X-Device-Token": "x" * 40})
expect("wrong token cannot poll", status, 401)

# Everything recorded so far (login success, rejected device credentials) must
# expire (TTL is 5 s in this test) and never be delivered late.
time.sleep(5.5)
status, expired = poll(0)
expect("expired events are not delivered", (status, expired["alerts"]), (200, []))
cursor = expired["latest_id"]
assert cursor > 0, "earlier events must have been recorded"
with SessionLocal() as db:
    kinds_seen = {a.kind for a in db.query(HardwareAlert).all()}
assert "LOGIN_SUCCESS" in kinds_seen and "DEVICE_AUTH_FAILURE" in kinds_seen, kinds_seen

# wrong password for a real user -> red alarm
status, body = request("POST", "/auth/login", {"username": "hw-admin", "password": "WRONG-password-123"})
expect("wrong password", (status, body["detail"]), (401, "Invalid username or password."))
status, polled = poll(cursor)
expect("password alert delivered", (status, kinds(polled)), (200, ["LOGIN_PASSWORD_FAILURE"]))
alert = polled["alerts"][0]
expect("red led", alert["led"], "red")
assert 0 < alert["led_ms"] <= 10000
assert 1 <= alert["buzzer"]["beeps"] <= 5
alarm_buzz_ms = alert["buzzer"]["on_ms"]
assert alarm_buzz_ms >= 2000, "security alarm must be a prolonged buzz"
assert alert["ttl_ms"] > 0 and alert["age_ms"] >= 0
dumped = json.dumps(polled)
for secret in ("hw-admin", "WRONG-password-123", "correct-admin-password"):
    assert secret not in dumped, "alert leaked " + secret
cursor = polled["latest_id"]

# the failed login is ALSO a security event, anchored on the blockchain
with SessionLocal() as db:
    event = db.query(SecurityEvent).filter_by(event_type="FAILED_LOGIN").one()
    expect("failed login event actor", (event.actor_id, event.device_id, event.status), ("HW_ADMIN", "DASHBOARD", "FAILED"))
    assert event.blockchain_transaction_id, "failed login must be anchored on the blockchain"
    tx = db.query(BlockchainTransaction).filter_by(transaction_id=event.blockchain_transaction_id).one()
    expect("incident tx type", tx.transaction_type, "SECURITY_INCIDENT")
status, chain_after = request("GET", "/blockchain/status", headers=admin)
expect("chain still valid after incident", chain_after["chain_valid"], True)
status, txs = request("GET", "/blockchain/transactions", headers=admin)
assert "SECURITY_INCIDENT" in json.dumps(txs)
status, evts = request("GET", "/security-events", headers=admin)
expect("security events page data", status, 200)
assert any(e["event_type"] == "FAILED_LOGIN" for e in evts), evts
dumped_events = json.dumps(evts)
for secret in ("WRONG-password-123", "hw-admin"):
    assert secret not in dumped_events, "security event leaked " + secret

status, again = poll(cursor)
expect("no replay after cursor", again["alerts"], [])

# unknown user: identical response; inside the cooldown -> recorded but not delivered
status, unk = request("POST", "/auth/login", {"username": "no-such-user", "password": "WRONG-password-123"})
expect("unknown user same response", (status, unk["detail"]), (401, "Invalid username or password."))
for _ in range(3):
    request("POST", "/auth/login", {"username": "no-such-user", "password": "WRONG-password-123"})
status, quiet = poll(cursor)
expect("cooldown suppresses delivery", quiet["alerts"], [])
with SessionLocal() as db:
    expect("every failure is recorded", db.query(HardwareAlert).filter_by(kind="LOGIN_PASSWORD_FAILURE").count(), 5)
    expect("suppressed rows marked", db.query(HardwareAlert).filter_by(kind="LOGIN_PASSWORD_FAILURE", suppressed=True).count(), 4)
cursor = quiet["latest_id"]
with SessionLocal() as db:
    expect("all 5 failures are security events", db.query(SecurityEvent).filter_by(event_type="FAILED_LOGIN").count(), 5)
    expect("only the alarmed one is anchored", db.query(SecurityEvent).filter(
        SecurityEvent.event_type == "FAILED_LOGIN", SecurityEvent.blockchain_transaction_id.isnot(None)).count(), 1)

# after the cooldown a new failure alarms again
time.sleep(6.3)
request("POST", "/auth/login", {"username": "hw-admin", "password": "WRONG-password-123"})
status, polled2 = poll(cursor)
expect("alarm after cooldown", kinds(polled2), ["LOGIN_PASSWORD_FAILURE"])
cursor = polled2["latest_id"]

# TOTP failure is a distinct kind
status, body = request("POST", "/auth/login", {"username": "hw-admin", "password": "correct-admin-password"})
expect("password ok -> challenge", status, 200)
valid_now = {totp_code(o) for o in (-2, -1, 0, 1, 2)}
bad = next(c for c in ("000000", "111111", "222222") if c not in valid_now)
status, body2 = request("POST", "/auth/totp/verify", {"challenge_token": body["challenge_token"], "code": bad})
expect("bad totp", (status, body2["detail"]), (401, "Invalid authentication code."))
status, polled3 = poll(cursor)
expect("totp alert kind", kinds(polled3), ["LOGIN_TOTP_FAILURE"])
with SessionLocal() as db:
    expect("totp failure recorded", db.query(SecurityEvent).filter_by(event_type="FAILED_2FA", actor_id="HW_ADMIN").count(), 1)
expect("totp alert is red", polled3["alerts"][0]["led"], "red")
cursor = polled3["latest_id"]

# correct login -> green LED, no buzzer, and no failure alarm
login_admin(offset=0)
status, polled4 = poll(cursor)
expect("success event only", kinds(polled4), ["LOGIN_SUCCESS"])
with SessionLocal() as db:
    assert db.query(SecurityEvent).filter_by(event_type="LOGIN_SUCCESS", actor_id="HW_ADMIN").count() >= 1
ok_alert = polled4["alerts"][0]
expect("green led", ok_alert["led"], "green")
expect("success beeps once", ok_alert["buzzer"]["beeps"], 1)
assert ok_alert["buzzer"]["on_ms"] <= 500 and ok_alert["buzzer"]["on_ms"] < alarm_buzz_ms, "success beep must be short, alarm prolonged"
assert ok_alert["led_ms"] > 0
cursor = polled4["latest_id"]

# lockout (rate limit) is recorded as a breach
statuses = []
for _ in range(14):
    st, _b = request("POST", "/auth/login", {"username": "lock-me-out", "password": "WRONG-password-123"})
    statuses.append(st)
    if st == 429:
        break
assert 429 in statuses, statuses
with SessionLocal() as db:
    assert db.query(HardwareAlert).filter_by(kind="LOGIN_RATE_LIMITED").count() >= 1

# a device presenting bad credentials raises the alarm too
status, _ = request("POST", "/sensor-readings", READING,
    {"X-Device-ID": "ESP32_TEST", "X-Device-Token": "wrong-token-0123456789-abcdefghijklmn"})
expect("bad device token", status, 401)
status, polled5 = poll(cursor)
assert "DEVICE_AUTH_FAILURE" in kinds(polled5), kinds(polled5)
with SessionLocal() as db:
    assert db.query(SecurityEvent).filter_by(event_type="UNAUTHORIZED_DEVICE", device_id="ESP32_TEST").count() >= 1
    assert db.query(SecurityEvent).filter_by(event_type="LOGIN_LOCKOUT").count() >= 1

# ---------------- audit trail ----------------
status, audit = request("GET", "/hardware-alerts", headers=admin, query={"limit": 200})
expect("audit list", status, 200)
seen = {a["kind"] for a in audit}
for needed in ("LOGIN_PASSWORD_FAILURE", "LOGIN_TOTP_FAILURE", "LOGIN_SUCCESS",
               "LOGIN_RATE_LIMITED", "DEVICE_AUTH_FAILURE"):
    assert needed in seen, (needed, seen)
dumped = json.dumps(audit)
for secret in ("hw-admin", "lock-me-out", "WRONG-password-123", "198.51.100", "wrong-token"):
    assert secret not in dumped, "audit leaked " + secret
assert all(a["delivered_to"] in (None, "ESP32_TEST") for a in audit)
status, _ = request("GET", "/hardware-alerts", headers=DEV)
expect("device cannot read audit", status, 401)
status, _ = request("GET", "/hardware-alerts/verify")
expect("verify needs auth", status, 401)

# tamper-evident hash chain
status, chain_ok = request("GET", "/hardware-alerts/verify", headers=admin)
expect("audit chain valid", (status, chain_ok["valid"]), (200, True))
assert chain_ok["checked"] >= 10, chain_ok
with SessionLocal() as db:
    victim = db.query(HardwareAlert).filter_by(kind="LOGIN_PASSWORD_FAILURE").first()
    victim_id, original = victim.id, victim.reason_category
    victim.reason_category = "EDITED"
    db.commit()
status, chain_bad = request("GET", "/hardware-alerts/verify", headers=admin)
expect("tampered audit row detected", (chain_bad["valid"], chain_bad["first_invalid_id"]), (False, victim_id))
with SessionLocal() as db:
    row = db.get(HardwareAlert, victim_id)
    row.reason_category = original
    db.commit()
status, chain_again = request("GET", "/hardware-alerts/verify", headers=admin)
expect("audit chain valid after restore", chain_again["valid"], True)

# deleting a middle row is detected as well
with SessionLocal() as db:
    row = db.query(HardwareAlert).filter_by(kind="LOGIN_TOTP_FAILURE").first()
    saved = (row.id, row.kind, row.reason_category, row.created_at, row.expires_at,
             row.suppressed, row.prev_hash, row.entry_hash)
    db.delete(row)
    db.commit()
status, chain_gap = request("GET", "/hardware-alerts/verify", headers=admin)
expect("deleted audit row detected", chain_gap["valid"], False)

# the whole ledger (sensor + incident blocks) still verifies
status, final_chain = request("POST", "/blockchain/verify", headers=admin)
expect("final chain verify", (status, final_chain["valid"]), (200, True))

# disabling alerts through policy
os.environ["HARDWARE_ALERTS_ENABLED"] = "false"
with SessionLocal() as db:
    n = db.query(HardwareAlert).count()
request("POST", "/auth/login", {"username": "hw-admin", "password": "WRONG-password-123"})
with SessionLocal() as db:
    expect("policy disabled -> no row", db.query(HardwareAlert).count(), n)

print("PASS: hardware integration backend")
"""


class HardwareIntegrationTests(unittest.TestCase):
    def test_backend_hardware_pipeline(self):
        with tempfile.TemporaryDirectory(prefix="healthcare-hw-test-") as tmp:
            tmp_path = Path(tmp)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{tmp_path / 'hw.sqlite'}",
                    "IDENTITY_KEY_DIR": str(tmp_path / "identity_keys"),
                    "JWT_SECRET": "test-only-jwt-secret-value-0123456789",
                    "TOTP_ENCRYPTION_KEY_ID": "test-v1",
                    "TOTP_ENCRYPTION_KEYS": (
                        '{"test-v1":"MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}'
                    ),
                    "IOMT_DEVICE_CREDENTIALS": (
                        '{"ESP32_TEST":{"token":"esp32-test-token-0123456789-abcdefghij",'
                        '"actor_id":"HW_NURSE"},'
                        '"ESP32_OFF":{"token":"esp32-off-token-0123456789-abcdefghijk",'
                        '"actor_id":"HW_NURSE"}}'
                    ),
                    "HARDWARE_ALERTS_ENABLED": "true",
                    "HARDWARE_ALERT_COOLDOWN_SECONDS": "6",
                    "HARDWARE_ALERT_TTL_SECONDS": "5",
                    "PYTHONPATH": str(PROJECT_ROOT),
                }
            )
            result = subprocess.run(
                [sys.executable, "-c", SCRIPT],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(
            result.returncode,
            0,
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("PASS:", result.stdout)


if __name__ == "__main__":
    unittest.main()
