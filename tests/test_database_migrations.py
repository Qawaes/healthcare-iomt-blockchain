import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

import config.database as database_config
from config.database import Base
from models.healthcare import (
    BlockchainTransaction,
    HealthcareWorker,
    IoMTDevice,
    Patient,
    SecurityEvent,
    SensorReading,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SQLITE_ALEMBIC_CONFIG = PROJECT_ROOT / "alembic.sqlite.ini"
BASE_REVISION = "sql0001base"
TEMPERATURE_REVISION = "sql0002temp"
HEAD_REVISION = "sql0006alertchain"


class DatabaseMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="healthcare-migration-test-")
        self.database_path = Path(self.temp_dir.name) / "migration.sqlite"
        self.database_url = f"sqlite:///{self.database_path}"
        self.engine = create_engine(self.database_url)
        self.config = Config(str(SQLITE_ALEMBIC_CONFIG))

    def tearDown(self):
        self.engine.dispose()
        self.temp_dir.cleanup()

    def migrate(self, revision):
        with patch.dict(os.environ, {"SQLITE_DATABASE_URL": self.database_url}):
            command.upgrade(self.config, revision)

    def downgrade(self, revision):
        with patch.dict(os.environ, {"SQLITE_DATABASE_URL": self.database_url}):
            command.downgrade(self.config, revision)

    def current_revision(self):
        with self.engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()

    def test_fresh_upgrade_and_model_schema_consistency(self):
        self.migrate("head")

        self.assertEqual(self.current_revision(), HEAD_REVISION)
        self.assertEqual(
            set(inspect(self.engine).get_table_names()),
            {
                "alembic_version",
                "authentication_challenges",
                "authentication_rate_limits",
                "blockchain_transactions",
                "devices",
                "hardware_alerts",
                "healthcare_workers",
                "patients",
                "security_events",
                "sensor_readings",
            },
        )

        with self.engine.connect() as connection:
            diffs = compare_metadata(
                MigrationContext.configure(connection),
                Base.metadata,
            )
        self.assertEqual(diffs, [])

    def test_all_six_tables_generate_primary_keys(self):
        self.migrate("head")
        with Session(self.engine) as session:
            patient = Patient(patient_id="PK_PATIENT")
            worker = HealthcareWorker(
                actor_id="PK_ACTOR",
                username="PK_USER",
                role="WORKER",
            )
            device = IoMTDevice(device_id="PK_DEVICE", device_type="ESP32")
            session.add_all((patient, worker, device))
            session.flush()

            reading = SensorReading(
                patient_id=patient.patient_id,
                device_id=device.device_id,
                actor_id=worker.actor_id,
                temperature=36.5,
                recorded_at=patient.created_at,
            )
            event = SecurityEvent(
                event_type="TEST",
                status="SUCCESS",
                actor_id=worker.actor_id,
                device_id=device.device_id,
            )
            transaction = BlockchainTransaction(
                transaction_id="PK_TRANSACTION",
                transaction_type="TEST",
                transaction_hash="hash",
            )
            session.add_all((reading, event, transaction))
            session.flush()
            ids = (
                patient.id,
                worker.id,
                device.id,
                reading.id,
                event.id,
                transaction.id,
            )

        self.assertTrue(all(isinstance(value, int) and value > 0 for value in ids))

    def test_primary_key_types_compile_for_sqlite_and_postgresql(self):
        id_columns = [
            table.c.id
            for table in Base.metadata.sorted_tables
            if "id" in table.c
        ]
        self.assertEqual(len(id_columns), 7)
        for column in id_columns:
            self.assertEqual(column.type.compile(dialect=sqlite.dialect()), "INTEGER")
            self.assertEqual(column.type.compile(dialect=postgresql.dialect()), "BIGINT")

    def test_existing_reading_survives_temperature_nullability_upgrade(self):
        self.migrate(BASE_REVISION)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('PRESERVED_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sensor_readings "
                    "(patient_id, device_id, actor_id, temperature, recorded_at, created_at) "
                    "VALUES ('PRESERVED_PATIENT', 'DEVICE', 'ACTOR', 36.50, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            reading_id = connection.execute(
                text("SELECT id FROM sensor_readings")
            ).scalar_one()

        self.migrate(TEMPERATURE_REVISION)
        with self.engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT id, patient_id, temperature, encrypted_temperature "
                    "FROM sensor_readings WHERE id = :id"
                ),
                {"id": reading_id},
            ).one()

        self.assertEqual(row.id, reading_id)
        self.assertEqual(row.patient_id, "PRESERVED_PATIENT")
        self.assertEqual(float(row.temperature), 36.5)
        self.assertIsNone(row.encrypted_temperature)

    def test_username_backfill_and_uniqueness(self):
        self.migrate(BASE_REVISION)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, role, authorized, created_at) "
                    "VALUES ('EXISTING_ACTOR', 'WORKER', 1, CURRENT_TIMESTAMP)"
                )
            )

        self.migrate("head")
        with self.engine.connect() as connection:
            username = connection.execute(
                text(
                    "SELECT username FROM healthcare_workers "
                    "WHERE actor_id = 'EXISTING_ACTOR'"
                )
            ).scalar_one()
        self.assertEqual(username, "EXISTING_ACTOR")

        with self.assertRaises(IntegrityError):
            with self.engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO healthcare_workers "
                        "(actor_id, username, role, authorized, totp_enabled, created_at) "
                        "VALUES ('ANOTHER_ACTOR', 'EXISTING_ACTOR', 'WORKER', 1, 0, "
                        "CURRENT_TIMESTAMP)"
                    )
                )

    def test_downgrade_refuses_to_drop_auth_or_sensor_data(self):
        self.migrate("head")
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('GUARDED_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, username, role, authorized, password_hash, "
                    "totp_secret_encrypted, totp_enabled, last_totp_counter, created_at) "
                    "VALUES ('GUARDED_ACTOR', 'GUARDED_USER', 'WORKER', 1, "
                    "'HASH_VALUE', 'ENCRYPTED_TOTP_VALUE', 1, 7, CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sensor_readings "
                    "(patient_id, device_id, actor_id, temperature, heart_rate, "
                    "encrypted_temperature, encrypted_heart_rate, spo2, recorded_at, created_at) "
                    "VALUES ('GUARDED_PATIENT', 'DEVICE', 'GUARDED_ACTOR', 36.5, 72, "
                    "'ENCRYPTED_TEMP_VALUE', 'ENCRYPTED_HR_VALUE', 98, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )

        with self.assertRaisesRegex(RuntimeError, "Refusing to downgrade"):
            self.downgrade(BASE_REVISION)

        self.assertEqual(self.current_revision(), "sql0003recon")
        with self.engine.connect() as connection:
            worker = connection.execute(
                text(
                    "SELECT password_hash, totp_secret_encrypted, totp_enabled "
                    "FROM healthcare_workers WHERE actor_id = 'GUARDED_ACTOR'"
                )
            ).one()
            reading = connection.execute(
                text(
                    "SELECT heart_rate, encrypted_temperature, encrypted_heart_rate, spo2 "
                    "FROM sensor_readings WHERE patient_id = 'GUARDED_PATIENT'"
                )
            ).one()
        self.assertEqual(worker.password_hash, "HASH_VALUE")
        self.assertEqual(worker.totp_secret_encrypted, "ENCRYPTED_TOTP_VALUE")
        self.assertEqual(worker.totp_enabled, 1)
        self.assertEqual(reading.heart_rate, 72)
        self.assertEqual(reading.encrypted_temperature, "ENCRYPTED_TEMP_VALUE")
        self.assertEqual(reading.encrypted_heart_rate, "ENCRYPTED_HR_VALUE")
        self.assertEqual(float(reading.spo2), 98.0)

    def test_downgrade_refuses_encrypted_temperature_loss_before_schema_changes(self):
        self.migrate("head")
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('ENCRYPTED_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sensor_readings "
                    "(patient_id, device_id, actor_id, temperature, "
                    "encrypted_temperature, recorded_at, created_at) "
                    "VALUES ('ENCRYPTED_PATIENT', 'DEVICE', 'ACTOR', 36.5, "
                    "'ENCRYPTED_VALUE', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )

        with self.assertRaisesRegex(RuntimeError, "Refusing to downgrade"):
            self.downgrade(BASE_REVISION)

        self.assertEqual(self.current_revision(), "sql0003recon")
        with self.engine.connect() as connection:
            encrypted_value = connection.execute(
                text(
                    "SELECT encrypted_temperature FROM sensor_readings "
                    "WHERE patient_id='ENCRYPTED_PATIENT'"
                )
            ).scalar_one()
        self.assertEqual(encrypted_value, "ENCRYPTED_VALUE")

    def test_totp_downgrade_refuses_to_drop_pending_enrollment(self):
        self.migrate("head")
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, username, role, authorized, "
                    "totp_pending_secret_envelope, created_at) "
                    "VALUES ('TOTP_ACTOR', 'TOTP_USER', 'WORKER', 1, "
                    "'TEST_ENVELOPE', CURRENT_TIMESTAMP)"
                )
            )

        with self.assertRaisesRegex(RuntimeError, "active TOTP"):
            self.downgrade("sql0003recon")

        # sql0005 (additive, empty tables) may have downgraded before the
        # TOTP guard in sql0004 refused.
        self.assertIn(
            self.current_revision(), (HEAD_REVISION, "sql0004auth2fa", "sql0005hwalerts")
        )
        with self.engine.connect() as connection:
            envelope = connection.execute(
                text(
                    "SELECT totp_pending_secret_envelope FROM healthcare_workers "
                    "WHERE actor_id='TOTP_ACTOR'"
                )
            ).scalar_one()
        self.assertEqual(envelope, "TEST_ENVELOPE")

    def test_safe_downgrade_preserves_core_rows(self):
        self.migrate(BASE_REVISION)
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('SAFE_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, role, authorized, created_at) "
                    "VALUES ('SAFE_ACTOR', 'WORKER', 1, CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sensor_readings "
                    "(patient_id, device_id, actor_id, temperature, recorded_at, created_at) "
                    "VALUES ('SAFE_PATIENT', 'DEVICE', 'SAFE_ACTOR', 36.5, "
                    "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )

        self.migrate("head")
        self.downgrade(BASE_REVISION)
        self.assertEqual(self.current_revision(), BASE_REVISION)

        with self.engine.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM patients WHERE patient_id='SAFE_PATIENT'")
                ).scalar_one(),
                1,
            )
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM healthcare_workers "
                        "WHERE actor_id='SAFE_ACTOR'"
                    )
                ).scalar_one(),
                1,
            )
            self.assertEqual(
                float(
                    connection.execute(
                        text(
                            "SELECT temperature FROM sensor_readings "
                            "WHERE patient_id='SAFE_PATIENT'"
                        )
                    ).scalar_one()
                ),
                36.5,
            )

    def test_forward_revision_removes_duplicate_constraint_on_sqlite(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO alembic_version (version_num) VALUES "
                "('a6d7e8f91234')"
            )
            connection.exec_driver_sql(
                "CREATE TABLE healthcare_workers ("
                "id BIGINT NOT NULL PRIMARY KEY, actor_id VARCHAR(100) NOT NULL, "
                "role VARCHAR(50) NOT NULL, authorized BOOLEAN NOT NULL, "
                "created_at DATETIME NOT NULL, username VARCHAR(100) NOT NULL, "
                "password_hash TEXT, totp_secret_encrypted TEXT, "
                "totp_enabled BOOLEAN NOT NULL DEFAULT 0, "
                "last_totp_counter BIGINT, "
                "CONSTRAINT uq_healthcare_workers_username UNIQUE (username))"
            )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX ix_healthcare_workers_actor_id "
                "ON healthcare_workers (actor_id)"
            )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX ix_healthcare_workers_username "
                "ON healthcare_workers (username)"
            )
            connection.exec_driver_sql(
                "CREATE TABLE sensor_readings ("
                "id BIGINT NOT NULL PRIMARY KEY, temperature NUMERIC(5,2), "
                "encrypted_temperature TEXT, heart_rate INTEGER, "
                "encrypted_heart_rate TEXT, spo2 NUMERIC(5,2))"
            )
            connection.exec_driver_sql(
                "INSERT INTO healthcare_workers "
                "(id, actor_id, role, authorized, created_at, username, password_hash) "
                "VALUES (1, 'ACTOR', 'WORKER', 1, CURRENT_TIMESTAMP, 'ACTOR', "
                "'PRESERVED_HASH')"
            )

        config = Config()
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", self.database_url)
        with (
            patch.dict(os.environ, {"DATABASE_URL": self.database_url}),
            patch.object(database_config, "DATABASE_URL", self.database_url),
        ):
            command.upgrade(config, "b7e8f9012c34")

        self.assertEqual(self.current_revision(), "b7e8f9012c34")
        inspector = inspect(self.engine)
        self.assertEqual(
            inspector.get_unique_constraints("healthcare_workers"),
            [],
        )
        username_indexes = [
            index
            for index in inspector.get_indexes("healthcare_workers")
            if index["name"] == "ix_healthcare_workers_username"
        ]
        self.assertEqual(len(username_indexes), 1)
        self.assertTrue(username_indexes[0]["unique"])
        with self.engine.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT password_hash FROM healthcare_workers "
                        "WHERE actor_id='ACTOR'"
                    )
                ).scalar_one(),
                "PRESERVED_HASH",
            )

        with self.assertRaisesRegex(RuntimeError, "Refusing to continue downgrade"):
            with (
                patch.dict(os.environ, {"DATABASE_URL": self.database_url}),
                patch.object(database_config, "DATABASE_URL", self.database_url),
            ):
                command.downgrade(config, "a6d7e8f91234")
        self.assertEqual(self.current_revision(), "b7e8f9012c34")


if __name__ == "__main__":
    unittest.main()
