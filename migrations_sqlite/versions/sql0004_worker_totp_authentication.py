"""Add SQLite worker TOTP authentication state.

Revision ID: sql0004auth2fa
Revises: sql0003recon
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "sql0004auth2fa"
down_revision: Union[str, Sequence[str], None] = "sql0003recon"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_authentication_state(bind) -> bool:
    worker_state = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM healthcare_workers "
            "WHERE totp_secret_envelope IS NOT NULL "
            "OR totp_pending_secret_envelope IS NOT NULL"
        )
    ).scalar_one()
    challenge_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM authentication_challenges")
    ).scalar_one()
    rate_limit_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM authentication_rate_limits")
    ).scalar_one()
    return bool(worker_state or challenge_count or rate_limit_count)


def upgrade() -> None:
    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.add_column(
            sa.Column("totp_secret_envelope", sa.Text(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("totp_pending_secret_envelope", sa.Text(), nullable=True)
        )

    op.create_table(
        "authentication_challenges",
        sa.Column("challenge_id", sa.String(length=36), nullable=False),
        sa.Column("actor_id", sa.String(length=100), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["healthcare_workers.actor_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("challenge_id"),
        sa.CheckConstraint(
            "purpose IN ('totp', 'enroll')",
            name="ck_authentication_challenges_purpose",
        ),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_authentication_challenges_attempt_count",
        ),
    )
    op.create_index(
        "ix_authentication_challenges_actor_id",
        "authentication_challenges",
        ["actor_id"],
    )
    op.create_index(
        "ix_authentication_challenges_expires_at",
        "authentication_challenges",
        ["expires_at"],
    )

    op.create_table(
        "authentication_rate_limits",
        sa.Column("rate_key", sa.String(length=64), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("rate_key"),
        sa.CheckConstraint(
            "attempt_count >= 0",
            name="ck_authentication_rate_limits_attempt_count",
        ),
    )
    op.create_index(
        "ix_authentication_rate_limits_window_started_at",
        "authentication_rate_limits",
        ["window_started_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    if _has_authentication_state(bind):
        raise RuntimeError(
            "Refusing to remove active TOTP, challenge, or rate-limit state."
        )

    op.drop_table("authentication_rate_limits")
    op.drop_index(
        "ix_authentication_challenges_expires_at",
        table_name="authentication_challenges",
    )
    op.drop_index(
        "ix_authentication_challenges_actor_id",
        table_name="authentication_challenges",
    )
    op.drop_table("authentication_challenges")
    with op.batch_alter_table("healthcare_workers") as batch_op:
        batch_op.drop_column("totp_pending_secret_envelope")
        batch_op.drop_column("totp_secret_envelope")
