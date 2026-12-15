"""Add encrypted temperature and make plaintext temperature nullable.

Revision ID: sql0002temp
Revises: sql0001base
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "sql0002temp"
down_revision: Union[str, Sequence[str], None] = "sql0001base"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("sensor_readings") as batch_op:
        batch_op.add_column(sa.Column("encrypted_temperature", sa.Text(), nullable=True))
        batch_op.alter_column(
            "temperature",
            existing_type=sa.Numeric(precision=5, scale=2),
            nullable=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    unsafe_rows = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM sensor_readings "
            "WHERE temperature IS NULL OR encrypted_temperature IS NOT NULL"
        )
    ).scalar_one()
    if unsafe_rows:
        raise RuntimeError(
            "Refusing to downgrade encrypted-temperature migration: it would "
            "discard encrypted values or make NULL temperatures invalid."
        )

    with op.batch_alter_table("sensor_readings") as batch_op:
        batch_op.alter_column(
            "temperature",
            existing_type=sa.Numeric(precision=5, scale=2),
            nullable=False,
        )
        batch_op.drop_column("encrypted_temperature")
