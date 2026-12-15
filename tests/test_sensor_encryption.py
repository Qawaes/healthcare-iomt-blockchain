import base64
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from blockchain.sensor_encryption import (
    SENSOR_KEY_ID,
    SENSOR_KEY_INFO,
    SENSOR_KEY_SALT,
    SensorEncryptionAdapter,
    SensorEncryptionAdapterError,
    SensorReadingMetadata,
    derive_sensor_key,
)
from blockchain.key_manager import AESKeyManager
from blockchain.sensor_envelope import SensorEnvelopeError
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class SensorEncryptionAdapterTests(unittest.TestCase):
    def setUp(self):
        self.master_key = b"0123456789abcdef0123456789abcdef"
        self.adapter = SensorEncryptionAdapter(self.master_key)
        self.metadata = SensorReadingMetadata(
            patient_id="test-patient-1",
            device_id="test-device-1",
            actor_id="test-worker-1",
            recorded_at=datetime(
                2026, 1, 2, 3, 4, 5, 123456, tzinfo=timezone.utc
            ),
            blockchain_transaction_id="test-transaction-1",
        )

    def encrypt(self, metadata=None, temperature=36.5, heart_rate=72):
        return self.adapter.encrypt(
            self.metadata if metadata is None else metadata,
            temperature=temperature,
            heart_rate=heart_rate,
        )

    def test_key_derivation_is_deterministic_and_domain_separated(self):
        derived = derive_sensor_key(self.master_key)
        self.assertEqual(derived, derive_sensor_key(self.master_key))
        self.assertEqual(len(derived), 32)
        self.assertNotEqual(derived, self.master_key)

        other_context_key = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=SENSOR_KEY_SALT,
            info=b"different-application-context",
        ).derive(self.master_key)
        self.assertNotEqual(derived, other_context_key)
        self.assertTrue(SENSOR_KEY_INFO)

    def test_missing_and_invalid_key_files_fail_without_creating_files(self):
        with tempfile.TemporaryDirectory() as directory:
            valid_path = Path(directory) / "existing.key"
            valid_path.write_bytes(base64.b64encode(self.master_key))
            loaded_adapter = SensorEncryptionAdapter.from_key_file(valid_path)
            self.assertEqual(loaded_adapter.key_id, self.adapter.key_id)
            self.assertEqual(
                loaded_adapter.decrypt(
                    self.encrypt(),
                    self.metadata,
                ),
                {"temperature": 36.5, "heart_rate": 72},
            )

            missing_path = Path(directory) / "missing.key"
            with self.assertRaises(SensorEncryptionAdapterError):
                SensorEncryptionAdapter.from_key_file(missing_path)
            self.assertFalse(missing_path.exists())

            invalid_path = Path(directory) / "invalid.key"
            invalid_path.write_bytes(b"not valid base64!")
            original_bytes = invalid_path.read_bytes()
            with self.assertRaises(SensorEncryptionAdapterError):
                SensorEncryptionAdapter.from_key_file(invalid_path)
            self.assertEqual(invalid_path.read_bytes(), original_bytes)

            short_key_path = Path(directory) / "short.key"
            short_key_path.write_bytes(base64.b64encode(b"too short"))
            with self.assertRaises(SensorEncryptionAdapterError):
                SensorEncryptionAdapter.from_key_file(short_key_path)

        for invalid_key in (None, b"short", bytearray(b"x" * 32)):
            with self.subTest(key_type=type(invalid_key).__name__):
                with self.assertRaises(SensorEncryptionAdapterError):
                    SensorEncryptionAdapter(invalid_key)

    def test_strict_key_manager_loader_never_creates_or_replaces_key_files(self):
        with tempfile.TemporaryDirectory() as directory:
            missing_path = Path(directory) / "missing.key"
            manager = AESKeyManager(str(missing_path))
            with self.assertRaisesRegex(ValueError, "unavailable or invalid"):
                manager.load_existing_key()
            self.assertFalse(missing_path.exists())

            unreadable_path = Path(directory) / "key-directory"
            unreadable_path.mkdir()
            manager = AESKeyManager(str(unreadable_path))
            with self.assertRaisesRegex(ValueError, "unavailable or invalid"):
                manager.load_existing_key()

            invalid_path = Path(directory) / "invalid.key"
            invalid_path.write_bytes(b"malformed base64!")
            original_content = invalid_path.read_bytes()
            manager = AESKeyManager(str(invalid_path))
            with self.assertRaisesRegex(ValueError, "unavailable or invalid"):
                manager.load_existing_key()
            self.assertEqual(invalid_path.read_bytes(), original_content)

            short_key_path = Path(directory) / "short.key"
            short_key_path.write_bytes(base64.b64encode(b"short"))
            original_content = short_key_path.read_bytes()
            manager = AESKeyManager(str(short_key_path))
            with self.assertRaisesRegex(ValueError, "unavailable or invalid"):
                manager.load_existing_key()
            self.assertEqual(short_key_path.read_bytes(), original_content)

            valid_path = Path(directory) / "valid.key"
            valid_path.write_bytes(base64.b64encode(self.master_key))
            manager = AESKeyManager(str(valid_path))
            self.assertEqual(manager.load_existing_key(), self.master_key)

    def test_key_id_is_stable_and_mismatches_are_rejected(self):
        self.assertEqual(self.adapter.key_id, SENSOR_KEY_ID)
        with self.assertRaises(AttributeError):
            self.adapter.key_id = "other-sensor-key-v2"
        envelope = self.encrypt()
        envelope["key_id"] = "other-sensor-key-v2"
        with self.assertRaisesRegex(SensorEnvelopeError, "identifier mismatch"):
            self.adapter.decrypt(envelope, self.metadata)

    def test_round_trip_encrypts_both_measurements_together(self):
        envelope = self.encrypt()
        self.assertEqual(
            set(envelope),
            {"version", "algorithm", "key_id", "nonce", "ciphertext"},
        )
        self.assertEqual(
            self.adapter.decrypt(envelope, self.metadata),
            {"temperature": 36.5, "heart_rate": 72},
        )

    def test_independent_measurement_round_trips(self):
        temperature = self.adapter.encrypt_measurement(
            self.metadata,
            field="temperature",
            value=36.5,
        )
        heart_rate = self.adapter.encrypt_measurement(
            self.metadata,
            field="heart_rate",
            value=72,
        )
        self.assertEqual(
            self.adapter.decrypt_measurement(
                temperature, self.metadata, field="temperature"
            ),
            36.5,
        )
        self.assertEqual(
            self.adapter.decrypt_measurement(
                heart_rate, self.metadata, field="heart_rate"
            ),
            72,
        )
        with self.assertRaises(SensorEnvelopeError):
            self.adapter.decrypt_measurement(
                temperature, self.metadata, field="heart_rate"
            )
        mislabeled = {**temperature, "measurement": "heart_rate"}
        with self.assertRaises(SensorEnvelopeError):
            self.adapter.decrypt_measurement(
                mislabeled, self.metadata, field="heart_rate"
            )
        changed_metadata = (
            replace(self.metadata, patient_id="other-patient"),
            replace(self.metadata, device_id="other-device"),
            replace(self.metadata, actor_id="other-actor"),
            replace(
                self.metadata,
                recorded_at=self.metadata.recorded_at + timedelta(seconds=1),
            ),
            replace(
                self.metadata,
                blockchain_transaction_id="other-transaction",
            ),
        )
        for metadata in changed_metadata:
            with self.subTest(metadata=metadata):
                with self.assertRaises(SensorEnvelopeError):
                    self.adapter.decrypt_measurement(
                        temperature,
                        metadata,
                        field="temperature",
                    )

    def test_each_metadata_field_is_authenticated(self):
        envelope = self.encrypt()
        changed_metadata = (
            replace(self.metadata, patient_id="other-patient"),
            replace(self.metadata, device_id="other-device"),
            replace(self.metadata, actor_id="other-actor"),
            replace(
                self.metadata,
                recorded_at=self.metadata.recorded_at + timedelta(seconds=1),
            ),
            replace(
                self.metadata,
                blockchain_transaction_id="other-transaction",
            ),
        )
        for metadata in changed_metadata:
            with self.subTest(metadata=metadata):
                with self.assertRaises(SensorEnvelopeError):
                    self.adapter.decrypt(envelope, metadata)

    def test_timestamps_are_canonicalized_to_utc(self):
        naive = replace(
            self.metadata,
            recorded_at=datetime(2026, 1, 2, 3, 4, 5, 123456),
        )
        self.assertEqual(
            naive.authenticated_data()["recorded_at"],
            "2026-01-02T03:04:05.123456Z",
        )

        offset = replace(
            self.metadata,
            recorded_at=datetime(
                2026,
                1,
                2,
                5,
                4,
                5,
                123456,
                tzinfo=timezone(timedelta(hours=2)),
            ),
        )
        self.assertEqual(
            offset.authenticated_data()["recorded_at"],
            "2026-01-02T03:04:05.123456Z",
        )
        utc_equivalent = replace(
            self.metadata,
            recorded_at=datetime(
                2026,
                1,
                2,
                3,
                4,
                5,
                123456,
                tzinfo=timezone.utc,
            ),
        )
        self.assertEqual(
            naive.authenticated_data(),
            utc_equivalent.authenticated_data(),
        )
        self.assertEqual(
            self.adapter.decrypt(self.encrypt(naive), utc_equivalent),
            {"temperature": 36.5, "heart_rate": 72},
        )

    def test_tampering_malformed_and_legacy_envelopes_are_rejected(self):
        envelope = self.encrypt()
        ciphertext = bytearray(base64.b64decode(envelope["ciphertext"]))
        ciphertext[0] ^= 1
        tampered = {
            **envelope,
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        with self.assertRaisesRegex(SensorEnvelopeError, "authentication failed"):
            self.adapter.decrypt(tampered, self.metadata)

        malformed = {**envelope, "nonce": "not-base64"}
        with self.assertRaises(SensorEnvelopeError):
            self.adapter.decrypt(malformed, self.metadata)

        legacy_format = {
            "nonce": envelope["nonce"],
            "ciphertext": envelope["ciphertext"],
        }
        with self.assertRaises(SensorEnvelopeError):
            self.adapter.decrypt(legacy_format, self.metadata)

    def test_nullable_measurements_are_preserved(self):
        cases = (
            (36.5, None),
            (None, 72),
            (None, None),
        )
        for temperature, heart_rate in cases:
            with self.subTest(
                temperature=temperature,
                heart_rate=heart_rate,
            ):
                envelope = self.encrypt(
                    temperature=temperature,
                    heart_rate=heart_rate,
                )
                self.assertEqual(
                    self.adapter.decrypt(envelope, self.metadata),
                    {
                        "temperature": temperature,
                        "heart_rate": heart_rate,
                    },
                )

    def test_invalid_measurement_types_and_metadata_are_rejected(self):
        invalid_measurements = (
            (True, 72),
            (float("nan"), 72),
            (float("inf"), 72),
            (36.5, 72.5),
            (36.5, True),
        )
        for temperature, heart_rate in invalid_measurements:
            with self.subTest(
                temperature=temperature,
                heart_rate=heart_rate,
            ):
                with self.assertRaises(SensorEnvelopeError):
                    self.encrypt(
                        temperature=temperature,
                        heart_rate=heart_rate,
                    )

        invalid_metadata = (
            replace(self.metadata, patient_id=" "),
            replace(self.metadata, device_id="device "),
            replace(self.metadata, actor_id=""),
            replace(self.metadata, blockchain_transaction_id=None),
            replace(self.metadata, recorded_at="2026-01-02T03:04:05Z"),
        )
        for metadata in invalid_metadata:
            with self.subTest(metadata=metadata):
                with self.assertRaises(SensorEncryptionAdapterError):
                    metadata.authenticated_data()


if __name__ == "__main__":
    unittest.main()
