import time
import uuid

from blockchain.crypto import calculate_hash, sign_data, verify_signature


class Transaction:
    def __init__(
        self,
        transaction_type,
        data,
        device_id,
        actor_id,
        signature=None
    ):
        self.transaction_id = str(uuid.uuid4())
        self.transaction_type = transaction_type
        self.data = data
        self.device_id = device_id
        self.actor_id = actor_id
        self.timestamp = time.time()
        self.signature = signature

    def to_dict(self):
        return {
            "transaction_id": self.transaction_id,
            "transaction_type": self.transaction_type,
            "data": self.data,
            "device_id": self.device_id,
            "actor_id": self.actor_id,
            "timestamp": self.timestamp,
            "signature": self.signature.hex() if self.signature else None
        }

    def signing_data(self):
        return {
            "transaction_id": self.transaction_id,
            "transaction_type": self.transaction_type,
            "data": self.data,
            "device_id": self.device_id,
            "actor_id": self.actor_id,
            "timestamp": self.timestamp
        }

    def calculate_hash(self):
        return calculate_hash(self.to_dict())

    def sign(self, private_key):
        self.signature = sign_data(
            private_key,
            self.signing_data()
        )

    def verify_signature(self, public_key):
        if self.signature is None:
            return False

        return verify_signature(
            public_key,
            self.signing_data(),
            self.signature
        )
    @classmethod
    def from_dict(cls, data):
        transaction = cls(
            transaction_type=data["transaction_type"],
            data=data["data"],
            device_id=data["device_id"],
            actor_id=data["actor_id"],
            signature=(
                bytes.fromhex(data["signature"])
                if data["signature"]
                else None
            )
        )

        transaction.transaction_id = data["transaction_id"]
        transaction.timestamp = data["timestamp"]

        return transaction