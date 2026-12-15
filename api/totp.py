import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import pyotp
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import case, delete
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from config.database import SessionLocal
from models.healthcare import AuthenticationRateLimit


RATE_LIMIT_WINDOW = timedelta(minutes=15)
RATE_LIMIT_MAX_ATTEMPTS = 10
TOTP_ATTEMPT_MAX = 5
TOTP_ISSUER = "Healthcare IoMT Security"
_KEY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_TOTP_CODE_PATTERN = re.compile(r"^[0-9]{6}$")


class TotpConfigurationError(Exception):
    pass


def _configured_keys() -> tuple[str, dict[str, bytes]]:
    active_key_id = os.environ.get("TOTP_ENCRYPTION_KEY_ID", "")
    raw_keys = os.environ.get("TOTP_ENCRYPTION_KEYS", "")
    if not _KEY_ID_PATTERN.fullmatch(active_key_id) or not raw_keys:
        raise TotpConfigurationError(
            "TOTP encryption keys are not configured."
        )

    try:
        encoded_keys = json.loads(raw_keys)
    except json.JSONDecodeError as exc:
        raise TotpConfigurationError(
            "TOTP encryption keys are not configured correctly."
        ) from exc

    if not isinstance(encoded_keys, dict) or active_key_id not in encoded_keys:
        raise TotpConfigurationError(
            "The active TOTP encryption key is unavailable."
        )

    keys: dict[str, bytes] = {}
    for key_id, encoded_key in encoded_keys.items():
        if (
            not isinstance(key_id, str)
            or not _KEY_ID_PATTERN.fullmatch(key_id)
            or not isinstance(encoded_key, str)
        ):
            raise TotpConfigurationError(
                "TOTP encryption keys are not configured correctly."
            )
        try:
            key = base64.b64decode(encoded_key, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise TotpConfigurationError(
                "TOTP encryption keys are not configured correctly."
            ) from exc
        if len(key) != 32:
            raise TotpConfigurationError(
                "TOTP encryption keys must be 256-bit keys."
            )
        keys[key_id] = key
    return active_key_id, keys


def encrypt_totp_secret(actor_id: str, secret: str) -> str:
    try:
        pyotp.TOTP(secret, digits=6, interval=30).byte_secret()
    except (TypeError, ValueError) as exc:
        raise TotpConfigurationError("The TOTP secret is invalid.") from exc
    key_id, keys = _configured_keys()
    nonce = secrets.token_bytes(12)
    aad = f"healthcare-iomt:totp:v1:{actor_id}".encode("utf-8")
    ciphertext = AESGCM(keys[key_id]).encrypt(
        nonce,
        secret.encode("ascii"),
        aad,
    )
    return json.dumps(
        {
            "version": 1,
            "algorithm": "AES-256-GCM",
            "key_id": key_id,
            "nonce": base64.b64encode(nonce).decode("ascii"),
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        },
        separators=(",", ":"),
        sort_keys=True,
    )


def decrypt_totp_secret(actor_id: str, envelope: str) -> str:
    _, keys = _configured_keys()
    try:
        value = json.loads(envelope)
        if (
            not isinstance(value, dict)
            or value.get("version") != 1
            or value.get("algorithm") != "AES-256-GCM"
            or not isinstance(value.get("key_id"), str)
            or value["key_id"] not in keys
            or not isinstance(value.get("nonce"), str)
            or not isinstance(value.get("ciphertext"), str)
        ):
            raise ValueError("Invalid TOTP envelope.")
        nonce = base64.b64decode(value["nonce"], validate=True)
        ciphertext = base64.b64decode(value["ciphertext"], validate=True)
        if len(nonce) != 12:
            raise ValueError("Invalid TOTP nonce.")
        aad = f"healthcare-iomt:totp:v1:{actor_id}".encode("utf-8")
        plaintext = AESGCM(keys[value["key_id"]]).decrypt(
            nonce,
            ciphertext,
            aad,
        )
        secret = plaintext.decode("ascii")
        pyotp.TOTP(secret, digits=6, interval=30).byte_secret()
        return secret
    except TotpConfigurationError:
        raise
    except (
        InvalidTag,
        binascii.Error,
        UnicodeDecodeError,
        ValueError,
        TypeError,
    ) as exc:
        raise TotpConfigurationError(
            "The stored TOTP secret could not be authenticated."
        ) from exc


def generate_totp_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, account_name: str) -> str:
    return pyotp.TOTP(secret, digits=6, interval=30).provisioning_uri(
        name=account_name,
        issuer_name=TOTP_ISSUER,
    )


def matching_totp_counter(
    secret: str,
    code: str,
    now: datetime | None = None,
) -> int | None:
    if not _TOTP_CODE_PATTERN.fullmatch(code):
        return None

    current_time = now or datetime.now(timezone.utc)
    timestamp = current_time.timestamp()
    current_counter = int(timestamp // 30)
    totp = pyotp.TOTP(secret, digits=6, interval=30)
    for counter in range(max(0, current_counter - 1), current_counter + 2):
        if hmac.compare_digest(totp.generate_otp(counter), code):
            return counter
    return None


def _rate_limit_key(action: str, kind: str, value: str) -> str:
    secret = os.environ.get("JWT_SECRET")
    if secret is None or len(secret.encode("utf-8")) < 32:
        raise TotpConfigurationError(
            "Authentication signing is not configured."
        )
    message = f"{action}:{kind}:{value.casefold()}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def consume_auth_attempt(identity: str, remote_addr: str, action: str) -> bool:
    now = datetime.now(timezone.utc)
    cutoff = now - RATE_LIMIT_WINDOW
    keys = (
        _rate_limit_key(action, "identity", identity),
        _rate_limit_key(action, "address", remote_addr),
    )
    table = AuthenticationRateLimit.__table__
    db = SessionLocal()
    try:
        dialect_name = db.get_bind().dialect.name
        if dialect_name == "sqlite":
            insert_statement = sqlite_insert(table)
        elif dialect_name == "postgresql":
            insert_statement = postgresql_insert(table)
        else:
            raise TotpConfigurationError(
                "Authentication rate limiting is unsupported for this database."
            )

        db.execute(
            delete(table).where(table.c.window_started_at <= cutoff)
        )
        for rate_key in keys:
            statement = insert_statement.values(
                rate_key=rate_key,
                window_started_at=now,
                attempt_count=1,
            )
            statement = statement.on_conflict_do_update(
                index_elements=[table.c.rate_key],
                set_={
                    "window_started_at": case(
                        (table.c.window_started_at <= cutoff, now),
                        else_=table.c.window_started_at,
                    ),
                    "attempt_count": case(
                        (table.c.window_started_at <= cutoff, 1),
                        else_=table.c.attempt_count + 1,
                    ),
                },
            ).returning(table.c.attempt_count)
            attempt_count = db.execute(statement).scalar_one()
            if attempt_count > RATE_LIMIT_MAX_ATTEMPTS:
                db.commit()
                return False
        db.commit()
        return True
    except SQLAlchemyError:
        db.rollback()
        raise
    finally:
        db.close()
