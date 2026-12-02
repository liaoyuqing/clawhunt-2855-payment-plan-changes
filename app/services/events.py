from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import OutboundEvent

DEPOSIT_RELEASE_EVENT = "deposit.release_requested"


def find_event(session: Session, event_type: str, aggregate_id: uuid.UUID) -> OutboundEvent | None:
    statement = select(OutboundEvent).where(
        OutboundEvent.event_type == event_type,
        OutboundEvent.aggregate_id == aggregate_id,
    )
    return session.execute(statement).scalar_one_or_none()


def emit_deposit_release_requested(
    session: Session,
    plan,
    termination_date: date,
    deposit_cents: int,
    reason: str,
    operator_id: uuid.UUID | None,
) -> OutboundEvent:
    """Write the deposit hand-off event exactly once per plan.

    The deposit ledger owns the refund; this service only announces that the
    lease ended early. The unique key (event_type, aggregate_id) makes the
    write idempotent even if the endpoint is retried.
    """
    existing = find_event(session, DEPOSIT_RELEASE_EVENT, plan.id)
    if existing is not None:
        return existing
    event = OutboundEvent(
        org_id=plan.org_id,
        site_id=plan.site_id,
        event_type=DEPOSIT_RELEASE_EVENT,
        aggregate_type="payment_plan",
        aggregate_id=plan.id,
        payload={
            "plan_id": str(plan.id),
            "contract_id": str(plan.contract_id),
            "org_id": str(plan.org_id),
            "site_id": str(plan.site_id) if plan.site_id else None,
            "termination_date": termination_date.isoformat(),
            "deposit_cents": deposit_cents,
            "currency": plan.currency,
            "reason": reason,
            "handled_by": "deposit_ledger",
        },
        status="pending",
        created_by=operator_id,
    )
    session.add(event)
    session.flush()
    return event
