import unittest

from blockchain.blockchain import Blockchain
from blockchain.consensus import Consensus
from blockchain.identity import Identity
from blockchain.registry import NodeRegistry
from blockchain.transaction import Transaction


class HealthcareSecurityTests(unittest.TestCase):
    def setUp(self):
        self.registry = NodeRegistry()
        self.consensus = Consensus(self.registry)
        self.blockchain = Blockchain(self.registry, self.consensus)

    def test_unapproved_identity_is_not_authorized_by_default(self):
        node = Identity("sensor-1", "IOMT_DEVICE")

        self.assertFalse(node.authorized)
        self.assertFalse(self.registry.is_authorized("sensor-1"))

    def test_register_node_requires_explicit_authorization(self):
        node = Identity("sensor-2", "IOMT_DEVICE")

        self.registry.register_node(node, authorized=True)

        self.assertTrue(self.registry.is_authorized("sensor-2"))

    def test_blockchain_rejects_unapproved_health_record(self):
        sensor = Identity("sensor-3", "IOMT_DEVICE")
        self.registry.register_node(sensor, authorized=False)

        tx = Transaction(
            "IOMT_RECORD",
            {"patient_id": "P-1001", "heart_rate": 82},
            "sensor-3",
            "sensor-3",
        )
        tx.sign(sensor.private_key)

        with self.assertRaises(ValueError):
            self.blockchain.add_block([tx])

    def test_tampered_health_record_signature_fails(self):
        sensor = Identity("sensor-4", "IOMT_DEVICE")
        self.registry.register_node(sensor, authorized=True)

        original = Transaction(
            "IOMT_RECORD",
            {"patient_id": "P-1001", "heart_rate": 72},
            "sensor-4",
            "sensor-4",
        )
        original.sign(sensor.private_key)

        tampered = Transaction(
            "IOMT_RECORD",
            {"patient_id": "P-1001", "heart_rate": 180},
            "sensor-4",
            "sensor-4",
        )
        tampered.signature = original.signature

        self.assertFalse(tampered.verify_signature(sensor.public_key))


if __name__ == "__main__":
    unittest.main()
