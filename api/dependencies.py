import hmac
import json
import os
from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, HTTPException, Request

from api.auth import InvalidAccessToken, get_actor_id_from_access_token
from api.hardware_alerts import KIND_DEVICE_AUTH_FAILURE, emit_hardware_alert
from config.database import SessionLocal
from models.healthcare import HealthcareWorker, IoMTDevice


DEVICE_INGESTION_ROUTES = {
    ("POST", "/sensor-readings"),
    ("POST", "/security-events"),
    ("GET", "/device/alerts"),
}
PUBLIC_AUTH_ROUTES = {
    ("POST", "/auth/login"),
    ("POST", "/auth/totp/verify"),
    ("GET", "/health"),
}
PATIENT_RECORD_DOCTOR_ID = "HCW001"


@dataclass(frozen=True)
class AuthenticatedDevice:
    device_id: str
    actor_id: str


def _unauthorized(detail: str = "Authentication credentials are required.") -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _service_unavailable() -> HTTPException:
    return HTTPException(
        status_code=503,
        detail="Authentication is not configured.",
    )


def _device_credentials() -> dict[str, dict[str, str]]:
    raw_credentials = os.environ.get("IOMT_DEVICE_CREDENTIALS")
    if not raw_credentials:
        raise _service_unavailable()

    try:
        credentials = json.loads(raw_credentials)
    except json.JSONDecodeError as exc:
        raise _service_unavailable() from exc

    if not isinstance(credentials, dict):
        raise _service_unavailable()

    for device_id, credential in credentials.items():
        if (
            not isinstance(device_id, str)
            or not device_id
            or not isinstance(credential, dict)
            or not isinstance(credential.get("token"), str)
            or len(credential["token"].encode("utf-8")) < 32
            or not isinstance(credential.get("actor_id"), str)
            or not credential["actor_id"]
        ):
            raise _service_unavailable()

    return credentials


def _alarm_device_auth_failure(request: Request | None = None) -> None:
    # Audited, recorded as a security event + blockchain incident, and shown
    # on the ESP32 (red LED + buzzer). Never raises.
    claimed = request.headers.get("x-device-id") if request is not None else None
    emit_hardware_alert(SessionLocal, KIND_DEVICE_AUTH_FAILURE, device_id=claimed)


def authenticate_request(request: Request) -> None:
    method = request.method.upper()
    route = (method, request.url.path)

    if route in PUBLIC_AUTH_ROUTES:
        return

    if route in DEVICE_INGESTION_ROUTES:
        device_id = request.headers.get("x-device-id")
        supplied_token = request.headers.get("x-device-token")
        if not device_id or not supplied_token:
            _alarm_device_auth_failure(request)
            raise _unauthorized("Device credentials are required.")

        credentials = _device_credentials()
        configured = credentials.get(device_id)
        if configured is None or not hmac.compare_digest(
            supplied_token,
            configured["token"],
        ):
            _alarm_device_auth_failure(request)
            raise _unauthorized("Invalid device credentials.")

        db = SessionLocal()
        try:
            device = (
                db.query(IoMTDevice)
                .filter(IoMTDevice.device_id == device_id)
                .first()
            )
            worker = (
                db.query(HealthcareWorker)
                .filter(HealthcareWorker.actor_id == configured["actor_id"])
                .first()
            )
            if device is None or worker is None:
                _alarm_device_auth_failure(request)
                raise _unauthorized("Invalid device credentials.")
            if not device.authorized or not worker.authorized:
                _alarm_device_auth_failure(request)
                raise HTTPException(
                    status_code=403,
                    detail="Device or assigned worker is disabled.",
                )
            request.state.authenticated_principal = AuthenticatedDevice(
                device_id=device.device_id,
                actor_id=worker.actor_id,
            )
        finally:
            db.close()
        return

    authorization = request.headers.get("authorization", "")
    scheme, separator, token = authorization.partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise _unauthorized()

    try:
        actor_id = get_actor_id_from_access_token(token.strip())
    except InvalidAccessToken as exc:
        raise _unauthorized("Invalid or expired access token.") from exc
    except RuntimeError as exc:
        raise _service_unavailable() from exc

    db = SessionLocal()
    try:
        worker = (
            db.query(HealthcareWorker)
            .filter(HealthcareWorker.actor_id == actor_id)
            .first()
        )
        if worker is None:
            raise _unauthorized("Invalid or expired access token.")
        if not worker.authorized:
            raise HTTPException(status_code=403, detail="Account is disabled.")

        request.state.authenticated_principal = {
            "actor_id": worker.actor_id,
            "role": worker.role,
        }
    finally:
        db.close()


def get_current_worker(request: Request) -> dict[str, str]:
    principal = getattr(request.state, "authenticated_principal", None)
    if not isinstance(principal, dict):
        raise _unauthorized()
    return principal


def get_current_device(request: Request) -> AuthenticatedDevice:
    principal = getattr(request.state, "authenticated_principal", None)
    if not isinstance(principal, AuthenticatedDevice):
        raise HTTPException(
            status_code=403,
            detail="A device credential is required for this operation.",
        )
    return principal


def require_roles(*allowed_roles: str) -> Callable:
    normalized_roles = {role.upper() for role in allowed_roles}

    def authorize(
        worker: dict[str, str] = Depends(get_current_worker),
    ) -> dict[str, str]:
        if worker["role"].upper() not in normalized_roles:
            raise HTTPException(
                status_code=403,
                detail="Insufficient permissions.",
            )
        return worker

    return authorize


def require_patient_record_access(
    worker: dict[str, str] = Depends(get_current_worker),
) -> dict[str, str]:
    """Allow administrators and the designated patient-record doctor to read records."""
    role = worker.get("role")
    is_admin = isinstance(role, str) and role.upper() == "ADMIN"
    is_designated_doctor = (
        worker.get("actor_id") == PATIENT_RECORD_DOCTOR_ID
        and role == "doctor"
    )
    if not (is_admin or is_designated_doctor):
        raise HTTPException(
            status_code=403,
            detail="Insufficient permissions.",
        )
    return worker
