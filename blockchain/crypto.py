import hashlib
import json
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey
)

def calculate_hash(data):
    """
    Generate a SHA-256 hash for the supplied data.
    """

    if isinstance(data, dict):
        data = json.dumps(data, sort_keys=True)

    data_bytes = str(data).encode("utf-8")

    return hashlib.sha256(data_bytes).hexdigest()

def generate_key_pair():
    """
    Generate an Ed25519 private/public key pair.
    """

    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()

    return private_key, public_key


def sign_data(private_key, data):
    """
    Sign data using an Ed25519 private key.
    """

    if isinstance(data, dict):
        data = json.dumps(data, sort_keys=True)

    data_bytes = str(data).encode("utf-8")

    return private_key.sign(data_bytes)


def verify_signature(public_key, data, signature):
    """
    Verify an Ed25519 digital signature.
    """

    if isinstance(data, dict):
        data = json.dumps(data, sort_keys=True)

    data_bytes = str(data).encode("utf-8")

    try:
        public_key.verify(signature, data_bytes)
        return True

    except Exception:
        return False