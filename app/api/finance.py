"""Finance endpoints: payment plan revision, termination and void."""

from __future__ import annotations

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import READ_ROLES, WRITE_ROLES, Principal, get_org_id, require_roles
from app.errors import PlanRuleError
from app.models import PaymentPlan, PlanChangeLog
from app.schemas import ChangeLogOut, PlanOut, ReviseRequest, TerminateRequest, VoidRequest
from app.services.payment_plans import (
    PlanNotFound,
    live_installments,
    revise_plan,
    terminate_plan,
    void_plan,
)

router = APIRouter(prefix="/api/finance/payment-plans", tags=["finance"])


def get_session(request: Request):
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        with session.begin():
            yield session
    finally:
        session.close()


def _http_error(exc: PlanRuleError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    )


class TerminateResponse(BaseModel):
    plan: PlanOut
    cancelled_installments: int
    deposit_cents: int
    deposit_release_event_id: uuid.UUID


class ChangeLogList(BaseModel):
    plan_id: uuid.UUID
    items: list[ChangeLogOut]
    total: int


@router.post("/{plan_id}/revise", response_model=PlanOut)
def revise_endpoint(
    plan_id: uuid.UUID,
    payload: ReviseRequest,
    principal: Principal = Depends(require_roles(*WRITE_ROLES)),
    org_id: uuid.UUID = Depends(get_org_id),
    session: Session = Depends(get_session),
) -> PlanOut:
    try:
        new_plan = revise_plan(session, plan_id, org_id, payload, principal)
    except PlanRuleError as exc:
        raise _http_error(exc) from exc
    return PlanOut.model_validate(new_plan)


@router.post("/{plan_id}/terminate", response_model=TerminateResponse)
def terminate_endpoint(
    plan_id: uuid.UUID,
    payload: TerminateRequest,
    principal: Principal = Depends(require_roles(*WRITE_ROLES)),
    org_id: uuid.UUID = Depends(get_org_id),
    session: Session = Depends(get_session),
) -> TerminateResponse:
    try:
        outcome = terminate_plan(session, plan_id, org_id, payload, principal)
    except PlanRuleError as exc:
        raise _http_error(exc) from exc
    return TerminateResponse(
        plan=PlanOut.model_validate(outcome.plan),
        cancelled_installments=outcome.cancelled_count,
        deposit_cents=outcome.deposit_cents,
        deposit_release_event_id=outcome.event_id,
    )


@router.post("/{plan_id}/void", response_model=PlanOut)
def void_endpoint(
    plan_id: uuid.UUID,
    payload: VoidRequest,
    principal: Principal = Depends(require_roles(*WRITE_ROLES)),
    org_id: uuid.UUID = Depends(get_org_id),
    session: Session = Depends(get_session),
) -> PlanOut:
    try:
        plan = void_plan(session, plan_id, org_id, payload, principal)
    except PlanRuleError as exc:
        raise _http_error(exc) from exc
    return PlanOut.model_validate(plan)


@router.get("/{plan_id}", response_model=PlanOut)
def get_plan_endpoint(
    plan_id: uuid.UUID,
    principal: Principal = Depends(require_roles(*READ_ROLES)),
    org_id: uuid.UUID = Depends(get_org_id),
    session: Session = Depends(get_session),
) -> PlanOut:
    from app.models import PaymentPlan

    plan = session.execute(
        select(PaymentPlan).where(
            PaymentPlan.id == plan_id,
            PaymentPlan.org_id == org_id,
            PaymentPlan.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if plan is None:
        raise _http_error(PlanNotFound("payment plan " + str(plan_id) + " was not found"))
    return PlanOut.model_validate(plan)


@router.get("/{plan_id}/installments", response_model=list)
def list_installments_endpoint(
    plan_id: uuid.UUID,
    principal: Principal = Depends(require_roles(*READ_ROLES)),
    org_id: uuid.UUID = Depends(get_org_id),
    session: Session = Depends(get_session),
):
    plan = session.execute(
        select(PaymentPlan).where(
            PaymentPlan.id == plan_id,
            PaymentPlan.org_id == org_id,
            PaymentPlan.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if plan is None:
        raise _http_error(PlanNotFound("payment plan " + str(plan_id) + " was not found"))
    rows = live_installments(session, plan_id)
    return [
        {
            "seq": row.seq,
            "amount_cents": row.amount_cents,
            "due_date": row.due_date.isoformat(),
            "status": row.status,
            "received_cents": row.received_cents,
        }
        for row in rows
    ]


@router.get("/{plan_id}/change-logs", response_model=ChangeLogList)
def list_change_logs_endpoint(
    plan_id: uuid.UUID,
    principal: Principal = Depends(require_roles(*READ_ROLES)),
    org_id: uuid.UUID = Depends(get_org_id),
    session: Session = Depends(get_session),
) -> ChangeLogList:
    statement = (
        select(PlanChangeLog)
        .where(
            PlanChangeLog.plan_id == plan_id,
            PlanChangeLog.org_id == org_id,
            PlanChangeLog.deleted_at.is_(None),
        )
        .order_by(PlanChangeLog.created_at.asc())
    )
    rows = list(session.execute(statement).scalars())
    return ChangeLogList(
        plan_id=plan_id,
        items=[ChangeLogOut.model_validate(row) for row in rows],
        total=len(rows),
    )
