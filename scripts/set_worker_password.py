"""Set or reset a password for an existing authorized healthcare worker."""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.auth import hash_password
from config.database import SessionLocal
from models.healthcare import HealthcareWorker

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("actor_id")
    args = parser.parse_args()

    password = getpass.getpass("New password (minimum 8 characters): ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        parser.error("Passwords do not match.")

    password_hash = hash_password(password)
    db = SessionLocal()
    try:
        with db.begin():
            worker = (
                db.query(HealthcareWorker)
                .filter(HealthcareWorker.actor_id == args.actor_id)
                .with_for_update()
                .one_or_none()
            )
            if worker is None or not worker.authorized:
                parser.error("Worker does not exist or is not authorized.")
            worker.password_hash = password_hash
    finally:
        db.close()

    print("Password set for authorized worker.")


if __name__ == "__main__":
    main()
