"""Add SQLite worker authentication and optional sensor fields.

Revision ID: sql0003recon
Revises: sql0002temp
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "sql0003recon"
down_revision: Union[str, Sequence[str], None] = "sql0002temp"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_irreversible_values(bind) -> bool:
    worker_values = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM healthcare_workers "
            "WHERE username != actor_id "
            "OR password_hash IS NOT NULL "
            "OR totp_secret_encrypted IS NOT NULL "
            "OR totp_enabled != 0 "
            "OR last_totp_counter IS NOT NULL"
        )
    ).scalar_one()
    sensor_values = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM sensor_readings "
            "WHERE heart_rate IS NOT NULL "
            "OR encrypted_heart_rate IS NOT NULL "
            "OR spo2 IS NOT NULL "
            "OR temperature IS NULL "
            "OR encrypted_temperature IS NOT NULL"
        )
    ).scalar_one()
    return bool(worker_values or sensor_values)


def upgrade() -> None:
    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.add_column(sa.Column("username", sa.String(100), nullable=True))
        batch_op.add_column(sa.Column("password_hash", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("totp_secret_encrypted", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "totp_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(sa.Column("last_totp_counter", sa.BigInteger(), nullable=True))

    op.execute(
        sa.text(
            "UPDATE healthcare_workers SET username = actor_id "
            "WHERE username IS NULL"
        )
    )

    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.alter_column(
            "username",
            existing_type=sa.String(length=100),
            nullable=False,
        )
        batch_op.create_index("ix_healthcare_workers_username", ["username"], unique=True)

    with op.batch_alter_table("sensor_readings") as batch_op:
        batch_op.add_column(sa.Column("heart_rate", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("encrypted_heart_rate", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("spo2", sa.Numeric(precision=5, scale=2), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if _has_irreversible_values(bind):
        raise RuntimeError(
            "Refusing to downgrade worker authentication/TOTP or optional sensor "
            "columns because non-default values would be lost."
        )

    with op.batch_alter_table("sensor_readings") as batch_op:
        batch_op.drop_column("spo2")
        batch_op.drop_column("encrypted_heart_rate")
        batch_op.drop_column("heart_rate")

    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.drop_index("ix_healthcare_workers_username")
        batch_op.drop_column("last_totp_counter")
        batch_op.drop_column("totp_enabled")
        batch_op.drop_column("totp_secret_encrypted")
        batch_op.drop_column("password_hash")
        batch_op.drop_column("username")
