import time

from blockchain.crypto import calculate_hash


class Block:
    def __init__(self, index, transactions, previous_hash):
        self.index = index
        self.timestamp = time.time()
        self.transactions = transactions
        self.previous_hash = previous_hash
        self.merkle_root = self.calculate_merkle_root()
        self.hash = self.calculate_hash()

    def calculate_merkle_root(self):
        transaction_hashes = [
            transaction.calculate_hash()
            for transaction in self.transactions
        ]

        if not transaction_hashes:
            return calculate_hash("")

        while len(transaction_hashes) > 1:
            if len(transaction_hashes) % 2 != 0:
                transaction_hashes.append(transaction_hashes[-1])

            new_level = []

            for i in range(0, len(transaction_hashes), 2):
                combined = transaction_hashes[i] + transaction_hashes[i + 1]
                new_level.append(calculate_hash(combined))

            transaction_hashes = new_level

        return transaction_hashes[0]

    def calculate_hash(self):
        block_data = {
            "index": self.index,
            "timestamp": self.timestamp,
            "transactions": [
                transaction.to_dict()
                for transaction in self.transactions
            ],
            "previous_hash": self.previous_hash,
            "merkle_root": self.merkle_root
        }

        return calculate_hash(block_data)

    def to_dict(self):
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "transactions": [
                transaction.to_dict()
                for transaction in self.transactions
            ],
            "previous_hash": self.previous_hash,
            "merkle_root": self.merkle_root,
            "hash": self.hash
        }
    @classmethod
    def from_dict(cls, data):
        from blockchain.transaction import Transaction

        transactions = [
            Transaction.from_dict(transaction)
            for transaction in data["transactions"]
        ]

        block = cls(
            index=data["index"],
            transactions=transactions,
            previous_hash=data["previous_hash"]
        )

        block.timestamp = data["timestamp"]
        block.merkle_root = data["merkle_root"]
        block.hash = data["hash"]

        return block