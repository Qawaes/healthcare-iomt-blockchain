import base64
import binascii
import os
from pathlib import Path


class AESKeyManager:
    """
    Prototype AES-256 key manager.

    Stores the AES key in a local file so that the same
    key can be reused after the application restarts.
    """

    KEY_SIZE = 32

    def __init__(self, key_file: str = "aes.key"):
        self.key_file = key_file

    def get_key(self) -> bytes:
        """
        Load an existing AES key or generate a new one.
        """

        if os.path.exists(self.key_file):
            return self._load_key()

        key = os.urandom(self.KEY_SIZE)

        self._save_key(key)

        return key

    def load_existing_key(self) -> bytes:
        """Load and validate an existing key without generating or saving one."""
        try:
            encoded_key = Path(self.key_file).read_bytes()
            key = base64.b64decode(encoded_key, validate=True)
            if len(key) != self.KEY_SIZE:
                raise ValueError
        except (OSError, binascii.Error, ValueError):
            raise ValueError(
                "The existing AES key is unavailable or invalid."
            ) from None

        return key

    def _save_key(self, key: bytes) -> None:
        """
        Save the AES key as Base64.
        """

        encoded_key = base64.b64encode(key)

        with open(self.key_file, "wb") as file:
            file.write(encoded_key)

        # Owner read/write only.
        os.chmod(self.key_file, 0o600)

    def _load_key(self) -> bytes:
        """
        Load and validate an existing AES key.
        """

        with open(self.key_file, "rb") as file:
            encoded_key = file.read()

        key = base64.b64decode(encoded_key)

        if len(key) != self.KEY_SIZE:
            raise ValueError(
                "Invalid AES key. Expected 32 bytes."
            )

        return key