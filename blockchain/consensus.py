

class Consensus:
    def __init__(self, registry):
        self.registry = registry

    def get_validators(self):
        return [
            identity
            for identity in self.registry.nodes.values()
            if identity.authorized
            and identity.role in {
                "HOSPITAL",
                "SECURITY",
                "AUDITOR",
                "VALIDATOR"
            }
        ]

    def calculate_threshold(self):
        validators = self.get_validators()

        if not validators:
            return 0

        return len(validators) // 2 + 1

    def validate_block(self, block):
        validators = self.get_validators()

        if not validators:
            return False

        votes_required = self.calculate_threshold()

        votes = 0

        for validator in validators:
            if self.verify_block(block, validator):
                votes += 1

        return votes >= votes_required

    def verify_block(self, block, validator):
        """
        Validate the block from the perspective
        of an authorized validator.
        """

        if not validator.authorized:
            return False

        if block.hash != block.calculate_hash():
            return False

        return True