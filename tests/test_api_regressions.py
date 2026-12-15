import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ApiBehaviorRegressionTests(unittest.TestCase):
    def test_patient_routes_handle_sqlite_naive_timestamps(self):
        script = """
import base64
from datetime import datetime, timezone
from pathlib import Path

from config.database import Base, SessionLocal, engine
from models.healthcare import Patient, SensorReading

Base.metadata.create_all(bind=engine)
with SessionLocal() as db:
    now = datetime.now(timezone.utc)
    patient = Patient(patient_id="ROUTE_TEST_PATIENT", created_at=now)
    db.add(patient)
    db.flush()
    db.add(SensorReading(
        patient_id=patient.patient_id,
        device_id="ROUTE_TEST_DEVICE",
        actor_id="ROUTE_TEST_WORKER",
        temperature=36.5,
        recorded_at=now,
        created_at=now,
    ))
    db.commit()

Path("aes.key").write_bytes(
    base64.b64encode(b"0123456789abcdef0123456789abcdef")
)

from api.main import get_patient, get_patients

patients = get_patients()
patient = get_patient("ROUTE_TEST_PATIENT")
assert patients[0]["readings_24h"] == 1
assert patient["readings_24h"] == 1
assert patient["last_reading"]["temperature"] == 36.5
print("PASS: patient list and detail include recent SQLite readings")
"""
        with tempfile.TemporaryDirectory(prefix="healthcare-api-route-test-") as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'routes.sqlite'}",
                    "IDENTITY_KEY_DIR": str(temp_path / "identity_keys"),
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

    def test_blockchain_verify_checks_transaction_signatures(self):
        script = """
import base64
from pathlib import Path

from blockchain.block import Block
from blockchain.identity import Identity
from blockchain.transaction import Transaction

Path("aes.key").write_bytes(
    base64.b64encode(b"0123456789abcdef0123456789abcdef")
)

from api import main

identity = Identity("VERIFY_TEST_ACTOR", "CLINICIAN", authorized=True)
main.registry.register_node(identity, authorized=True)
genesis = main.blockchain.chain[0]
transaction = Transaction(
    "SYNTHETIC_TEST",
    {"value": "synthetic"},
    "VERIFY_TEST_DEVICE",
    identity.node_id,
)
transaction.sign(identity.private_key)
block = Block(1, [transaction], genesis.hash)
transaction.signature = bytes(64)
block.merkle_root = block.calculate_merkle_root()
block.hash = block.calculate_hash()
main.blockchain.chain = [genesis, block]

assert not main.blockchain.is_chain_valid()
assert main.verify_blockchain()["valid"] is False
print("PASS: blockchain verification rejects an invalid transaction signature")
"""
        with tempfile.TemporaryDirectory(prefix="healthcare-blockchain-verify-test-") as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'verify.sqlite'}",
                    "IDENTITY_KEY_DIR": str(temp_path / "identity_keys"),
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
