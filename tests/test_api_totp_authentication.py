import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ApiTotpAuthenticationTests(unittest.TestCase):
    def test_totp_challenges_enrollment_replay_and_rate_limits(self):
        script = r"""
import asyncio
import base64
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pyotp

from api.auth import JWT_AUDIENCE, JWT_ISSUER, decode_pre_auth_token, hash_password
from api.totp import encrypt_totp_secret
from config.database import Base, SessionLocal, engine
from models.healthcare import (
    AuthenticationChallenge,
    AuthenticationRateLimit,
    HealthcareWorker,
)

ADMIN_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
CLINICIAN_SECRET = "KRSXG5DSNFXGOIDBKRSXG5DSNFXGOIDB"

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    db.add_all([
        HealthcareWorker(
            actor_id="TOTP_ADMIN",
            username="totp-admin",
            role="ADMIN",
            password_hash=hash_password("test-admin-password"),
            authorized=True,
            totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret(
                "TOTP_ADMIN", ADMIN_SECRET
            ),
        ),
        HealthcareWorker(
            actor_id="TOTP_CLINICIAN",
            username="totp-clinician",
            role="CLINICIAN",
            password_hash=hash_password("test-clinician-password"),
            authorized=True,
            totp_enabled=True,
            totp_secret_envelope=encrypt_totp_secret(
                "TOTP_CLINICIAN", CLINICIAN_SECRET
            ),
        ),
        HealthcareWorker(
            actor_id="TOTP_NEW",
            username="totp-new",
            role="CLINICIAN",
            password_hash=hash_password("test-new-password"),
            authorized=True,
            totp_enabled=False,
        ),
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
    host = client_host or f"198.18.0.{(request_number % 250) + 1}"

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

def start_login(username="totp-admin", password="test-admin-password"):
    return check("POST", "/auth/login", 200, {
        "username": username, "password": password,
    })

def verify(challenge, code, expected, client_host=None):
    return check("POST", "/auth/totp/verify", expected, {
        "challenge_token": challenge,
        "code": code,
    }, client_host=client_host)

def clear_rate_limits():
    with SessionLocal() as db:
        db.query(AuthenticationRateLimit).delete()
        db.commit()

def wrong_code(secret):
    totp = pyotp.TOTP(secret)
    now = datetime.now(timezone.utc).timestamp()
    valid = {
        totp.generate_otp(int(now // 30) + offset)
        for offset in (-1, 0, 1)
        if int(now // 30) + offset >= 0
    }
    for value in range(1_000_000):
        candidate = f"{value:06d}"
        if candidate not in valid:
            return candidate
    raise AssertionError("Could not construct an invalid TOTP test code.")

admin_code = pyotp.TOTP(ADMIN_SECRET).now()
challenge = start_login()
assert challenge["challenge_type"] == "totp"
assert "access_token" not in challenge
check("GET", "/patients", 401, headers={
    "Authorization": f"Bearer {challenge['challenge_token']}",
})

invalid_code_challenge = start_login()
verify(invalid_code_challenge["challenge_token"], wrong_code(ADMIN_SECRET), 401)
valid_code = pyotp.TOTP(ADMIN_SECRET).now()
access = verify(
    invalid_code_challenge["challenge_token"],
    valid_code,
    200,
)
assert access["token_type"] == "bearer" and access["expires_in"] == 900
verify(invalid_code_challenge["challenge_token"], valid_code, 401)

clear_rate_limits()
replay_challenge = start_login()
verify(replay_challenge["challenge_token"], admin_code, 401)

clear_rate_limits()
attempt_challenge = start_login()
for _ in range(5):
    verify(
        attempt_challenge["challenge_token"],
        wrong_code(ADMIN_SECRET),
        401,
    )
verify(
    attempt_challenge["challenge_token"],
    pyotp.TOTP(ADMIN_SECRET).now(),
    401,
)

clear_rate_limits()
expired = jwt.encode({
    "sub": "TOTP_ADMIN",
    "token_use": "pre_auth",
    "purpose": "totp",
    "jti": "expired-test-challenge",
    "iat": datetime.now(timezone.utc) - timedelta(minutes=5),
    "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
    "iss": JWT_ISSUER,
    "aud": JWT_AUDIENCE,
}, os.environ["JWT_SECRET"], algorithm="HS256")
check("POST", "/auth/totp/verify", 401, {
    "challenge_token": expired, "code": "000000",
})
check("POST", "/auth/totp/verify", 401, {
    "challenge_token": "not-a-jwt", "code": "000000",
})
database_expired_challenge = start_login()
challenge_id = decode_pre_auth_token(
    database_expired_challenge["challenge_token"]
)["jti"]
with SessionLocal() as db:
    db.query(AuthenticationChallenge).filter_by(
        challenge_id=challenge_id
    ).update({
        "expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)
    })
    db.commit()
verify(
    database_expired_challenge["challenge_token"],
    pyotp.TOTP(ADMIN_SECRET).now(),
    401,
)

for attempt in range(10):
    check("POST", "/auth/login", 401, {
        "username": "rate-test-user", "password": "test-wrong-password",
    }, client_host=f"203.0.113.{attempt + 1}")
check("POST", "/auth/login", 429, {
    "username": "rate-test-user", "password": "test-wrong-password",
}, client_host="203.0.113.50")

admin_token = access["access_token"]
admin_headers = {"Authorization": f"Bearer {admin_token}"}
enrollment = check(
    "POST",
    "/auth/admin/workers/TOTP_NEW/totp/enrollment",
    200,
    headers=admin_headers,
)
uri = pyotp.parse_uri(enrollment["provisioning_uri"])
assert uri.issuer == "Healthcare IoMT Security"
new_secret = uri.secret
with SessionLocal() as db:
    new_worker = db.query(HealthcareWorker).filter_by(actor_id="TOTP_NEW").one()
    assert new_worker.totp_enabled is False
    assert new_worker.totp_secret_envelope is None
    assert new_worker.totp_pending_secret_envelope != new_secret

new_login = start_login("totp-new", "test-new-password")
assert new_login["challenge_type"] == "enroll"
new_access = verify(
    new_login["challenge_token"],
    pyotp.TOTP(new_secret).now(),
    200,
)
with SessionLocal() as db:
    new_worker = db.query(HealthcareWorker).filter_by(actor_id="TOTP_NEW").one()
    assert new_worker.totp_enabled is True
    assert new_worker.totp_pending_secret_envelope is None
    assert new_worker.totp_secret_envelope != new_secret
check(
    "GET",
    "/patients",
    403,
    headers={"Authorization": f"Bearer {new_access['access_token']}"},
)

clinician_login = start_login("totp-clinician", "test-clinician-password")
clinician_access = verify(
    clinician_login["challenge_token"],
    pyotp.TOTP(CLINICIAN_SECRET).now(),
    200,
)
check(
    "POST",
    "/auth/admin/workers/TOTP_NEW/totp/enrollment",
    403,
    headers={"Authorization": f"Bearer {clinician_access['access_token']}"},
)
check(
    "POST",
    "/auth/totp/enrollment",
    200,
    headers={"Authorization": f"Bearer {clinician_access['access_token']}"},
)

tamper_challenge = start_login()
with SessionLocal() as db:
    worker = db.query(HealthcareWorker).filter_by(actor_id="TOTP_ADMIN").one()
    original_envelope = worker.totp_secret_envelope
    worker.totp_secret_envelope = '{"version":1,"algorithm":"AES-256-GCM"}'
    db.commit()
check(
    "POST",
    "/auth/totp/verify",
    503,
    {
        "challenge_token": tamper_challenge["challenge_token"],
        "code": pyotp.TOTP(ADMIN_SECRET).now(),
    },
)
with SessionLocal() as db:
    db.query(HealthcareWorker).filter_by(actor_id="TOTP_ADMIN").update(
        {"totp_secret_envelope": original_envelope}
    )
    db.commit()

missing_key_challenge = start_login()
saved_keys = os.environ.pop("TOTP_ENCRYPTION_KEYS")
try:
    verify(
        missing_key_challenge["challenge_token"],
        pyotp.TOTP(ADMIN_SECRET).now(),
        503,
    )
finally:
    os.environ["TOTP_ENCRYPTION_KEYS"] = saved_keys

with SessionLocal() as db:
    db.query(HealthcareWorker).filter_by(actor_id="TOTP_NEW").update(
        {"last_totp_counter": None}
    )
    db.commit()
concurrent_challenges = [
    start_login("totp-new", "test-new-password"),
    start_login("totp-new", "test-new-password"),
]
concurrent_code = pyotp.TOTP(new_secret).now()
with ThreadPoolExecutor(max_workers=2) as executor:
    concurrent_results = list(executor.map(
        lambda item: request(
            "POST",
            "/auth/totp/verify",
            {
                "challenge_token": item[0]["challenge_token"],
                "code": concurrent_code,
            },
            client_host=item[1],
        )[0],
        zip(concurrent_challenges, ("203.0.113.201", "203.0.113.202")),
    ))
assert sorted(concurrent_results) == [200, 401], concurrent_results

print("PASS: staged TOTP login, enrollment, expiry, attempt limits, replay, and encrypted secret failures")
"""
        with tempfile.TemporaryDirectory(prefix="healthcare-totp-test-") as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'totp.sqlite'}",
                    "IDENTITY_KEY_DIR": str(temp_path / "identity_keys"),
                    "JWT_SECRET": "test-only-jwt-secret-value-0123456789",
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
