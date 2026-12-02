"""Payment plan revision, termination and void transitions.

All three transitions take a row level lock on the plan (SELECT ... FOR UPDATE)
so two concurrent requests serialise instead of double emitting an event or
producing two competing versions.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Principal
from app.domain.snapshots import plan_snapshot, to_snapshot
from app.domain.versions import (
    InstallmentSnapshot,
    NewInstallment,
    build_revised_version,
)
from app.errors import PlanConflict, PlanRuleError
from app.models import (
    CHANGE_REVISE,
    CHANGE_TERMINATE,
    CHANGE_VOID,
    INSTALLMENT_STATUS_CANCELLED,
    INSTALLMENT_STATUS_VOIDED,
    PLAN_STATUS_ACTIVE,
    PLAN_STATUS_CANCELLED,
    PLAN_STATUS_SUPERSEDED,
    PLAN_STATUS_VOIDED,
    PaymentInstallment,
    PaymentPlan,
    PlanChangeLog,
)
from app.services.events import emit_deposit_release_requested


class PlanNotFound(PlanRuleError):
    default_code = "plan_not_found"
    default_status = 404


@dataclass(frozen=True)
class TerminateOutcome:
    plan: PaymentPlan
    cancelled_count: int
    rereleased_deposit_cents: int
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
        raise PlanNotFound("payment plan " + str(plan_id) + " was not found in this organisation")
    return plan


def live_installments(plan: PaymentPlan) -> list[PaymentInstallment]:
    return sorted(
        [row for row in plan.installments if row.deleted_at is None],
        key=lambda row: int(row.seq),
    )


def _require_active(plan: PaymentPlan, operation: str) -> None:
    if plan.status != PLAN_STATUS_ACTIVE:
        raise PlanConflict(
            "payment plan " + str(plan.id) + " is " + plan.status + " and cannot be " + operation,
            code="plan_not_active",
        )


def _write_change_log(
    session: Session,
    plan: PaymentPlan,
    *,
    change_type: str,
    reason: str,
    principal: Principal,
    before: dict,
    after: dict,
) -> PlanChangeLog:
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
        created_by=principal.agent_id,
    )
    session.add(log)
    session.flush()
    return log


def _merged_terms(plan: PaymentPlan, payload, drafts) -> dict:
    terms = dict(plan.terms or {})
    terms["revision"] = {
        "change_type": payload.change_type,
        "from_version": int(plan.plan_version),
        "effective_date": payload.new_terms.effective_date.isoformat(),
        "note": payload.new_terms.note,
        "installment_total_cents": sum(int(draft.amount_cents) for draft in drafts),
    }
    return terms


def revise_plan(
    session: Session,
    plan_id: uuid.UUID,
    org_id: uuid.UUID,
    payload,
    principal: Principal,
    *,
    today: date | None = None,
) -> PaymentPlan:
    """Create version N+1 for a supplementary agreement.

    Settled or invoiced instalments are migrated verbatim. Only instalments that
    are still unpaid, uninvoiced and not yet overdue are replaced by the terms in
    the request, which is exactly the part the supplementary agreement re-prices.
    """
    reference_day = today or date.today()
    plan = lock_plan(session, plan_id, org_id)
    _require_active(plan, "revised")

    current = [to_snapshot(row) for row in live_installments(plan)]
    requested = [
        NewInstallment(seq=item.seq, amount_cents=item.amount_cents, due_date=item.due_date)
        for item in payload.new_terms.installments
    ]
    drafts = build_revised_version(current, requested, reference_day)

    before = plan_snapshot(plan, live_installments(plan))
    source_by_seq = {int(row.seq): row for row in live_installments(plan)}

    new_plan = PaymentPlan(
        org_id=plan.org_id,
        site_id=plan.site_id,
        contract_id=plan.contract_id,
        plan_version=int(plan.plan_version) + 1,
        status=PLAN_STATUS_ACTIVE,
        supersedes_id=plan.id,
        change_type=payload.change_type,
        effective_date=payload.new_terms.effective_date,
        currency=plan.currency,
        terms=_merged_terms(plan, payload, drafts),
        created_by=principal.agent_id,
    )
    session.add(new_plan)
    session.flush()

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

    plan.status = PLAN_STATUS_SUPERSEDED
    plan.updated_at = func.now()
    session.flush()

    _write_change_log(
        session,
        plan,
        change_type=CHANGE_REVISE,
        reason=payload.reason,
        principal=principal,
        before=before,
        after=plan_snapshot(new_plan, new_plan.installments),
    )
    return new_plan


def terminate_plan(
    session: Session,
    plan_id: uuid.UUID,
    org_id: uuid.UUID,
    payload,
    principal: Principal,
    *,
    today: date | None = None,
) -> TerminateOutcome:
    """Early termination: cancel unpaid future instalments and release the deposit."""
    plan = lock_plan(session, plan_id, org_id)
    _require_active(plan, "terminated")

    before = plan_snapshot(plan, live_installments(plan))
    cancelled = 0
    for row in live_installments(plan):
        if (
            row.due_date > payload.termination_date
            and int(row.received_cents or 0) == 0
            and row.invoiced_at is None
        ):
            row.status = INSTALLMENT_STATUS_CANCELLED
            cancelled += 1

    plan.status = PLAN_STATUS_CANCELLED
    plan.updated_at = func.now()
    session.flush()

    deposit_cents = int((plan.terms or {}).get("deposit_cents", 0) or 0)
    event = emit_deposit_release_requested(
        session,
        plan,
        termination_date=payload.termination_date,
        operator_id=principal.agent_id,
        released_deposit_cents=deposit_cents,
    )

    _write_change_log(
        session,
        plan,
        change_type=CHANGE_TERMINATE,
        reason=payload.reason,
        principal=principal,
        before=before,
        after=plan_snapshot(plan, live_installments(plan)),
    )
    return TerminateOutcome(
        plan=plan,
        cancelled_count=cancelled,
        rereleased_deposit_cents=deposit_cents,
        event_id=event.id,
    )


def void_plan(
    session: Session,
    plan_id: uuid.UUID,
    org_id: uuid.UUID,
    payload,
    principal: Principal,
    *,
    today: date | None = None,
) -> PaymentPlan:
    """Void the whole contract, but only when no money moved and no invoice exists."""
    plan = lock_plan(session, plan_id, org_id)
    _require_active(plan, "voided")

    rows = live_installments(plan)
    settled = [
        row
        for row in rows
        if int(row.received_cents or 0) > 0 or row.invoiced_at is not None
    ]
    if settled:
        raise PlanConflict(
            "payment plan "
            + str(plan.id)
            + " already has "
            + str(len(settled))
            + " settled or invoiced instalment(s) and cannot be voided",
            code="plan_has_settlement_records",
        )

    before = plan_snapshot(plan, rows)
    plan.status = PLAN_STATUS_VOIDED
    plan.updated_at = func.now()
    for row in rows:
        row.status = INSTALLMENT_STATUS_VOIDED
    session.flush()

    _write_change_log(
        session,
        plan,
        change_type=CHANGE_VOID,
        reason=payload.reason,
        principal=principal,
        before=before,
        after=plan_snapshot(plan, live_installments(plan)),
    )
    return plan
