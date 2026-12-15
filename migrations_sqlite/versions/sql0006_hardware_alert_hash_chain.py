"""Add tamper-evident hash-chain columns to hardware_alerts.

Revision ID: sql0006alertchain
Revises: sql0005hwalerts

Additive and idempotent. Existing rows keep NULL hashes and are reported as
"unchained" by the verifier.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "sql0006alertchain"
down_revision: Union[str, Sequence[str], None] = "sql0005hwalerts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("hardware_alerts")}
    with op.batch_alter_table("hardware_alerts") as batch_op:
        if "prev_hash" not in columns:
            batch_op.add_column(sa.Column("prev_hash", sa.String(length=64), nullable=True))
        if "entry_hash" not in columns:
            batch_op.add_column(sa.Column("entry_hash", sa.String(length=64), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("hardware_alerts")}
    if "entry_hash" in columns:
        if bind.execute(
            sa.text("SELECT COUNT(*) FROM hardware_alerts WHERE entry_hash IS NOT NULL AND entry_hash <> ''")
        ).scalar_one():
            raise RuntimeError(
                "Refusing to downgrade: hardware_alerts contains hash-chained audit records."
            )
    with op.batch_alter_table("hardware_alerts") as batch_op:
        if "entry_hash" in columns:
            batch_op.drop_column("entry_hash")
        if "prev_hash" in columns:
            batch_op.drop_column("prev_hash")
