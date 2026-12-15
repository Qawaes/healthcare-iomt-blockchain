"""Backfill legacy plaintext sensor measurements into independent envelopes."""

import argparse
import base64
import binascii
import json
import math
from pathlib import Path
from decimal import Decimal
from cryptography.exceptions import InvalidTag
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from blockchain.encryption import AESGCMEncryption
from blockchain.sensor_encryption import (
    SensorEncryptionAdapter,
    SensorEncryptionAdapterError,
    SensorReadingMetadata,
)
from blockchain.sensor_envelope import SensorEnvelopeError
from models.healthcare import SensorReading


class SensorMigrationError(RuntimeError):
    """Raised when a stored measurement cannot be verified or migrated."""


def _parse_stored_envelope(value):
    try:
        envelope = json.loads(value)
    except (json.JSONDecodeError, TypeError) as exc:
        raise SensorMigrationError(
            "A stored sensor ciphertext is malformed."
        ) from exc
    if not isinstance(envelope, dict):
        raise SensorMigrationError("A stored sensor ciphertext is malformed.")
    return envelope


def _read_ciphertext(value, field, adapter, legacy_encryption, metadata):
    if value is None:
        return None, None
    envelope = _parse_stored_envelope(value)
    fields = set(envelope)
    try:
        if fields == {
            "version", "algorithm", "key_id", "nonce", "ciphertext"
        }:
            if field != "temperature":
                raise SensorMigrationError(
                    "A combined envelope is stored in an unexpected column."
                )
            return adapter.decrypt(envelope, metadata), "combined"
        if fields == {
            "version", "algorithm", "key_id", "measurement", "nonce", "ciphertext"
        }:
            return adapter.decrypt_measurement(
                envelope,
                metadata,
                field=field,
            ), "independent"
        if fields == {"nonce", "ciphertext"}:
            payload = legacy_encryption.decrypt_json(envelope)
            if field not in payload:
                raise SensorMigrationError(
                    "A legacy ciphertext does not contain its column measurement."
                )
            value = payload[field]
            _validate_measurement(field, value)
            return value, "legacy"
    except (
        InvalidTag,
        KeyError,
        TypeError,
        ValueError,
        binascii.Error,
        SensorEncryptionAdapterError,
        SensorEnvelopeError,
    ) as exc:
        raise SensorMigrationError(
            "A stored sensor ciphertext failed verification."
        ) from exc
    raise SensorMigrationError("A stored sensor ciphertext format is unsupported.")



def _validate_measurement(field, value):
    if value is None:
        return

    if field == "temperature":
        if isinstance(value, bool) or not isinstance(
            value, (int, float, Decimal)
        ):
            raise SensorMigrationError("A temperature value is invalid.")

        if not math.isfinite(float(value)):
            raise SensorMigrationError("A temperature value is invalid.")

        return

    if field == "heart_rate":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SensorMigrationError("A heart-rate value is invalid.")

        return

    raise SensorMigrationError("An unsupported measurement field was supplied.")


def _metadata(reading):
    return SensorReadingMetadata(
        patient_id=reading.patient_id,
        device_id=reading.device_id,
        actor_id=reading.actor_id,
        recorded_at=reading.recorded_at,
        blockchain_transaction_id=reading.blockchain_transaction_id,
    )


def _same_measurement(field, first, second):
    if field == "temperature" and first is not None and second is not None:
        return math.isclose(float(first), float(second), rel_tol=0, abs_tol=0.005)
    return first == second


def _encrypt_and_verify(adapter, metadata, field, value):
    try:
        envelope = adapter.encrypt_measurement(
            metadata,
            field=field,
            value=value,
        )
        verified = adapter.decrypt_measurement(
            envelope,
            metadata,
            field=field,
        )
    except (SensorEncryptionAdapterError, SensorEnvelopeError, ValueError) as exc:
        raise SensorMigrationError(
            "A reading lacks valid metadata or encryption required for backfill."
        ) from exc
    if not _same_measurement(field, value, verified):
        raise SensorMigrationError(
            f"New {field} ciphertext failed verification."
        )
    return envelope, verified



def migrate_sensor_readings(session, adapter, legacy_encryption):
    """Verify, independently encrypt, and clear legacy sensor measurements.

    The caller must wrap this operation in one database transaction.
    """
    counts = {"readings": 0, "encrypted": 0, "plaintext_cleared": 0}

    readings = (
        session.query(SensorReading)
        .order_by(SensorReading.id)
        .yield_per(100)
    )

    for reading in readings:
        counts["readings"] += 1

        plain_temperature = reading.temperature
        plain_heart_rate = reading.heart_rate

        # Truly empty records do not require migration.
        if (
            plain_temperature is None
            and plain_heart_rate is None
            and reading.encrypted_temperature is None
            and reading.encrypted_heart_rate is None
        ):
            continue

        metadata = _metadata(reading)

        temperature_value, temperature_kind = _read_ciphertext(
            reading.encrypted_temperature,
            "temperature",
            adapter,
            legacy_encryption,
            metadata,
        )

        heart_rate_value, heart_rate_kind = _read_ciphertext(
            reading.encrypted_heart_rate,
            "heart_rate",
            adapter,
            legacy_encryption,
            metadata,
        )

        combined_heart_rate = None
        combined_envelope = temperature_kind == "combined"

        if combined_envelope:
            # A combined envelope decrypts to a dictionary, not a scalar.
            combined_temperature = temperature_value.get("temperature")
            combined_heart_rate = temperature_value.get("heart_rate")

            _validate_measurement("temperature", combined_temperature)
            _validate_measurement("heart_rate", combined_heart_rate)

            if (
                heart_rate_value is not None
                and not _same_measurement(
                    "heart_rate",
                    combined_heart_rate,
                    heart_rate_value,
                )
            ):
                raise SensorMigrationError(
                    "Existing heart-rate ciphertext conflicts with "
                    "the combined envelope."
                )

            temperature_value = combined_temperature

            # Use the combined envelope's HR only when no separate HR
            # ciphertext already supplies that measurement.
            if reading.encrypted_heart_rate is None:
                heart_rate_value = combined_heart_rate

        # Validate plaintext and reject any disagreement with the
        # authenticated ciphertext before changing stored values.
        if plain_temperature is not None:
            _validate_measurement("temperature", plain_temperature)

            if (
                temperature_value is not None
                and not _same_measurement(
                    "temperature",
                    float(plain_temperature),
                    temperature_value,
                )
            ):
                raise SensorMigrationError(
                    "Plain temperature conflicts with its existing ciphertext."
                )

        if plain_heart_rate is not None:
            _validate_measurement("heart_rate", plain_heart_rate)

            if (
                heart_rate_value is not None
                and not _same_measurement(
                    "heart_rate",
                    plain_heart_rate,
                    heart_rate_value,
                )
            ):
                raise SensorMigrationError(
                    "Plain heart rate conflicts with its existing ciphertext."
                )

        # Prefer a verified stored value. Otherwise use the legacy
        # plaintext value that is about to be migrated.
        temperature_to_store = (
            temperature_value
            if temperature_value is not None
            else (
                float(plain_temperature)
                if plain_temperature is not None
                else None
            )
        )

        heart_rate_to_store = (
            heart_rate_value
            if heart_rate_value is not None
            else (
                plain_heart_rate
                if plain_heart_rate is not None
                else None
            )
        )

        # Preserve already-independent envelopes. Convert combined and
        # legacy envelopes, or encrypt plaintext-only measurements.
        if (
            temperature_kind != "independent"
            and (
                temperature_to_store is not None
                or combined_envelope
                or temperature_kind == "legacy"
            )
        ):
            envelope, verified = _encrypt_and_verify(
                adapter,
                metadata,
                "temperature",
                temperature_to_store,
            )
            reading.encrypted_temperature = json.dumps(envelope)
            temperature_to_store = verified
            counts["encrypted"] += 1

        if (
            heart_rate_kind != "independent"
            and heart_rate_to_store is not None
        ):
            envelope, verified = _encrypt_and_verify(
                adapter,
                metadata,
                "heart_rate",
                heart_rate_to_store,
            )
            reading.encrypted_heart_rate = json.dumps(envelope)
            heart_rate_to_store = verified
            counts["encrypted"] += 1

        # Only clear plaintext after the corresponding encrypted value
        # has been verified or a valid independent envelope was retained.
        if plain_temperature is not None:
            if reading.encrypted_temperature is None:
                raise SensorMigrationError(
                    "Temperature encryption is missing; plaintext was retained."
                )
            reading.temperature = None
            counts["plaintext_cleared"] += 1

        if plain_heart_rate is not None:
            if reading.encrypted_heart_rate is None:
                raise SensorMigrationError(
                    "Heart-rate encryption is missing; plaintext was retained."
                )
            reading.heart_rate = None
            counts["plaintext_cleared"] += 1

    return counts


def _parse_args():
    parser = argparse.ArgumentParser(
        description=(
            "Encrypt legacy sensor values in an existing disposable SQLite "
            "database. This command does not create database files."
        )
    )
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--key-file", required=True, type=Path)
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Confirm that the target is backed up and safe to modify.",
    )
    return parser.parse_args()


def main():
    args = _parse_args()
    if not args.confirm:
        raise SystemExit("Refusing to modify data without --confirm.")
    url = make_url(args.database_url)
    if url.get_backend_name() != "sqlite":
        raise SystemExit("This reviewed backfill currently supports SQLite only.")
    if not url.database or not Path(url.database).is_absolute():
        raise SystemExit("The SQLite database path must be absolute.")
    if not Path(url.database).is_file():
        raise SystemExit("The SQLite database file must already exist.")
    if not args.key_file.is_absolute() or not args.key_file.is_file():
        raise SystemExit("The existing key file must be an absolute existing path.")

    try:
        master_key = base64.b64decode(args.key_file.read_bytes(), validate=True)
        adapter = SensorEncryptionAdapter(master_key)
        legacy_encryption = AESGCMEncryption(master_key)
    except (OSError, binascii.Error, ValueError) as exc:
        raise SystemExit("The existing encryption key is unavailable or invalid.") from exc

    engine = create_engine(url)
    try:
        with Session(engine) as session:
            with session.begin():
                counts = migrate_sensor_readings(
                    session,
                    adapter,
                    legacy_encryption,
                )
    except SensorMigrationError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        engine.dispose()

    print(
        "Sensor backfill completed: "
        f"{counts['readings']} readings inspected, "
        f"{counts['encrypted']} independent envelopes created, "
        f"{counts['plaintext_cleared']} plaintext fields cleared."
    )


if __name__ == "__main__":
    main()
