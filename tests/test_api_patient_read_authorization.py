import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class PatientReadAuthorizationTests(unittest.TestCase):
    def test_patient_data_allows_admin_and_hcw001_doctor_after_totp(self):
        script = r"""
import asyncio
import base64
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pyotp

from api.auth import JWT_AUDIENCE, JWT_ISSUER, hash_password
from api.totp import encrypt_totp_secret
from config.database import Base, SessionLocal, engine
from models.healthcare import (
    BlockchainTransaction,
    HealthcareWorker,
    Patient,
    SecurityEvent,
    SensorReading,
)

workers = (
    (
        "HCW001",
        "trusted-doctor",
        "doctor",
        "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
    ),
    (
        "OTHER_DOCTOR",
        "other-doctor",
        "doctor",
        "KRSXG5DSNFXGOIDBKRSXG5DSNFXGOIDB",
    ),
    (
        "AUTH_ADMIN",
        "administrator",
        "ADMIN",
        "MFRGGZDFMZTWQ2LKMFRGGZDFMZTWQ2LK",
    ),
    (
        "AUTH_CLINICIAN",
        "clinician",
        "CLINICIAN",
        "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
    ),
)

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    for actor_id, username, role, secret in workers:
        db.add(
            HealthcareWorker(
                actor_id=actor_id,
                username=username,
                role=role,
                password_hash=hash_password("synthetic-test-password"),
                authorized=True,
                totp_enabled=True,
                totp_secret_envelope=encrypt_totp_secret(actor_id, secret),
            )
        )
    patient = Patient(patient_id="SYNTHETIC_PATIENT")
    db.add(patient)
    db.flush()
    db.add(
        SensorReading(
            patient_id=patient.patient_id,
            device_id="SYNTHETIC_DEVICE",
            actor_id="HCW001",
            temperature=36.5,
            heart_rate=72,
            recorded_at=datetime.now(timezone.utc),
        )
    )
    db.add(
        SecurityEvent(
            event_type="SYNTHETIC_SENSOR_EVENT",
            status="SUCCESS",
            actor_id="HCW001",
            device_id="SYNTHETIC_DEVICE",
            patient_id=patient.patient_id,
            blockchain_transaction_id="synthetic-transaction",
        )
    )
    db.add(
        BlockchainTransaction(
            transaction_id="synthetic-transaction",
            transaction_type="SENSOR_READING",
            transaction_hash="synthetic-hash",
            block_index=1,
            block_hash="synthetic-block-hash",
        )
    )
    db.commit()

Path("aes.key").write_bytes(
    base64.b64encode(b"0123456789abcdef0123456789abcdef")
)

from api.main import app

request_number = 0

def request(method, path, body=None, headers=None):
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
    client_host = f"198.51.100.{(request_number % 250) + 1}"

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
        "path": path.split("?", 1)[0],
        "raw_path": path.split("?", 1)[0].encode(),
        "query_string": (
            path.split("?", 1)[1].encode() if "?" in path else b""
        ),
        "root_path": "",
        "headers": request_headers,
        "server": ("testserver", 80),
        "client": (client_host, 12345),
    }
    asyncio.run(app(scope, receive, send))
    start = next(
        message for message in messages
        if message["type"] == "http.response.start"
    )
    response_body = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.response.body"
    )
    return (
        start["status"],
        json.loads(response_body) if response_body else None,
    )

def check(method, path, expected, body=None, headers=None):
    status, response = request(method, path, body, headers)
    assert status == expected, (method, path, status, response)
    return response

def login(username, secret):
    challenge = check("POST", "/auth/login", 200, {
        "username": username,
        "password": "synthetic-test-password",
    })
    assert challenge["challenge_type"] == "totp"
    assert "access_token" not in challenge
    result = check("POST", "/auth/totp/verify", 200, {
        "challenge_token": challenge["challenge_token"],
        "code": pyotp.TOTP(secret).now(),
    })
    return result["access_token"]

tokens = {
    actor_id: login(username, secret)
    for actor_id, username, _role, secret in workers
}

protected_routes = (
    ("GET", "/patients"),
    ("GET", "/patients/SYNTHETIC_PATIENT"),
    ("GET", "/sensor-readings"),
    ("GET", "/dashboard/summary"),
    ("GET", "/security-events"),
    ("GET", "/blockchain"),
    ("GET", "/blockchain/transactions"),
)
doctor_headers = {"Authorization": f"Bearer {tokens['HCW001']}"}
for method, path in protected_routes:
    response = check(method, path, 200, headers=doctor_headers)
    if path == "/patients":
        assert any(row["patient_id"] == "SYNTHETIC_PATIENT" for row in response)
    elif path == "/patients/SYNTHETIC_PATIENT":
        assert response["patient_id"] == "SYNTHETIC_PATIENT"
    elif path == "/sensor-readings":
        assert any(row["patient_id"] == "SYNTHETIC_PATIENT" for row in response)
    elif path == "/security-events":
        assert any(
            row["patient_id"] == "SYNTHETIC_PATIENT"
            for row in response
        )

admin_headers = {"Authorization": f"Bearer {tokens['AUTH_ADMIN']}"}
for method, path in protected_routes:
    check(method, path, 200, headers=admin_headers)
check("GET", "/notifications", 200, headers=admin_headers)

with SessionLocal() as db:
    db.query(HealthcareWorker).filter_by(actor_id="HCW001").update(
        {"role": "ADMIN"}
    )
    db.commit()
for method, path in protected_routes:
    check(method, path, 200, headers=doctor_headers)

for actor_id in ("OTHER_DOCTOR", "AUTH_CLINICIAN"):
    headers = {"Authorization": f"Bearer {tokens[actor_id]}"}
    for method, path in protected_routes:
        status, response = request(method, path, headers=headers)
        assert status == 403, (actor_id, path, status, response)
        assert response == {"detail": "Insufficient permissions."}
        assert "SYNTHETIC_PATIENT" not in json.dumps(response)

for headers in (
    {},
    {"Authorization": "Bearer invalid-token"},
):
    for method, path in protected_routes:
        status, response = request(method, path, headers=headers)
        assert status == 401, (path, status, response)
        assert "SYNTHETIC_PATIENT" not in json.dumps(response)

expired = jwt.encode({
    "sub": "HCW001",
    "iat": datetime.now(timezone.utc) - timedelta(hours=1),
    "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
    "iss": JWT_ISSUER,
    "aud": JWT_AUDIENCE,
    "token_use": "access",
}, os.environ["JWT_SECRET"], algorithm="HS256")
for method, path in protected_routes:
    status, response = request(
        method,
        path,
        headers={"Authorization": f"Bearer {expired}"},
    )
    assert status == 401, (path, status, response)
    assert "SYNTHETIC_PATIENT" not in json.dumps(response)

forged_claims = jwt.encode({
    "sub": "AUTH_CLINICIAN",
    "actor_id": "HCW001",
    "role": "doctor",
    "iat": datetime.now(timezone.utc),
    "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    "iss": JWT_ISSUER,
    "aud": JWT_AUDIENCE,
    "token_use": "access",
}, os.environ["JWT_SECRET"], algorithm="HS256")
for method, path in protected_routes:
    status, response = request(
        method,
        path + "?actor_id=HCW001",
        headers={
            "Authorization": f"Bearer {forged_claims}",
            "X-Actor-ID": "HCW001",
        },
    )
    assert status == 403, (path, status, response)
    assert "SYNTHETIC_PATIENT" not in json.dumps(response)

print("PASS: admin and designated-doctor access, TOTP, token validation, and alternate routes")
"""
        with tempfile.TemporaryDirectory(
            prefix="healthcare-patient-read-auth-"
        ) as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'auth.sqlite'}",
                    "IDENTITY_KEY_DIR": str(temp_path / "identity_keys"),
                    "JWT_SECRET": "synthetic-read-auth-jwt-secret-0123456789",
                    "TOTP_ENCRYPTION_KEY_ID": "test-v1",
                    "TOTP_ENCRYPTION_KEYS": (
                        '{"test-v1":"MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}'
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
