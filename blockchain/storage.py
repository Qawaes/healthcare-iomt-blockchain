import json
import os
import tempfile
from pathlib import Path

from blockchain.block import Block


class BlockchainStorage:
    def __init__(self, filepath="blockchain_data.json"):
        self.filepath = Path(filepath)

    def save(self, blockchain):
        self.filepath.parent.mkdir(parents=True, exist_ok=True)
        data = blockchain.to_dict()
        temp_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.filepath.parent,
                prefix=f".{self.filepath.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temp_path = Path(file.name)
                json.dump(data, file, indent=4)
                file.flush()
                os.fsync(file.fileno())

            os.replace(temp_path, self.filepath)
            temp_path = None

        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def exists(self):
        return self.filepath.is_file()

    def load(self):
        if not self.exists():
            return None

        with self.filepath.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, list):
            raise ValueError("Invalid blockchain storage format")

        return [Block.from_dict(block) for block in data]