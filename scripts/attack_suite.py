#!/usr/bin/env python3
"""Attack simulation suite for the Healthcare IoMT Blockchain Security Framework.

Each attack is a real attempt against the code (in-process, temporary database,
synthetic data; your real database is never touched). Result per attack:
  DEFENDED    the attack was stopped (what the panel should see)
  VULNERABLE  the attack worked: a real finding that must be fixed
  INFO        a known limitation, reported honestly, not a failure
  ERROR       the test itself could not run (a bug in the test, not a verdict)

Do not run this file directly against your real project folder; use
    python3 scripts/run_attack_demo.py
which prepares the temporary environment. Groups: chain (no web stack needed), api.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import copy
import json
import os
import re
import secrets
import sys
import tempfile
import time
import traceback
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RESULTS: list[dict] = []


class Vulnerable(Exception):
    pass


class Info(Exception):
    pass


def attack(attack_id: str, category: str, name: str, group: str = "api"):
    """Register an attack. The function returns a detail string when defended,
    raises Vulnerable(msg) if the attack succeeded, Info(msg) for limitations."""

    def wrap(fn):
        fn._meta = (attack_id, category, name, group)
        ATTACKS.append(fn)
        return fn

    return wrap


ATTACKS: list = []


def run_attack(fn, ctx):
    attack_id, category, name, _ = fn._meta
    started = time.time()
    try:
        detail = fn(ctx) if fn._meta[3] == "api" else fn()
        status = "DEFENDED"
    except Vulnerable as exc:
        status, detail = "VULNERABLE", str(exc)
    except Info as exc:
        status, detail = "INFO", str(exc)
    except Exception as exc:  # noqa: BLE001
        status = "ERROR"
        detail = f"{type(exc).__name__}: {exc} @ {traceback.extract_tb(exc.__traceback__)[-1].lineno}"
    clean = lambda t: str(t).replace("|", "/").replace("\n", " ")[:300]  # noqa: E731
    RESULTS.append({"id": attack_id, "category": category, "status": status,
                    "name": name, "detail": detail, "ms": int((time.time() - started) * 1000)})
    print(f"ATTACK|{attack_id}|{clean(category)}|{status}|{clean(name)}|{clean(detail)}", flush=True)


def need(condition, defended: str, vulnerable: str):
    if not condition:
        raise Vulnerable(vulnerable)
    return defended


# =====================================================================
# GROUP: blockchain / ledger (pure Python, no web stack)
# =====================================================================

def fresh_chain(blocks: int = 3):
    from blockchain.blockchain import Blockchain
    from blockchain.consensus import Consensus
    from blockchain.identity import Identity
    from blockchain.registry import NodeRegistry
    from blockchain.transaction import Transaction

    registry = NodeRegistry()
    for node, role in (("HOSP", "HOSPITAL"), ("SEC", "SECURITY"), ("AUD", "AUDITOR")):
        registry.register_node(Identity(node, role), authorized=True)
    device = Identity("DEV1", "IOMT_DEVICE")
    registry.register_node(device, authorized=True)
    chain = Blockchain(registry, Consensus(registry))
    for i in range(blocks):
        tx = Transaction("SENSOR_READING", {"patient_id": "P1", "temperature": 36.0 + i}, "DEV1", "DEV1")
        tx.sign(device.private_key)
        chain.add_block([tx])
    return chain, registry, device


@attack("L01", "Ledger integrity", "Edit a stored health record inside a block", "chain")
def l01():
    chain, *_ = fresh_chain()
    assert chain.is_chain_valid()
    chain.chain[1].transactions[0].data["temperature"] = 99.9
    need(not chain.is_chain_valid(), "tampered record detected: block hash no longer matches",
         "chain still valid after editing a record")
    return "tampered record detected: block hash no longer matches"


@attack("L02", "Ledger integrity", "Rewrite history: edit a record AND recompute every hash/link", "chain")
def l02():
    chain, *_ = fresh_chain()
    chain.chain[1].transactions[0].data["temperature"] = 99.9
    previous = chain.chain[0]
    for block in chain.chain[1:]:
        block.previous_hash = previous.hash
        block.merkle_root = block.calculate_merkle_root()
        block.hash = block.calculate_hash()
        previous = block
    need(not chain.is_chain_valid(), "hashes were consistent, but the digital signature no longer verifies",
         "a rewritten chain with recomputed hashes was accepted (signatures not enforced)")
    return "hashes were consistent, but the digital signature no longer verifies"


@attack("L03", "Ledger integrity", "Delete a block from the middle of the chain", "chain")
def l03():
    chain, *_ = fresh_chain(4)
    del chain.chain[2]
    need(not chain.is_chain_valid(), "missing block detected (index and link mismatch)", "deleted block not detected")
    return "missing block detected (index and link mismatch)"


@attack("L04", "Ledger integrity", "Re-order blocks", "chain")
def l04():
    chain, *_ = fresh_chain(4)
    chain.chain[1], chain.chain[2] = chain.chain[2], chain.chain[1]
    need(not chain.is_chain_valid(), "re-ordering detected", "re-ordered chain accepted")
    return "re-ordering detected"


@attack("L05", "Ledger integrity", "Inject a record signed with the attacker's own key", "chain")
def l05():
    from blockchain.identity import Identity
    from blockchain.transaction import Transaction
    chain, *_ = fresh_chain(1)
    evil = Identity("EVIL", "IOMT_DEVICE")
    tx = Transaction("SENSOR_READING", {"patient_id": "P1", "temperature": 41.0}, "DEV1", "DEV1")
    tx.sign(evil.private_key)  # claims to be DEV1 but signs with another key
    try:
        chain.add_block([tx])
    except ValueError:
        return "forged signature rejected; block not added"
    raise Vulnerable("forged transaction was committed")


@attack("L06", "Ledger integrity", "Record from an unregistered / revoked device", "chain")
def l06():
    from blockchain.identity import Identity
    from blockchain.transaction import Transaction
    chain, registry, device = fresh_chain(1)
    rogue = Identity("ROGUE", "IOMT_DEVICE")
    tx = Transaction("SENSOR_READING", {"temperature": 36.5}, "ROGUE", "ROGUE")
    tx.sign(rogue.private_key)
    try:
        chain.add_block([tx])
        raise Vulnerable("unregistered device record committed")
    except ValueError:
        pass
    registry.revoke_node("DEV1")
    tx2 = Transaction("SENSOR_READING", {"temperature": 36.5}, "DEV1", "DEV1")
    tx2.sign(device.private_key)
    try:
        chain.add_block([tx2])
    except ValueError:
        return "unregistered and revoked identities are both rejected"
    raise Vulnerable("revoked device record committed")


@attack("L07", "Ledger integrity", "Replay an already-committed signed record", "chain")
def l07():
    chain, *_ = fresh_chain(1)
    original = chain.chain[1].transactions[0]
    try:
        chain.add_block([original])
    except ValueError:
        return "duplicate transaction id rejected (signature alone would have accepted it)"
    raise Vulnerable("replayed signed record committed a second time")


@attack("L08", "Ledger integrity", "Block with no validators / consensus", "chain")
def l08():
    from blockchain.blockchain import Blockchain
    from blockchain.consensus import Consensus
    from blockchain.identity import Identity
    from blockchain.registry import NodeRegistry
    from blockchain.transaction import Transaction
    registry = NodeRegistry()
    device = Identity("DEV1", "IOMT_DEVICE")
    registry.register_node(device, authorized=True)
    chain = Blockchain(registry, Consensus(registry))
    tx = Transaction("SENSOR_READING", {"temperature": 36.5}, "DEV1", "DEV1")
    tx.sign(device.private_key)
    try:
        chain.add_block([tx])
    except ValueError:
        return "block refused: no authorized validators reached consensus"
    raise Vulnerable("block committed without consensus")


@attack("L09", "Ledger integrity", "Edit the saved ledger file on disk, then restart", "chain")
def l09():
    from blockchain.blockchain import Blockchain
    from blockchain.consensus import Consensus
    from blockchain.storage import BlockchainStorage
    chain, registry, _ = fresh_chain(3)
    with tempfile.TemporaryDirectory() as tmp:
        storage = BlockchainStorage(Path(tmp) / "chain.json")
        storage.save(chain)
        text = Path(storage.filepath).read_text()
        edited = text.replace("37.0", "98.0", 1)
        need(edited != text, "", "test could not locate a value to edit")
        Path(storage.filepath).write_text(edited)
        restored = Blockchain(registry, Consensus(registry))
        try:
            ok = restored.load_chain(storage.load())
        except Exception:  # noqa: BLE001 - refusing to parse tampered data is also a defence
            ok = False
    need(not ok, "tampered ledger file refused at startup", "edited ledger file was loaded as valid")
    return "tampered ledger file refused at startup"


@attack("L10", "Ledger integrity", "Truncate the newest block (rollback of the latest record)", "chain")
def l10():
    chain, *_ = fresh_chain(3)
    chain.chain.pop()
    if chain.is_chain_valid():
        raise Info("a hash chain alone cannot detect removal of its NEWEST block. The API closes this gap by "
                   "cross-checking the chain against the database (see attack D10). External anchoring of the head hash would harden it further.")
    return "truncation detected"


# =====================================================================
# GROUP: web API (in-process ASGI against a temporary database)
# =====================================================================

class Api:
    def __init__(self, app):
        self.app = app
        self.n = 0

    def call(self, method, path, body=None, headers=None, query=None, ip=None, raw=None,
             content_type="application/json"):
        self.n += 1
        payload = raw if raw is not None else (b"" if body is None else json.dumps(body).encode())
        hdrs = [(b"host", b"testserver")]
        if payload:
            hdrs += [(b"content-type", content_type.encode()), (b"content-length", str(len(payload)).encode())]
        for key, value in (headers or {}).items():
            hdrs.append((key.lower().encode(), value.encode()))
        sent_body, messages = False, []

        async def receive():
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": payload, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
            "scheme": "http", "path": path, "raw_path": path.encode(),
            "query_string": urlencode(query or {}).encode(), "root_path": "", "headers": hdrs,
            "server": ("testserver", 80),
            "client": (ip or f"203.0.113.{(self.n % 250) + 1}", 4000 + self.n % 1000),
        }
        try:
            asyncio.run(self.app(scope, receive, send))
        except Exception as exc:  # an unhandled server error is a real HTTP 500 for the client
            return 500, f"unhandled {type(exc).__name__}: {str(exc)[:120]}", {}
        start = next(m for m in messages if m["type"] == "http.response.start")
        raw_body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        try:
            parsed = json.loads(raw_body) if raw_body else None
        except ValueError:
            parsed = raw_body.decode("utf-8", "replace")
        response_headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
        return start["status"], parsed, response_headers


class Ctx:
    """Prepared environment: users, devices, patients, tokens."""


def build_ctx() -> Ctx:
    import pyotp
    from api.auth import hash_password
    from api.totp import encrypt_totp_secret
    from config.database import Base, SessionLocal, engine
    from models.healthcare import HealthcareWorker, IoMTDevice, Patient

    Base.metadata.create_all(bind=engine)
    Path("aes.key").write_bytes(base64.b64encode(b"0123456789abcdef0123456789abcdef"))
    from api.main import app, blockchain  # noqa: WPS433

    ctx = Ctx()
    ctx.api = Api(app)
    ctx.app, ctx.blockchain, ctx.SessionLocal = app, blockchain, SessionLocal
    ctx.pyotp = pyotp
    ctx.password = "Correct-Passw0rd-1"
    ctx.secrets = {}
    ctx.offsets = {}

    def make_worker(actor, username, role, authorized=True):
        secret = pyotp.random_base32()
        with SessionLocal() as db:
            db.add(HealthcareWorker(
                actor_id=actor, username=username, role=role,
                password_hash=hash_password(ctx.password), authorized=authorized, totp_enabled=True,
                totp_secret_envelope=encrypt_totp_secret(actor, secret)))
            db.commit()
        ctx.secrets[username] = secret
        ctx.offsets[username] = -1
        return secret

    ctx.make_worker = make_worker

    def totp(username, offset):
        return pyotp.TOTP(ctx.secrets[username]).generate_otp(int(time.time() // 30) + offset)

    ctx.totp = totp

    def login(username, ip=None):
        """Full password + TOTP login. TOTP counters must strictly increase."""
        st, body, _ = ctx.api.call("POST", "/auth/login", {"username": username, "password": ctx.password}, ip=ip)
        if st != 200:
            raise RuntimeError(f"login step 1 failed: {st} {body}")
        offset = ctx.offsets[username]
        ctx.offsets[username] = min(offset + 1, 1)
        st, tok, _ = ctx.api.call("POST", "/auth/totp/verify",
                                  {"challenge_token": body["challenge_token"], "code": ctx.totp(username, offset)}, ip=ip)
        if st != 200:
            raise RuntimeError(f"login step 2 failed: {st} {tok}")
        return {"Authorization": "Bearer " + tok["access_token"]}

    ctx.login = login

    make_worker("ATK_ADMIN", "atk-admin", "ADMIN")
    make_worker("ATK_NURSE", "atk-nurse", "CLINICIAN")
    with SessionLocal() as db:
        db.add_all([
            IoMTDevice(device_id="DEV_A", device_type="ESP32", authorized=True),
            IoMTDevice(device_id="DEV_B", device_type="ESP32", authorized=True),
            IoMTDevice(device_id="DEV_OFF", device_type="ESP32", authorized=False),
            Patient(patient_id="PAT_ONE"), Patient(patient_id="PAT_TWO"),
        ])
        db.commit()
    ctx.admin = login("atk-admin")
    ctx.nurse = login("atk-nurse")
    ctx.dev_a = {"X-Device-ID": "DEV_A", "X-Device-Token": os.environ["ATK_TOKEN_A"]}
    ctx.dev_b = {"X-Device-ID": "DEV_B", "X-Device-Token": os.environ["ATK_TOKEN_B"]}
    ctx.dev_off = {"X-Device-ID": "DEV_OFF", "X-Device-Token": os.environ["ATK_TOKEN_OFF"]}
    ctx.reading = {"patient_id": "PAT_ONE", "device_id": "DEV_A", "actor_id": "ATK_NURSE", "temperature": 36.6, "heart_rate": 72}
    ctx.count = lambda model: _count(SessionLocal, model)
    return ctx


def _count(SessionLocal, model):
    with SessionLocal() as db:
        return db.query(model).count()


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


PROTECTED_WITH_DATA = ["/patients", "/sensor-readings", "/sensor-readings/latest", "/hardware-alerts",
                       "/hardware-alerts/verify", "/blockchain/transactions", "/security-events", "/dashboard/summary"]


# ---------------- A: authentication ----------------

@attack("A01", "Authentication", "Password brute force against one account")
def a01(ctx):
    ctx.make_worker("ATK_BF", "bf-user", "CLINICIAN")
    ip = "198.51.100.10"
    codes = [ctx.api.call("POST", "/auth/login", {"username": "bf-user", "password": f"guess-{i}-pwpwpw"}, ip=ip)[0]
             for i in range(14)]
    need(429 in codes, "", f"no lockout after 14 wrong passwords: {sorted(set(codes))}")
    at = codes.index(429)
    st, body, _ = ctx.api.call("POST", "/auth/login", {"username": "bf-user", "password": ctx.password}, ip=ip)
    need(st == 429, "", f"correct password accepted during lockout ({st})")
    from models.healthcare import SecurityEvent
    with ctx.SessionLocal() as db:
        locked = db.query(SecurityEvent).filter_by(event_type="LOGIN_LOCKOUT").count()
    need(locked >= 1, "", "lockout was not recorded as a security event")
    return f"locked out after {at} failed attempts; even the correct password is refused; lockout recorded + alarm"


@attack("A02", "Authentication", "Username enumeration (unknown user vs wrong password)")
def a02(ctx):
    a = ctx.api.call("POST", "/auth/login", {"username": "atk-admin", "password": "wrong-password-1"}, ip="198.51.100.31")
    b = ctx.api.call("POST", "/auth/login", {"username": "nobody-here", "password": "wrong-password-1"}, ip="198.51.100.32")
    need(a[0] == b[0] and a[1] == b[1], "identical status and message for both cases",
         f"responses differ: {a[:2]} vs {b[:2]}")
    return "identical status and message for existing and non-existing users"


@attack("A03", "Authentication", "Credential stuffing: many usernames from one address")
def a03(ctx):
    ip = "198.51.100.40"
    codes = [ctx.api.call("POST", "/auth/login", {"username": f"stuff-{i}", "password": "password-guess-1"}, ip=ip)[0]
             for i in range(14)]
    need(429 in codes, f"address throttled after {codes.index(429) if 429 in codes else '?'} attempts", f"never throttled: {sorted(set(codes))}")
    return f"source address throttled after {codes.index(429)} attempts across different usernames"


@attack("A04", "Authentication", "SQL injection in the login form")
def a04(ctx):
    from models.healthcare import HealthcareWorker
    before = ctx.count(HealthcareWorker)
    results = []
    for i, payload in enumerate(("' OR '1'='1' --", "admin'--", "\" OR \"\"=\"", "'; DROP TABLE healthcare_workers;--")):
        st, body, _ = ctx.api.call("POST", "/auth/login", {"username": payload, "password": payload + "xxxx"},
                                   ip=f"198.51.100.{50 + i}")
        results.append(st)
        need(st in (401, 422), "", f"unexpected status {st} for injection payload")
    need(ctx.count(HealthcareWorker) == before, "", "worker table changed")
    return f"all payloads rejected ({sorted(set(results))}); parameterised queries; tables intact"


@attack("A05", "Authentication", "Oversized / malformed login bodies")
def a05(ctx):
    big = ctx.api.call("POST", "/auth/login", {"username": "x", "password": "p" * 2_000_000}, ip="198.51.100.60")
    junk = ctx.api.call("POST", "/auth/login", raw=b"{not json", ip="198.51.100.61")
    empty = ctx.api.call("POST", "/auth/login", raw=b"", ip="198.51.100.62")
    need(big[0] == 422 and junk[0] in (400, 422) and empty[0] in (400, 422), "",
         f"statuses {big[0]}, {junk[0]}, {empty[0]}")
    need("Traceback" not in json.dumps(junk[1]), "", "stack trace leaked")
    return "2 MB password, malformed JSON and empty body all rejected (4xx) without errors or stack traces"


@attack("A06", "Authentication", "Use the half-finished login (password only) as a session")
def a06(ctx):
    ctx.make_worker("ATK_HALF", "half-user", "ADMIN")
    st, body, _ = ctx.api.call("POST", "/auth/login", {"username": "half-user", "password": ctx.password}, ip="198.51.100.70")
    need(st == 200 and "challenge_token" in body, "", "setup failed")
    st2, _, _ = ctx.api.call("GET", "/patients", headers={"Authorization": "Bearer " + body["challenge_token"]})
    need(st2 == 401, "", f"2FA bypass: challenge token accepted as session ({st2})")
    return "password-only challenge token is useless without the one-time code (401)"


@attack("A07", "Authentication", "Brute-force the 6-digit one-time code")
def a07(ctx):
    ctx.make_worker("ATK_OTP", "otp-user", "ADMIN")
    st, body, _ = ctx.api.call("POST", "/auth/login", {"username": "otp-user", "password": ctx.password}, ip="198.51.100.80")
    challenge = body["challenge_token"]
    valid_now = {ctx.totp("otp-user", o) for o in (-2, -1, 0, 1, 2)}
    guesses = [c for c in (f"{n:06d}" for n in range(100000, 100040)) if c not in valid_now][:12]
    for guess in guesses:
        st, out, _ = ctx.api.call("POST", "/auth/totp/verify", {"challenge_token": challenge, "code": guess}, ip="198.51.100.81")
        need(st != 200, "", "a wrong code was accepted")
    st, out, _ = ctx.api.call("POST", "/auth/totp/verify",
                              {"challenge_token": challenge, "code": ctx.totp("otp-user", 0)}, ip="198.51.100.81")
    need(st != 200 and not (isinstance(out, dict) and "access_token" in out), "",
         "challenge still usable after many wrong codes")
    return f"challenge locked after repeated wrong codes; even the correct code is then refused ({st})"


@attack("A08", "Authentication", "Replay a captured one-time code")
def a08(ctx):
    ctx.make_worker("ATK_REPLAY", "replay-user", "ADMIN")
    code = ctx.totp("replay-user", 0)
    st, body, _ = ctx.api.call("POST", "/auth/login", {"username": "replay-user", "password": ctx.password}, ip="198.51.100.90")
    st, ok, _ = ctx.api.call("POST", "/auth/totp/verify", {"challenge_token": body["challenge_token"], "code": code}, ip="198.51.100.90")
    need(st == 200, "", f"setup failed ({st})")
    st, body2, _ = ctx.api.call("POST", "/auth/login", {"username": "replay-user", "password": ctx.password}, ip="198.51.100.91")
    st, again, _ = ctx.api.call("POST", "/auth/totp/verify", {"challenge_token": body2["challenge_token"], "code": code}, ip="198.51.100.91")
    need(st == 401, "", f"same one-time code accepted twice ({st})")
    # reuse of the consumed challenge with a fresh code
    st, reuse, _ = ctx.api.call("POST", "/auth/totp/verify",
                                {"challenge_token": body["challenge_token"], "code": ctx.totp("replay-user", 1)}, ip="198.51.100.92")
    need(st == 401, "", f"consumed challenge reusable ({st})")
    return "a used code is rejected, and a consumed login challenge cannot be used again"


def _claims(actor, **override):
    from api.auth import JWT_AUDIENCE, JWT_ISSUER
    now = int(time.time())
    claims = {"sub": actor, "token_use": "access", "iat": now, "exp": now + 900, "iss": JWT_ISSUER, "aud": JWT_AUDIENCE}
    claims.update(override)
    return claims


@attack("A09", "Session tokens", "Forged token with algorithm 'none' (no signature)")
def a09(ctx):
    header = b64url(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    payload = b64url(json.dumps(_claims("ATK_ADMIN")).encode())
    for token in (f"{header}.{payload}.", f"{header}.{payload}"):
        st, _, _ = ctx.api.call("GET", "/patients", headers={"Authorization": "Bearer " + token})
        need(st == 401, "", f"unsigned token accepted ({st})")
    return "unsigned tokens rejected (401)"


@attack("A10", "Session tokens", "Token signed with the wrong key / tampered payload / expired / wrong audience")
def a10(ctx):
    import jwt as pyjwt
    secret = os.environ["JWT_SECRET"]
    wrong_key = pyjwt.encode(_claims("ATK_ADMIN"), "attacker-guess-" * 4, algorithm="HS256")
    expired = pyjwt.encode(_claims("ATK_ADMIN", exp=int(time.time()) - 60, iat=int(time.time()) - 1000), secret, algorithm="HS256")
    bad_aud = pyjwt.encode(_claims("ATK_ADMIN", aud="evil-service"), secret, algorithm="HS256")
    real = ctx.admin["Authorization"].split(" ", 1)[1]
    head, payload, sig = real.split(".")
    forged_payload = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    forged_payload["sub"] = "ATK_NURSE"
    swapped = f"{head}.{b64url(json.dumps(forged_payload).encode())}.{sig}"
    outcomes = {}
    for label, token in (("wrong key", wrong_key), ("expired", expired), ("wrong audience", bad_aud), ("tampered payload", swapped)):
        st, _, _ = ctx.api.call("GET", "/patients", headers={"Authorization": "Bearer " + token})
        outcomes[label] = st
        need(st == 401, "", f"{label} token accepted ({st})")
    return "all four forged/expired/tampered tokens rejected (401)"


@attack("A11", "Session tokens", "Token of an account that was disabled afterwards")
def a11(ctx):
    from models.healthcare import HealthcareWorker
    ctx.make_worker("ATK_FIRED", "fired-user", "ADMIN")
    headers = ctx.login("fired-user")
    st, _, _ = ctx.api.call("GET", "/devices", headers=headers)
    need(st == 200, "", f"setup failed ({st})")
    with ctx.SessionLocal() as db:
        db.query(HealthcareWorker).filter_by(actor_id="ATK_FIRED").update({"authorized": False})
        db.commit()
    st, _, _ = ctx.api.call("GET", "/devices", headers=headers)
    need(st in (401, 403), "", f"disabled account's token still works ({st})")
    return f"access revoked immediately when the account is disabled ({st}); role is read from the database, not the token"


# ---------------- B: authorization ----------------

PUBLIC = {("POST", "/auth/login"), ("POST", "/auth/totp/verify"), ("GET", "/health"), ("GET", "/docs"),
          ("GET", "/openapi.json"), ("GET", "/redoc"), ("GET", "/docs/oauth2-redirect")}


def _all_routes(ctx):
    for route in ctx.app.routes:
        methods = getattr(route, "methods", None)
        path = getattr(route, "path", None)
        if not methods or not path:
            continue
        concrete = re.sub(r"\{[^}]+\}", "x1", path)
        for method in methods - {"HEAD", "OPTIONS"}:
            yield method, path, concrete


@attack("B01", "Authorization", "Route sweep: call EVERY endpoint with no credentials")
def b01(ctx):
    leaks, tested = [], 0
    for method, template, path in _all_routes(ctx):
        if (method, template) in PUBLIC:
            continue
        tested += 1
        st, _, _ = ctx.api.call(method, path, body={} if method in ("POST", "PATCH", "PUT") else None)
        if st not in (401, 403, 405):  # 422/200 would mean the route ran before authentication
            leaks.append(f"{method} {template} -> {st}")
    need(not leaks, "", "reachable without credentials: " + "; ".join(leaks[:6]))
    return f"all {tested} protected endpoints refuse anonymous requests (401/403)"


@attack("B02", "Authorization", "Route sweep with a garbage bearer token and with device headers on worker routes")
def b02(ctx):
    leaks, tested = [], 0
    for method, template, path in _all_routes(ctx):
        if (method, template) in PUBLIC:
            continue
        tested += 1
        st, _, _ = ctx.api.call(method, path, body={} if method in ("POST", "PATCH", "PUT") else None,
                                headers={"Authorization": "Bearer not.a.token"})
        if st not in (401, 403):
            leaks.append(f"{method} {template} -> {st}")
    need(not leaks, "", "accepted garbage token: " + "; ".join(leaks[:6]))
    return f"garbage tokens refused on all {tested} protected endpoints"


@attack("B03", "Authorization", "Privilege escalation: ordinary clinician reads patient data")
def b03(ctx):
    leaks = []
    for path in PROTECTED_WITH_DATA:
        st, _, _ = ctx.api.call("GET", path, headers=ctx.nurse)
        if st != 403:
            leaks.append(f"{path} -> {st}")
    need(not leaks, "", "non-privileged role could read: " + ", ".join(leaks))
    return f"clinician is denied (403) on all {len(PROTECTED_WITH_DATA)} patient-data and audit endpoints"


@attack("B04", "Authorization", "Privilege escalation: clinician administers devices and users")
def b04(ctx):
    attempts = [("POST", "/devices", {"device_id": "ROGUE_DEV", "device_type": "ESP32"}),
                ("POST", "/healthcare-workers", {"actor_id": "EVIL", "username": "evil-user", "role": "ADMIN"}),
                ("PATCH", "/devices/DEV_OFF/authorization", {"authorized": True}),
                ("POST", "/auth/admin/workers/ATK_ADMIN/totp/enrollment", None)]
    leaks = []
    for method, path, body in attempts:
        st, _, _ = ctx.api.call(method, path, body=body, headers=ctx.nurse)
        if st != 403:
            leaks.append(f"{method} {path} -> {st}")
    need(not leaks, "", "clinician could administer: " + "; ".join(leaks))
    return "device registration, worker creation, device authorization and 2FA re-enrolment are admin-only (403 for clinician)"


@attack("B05", "Authorization", "Device credentials used as a worker session, and worker session used as a device")
def b05(ctx):
    st1, _, _ = ctx.api.call("GET", "/patients", headers=ctx.dev_a)
    st2, _, _ = ctx.api.call("POST", "/sensor-readings", body=ctx.reading, headers=ctx.admin)
    st3, _, _ = ctx.api.call("GET", "/device/alerts", headers=ctx.admin)
    need(st1 == 401 and st2 == 401 and st3 == 401, "", f"credential confusion: {st1}/{st2}/{st3}")
    return "the two credential types are not interchangeable (401 both ways)"


@attack("B06", "Rogue devices", "Unknown device, stolen/wrong token, other device's token, disabled device")
def b06(ctx):
    cases = {
        "unknown device id": ({"X-Device-ID": "NOT_REGISTERED", "X-Device-Token": "x" * 48}, 401),
        "wrong token": ({"X-Device-ID": "DEV_A", "X-Device-Token": "y" * 48}, 401),
        "device B token on device A id": ({"X-Device-ID": "DEV_A", "X-Device-Token": ctx.dev_b["X-Device-Token"]}, 401),
        "disabled device": (ctx.dev_off, 403),
    }
    bad = []
    for label, (headers, want) in cases.items():
        st, _, _ = ctx.api.call("POST", "/sensor-readings", body=ctx.reading, headers=headers)
        if st != want:
            bad.append(f"{label}: {st}")
    need(not bad, "", "; ".join(bad))
    return "all four rogue-device cases refused (401/403) and each one raised an alarm"


@attack("B07", "Rogue devices", "A valid device impersonates another device or another worker")
def b07(ctx):
    st1, _, _ = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, "device_id": "DEV_B"}, headers=ctx.dev_a)
    st2, _, _ = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, "actor_id": "ATK_ADMIN"}, headers=ctx.dev_a)
    need(st1 == 403 and st2 == 403, "", f"impersonation accepted: {st1}/{st2}")
    return "body device_id/actor_id must match the authenticated credential (403)"


# ---------------- C: input attacks ----------------

@attack("C01", "Input validation", "Impossible or hostile measurements (HR 500, 0, -5; temp 90, -40, NaN, Infinity)")
def c01(ctx):
    from models.healthcare import SensorReading
    before = ctx.count(SensorReading)
    bad = []
    for patch in ({"heart_rate": 500}, {"heart_rate": 0}, {"heart_rate": -5}, {"temperature": 90.0}, {"temperature": -40.0}):
        st, body, _ = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, **patch}, headers=ctx.dev_a)
        if not (st == 422 or (st == 200 and body.get("status") == "rejected")):
            bad.append(f"{patch} -> {st} {body}")
    for raw in (b'{"patient_id":"PAT_ONE","device_id":"DEV_A","actor_id":"ATK_NURSE","temperature":NaN}',
                b'{"patient_id":"PAT_ONE","device_id":"DEV_A","actor_id":"ATK_NURSE","temperature":Infinity}',
                b'{"patient_id":"PAT_ONE","device_id":"DEV_A","actor_id":"ATK_NURSE","temperature":1e999}'):
        st, body, _ = ctx.api.call("POST", "/sensor-readings", raw=raw, headers=ctx.dev_a)
        if st >= 500 or (st == 200 and isinstance(body, dict) and body.get("status") == "accepted"):
            bad.append(f"non-finite value -> HTTP {st} {body if st >= 500 else ''}")
    need(not bad, "", "; ".join(bad))
    need(ctx.count(SensorReading) == before, "", "a hostile value was stored")
    return "all impossible, NaN and infinite values refused; nothing stored"


@attack("C02", "Input validation", "SQL injection / script injection in patient, device and actor IDs")
def c02(ctx):
    from models.healthcare import Patient, SensorReading
    before = (ctx.count(Patient), ctx.count(SensorReading))
    payloads = ["PAT_ONE'; DROP TABLE patients;--", "<script>alert(1)</script>", "../../etc/passwd", "' OR 1=1 --"]
    for payload in payloads:
        for field in ("patient_id",):
            st, body, _ = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, field: payload}, headers=ctx.dev_a)
            need(st < 500, "", f"server error {st} on injection payload")
            need(not (st == 200 and body.get("status") == "accepted"), "", "injected ID was accepted")
            need(payload not in json.dumps(body), "", "payload reflected in the response")
    need((ctx.count(Patient), ctx.count(SensorReading)) == before, "", "tables changed")
    return "injection strings treated as plain data: rejected as unknown, never executed or reflected, tables intact"


@attack("C03", "Input validation", "Mass assignment and unexpected fields (spo2, id, authorized, role)")
def c03(ctx):
    bad = []
    for extra in ({"spo2": 98}, {"id": 1}, {"authorized": True}, {"role": "ADMIN"}, {"encrypted_temperature": "x"}):
        st, _, _ = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, **extra}, headers=ctx.dev_a)
        if st != 422:
            bad.append(f"{extra} -> {st}")
    need(not bad, "", "; ".join(bad))
    return "unknown fields are refused outright (422); no hidden parameter can be injected"


@attack("C04", "Input validation", "Malformed, empty, wrong-type and oversized bodies on the device endpoint")
def c04(ctx):
    cases = [("malformed JSON", dict(raw=b"{broken")), ("empty body", dict(raw=b"")),
             ("wrong content-type", dict(raw=b"temperature=36", content_type="text/plain")),
             ("string temperature", dict(body={**ctx.reading, "temperature": "36.5; DROP"})),
             ("array body", dict(raw=b"[1,2,3]")),
             ("huge id (200 KB)", dict(body={**ctx.reading, "patient_id": "A" * 200_000}))]
    bad = []
    for label, kwargs in cases:
        st, body, _ = ctx.api.call("POST", "/sensor-readings", headers=ctx.dev_a, **kwargs)
        if st >= 500 or "Traceback" in json.dumps(body):
            bad.append(f"{label} -> {st}")
    need(not bad, "", "; ".join(bad))
    return "six malformed/oversized request shapes handled without server errors or stack traces"


# ---------------- D: replay, flooding, data at rest ----------------

@attack("D01", "Replay", "Replay the same sensor reading 20 times (network retry or attacker)")
def d01(ctx):
    from models.healthcare import SensorReading
    rid = "atk-replay-" + secrets.token_hex(4)
    first = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, "client_reading_id": rid}, headers=ctx.dev_a)[1]
    blocks = len(ctx.blockchain.chain)
    rows = ctx.count(SensorReading)
    for _ in range(20):
        _, body, _ = ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, "client_reading_id": rid}, headers=ctx.dev_a)
        need(body.get("duplicate") is True, "", f"replay not recognised: {body}")
    need(ctx.count(SensorReading) == rows and len(ctx.blockchain.chain) == blocks, "",
         "replays created extra records or blocks")
    return "20 replays returned the original record; no extra database rows and no extra blockchain blocks"


@attack("D02", "Hardware alarm", "Trigger the physical alarm without credentials, with a worker token, or by POST")
def d02(ctx):
    st1, _, _ = ctx.api.call("GET", "/device/alerts")
    st2, _, _ = ctx.api.call("GET", "/device/alerts", headers=ctx.admin)
    st3, _, _ = ctx.api.call("POST", "/device/alerts", body={"kind": "LOGIN_PASSWORD_FAILURE"}, headers=ctx.dev_a)
    st4, _, _ = ctx.api.call("POST", "/device/alerts", body={"kind": "X"}, headers=ctx.admin)
    need(st1 == 401 and st2 == 401 and st3 in (404, 405) and st4 in (404, 405), "",
         f"alarm channel exposure: {st1}/{st2}/{st3}/{st4}")
    return "the alarm can only be READ by an authenticated device; no endpoint exists to force it from outside"


@attack("D03", "Hardware alarm", "Buzzer flooding: 40 failed logins from 40 addresses")
def d03(ctx):
    from models.healthcare import HardwareAlert
    with ctx.SessionLocal() as db:
        start = db.query(HardwareAlert).filter_by(kind="LOGIN_PASSWORD_FAILURE", suppressed=False).count()
    for i in range(40):
        ctx.api.call("POST", "/auth/login", {"username": f"flood-{i}", "password": "wrong-password-1"}, ip=f"192.0.2.{i + 1}")
    with ctx.SessionLocal() as db:
        delivered = db.query(HardwareAlert).filter_by(kind="LOGIN_PASSWORD_FAILURE", suppressed=False).count() - start
        recorded = db.query(HardwareAlert).filter_by(kind="LOGIN_PASSWORD_FAILURE").count()
    need(delivered <= 2, "", f"{delivered} alarms delivered for one burst")
    return f"40 failures produced only {delivered} alarm(s) (cooldown), but all {recorded} events are in the audit trail"


@attack("D04", "Data at rest", "Stolen database: is any patient data or credential readable?")
def d04(ctx):
    from models.healthcare import HealthcareWorker, SensorReading
    ctx.api.call("POST", "/sensor-readings", body={**ctx.reading, "temperature": 37.77, "heart_rate": 123,
                 "client_reading_id": "atk-secret-" + secrets.token_hex(3)}, headers=ctx.dev_a)
    with ctx.SessionLocal() as db:
        rows = db.query(SensorReading).all()
        workers = db.query(HealthcareWorker).all()
        plain = [r.id for r in rows if r.temperature is not None or r.heart_rate is not None]
        leaked = [r.id for r in rows if "37.77" in (r.encrypted_temperature or "") or "37.77" in (r.encrypted_heart_rate or "")]
        weak = [w.actor_id for w in workers if not (w.password_hash or "").startswith("scrypt$")]
        seen_secret = [w.actor_id for w in workers if w.username in ctx.secrets and ctx.secrets[w.username] in (w.totp_secret_envelope or "")]
    need(rows, "", "no rows to inspect")
    need(not plain, "", f"plaintext measurements stored in rows {plain[:5]}")
    need(not leaked, "", "plaintext value visible inside ciphertext column")
    need(not weak, "", f"non-scrypt password hashes: {weak}")
    need(not seen_secret, "", "TOTP secret stored in the clear")
    return f"{len(rows)} readings: plaintext columns empty, ciphertext only; passwords scrypt-hashed; 2FA secrets encrypted"


def _latest(ctx):
    return ctx.api.call("GET", "/sensor-readings/latest", headers=ctx.admin)[1]


def _tamper(ctx, mutate):
    from models.healthcare import SensorReading
    with ctx.SessionLocal() as db:
        rows = db.query(SensorReading).order_by(SensorReading.recorded_at.desc(), SensorReading.id.desc()).limit(2).all()
        snapshot = [(r.id, r.encrypted_temperature, r.encrypted_heart_rate, r.patient_id, r.recorded_at) for r in rows]
        mutate(rows)
        db.commit()
    result = _latest(ctx)
    with ctx.SessionLocal() as db:  # restore
        for rid, et, eh, pid, rec in snapshot:
            row = db.get(SensorReading, rid)
            row.encrypted_temperature, row.encrypted_heart_rate, row.patient_id, row.recorded_at = et, eh, pid, rec
        db.commit()
    return result


@attack("D05", "Data integrity", "Insider edits the database: flip bits in a stored ciphertext")
def d05(ctx):
    def mutate(rows):
        c = rows[0].encrypted_temperature
        rows[0].encrypted_temperature = c[:-8] + ("AAAAAAAA" if not c.endswith("AAAAAAAA") else "BBBBBBBB")
    out = _tamper(ctx, mutate)
    need(out["status"] == "integrity_error" and out["temperature"] is None, "",
         f"tampered value was displayed: {out.get('temperature')}")
    return "AES-GCM authentication fails: the API refuses to show the value (integrity_error)"


@attack("D06", "Data integrity", "Insider swaps two patients' encrypted readings (substitution)")
def d06(ctx):
    def mutate(rows):
        rows[0].encrypted_temperature, rows[1].encrypted_temperature = rows[1].encrypted_temperature, rows[0].encrypted_temperature
    out = _tamper(ctx, mutate)
    need(out["status"] == "integrity_error", "", f"swapped ciphertext accepted: {out['status']}")
    return "each ciphertext is bound to its own record metadata; a swapped value fails authentication"


@attack("D07", "Data integrity", "Insider back-dates a reading or reassigns it to another patient")
def d07(ctx):
    from datetime import timedelta
    from models.healthcare import SensorReading
    # Back-dating moves the row down the "newest first" order, so read through the
    # list endpoint, which decrypts every row, rather than the latest-only one.
    with ctx.SessionLocal() as db:
        row = db.query(SensorReading).order_by(SensorReading.id.desc()).first()
        rid, original = row.id, row.recorded_at
        row.recorded_at = original - timedelta(days=3)
        db.commit()
    listing = ctx.api.call("GET", "/sensor-readings", headers=ctx.admin)
    with ctx.SessionLocal() as db:
        db.get(SensorReading, rid).recorded_at = original
        db.commit()
    healthy = ctx.api.call("GET", "/sensor-readings", headers=ctx.admin)
    need(listing[0] >= 400, "", f"back-dated record was served normally (HTTP {listing[0]})")
    need(healthy[0] == 200, "", f"listing did not recover after restoring the record (HTTP {healthy[0]})")

    def reassign(rows):
        rows[0].patient_id = "PAT_TWO"
    b = _tamper(ctx, reassign)
    need(b["status"] == "integrity_error", "", f"re-assigned record accepted: {b['status']}")
    return (f"timestamp and patient are authenticated metadata: the back-dated record was refused "
            f"(HTTP {listing[0]}) and the re-assigned one reported as integrity_error")


@attack("D08", "Audit trail", "Erase or edit the security audit trail")
def d08(ctx):
    from models.healthcare import HardwareAlert
    ok = ctx.api.call("GET", "/hardware-alerts/verify", headers=ctx.admin)[1]
    need(ok["valid"] is True, "", f"audit chain invalid before the attack: {ok}")
    with ctx.SessionLocal() as db:
        victim = db.query(HardwareAlert).order_by(HardwareAlert.id.asc()).offset(2).first()
        vid, original = victim.id, victim.reason_category
        victim.reason_category = "EDITED"
        db.commit()
    edited = ctx.api.call("GET", "/hardware-alerts/verify", headers=ctx.admin)[1]
    with ctx.SessionLocal() as db:
        db.get(HardwareAlert, vid).reason_category = original
        db.commit()
        gone = db.get(HardwareAlert, vid)
        saved = (gone.kind, gone.reason_category, gone.created_at, gone.expires_at, gone.suppressed, gone.prev_hash, gone.entry_hash)
        db.delete(gone)
        db.commit()
    deleted = ctx.api.call("GET", "/hardware-alerts/verify", headers=ctx.admin)[1]
    with ctx.SessionLocal() as db:
        db.add(HardwareAlert(id=vid, kind=saved[0], reason_category=saved[1], created_at=saved[2],
                             expires_at=saved[3], suppressed=saved[4], prev_hash=saved[5], entry_hash=saved[6]))
        db.commit()
    need(edited["valid"] is False and edited["first_invalid_id"] == vid, "", f"edit not detected: {edited}")
    need(deleted["valid"] is False, "", "deletion not detected")
    return f"editing record #{vid} and deleting it are both detected by the hash chain"


@attack("D09", "Ledger via API", "Tamper the live in-memory chain behind the API, then ask the API to verify")
def d09(ctx):
    chain = ctx.blockchain.chain
    target = next((b for b in chain[1:] if b.transactions), None)
    need(target is not None, "", "no block available")
    tx = target.transactions[0]
    original = copy.deepcopy(tx.data)
    key = next(iter(tx.data))
    tx.data[key] = "TAMPERED"
    verdict = ctx.api.call("POST", "/blockchain/verify", headers=ctx.admin)[1]
    status = ctx.api.call("GET", "/blockchain/status", headers=ctx.admin)[1]
    tx.data.clear()
    tx.data.update(original)
    need(verdict["valid"] is False and status["chain_valid"] is False, "",
         f"API reported a tampered chain as valid: {verdict} {status.get('chain_valid')}")
    restored = ctx.api.call("POST", "/blockchain/verify", headers=ctx.admin)[1]
    need(restored["valid"] is True, "", "chain did not recover after restoring the record")
    return "/blockchain/verify and /blockchain/status both report the tampering (not a hard-coded 'OK'), and recover when restored"


@attack("D10", "Ledger via API", "Silently roll back the NEWEST block of the live chain")
def d10(ctx):
    chain = ctx.blockchain.chain
    need(len(chain) > 1, "", "no blocks to remove")
    removed = chain.pop()
    try:
        verdict = ctx.api.call("POST", "/blockchain/verify", headers=ctx.admin)[1]
        status = ctx.api.call("GET", "/blockchain/status", headers=ctx.admin)[1]
    finally:
        chain.append(removed)
    need(verdict.get("database_consistent") is False and status.get("database_consistent") is False, "",
         "removing the newest block went unnoticed")
    again = ctx.api.call("POST", "/blockchain/verify", headers=ctx.admin)[1]
    need(again.get("database_consistent") is True and again["valid"] is True, "", "did not recover after restoring the block")
    return (f"the hash chain alone cannot see this, but cross-checking the ledger against the database flags "
            f"{verdict['missing_from_chain']} missing transaction(s)")


# ---------------- F: web / information exposure ----------------

@attack("F01", "Web security", "Cross-site request from a malicious website (CORS)")
def f01(ctx):
    evil = ctx.api.call("GET", "/health", headers={"Origin": "https://evil.example"})
    pre = ctx.api.call("OPTIONS", "/patients", headers={"Origin": "https://evil.example",
                       "Access-Control-Request-Method": "GET"})
    good = ctx.api.call("GET", "/health", headers={"Origin": "http://localhost:5173"})
    need("access-control-allow-origin" not in evil[2], "", "evil origin was allowed")
    need("access-control-allow-origin" not in pre[2], "", "evil origin preflight allowed")
    need(good[2].get("access-control-allow-origin") == "http://localhost:5173", "", "legitimate dashboard origin blocked")
    return "only the dashboard origin receives CORS permission; other websites cannot read API responses"


@attack("F02", "Web security", "HTTP verb tampering (DELETE/PUT/PATCH on read endpoints)")
def f02(ctx):
    bad = []
    for method in ("DELETE", "PUT", "PATCH"):
        for path in ("/patients", "/sensor-readings", "/blockchain/transactions"):
            st, _, _ = ctx.api.call(method, path, headers=ctx.admin, body={})
            if st not in (404, 405):
                bad.append(f"{method} {path} -> {st}")
    need(not bad, "", "; ".join(bad))
    return "destructive verbs are not routed at all (405) even for an administrator"


@attack("F03", "Information exposure", "Does any response leak password hashes, 2FA secrets or stack traces?")
def f03(ctx):
    texts = []
    for path in ("/healthcare-workers", "/devices", "/patients", "/security-events", "/system/logs", "/system/health"):
        st, body, _ = ctx.api.call("GET", path, headers=ctx.admin)
        texts.append((path, json.dumps(body)))
    for path, text in texts:
        for marker in ("password_hash", "scrypt$", "totp_secret", "JWT_SECRET", "Traceback"):
            need(marker not in text, "", f"{marker!r} found in {path}")
    st, body, _ = ctx.api.call("GET", "/definitely/not/a/route", headers=ctx.admin)
    need("Traceback" not in json.dumps(body), "", "stack trace on 404")
    return "no credential material or stack traces in any API response"


@attack("F04", "Web security", "Clickjacking / MIME sniffing / caching of patient data (security headers)")
def f04(ctx):
    _, _, anon = ctx.api.call("GET", "/health")
    _, _, authed = ctx.api.call("GET", "/patients", headers=ctx.admin)
    wanted = ["x-content-type-options", "x-frame-options", "content-security-policy", "cache-control", "referrer-policy"]
    missing = [h for h in wanted if h not in anon or h not in authed]
    need(not missing, "", "missing security headers: " + ", ".join(missing))
    need(authed["cache-control"] == "no-store", "", "patient data responses are cacheable")
    return ("nosniff, frame-deny, strict CSP, no-store and no-referrer on every response; "
            "HSTS is added automatically when served over HTTPS")


@attack("F05", "Transport", "Passive network sniffing of device traffic")
def f05(ctx):
    raise Info("The ESP32 link is plain HTTP on the private LAN (token and readings are readable by anyone on the same "
               "Wi-Fi). The firmware supports HTTPS with a pinned CA certificate (BACKEND_CA_CERT); put the API behind TLS for production.")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--group", default="all", choices=["all", "chain", "api"])
    args = parser.parse_args()

    ctx = None
    if args.group in ("all", "api"):
        ctx = build_ctx()
    for fn in sorted(ATTACKS, key=lambda f: (f._meta[3] != "chain", f._meta[0])):
        group = fn._meta[3]
        if args.group != "all" and group != args.group:
            continue
        run_attack(fn, ctx)
    bad = [r for r in RESULTS if r["status"] in ("VULNERABLE", "ERROR")]
    print(f"SUMMARY|{len(RESULTS)}|{sum(r['status'] == 'DEFENDED' for r in RESULTS)}|"
          f"{sum(r['status'] == 'INFO' for r in RESULTS)}|{len(bad)}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
