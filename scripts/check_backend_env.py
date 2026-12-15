#!/usr/bin/env python3
"""Report which backend environment variables are set (names only, never values).

Run it in the SAME shell you start uvicorn from:
    .venv/bin/python scripts/check_backend_env.py
A missing JWT_SECRET / TOTP_* variable makes /auth/login answer 503
("Authentication is temporarily unavailable"); a missing or malformed
IOMT_DEVICE_CREDENTIALS makes device routes answer 503.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from envfile import find_env_file, load_env_file  # noqa: E402

REQUIRED = ["JWT_SECRET", "TOTP_ENCRYPTION_KEY_ID", "TOTP_ENCRYPTION_KEYS", "IOMT_DEVICE_CREDENTIALS"]
OPTIONAL = ["DATABASE_URL", "SQLITE_DATABASE_URL", "DASHBOARD_ORIGINS", "HARDWARE_ALERTS_ENABLED",
            "HARDWARE_ALERT_COOLDOWN_SECONDS", "HARDWARE_ALERT_TTL_SECONDS"]


def main() -> int:
    path = find_env_file()
    if path is not None:
        for key, value in load_env_file(path).items():
            os.environ.setdefault(key, value)  # exported variables win
        print(f"Env file: {path}")
    else:
        print("Env file: none found (using exported variables only)")
    bad = 0
    for name in REQUIRED:
        value = os.environ.get(name)
        status = "SET" if value else "MISSING"
        note = ""
        if value and name == "JWT_SECRET" and len(value.encode()) < 32:
            status, note = "TOO SHORT", " (needs >= 32 bytes)"
        if value and name == "TOTP_ENCRYPTION_KEYS":
            try:
                keys = json.loads(value)
                assert isinstance(keys, dict) and keys
                if os.environ.get("TOTP_ENCRYPTION_KEY_ID") not in keys:
                    status, note = "MISMATCH", " (TOTP_ENCRYPTION_KEY_ID is not a key in the JSON)"
            except Exception:  # noqa: BLE001
                status, note = "INVALID", " (must be a JSON object)"
        if value and name == "IOMT_DEVICE_CREDENTIALS":
            try:
                creds = json.loads(value)
                assert isinstance(creds, dict) and creds
                for dev, c in creds.items():
                    assert len(c["token"].encode()) >= 32 and c["actor_id"]
                note = f" ({len(creds)} device(s): {', '.join(creds)})"
            except Exception:  # noqa: BLE001
                status, note = "INVALID", " (JSON {device_id:{token(>=32 chars),actor_id}})"
        print(f"{name:28s} {status}{note}")
        bad += status != "SET"
    for name in OPTIONAL:
        print(f"{name:28s} {'set' if os.environ.get(name) else 'not set (optional)'}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
