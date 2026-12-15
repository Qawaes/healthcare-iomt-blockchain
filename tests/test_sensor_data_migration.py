import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from blockchain.encryption import AESGCMEncryption
from blockchain.sensor_encryption import (
    SensorEncryptionAdapter,
    SensorReadingMetadata,
    derive_sensor_key,
)
from blockchain.sensor_envelope import encrypt_measurements
from config.database import Base
from models.healthcare import Patient, SensorReading
from scripts.migrate_sensor_measurements import (
    SensorMigrationError,
    migrate_sensor_readings,
)


class SensorDataMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="healthcare-sensor-backfill-"
        )
        self.engine = create_engine(
            f"sqlite:///{Path(self.temp_dir.name) / 'sensor.sqlite'}"
        )
        Base.metadata.create_all(self.engine)
        self.master_key = b"0123456789abcdef0123456789abcdef"
        self.adapter = SensorEncryptionAdapter(self.master_key)
        self.legacy_encryption = AESGCMEncryption(self.master_key)
        with Session(self.engine) as session:
            session.add(Patient(patient_id="BACKFILL_PATIENT"))
            session.commit()

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def add_reading(
        self,
        *,
        temperature=None,
        heart_rate=None,
        encrypted_temperature=None,
        encrypted_heart_rate=None,
        transaction_id="BACKFILL_TRANSACTION",
        recorded_at=None,
    ):
        reading = SensorReading(
            patient_id="BACKFILL_PATIENT",
            device_id="BACKFILL_DEVICE",
            actor_id="BACKFILL_ACTOR",
            temperature=temperature,
            heart_rate=heart_rate,
            encrypted_temperature=encrypted_temperature,
            encrypted_heart_rate=encrypted_heart_rate,
            recorded_at=recorded_at or datetime.now(timezone.utc),
            blockchain_transaction_id=transaction_id,
        )
        with Session(self.engine) as session:
            session.add(reading)
            session.commit()
            return reading.id

    def migrate(self):
        with Session(self.engine) as session, session.begin():
            return migrate_sensor_readings(
                session,
                self.adapter,
                self.legacy_encryption,
            )

    def test_backfill_is_idempotent_and_preserves_existing_ciphertext(self):
        self.add_reading(temperature=36.5, heart_rate=72)
        metadata = SensorReadingMetadata(
            patient_id="BACKFILL_PATIENT",
            device_id="BACKFILL_DEVICE",
            actor_id="BACKFILL_ACTOR",
            recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            blockchain_transaction_id="BACKFILL_TRANSACTION",
        )
        existing_temperature = self.adapter.encrypt_measurement(
            SensorReadingMetadata(
                patient_id="BACKFILL_PATIENT",
                device_id="BACKFILL_DEVICE",
                actor_id="BACKFILL_ACTOR",
                recorded_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                blockchain_transaction_id="BACKFILL_TRANSACTION",
            ),
            field="temperature",
            value=37.25,
        )
        self.add_reading(
            temperature=37.25,
            heart_rate=81,
            encrypted_temperature=json.dumps(existing_temperature),
            recorded_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        combined = encrypt_measurements(
            {"temperature": 38.0, "heart_rate": 84},
            derive_sensor_key(self.master_key),
            self.adapter.key_id,
            metadata.authenticated_data(),
        )
        self.add_reading(
            temperature=38.0,
            heart_rate=84,
            encrypted_temperature=json.dumps(combined),
            recorded_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        )
        legacy_temperature = self.legacy_encryption.encrypt_json(
            {"temperature": 39.0}
        )
        legacy_heart_rate = self.legacy_encryption.encrypt_json(
            {"heart_rate": 88}
        )
        self.add_reading(
            temperature=39.0,
            heart_rate=88,
            encrypted_temperature=json.dumps(legacy_temperature),
            encrypted_heart_rate=json.dumps(legacy_heart_rate),
            recorded_at=datetime(2026, 1, 3, tzinfo=timezone.utc),
        )
       
        
      

        before_ids = self._reading_ids()
        first_counts = self.migrate()
        second_counts = self.migrate()
        self.assertEqual(self._reading_ids(), before_ids)
        self.assertEqual(first_counts["plaintext_cleared"], 8)
        self.assertEqual(second_counts["encrypted"], 0)
        self.assertEqual(second_counts["plaintext_cleared"], 0)

        with Session(self.engine) as session:
            readings = session.query(SensorReading).order_by(
                SensorReading.id
            ).all()
            self.assertEqual(len(readings), 4)
            for reading in readings:
                self.assertIsNone(reading.temperature)
                self.assertIsNone(reading.heart_rate)
            self.assertEqual(
                json.loads(readings[1].encrypted_temperature),
                existing_temperature,
            )
            self.assertEqual(
                json.loads(readings[2].encrypted_temperature)["measurement"],
                "temperature",
            )
            self.assertEqual(
                json.loads(readings[2].encrypted_heart_rate)["measurement"],
                "heart_rate",
            )
            self.assertEqual(
                json.loads(readings[3].encrypted_temperature)["measurement"],
                "temperature",
            )
            self.assertEqual(
                json.loads(readings[3].encrypted_heart_rate)["measurement"],
                "heart_rate",
            )
    def test_conflicting_ciphertext_rolls_back_without_clearing_plaintext(self):
        encrypted = self.adapter.encrypt_measurement(
            SensorReadingMetadata(
                patient_id="BACKFILL_PATIENT",
                device_id="BACKFILL_DEVICE",
                actor_id="BACKFILL_ACTOR",
                recorded_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                blockchain_transaction_id="BACKFILL_TRANSACTION",
            ),
            field="temperature",
            value=37.0,
        )
        reading_id = self.add_reading(
            temperature=36.0,
            encrypted_temperature=json.dumps(encrypted),
            recorded_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        with self.assertRaises(SensorMigrationError):
            self.migrate()
        with Session(self.engine) as session:
            row = session.get(SensorReading, reading_id)
            self.assertEqual(float(row.temperature), 36.0)
            self.assertEqual(row.encrypted_temperature, json.dumps(encrypted))

    def test_missing_transaction_metadata_fails_without_losing_plaintext(self):
        reading_id = self.add_reading(
            temperature=36.5,
            transaction_id=None,
        )
        with self.assertRaises(SensorMigrationError):
            self.migrate()
        with Session(self.engine) as session:
            row = session.get(SensorReading, reading_id)
            self.assertEqual(float(row.temperature), 36.5)
            self.assertIsNone(row.encrypted_temperature)

    def _reading_ids(self):
        with Session(self.engine) as session:
            return [
                row.id
                for row in session.query(SensorReading)
                .order_by(SensorReading.id)
                .all()
            ]


if __name__ == "__main__":
    unittest.main()
