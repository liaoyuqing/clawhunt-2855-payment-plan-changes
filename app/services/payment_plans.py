"""Payment plan revision, early termination and void."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.snapshots import diff_states, installments_to_snapshots, plan_state
from app.domain.versions import build_revised_version, snapshot_diff
from app.errors import PlanConflict, PlanNotFound, PlanValidation
from app.models import (
    INSTALLMENT_CANCELLED,
    INSTALLMENT_PENDING,
    INSTALLMENT_VOIDED,
    PLAN_ACTIVE,
    PLAN_SUPERSEDED,
    PLAN_TERMINATED,
    PLAN_VOIDED,
    PaymentInstallment,
    PaymentPlan,
    PlanChangeLog,
)
from app.services.events import emit_deposit_release_requested


@dataclass
class TerminateOutcome:
    plan: PaymentPlan
    cancelled_count: int
    deposit_cents: int
    event_id: uuid.UUID


def lock_plan(session: Session, plan_id: uuid.UUID, org_id: uuid.UUID) -> PaymentPlan:
    statement = (
        select(PaymentPlan)
        .where(
            PaymentPlan.id == plan_id,
            PaymentPlan.org_id == org_id,
            PaymentPlan.deleted_at.is_(None),
        )
        .with_for_update()
    )
    plan = session.execute(statement).scalar_one_or_none()
    if plan is None:
        raise PlanNotFound("payment plan " + str(plan_id) + " was not found")
    return plan


def live_installments(session: Session, plan_id: uuid.UUID) -> list[PaymentInstallment]:
    statement = (
        select(PaymentInstallment)
        .where(
            PaymentInstallment.plan_id == plan_id,
            PaymentInstallment.deleted_at.is_(None),
        )
        .order_by(PaymentInstallment.seq.asc())
    )
    return list(session.execute(statement).scalars())


def _ensure_active(plan: PaymentPlan) -> None:
    if plan.status != PLAN_ACTIVE:
        raise PlanConflict(
            "payment plan " + str(plan.id) + " is " + plan.status + " and cannot be changed",
            code="plan_not_active",
        )


def _deposit_cents(plan: PaymentPlan) -> int:
    value = (plan.terms or {}).get("deposit_cents", 0)
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _write_log(
    session: Session,
    plan: PaymentPlan,
    change_type: str,
    reason: str,
    principal,
    before: dict,
    after: dict,
) -> None:
    diff = diff_states(before, after)
    log = PlanChangeLog(
        org_id=plan.org_id,
        site_id=plan.site_id,
        plan_id=plan.id,
        change_type=change_type,
        reason=reason,
        operator_id=principal.agent_id,
        operator_role=principal.role,
        before_json=before,
        after_json=after,
        diff_json=diff,
    )
    session.add(log)
    session.flush()


def _merged_terms(plan: PaymentPlan, payload, drafts) -> dict:
    merged = dict(plan.terms or {})
    merged["change_type"] = payload.change_type
    merged["effective_date"] = payload.effective_date.isoformat()
    merged["revision_reason"] = payload.reason
    merged["installment_count"] = len(drafts)
    merged["total_cents"] = sum(draft.amount_cents for draft in drafts)
    if payload.terms:
        merged.update(payload.terms)
    return merged


def revise_plan(
    session: Session,
    plan_id: uuid.UUID,
    org_id: uuid.UUID,
    payload,
    principal,
) -> PaymentPlan:
    plan = lock_plan(session, plan_id, org_id)
    _ensure_active(plan)
    rows = live_installments(session, plan.id)
    snapshots = installments_to_snapshots(rows)
    today = date.today()
    drafts = build_revised_version(snapshots, payload.new_terms, today)
    before = plan_state(plan, rows)

    new_plan = PaymentPlan(
        org_id=plan.org_id,
        site_id=plan.site_id,
        contract_id=plan.contract_id,
        plan_version=plan.plan_version + 1,
        status=PLAN_ACTIVE,
        supersedes_id=plan.id,
        change_type=payload.change_type,
        effective_date=payload.effective_date,
        currency=plan.currency,
        terms=_merged_terms(plan, payload, drafts),
        created_by=principal.agent_id,
    )
    session.add(new_plan)
    session.flush()

    source_by_seq = {row.seq: row for row in rows}
    for draft in drafts:
        source = source_by_seq.get(draft.seq) if draft.carried else None
        installment = PaymentInstallment(
            org_id=plan.org_id,
            site_id=plan.site_id,
            seq=draft.seq,
            amount_cents=draft.amount_cents,
            due_date=draft.due_date,
            status=draft.status,
            received_cents=draft.received_cents,
            invoiced_at=draft.invoiced_at,
            carried_from_id=source.id if source is not None else None,
            created_by=principal.agent_id,
        )
        new_plan.installments.append(installment)
    session.flush()

    plan.status = PLAN_SUPERSEDED
    session.flush()

    after = plan_state(new_plan, new_plan.installments)
    # The log belongs to the plan id the caller used, so the history of a
    # plan stays readable after it becomes superseded; the new id is in after.
    _write_log(
        session,
        plan=plan,
        change_type="revise",
        reason=payload.reason,
        principal=principal,
        before=before,
        after={
            **after,
            "new_plan_id": str(new_plan.id),
            "diff": snapshot_diff(snapshots, drafts),
            "superseded_plan_id": str(plan.id),
        },
    )
    return new_plan


def terminate_plan(
    session: Session,
    plan_id: uuid.UUID,
    org_id: uuid.UUID,
    payload,
    principal,
) -> TerminateOutcome:
    plan = lock_plan(session, plan_id, org_id)
    _ensure_active(plan)
    rows = live_installments(session, plan.id)
    before = plan_state(plan, rows)

    cancelled = 0
    for row in rows:
        if row.due_date > payload.termination_date and row.received_cents == 0 and row.invoiced_at is None:
            if row.status == INSTALLMENT_PENDING:
                row.status = INSTALLMENT_CANCELLED
                cancelled += 1
    plan.status = PLAN_TERMINATED

    deposit_cents = _deposit_cents(plan)
    event = emit_deposit_release_requested(
        session, plan, payload.termination_date, deposit_cents, payload.reason, principal.agent_id
    )
    after = plan_state(plan, rows)
    _write_log(
        session,
        plan=plan,
        change_type="terminate",
        reason=payload.reason,
        principal=principal,
        before=before,
        after={**after, "cancelled_installments": cancelled, "deposit_cents": deposit_cents},
    )
    return TerminateOutcome(
        plan=plan,
        cancelled_count=cancelled,
        deposit_cents=deposit_cents,
        event_id=event.id,
    )


def void_plan(
    session: Session,
    plan_id: uuid.UUID,
    org_id: uuid.UUID,
    payload,
    principal,
) -> PaymentPlan:
    plan = lock_plan(session, plan_id, org_id)
    _ensure_active(plan)
    rows = live_installments(session, plan.id)
    settled = [row for row in rows if row.received_cents > 0 or row.invoiced_at is not None]
    if settled:
        seqs = ", ".join(str(row.seq) for row in settled)
        raise PlanConflict(
            "payment plan " + str(plan.id) + " has settlement records on installments " + seqs,
            code="plan_has_settlement_records",
        )
    before = plan_state(plan, rows)
    for row in rows:
        row.status = INSTALLMENT_VOIDED
    plan.status = PLAN_VOIDED
    after = plan_state(plan, rows)
    _write_log(
        session,
        plan=plan,
        change_type="void",
        reason=payload.reason,
        principal=principal,
        before=before,
        after=after,
    )
    return plan
