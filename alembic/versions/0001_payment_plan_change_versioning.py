"""Initial schema: payment plans, installments, change log and outbox.

Revision ID: 0001_payment_plan
Revises:
Create Date: 2026-12-02

Four tables, all with the audit triple (created_at, created_by, updated_at)
plus deleted_at for soft deletion and both org_id and site_id for tenancy.
Money columns are integer cents; the payment_plan table carries plan_version
and supersedes_id so a supplementary agreement becomes a new row instead of
an in-place edit of settled history.

The downgrade drops every object created here, so the schema is reversible
in a single step.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001_payment_plan'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Tables are created child-last so foreign keys always resolve.
    op.create_table('outbound_event',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('site_id', sa.UUID(), nullable=True),
    sa.Column('event_type', sa.String(length=64), nullable=False),
    sa.Column('aggregate_type', sa.String(length=32), nullable=False),
    sa.Column('aggregate_id', sa.UUID(), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('event_type', 'aggregate_id', name='uq_outbound_event_type_aggregate')
    )
    op.create_index('ix_outbound_event_aggregate', 'outbound_event', ['aggregate_id'], unique=False)
    op.create_index(op.f('ix_outbound_event_org_id'), 'outbound_event', ['org_id'], unique=False)
    op.create_table('payment_plan',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('site_id', sa.UUID(), nullable=True),
    sa.Column('contract_id', sa.UUID(), nullable=False),
    sa.Column('plan_version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('supersedes_id', sa.UUID(), nullable=True),
    sa.Column('change_type', sa.String(length=16), nullable=True),
    sa.Column('effective_date', sa.Date(), nullable=True),
    sa.Column('currency', sa.String(length=3), nullable=False),
    sa.Column('terms', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['supersedes_id'], ['payment_plan.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contract_id', 'plan_version', name='uq_payment_plan_contract_version')
    )
    op.create_index(op.f('ix_payment_plan_org_id'), 'payment_plan', ['org_id'], unique=False)
    op.create_index('ix_payment_plan_org_status', 'payment_plan', ['org_id', 'status'], unique=False)
    op.create_table('plan_change_logs',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('site_id', sa.UUID(), nullable=True),
    sa.Column('plan_id', sa.UUID(), nullable=False),
    sa.Column('change_type', sa.String(length=16), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('operator_id', sa.String(length=64), nullable=False),
    sa.Column('operator_role', sa.String(length=32), nullable=False),
    sa.Column('before_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('after_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_plan_change_logs_org_id'), 'plan_change_logs', ['org_id'], unique=False)
    op.create_index('ix_plan_change_logs_plan_created', 'plan_change_logs', ['plan_id', 'created_at'], unique=False)
    op.create_index(op.f('ix_plan_change_logs_plan_id'), 'plan_change_logs', ['plan_id'], unique=False)
    op.create_table('payment_installment',
    sa.Column('id', sa.UUID(), nullable=False),
    sa.Column('org_id', sa.UUID(), nullable=False),
    sa.Column('site_id', sa.UUID(), nullable=True),
    sa.Column('plan_id', sa.UUID(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('amount_cents', sa.BigInteger(), nullable=False),
    sa.Column('due_date', sa.Date(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('received_cents', sa.BigInteger(), nullable=False),
    sa.Column('invoiced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('carried_from_id', sa.UUID(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('created_by', sa.String(length=64), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['plan_id'], ['payment_plan.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('plan_id', 'seq', name='uq_payment_installment_plan_seq')
    )
    op.create_index(op.f('ix_payment_installment_org_id'), 'payment_installment', ['org_id'], unique=False)
    op.create_index('ix_payment_installment_plan_due', 'payment_installment', ['plan_id', 'due_date'], unique=False)


def downgrade() -> None:
    # Tables are created child-last so foreign keys always resolve.
    op.drop_index('ix_payment_installment_plan_due', table_name='payment_installment')
    op.drop_index(op.f('ix_payment_installment_org_id'), table_name='payment_installment')
    op.drop_table('payment_installment')
    op.drop_index(op.f('ix_plan_change_logs_plan_id'), table_name='plan_change_logs')
    op.drop_index('ix_plan_change_logs_plan_created', table_name='plan_change_logs')
    op.drop_index(op.f('ix_plan_change_logs_org_id'), table_name='plan_change_logs')
    op.drop_table('plan_change_logs')
    op.drop_index('ix_payment_plan_org_status', table_name='payment_plan')
    op.drop_index(op.f('ix_payment_plan_org_id'), table_name='payment_plan')
    op.drop_table('payment_plan')
    op.drop_index(op.f('ix_outbound_event_org_id'), table_name='outbound_event')
    op.drop_index('ix_outbound_event_aggregate', table_name='outbound_event')
    op.drop_table('outbound_event')
    # ### end Alembic commands ###