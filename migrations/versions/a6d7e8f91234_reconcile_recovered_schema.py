"""reconcile recovered healthcare schema

Revision ID: a6d7e8f91234
Revises: 7b2c9d1e4f60
Create Date: 2026-11-20
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a6d7e8f91234"
down_revision: Union[str, Sequence[str], None] = "7b2c9d1e4f60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.add_column(sa.Column("username", sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column("password_hash", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("totp_secret_encrypted", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("totp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("last_totp_counter", sa.BigInteger(), nullable=True))

    op.execute("UPDATE healthcare_workers SET username = actor_id WHERE username IS NULL")

    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.alter_column("username", existing_type=sa.String(length=100), nullable=False)
        batch_op.create_unique_constraint("uq_healthcare_workers_username", ["username"])
        batch_op.create_index("ix_healthcare_workers_username", ["username"], unique=True)

    with op.batch_alter_table("sensor_readings") as batch_op:
        batch_op.add_column(sa.Column("heart_rate", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("encrypted_heart_rate", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("spo2", sa.Numeric(precision=5, scale=2), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("sensor_readings") as batch_op:
        batch_op.drop_column("spo2")
        batch_op.drop_column("encrypted_heart_rate")
        batch_op.drop_column("heart_rate")

    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.drop_index("ix_healthcare_workers_username")
        batch_op.drop_constraint("uq_healthcare_workers_username", type_="unique")
        batch_op.drop_column("last_totp_counter")
        batch_op.drop_column("totp_enabled")
        batch_op.drop_column("totp_secret_encrypted")
        batch_op.drop_column("password_hash")
        batch_op.drop_column("username")
