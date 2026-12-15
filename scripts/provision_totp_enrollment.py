import argparse
import os
from pathlib import Path

from sqlalchemy.engine import make_url


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create a protected first-factor enrollment URI for a worker."
    )
    parser.add_argument("--actor-id", required=True)
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="New file for the provisioning URI; it must not already exist.",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm use of the explicitly configured DATABASE_URL.",
    )
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL")
    if not args.confirm:
        parser.error("Pass --confirm to authorize the database update.")
    if not database_url:
        parser.error("Set DATABASE_URL explicitly; application defaults are refused.")
    scheme = database_url.split(":", 1)[0].split("+", 1)[0]
    if scheme not in {"sqlite", "postgresql"}:
        parser.error("DATABASE_URL must select a supported SQLAlchemy database.")
    parsed_url = make_url(database_url)
    if scheme == "sqlite":
        if not parsed_url.database or parsed_url.database == ":memory:":
            parser.error("Use an existing SQLite database file; database creation is refused.")
        if not Path(parsed_url.database).is_file():
            parser.error("The SQLite database file must already exist.")
    if args.output.exists():
        parser.error("The output file already exists; choose a new path.")

    from api.totp import (
        TotpConfigurationError,
        encrypt_totp_secret,
        generate_totp_secret,
        provisioning_uri,
    )
    from config.database import SessionLocal
    from models.healthcare import HealthcareWorker
    from sqlalchemy.exc import SQLAlchemyError

    db = SessionLocal()
    output_fd = None
    output_created = False
    try:
        worker = (
            db.query(HealthcareWorker)
            .filter(HealthcareWorker.actor_id == args.actor_id)
            .first()
        )
        if worker is None or not worker.authorized:
            parser.error("The worker does not exist or is disabled.")
        if worker.totp_enabled or worker.totp_pending_secret_envelope:
            parser.error(
                "The worker already has an active or pending TOTP enrollment."
            )

        secret = generate_totp_secret()
        envelope = encrypt_totp_secret(worker.actor_id, secret)
        uri = provisioning_uri(secret, worker.username)
        output_fd = os.open(
            args.output,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        output_created = True
        os.fchmod(output_fd, 0o600)
        with os.fdopen(output_fd, "w", encoding="utf-8") as output_file:
            output_fd = None
            output_file.write(uri)
            output_file.write("\n")

        worker.totp_pending_secret_envelope = envelope
        db.commit()
        print(
            "Pending enrollment created. Transfer the protected provisioning "
            "file to the worker, then remove it securely after setup."
        )
        return 0
    except TotpConfigurationError:
        db.rollback()
        if output_created:
            args.output.unlink(missing_ok=True)
        parser.error("TOTP encryption configuration is invalid or unavailable.")
    except (OSError, SQLAlchemyError):
        db.rollback()
        if output_created:
            args.output.unlink(missing_ok=True)
        raise
    finally:
        if output_fd is not None:
            os.close(output_fd)
        db.close()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
