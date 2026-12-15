import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pyotp
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from config.database import Base
from models.healthcare import HealthcareWorker


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROVISION_SCRIPT = PROJECT_ROOT / "scripts" / "provision_totp_enrollment.py"


class TotpProvisioningTests(unittest.TestCase):
    def test_refuses_to_create_a_missing_sqlite_database(self):
        with tempfile.TemporaryDirectory(prefix="healthcare-totp-provision-") as directory:
            root = Path(directory)
            database_path = root / "not-created.sqlite"
            output_path = root / "totp-uri.txt"
            env = os.environ.copy()
            env["DATABASE_URL"] = f"sqlite:///{database_path}"

            result = subprocess.run(
                [
                    sys.executable,
                    str(PROVISION_SCRIPT),
                    "--actor-id",
                    "TOTP_ACTOR",
                    "--output",
                    str(output_path),
                    "--confirm",
                ],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("database file must already exist", result.stderr)
        self.assertFalse(database_path.exists())
        self.assertFalse(output_path.exists())

    def test_creates_protected_pending_enrollment(self):
        with tempfile.TemporaryDirectory(prefix="healthcare-totp-provision-") as directory:
            root = Path(directory)
            database_path = root / "existing.sqlite"
            output_path = root / "totp-uri.txt"
            engine = create_engine(f"sqlite:///{database_path}")
            try:
                Base.metadata.create_all(engine)
                with Session(engine) as db:
                    db.add(
                        HealthcareWorker(
                            actor_id="TOTP_ACTOR",
                            username="totp-user",
                            role="CLINICIAN",
                            authorized=True,
                            totp_enabled=False,
                        )
                    )
                    db.commit()

                env = os.environ.copy()
                env.update(
                    {
                        "DATABASE_URL": f"sqlite:///{database_path}",
                        "TOTP_ENCRYPTION_KEY_ID": "test-v1",
                        "TOTP_ENCRYPTION_KEYS": (
                            '{"test-v1":"MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="}'
                        ),
                        "PYTHONPATH": str(PROJECT_ROOT),
                    }
                )
                result = subprocess.run(
                    [
                        sys.executable,
                        str(PROVISION_SCRIPT),
                        "--actor-id",
                        "TOTP_ACTOR",
                        "--output",
                        str(output_path),
                        "--confirm",
                    ],
                    cwd=root,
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
                self.assertEqual(output_path.stat().st_mode & 0o777, 0o600)
                uri = output_path.read_text(encoding="utf-8").strip()
                self.assertTrue(uri.startswith("otpauth://totp/"))
                secret = pyotp.parse_uri(uri).secret
                with Session(engine) as db:
                    worker = db.query(HealthcareWorker).filter_by(
                        actor_id="TOTP_ACTOR"
                    ).one()
                    self.assertFalse(worker.totp_enabled)
                    self.assertIsNotNone(worker.totp_pending_secret_envelope)
                    self.assertNotIn(secret, worker.totp_pending_secret_envelope)
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
