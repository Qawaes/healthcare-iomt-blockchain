import base64
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class AESGCMEncryption:
    """
    AES-256-GCM encryption helper.

    Provides:
    - Authenticated encryption
    - Authenticated decryption
    - JSON payload support
    """

    KEY_SIZE = 32
    NONCE_SIZE = 12

    def __init__(self, key: bytes | None = None):
        """
        Create an AES-GCM encryption object.

        If no key is provided, a new random 256-bit key is generated.
        """

        if key is None:
            key = AESGCM.generate_key(bit_length=256)

        if len(key) != self.KEY_SIZE:
            raise ValueError("AES-256 key must be exactly 32 bytes.")

        self.key = key
        self.aesgcm = AESGCM(self.key)

    def encrypt(self, plaintext: bytes, associated_data: bytes | None = None) -> dict:
        """
        Encrypt plaintext using AES-GCM.

        Returns:
            {
                "nonce": Base64 encoded nonce,
                "ciphertext": Base64 encoded ciphertext
            }
        """

        nonce = os.urandom(self.NONCE_SIZE)

        ciphertext = self.aesgcm.encrypt(
            nonce,
            plaintext,
            associated_data
        )

        return {
            "nonce": base64.b64encode(nonce).decode("utf-8"),
            "ciphertext": base64.b64encode(ciphertext).decode("utf-8")
        }

    def decrypt(
        self,
        encrypted_data: dict,
        associated_data: bytes | None = None
    ) -> bytes:
        """
        Decrypt AES-GCM encrypted data.

        Returns:
            Original plaintext bytes.
        """

        nonce = base64.b64decode(encrypted_data["nonce"])
        ciphertext = base64.b64decode(encrypted_data["ciphertext"])

        return self.aesgcm.decrypt(
            nonce,
            ciphertext,
            associated_data
        )

    def encrypt_json(
        self,
        payload: dict,
        associated_data: bytes | None = None
    ) -> dict:
        """
        Convert a JSON-compatible dictionary to bytes
        and encrypt it using AES-GCM.
        """

        plaintext = json.dumps(
            payload,
            separators=(",", ":")
        ).encode("utf-8")

        return self.encrypt(
            plaintext,
            associated_data
        )

    def decrypt_json(
        self,
        encrypted_data: dict,
        associated_data: bytes | None = None
    ) -> dict:
        """
        Decrypt AES-GCM data and convert it back to a dictionary.
        """

        plaintext = self.decrypt(
            encrypted_data,
            associated_data
        )

        return json.loads(
            plaintext.decode("utf-8")
        )