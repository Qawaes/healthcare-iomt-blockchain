import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ApiAuthenticationTests(unittest.TestCase):
    def test_routes_roles_and_device_identity(self):
        script = r"""
import asyncio
import base64
import json
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

import jwt
import pyotp

from api.auth import JWT_AUDIENCE, JWT_ISSUER, hash_password
from api.totp import encrypt_totp_secret
from config.database import Base, SessionLocal, engine
from models.healthcare import HealthcareWorker, IoMTDevice, Patient

ADMIN_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
CLINICIAN_SECRET = "KRSXG5DSNFXGOIDBKRSXG5DSNFXGOIDB"
DISABLED_SECRET = "MFRGGZDFMZTWQ2LKMFRGGZDFMZTWQ2LK"

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    db.add_all([
        HealthcareWorker(
            actor_id="AUTH_ADMIN",
            username="admin",
            role="ADMIN",
            password_hash=hash_password("test-admin-password"),
            authorized=True,
            totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret("AUTH_ADMIN", ADMIN_SECRET),
        ),
        HealthcareWorker(
            actor_id="AUTH_CLINICIAN",
            username="clinician",
            role="CLINICIAN",
            password_hash=hash_password("test-clinician-password"),
            authorized=True,
            totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret(
                "AUTH_CLINICIAN", CLINICIAN_SECRET
            ),
        ),
        HealthcareWorker(
            actor_id="AUTH_DISABLED",
            username="disabled",
            role="CLINICIAN",
            password_hash=hash_password("test-disabled-password"),
            authorized=False,
            totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret(
                "AUTH_DISABLED", DISABLED_SECRET
            ),
        ),
        IoMTDevice(device_id="AUTH_DEVICE", device_type="TEST", authorized=True),
        IoMTDevice(
            device_id="AUTH_DISABLED_DEVICE",
            device_type="TEST",
            authorized=False,
        ),
        Patient(patient_id="AUTH_PATIENT"),
    ])
    db.commit()

Path("aes.key").write_bytes(
    base64.b64encode(b"0123456789abcdef0123456789abcdef")
)

from api.main import app

request_number = 0

def request(method, path, body=None, headers=None, client_host=None):
    global request_number
    request_number += 1
    payload = b"" if body is None else json.dumps(body).encode()
    request_headers = [(b"host", b"testserver")]
    if body is not None:
        request_headers.extend([
            (b"content-type", b"application/json"),
            (b"content-length", str(len(payload)).encode()),
        ])
    for name, value in (headers or {}).items():
        request_headers.append((name.lower().encode(), value.encode()))
    host = client_host or f"198.51.100.{(request_number % 250) + 1}"

    messages = []
    received = False

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": request_headers,
        "server": ("testserver", 80),
        "client": (host, 12345),
    }
    asyncio.run(app(scope, receive, send))
    start = next(item for item in messages if item["type"] == "http.response.start")
    response_body = b"".join(
        item.get("body", b"")
        for item in messages
        if item["type"] == "http.response.body"
    )
    return start["status"], json.loads(response_body) if response_body else None

def check(method, path, expected, body=None, headers=None, client_host=None):
    status, response = request(method, path, body, headers, client_host)
    assert status == expected, (method, path, status, response)
    return response

def login(username, password, secret):
    challenge = check("POST", "/auth/login", 200, {
        "username": username, "password": password,
    })
    assert challenge["challenge_type"] == "totp"
    assert "access_token" not in challenge
    pre_auth_header = {"Authorization": f"Bearer {challenge['challenge_token']}"}
    check("GET", "/patients", 401, headers=pre_auth_header)
    result = check("POST", "/auth/totp/verify", 200, {
        "challenge_token": challenge["challenge_token"],
        "code": pyotp.TOTP(secret).now(),
    })
    with SessionLocal() as db:
        db.query(HealthcareWorker).filter_by(username=username).update(
            {"last_totp_counter": None}
        )
        db.commit()
    return result["access_token"]

protected = [
    ("GET", "/", None),
    ("POST", "/auth/totp/enrollment", None),
    ("POST", "/auth/admin/workers/TOTP_NEW/totp/enrollment", None),
    ("GET", "/patients", None),
    ("POST", "/patients", {"patient_id": "P2"}),
    ("GET", "/patients/AUTH_PATIENT", None),
    ("POST", "/healthcare-workers", {
        "actor_id": "NEW_WORKER", "username": "new-worker", "role": "CLINICIAN",
        "password": "test-new-worker-password",
    }),
    ("GET", "/healthcare-workers", None),
    ("POST", "/devices", {"device_id": "NEW_DEVICE", "device_type": "TEST"}),
    ("GET", "/devices", None),
    ("GET", "/devices/AUTH_DEVICE", None),
    ("PATCH", "/devices/AUTH_DEVICE/authorization", {"authorized": False}),
    ("GET", "/blockchain", None),
    ("POST", "/blockchain/verify", None),
    ("GET", "/sensor-readings", None),
    ("POST", "/sensor-readings", {
        "patient_id": "AUTH_PATIENT", "device_id": "AUTH_DEVICE",
        "actor_id": "AUTH_CLINICIAN", "temperature": 36.5,
    }),
    ("POST", "/security-events", {
        "event_type": "TEST", "status": "OK", "actor_id": "AUTH_CLINICIAN",
        "role": "CLINICIAN", "device_id": "AUTH_DEVICE", "temperature": 36.5,
    }),
    ("GET", "/security-events", None),
    ("GET", "/dashboard/summary", None),
    ("GET", "/ids/stats", None),
    ("GET", "/blockchain/status", None),
    ("GET", "/blockchain/transactions", None),
    ("GET", "/system/health", None),
    ("GET", "/system/logs", None),
    ("GET", "/security-activity", None),
    ("GET", "/notifications", None),
]
for method, path, body in protected:
    check(method, path, 401, body)

check("POST", "/auth/login", 401, {
    "username": "admin", "password": "wrong-test-password",
})
check("POST", "/auth/login", 401, {
    "username": "missing", "password": "test-admin-password",
})
check("POST", "/auth/login", 403, {
    "username": "disabled", "password": "test-disabled-password",
})
check("POST", "/auth/login", 422, {
    "username": "admin", "password": "short",
})

admin_headers = {
    "Authorization": f"Bearer {login('admin', 'test-admin-password', ADMIN_SECRET)}"
}
clinician_headers = {
    "Authorization": f"Bearer {login(
        'clinician', 'test-clinician-password', CLINICIAN_SECRET
    )}"
}
for path in (
    "/dashboard/summary",
    "/patients",
    "/security-events",
    "/blockchain/transactions",
    "/notifications",
):
    check("GET", path, 200, headers=admin_headers)
check("POST", "/healthcare-workers", 403, {
    "actor_id": "DENIED_WORKER", "username": "denied", "role": "CLINICIAN",
    "password": "test-denied-password",
}, clinician_headers)
check("POST", "/devices", 403, {
    "device_id": "DENIED_DEVICE", "device_type": "TEST",
}, clinician_headers)

expired = jwt.encode({
    "sub": "AUTH_ADMIN",
    "iat": datetime.now(timezone.utc) - timedelta(hours=1),
    "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
    "iss": JWT_ISSUER,
    "aud": JWT_AUDIENCE,
    "token_use": "access",
}, os.environ["JWT_SECRET"], algorithm="HS256")
check("GET", "/patients", 401, headers={"Authorization": f"Bearer {expired}"})
check("GET", "/patients", 401, headers={"Authorization": "Bearer invalid"})

device_headers = {
    "X-Device-ID": "AUTH_DEVICE",
    "X-Device-Token": "device-test-token-0123456789-abcdefgh",
}
reading = {
    "patient_id": "AUTH_PATIENT", "device_id": "AUTH_DEVICE",
    "actor_id": "AUTH_CLINICIAN", "temperature": 36.5,
}
check("POST", "/sensor-readings", 200, reading, device_headers)
check("POST", "/sensor-readings", 403, {
    **reading, "device_id": "SOME_OTHER_DEVICE",
}, device_headers)
check("POST", "/sensor-readings", 403, {
    **reading, "actor_id": "AUTH_ADMIN",
}, device_headers)
check("POST", "/sensor-readings", 401, reading, admin_headers)
check("POST", "/sensor-readings", 401, reading, {
    "X-Device-ID": "AUTH_DEVICE",
    "X-Device-Token": "wrong-device-test-token-012345",
})
check("POST", "/sensor-readings", 403, {
    **reading, "device_id": "AUTH_DISABLED_DEVICE",
}, {
    "X-Device-ID": "AUTH_DISABLED_DEVICE",
    "X-Device-Token": "disabled-device-token-0123456789-abcdef",
})
check("POST", "/security-events", 200, {
    "event_type": "TEST_EVENT", "status": "OK",
    "actor_id": "AUTH_CLINICIAN", "role": "CLINICIAN",
    "device_id": "AUTH_DEVICE", "temperature": 36.5,
}, device_headers)

with SessionLocal() as db:
    db.query(HealthcareWorker).filter_by(actor_id="AUTH_CLINICIAN").update(
        {"authorized": False}
    )
    db.commit()
check("GET", "/patients", 403, headers=clinician_headers)

print("PASS: TOTP login, protected routes, role checks, token expiry, and device identity")
"""
        with tempfile.TemporaryDirectory(prefix="healthcare-auth-test-") as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'auth.sqlite'}",
                    "IDENTITY_KEY_DIR": str(temp_path / "identity_keys"),
                    "JWT_SECRET": "test-only-jwt-secret-value-0123456789",
                    "TOTP_ENCRYPTION_KEY_ID": "test-v1",
                    "TOTP_ENCRYPTION_KEYS": (
                        '{"test-v1":"MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}'
                    ),
                    "IOMT_DEVICE_CREDENTIALS": (
                        '{"AUTH_DEVICE":{"token":"device-test-token-0123456789-abcdefgh",'
                        '"actor_id":"AUTH_CLINICIAN"},'
                        '"AUTH_DISABLED_DEVICE":{"token":"disabled-device-token-0123456789-abcdef",'
                        '"actor_id":"AUTH_CLINICIAN"}}'
                    ),
                    "PYTHONPATH": str(PROJECT_ROOT),
                }
            )
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=temp_path,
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
