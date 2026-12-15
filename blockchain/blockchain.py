from blockchain.block import Block


class Blockchain:
    def __init__(self, registry=None, consensus=None):
        self.chain = []
        self.registry = registry
        self.consensus = consensus
        self.create_genesis_block()

    def create_genesis_block(self):
        genesis_block = Block(
            index=0,
            transactions=[],
            previous_hash="0"
        )

        self.chain.append(genesis_block)

    def get_latest_block(self):
        return self.chain[-1]

    def validate_transaction(self, transaction):
        if self.registry is None:
            raise ValueError("No node registry configured.")

        actor_id = transaction.actor_id

        if not self.registry.is_authorized(actor_id):
            return False

        identity = self.registry.get_node(actor_id)

        if identity is None:
            return False

        if not transaction.verify_signature(identity.public_key):
            return False

        return True

    def add_block(self, transactions):
        if self.consensus is None:
            raise ValueError("No consensus mechanism configured.")

        # Step 1: Validate every transaction
        for transaction in transactions:
            if not self.validate_transaction(transaction):
                raise ValueError(
                    f"Transaction rejected: "
                    f"{transaction.transaction_id}"
                )

        # Replay protection: a signed transaction can only ever be committed
        # once. Without this, an attacker holding one valid signed record could
        # append copies of it (the signature stays valid).
        committed_ids = {
            existing.transaction_id
            for block in self.chain
            for existing in block.transactions
        }
        seen_ids = set()
        for transaction in transactions:
            if (
                transaction.transaction_id in committed_ids
                or transaction.transaction_id in seen_ids
            ):
                raise ValueError(
                    f"Duplicate transaction rejected: "
                    f"{transaction.transaction_id}"
                )
            seen_ids.add(transaction.transaction_id)

        # Step 2: Create candidate block
        latest_block = self.get_latest_block()

        candidate_block = Block(
            index=len(self.chain),
            transactions=transactions,
            previous_hash=latest_block.hash
        )

        # Step 3: Ask consensus to validate the block
        if not self.consensus.validate_block(candidate_block):
            raise ValueError("Block rejected by consensus.")

        # Step 4: Commit the block
        self.chain.append(candidate_block)

        return candidate_block

    
    def is_chain_valid(self):
        if not self.chain:
            return False

        # Validate the genesis block's integrity.
        genesis = self.chain[0]

        if genesis.index != 0:
            return False

        if genesis.previous_hash != "0":
            return False

        if genesis.hash != genesis.calculate_hash():
            return False

        if genesis.merkle_root != genesis.calculate_merkle_root():
            return False

        # Validate every block after the genesis block.
        for i in range(1, len(self.chain)):
            current_block = self.chain[i]
            previous_block = self.chain[i - 1]

            if current_block.index != i:
                return False

            if current_block.hash != current_block.calculate_hash():
                return False

            if current_block.previous_hash != previous_block.hash:
                return False

            if current_block.merkle_root != current_block.calculate_merkle_root():
                return False

            for transaction in current_block.transactions:
                if not self.validate_transaction(transaction):
                    return False

        return True


    def to_dict(self):
        return [
            block.to_dict()
            for block in self.chain
        ]
    def load_chain(self, blocks):
        if not blocks:
            return False

        self.chain = blocks

        return self.is_chain_valid()