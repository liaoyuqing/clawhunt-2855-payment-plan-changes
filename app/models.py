"""SQLAlchemy 2.0 models for payment plans, instalments, change logs and events.

Every business table carries id (uuid), org_id, site_id and the audit triple
created_at / created_by / updated_at plus deleted_at for soft deletion.
Money is stored as an integer number of cents.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

PLAN_STATUS_ACTIVE = "active"
PLAN_STATUS_SUPERSEDED = "superseded"
PLAN_STATUS_CANCELLED = "cancelled"
PLAN_STATUS_VOIDED = "voided"
PLAN_STATUSES = (
    PLAN_STATUS_ACTIVE,
    PLAN_STATUS_SUPERSEDED,
    PLAN_STATUS_CANCELLED,
    PLAN_STATUS_VOIDED,
)

INSTALLMENT_STATUS_PENDING = "pending"
INSTALLMENT_STATUS_RECEIVED = "received"
INSTALLMENT_STATUS_CANCELLED = "cancelled"
INSTALLMENT_STATUS_VOIDED = "voided"

CHANGE_REVISE = "revise"
CHANGE_TERMINATE = "terminate"
CHANGE_VOID = "void"

EVENT_DEPOSIT_RELEASE = "deposit.release_requested"


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()


class Base(DeclarativeBase):
    pass


class AuditMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PaymentPlan(AuditMixin, Base):
    __tablename__ = "payment_plan"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    contract_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=PLAN_STATUS_ACTIVE)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payment_plan.id", ondelete="SET NULL"), nullable=True
    )
    change_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="CNY")
    terms: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    installments: Mapped[list["PaymentInstallment"]] = relationship(
        back_populates="plan",
        order_by="PaymentInstallment.seq",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("contract_id", "plan_version", name="uq_payment_plan_contract_version"),
        Index("ix_payment_plan_org_status", "org_id", "status"),
    )


class PaymentInstallment(AuditMixin, Base):
    __tablename__ = "payment_installment"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("payment_plan.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default=INSTALLMENT_STATUS_PENDING
    )
    received_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    invoiced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    carried_from_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)

    plan: Mapped[PaymentPlan] = relationship(back_populates="installments")

    __table_args__ = (
        UniqueConstraint("plan_id", "seq", name="uq_payment_installment_plan_seq"),
        Index("ix_payment_installment_plan_due", "plan_id", "due_date"),
    )


class PlanChangeLog(AuditMixin, Base):
    __tablename__ = "plan_change_logs"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    change_type: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    operator_id: Mapped[str] = mapped_column(String(64), nullable=False)
    operator_role: Mapped[str] = mapped_column(String(32), nullable=False)
    before_json: Mapped[dict] = mapped_column(JSONB, nullable=False)
    after_json: Mapped[dict] = mapped_column(JSONB, nullable=False)

    __table_args__ = (Index("ix_plan_change_logs_plan_created", "plan_id", "created_at"),)


class OutboundEvent(AuditMixin, Base):
    __tablename__ = "outbound_event"

    id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=new_uuid)
    org_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(32), nullable=False, default="payment_plan")
    aggregate_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")

    __table_args__ = (
        UniqueConstraint("event_type", "aggregate_id", name="uq_outbound_event_type_aggregate"),
        Index("ix_outbound_event_aggregate", "aggregate_id"),
    )
