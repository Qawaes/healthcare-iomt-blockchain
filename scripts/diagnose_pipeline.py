#!/usr/bin/env python3
"""Test the whole ESP32 -> backend -> database -> blockchain path from this PC.

It behaves like the ESP32 (same URL, headers and payload), using the identity
in firmware/iomt_esp32/secrets.h, then reads the SQLite database READ-ONLY to
show what was stored. Standard library only. The token is never printed.

    python3 scripts/diagnose_pipeline.py            # run from the project root
Options: --secrets-h PATH  --db PATH  --base-url URL  --no-write (health+auth only)
"""
import argparse
import json
import os
import secrets
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from envfile import parse_secrets_h  # noqa: E402

ADVICE = {
    0: "No connection: backend not running, wrong BACKEND_BASE_URL (check `hostname -I`), or firewall (`sudo ufw allow 8000/tcp`).",
    401: "Device token/ID not accepted: run scripts/provision_iomt.py, then restart the backend.",
    403: "Device or worker is disabled in the database: run scripts/provision_iomt.py.",
    422: "Payload rejected by validation (value out of range?).",
    503: "Backend says authentication is not configured: IOMT_DEVICE_CREDENTIALS missing/invalid. Run scripts/provision_iomt.py and restart with ./scripts/start_backend.sh.",
}


def call(method, url, headers=None, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"null")
        except Exception:  # noqa: BLE001
            return exc.code, None
    except Exception as exc:  # noqa: BLE001
        return 0, type(exc).__name__


def show(step, status, body, ok_codes=(200,)):
    mark = "OK  " if status in ok_codes else "FAIL"
    detail = ""
    if isinstance(body, dict):
        detail = body.get("detail") or body.get("message") or body.get("status") or ""
    print(f"[{mark}] {step}: HTTP {status} {detail}")
    if status not in ok_codes and status in ADVICE:
        print(f"       -> {ADVICE[status]}")
    return status in ok_codes


def counts(db_path):
    if not Path(db_path).is_file():
        print(f"(database {db_path} not found; skipping DB check)")
        return None
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    out = {}
    for table in ("sensor_readings", "blockchain_transactions", "security_events", "hardware_alerts"):
        try:
            out[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        except sqlite3.Error:
            out[table] = "n/a"
    out["types"] = dict(con.execute("SELECT transaction_type, COUNT(*) FROM blockchain_transactions GROUP BY 1").fetchall()) if out["blockchain_transactions"] != "n/a" else {}
    con.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secrets-h", default="firmware/iomt_esp32/secrets.h")
    ap.add_argument("--db", default="healthcare_iomt.db")
    ap.add_argument("--base-url", default=None)
    ap.add_argument("--no-write", action="store_true")
    args = ap.parse_args()
    os.chdir(ROOT)

    s = parse_secrets_h(Path(args.secrets_h).read_text(encoding="utf-8")) if Path(args.secrets_h).is_file() else {}
    base = (args.base_url or s.get("BACKEND_BASE_URL", "")).rstrip("/")
    if not base or "CHANGE_ME" in base:
        print("Set BACKEND_BASE_URL in secrets.h or pass --base-url"); return 2
    device, token = s.get("DEVICE_ID", ""), s.get("DEVICE_TOKEN", "")
    patient, actor = s.get("PATIENT_ID", ""), s.get("ACTOR_ID", "")
    print(f"Backend {base} | device {device} | patient {patient} | actor {actor}\n")

    before = counts(args.db)
    if not show("GET /health", *call("GET", base + "/health")):
        return 1
    headers = {"X-Device-ID": device, "X-Device-Token": token}
    if not show("GET /device/alerts (device auth)", *call("GET", base + "/device/alerts?after_id=0", headers)):
        return 1
    if args.no_write:
        return 0

    rid = "diag-" + secrets.token_hex(6)
    payload = {"patient_id": patient, "device_id": device, "actor_id": actor,
               "temperature": 36.6, "heart_rate": 72, "client_reading_id": rid}
    st, body = call("POST", base + "/sensor-readings", headers, payload)
    accepted = st == 200 and isinstance(body, dict) and body.get("status") == "accepted"
    show("POST /sensor-readings", st, body, ok_codes=(200,))
    if st == 200 and not accepted:
        print(f"       -> Backend rejected it: {body}")
        return 1
    st2, body2 = call("POST", base + "/sensor-readings", headers, payload)
    print(f"[{'OK  ' if body2 and body2.get('duplicate') else 'FAIL'}] retry with same id -> duplicate={body2 and body2.get('duplicate')} (must be True: no second row/block)")

    after = counts(args.db)
    if before and after:
        print("\nDatabase (read-only):")
        for key in ("sensor_readings", "blockchain_transactions"):
            print(f"  {key}: {before[key]} -> {after[key]}")
        print(f"  blockchain transaction types now: {after['types']}")
        grew = isinstance(after["sensor_readings"], int) and after["sensor_readings"] == before["sensor_readings"] + 1
        print("  RESULT:", "stored once, with a blockchain transaction" if grew else "unexpected count change")
    print("\nThe diagnostic reading used synthetic values 36.6 C / 72 BPM and is stored like a real one.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
