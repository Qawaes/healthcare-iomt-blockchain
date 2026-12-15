import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class ApiSensorEncryptionTests(unittest.TestCase):
    def test_api_startup_does_not_generate_a_missing_master_key(self):
        script = """
from pathlib import Path

key_path = Path("aes.key")
assert not key_path.exists()
try:
    import api.main
except ValueError as exc:
    assert str(exc) == "The existing AES key is unavailable or invalid."
    pass
else:
    raise AssertionError("API startup unexpectedly accepted a missing key.")
assert not key_path.exists()
print("PASS: missing master key fails startup without creating a key file")
"""
        with tempfile.TemporaryDirectory(
            prefix="healthcare-api-missing-key-"
        ) as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'missing-key.sqlite'}",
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

    def test_api_loads_key_once_and_shares_it_between_encryption_paths(self):
        script = """
import base64
from pathlib import Path
from datetime import datetime, timezone
from blockchain.sensor_encryption import SensorEncryptionAdapter

master_key = b"0123456789abcdef0123456789abcdef"
key_path = Path("aes.key")
key_path.write_bytes(base64.b64encode(master_key))
original_content = key_path.read_bytes()

read_count = 0
original_read_bytes = Path.read_bytes

def count_key_read(path):
    global read_count
    content = original_read_bytes(path)
    if path == key_path:
        read_count += 1
    return content

Path.read_bytes = count_key_read

from blockchain.key_manager import AESKeyManager

def reject_generating_loader(self):
    raise AssertionError("API called the key-generating loader.")

AESKeyManager.get_key = reject_generating_loader

import api.main as main

assert read_count == 1
assert main.encryption_key == master_key
assert main.encryption.key == main.encryption_key
recorded_at = datetime.now(timezone.utc)
metadata = main.SensorReadingMetadata(
    patient_id="SYNTHETIC_PATIENT",
    device_id="SYNTHETIC_DEVICE",
    actor_id="SYNTHETIC_ACTOR",
    recorded_at=recorded_at,
    blockchain_transaction_id="SYNTHETIC_TRANSACTION",
)
envelope = main.sensor_encryption.encrypt(
    metadata,
    temperature=36.5,
    heart_rate=72,
)
assert SensorEncryptionAdapter(main.encryption.key).decrypt(
    envelope,
    metadata,
) == {"temperature": 36.5, "heart_rate": 72}
assert original_read_bytes(key_path) == original_content
print("PASS: one strict key read serves both encryption paths")
"""
        with tempfile.TemporaryDirectory(
            prefix="healthcare-api-single-key-load-"
        ) as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'key-load.sqlite'}",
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

    def test_api_sensor_encryption_and_compatibility(self):
        script = r"""
import asyncio
import base64
import json
from datetime import datetime, timezone
from pathlib import Path

from config.database import Base, SessionLocal, engine
from models.healthcare import HealthcareWorker, Patient, SensorReading
from pydantic import ValidationError
from sqlalchemy.orm import Session as SQLAlchemySession
from unittest.mock import patch

Base.metadata.create_all(bind=engine)
Path("aes.key").write_bytes(
    base64.b64encode(b"0123456789abcdef0123456789abcdef")
)

from api import main
from api.auth import create_access_token
from api.dependencies import AuthenticatedDevice

with SessionLocal() as db:
    db.add_all([
        HealthcareWorker(
            actor_id="HCW001",
            username="sensor-test-worker",
            role="doctor",
            password_hash="synthetic-test-hash",
            authorized=True,
        ),
        Patient(patient_id="SENSOR_TEST_PATIENT"),
    ])
    db.commit()

def create_reading():
    with SessionLocal() as db:
        db.add(
            __import__("models.healthcare", fromlist=["IoMTDevice"]).IoMTDevice(
                device_id="SENSOR_TEST_DEVICE",
                device_type="TEST",
                authorized=True,
            )
        )
        db.commit()

    return main.create_sensor_reading(
        main.SensorReadingCreate(
            patient_id="SENSOR_TEST_PATIENT",
            device_id="SENSOR_TEST_DEVICE",
            actor_id="HCW001",
            temperature=36.5,
            heart_rate=72,
        ),
        AuthenticatedDevice(
            device_id="SENSOR_TEST_DEVICE",
            actor_id="HCW001",
        ),
    )

accepted = create_reading()
assert accepted["status"] == "accepted"
assert "temperature" not in accepted
assert main.blockchain.is_chain_valid()
blockchain_transaction = main.blockchain.chain[-1].transactions[0]
payload_measurements = main.encryption.decrypt_json(
    blockchain_transaction.data["encrypted_payload"]
)
assert payload_measurements["patient_id"] == "SENSOR_TEST_PATIENT"
assert payload_measurements["temperature"] == 36.5
assert payload_measurements["heart_rate"] == 72
with SessionLocal() as db:
    new_reading = db.query(SensorReading).filter_by(
        id=accepted["reading_id"]
    ).one()
    assert new_reading.temperature is None
    assert new_reading.heart_rate is None
    temperature_envelope = json.loads(new_reading.encrypted_temperature)
    heart_rate_envelope = json.loads(new_reading.encrypted_heart_rate)
    original_envelope_text = new_reading.encrypted_temperature
    original_heart_rate_envelope_text = new_reading.encrypted_heart_rate
    recorded_at = new_reading.recorded_at
    assert temperature_envelope["measurement"] == "temperature"
    assert heart_rate_envelope["measurement"] == "heart_rate"
    assert temperature_envelope["nonce"] != heart_rate_envelope["nonce"]
    assert temperature_envelope["key_id"] == main.sensor_encryption.key_id
    assert heart_rate_envelope["key_id"] == main.sensor_encryption.key_id
    assert main.sensor_encryption.decrypt_measurement(
        temperature_envelope,
        main._sensor_reading_metadata(new_reading),
        field="temperature",
    ) == 36.5
    assert main.sensor_encryption.decrypt_measurement(
        heart_rate_envelope,
        main._sensor_reading_metadata(new_reading),
        field="heart_rate",
    ) == 72

try:
    main.SensorReadingCreate(
        patient_id="SENSOR_TEST_PATIENT",
        device_id="SENSOR_TEST_DEVICE",
        actor_id="HCW001",
        temperature=36.5,
        spo2=98.0,
    )
except ValidationError:
    pass
else:
    raise AssertionError("SpO2 was accepted by the active sensor request model.")

missing_heart_rate = main.SensorReadingCreate(
    patient_id="SENSOR_TEST_PATIENT",
    device_id="SENSOR_TEST_DEVICE",
    actor_id="HCW001",
    temperature=37.0,
    heart_rate=None,
)
assert missing_heart_rate.heart_rate is None
with SessionLocal() as db:
    db.add(
        __import__("models.healthcare", fromlist=["IoMTDevice"]).IoMTDevice(
            device_id="SENSOR_TEST_DEVICE_2",
            device_type="TEST",
            authorized=True,
        )
    )
    db.commit()
missing_result = main.create_sensor_reading(
    missing_heart_rate.model_copy(update={"device_id": "SENSOR_TEST_DEVICE_2"}),
    AuthenticatedDevice(
        device_id="SENSOR_TEST_DEVICE_2",
        actor_id="HCW001",
    ),
)
assert missing_result["status"] == "accepted"
with SessionLocal() as db:
    missing_row = db.query(SensorReading).filter_by(
        id=missing_result["reading_id"]
    ).one()
    assert missing_row.temperature is None
    assert missing_row.heart_rate is None
    assert missing_row.encrypted_temperature
    assert missing_row.encrypted_heart_rate is None
    assert main.read_sensor_measurements(missing_row) == {
        "temperature": 37.0, "heart_rate": None
    }

with SessionLocal() as db:
    db.add(
        __import__("models.healthcare", fromlist=["IoMTDevice"]).IoMTDevice(
            device_id="SENSOR_TEST_DEVICE_ROLLBACK",
            device_type="TEST",
            authorized=True,
        )
    )
    db.commit()
chain_length_before_failure = len(main.blockchain.chain)
with patch.object(SQLAlchemySession, "commit", side_effect=RuntimeError("test failure")):
    failed_result = main.create_sensor_reading(
        main.SensorReadingCreate(
            patient_id="SENSOR_TEST_PATIENT",
            device_id="SENSOR_TEST_DEVICE_ROLLBACK",
            actor_id="HCW001",
            temperature=36.8,
            heart_rate=74,
        ),
        AuthenticatedDevice(
            device_id="SENSOR_TEST_DEVICE_ROLLBACK",
            actor_id="HCW001",
        ),
    )
assert failed_result["status"] == "error"
assert len(main.blockchain.chain) == chain_length_before_failure
assert main.blockchain.is_chain_valid()
with SessionLocal() as db:
    assert db.query(SensorReading).filter_by(
        device_id="SENSOR_TEST_DEVICE_ROLLBACK"
    ).count() == 0

assert main.read_sensor_measurements(new_reading) == {
    "temperature": 36.5, "heart_rate": 72
}
sensor_response = main.get_sensor_readings()
stored_response = next(
    item for item in sensor_response if item["id"] == accepted["reading_id"]
)
assert stored_response["heart_rate"] == 72
assert stored_response["temperature"] == 36.5
assert "spo2" not in stored_response

patients_response = main.get_patients()
patient_summary = next(
    item for item in patients_response
    if item["patient_id"] == "SENSOR_TEST_PATIENT"
)
assert patient_summary["last_reading"]["heart_rate"] is None
assert "spo2" not in patient_summary["last_reading"]
patient_detail = main.get_patient("SENSOR_TEST_PATIENT")
assert patient_detail["last_reading"]["heart_rate"] is None
assert "spo2" not in patient_detail["last_reading"]
assert patient_detail["readings"][0]["heart_rate"] is None
assert "spo2" not in patient_detail["readings"][0]
assert patient_detail["readings"][1]["heart_rate"] == 72
assert "spo2" not in patient_detail["readings"][1]

legacy_timestamp = datetime(2026, 1, 2, 3, 4, tzinfo=timezone.utc)
with SessionLocal() as db:
    legacy_combined_metadata = main.SensorReadingMetadata(
        patient_id="SENSOR_TEST_PATIENT",
        device_id="COMBINED_LEGACY_DEVICE",
        actor_id="COMBINED_LEGACY_ACTOR",
        recorded_at=legacy_timestamp,
        blockchain_transaction_id="legacy-combined-transaction",
    )
    legacy_combined = SensorReading(
        patient_id="SENSOR_TEST_PATIENT",
        device_id="COMBINED_LEGACY_DEVICE",
        actor_id="COMBINED_LEGACY_ACTOR",
        temperature=99.0,
        heart_rate=199,
        encrypted_temperature=json.dumps(main.sensor_encryption.encrypt(
            legacy_combined_metadata,
            temperature=37.0,
            heart_rate=80,
        )),
        recorded_at=legacy_timestamp,
        blockchain_transaction_id="legacy-combined-transaction",
    )
    encrypted_temperature = main.encryption.encrypt_json(
        {"temperature": 37.25}
    )
    encrypted_heart_rate = main.encryption.encrypt_json(
        {"heart_rate": 81}
    )
    legacy_encrypted = SensorReading(
        patient_id="SENSOR_TEST_PATIENT",
        device_id="LEGACY_DEVICE",
        actor_id="LEGACY_ACTOR",
        temperature=99.0,
        heart_rate=199,
        encrypted_temperature=json.dumps(encrypted_temperature),
        encrypted_heart_rate=json.dumps(encrypted_heart_rate),
        recorded_at=legacy_timestamp,
        blockchain_transaction_id="legacy-encrypted-transaction",
    )
    plaintext_only = SensorReading(
        patient_id="SENSOR_TEST_PATIENT",
        device_id="PLAINTEXT_DEVICE",
        actor_id="PLAINTEXT_ACTOR",
        temperature=36.75,
        heart_rate=73,
        recorded_at=legacy_timestamp,
        blockchain_transaction_id=None,
    )
    db.add_all([legacy_combined, legacy_encrypted, plaintext_only])
    db.commit()
    legacy_ids = (
        legacy_combined.id,
        legacy_encrypted.id,
        plaintext_only.id,
    )

with SessionLocal() as db:
    legacy_combined = db.query(SensorReading).filter_by(id=legacy_ids[0]).one()
    legacy_encrypted = db.query(SensorReading).filter_by(id=legacy_ids[1]).one()
    plaintext_only = db.query(SensorReading).filter_by(id=legacy_ids[2]).one()
    assert main.read_sensor_measurements(legacy_combined) == {
        "temperature": 37.0, "heart_rate": 80
    }
    assert main.read_sensor_measurements(legacy_encrypted) == {
        "temperature": 37.25, "heart_rate": 81
    }
    assert main.read_sensor_measurements(plaintext_only) == {
        "temperature": 36.75, "heart_rate": 73
    }

token = create_access_token("HCW001")

def get_sensor_route():
    response_messages = []
    sent_request = False

    async def receive():
        nonlocal sent_request
        if not sent_request:
            sent_request = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        response_messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/sensor-readings",
        "raw_path": b"/sensor-readings",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"host", b"testserver"),
            (b"authorization", f"Bearer {token}".encode()),
        ],
        "server": ("testserver", 80),
        "client": ("198.51.100.220", 12345),
    }
    asyncio.run(main.app(scope, receive, send))
    start = next(
        message for message in response_messages
        if message["type"] == "http.response.start"
    )
    body = b"".join(
        message.get("body", b"") for message in response_messages
        if message["type"] == "http.response.body"
    )
    return start["status"], json.loads(body) if body else None

def assert_sanitized_failure(update_values):
    with SessionLocal() as db:
        db.query(SensorReading).filter_by(
            id=accepted["reading_id"]
        ).update(update_values)
        db.commit()

    status, body = get_sensor_route()
    assert status == 500, (status, body)
    assert body == {
        "detail": "Sensor reading data could not be decrypted."
    }, body

assert_sanitized_failure({
    "encrypted_temperature": "not-json",
    "temperature": 88.0,
    "heart_rate": 188,
})
assert_sanitized_failure({
    "encrypted_temperature": json.dumps({"unsupported": "ciphertext-format"}),
    "temperature": 88.0,
    "heart_rate": 188,
})

with SessionLocal() as db:
    envelope = json.loads(original_envelope_text)
    ciphertext = bytearray(base64.b64decode(envelope["ciphertext"]))
    ciphertext[0] ^= 1
    envelope["ciphertext"] = base64.b64encode(ciphertext).decode("ascii")
assert_sanitized_failure({
    "encrypted_temperature": json.dumps(envelope),
    "temperature": 88.0,
    "heart_rate": 188,
})

with SessionLocal() as db:
    valid_envelope = main.sensor_encryption.encrypt(
        main.SensorReadingMetadata(
            patient_id="SENSOR_TEST_PATIENT",
            device_id="SENSOR_TEST_DEVICE",
            actor_id="HCW001",
            recorded_at=recorded_at,
            blockchain_transaction_id="wrong-transaction-id",
        ),
        temperature=36.5,
        heart_rate=72,
    )
assert_sanitized_failure({
    "encrypted_temperature": json.dumps(valid_envelope),
    "temperature": 88.0,
    "heart_rate": 188,
})

with SessionLocal() as db:
    db.query(SensorReading).filter_by(
        id=accepted["reading_id"]
    ).update({
        "encrypted_temperature": original_envelope_text,
        "encrypted_heart_rate": original_heart_rate_envelope_text,
        "temperature": None,
        "heart_rate": None,
        "actor_id": "ALTERED_ACTOR",
    })
    db.commit()
status, body = get_sensor_route()
assert status == 500
assert body == {"detail": "Sensor reading data could not be decrypted."}

print("PASS: independent encrypted writes, legacy reads, SpO2 rejection, patient routes, and sanitized failures")
"""
        with tempfile.TemporaryDirectory(
            prefix="healthcare-api-sensor-encryption-"
        ) as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "DATABASE_URL": f"sqlite:///{temp_path / 'sensor.sqlite'}",
                    "IDENTITY_KEY_DIR": str(temp_path / "identity_keys"),
                    "JWT_SECRET": "synthetic-test-jwt-secret-value-0123456789",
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
