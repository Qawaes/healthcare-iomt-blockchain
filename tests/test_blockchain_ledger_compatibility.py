import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class BlockchainLedgerCompatibilityTests(unittest.TestCase):
    def test_legacy_serialization_restoration_and_signature_validation(self):
        script = r"""
from pathlib import Path

from blockchain.blockchain import Blockchain
from blockchain.consensus import Consensus
from blockchain.encryption import AESGCMEncryption
from blockchain.identity import Identity
from blockchain.registry import NodeRegistry
from blockchain.storage import BlockchainStorage
from blockchain.transaction import Transaction

synthetic_key = b"0123456789abcdef0123456789abcdef"
legacy_encryption = AESGCMEncryption(synthetic_key)
legacy_sensor_payload = legacy_encryption.encrypt_json({
    "patient_id": "SYNTHETIC_PATIENT",
    "temperature": 36.5,
    "heart_rate": 72,
    "recorded_at": "2026-01-02T03:04:05+00:00",
})

registry = NodeRegistry()
signer = Identity("SYNTHETIC_LEGACY_SIGNER", "doctor", authorized=True)
registry.register_node(signer, authorized=True)
for node_id, role in (
    ("SYNTHETIC_VALIDATOR_A", "HOSPITAL"),
    ("SYNTHETIC_VALIDATOR_B", "SECURITY"),
    ("SYNTHETIC_VALIDATOR_C", "AUDITOR"),
):
    registry.register_node(Identity(node_id, role, authorized=True))

blockchain = Blockchain(registry, Consensus(registry))
transaction = Transaction(
    transaction_type="SENSOR_READING",
    data={"encrypted_payload": legacy_sensor_payload},
    device_id="SYNTHETIC_DEVICE",
    actor_id=signer.node_id,
)
transaction.sign(signer.private_key)
blockchain.add_block([transaction])

storage = BlockchainStorage("legacy-ledger.json")
storage.save(blockchain)
saved_fixture = Path("legacy-ledger.json").read_text(encoding="utf-8")
assert "SENSOR_READING" in saved_fixture

restored_registry = NodeRegistry()
restored_signer = Identity(
    "SYNTHETIC_LEGACY_SIGNER",
    "doctor",
    authorized=True,
)
restored_registry.register_node(restored_signer, authorized=True)
for node_id, role in (
    ("SYNTHETIC_VALIDATOR_A", "HOSPITAL"),
    ("SYNTHETIC_VALIDATOR_B", "SECURITY"),
    ("SYNTHETIC_VALIDATOR_C", "AUDITOR"),
):
    restored_registry.register_node(
        Identity(node_id, role, authorized=True)
    )
restored = Blockchain(restored_registry, Consensus(restored_registry))
loaded_blocks = storage.load()
assert restored.load_chain(loaded_blocks)
assert restored.is_chain_valid()
restored_transaction = restored.chain[1].transactions[0]
assert restored_transaction.verify_signature(restored_signer.public_key)
assert set(restored_transaction.data["encrypted_payload"]) == {
    "nonce", "ciphertext"
}
assert restored.to_dict() == blockchain.to_dict()

bad_signature_blocks = storage.load()
bad_signature_block = bad_signature_blocks[1]
bad_signature_block.transactions[0].signature = bytes(64)
bad_signature_block.merkle_root = bad_signature_block.calculate_merkle_root()
bad_signature_block.hash = bad_signature_block.calculate_hash()
invalid_signature_chain = Blockchain(
    restored_registry,
    Consensus(restored_registry),
)
assert not invalid_signature_chain.load_chain(bad_signature_blocks)

modified_transaction_blocks = storage.load()
modified_block = modified_transaction_blocks[1]
modified_block.transactions[0].data["tampered"] = True
modified_block.merkle_root = modified_block.calculate_merkle_root()
modified_block.hash = modified_block.calculate_hash()
modified_chain = Blockchain(restored_registry, Consensus(restored_registry))
assert not modified_chain.load_chain(modified_transaction_blocks)

print("PASS: legacy ledger restore, signature checks, and tamper rejection")
"""
        with tempfile.TemporaryDirectory(
            prefix="healthcare-legacy-ledger-"
        ) as temp_dir:
            temp_path = Path(temp_dir)
            env = os.environ.copy()
            env.update(
                {
                    "IDENTITY_KEY_DIR": str(temp_path / "synthetic_identity_keys"),
                    "PYTHONPATH": str(PROJECT_ROOT),
                }
            )
            result = subprocess.run(
                [sys.executable, "-c", script],
                cwd=temp_path,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )

        self.assertEqual(
            result.returncode,
            0,
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn("PASS:", result.stdout)


if __name__ == "__main__":
    unittest.main()
