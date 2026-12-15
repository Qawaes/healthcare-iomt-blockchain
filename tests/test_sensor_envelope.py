import base64
import unittest

from blockchain.encryption import AESGCMEncryption
from blockchain.sensor_envelope import (
    ALGORITHM,
    VERSION,
    SensorEnvelopeError,
    decrypt_measurements,
    decrypt_measurement,
    encrypt_measurement,
    encrypt_measurements,
)


class SensorEnvelopeTests(unittest.TestCase):
    def setUp(self):
        self.key = b"0123456789abcdef0123456789abcdef"
        self.key_id = "test-key-v1"
        self.metadata = {
            "patient_id": "SYNTHETIC-PATIENT",
            "device_id": "SYNTHETIC-DEVICE",
            "actor_id": "SYNTHETIC-WORKER",
            "recorded_at": "2026-01-02T03:04:05+00:00",
        }
        self.measurements = {"temperature": 36.5, "heart_rate": 72}

    def encrypt(self, measurements=None, metadata=None):
        return encrypt_measurements(
            self.measurements if measurements is None else measurements,
            self.key,
            self.key_id,
            self.metadata if metadata is None else metadata,
        )

    def decrypt(self, envelope, key=None, key_id=None, metadata=None):
        return decrypt_measurements(
            envelope,
            self.key if key is None else key,
            self.key_id if key_id is None else key_id,
            self.metadata if metadata is None else metadata,
        )

    def test_round_trip_and_envelope_format(self):
        envelope = self.encrypt()

        self.assertEqual(
            set(envelope),
            {"version", "algorithm", "key_id", "nonce", "ciphertext"},
        )
        self.assertEqual(envelope["version"], VERSION)
        self.assertEqual(envelope["algorithm"], ALGORITHM)
        self.assertEqual(envelope["key_id"], self.key_id)
        self.assertEqual(len(base64.b64decode(envelope["nonce"])), 12)
        self.assertGreaterEqual(
            len(base64.b64decode(envelope["ciphertext"])),
            16,
        )
        self.assertEqual(self.decrypt(envelope), self.measurements)

    def test_nullable_measurements_are_preserved(self):
        cases = (
            {"temperature": 36.5, "heart_rate": None},
            {"temperature": None, "heart_rate": 72},
            {"temperature": None, "heart_rate": None},
        )
        for measurements in cases:
            with self.subTest(measurements=measurements):
                self.assertEqual(
                    self.decrypt(self.encrypt(measurements)),
                    measurements,
                )

    def test_metadata_key_order_is_canonical_but_value_changes_fail(self):
        envelope = self.encrypt()
        reordered_metadata = dict(reversed(list(self.metadata.items())))
        self.assertEqual(self.decrypt(envelope, metadata=reordered_metadata), self.measurements)

        changed_metadata = {**self.metadata, "device_id": "OTHER-DEVICE"}
        with self.assertRaises(SensorEnvelopeError):
            self.decrypt(envelope, metadata=changed_metadata)

    def test_ciphertext_nonce_and_key_tampering_are_rejected(self):
        envelope = self.encrypt()
        ciphertext = bytearray(base64.b64decode(envelope["ciphertext"]))
        ciphertext[0] ^= 1
        bad_ciphertext = {
            **envelope,
            "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        }
        with self.assertRaisesRegex(SensorEnvelopeError, "authentication failed"):
            self.decrypt(bad_ciphertext)

        nonce = bytearray(base64.b64decode(envelope["nonce"]))
        nonce[0] ^= 1
        bad_nonce = {
            **envelope,
            "nonce": base64.b64encode(nonce).decode("ascii"),
        }
        with self.assertRaisesRegex(SensorEnvelopeError, "authentication failed"):
            self.decrypt(bad_nonce)

        with self.assertRaisesRegex(SensorEnvelopeError, "authentication failed"):
            self.decrypt(envelope, key=b"x" * 32)

    def test_envelope_shape_version_algorithm_and_key_id_are_validated(self):
        envelope = self.encrypt()
        invalid_envelopes = (
            {**envelope, "extra": "field"},
            {key: value for key, value in envelope.items() if key != "nonce"},
            {**envelope, "version": True},
            {**envelope, "version": VERSION + 1},
            {**envelope, "algorithm": "AES-128-GCM"},
            {**envelope, "key_id": "different-key"},
            {**envelope, "nonce": "not-base64"},
            {**envelope, "ciphertext": "not-base64"},
        )
        for invalid in invalid_envelopes:
            with self.subTest(envelope=invalid):
                with self.assertRaises(SensorEnvelopeError):
                    self.decrypt(invalid)

    def test_invalid_key_key_id_and_metadata_are_rejected(self):
        with self.assertRaises(SensorEnvelopeError):
            self.encrypt_key(b"short")
        with self.assertRaises(SensorEnvelopeError):
            encrypt_measurements(
                self.measurements,
                self.key,
                "invalid key id",
                self.metadata,
            )
        with self.assertRaises(SensorEnvelopeError):
            encrypt_measurements(
                self.measurements,
                self.key,
                self.key_id,
                {"bad": float("nan")},
            )
        with self.assertRaises(SensorEnvelopeError):
            encrypt_measurements(
                self.measurements,
                self.key,
                self.key_id,
                {1: "not a string key"},
            )

    def encrypt_key(self, key):
        return encrypt_measurements(
            self.measurements,
            key,
            self.key_id,
            self.metadata,
        )

    def test_measurement_shape_types_and_non_finite_numbers_are_rejected(self):
        invalid_measurements = (
            {"temperature": 36.5},
            {"temperature": 36.5, "heart_rate": 72, "spo2": 98},
            {"temperature": True, "heart_rate": 72},
            {"temperature": float("nan"), "heart_rate": 72},
            {"temperature": float("inf"), "heart_rate": 72},
            {"temperature": 36.5, "heart_rate": 72.5},
            {"temperature": 36.5, "heart_rate": True},
        )
        for measurements in invalid_measurements:
            with self.subTest(measurements=measurements):
                with self.assertRaises(SensorEnvelopeError):
                    self.encrypt(measurements)

    def test_each_encryption_uses_a_fresh_nonce(self):
        nonces = {
            self.encrypt()["nonce"]
            for _ in range(128)
        }
        self.assertEqual(len(nonces), 128)

    def test_single_measurements_are_independent_and_field_bound(self):
        temperature = encrypt_measurement(
            "temperature",
            36.5,
            self.key,
            self.key_id,
            self.metadata,
        )
        heart_rate = encrypt_measurement(
            "heart_rate",
            72,
            self.key,
            self.key_id,
            self.metadata,
        )

        self.assertNotEqual(temperature["nonce"], heart_rate["nonce"])
        self.assertEqual(
            decrypt_measurement(
                temperature, "temperature", self.key, self.key_id, self.metadata
            ),
            36.5,
        )
        self.assertEqual(
            decrypt_measurement(
                heart_rate, "heart_rate", self.key, self.key_id, self.metadata
            ),
            72,
        )
        with self.assertRaises(SensorEnvelopeError):
            decrypt_measurement(
                temperature, "heart_rate", self.key, self.key_id, self.metadata
            )

    def test_single_measurement_validation_and_authentication(self):
        for field, value in (
            ("spo2", 98),
            ("temperature", True),
            ("temperature", float("inf")),
            ("heart_rate", True),
            ("heart_rate", 72.5),
        ):
            with self.subTest(field=field, value=value):
                with self.assertRaises(SensorEnvelopeError):
                    encrypt_measurement(
                        field, value, self.key, self.key_id, self.metadata
                    )

        nullable = encrypt_measurement(
            "heart_rate", None, self.key, self.key_id, self.metadata
        )
        self.assertIsNone(
            decrypt_measurement(
                nullable, "heart_rate", self.key, self.key_id, self.metadata
            )
        )

        temperature = encrypt_measurement(
            "temperature", 36.5, self.key, self.key_id, self.metadata
        )
        damaged = {
            **temperature,
            "ciphertext": base64.b64encode(
                bytes([base64.b64decode(temperature["ciphertext"])[0] ^ 1])
                + base64.b64decode(temperature["ciphertext"])[1:]
            ).decode("ascii"),
        }
        with self.assertRaises(SensorEnvelopeError):
            decrypt_measurement(
                damaged, "temperature", self.key, self.key_id, self.metadata
            )
        with self.assertRaises(SensorEnvelopeError):
            decrypt_measurement(
                temperature,
                "temperature",
                self.key,
                self.key_id,
                {**self.metadata, "patient_id": "OTHER-PATIENT"},
            )
        with self.assertRaises(SensorEnvelopeError):
            decrypt_measurement(
                {**temperature, "nonce": "not-base64"},
                "temperature",
                self.key,
                self.key_id,
                self.metadata,
            )
        with self.assertRaises(SensorEnvelopeError):
            decrypt_measurement(
                temperature,
                "temperature",
                b"x" * 32,
                self.key_id,
                self.metadata,
            )
        with self.assertRaises(SensorEnvelopeError):
            decrypt_measurement(
                {
                    **temperature,
                    "nonce": base64.b64encode(b"short").decode("ascii"),
                },
                "temperature",
                self.key,
                self.key_id,
                self.metadata,
            )
        self.assertEqual(
            len({
                encrypt_measurement(
                    "temperature",
                    36.5,
                    self.key,
                    self.key_id,
                    self.metadata,
                )["nonce"]
                for _ in range(32)
            }),
            32,
        )

    def test_legacy_aes_gcm_payload_format_remains_compatible(self):
        legacy = AESGCMEncryption(self.key)
        old_format = legacy.encrypt_json({"temperature": 36.5})

        self.assertEqual(set(old_format), {"nonce", "ciphertext"})
        self.assertEqual(
            legacy.decrypt_json(old_format),
            {"temperature": 36.5},
        )


if __name__ == "__main__":
    unittest.main()
