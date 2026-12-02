"""payment plan versions, installments, change log and outbox

Revision ID: 0001_payment_plan
Revises:
Create Date: 2026-11-28
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0001_payment_plan"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "payment_plan",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", UUID(as_uuid=True), nullable=True),
        *_timestamps(),
        sa.Column("contract_id", UUID(as_uuid=True), nullable=False),
        sa.Column("plan_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("supersedes_id", UUID(as_uuid=True), nullable=True),
        sa.Column("change_type", sa.String(length=16), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("terms", JSONB(), nullable=False),
        sa.CheckConstraint(
            "status in ('active','superseded','terminated','voided')",
            name="ck_payment_plan_status",
        ),
        sa.UniqueConstraint("contract_id", "plan_version", name="uq_payment_plan_contract_version"),
    )
    op.create_index("ix_payment_plan_org_id", "payment_plan", ["org_id"])
    op.create_index("ix_payment_plan_contract_id", "payment_plan", ["contract_id"])

    op.create_table(
        "payment_installment",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", UUID(as_uuid=True), nullable=True),
        *_timestamps(),
        sa.Column("plan_id", UUID(as_uuid=True), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("received_cents", sa.Integer(), nullable=False),
        sa.Column("invoiced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("carried_from_id", UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(["plan_id"], ["payment_plan.id"], ondelete="CASCADE"),
        sa.CheckConstraint("amount_cents > 0", name="ck_payment_installment_amount"),
        sa.CheckConstraint("received_cents >= 0", name="ck_payment_installment_received"),
        sa.CheckConstraint("seq > 0", name="ck_payment_installment_seq"),
        sa.CheckConstraint(
            "status in ('pending','received','cancelled','voided')",
            name="ck_payment_installment_status",
        ),
        sa.UniqueConstraint("plan_id", "seq", name="uq_payment_installment_plan_seq"),
    )
    op.create_index("ix_payment_installment_org_id", "payment_installment", ["org_id"])
    op.create_index("ix_payment_installment_plan_id", "payment_installment", ["plan_id"])

    op.create_table(
        "plan_change_logs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", UUID(as_uuid=True), nullable=True),
        *_timestamps(),
        sa.Column("plan_id", UUID(as_uuid=True), nullable=False),
        sa.Column("change_type", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.String(length=512), nullable=False),
        sa.Column("operator_id", UUID(as_uuid=True), nullable=False),
        sa.Column("operator_role", sa.String(length=32), nullable=False),
        sa.Column("before_json", JSONB(), nullable=False),
        sa.Column("after_json", JSONB(), nullable=False),
        sa.CheckConstraint(
            "change_type in ('revise','terminate','void')",
            name="ck_plan_change_logs_type",
        ),
    )
    op.create_index("ix_plan_change_logs_org_id", "plan_change_logs", ["org_id"])
    op.create_index("ix_plan_change_logs_plan_id", "plan_change_logs", ["plan_id"])

    op.create_table(
        "outbound_event",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", UUID(as_uuid=True), nullable=True),
        *_timestamps(),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_type", sa.String(length=32), nullable=False),
        sa.Column("aggregate_id", UUID(as_uuid=True), nullable=False),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.UniqueConstraint("event_type", "aggregate_id", name="uq_outbound_event_dedupe"),
    )
    op.create_index("ix_outbound_event_org_id", "outbound_event", ["org_id"])


def downgrade() -> None:
    op.drop_index("ix_outbound_event_org_id", table_name="outbound_event")
    op.drop_table("outbound_event")
    op.drop_index("ix_plan_change_logs_plan_id", table_name="plan_change_logs")
    op.drop_index("ix_plan_change_logs_org_id", table_name="plan_change_logs")
    op.drop_table("plan_change_logs")
    op.drop_index("ix_payment_installment_plan_id", table_name="payment_installment")
    op.drop_index("ix_payment_installment_org_id", table_name="payment_installment")
    op.drop_table("payment_installment")
    op.drop_index("ix_payment_plan_contract_id", table_name="payment_plan")
    op.drop_index("ix_payment_plan_org_id", table_name="payment_plan")
    op.drop_table("payment_plan")
