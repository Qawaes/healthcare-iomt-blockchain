"""add encrypted temperature storage

Revision ID: 7b2c9d1e4f60
Revises: 4effe3a93464
Create Date: 2026-09-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7b2c9d1e4f60"
down_revision: Union[str, Sequence[str], None] = "4effe3a93464"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "sensor_readings",
        sa.Column("encrypted_temperature", sa.Text(), nullable=True),
    )
    op.alter_column(
        "sensor_readings",
        "temperature",
        existing_type=sa.Numeric(precision=5, scale=2),
        nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "sensor_readings",
        "temperature",
        existing_type=sa.Numeric(precision=5, scale=2),
        nullable=False,
    )
    op.drop_column("sensor_readings", "encrypted_temperature")
