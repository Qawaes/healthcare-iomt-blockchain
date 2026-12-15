"""Add reading idempotency key and hardware alert queue (SQLite).

Revision ID: sql0005hwalerts
Revises: sql0004auth2fa

Additive and idempotent: existing rows are untouched; every step checks
whether the column/table/index already exists.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "sql0005hwalerts"
down_revision: Union[str, Sequence[str], None] = "sql0004auth2fa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UNIQUE_INDEX = "uq_sensor_readings_device_client_reading"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    columns = {c["name"] for c in inspector.get_columns("sensor_readings")}
    if "client_reading_id" not in columns:
        with op.batch_alter_table("sensor_readings") as batch_op:
            batch_op.add_column(
                sa.Column("client_reading_id", sa.String(length=64), nullable=True)
            )

    indexes = {i["name"] for i in sa.inspect(bind).get_indexes("sensor_readings")}
    if UNIQUE_INDEX not in indexes:
        op.create_index(
            UNIQUE_INDEX,
            "sensor_readings",
            ["device_id", "client_reading_id"],
            unique=True,
        )

    if "hardware_alerts" not in sa.inspect(bind).get_table_names():
        op.create_table(
            "hardware_alerts",
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("kind", sa.String(length=40), nullable=False),
            sa.Column("reason_category", sa.String(length=40), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("first_delivered_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("first_delivered_to", sa.String(length=100), nullable=True),
            sa.Column(
                "suppressed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )
        op.create_index("ix_hardware_alerts_kind", "hardware_alerts", ["kind"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    # Follow the project's guard pattern: never silently drop audit data.
    if "hardware_alerts" in inspector.get_table_names():
        if bind.execute(sa.text("SELECT COUNT(*) FROM hardware_alerts")).scalar_one():
            raise RuntimeError(
                "Refusing to downgrade: hardware_alerts contains audit records."
            )
    if "client_reading_id" in {c["name"] for c in inspector.get_columns("sensor_readings")}:
        if bind.execute(
            sa.text(
                "SELECT COUNT(*) FROM sensor_readings "
                "WHERE client_reading_id IS NOT NULL"
            )
        ).scalar_one():
            raise RuntimeError(
                "Refusing to downgrade: sensor_readings has idempotency keys."
            )
    if "hardware_alerts" in inspector.get_table_names():
        op.drop_index("ix_hardware_alerts_kind", table_name="hardware_alerts")
        op.drop_table("hardware_alerts")
    if UNIQUE_INDEX in {i["name"] for i in inspector.get_indexes("sensor_readings")}:
        op.drop_index(UNIQUE_INDEX, table_name="sensor_readings")
    if "client_reading_id" in {c["name"] for c in inspector.get_columns("sensor_readings")}:
        with op.batch_alter_table("sensor_readings") as batch_op:
            batch_op.drop_column("client_reading_id")
