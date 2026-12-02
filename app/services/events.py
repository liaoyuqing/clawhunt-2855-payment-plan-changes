"""Transactional outbox for domain events."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import EVENT_DEPOSIT_RELEASE, OutboundEvent, PaymentPlan


def find_event(session: Session, event_type: str, aggregate_id: uuid.UUID) -> OutboundEvent | None:
    statement = select(OutboundEvent).where(
        OutboundEvent.event_type == event_type,
        OutboundEvent.aggregate_id == aggregate_id,
    )
    return session.execute(statement).scalar_one_or_none()


def emit_deposit_release_requested(
    session: Session,
    plan: PaymentPlan,
    *,
    termination_date,
    operator_id: str,
    released_deposit_cents: int,
) -> OutboundEvent:
    """Write exactly one deposit.release_requested event for a plan.

    The caller already holds the plan row lock and has verified that the plan is
    still active, so a second termination cannot reach this point. The unique
    constraint on (event_type, aggregate_id) is the last line of defence.
    """
    existing = find_event(session, EVENT_DEPOSIT_RELEASE, plan.id)
    if existing is not None:
        return existing
    event = OutboundEvent(
        org_id=plan.org_id,
        site_id=plan.site_id,
        event_type=EVENT_DEPOSIT_RELEASE,
        aggregate_type="payment_plan",
        aggregate_id=plan.id,
        status="pending",
        created_by=operator_id,
        payload={
            "plan_id": str(plan.id),
            "contract_id": str(plan.contract_id),
            "org_id": str(plan.org_id),
            "site_id": str(plan.site_id) if plan.site_id else None,
            "termination_date": termination_date.isoformat(),
            "deposit_cents": int(released_deposit_cents),
            "currency": plan.currency,
            "handled_by": "deposit_ledger",
        },
    )
    session.add(event)
    session.flush()
    return event
