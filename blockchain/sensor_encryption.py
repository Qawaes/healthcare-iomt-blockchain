import base64
import binascii
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from blockchain.sensor_envelope import (
    decrypt_measurement as decrypt_single_measurement,
    decrypt_measurements,
    encrypt_measurement as encrypt_single_measurement,
    encrypt_measurements,
)


SENSOR_KEY_ID = "healthcare-sensor-hkdf-sha256-v1"
SENSOR_KEY_SALT = b"healthcare-iomt/sensor-key/hkdf-sha256/v1"
SENSOR_KEY_INFO = b"sensor-measurement-encryption/aes-256-gcm/v1"


class SensorEncryptionAdapterError(ValueError):
    """Raised when the sensor encryption key or metadata is invalid."""


def derive_sensor_key(master_key: bytes) -> bytes:
    """Derive the sensor-only key using the fixed salt and application context.

    The versioned context separates this key from other master-key uses;
    changing it requires an explicit sensor-key version and rotation policy.
    """
    if not isinstance(master_key, bytes) or len(master_key) != 32:
        raise SensorEncryptionAdapterError(
            "The existing master key must be exactly 32 bytes."
        )

    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=SENSOR_KEY_SALT,
        info=SENSOR_KEY_INFO,
    ).derive(master_key)


@dataclass(frozen=True)
class SensorReadingMetadata:
    patient_id: str
    device_id: str
    actor_id: str
    recorded_at: datetime
    blockchain_transaction_id: str

    def authenticated_data(self) -> dict[str, str]:
        identifiers = {
            "patient_id": self.patient_id,
            "device_id": self.device_id,
            "actor_id": self.actor_id,
            "blockchain_transaction_id": self.blockchain_transaction_id,
        }
        for name, value in identifiers.items():
            if (
                not isinstance(value, str)
                or not value
                or value.strip() != value
            ):
                raise SensorEncryptionAdapterError(
                    f"{name} must be a non-empty identifier string."
                )

        if not isinstance(self.recorded_at, datetime):
            raise SensorEncryptionAdapterError(
                "recorded_at must be a datetime."
            )

        timestamp = self.recorded_at
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)

        return {
            "patient_id": self.patient_id,
            "device_id": self.device_id,
            "actor_id": self.actor_id,
            "recorded_at": timestamp.isoformat(
                timespec="microseconds"
            ).replace("+00:00", "Z"),
            "blockchain_transaction_id": self.blockchain_transaction_id,
        }


class SensorEncryptionAdapter:
    """Encrypt temperature and heart rate with authenticated reading metadata.

    The master key must be supplied by the caller. The adapter derives a
    purpose-specific key using HKDF-SHA-256 and never generates or persists
    key material.
    """

    __slots__ = ("_key",)

    def __init__(self, master_key: bytes):
        self._key = derive_sensor_key(master_key)

    @property
    def key_id(self) -> str:
        return SENSOR_KEY_ID

    @classmethod
    def from_key_file(
        cls, key_file: str | Path
    ) -> "SensorEncryptionAdapter":
        """Load an existing Base64 master key without creating a replacement."""
        try:
            encoded_key = Path(key_file).read_bytes()
            master_key = base64.b64decode(encoded_key, validate=True)
        except (OSError, binascii.Error, ValueError) as exc:
            raise SensorEncryptionAdapterError(
                "The existing master key is unavailable or invalid."
            ) from exc

        return cls(master_key)

    def encrypt(
        self,
        metadata: SensorReadingMetadata,
        *,
        temperature: int | float | None,
        heart_rate: int | None,
    ) -> dict[str, int | str]:
        return encrypt_measurements(
            {
                "temperature": temperature,
                "heart_rate": heart_rate,
            },
            self._key,
            self.key_id,
            metadata.authenticated_data(),
        )

    def encrypt_measurement(
        self,
        metadata: SensorReadingMetadata,
        *,
        field: str,
        value: int | float | None,
    ) -> dict[str, int | str]:
        return encrypt_single_measurement(
            field,
            value,
            self._key,
            self.key_id,
            metadata.authenticated_data(),
        )

    def decrypt(
        self,
        envelope: dict[str, object],
        metadata: SensorReadingMetadata,
    ) -> dict[str, int | float | None]:
        return decrypt_measurements(
            envelope,
            self._key,
            self.key_id,
            metadata.authenticated_data(),
        )

    def decrypt_measurement(
        self,
        envelope: dict[str, object],
        metadata: SensorReadingMetadata,
        *,
        field: str,
    ) -> int | float | None:
        return decrypt_single_measurement(
            envelope,
            field,
            self._key,
            self.key_id,
            metadata.authenticated_data(),
        )
