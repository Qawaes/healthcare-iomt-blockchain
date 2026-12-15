
import json
import os
import uuid
import binascii
import math
import logging
import re
import threading

from api.env_loader import load_env_file_if_present

load_env_file_if_present()  # before any module reads its settings

from datetime import datetime, timezone, timedelta
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from sqlalchemy import delete, func, or_, text, update
from sqlalchemy.exc import SQLAlchemyError
from fastapi.middleware.cors import CORSMiddleware
from cryptography.exceptions import InvalidTag

from blockchain.blockchain import Blockchain
from blockchain.identity import Identity
from blockchain.registry import NodeRegistry
from blockchain.consensus import Consensus
from blockchain.transaction import Transaction
from blockchain.encryption import AESGCMEncryption
from blockchain.key_manager import AESKeyManager
from blockchain.storage import BlockchainStorage
from blockchain.sensor_encryption import (
    SensorEncryptionAdapter,
    SensorEncryptionAdapterError,
    SensorReadingMetadata,
)
from blockchain.sensor_envelope import SensorEnvelopeError

from models.healthcare import Patient
from models.healthcare import HealthcareWorker
from models.healthcare import IoMTDevice
from models.healthcare import SensorReading
from models.healthcare import AuthenticationChallenge
from models.healthcare import HardwareAlert
from sqlalchemy.exc import IntegrityError

from config.database import SessionLocal
from models.healthcare import SecurityEvent as DBSecurityEvent
from models.healthcare import BlockchainTransaction as DBBlockchainTransaction
from api.auth import (
    ACCESS_TOKEN_LIFETIME,
    PRE_AUTH_TOKEN_LIFETIME,
    InvalidAccessToken,
    create_access_token,
    create_pre_auth_token,
    decode_pre_auth_token,
    hash_password,
    verify_password,
)
from api.dependencies import (
    AuthenticatedDevice,
    authenticate_request,
    get_current_device,
    get_current_worker,
    require_patient_record_access,
    require_roles,
)
from api.hardware_alerts import (
    KIND_DEVICE_AUTH_FAILURE,
    KIND_LOGIN_SUCCESS,
    KIND_PASSWORD_FAILURE,
    KIND_RATE_LIMITED,
    KIND_TOTP_FAILURE,
    REASON as ALERT_REASON,
    emit_hardware_alert,
    set_incident_sink,
    pending_alerts_for_device,
    verify_audit_chain,
)
from api.totp import (
    TOTP_ATTEMPT_MAX,
    TotpConfigurationError,
    consume_auth_attempt,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    matching_totp_counter,
    provisioning_uri,
)

# ========================================
# CREATE FASTAPI APPLICATION
# ========================================

def _cors_origins() -> list[str]:
    """Default to the local Vite origins; extend with DASHBOARD_ORIGINS.

    DASHBOARD_ORIGINS is a comma-separated list of exact origins, e.g.
    ``http://192.168.100.125:5173``. Wildcards are not accepted.
    """
    origins = ["http://localhost:5173", "http://127.0.0.1:5173"]
    for origin in os.environ.get("DASHBOARD_ORIGINS", "").split(","):
        origin = origin.strip().rstrip("/")
        if origin and origin != "*" and re.match(r"^https?://[^/\s]+$", origin):
            origins.append(origin)
    return origins


app = FastAPI(
    title="Healthcare IoMT Blockchain Security API",
    version="1.0.0",
    dependencies=[Depends(authenticate_request)],
)

# ========================================
# CORS CONFIGURATION
# ========================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ========================================
# CREATE BLOCKCHAIN SECURITY ENVIRONMENT
# ========================================

registry = NodeRegistry()

hospital = Identity(
    node_id="HCW001",
    role="HOSPITAL",
    authorized=True,
)

security_node = Identity(
    node_id="SECURITY001",
    role="SECURITY",
    authorized=True,
)

auditor = Identity(
    node_id="AUDITOR001",
    role="AUDITOR",
    authorized=True,
)


# ========================================
# REGISTER AUTHORIZED BLOCKCHAIN IDENTITIES
# ========================================

registry.register_node(hospital)
registry.register_node(security_node)
registry.register_node(auditor)


# ========================================
# CREATE CONSENSUS MECHANISM
# ========================================

consensus = Consensus(registry)


# ========================================
# CREATE BLOCKCHAIN
# ========================================

blockchain = Blockchain(
    registry=registry,
    consensus=consensus
)


# ========================================
# AES-GCM ENCRYPTION
# ========================================

# Require the existing AES-256 key before initializing either encryption path.

key_manager = AESKeyManager(
    key_file="aes.key"
)

encryption_key = key_manager.load_existing_key()
sensor_encryption = SensorEncryptionAdapter(encryption_key)

encryption = AESGCMEncryption(
    key=encryption_key
)


def get_or_register_identity(worker):
    identity = registry.get_node(worker.actor_id)

    if identity is None:
        identity = Identity(
            node_id=worker.actor_id,
            role=worker.role,
            authorized=worker.authorized,
        )
        registry.register_node(identity)

    return identity


# ========================================
# BLOCKCHAIN PERSISTENCE
# ========================================

chain_lock = threading.RLock()

blockchain_storage = BlockchainStorage(
    filepath="blockchain_data.json"
)


def restore_chain_snapshot(snapshot):
    """Restore the in-memory chain and its JSON snapshot after a failed request."""
    if snapshot is None:
        return

    blockchain.chain = snapshot

    try:
        blockchain_storage.save(blockchain)
    except Exception as storage_error:
        # Log the failure rather than hiding a possible persistence problem.
        print(f"ERROR: Could not restore blockchain storage: {storage_error}")


@app.on_event("startup")
def restore_blockchain_on_startup():
    """Register persisted workers, then restore and validate the saved chain."""
    db = SessionLocal()

    try:
        # Register workers before validating transaction signatures in saved blocks.
        workers = db.query(HealthcareWorker).all()
        for worker in workers:
            identity = get_or_register_identity(worker)
            identity.authorized = worker.authorized

        if blockchain_storage.exists():
            saved_blocks = blockchain_storage.load()

            if not blockchain.load_chain(saved_blocks):
                raise RuntimeError(
                    "Saved blockchain failed validation. "
                    "Startup stopped to avoid replacing it with a new chain."
                )

            print(
                f"Blockchain restored: {len(blockchain.chain)} blocks."
            )
        else:
            # This starts persistence from the current genesis block.
            # It cannot reconstruct older in-memory blocks from DB metadata.
            blockchain_storage.save(blockchain)
            print("No saved blockchain found; initialized storage with genesis block.")

    finally:
        db.close()

class SensorReadingDecryptionError(Exception):
    """Raised when persisted sensor data cannot be safely interpreted."""


def _read_stored_ciphertext(value):
    if value is None:
        return None

    try:
        encrypted = json.loads(value)
    except (json.JSONDecodeError, TypeError) as exc:
        raise SensorReadingDecryptionError from exc

    if not isinstance(encrypted, dict):
        raise SensorReadingDecryptionError

    fields = set(encrypted)
    if fields == {"version", "algorithm", "key_id", "nonce", "ciphertext"}:
        return "envelope", encrypted
    if fields == {
        "version", "algorithm", "key_id", "measurement", "nonce", "ciphertext"
    }:
        return "measurement", encrypted
    if fields == {"nonce", "ciphertext"}:
        return "legacy", encrypted
    raise SensorReadingDecryptionError


def _sensor_reading_metadata(reading):
    return SensorReadingMetadata(
        patient_id=reading.patient_id,
        device_id=reading.device_id,
        actor_id=reading.actor_id,
        recorded_at=reading.recorded_at,
        blockchain_transaction_id=reading.blockchain_transaction_id,
    )


def _decrypt_legacy_measurement(encrypted, field):
    try:
        payload = encryption.decrypt_json(encrypted)
        value = payload[field]
        if value is None:
            return None
        if field == "temperature":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError
            result = float(value)
            if not math.isfinite(result):
                raise ValueError
            return result
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError
        return value
    except (
        InvalidTag,
        KeyError,
        TypeError,
        ValueError,
        binascii.Error,
    ) as exc:
        raise SensorReadingDecryptionError from exc


def _decrypt_stored_measurement(encrypted, field, metadata):
    kind, envelope = encrypted
    if kind == "measurement":
        return sensor_encryption.decrypt_measurement(
            envelope,
            metadata,
            field=field,
        )
    if kind == "legacy":
        return _decrypt_legacy_measurement(envelope, field)
    raise SensorReadingDecryptionError


def read_sensor_measurements(reading):
    """Read new envelopes, legacy ciphertext, or plaintext-only legacy rows.

    Compatibility is per measurement: missing legacy ciphertext may use its
    existing plaintext column. Any present but unknown or invalid ciphertext
    fails the entire read and is never replaced with plaintext.
    """
    try:
        encrypted_temperature = _read_stored_ciphertext(
            reading.encrypted_temperature
        )
        encrypted_heart_rate = _read_stored_ciphertext(
            reading.encrypted_heart_rate
        )

        metadata = _sensor_reading_metadata(reading)
        if (
            encrypted_temperature is not None
            and encrypted_temperature[0] == "envelope"
        ):
            combined = sensor_encryption.decrypt(
                encrypted_temperature[1],
                metadata,
            )
            if encrypted_heart_rate is None:
                heart_rate = combined["heart_rate"]
            else:
                if encrypted_heart_rate[0] == "envelope":
                    raise SensorReadingDecryptionError
                heart_rate = _decrypt_stored_measurement(
                    encrypted_heart_rate,
                    "heart_rate",
                    metadata,
                )
                if heart_rate != combined["heart_rate"]:
                    raise SensorReadingDecryptionError
            return {
                "temperature": combined["temperature"],
                "heart_rate": heart_rate,
            }

        if (
            encrypted_heart_rate is not None
            and encrypted_heart_rate[0] == "envelope"
        ):
            raise SensorReadingDecryptionError

        temperature = (
            _decrypt_stored_measurement(
                encrypted_temperature,
                "temperature",
                metadata,
            )
            if encrypted_temperature is not None
            else (
                float(reading.temperature)
                if reading.temperature is not None
                else None
            )
        )
        heart_rate = (
            _decrypt_stored_measurement(
                encrypted_heart_rate,
                "heart_rate",
                metadata,
            )
            if encrypted_heart_rate is not None
            else reading.heart_rate
        )
        return {"temperature": temperature, "heart_rate": heart_rate}
    except (
        SensorEncryptionAdapterError,
        SensorEnvelopeError,
        SensorReadingDecryptionError,
        InvalidTag,
        KeyError,
        TypeError,
        ValueError,
        binascii.Error,
    ):
        raise HTTPException(
            status_code=500,
            detail="Sensor reading data could not be decrypted.",
        ) from None


def serialize_sensor_reading(reading, include_patient_id=True):
    measurements = read_sensor_measurements(reading)
    result = {
        "id": reading.id,
        "device_id": reading.device_id,
        "actor_id": reading.actor_id,
        "temperature": measurements["temperature"],
        "heart_rate": measurements["heart_rate"],
        "recorded_at": (
            reading.recorded_at.isoformat()
            if reading.recorded_at else None
        ),
        "blockchain_transaction_id": reading.blockchain_transaction_id,
    }
    if include_patient_id:
        result["patient_id"] = reading.patient_id
    return result


def as_utc_datetime(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


# ========================================
# SECURITY EVENT MODEL
# ========================================

class SecurityEvent(BaseModel):

    event_type: str
    status: str
    actor_id: str
    role: str
    device_id: str
    temperature: float

class PatientCreate(BaseModel):
    patient_id: str


class HealthcareWorkerCreate(BaseModel):
    actor_id: str = Field(min_length=1, max_length=100)
    username: str = Field(min_length=1, max_length=100)
    role: str = Field(min_length=1, max_length=50)
    password: SecretStr = Field(min_length=8, max_length=1024)

    model_config = ConfigDict(extra="forbid")


class DeviceCreate(BaseModel):
    device_id: str
    device_type: str = "ESP32"

    model_config = ConfigDict(extra="forbid")


class DeviceAuthorizationUpdate(BaseModel):
    authorized: bool


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: SecretStr = Field(min_length=8, max_length=1024)


class TotpVerificationRequest(BaseModel):
    challenge_token: str = Field(min_length=1, max_length=4096)
    code: str = Field(pattern=r"^[0-9]{6}$")

    model_config = ConfigDict(extra="forbid")


# Plausibility limits for temperature (deg C) and pulse (BPM).
def _number_env(name: str, default: float, cast=float):
    try:
        return cast(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


# Override with TEMPERATURE_MIN_C / TEMPERATURE_MAX_C / HEART_RATE_MIN_BPM /
# HEART_RATE_MAX_BPM. The minimum is deliberately low (20 C) so a sensor
# pointed at a room or a cool surface is still recorded during bring-up.
TEMPERATURE_MIN_C = _number_env("TEMPERATURE_MIN_C", 20.0)
TEMPERATURE_MAX_C = _number_env("TEMPERATURE_MAX_C", 45.0)
HEART_RATE_MIN_BPM = _number_env("HEART_RATE_MIN_BPM", 25, int)
HEART_RATE_MAX_BPM = _number_env("HEART_RATE_MAX_BPM", 250, int)

logger = logging.getLogger("iomt.api")


class SensorReadingCreate(BaseModel):
    patient_id: str
    device_id: str
    actor_id: str
    temperature: float
    heart_rate: int | None = None
    client_reading_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
    )

    model_config = ConfigDict(extra="forbid")

    @field_validator("temperature", mode="before")
    @classmethod
    def validate_temperature(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("temperature must be a finite number.")
        if not math.isfinite(value):
            raise ValueError("temperature must be a finite number.")
        return value

    @field_validator("heart_rate", mode="after")
    @classmethod
    def validate_heart_rate_range(cls, value):
        if value is not None and not (
            HEART_RATE_MIN_BPM <= value <= HEART_RATE_MAX_BPM
        ):
            raise ValueError(
                f"heart_rate must be between {HEART_RATE_MIN_BPM} and "
                f"{HEART_RATE_MAX_BPM} BPM."
            )
        return value

    @field_validator("heart_rate", mode="before")
    @classmethod
    def validate_heart_rate(cls, value):
        if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
            raise ValueError("heart_rate must be an integer or null.")
        return value


def _authentication_unavailable(exc: Exception | None = None) -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="Authentication is temporarily unavailable.",
    )


def _create_authentication_challenge(
    db,
    worker: HealthcareWorker,
    purpose: str,
) -> tuple[str, int]:
    challenge_id = str(uuid.uuid4())
    token = create_pre_auth_token(worker.actor_id, purpose, challenge_id)
    now = datetime.now(timezone.utc)
    retention_cutoff = now - timedelta(days=1)
    db.execute(
        delete(AuthenticationChallenge).where(
            or_(
                AuthenticationChallenge.expires_at < retention_cutoff,
                AuthenticationChallenge.consumed_at < retention_cutoff,
            )
        )
    )
    db.add(
        AuthenticationChallenge(
            challenge_id=challenge_id,
            actor_id=worker.actor_id,
            purpose=purpose,
            expires_at=now + PRE_AUTH_TOKEN_LIFETIME,
            attempt_count=0,
        )
    )
    db.commit()
    return token, int(PRE_AUTH_TOKEN_LIFETIME.total_seconds())


def _authentication_rate_limit(identity: str, request: Request, action: str) -> None:
    remote_addr = request.client.host if request.client else "unknown"
    try:
        allowed = consume_auth_attempt(identity, remote_addr, action)
    except (TotpConfigurationError, SQLAlchemyError) as exc:
        raise _authentication_unavailable(exc) from exc
    if not allowed:
        emit_hardware_alert(SessionLocal, KIND_RATE_LIMITED)
        raise HTTPException(
            status_code=429,
            detail="Too many authentication attempts. Try again later.",
            headers={"Retry-After": "900"},
        )


@app.post("/auth/login")
def login(credentials: LoginRequest, request: Request):
    _authentication_rate_limit(credentials.username, request, "login")
    db = SessionLocal()

    try:
        worker = (
            db.query(HealthcareWorker)
            .filter(HealthcareWorker.username == credentials.username)
            .first()
        )
        if (
            worker is None
            or worker.password_hash is None
            or not verify_password(
                credentials.password.get_secret_value(),
                worker.password_hash,
            )
        ):
            # Same response and same alert for unknown user and wrong
            # password: no account enumeration through the hardware channel.
            emit_hardware_alert(
                SessionLocal,
                KIND_PASSWORD_FAILURE,
                actor_id=worker.actor_id if worker is not None else None,
            )
            raise HTTPException(
                status_code=401,
                detail="Invalid username or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not worker.authorized:
            raise HTTPException(status_code=403, detail="Account is disabled.")

        if worker.totp_pending_secret_envelope:
            purpose = "enroll"
        elif worker.totp_enabled:
            if not worker.totp_secret_envelope:
                raise _authentication_unavailable()
            purpose = "totp"
        else:
            raise HTTPException(
                status_code=403,
                detail="Two-factor enrollment is required; contact an administrator.",
            )

        try:
            challenge_token, expires_in = _create_authentication_challenge(
                db,
                worker,
                purpose,
            )
        except (RuntimeError, SQLAlchemyError) as exc:
            raise HTTPException(
                status_code=503,
                detail="Authentication is temporarily unavailable.",
            ) from exc

        return {
            "challenge_token": challenge_token,
            "challenge_type": purpose,
            "token_type": "bearer",
            "expires_in": expires_in,
            "role": worker.role,
        }
    except SQLAlchemyError as exc:
        db.rollback()
        raise _authentication_unavailable(exc) from exc
    finally:
        db.close()


@app.post("/auth/totp/verify")
def verify_login_totp(
    verification: TotpVerificationRequest,
    request: Request,
):
    try:
        claims = decode_pre_auth_token(verification.challenge_token)
    except (InvalidAccessToken, RuntimeError) as exc:
        status_code = 503 if isinstance(exc, RuntimeError) else 401
        detail = (
            "Authentication is temporarily unavailable."
            if status_code == 503
            else "Invalid or expired authentication challenge."
        )
        raise HTTPException(
            status_code=status_code,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"} if status_code == 401 else None,
        ) from exc

    actor_id = claims["sub"]
    purpose = claims["purpose"]
    challenge_id = claims["jti"]
    _authentication_rate_limit(actor_id, request, "totp")

    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        challenge_attempt = db.execute(
            update(AuthenticationChallenge)
            .where(
                AuthenticationChallenge.challenge_id == challenge_id,
                AuthenticationChallenge.actor_id == actor_id,
                AuthenticationChallenge.purpose == purpose,
                AuthenticationChallenge.consumed_at.is_(None),
                AuthenticationChallenge.expires_at > now,
                AuthenticationChallenge.attempt_count < TOTP_ATTEMPT_MAX,
            )
            .values(
                attempt_count=AuthenticationChallenge.attempt_count + 1,
            )
            .returning(AuthenticationChallenge.challenge_id)
        ).scalar_one_or_none()
        if challenge_attempt is None:
            db.rollback()
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired authentication challenge.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        worker = (
            db.query(HealthcareWorker)
            .filter(HealthcareWorker.actor_id == actor_id)
            .first()
        )
        if worker is None:
            db.commit()
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired authentication challenge.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not worker.authorized:
            db.commit()
            raise HTTPException(status_code=403, detail="Account is disabled.")

        if purpose == "enroll":
            envelope = worker.totp_pending_secret_envelope
        else:
            envelope = (
                worker.totp_secret_envelope
                if worker.totp_enabled
                else None
            )
        if not envelope:
            db.commit()
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired authentication challenge.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            secret = decrypt_totp_secret(actor_id, envelope)
        except TotpConfigurationError as exc:
            db.rollback()
            raise _authentication_unavailable(exc) from exc

        counter = matching_totp_counter(secret, verification.code, now)
        if counter is None:
            db.commit()
            emit_hardware_alert(SessionLocal, KIND_TOTP_FAILURE, actor_id=actor_id)
            raise HTTPException(
                status_code=401,
                detail="Invalid authentication code.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if purpose == "enroll":
            updated_worker = db.execute(
                update(HealthcareWorker)
                .where(
                    HealthcareWorker.actor_id == actor_id,
                    HealthcareWorker.authorized.is_(True),
                    HealthcareWorker.totp_pending_secret_envelope == envelope,
                )
                .values(
                    totp_secret_envelope=envelope,
                    totp_pending_secret_envelope=None,
                    totp_enabled=True,
                    last_totp_counter=counter,
                )
            )
        else:
            updated_worker = db.execute(
                update(HealthcareWorker)
                .where(
                    HealthcareWorker.actor_id == actor_id,
                    HealthcareWorker.authorized.is_(True),
                    HealthcareWorker.totp_enabled.is_(True),
                    or_(
                        HealthcareWorker.last_totp_counter.is_(None),
                        HealthcareWorker.last_totp_counter < counter,
                    ),
                )
                .values(last_totp_counter=counter)
            )
        if updated_worker.rowcount != 1:
            db.commit()
            raise HTTPException(
                status_code=401,
                detail="Invalid or previously used authentication code.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        consumed = db.execute(
            update(AuthenticationChallenge)
            .where(
                AuthenticationChallenge.challenge_id == challenge_id,
                AuthenticationChallenge.actor_id == actor_id,
                AuthenticationChallenge.consumed_at.is_(None),
                AuthenticationChallenge.expires_at > now,
            )
            .values(consumed_at=now)
        )
        if consumed.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=401,
                detail="Invalid or expired authentication challenge.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            access_token = create_access_token(actor_id)
        except RuntimeError as exc:
            db.rollback()
            raise _authentication_unavailable(exc) from exc
        db.commit()
        # Fully authenticated (password + TOTP): green LED on the ESP32.
        emit_hardware_alert(SessionLocal, KIND_LOGIN_SUCCESS, actor_id=worker.actor_id)
        return {
            "access_token": access_token,
            "token_type": "bearer",
            "expires_in": int(ACCESS_TOKEN_LIFETIME.total_seconds()),
            "role": worker.role,
        }
    except SQLAlchemyError as exc:
        db.rollback()
        raise _authentication_unavailable(exc) from exc
    finally:
        db.close()


def _start_totp_enrollment(db, worker: HealthcareWorker) -> dict[str, object]:
    secret = generate_totp_secret()
    envelope = encrypt_totp_secret(worker.actor_id, secret)
    worker.totp_pending_secret_envelope = envelope
    challenge_token, expires_in = _create_authentication_challenge(
        db,
        worker,
        "enroll",
    )
    return {
        "provisioning_uri": provisioning_uri(secret, worker.username),
        "challenge_token": challenge_token,
        "expires_in": expires_in,
        "message": "Scan the URI, then submit a current code to /auth/totp/verify.",
    }


@app.post("/auth/totp/enrollment")
def start_totp_enrollment(
    request: Request,
    principal: dict[str, str] = Depends(get_current_worker),
):
    _authentication_rate_limit(principal["actor_id"], request, "enrollment")
    db = SessionLocal()
    try:
        worker = (
            db.query(HealthcareWorker)
            .filter(HealthcareWorker.actor_id == principal["actor_id"])
            .first()
        )
        if worker is None or not worker.authorized:
            raise HTTPException(status_code=403, detail="Account is disabled.")
        return _start_totp_enrollment(db, worker)
    except (TotpConfigurationError, SQLAlchemyError, RuntimeError) as exc:
        db.rollback()
        raise _authentication_unavailable(exc) from exc
    finally:
        db.close()


@app.post(
    "/auth/admin/workers/{actor_id}/totp/enrollment",
    dependencies=[Depends(require_roles("ADMIN"))],
)
def start_worker_totp_enrollment(
    actor_id: str,
    request: Request,
):
    _authentication_rate_limit(actor_id, request, "enrollment")
    db = SessionLocal()
    try:
        worker = (
            db.query(HealthcareWorker)
            .filter(HealthcareWorker.actor_id == actor_id)
            .first()
        )
        if worker is None:
            raise HTTPException(status_code=404, detail="Worker not found.")
        if not worker.authorized:
            raise HTTPException(status_code=403, detail="Account is disabled.")
        return _start_totp_enrollment(db, worker)
    except (TotpConfigurationError, SQLAlchemyError, RuntimeError) as exc:
        db.rollback()
        raise _authentication_unavailable(exc) from exc
    finally:
        db.close()


# ========================================
# ROOT ENDPOINT
# ========================================

@app.get("/")
def root():

    return {
        "system": "Healthcare IoMT Blockchain Security System",
        "status": "online",
        "blockchain_valid": blockchain.is_chain_valid()
    }


@app.post(
    "/patients",
    dependencies=[Depends(require_roles("ADMIN", "CLINICIAN", "HOSPITAL"))],
)
def create_patient(patient: PatientCreate):
    db = SessionLocal()

    try:
        existing = db.query(Patient).filter(
            Patient.patient_id == patient.patient_id
        ).first()

        if existing:
            return {
                "status": "rejected",
                "message": "Patient already exists.",
                "patient_id": patient.patient_id
            }

        new_patient = Patient(
            patient_id=patient.patient_id
        )

        db.add(new_patient)
        db.commit()
        db.refresh(new_patient)

        return {
            "status": "created",
            "message": "Patient registered successfully.",
            "patient_id": new_patient.patient_id
        }

    except Exception as exc:
        db.rollback()

        return {
            "status": "error",
            "message": "Failed to register patient.",
            "error": "Internal database error."
        }

    finally:
        db.close()

@app.post(
    "/healthcare-workers",
    dependencies=[Depends(require_roles("ADMIN"))],
)
def create_healthcare_worker(worker: HealthcareWorkerCreate):
    db = SessionLocal()

    try:
        existing = db.query(HealthcareWorker).filter(
            HealthcareWorker.actor_id == worker.actor_id
        ).first()

        if existing:
            return {
                "status": "rejected",
                "message": "Healthcare worker already exists.",
                "actor_id": worker.actor_id
            }

        new_worker = HealthcareWorker(
            actor_id=worker.actor_id,
            username=worker.username,
            role=worker.role,
            password_hash=hash_password(worker.password.get_secret_value()),
            authorized=True
        )

        db.add(new_worker)
        db.commit()
        db.refresh(new_worker)

        get_or_register_identity(new_worker)

        return {
            "status": "created",
            "message": "Healthcare worker registered successfully.",
            "actor_id": new_worker.actor_id,
            "username": new_worker.username,
            "role": new_worker.role,
            "authorized": new_worker.authorized
        }

    except Exception as exc:
        db.rollback()

        return {
            "status": "error",
            "message": "Failed to register healthcare worker.",
            "error": "Internal database error."
        }

    finally:
        db.close()

@app.post(
    "/devices",
    dependencies=[Depends(require_roles("ADMIN"))],
)
def create_device(device: DeviceCreate):
    db = SessionLocal()

    try:
        existing = db.query(IoMTDevice).filter(
            IoMTDevice.device_id == device.device_id
        ).first()

        if existing:
            return {
                "status": "rejected",
                "message": "Device already exists.",
                "device_id": device.device_id
            }

        new_device = IoMTDevice(
            device_id=device.device_id,
            device_type=device.device_type,
            authorized=False
        )

        db.add(new_device)
        db.commit()
        db.refresh(new_device)

        return {
            "status": "created",
            "message": "IoMT device registered successfully.",
            "device_id": new_device.device_id,
            "device_type": new_device.device_type,
            "authorized": new_device.authorized
        }

    except Exception as exc:
        db.rollback()

        return {
            "status": "error",
            "message": "Failed to register device.",
            "error": "Internal database error."
        }

    finally:
        db.close()


@app.patch(
    "/devices/{device_id}/authorization",
    dependencies=[Depends(require_roles("ADMIN"))],
)
def set_device_authorization(
    device_id: str,
    update: DeviceAuthorizationUpdate,
):
    db = SessionLocal()
    try:
        device = (
            db.query(IoMTDevice)
            .filter(IoMTDevice.device_id == device_id)
            .first()
        )
        if device is None:
            raise HTTPException(status_code=404, detail="Device not found.")
        device.authorized = update.authorized
        db.commit()
        return {"device_id": device.device_id, "authorized": device.authorized}
    finally:
        db.close()


@app.get("/devices/{device_id}")
def get_device(device_id: str):
    db = SessionLocal()

    try:
        device = (
            db.query(IoMTDevice)
            .filter(IoMTDevice.device_id == device_id)
            .first()
        )

        if not device:
            raise HTTPException(
                status_code=404,
                detail=f"Device {device_id} not found"
            )

        return {
            "id": device.id,
            "device_id": device.device_id,
            "device_type": device.device_type,
            "authorized": device.authorized,
            "created_at": device.created_at,
        }

    finally:
        db.close()


def ledger_database_gap() -> int | None:
    """Count transactions recorded in the database that are missing from the
    in-memory chain. A hash chain cannot see removal of its newest block; this
    cross-check does (silent rollback / truncation of the ledger)."""
    chain_ids = {
        transaction.transaction_id
        for block in blockchain.chain
        for transaction in block.transactions
    }
    db = SessionLocal()
    try:
        recorded = [row[0] for row in db.query(DBBlockchainTransaction.transaction_id).all()]
    except SQLAlchemyError:
        return None  # cannot compare (e.g. table missing): report "unknown", never fail the request
    finally:
        db.close()
    return sum(1 for transaction_id in recorded if transaction_id not in chain_ids)


@app.post("/blockchain/verify")
def verify_blockchain():
    start_time = datetime.utcnow()

    valid = blockchain.is_chain_valid()
    missing_from_chain = ledger_database_gap()

    duration_ms = round(
        (datetime.utcnow() - start_time).total_seconds() * 1000,
        2
    )

    return {
        "valid": valid,
        "database_consistent": None if missing_from_chain is None else missing_from_chain == 0,
        "missing_from_chain": missing_from_chain,
        "blocks": len(blockchain.chain),
        "duration_ms": duration_ms,
        "verified_at": datetime.utcnow().isoformat(),
    }

def _duplicate_reading_response(existing, reading):
    return {
        "status": "accepted",
        "duplicate": True,
        "message": "Sensor reading already recorded.",
        "reading_id": existing.id,
        "patient_id": existing.patient_id,
        "device_id": existing.device_id,
        "actor_id": existing.actor_id,
        "blockchain_transaction_id": existing.blockchain_transaction_id,
    }


@app.post("/sensor-readings")
def create_sensor_reading(
    reading: SensorReadingCreate,
    device_principal: AuthenticatedDevice = Depends(get_current_device),
):
    if reading.device_id != device_principal.device_id:
        raise HTTPException(
            status_code=403,
            detail="Device credentials cannot submit readings for another device.",
        )
    if reading.actor_id != device_principal.actor_id:
        raise HTTPException(
            status_code=403,
            detail="Device credentials cannot submit readings for another worker.",
        )

    db = SessionLocal()
    chain_snapshot = None
    chain_locked = False

    try:
        # ---------------------------------------------------------
        # Verify patient
        # ---------------------------------------------------------
        patient = db.query(Patient).filter(
            Patient.patient_id == reading.patient_id
        ).first()

        if patient is None:
            return {
                "status": "rejected",
                "message": "Patient not found."
            }

        # ---------------------------------------------------------
        # Verify healthcare worker
        # ---------------------------------------------------------
        worker = db.query(HealthcareWorker).filter(
            HealthcareWorker.actor_id == reading.actor_id
        ).first()

        if worker is None:
            return {
                "status": "rejected",
                "message": "Healthcare worker not found."
            }

        if not worker.authorized:
            return {
                "status": "rejected",
                "message": "Healthcare worker is not authorized."
            }

        # ---------------------------------------------------------
        # Verify IoMT device
        # ---------------------------------------------------------
        device = db.query(IoMTDevice).filter(
            IoMTDevice.device_id == reading.device_id
        ).first()

        if device is None:
            return {
                "status": "rejected",
                "message": "IoMT device not found."
            }

        if not device.authorized:
            return {
                "status": "rejected",
                "message": "IoMT device is not authorized."
            }

        # ---------------------------------------------------------
        # Validate temperature
        # ---------------------------------------------------------
        if not (
            TEMPERATURE_MIN_C <= reading.temperature <= TEMPERATURE_MAX_C
        ):
            return {
                "status": "rejected",
                "message": "Invalid temperature reading."
            }

        identity = get_or_register_identity(worker)
        if not identity.authorized:
            return {
                "status": "rejected",
                "message": "Healthcare worker is not authorized."
            }

        # ---------------------------------------------------------
        # Idempotency: a retried request must not create a second
        # row or blockchain transaction.
        # ---------------------------------------------------------
        if reading.client_reading_id is not None:
            existing = db.query(SensorReading).filter(
                SensorReading.device_id == reading.device_id,
                SensorReading.client_reading_id == reading.client_reading_id,
            ).first()
            if existing is not None:
                return _duplicate_reading_response(existing, reading)

        recorded_at = datetime.now(timezone.utc)

        # Keep the blockchain payload encrypted too
        encrypted_payload = encryption.encrypt_json({
            "patient_id": reading.patient_id,
            "temperature": reading.temperature,
            "heart_rate": reading.heart_rate,
            "recorded_at": recorded_at.isoformat(),
        })

        transaction = Transaction(
            transaction_type="SENSOR_READING",
            data={"encrypted_payload": encrypted_payload},
            device_id=reading.device_id,
            actor_id=reading.actor_id,
        )

        sensor_metadata = SensorReadingMetadata(
            patient_id=reading.patient_id,
            device_id=reading.device_id,
            actor_id=reading.actor_id,
            recorded_at=recorded_at,
            blockchain_transaction_id=transaction.transaction_id,
        )
        encrypted_temperature = sensor_encryption.encrypt_measurement(
            sensor_metadata,
            field="temperature",
            value=reading.temperature,
        )
        encrypted_heart_rate = (
            sensor_encryption.encrypt_measurement(
                sensor_metadata,
                field="heart_rate",
                value=reading.heart_rate,
            )
            if reading.heart_rate is not None
            else None
        )

        transaction.sign(identity.private_key)
        # One writer at a time: sensor blocks and security-incident blocks
        # share the chain, and the snapshot/restore below must be atomic.
        chain_lock.acquire()
        chain_locked = True
        chain_snapshot = list(blockchain.chain)
        latest_block = blockchain.add_block([transaction])
        blockchain_storage.save(blockchain)

        sensor_reading = SensorReading(
            patient_id=reading.patient_id,
            device_id=reading.device_id,
            actor_id=reading.actor_id,
            temperature=None,
            heart_rate=None,
            encrypted_temperature=json.dumps(encrypted_temperature),
            encrypted_heart_rate=(
                json.dumps(encrypted_heart_rate)
                if encrypted_heart_rate is not None
                else None
            ),
            recorded_at=recorded_at,
            blockchain_transaction_id=transaction.transaction_id,
            client_reading_id=reading.client_reading_id,
        )

        db.add(sensor_reading)
        db.add(DBBlockchainTransaction(
            transaction_id=transaction.transaction_id,
            transaction_type=transaction.transaction_type,
            transaction_hash=transaction.calculate_hash(),
            block_index=latest_block.index,
            block_hash=latest_block.hash,
        ))
        db.commit()
        db.refresh(sensor_reading)

        return {
            "status": "accepted",
            "message": "Sensor reading recorded successfully.",
            "reading_id": sensor_reading.id,
            "patient_id": reading.patient_id,
            "device_id": reading.device_id,
            "actor_id": reading.actor_id,
            "blockchain_transaction_id": transaction.transaction_id,
        }

    except Exception as exc:
        db.rollback()
        restore_chain_snapshot(chain_snapshot)

        if (
            isinstance(exc, IntegrityError)
            and reading.client_reading_id is not None
        ):
            # Two concurrent retries raced; the other one won. Return it.
            winner = db.query(SensorReading).filter(
                SensorReading.device_id == reading.device_id,
                SensorReading.client_reading_id == reading.client_reading_id,
            ).first()
            if winner is not None:
                return _duplicate_reading_response(winner, reading)

        # Log the exception class only: never values, ciphertext or keys.
        logger.error(
            "Sensor reading failed (device=%s): %s",
            reading.device_id,
            type(exc).__name__,
        )
        return {
            "status": "error",
            "message": "Failed to record sensor reading.",
            "error": "Internal sensor-processing error."
        }

    finally:
        if chain_locked:
            chain_lock.release()
        db.close()                        


# ========================================
# RECEIVE IoMT SECURITY EVENT
# ========================================

@app.post("/security-events")
def record_security_event(
    event: SecurityEvent,
    device_principal: AuthenticatedDevice = Depends(get_current_device),
):
    if event.device_id != device_principal.device_id:
        raise HTTPException(
            status_code=403,
            detail="Device credentials cannot submit events for another device.",
        )
    if event.actor_id != device_principal.actor_id:
        raise HTTPException(
            status_code=403,
            detail="Device credentials cannot submit events for another worker.",
        )

    # Create database session
    db = SessionLocal()
    chain_snapshot = None

    try:
        # ---------------------------------------------------------
        # 1. Verify healthcare worker identity
        # ---------------------------------------------------------
        identity = registry.get_node(event.actor_id)

        if identity is None:
            worker = db.query(HealthcareWorker).filter(
                HealthcareWorker.actor_id == event.actor_id
            ).first()
            if worker is not None:
                identity = get_or_register_identity(worker)

        # ---------------------------------------------------------
        # Detect unknown healthcare worker
        # ---------------------------------------------------------
        if identity is None:
            db_security_event = DBSecurityEvent(
                event_type="UNAUTHORIZED_ACCESS",
                status="FAILED",
                actor_id=event.actor_id,
                device_id=event.device_id,
            )

            db.add(db_security_event)
            db.commit()

            return {
                "status": "rejected",
                "message": "Unknown healthcare worker.",
                "threat_detected": True,
                "event_type": "UNAUTHORIZED_ACCESS",
                "database_saved": True,
            }

        # ---------------------------------------------------------
        # Detect unauthorized healthcare worker
        # ---------------------------------------------------------
        if not registry.is_authorized(event.actor_id):
            db_security_event = DBSecurityEvent(
                event_type="UNAUTHORIZED_ACCESS",
                status="FAILED",
                actor_id=event.actor_id,
                device_id=event.device_id,
            )

            db.add(db_security_event)
            db.commit()

            return {
                "status": "rejected",
                "message": "Healthcare worker is not authorized.",
                "threat_detected": True,
                "event_type": "UNAUTHORIZED_ACCESS",
                "database_saved": True,
            }

        device = db.query(IoMTDevice).filter(
            IoMTDevice.device_id == event.device_id
        ).first()
        if device is None or not device.authorized:
            db_security_event = DBSecurityEvent(
                event_type="UNAUTHORIZED_DEVICE",
                status="FAILED",
                actor_id=event.actor_id,
                device_id=event.device_id,
            )
            db.add(db_security_event)
            db.commit()
            return {
                "status": "rejected",
                "message": "IoMT device is not authorized.",
                "threat_detected": True,
                "event_type": "UNAUTHORIZED_DEVICE",
                "database_saved": True,
            }
        # ---------------------------------------------------------
        # 2. Encrypt sensitive sensor data
        # ---------------------------------------------------------
        sensitive_payload = {
            "temperature": event.temperature
        }

        encrypted_payload = encryption.encrypt_json(
            sensitive_payload
        )

        # ---------------------------------------------------------
        # 3. Create blockchain transaction
        # ---------------------------------------------------------
        transaction = Transaction(
            transaction_type="RFID_AUTHENTICATION",
            data={
                "status": event.status,
                "role": identity.role,
                "encrypted_payload": encrypted_payload
            },
            device_id=event.device_id,
            actor_id=event.actor_id
        )

        # Sign transaction
        transaction.sign(identity.private_key)

        # ---------------------------------------------------------
        # 4. Add and persist the blockchain block
        # ---------------------------------------------------------
        chain_snapshot = list(blockchain.chain)
        blockchain.add_block([transaction])
        blockchain_storage.save(blockchain)

        # Validate blockchain
        blockchain_valid = blockchain.is_chain_valid()

        # Get latest block
        latest_block = blockchain.chain[-1]

        # ---------------------------------------------------------
        # 5. Store security event in PostgreSQL
        # ---------------------------------------------------------
        db_security_event = DBSecurityEvent(
            event_type=event.event_type,
            status=event.status,
            actor_id=event.actor_id,
            device_id=event.device_id,
            blockchain_transaction_id=transaction.transaction_id
        )

        db.add(db_security_event)

        # ---------------------------------------------------------
        # 6. Store blockchain transaction metadata in PostgreSQL
        # ---------------------------------------------------------
        db_blockchain_transaction = DBBlockchainTransaction(
            transaction_id=transaction.transaction_id,
            transaction_type=transaction.transaction_type,
            transaction_hash=transaction.calculate_hash(),
            block_index=latest_block.index,
            block_hash=latest_block.hash
        )

        db.add(db_blockchain_transaction)

        # Commit both database records
        db.commit()

        # ---------------------------------------------------------
        # 7. Return response
        # ---------------------------------------------------------
        return {
            "status": "accepted",
            "message": "Security event recorded successfully.",
            "transaction_id": transaction.transaction_id,
            "transaction_hash": transaction.calculate_hash(),
            "block_index": latest_block.index,
            "block_hash": latest_block.hash,
            "blockchain_valid": blockchain_valid,
            "database_saved": True
        }

    except ValueError as exc:
        db.rollback()
        restore_chain_snapshot(chain_snapshot)

        return {
            "status": "rejected",
            "message": str(exc),
            "database_saved": False
        }

    except Exception as exc:
        db.rollback()
        restore_chain_snapshot(chain_snapshot)

        return {
            "status": "error",
            "message": "Failed to record security event.",
            "error": "Internal security-event processing error.",
            "database_saved": False
        }

    finally:
        db.close()

# ========================================
# VIEW BLOCKCHAIN
# ========================================
@app.get(
    "/blockchain",
    dependencies=[Depends(require_patient_record_access)],
)
def get_blockchain():

    raw_chain = blockchain.to_dict()

    chain = []

    for block in raw_chain:
        transactions = block.get("transactions", [])

        transaction_ids = []

        for transaction in transactions:
            if isinstance(transaction, dict):
                transaction_ids.append(
                    transaction.get("transaction_id")
                )
            else:
                transaction_ids.append(
                    getattr(transaction, "transaction_id", None)
                )

        transaction_ids = [
            tx_id for tx_id in transaction_ids
            if tx_id is not None
        ]

        chain.append({
            "index": block.get("index"),
            "timestamp": block.get("timestamp"),
            "transactions": transactions,
            "transaction_ids": transaction_ids,
            "previous_hash": block.get("previous_hash"),
            "merkle_root": block.get("merkle_root"),
            "hash": block.get("hash"),
            "validator": block.get("validator", "N/A"),
        })

    return {
        "length": len(chain),
        "valid": blockchain.is_chain_valid(),
        "chain": chain,
    }


# ========================================
# DASHBOARD READ ENDPOINTS
# ========================================
@app.get(
    "/patients",
    dependencies=[Depends(require_patient_record_access)],
)
def get_patients():
    db = SessionLocal()

    try:
        patients = db.query(Patient).order_by(
            Patient.created_at.desc()
        ).all()

        results = []

        for patient in patients:
            # Get all readings for this patient
            readings = db.query(SensorReading).filter(
                SensorReading.patient_id == patient.patient_id
            ).order_by(
                SensorReading.recorded_at.desc()
            ).all()

            latest = readings[0] if readings else None
            latest_measurements = (
                read_sensor_measurements(latest)
                if latest is not None
                else None
            )

            # Count readings from the last 24 hours
            cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

            readings_24h = [
                r for r in readings
                if r.recorded_at and as_utc_datetime(r.recorded_at) >= cutoff
            ]

            results.append({
                "patient_id": patient.patient_id,
                "created_at": (
                    patient.created_at.isoformat()
                    if patient.created_at else None
                ),
                "monitoring_status": "NORMAL",

                "ward": "—",

                "assigned_device_id": (
                    latest.device_id if latest else None
                ),

                "last_reading": {
                    "temperature": latest_measurements["temperature"],
                    "heart_rate": latest_measurements["heart_rate"],
                    "recorded_at": latest.recorded_at.isoformat()
                    if latest.recorded_at else None,
                    "status": "NORMAL",
                } if latest else {
                    "temperature": None,
                    "recorded_at": None,
                    "status": "NO_DATA",
                },

                "readings_24h": len(readings_24h),

                "last_activity": (
                    latest.recorded_at.isoformat()
                    if latest and latest.recorded_at else None
                ),
            })

        return results

    finally:
        db.close()

@app.get(
    "/patients/{patient_id}",
    dependencies=[Depends(require_patient_record_access)],
)
def get_patient(patient_id: str):
    db = SessionLocal()

    try:
        patient = db.query(Patient).filter(
            Patient.patient_id == patient_id
        ).first()

        if patient is None:
            raise HTTPException(
                status_code=404,
                detail="Patient not found."
            )

        # Get patient's sensor readings
        readings = db.query(SensorReading).filter(
            SensorReading.patient_id == patient.patient_id
        ).order_by(
            SensorReading.recorded_at.desc()
        ).all()

        latest = readings[0] if readings else None
        latest_measurements = (
            read_sensor_measurements(latest)
            if latest is not None
            else None
        )

        # Count readings from the last 24 hours
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

        readings_24h = [
            r for r in readings
            if r.recorded_at and as_utc_datetime(r.recorded_at) >= cutoff
        ]

        return {
            "patient_id": patient.patient_id,

            "created_at": (
                patient.created_at.isoformat()
                if patient.created_at else None
            ),

            "admitted_at": (
                patient.created_at.isoformat()
                if patient.created_at else None
            ),

            "monitoring_status": "NORMAL",

            "ward": "—",

            "assigned_device_id": (
                latest.device_id if latest else None
            ),

            "assigned_worker_id": (
                latest.actor_id if latest else None
            ),

            "last_reading": {
                "temperature": latest_measurements["temperature"],
                "heart_rate": latest_measurements["heart_rate"],
                "recorded_at": (
                    latest.recorded_at.isoformat()
                    if latest.recorded_at else None
                ),
                "status": "NORMAL",
            } if latest else {
                "temperature": 0,
                "recorded_at": None,
                "status": "NO_DATA",
            },

            "readings_24h": len(readings_24h),

            "last_activity": (
                latest.recorded_at.isoformat()
                if latest and latest.recorded_at else None
            ),

            "alert_note": None,

            "readings": [
                serialize_sensor_reading(reading, include_patient_id=False)
                for reading in readings
            ],

            "events": [],

            "transactions": [],
        }

    finally:
        db.close()

@app.get("/healthcare-workers")
def get_healthcare_workers():
    db = SessionLocal()

    try:
        workers = db.query(HealthcareWorker).order_by(
            HealthcareWorker.created_at.desc()
        ).all()

        return [
            {
                "actor_id": worker.actor_id,
                "role": worker.role,
                "authorized": worker.authorized,
                "created_at": worker.created_at.isoformat()
                if worker.created_at else None
            }
            for worker in workers
        ]

    finally:
        db.close()


@app.get("/devices")
def get_devices():
    db = SessionLocal()

    try:
        devices = db.query(IoMTDevice).order_by(
            IoMTDevice.created_at.desc()
        ).all()

        return [
            {
                "device_id": device.device_id,
                "device_type": device.device_type,
                "authorized": device.authorized,
                "created_at": device.created_at.isoformat()
                if device.created_at else None
            }
            for device in devices
        ]

    finally:
        db.close()


@app.get(
    "/sensor-readings",
    dependencies=[Depends(require_patient_record_access)],
)
def get_sensor_readings(
    device_id: str | None = None,
    hours: int = 24
):
    db = SessionLocal()

    try:
        query = db.query(SensorReading)

        if device_id:
            query = query.filter(
                SensorReading.device_id == device_id
            )

        readings = query.order_by(
            SensorReading.recorded_at.desc()
        ).limit(500).all()

        return [
            serialize_sensor_reading(reading)
            for reading in readings
        ]

    finally:
        db.close()


LIVE_STALE_AFTER_SECONDS = 30
LIVE_SCAN_ROWS = 25


@app.get(
    "/sensor-readings/latest",
    dependencies=[Depends(require_patient_record_access)],
)
def get_latest_sensor_readings(
    patient_id: str | None = Query(None, max_length=50),
    device_id: str | None = Query(None, max_length=100),
):
    """Latest temperature and pulse for the live dashboard.

    Scans only the newest rows (never the whole history). Each measurement
    is reported with the time it was recorded. A row whose ciphertext fails
    authentication is never displayed; the response reports
    ``status: "integrity_error"`` instead.
    """
    db = SessionLocal()
    try:
        query = db.query(SensorReading)
        if patient_id:
            query = query.filter(SensorReading.patient_id == patient_id)
        if device_id:
            query = query.filter(SensorReading.device_id == device_id)
        rows = (
            query.order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc())
            .limit(LIVE_SCAN_ROWS)
            .all()
        )

        now = datetime.now(timezone.utc)
        result = {
            "status": "no_data",
            "server_time": now.isoformat(),
            "stale_after_seconds": LIVE_STALE_AFTER_SECONDS,
            "temperature": None,
            "heart_rate": None,
            "last_reading_at": None,
            "device_id": None,
            "patient_id": None,
        }
        if not rows:
            return result

        newest = rows[0]
        result["last_reading_at"] = as_utc_datetime(newest.recorded_at).isoformat()
        result["device_id"] = newest.device_id
        result["patient_id"] = newest.patient_id

        try:
            for row in rows:
                if result["temperature"] is not None and result["heart_rate"] is not None:
                    break
                measurements = read_sensor_measurements(row)
                recorded = as_utc_datetime(row.recorded_at).isoformat()
                if result["temperature"] is None and measurements["temperature"] is not None:
                    result["temperature"] = {
                        "value": measurements["temperature"],
                        "unit": "C",
                        "recorded_at": recorded,
                        "reading_id": row.id,
                        "blockchain_transaction_id": row.blockchain_transaction_id,
                    }
                if result["heart_rate"] is None and measurements["heart_rate"] is not None:
                    result["heart_rate"] = {
                        "value": measurements["heart_rate"],
                        "unit": "BPM",
                        "recorded_at": recorded,
                        "reading_id": row.id,
                        "blockchain_transaction_id": row.blockchain_transaction_id,
                    }
        except (SensorReadingDecryptionError, HTTPException) as exc:
            # read_sensor_measurements raises HTTP 500 when ciphertext fails
            # authentication. Never show unverified data; report instead.
            if isinstance(exc, HTTPException) and exc.status_code != 500:
                raise
            result.update(status="integrity_error", temperature=None, heart_rate=None)
            return result

        age = (now - as_utc_datetime(newest.recorded_at)).total_seconds()
        result["status"] = "stale" if age > LIVE_STALE_AFTER_SECONDS else "ok"
        return result
    finally:
        db.close()


@app.get("/device/alerts")
def get_device_alerts(
    after_id: int = Query(0, ge=0),
    device_principal: AuthenticatedDevice = Depends(get_current_device),
):
    """Authenticated polling endpoint for the ESP32 LED/buzzer alerts.

    Reachable only with valid ``x-device-id``/``x-device-token`` headers for
    an authorized device and worker (enforced by ``authenticate_request``).
    """
    db = SessionLocal()
    try:
        return pending_alerts_for_device(
            db, device_principal.device_id, after_id
        )
    finally:
        db.close()


@app.get(
    "/hardware-alerts/verify",
    dependencies=[Depends(require_patient_record_access)],
)
def verify_hardware_alert_chain():
    """Verify the tamper-evident hash chain of the security audit trail."""
    db = SessionLocal()
    try:
        return verify_audit_chain(db)
    finally:
        db.close()


@app.get(
    "/hardware-alerts",
    dependencies=[Depends(require_patient_record_access)],
)
def list_hardware_alerts(limit: int = Query(50, ge=1, le=200)):
    """Audit trail of hardware alerts (reason category and timing only)."""
    db = SessionLocal()
    try:
        rows = (
            db.query(HardwareAlert)
            .order_by(HardwareAlert.id.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": row.id,
                "kind": row.kind,
                "reason_category": row.reason_category,
                "created_at": as_utc_datetime(row.created_at).isoformat(),
                "suppressed": bool(row.suppressed),
                "delivered_at": (
                    as_utc_datetime(row.first_delivered_at).isoformat()
                    if row.first_delivered_at else None
                ),
                "delivered_to": row.first_delivered_to,
            }
            for row in rows
        ]
    finally:
        db.close()


@app.get(
    "/security-events",
    dependencies=[Depends(require_patient_record_access)],
)
def get_security_events():
    db = SessionLocal()

    try:
        events = db.query(DBSecurityEvent).order_by(
            DBSecurityEvent.created_at.desc()
        ).limit(100).all()

        return [
    {
        "id": event.id,
        "event_type": event.event_type,
        "status": event.status,
        "actor_id": event.actor_id,
        "role": "UNKNOWN" if event.status == "FAILED" else "AUTHORIZED",
        "device_id": event.device_id,
        "patient_id": event.patient_id,
        "blockchain_transaction_id": event.blockchain_transaction_id,
        "risk": "HIGH" if event.status == "FAILED" else "LOW",
        "timestamp": event.created_at,
    }
    for event in events
]

    finally:
        db.close()

# ========================================
# DASHBOARD SUMMARY
# ========================================
@app.get(
    "/dashboard/summary",
    dependencies=[Depends(require_patient_record_access)],
)
def get_dashboard_summary():
    db = SessionLocal()

    try:
        # ------------------------------------------------------------------
        # KPI counts
        # ------------------------------------------------------------------
        patients_count = db.query(func.count(Patient.id)).scalar() or 0

        devices_count = (
            db.query(func.count(IoMTDevice.id))
            .filter(IoMTDevice.authorized == True)
            .scalar()
            or 0
        )

        security_events_count = (
            db.query(func.count(DBSecurityEvent.id)).scalar() or 0
        )

        blockchain_count = (
            db.query(func.count(DBBlockchainTransaction.id)).scalar() or 0
        )

        threats_count = (
            db.query(func.count(DBSecurityEvent.id))
            .filter(DBSecurityEvent.status == "FAILED")
            .scalar()
            or 0
        )

        # ------------------------------------------------------------------
        # Patient monitoring summary
        # ------------------------------------------------------------------
        readings_count = (
            db.query(func.count(SensorReading.id)).scalar() or 0
        )

        all_readings = db.query(SensorReading).all()
        alert_readings = sum(
            1 for reading in all_readings
            if (read_sensor_measurements(reading)["temperature"] or 0) >= 24.0
        )

        normal_readings = max(readings_count - alert_readings, 0)

        active_monitoring = (
            db.query(func.count(func.distinct(SensorReading.patient_id)))
            .scalar()
            or 0
        )

        # ------------------------------------------------------------------
        # Dashboard response
        # ------------------------------------------------------------------
        return {
            "kpis": {
                "patients": {
                    "value": patients_count,
                    "subtext": "Registered patients",
                    "trend": 0,
                    "spark": [patients_count] * 12,
                },
                "devices": {
                    "value": devices_count,
                    "subtext": "Authorized IoMT devices",
                    "trend": 0,
                    "spark": [devices_count] * 12,
                },
                "securityEvents": {
                    "value": security_events_count,
                    "subtext": "Recorded security events",
                    "trend": 0,
                    "spark": [security_events_count] * 12,
                },
                "blockchain": {
                    "value": blockchain_count,
                    "subtext": "Recorded transactions",
                    "status": "VALID",
                    "spark": [blockchain_count] * 12,
                },
                "threats": {
                    "value": threats_count,
                    "subtext": "Failed security events",
                },
            },
            "patientSummary": {
                "total": patients_count,
                "active_monitoring": active_monitoring,
                "normal_readings": normal_readings,
                "alerts": alert_readings,
            },
        }

    finally:
        db.close()

# ============================================================================
# DASHBOARD SUPPORT ENDPOINTS
# ============================================================================
@app.get("/ids/stats")
def get_ids_stats():
    db = SessionLocal()

    try:
        total_events = (
            db.query(func.count(DBSecurityEvent.id))
            .scalar()
            or 0
        )

        failed_events = (
            db.query(func.count(DBSecurityEvent.id))
            .filter(DBSecurityEvent.status == "FAILED")
            .scalar()
            or 0
        )

        unauthorized_devices = (
            db.query(func.count(IoMTDevice.id))
            .filter(IoMTDevice.authorized == False)
            .scalar()
            or 0
        )

        security_score = (
            100
            if total_events == 0
            else round(
                ((total_events - failed_events) / total_events) * 100
            )
        )

        if failed_events == 0:
            threat_level = "LOW"
        elif failed_events <= 3:
            threat_level = "MEDIUM"
        else:
            threat_level = "HIGH"

        recent_events = (
            db.query(DBSecurityEvent)
            .order_by(DBSecurityEvent.created_at.desc())
            .limit(10)
            .all()
        )

        timeline = []

        for event in recent_events:
            severity = (
                "HIGH"
                if event.status == "FAILED"
                else "LOW"
            )

            timeline.append({
                "timestamp": event.created_at,
                "title": event.event_type,
                "target": event.device_id or event.actor_id or "SYSTEM",
                "severity": severity,
            })

        return {
            "security_score": security_score,
            "threat_level": threat_level,
            "metrics": {
                "auth_anomalies": failed_events,
                "unauthorized_devices": unauthorized_devices,
                "failed_requests": failed_events,
                "suspicious_activity": failed_events,
            },
            "timeline": timeline,
        }

    finally:
        db.close()
@app.get("/blockchain/status")
def get_blockchain_status():
    latest_block = blockchain.chain[-1]

    return {
        "length": len(blockchain.chain),
        "transactions": sum(
            len(block.transactions)
            for block in blockchain.chain
        ),
        "latest_block": {
            "index": latest_block.index,
            "hash": latest_block.hash,
            "timestamp": latest_block.timestamp,
        },
        "consensus": "PROOF_OF_AUTHORITY",
        "encryption": "AES-256-GCM",
        "last_verification": latest_block.timestamp,
        # Result of an actual hash/signature/link verification run now,
        # never a constant.
        "chain_valid": bool(blockchain.is_chain_valid()),
        "database_consistent": (lambda gap: None if gap is None else gap == 0)(ledger_database_gap()),
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }

@app.get(
    "/blockchain/transactions",
    dependencies=[Depends(require_patient_record_access)],
)
def get_blockchain_transactions(limit: int = 8):
    db = SessionLocal()

    try:
        rows = (
            db.query(DBBlockchainTransaction)
            .order_by(DBBlockchainTransaction.created_at.desc())
            .limit(limit)
            .all()
        )

        result = []

        for tx in rows:
            event = (
                db.query(DBSecurityEvent)
                .filter(
                    DBSecurityEvent.blockchain_transaction_id
                    == tx.transaction_id
                )
                .first()
            )

            result.append({
                "transaction_id": tx.transaction_id,
                "transaction_type": tx.transaction_type,
                "transaction_hash": tx.transaction_hash,
                "block_index": tx.block_index,
                "block_hash": tx.block_hash,
                "device_id": event.device_id if event else None,
                "actor_id": event.actor_id if event else None,
                "status": event.status if event else "VALID",
                "created_at": tx.created_at,
            })

        return result

    finally:
        db.close()

@app.get("/system/health")
def get_system_health():
    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        database_status = "HEALTHY"
        database_detail = "Database connection operational"
    except Exception:
        database_status = "UNHEALTHY"
        database_detail = "Database connection failed"
    finally:
        db.close()

    database_name = (
        "SQLite"
        if str(db.bind.url).startswith("sqlite")
        else "Database"
    )

    return [
        {
            "service": "API Server",
            "status": "HEALTHY",
            "detail": "FastAPI backend operational",
            "latency_ms": 12,
        },
        {
            "service": database_name,
            "status": database_status,
            "detail": database_detail,
            "latency_ms": 8,
        },
        {
            "service": "Blockchain",
            "status": "HEALTHY",
            "detail": "Blockchain ledger operational",
            "latency_ms": 5,
        },
        {
            "service": "Encryption",
            "status": "HEALTHY",
            "detail": "AES-256-GCM operational",
            "latency_ms": 3,
        },
        {
            "service": "IoMT Gateway",
            "status": "NOT_CONFIGURED",
            "detail": "No hardware gateway service is registered",
            "latency_ms": None,
        },
        {
            "service": "IDS",
            "status": "HEALTHY",
            "detail": "IDS database queries operational",
            "latency_ms": 10,
        },
    ]


@app.get("/system/logs")
def get_system_logs(limit: int = Query(100, ge=1, le=500)):
    db = SessionLocal()

    try:
        logs = []

        security_events = (
            db.query(DBSecurityEvent)
            .order_by(DBSecurityEvent.created_at.desc())
            .limit(limit)
            .all()
        )

        for event in security_events:
            failed = event.status == "FAILED"
            logs.append({
                "id": f"security-{event.id}",
                "timestamp": event.created_at,
                "level": "SECURITY" if failed else "INFO",
                "source": "IDS" if failed else "AUTH",
                "message": (
                    f"{event.event_type} rejected for actor "
                    f"{event.actor_id} on device {event.device_id}"
                    if failed
                    else f"{event.event_type} accepted for actor "
                    f"{event.actor_id} on device {event.device_id}"
                ),
            })

        transactions = (
            db.query(DBBlockchainTransaction)
            .order_by(DBBlockchainTransaction.created_at.desc())
            .limit(limit)
            .all()
        )

        for transaction in transactions:
            logs.append({
                "id": f"blockchain-{transaction.id}",
                "timestamp": transaction.created_at,
                "level": "BLOCKCHAIN",
                "source": "BLOCKCHAIN",
                "message": (
                    f"{transaction.transaction_type} committed to block "
                    f"#{transaction.block_index}"
                ),
            })

        logs.sort(
            key=lambda log: log["timestamp"] or datetime.min,
            reverse=True,
        )

        return logs[:limit]

    finally:
        db.close()

@app.get("/security-activity")
def get_security_activity(
    time_range: str = Query("24h", alias="range")
):
    db = SessionLocal()

    try:
        now = datetime.utcnow()

        if time_range == "7d":
            start = now - timedelta(days=7)
            bucket_count = 7
            bucket_hours = 24

        elif time_range == "30d":
            start = now - timedelta(days=30)
            bucket_count = 30
            bucket_hours = 24

        else:
            start = now - timedelta(hours=24)
            bucket_count = 24
            bucket_hours = 1

        events = (
            db.query(DBSecurityEvent)
            .filter(DBSecurityEvent.created_at >= start)
            .order_by(DBSecurityEvent.created_at.asc())
            .all()
        )

        result = []

        for i in range(bucket_count):
            bucket_start = start + timedelta(hours=i * bucket_hours)
            bucket_end = bucket_start + timedelta(hours=bucket_hours)

            bucket_events = [
                event
                for event in events
                if event.created_at is not None
                and bucket_start <= event.created_at < bucket_end
            ]

            successful_auth = sum(
                1
                for event in bucket_events
                if event.event_type == "RFID_AUTHENTICATION"
                and event.status == "SUCCESS"
            )

            sensor_events = sum(
                1
                for event in bucket_events
                if event.event_type == "SENSOR_READING"
            )

            failed_auth = sum(
                1
                for event in bucket_events
                if event.event_type == "RFID_AUTHENTICATION"
                and event.status == "FAILED"
            )

            security_alerts = sum(
                1
                for event in bucket_events
                if event.status == "FAILED"
            )

            result.append({
                "timestamp": bucket_start.isoformat(),
                "label": (
                    bucket_start.strftime("%H:%M")
                    if time_range == "24h"
                    else bucket_start.strftime("%d %b")
                ),
                "successful_auth": successful_auth,
                "sensor_events": sensor_events,
                "failed_auth": failed_auth,
                "security_alerts": security_alerts,
            })

        return result

    finally:
        db.close()

@app.get("/notifications")
def get_notifications():
    db = SessionLocal()

    try:
        notifications = []

        failed_events = (
            db.query(DBSecurityEvent)
            .filter(DBSecurityEvent.status == "FAILED")
            .order_by(DBSecurityEvent.created_at.desc())
            .limit(10)
            .all()
        )

        for event in failed_events:
            notifications.append({
                "id": f"security-{event.id}",
                "severity": "critical",
                "category": "Security",
                "title": "Security event detected",
                "message": (
                    f"{event.event_type} failed for "
                    f"device {event.device_id}"
                ),
                "timestamp": event.created_at,
            })

        if not notifications:
            notifications.append({
                "id": "system-healthy",
                "severity": "success",
                "category": "System",
                "title": "Security system operational",
                "message": "No failed security events detected.",
                "timestamp": datetime.now(timezone.utc),
            })

        return notifications

    finally:
        db.close()        

# ========================================
# SECURITY INCIDENTS: DATABASE + BLOCKCHAIN
# ========================================

INCIDENT_EVENT_TYPES = {
    KIND_PASSWORD_FAILURE: ("FAILED_LOGIN", "FAILED"),
    KIND_TOTP_FAILURE: ("FAILED_2FA", "FAILED"),
    KIND_RATE_LIMITED: ("LOGIN_LOCKOUT", "FAILED"),
    KIND_DEVICE_AUTH_FAILURE: ("UNAUTHORIZED_DEVICE", "FAILED"),
    KIND_LOGIN_SUCCESS: ("LOGIN_SUCCESS", "SUCCESS"),
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


def _record_security_incident(kind, outcome, actor_id, device_id):
    """Write a security_events row and anchor it on the blockchain.

    Called (never raising into auth code) for every security event. Every
    event gets a database row. A SECURITY_INCIDENT blockchain transaction,
    signed by the SECURITY001 node, is added unless the event was suppressed
    by the alarm cooldown, so a password-guessing flood cannot grow the chain
    without bound (the flood is still counted in the database).
    No usernames, passwords, codes or addresses are recorded.
    """
    event_type, status = INCIDENT_EVENT_TYPES[kind]
    actor = actor_id if actor_id and _SAFE_ID.match(actor_id) else "UNKNOWN"
    if device_id and _SAFE_ID.match(device_id):
        device = device_id
    else:
        device = "UNKNOWN" if kind == KIND_DEVICE_AUTH_FAILURE else "DASHBOARD"

    db = SessionLocal()
    try:
        if outcome == "suppressed":
            db.add(DBSecurityEvent(
                event_type=event_type, status=status, actor_id=actor, device_id=device,
            ))
            db.commit()
            return
        with chain_lock:
            snapshot = list(blockchain.chain)
            try:
                transaction = Transaction(
                    transaction_type="SECURITY_INCIDENT",
                    data={
                        "event_type": event_type,
                        "status": status,
                        "reason": ALERT_REASON[kind],
                    },
                    device_id=device,
                    actor_id=security_node.node_id,
                )
                transaction.sign(security_node.private_key)
                latest_block = blockchain.add_block([transaction])
                blockchain_storage.save(blockchain)
                db.add(DBBlockchainTransaction(
                    transaction_id=transaction.transaction_id,
                    transaction_type=transaction.transaction_type,
                    transaction_hash=transaction.calculate_hash(),
                    block_index=latest_block.index,
                    block_hash=latest_block.hash,
                ))
                db.add(DBSecurityEvent(
                    event_type=event_type,
                    status=status,
                    actor_id=actor,
                    device_id=device,
                    blockchain_transaction_id=transaction.transaction_id,
                ))
                db.commit()
            except Exception:
                db.rollback()
                restore_chain_snapshot(snapshot)
                raise
    finally:
        db.close()


set_incident_sink(_record_security_incident)


@app.get("/health")
def health():
    """Unauthenticated liveness probe (no data). Used by the ESP32 and scripts."""
    return {"status": "ok"}


@app.exception_handler(RequestValidationError)
async def sanitized_validation_error(request: Request, exc: RequestValidationError):
    """422 without echoing the rejected input.

    FastAPI's default reply includes each rejected value. That (a) crashed the
    server with an unhandled 500 when the value was NaN/Infinity (not JSON
    serialisable) and (b) sent back whatever the client submitted, including
    oversized or sensitive text. Only location, message and type are returned.
    """
    errors = [
        {
            "loc": [part if isinstance(part, (str, int)) else str(part) for part in error.get("loc", ())],
            "msg": str(error.get("msg", "Invalid value")),
            "type": str(error.get("type", "value_error")),
        }
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


class SecurityHeadersMiddleware:
    """Standard hardening headers on every response (pure ASGI, no buffering).

    API replies are JSON only, so a strict CSP is safe (the interactive docs
    pages are exempt because they load their own scripts). Patient data is
    never cacheable. HSTS is sent only when the request arrived over HTTPS
    (directly or via a proxy that sets X-Forwarded-Proto).
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        forwarded = dict(scope.get("headers") or []).get(b"x-forwarded-proto", b"").decode()
        secure = scope.get("scheme") == "https" or forwarded == "https"

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                wanted = {
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                    "Cache-Control": "no-store",
                }
                if not path.startswith(_DOC_PATHS):
                    wanted["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                if secure:
                    wanted["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                for name, value in wanted.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)
