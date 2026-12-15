from datetime import datetime
from sqlalchemy import Boolean, BigInteger, CheckConstraint, Index, false, func

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from config.database import Base

class HealthcareWorker(Base):
    __tablename__ = "healthcare_workers"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    actor_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    # Separate login username
    username: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    role: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
    )

    password_hash: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    authorized: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    # TOTP setup and verification
    totp_secret_encrypted: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    totp_enabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )

    # Supports preventing reuse of a previously accepted TOTP code
    last_totp_counter: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    totp_secret_envelope: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    totp_pending_secret_envelope: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )


class AuthenticationChallenge(Base):
    __tablename__ = "authentication_challenges"
    __table_args__ = (
        CheckConstraint(
            "purpose IN ('totp', 'enroll')",
            name="ck_authentication_challenges_purpose",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_authentication_challenges_attempt_count",
        ),
    )

    challenge_id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
    )

    actor_id: Mapped[str] = mapped_column(
        String(100),
        ForeignKey("healthcare_workers.actor_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    purpose: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        server_default=func.now(),
    )


class AuthenticationRateLimit(Base):
    __tablename__ = "authentication_rate_limits"
    __table_args__ = (
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_authentication_rate_limits_attempt_count",
        ),
        Index(
            "ix_authentication_rate_limits_window_started_at",
            "window_started_at",
        ),
    )

    rate_key: Mapped[str] = mapped_column(
        String(64),
        primary_key=True,
    )

    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    attempt_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )


class Patient(Base):
    __tablename__ = "patients"

   
    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )


    patient_id: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )

    sensor_readings: Mapped[list["SensorReading"]] = relationship(
        back_populates="patient",
        cascade="all, delete-orphan",
    )


class IoMTDevice(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    device_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    device_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    authorized: Mapped[bool] = mapped_column(
        nullable=False,
        default=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )


class SensorReading(Base):
    __tablename__ = "sensor_readings"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    patient_id: Mapped[str] = mapped_column(
        String(50),
        ForeignKey("patients.patient_id"),
        nullable=False,
        index=True,
    )

    device_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    actor_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    temperature: Mapped[float | None] = mapped_column(
        Numeric(5, 2),
        nullable=True,
    )

    heart_rate: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    encrypted_temperature: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    encrypted_heart_rate: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    spo2: Mapped[float | None] = mapped_column(
        Numeric(5, 2),
        nullable=True,
    )

    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    blockchain_transaction_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
    )

    # Client-generated idempotency key. A retried POST with the same key from
    # the same device returns the original record instead of creating a
    # duplicate row and blockchain transaction. NULL for legacy rows.
    client_reading_id: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )

    patient: Mapped["Patient"] = relationship(
        back_populates="sensor_readings",
    )


class SecurityEvent(Base):
    __tablename__ = "security_events"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    event_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )

    actor_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    device_id: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        index=True,
    )

    patient_id: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True,
    )

    blockchain_transaction_id: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )


class BlockchainTransaction(Base):
    __tablename__ = "blockchain_transactions"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    transaction_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    transaction_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    transaction_hash: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
    )

    block_index: Mapped[int | None] = mapped_column(
        nullable=True,
    )

    block_hash: Mapped[str | None] = mapped_column(
        String(128),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
    )


Index(
    "uq_sensor_readings_device_client_reading",
    SensorReading.device_id,
    SensorReading.client_reading_id,
    unique=True,
)


class HardwareAlert(Base):
    """Audit record and delivery queue for physical (LED/buzzer) alerts.

    Stores only a reason category and timing. Never usernames, passwords,
    TOTP codes, tokens or client addresses.
    """

    __tablename__ = "hardware_alerts"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )

    kind: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        index=True,
    )

    reason_category: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    first_delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    first_delivered_to: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
    )

    # Tamper-evident hash chain over the audit rows.
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entry_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    # Alerts suppressed by the cooldown are still audited (suppressed=True)
    # but are never delivered to hardware.
    suppressed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
