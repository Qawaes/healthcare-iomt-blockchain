#!/usr/bin/env python3
"""One command that makes the ESP32 and the backend agree.

Reads the device identity from the firmware's secrets.h (the single source of
truth: DEVICE_ID, DEVICE_TOKEN, PATIENT_ID, ACTOR_ID) and then:
  1. backs up the SQLite database,
  2. creates the synthetic patient if missing,
  3. registers and AUTHORIZES the device if missing,
  4. checks that the healthcare worker exists and is authorized,
  5. writes/updates IOMT_DEVICE_CREDENTIALS in .secrets/backend.env (chmod 600),
     keeping every other line and any other devices.
Idempotent: safe to run again. The token is never printed.

    cd <project root>
    .venv/bin/python scripts/provision_iomt.py
Options: --secrets-h PATH  --env-file PATH  --no-db  (env file only)
"""
import argparse
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from envfile import (  # noqa: E402
    find_env_file, load_env_file, merge_device_credentials, parse_secrets_h, write_env_value,
)


def fail(message: str) -> int:
    print(f"ERROR: {message}")
    return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--secrets-h", default="firmware/iomt_esp32/secrets.h")
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--no-db", action="store_true")
    args = parser.parse_args()

    secrets_path = Path(args.secrets_h)
    if not secrets_path.is_file():
        return fail(f"{secrets_path} not found. Copy secrets.example.h to secrets.h and fill it in.")
    s = parse_secrets_h(secrets_path.read_text(encoding="utf-8"))
    missing = [k for k in ("DEVICE_ID", "DEVICE_TOKEN", "PATIENT_ID", "ACTOR_ID") if not s.get(k) or "CHANGE_ME" in s[k]]
    if missing:
        return fail(f"secrets.h still has placeholders for: {', '.join(missing)}")
    device_id, token, patient_id, actor_id = s["DEVICE_ID"], s["DEVICE_TOKEN"], s["PATIENT_ID"], s["ACTOR_ID"]
    if len(token.encode()) < 32:
        return fail("DEVICE_TOKEN must be at least 32 characters (use generate_device_credential.py).")

    env_path = Path(args.env_file) if args.env_file else (find_env_file() or Path(".secrets/backend.env"))
    existing = load_env_file(env_path) if env_path.is_file() else {}

    for key, value in existing.items():
        os.environ.setdefault(key, value)  # e.g. DATABASE_URL

    if not args.no_db:
        from config.database import DATABASE_URL, SessionLocal  # noqa: E402
        from models.healthcare import HealthcareWorker, IoMTDevice, Patient  # noqa: E402

        if DATABASE_URL.startswith("sqlite:///"):
            db_file = Path(DATABASE_URL[len("sqlite:///"):])
            if db_file.is_file():
                backup = db_file.with_name(f"{db_file.name}.pre-provision.{datetime.now():%Y%m%d-%H%M%S}.bak")
                shutil.copy2(db_file, backup)
                print(f"Database backup: {backup}")
        db = SessionLocal()
        try:
            worker = db.query(HealthcareWorker).filter(HealthcareWorker.actor_id == actor_id).first()
            if worker is None:
                return fail(f"Healthcare worker {actor_id} does not exist. Use an existing actor_id in secrets.h.")
            if not worker.authorized:
                return fail(f"Healthcare worker {actor_id} is disabled; enable it before provisioning.")

            if db.query(Patient).filter(Patient.patient_id == patient_id).first() is None:
                db.add(Patient(patient_id=patient_id))
                print(f"Created synthetic patient {patient_id}")
            else:
                print(f"Patient {patient_id} already exists")

            device = db.query(IoMTDevice).filter(IoMTDevice.device_id == device_id).first()
            if device is None:
                db.add(IoMTDevice(device_id=device_id, device_type="ESP32", authorized=True))
                print(f"Registered and authorized device {device_id}")
            elif not device.authorized:
                device.authorized = True
                print(f"Device {device_id} existed but was disabled: now authorized")
            else:
                print(f"Device {device_id} already registered and authorized")
            db.commit()
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            return fail(f"Database provisioning failed ({type(exc).__name__}); nothing was changed.")
        finally:
            db.close()

    merged = merge_device_credentials(existing.get("IOMT_DEVICE_CREDENTIALS"), device_id, token, actor_id)
    write_env_value(env_path, "IOMT_DEVICE_CREDENTIALS", merged)
    print(f"Wrote IOMT_DEVICE_CREDENTIALS for {device_id} to {env_path} (chmod 600)")

    needed = [k for k in ("JWT_SECRET", "TOTP_ENCRYPTION_KEY_ID", "TOTP_ENCRYPTION_KEYS") if not (existing.get(k) or os.environ.get(k))]
    if needed:
        print(f"\nStill missing in {env_path}: {', '.join(needed)}\n"
              "Add them (see backend.env.example) using your EXISTING TOTP key, then run ./scripts/start_backend.sh")
    else:
        print("\nDone. Restart the backend (./scripts/start_backend.sh); the ESP32 will connect within ~10 s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
