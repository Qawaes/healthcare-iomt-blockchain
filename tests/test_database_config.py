import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class DatabaseConfigTests(unittest.TestCase):
    def test_default_database_url_uses_sqlite_when_env_missing(self):
        env = os.environ.copy()
        env.pop("DATABASE_URL", None)
        env["PYTHONPATH"] = str(PROJECT_ROOT)

        result = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import config.database as db; "
                    "print(db.DATABASE_URL)"
                ),
            ],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(
            result.stdout.strip().startswith("sqlite"),
            f"Expected SQLite default, got: {result.stdout.strip()}",
        )

    def test_patient_insert_works_with_sqlite_autoincrement(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            test_db = Path(temp_dir) / "test_healthcare.db"
            env = os.environ.copy()
            env["DATABASE_URL"] = f"sqlite:///{test_db}"
            env["PYTHONPATH"] = str(PROJECT_ROOT)

            script = """
from config.database import Base, SessionLocal, engine
from models.healthcare import Patient

Base.metadata.create_all(bind=engine)
db = SessionLocal()
try:
    patient = Patient(patient_id="TEST_PATIENT_001")
    db.add(patient)
    db.commit()
    db.refresh(patient)
    assert patient.id is not None
    print("PASS: SQLite patient insert and autoincrement")
finally:
    db.close()
    engine.dispose()
"""

            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
            )

            self.assertEqual(
                result.returncode,
                0,
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
            )
            self.assertIn("PASS:", result.stdout)


if __name__ == "__main__":
    unittest.main()