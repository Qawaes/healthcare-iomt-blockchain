"""Create the SQLite base healthcare schema.

Revision ID: sql0001base
Revises:
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "sql0001base"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "blockchain_transactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("transaction_id", sa.String(100), nullable=False),
        sa.Column("transaction_type", sa.String(100), nullable=False),
        sa.Column("transaction_hash", sa.String(128), nullable=False),
        sa.Column("block_index", sa.Integer(), nullable=True),
        sa.Column("block_hash", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_blockchain_transactions_transaction_id",
        "blockchain_transactions",
        ["transaction_id"],
        unique=True,
    )

    op.create_table(
        "devices",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("device_id", sa.String(100), nullable=False),
        sa.Column("device_type", sa.String(100), nullable=False),
        sa.Column("authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_devices_device_id", "devices", ["device_id"], unique=True)

    op.create_table(
        "healthcare_workers",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor_id", sa.String(100), nullable=False),
        sa.Column("role", sa.String(50), nullable=False),
        sa.Column("authorized", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_healthcare_workers_actor_id",
        "healthcare_workers",
        ["actor_id"],
        unique=True,
    )

    op.create_table(
        "patients",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("patient_id", sa.String(50), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_patients_patient_id", "patients", ["patient_id"], unique=True)

    op.create_table(
        "security_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("actor_id", sa.String(100), nullable=False),
        sa.Column("device_id", sa.String(100), nullable=False),
        sa.Column("patient_id", sa.String(50), nullable=True),
        sa.Column("blockchain_transaction_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "actor_id",
        "blockchain_transaction_id",
        "device_id",
        "event_type",
        "patient_id",
        "status",
    ):
        op.create_index(
            f"ix_security_events_{column}",
            "security_events",
            [column],
            unique=False,
        )

    op.create_table(
        "sensor_readings",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("patient_id", sa.String(50), nullable=False),
        sa.Column("device_id", sa.String(100), nullable=False),
        sa.Column("actor_id", sa.String(100), nullable=False),
        sa.Column("temperature", sa.Numeric(5, 2), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("blockchain_transaction_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.patient_id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "actor_id",
        "blockchain_transaction_id",
        "device_id",
        "patient_id",
        "recorded_at",
    ):
        op.create_index(
            f"ix_sensor_readings_{column}",
            "sensor_readings",
            [column],
            unique=False,
        )


def downgrade() -> None:
    bind = op.get_bind()
    for table in (
        "sensor_readings",
        "security_events",
        "patients",
        "healthcare_workers",
        "devices",
        "blockchain_transactions",
    ):
        if bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one():
            raise RuntimeError(
                f"Refusing to drop populated table {table}; export or explicitly "
                "remove its data before downgrading the SQLite schema."
            )

    op.drop_table("sensor_readings")
    op.drop_table("security_events")
    op.drop_table("patients")
    op.drop_table("healthcare_workers")
    op.drop_table("devices")
    op.drop_table("blockchain_transactions")
