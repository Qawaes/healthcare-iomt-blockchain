
import base64
import binascii
import json
import math
import os
import re
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag


VERSION = 1
SINGLE_MEASUREMENT_VERSION = 2
ALGORITHM = "AES-256-GCM"
ALLOWED_MEASUREMENTS = {"temperature", "heart_rate"}
ENVELOPE_FIELDS = {"version", "algorithm", "key_id", "nonce", "ciphertext"}
SINGLE_MEASUREMENT_ENVELOPE_FIELDS = ENVELOPE_FIELDS | {"measurement"}
KEY_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


class SensorEnvelopeError(ValueError):
    """Raised when an encrypted sensor envelope is invalid or unauthentic."""


def _validate_json_value(value: Any) -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SensorEnvelopeError("JSON values must be finite.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item)
        return
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise SensorEnvelopeError("JSON object keys must be strings.")
        for item in value.values():
            _validate_json_value(item)
        return
    raise SensorEnvelopeError("Value is not supported by canonical JSON.")


def _canonical_json(value: dict[str, Any]) -> bytes:
    """Produce deterministic JSON bytes for authenticated metadata."""
    if not isinstance(value, dict):
        raise SensorEnvelopeError("Authenticated data must be an object.")
    _validate_json_value(value)
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise SensorEnvelopeError("Authenticated data is not valid JSON.") from exc


def _validate_key(key: bytes) -> None:
    if not isinstance(key, bytes) or len(key) != 32:
        raise SensorEnvelopeError("AES-256 key must be exactly 32 bytes.")


def _validate_key_id(key_id: str) -> None:
    if not isinstance(key_id, str) or KEY_ID_PATTERN.fullmatch(key_id) is None:
        raise SensorEnvelopeError("Invalid encryption key identifier.")


def _associated_data(metadata: dict[str, Any]) -> bytes:
    if not isinstance(metadata, dict) or not metadata:
        raise SensorEnvelopeError("Authenticated metadata is required.")
    return _canonical_json({
        "domain": "healthcare-sensor-measurements",
        "version": VERSION,
        "metadata": metadata,
    })


def _validate_measurements(measurements: dict[str, Any]) -> None:
    if not isinstance(measurements, dict):
        raise SensorEnvelopeError("Measurements must be an object.")

    if set(measurements) != ALLOWED_MEASUREMENTS:
        raise SensorEnvelopeError(
            "Measurements must contain only temperature and heart_rate."
        )

    for name, value in measurements.items():
        if value is None:
            continue

        if name == "heart_rate":
            if isinstance(value, bool) or not isinstance(value, int):
                raise SensorEnvelopeError("heart_rate must be an integer or None.")
            continue

        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SensorEnvelopeError(f"{name} must be numeric or None.")
        if isinstance(value, float) and not math.isfinite(value):
            raise SensorEnvelopeError(f"{name} must be finite.")


def _validate_measurement(field: str, value: Any) -> None:
    if not isinstance(field, str) or field not in ALLOWED_MEASUREMENTS:
        raise SensorEnvelopeError("Unsupported sensor measurement.")
    if value is None:
        return
    if field == "heart_rate":
        if isinstance(value, bool) or not isinstance(value, int):
            raise SensorEnvelopeError("heart_rate must be an integer or None.")
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SensorEnvelopeError("temperature must be numeric or None.")
    if isinstance(value, float) and not math.isfinite(value):
        raise SensorEnvelopeError("temperature must be finite.")


def _measurement_associated_data(
    metadata: dict[str, Any],
    field: str,
) -> bytes:
    if not isinstance(field, str) or field not in ALLOWED_MEASUREMENTS:
        raise SensorEnvelopeError("Unsupported sensor measurement.")
    if not isinstance(metadata, dict) or not metadata:
        raise SensorEnvelopeError("Authenticated metadata is required.")
    return _canonical_json({
        "domain": "healthcare-sensor-measurement",
        "version": SINGLE_MEASUREMENT_VERSION,
        "measurement": field,
        "metadata": metadata,
    })


def encrypt_measurements(
    measurements: dict[str, Any],
    key: bytes,
    key_id: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Encrypt temperature and heart rate into one authenticated envelope."""
    _validate_measurements(measurements)
    _validate_key(key)
    _validate_key_id(key_id)
    aad = _associated_data(metadata)

    nonce = os.urandom(12)
    plaintext = _canonical_json(measurements)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)

    return {
        "version": VERSION,
        "algorithm": ALGORITHM,
        "key_id": key_id,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


def encrypt_measurement(
    field: str,
    value: Any,
    key: bytes,
    key_id: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Encrypt one measurement in an envelope bound to its field and record."""
    _validate_measurement(field, value)
    _validate_key(key)
    _validate_key_id(key_id)
    aad = _measurement_associated_data(metadata, field)

    nonce = os.urandom(12)
    plaintext = json.dumps(
        value,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)

    return {
        "version": SINGLE_MEASUREMENT_VERSION,
        "algorithm": ALGORITHM,
        "key_id": key_id,
        "measurement": field,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


def decrypt_measurements(
    envelope: dict[str, Any],
    key: bytes,
    expected_key_id: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    """Decrypt an envelope; reject unsupported versions and tampering."""
    if not isinstance(envelope, dict):
        raise SensorEnvelopeError("Invalid encryption envelope.")

    if set(envelope) != ENVELOPE_FIELDS:
        raise SensorEnvelopeError("Invalid encryption envelope fields.")

    if type(envelope.get("version")) is not int or envelope["version"] != VERSION:
        raise SensorEnvelopeError("Unsupported encryption envelope version.")

    if envelope.get("algorithm") != ALGORITHM:
        raise SensorEnvelopeError("Unsupported encryption algorithm.")

    _validate_key_id(expected_key_id)
    if envelope.get("key_id") != expected_key_id:
        raise SensorEnvelopeError("Encryption key identifier mismatch.")

    _validate_key(key)
    aad = _associated_data(metadata)

    try:
        nonce_text = envelope["nonce"]
        ciphertext_text = envelope["ciphertext"]
        if not isinstance(nonce_text, str) or not isinstance(ciphertext_text, str):
            raise TypeError
        nonce = base64.b64decode(nonce_text, validate=True)
        ciphertext = base64.b64decode(ciphertext_text, validate=True)
        if (
            base64.b64encode(nonce).decode("ascii") != nonce_text
            or base64.b64encode(ciphertext).decode("ascii") != ciphertext_text
        ):
            raise ValueError
    except (binascii.Error, KeyError, TypeError, ValueError) as exc:
        raise SensorEnvelopeError("Malformed encryption envelope.") from exc

    if len(nonce) != 12:
        raise SensorEnvelopeError("Invalid AES-GCM nonce length.")
    if len(ciphertext) < 16:
        raise SensorEnvelopeError("Invalid AES-GCM ciphertext length.")

    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
        measurements = json.loads(plaintext.decode("utf-8"))
        _validate_measurements(measurements)
    except InvalidTag as exc:
        raise SensorEnvelopeError("Sensor envelope authentication failed.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SensorEnvelopeError("Invalid encrypted measurement payload.") from exc

    return measurements


def decrypt_measurement(
    envelope: dict[str, Any],
    field: str,
    key: bytes,
    expected_key_id: str,
    metadata: dict[str, Any],
) -> Any:
    """Decrypt one measurement and authenticate its field and record metadata."""
    if not isinstance(envelope, dict):
        raise SensorEnvelopeError("Invalid encryption envelope.")
    if set(envelope) != SINGLE_MEASUREMENT_ENVELOPE_FIELDS:
        raise SensorEnvelopeError("Invalid encryption envelope fields.")
    if (
        type(envelope.get("version")) is not int
        or envelope["version"] != SINGLE_MEASUREMENT_VERSION
    ):
        raise SensorEnvelopeError("Unsupported encryption envelope version.")
    if envelope.get("algorithm") != ALGORITHM:
        raise SensorEnvelopeError("Unsupported encryption algorithm.")
    _validate_key_id(expected_key_id)
    if envelope.get("key_id") != expected_key_id:
        raise SensorEnvelopeError("Encryption key identifier mismatch.")
    if envelope.get("measurement") != field:
        raise SensorEnvelopeError("Sensor measurement field mismatch.")

    _validate_key(key)
    aad = _measurement_associated_data(metadata, field)

    try:
        nonce_text = envelope["nonce"]
        ciphertext_text = envelope["ciphertext"]
        if not isinstance(nonce_text, str) or not isinstance(ciphertext_text, str):
            raise TypeError
        nonce = base64.b64decode(nonce_text, validate=True)
        ciphertext = base64.b64decode(ciphertext_text, validate=True)
        if (
            base64.b64encode(nonce).decode("ascii") != nonce_text
            or base64.b64encode(ciphertext).decode("ascii") != ciphertext_text
        ):
            raise ValueError
    except (binascii.Error, KeyError, TypeError, ValueError) as exc:
        raise SensorEnvelopeError("Malformed encryption envelope.") from exc

    if len(nonce) != 12:
        raise SensorEnvelopeError("Invalid AES-GCM nonce length.")
    if len(ciphertext) < 16:
        raise SensorEnvelopeError("Invalid AES-GCM ciphertext length.")

    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
        value = json.loads(plaintext.decode("utf-8"))
        _validate_measurement(field, value)
    except InvalidTag as exc:
        raise SensorEnvelopeError("Sensor envelope authentication failed.") from exc
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SensorEnvelopeError("Invalid encrypted measurement payload.") from exc

    return value
