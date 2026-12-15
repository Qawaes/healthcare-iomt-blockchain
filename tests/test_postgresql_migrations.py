import getpass
import importlib.util
import os
import subprocess
import tempfile
import unittest
import uuid
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import URL, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_HEAD = "e5c7d9f1a3b4"

with patch.dict(os.environ, {"DATABASE_URL": "sqlite://"}):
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


@unittest.skipUnless(
    os.environ.get("RUN_POSTGRESQL_MIGRATION_TESTS") == "1",
    "Set RUN_POSTGRESQL_MIGRATION_TESTS=1 to run against a private temporary cluster.",
)
class PostgreSQLMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != "posix" or not hasattr(os, "geteuid") or os.geteuid() == 0:
            raise unittest.SkipTest("The temporary PostgreSQL cluster requires a non-root POSIX user.")
        if importlib.util.find_spec("psycopg2") is None:
            raise unittest.SkipTest("Install or expose the psycopg2 driver before opting in.")

        candidates = sorted(
            Path("/usr/lib/postgresql").glob("*/bin/initdb"),
            key=lambda path: int(path.parent.parent.name),
            reverse=True,
        )
        cls.pg_bin = next(
            (
                path.parent
                for path in candidates
                if all((path.parent / name).is_file() for name in ("pg_ctl", "createdb"))
            ),
            None,
        )
        if cls.pg_bin is None:
            raise unittest.SkipTest("PostgreSQL initdb, pg_ctl, and createdb tools are required.")

        cls.test_user = getpass.getuser()
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="healthcare-pg-validation-")
        cls.root = Path(cls.temp_dir.name)
        cls.data_dir = cls.root / "data"
        cls.socket_dir = cls.root / "socket"
        cls.socket_dir.mkdir(mode=0o700)
        cls.log_path = cls.root / "postgres.log"
        cls.port = "55439"
        cls.server_started = False

        subprocess_args = [
            str(cls.pg_bin / "initdb"),
            "-D",
            str(cls.data_dir),
            "--username",
            cls.test_user,
            "--auth-local=peer",
            "--auth-host=scram-sha-256",
            "--no-instructions",
        ]
        try:
            subprocess.run(subprocess_args, check=True, capture_output=True, text=True)
            subprocess.run(
                [
                    str(cls.pg_bin / "pg_ctl"),
                    "-D",
                    str(cls.data_dir),
                    "-l",
                    str(cls.log_path),
                    "-o",
                    (
                        "-c listen_addresses='' "
                        f"-c unix_socket_directories='{cls.socket_dir}' "
                        f"-c port={cls.port}"
                    ),
                    "start",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            cls.server_started = True
            cls._verify_isolation()

            suffix = uuid.uuid4().hex[:12]
            cls.databases = {
                key: f"healthcare_migration_test_{key}_{suffix}"
                for key in (
                    "fresh",
                    "upgrade",
                    "worker_guard",
                    "totp_guard",
                    "sensor_guard",
                    "safe_down",
                )
            }
            for database in cls.databases.values():
                subprocess.run(
                    [
                        str(cls.pg_bin / "createdb"),
                        "-h",
                        str(cls.socket_dir),
                        "-p",
                        cls.port,
                        "-U",
                        cls.test_user,
                        database,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
        except Exception:
            if cls.server_started:
                subprocess.run(
                    [
                        str(cls.pg_bin / "pg_ctl"),
                        "-D",
                        str(cls.data_dir),
                        "-m",
                        "fast",
                        "stop",
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                )
            cls.temp_dir.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "server_started", False):
            result = subprocess.run(
                [
                    str(cls.pg_bin / "pg_ctl"),
                    "-D",
                    str(cls.data_dir),
                    "-m",
                    "fast",
                    "stop",
                ],
                check=False,
                capture_output=True,
                text=True,
            )
            if result.returncode:
                raise RuntimeError(
                    "Could not stop the temporary PostgreSQL cluster; "
                    f"its files remain at {cls.root}."
                )
        if hasattr(cls, "temp_dir"):
            cls.temp_dir.cleanup()

    @classmethod
    def _url(cls, database):
        return URL.create(
            "postgresql+psycopg2",
            username=cls.test_user,
            database=database,
            query={"host": str(cls.socket_dir), "port": cls.port},
        ).render_as_string(hide_password=True)

    @classmethod
    def _verify_isolation(cls):
        engine = create_engine(cls._url("postgres"))
        try:
            with engine.connect() as connection:
                data_dir = Path(connection.execute(text("SHOW data_directory")).scalar_one()).resolve()
                listen_addresses = connection.execute(
                    text("SHOW listen_addresses")
                ).scalar_one()
                server_address = connection.execute(
                    text("SELECT inet_server_addr()")
                ).scalar_one()
                current_user = connection.execute(
                    text("SELECT current_user")
                ).scalar_one()
                current_database = connection.execute(
                    text("SELECT current_database()")
                ).scalar_one()
            if not data_dir.is_relative_to(cls.root.resolve()):
                raise RuntimeError("PostgreSQL data directory is outside the task's private temporary directory.")
            if listen_addresses or server_address is not None:
                raise RuntimeError("The test PostgreSQL server unexpectedly accepts TCP connections.")
            if current_user != cls.test_user or current_database != "postgres":
                raise RuntimeError("The temporary PostgreSQL cluster identity check failed.")
        finally:
            engine.dispose()

    @classmethod
    def _migrate(cls, database, action, revision):
        database_url = cls._url(database)
        config = Config()
        config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
        config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
        with patch.dict(os.environ, {"DATABASE_URL": database_url}):
            with patch.object(database_config, "DATABASE_URL", database_url):
                getattr(command, action)(config, revision)

    @classmethod
    def _engine(cls, database):
        return create_engine(cls._url(database))

    @staticmethod
    def _current_revision(engine):
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()

    def test_production_migrations_and_postgresql_behavior(self):
        fresh = self._engine(self.databases["fresh"])
        self._migrate(self.databases["fresh"], "upgrade", "head")
        self.assertEqual(self._current_revision(fresh), PRODUCTION_HEAD)

        expected_tables = {
            "alembic_version",
            "authentication_challenges",
            "authentication_rate_limits",
            "patients",
            "healthcare_workers",
            "devices",
            "sensor_readings",
            "security_events",
            "blockchain_transactions",
        }
        self.assertEqual(set(inspect(fresh).get_table_names()), expected_tables)
        with fresh.connect() as connection:
            differences = compare_metadata(
                MigrationContext.configure(connection),
                Base.metadata,
            )
        self.assertEqual(differences, [])

        inspector = inspect(fresh)
        for table in (
            "patients",
            "healthcare_workers",
            "devices",
            "sensor_readings",
            "security_events",
            "blockchain_transactions",
        ):
            columns = {column["name"]: column for column in inspector.get_columns(table)}
            self.assertEqual(str(columns["id"]["type"]).upper(), "BIGINT")
            self.assertFalse(columns["id"]["nullable"])
            with fresh.connect() as connection:
                sequence = connection.execute(
                    text("SELECT pg_get_serial_sequence(:table_name, 'id')"),
                    {"table_name": table},
                ).scalar_one()
            self.assertIsNotNone(sequence)

        reading_columns = {
            column["name"]: column
            for column in inspector.get_columns("sensor_readings")
        }
        self.assertTrue(reading_columns["recorded_at"]["type"].timezone)
        worker_constraints = inspector.get_unique_constraints("healthcare_workers")
        self.assertFalse(
            any(
                constraint["name"] == "uq_healthcare_workers_username"
                for constraint in worker_constraints
            )
        )
        username_indexes = [
            index
            for index in inspector.get_indexes("healthcare_workers")
            if index["name"] == "ix_healthcare_workers_username"
        ]
        self.assertEqual(len(username_indexes), 1)
        self.assertTrue(username_indexes[0]["unique"])

        now = datetime.now(timezone.utc)
        with Session(fresh) as session:
            patient = Patient(patient_id="PG_PATIENT", created_at=now)
            worker = HealthcareWorker(
                actor_id="PG_ACTOR",
                username="PG_USER",
                role="CLINICIAN",
                created_at=now,
            )
            device = IoMTDevice(
                device_id="PG_DEVICE",
                device_type="ESP32",
                created_at=now,
            )
            session.add_all((patient, worker, device))
            session.flush()

            reading = SensorReading(
                patient_id=patient.patient_id,
                device_id=device.device_id,
                actor_id=worker.actor_id,
                temperature=36.5,
                recorded_at=now,
                created_at=now,
            )
            event = SecurityEvent(
                event_type="TEST",
                status="OK",
                actor_id=worker.actor_id,
                device_id=device.device_id,
                created_at=now,
            )
            transaction = BlockchainTransaction(
                transaction_id="PG_TX",
                transaction_type="TEST",
                transaction_hash="synthetic-hash",
                created_at=now,
            )
            session.add_all((reading, event, transaction))
            session.flush()
            generated_ids = (
                patient.id,
                worker.id,
                device.id,
                reading.id,
                event.id,
                transaction.id,
            )
            self.assertTrue(
                all(isinstance(value, int) and value > 0 for value in generated_ids)
            )
            session.commit()

        with fresh.connect() as connection:
            for table in (
                "patients",
                "healthcare_workers",
                "devices",
                "sensor_readings",
                "security_events",
                "blockchain_transactions",
            ):
                self.assertGreater(
                    connection.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one(),
                    0,
                    f"No inserted row could be read from {table}.",
                )

        with fresh.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, username, role, authorized, created_at) "
                    "VALUES ('PG_TOTP_DEFAULT', 'PG_TOTP_DEFAULT', 'CLINICIAN', "
                    "TRUE, CURRENT_TIMESTAMP)"
                )
            )
            self.assertFalse(
                connection.execute(
                    text(
                        "SELECT totp_enabled FROM healthcare_workers "
                        "WHERE actor_id='PG_TOTP_DEFAULT'"
                    )
                ).scalar_one()
            )

        with self.assertRaises(IntegrityError):
            with fresh.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO healthcare_workers "
                        "(actor_id, username, role, authorized, created_at) "
                        "VALUES ('PG_DUP_ACTOR', 'PG_USER', 'CLINICIAN', TRUE, "
                        "CURRENT_TIMESTAMP)"
                    )
                )
        with self.assertRaises(IntegrityError):
            with Session(fresh) as session:
                session.add(
                    SensorReading(
                        patient_id="PG_MISSING_PATIENT",
                        device_id="D",
                        actor_id="A",
                        temperature=36,
                        recorded_at=now,
                    )
                )
                session.flush()

        with fresh.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('PG_CRUD_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            patient_id = connection.execute(
                text("SELECT id FROM patients WHERE patient_id='PG_CRUD_PATIENT'")
            ).scalar_one()
            connection.execute(
                text("UPDATE patients SET patient_id='PG_CRUD_UPDATED' WHERE id=:id"),
                {"id": patient_id},
            )
            self.assertEqual(
                connection.execute(
                    text("SELECT patient_id FROM patients WHERE id=:id"),
                    {"id": patient_id},
                ).scalar_one(),
                "PG_CRUD_UPDATED",
            )
            connection.execute(
                text("DELETE FROM patients WHERE id=:id"),
                {"id": patient_id},
            )
            self.assertEqual(
                connection.execute(
                    text("SELECT COUNT(*) FROM patients WHERE id=:id"),
                    {"id": patient_id},
                ).scalar_one(),
                0,
            )
        fresh.dispose()

        upgrade = self._engine(self.databases["upgrade"])
        self._migrate(self.databases["upgrade"], "upgrade", "4effe3a93464")
        with upgrade.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('HISTORIC_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sensor_readings "
                    "(patient_id, device_id, actor_id, temperature, recorded_at, created_at) "
                    "VALUES ('HISTORIC_PATIENT', 'HISTORIC_DEVICE', "
                    "'HISTORIC_ACTOR', 36.5, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, role, authorized, created_at) "
                    "VALUES ('HISTORIC_ACTOR', 'CLINICIAN', TRUE, CURRENT_TIMESTAMP)"
                )
            )
        self._migrate(self.databases["upgrade"], "upgrade", "7b2c9d1e4f60")
        with upgrade.connect() as connection:
            preserved_reading = connection.execute(
                text(
                    "SELECT patient_id, temperature, encrypted_temperature "
                    "FROM sensor_readings WHERE patient_id='HISTORIC_PATIENT'"
                )
            ).one()
        self.assertEqual(preserved_reading.patient_id, "HISTORIC_PATIENT")
        self.assertEqual(float(preserved_reading.temperature), 36.5)
        self.assertIsNone(preserved_reading.encrypted_temperature)
        self._migrate(self.databases["upgrade"], "upgrade", "a6d7e8f91234")
        with upgrade.connect() as connection:
            username = connection.execute(
                text(
                    "SELECT username FROM healthcare_workers "
                    "WHERE actor_id='HISTORIC_ACTOR'"
                )
            ).scalar_one()
        self.assertEqual(username, "HISTORIC_ACTOR")
        self.assertEqual(
            self._current_revision(upgrade),
            "a6d7e8f91234",
        )
        self.assertTrue(
            any(
                constraint["name"] == "uq_healthcare_workers_username"
                for constraint in inspect(upgrade).get_unique_constraints(
                    "healthcare_workers"
                )
            )
        )
        self._migrate(self.databases["upgrade"], "upgrade", PRODUCTION_HEAD)
        self.assertFalse(
            any(
                constraint["name"] == "uq_healthcare_workers_username"
                for constraint in inspect(upgrade).get_unique_constraints(
                    "healthcare_workers"
                )
            )
        )
        self.assertTrue(
            any(
                index["name"] == "ix_healthcare_workers_username" and index["unique"]
                for index in inspect(upgrade).get_indexes("healthcare_workers")
            )
        )
        upgrade.dispose()

        worker_guard = self._engine(self.databases["worker_guard"])
        self._migrate(self.databases["worker_guard"], "upgrade", "head")
        with worker_guard.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, username, role, authorized, password_hash, created_at) "
                    "VALUES ('GUARD_ACTOR', 'GUARD_USER', 'CLINICIAN', TRUE, "
                    "'synthetic-hash', CURRENT_TIMESTAMP)"
                )
            )
        with self.assertRaisesRegex(RuntimeError, "Refusing to continue downgrade"):
            self._migrate(
                self.databases["worker_guard"],
                "downgrade",
                "a6d7e8f91234",
            )
        self.assertEqual(self._current_revision(worker_guard), PRODUCTION_HEAD)
        with worker_guard.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT password_hash FROM healthcare_workers "
                        "WHERE actor_id='GUARD_ACTOR'"
                    )
                ).scalar_one(),
                "synthetic-hash",
            )
        with worker_guard.begin() as connection:
            connection.execute(
                text("DELETE FROM healthcare_workers WHERE actor_id='GUARD_ACTOR'")
            )
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, username, role, authorized, totp_secret_encrypted, "
                    "totp_enabled, last_totp_counter, created_at) "
                    "VALUES ('TOTP_ACTOR', 'TOTP_USER', 'CLINICIAN', TRUE, "
                    "'synthetic-totp', TRUE, 12, CURRENT_TIMESTAMP)"
                )
            )
        with self.assertRaisesRegex(RuntimeError, "Refusing to continue downgrade"):
            self._migrate(
                self.databases["worker_guard"],
                "downgrade",
                "a6d7e8f91234",
            )
        self.assertEqual(self._current_revision(worker_guard), PRODUCTION_HEAD)
        worker_guard.dispose()

        totp_guard = self._engine(self.databases["totp_guard"])
        self._migrate(self.databases["totp_guard"], "upgrade", "head")
        with totp_guard.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO healthcare_workers "
                    "(actor_id, username, role, authorized, created_at) "
                    "VALUES ('TOTP_GUARD_ACTOR', 'TOTP_GUARD_USER', "
                    "'CLINICIAN', TRUE, CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO authentication_challenges "
                    "(challenge_id, actor_id, purpose, expires_at, attempt_count) "
                    "VALUES ('TOTP_GUARD_CHALLENGE', 'TOTP_GUARD_ACTOR', "
                    "'totp', CURRENT_TIMESTAMP + INTERVAL '1 minute', 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO authentication_rate_limits "
                    "(rate_key, window_started_at, attempt_count) "
                    "VALUES (:rate_key, CURRENT_TIMESTAMP, 1)"
                ),
                {"rate_key": "a" * 64},
            )
        with self.assertRaisesRegex(RuntimeError, "active TOTP, challenge, or rate-limit state"):
            self._migrate(
                self.databases["totp_guard"],
                "downgrade",
                "b7e8f9012c34",
            )
        self.assertEqual(self._current_revision(totp_guard), PRODUCTION_HEAD)
        with totp_guard.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM authentication_challenges "
                        "WHERE challenge_id='TOTP_GUARD_CHALLENGE'"
                    )
                ).scalar_one(),
                1,
            )
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM authentication_rate_limits "
                        "WHERE rate_key=:rate_key"
                    ),
                    {"rate_key": "a" * 64},
                ).scalar_one(),
                1,
            )
        totp_guard.dispose()

        sensor_guard = self._engine(self.databases["sensor_guard"])
        self._migrate(self.databases["sensor_guard"], "upgrade", "head")
        with sensor_guard.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patients (patient_id, created_at) "
                    "VALUES ('GUARD_PATIENT', CURRENT_TIMESTAMP)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sensor_readings "
                    "(patient_id, device_id, actor_id, temperature, heart_rate, "
                    "recorded_at, created_at) VALUES ('GUARD_PATIENT', 'D', 'A', "
                    "36.5, 72, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        with self.assertRaisesRegex(RuntimeError, "Refusing to continue downgrade"):
            self._migrate(
                self.databases["sensor_guard"],
                "downgrade",
                "a6d7e8f91234",
            )
        with sensor_guard.begin() as connection:
            connection.execute(
                text(
                    "UPDATE sensor_readings SET temperature=NULL, "
                    "encrypted_temperature='synthetic-encrypted-temp', heart_rate=NULL "
                    "WHERE patient_id='GUARD_PATIENT'"
                )
            )
        with self.assertRaisesRegex(RuntimeError, "Refusing to continue downgrade"):
            self._migrate(
                self.databases["sensor_guard"],
                "downgrade",
                "a6d7e8f91234",
            )
        self.assertEqual(self._current_revision(sensor_guard), PRODUCTION_HEAD)
        with sensor_guard.connect() as connection:
            self.assertEqual(
                connection.execute(
                    text(
                        "SELECT encrypted_temperature FROM sensor_readings "
                        "WHERE patient_id='GUARD_PATIENT'"
                    )
                ).scalar_one(),
                "synthetic-encrypted-temp",
            )
        sensor_guard.dispose()

        safe_down = self._engine(self.databases["safe_down"])
        self._migrate(self.databases["safe_down"], "upgrade", "head")
        self._migrate(self.databases["safe_down"], "downgrade", "base")
        self.assertIsNone(self._current_revision(safe_down))
        self.assertFalse(
            {"patients", "healthcare_workers", "sensor_readings"}
            & set(inspect(safe_down).get_table_names())
        )
        safe_down.dispose()


if __name__ == "__main__":
    unittest.main()
