import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from blockchain.crypto import generate_key_pair


class Identity:
    def __init__(self, node_id, role, authorized=False):
        self.node_id = node_id
        self.role = role
        self.authorized = authorized

        key_dir = Path(
            os.environ.get("IDENTITY_KEY_DIR", "identity_keys")
        )
        key_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(key_dir, 0o700)

        # Hash the node ID to create a predictable, filesystem-safe filename.
        key_name = hashlib.sha256(
            node_id.encode("utf-8")
        ).hexdigest() + ".key"
        self.key_file = key_dir / key_name

        if self.key_file.exists():
            private_bytes = self.key_file.read_bytes()

            if len(private_bytes) != 32:
                raise ValueError(
                    f"Invalid Ed25519 private key file: {self.key_file}"
                )

            self.private_key = Ed25519PrivateKey.from_private_bytes(
                private_bytes
            )
            self.public_key = self.private_key.public_key()
        else:
            self.private_key, self.public_key = generate_key_pair()

            private_bytes = self.private_key.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption(),
            )

            # Exclusive creation prevents accidentally overwriting an
            # existing key. If creation races, load the existing key.
            try:
                fd = os.open(
                    self.key_file,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600,
                )
            except FileExistsError:
                private_bytes = self.key_file.read_bytes()
                if len(private_bytes) != 32:
                    raise ValueError(
                        f"Invalid Ed25519 private key file: {self.key_file}"
                    )
                self.private_key = Ed25519PrivateKey.from_private_bytes(
                    private_bytes
                )
                self.public_key = self.private_key.public_key()
            else:
                with os.fdopen(fd, "wb") as key_file:
                    key_file.write(private_bytes)

    def revoke(self):
        self.authorized = False

    def restore(self):
        self.authorized = True

    def to_dict(self):
        return {
            "node_id": self.node_id,
            "role": self.role,
            "authorized": self.authorized,
        }