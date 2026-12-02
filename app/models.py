"""SQLAlchemy models for versioned payment plans."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


PLAN_ACTIVE = "active"
PLAN_SUPERSEDED = "superseded"
PLAN_TERMINATED = "terminated"
PLAN_VOIDED = "voided"

INSTALLMENT_PENDING = "pending"
INSTALLMENT_RECEIVED = "received"
INSTALLMENT_CANCELLED = "cancelled"
INSTALLMENT_VOIDED = "voided"


class PaymentPlan(TimestampMixin, Base):
    __tablename__ = "payment_plan"
    __table_args__ = (
        UniqueConstraint("contract_id", "plan_version", name="uq_payment_plan_contract_version"),
        CheckConstraint(
            "status in ('active','superseded','terminated','voided')",
            name="ck_payment_plan_status",
        ),
    )

    contract_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PLAN_ACTIVE)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    change_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    terms: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)

    installments: Mapped[list[PaymentInstallment]] = relationship(
        back_populates="plan",
        order_by="PaymentInstallment.seq",
        cascade="save-update, merge",
    )


class PaymentInstallment(TimestampMixin, Base):
    __tablename__ = "payment_installment"
    __table_args__ = (
        UniqueConstraint("plan_id", "seq", name="uq_payment_installment_plan_seq"),
        CheckConstraint("amount_cents > 0", name="ck_payment_installment_amount"),
        CheckConstraint("received_cents >= 0", name="ck_payment_installment_received"),
        CheckConstraint("seq > 0", name="ck_payment_installment_seq"),
        CheckConstraint(
            "status in ('pending','received','cancelled','voided')",
            name="ck_payment_installment_status",
        ),
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_plan.id", ondelete="CASCADE"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=INSTALLMENT_PENDING)
    received_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    invoiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    carried_from_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    plan: Mapped[PaymentPlan] = relationship(back_populates="installments")


class PlanChangeLog(TimestampMixin, Base):
    __tablename__ = "plan_change_logs"
    __table_args__ = (
        CheckConstraint(
            "change_type in ('revise','terminate','void')",
            name="ck_plan_change_logs_type",
        ),
    )

    plan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    operator_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    operator_role: Mapped[str] = mapped_column(String(32), nullable=False)
    before_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    after_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    diff_json: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class OutboundEvent(TimestampMixin, Base):
    __tablename__ = "outbound_event"
    __table_args__ = (
        UniqueConstraint("event_type", "aggregate_id", name="uq_outbound_event_dedupe"),
    )

    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(32), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
