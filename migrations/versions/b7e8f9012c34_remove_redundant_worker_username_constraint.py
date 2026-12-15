"""Remove duplicate username uniqueness constraint.

Revision ID: b7e8f9012c34
Revises: a6d7e8f91234
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7e8f9012c34"
down_revision: Union[str, Sequence[str], None] = "a6d7e8f91234"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_irreversible_values(bind) -> bool:
    worker_values = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM healthcare_workers "
            "WHERE username != actor_id "
            "OR password_hash IS NOT NULL "
            "OR totp_secret_encrypted IS NOT NULL "
            "OR totp_enabled IS TRUE "
            "OR last_totp_counter IS NOT NULL"
        )
    ).scalar_one()
    sensor_values = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM sensor_readings "
            "WHERE temperature IS NULL "
            "OR encrypted_temperature IS NOT NULL "
            "OR heart_rate IS NOT NULL "
            "OR encrypted_heart_rate IS NOT NULL "
            "OR spo2 IS NOT NULL"
        )
    ).scalar_one()
    return bool(worker_values or sensor_values)


def upgrade() -> None:
    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.drop_constraint("uq_healthcare_workers_username", type_="unique")


def downgrade() -> None:
    bind = op.get_bind()
    if _has_irreversible_values(bind):
        raise RuntimeError(
            "Refusing to continue downgrade: older revisions discard worker "
            "authentication/TOTP or encrypted/optional sensor data."
        )

    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.create_unique_constraint(
            "uq_healthcare_workers_username",
            ["username"],
        )
