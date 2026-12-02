"""AC4: early termination cancels future unpaid rows and emits one event."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from app.auth import Principal
from app.errors import PlanConflict
from app.models import (
    INSTALLMENT_CANCELLED,
    INSTALLMENT_PENDING,
    INSTALLMENT_RECEIVED,
    OutboundEvent,
    PaymentInstallment,
    PlanChangeLog,
)
from app.schemas import TerminateRequest
from app.services.events import DEPOSIT_RELEASE_EVENT
from app.services.payment_plans import terminate_plan
from tests.support import FINANCE_ID, TODAY, headers, seed_plan

PRINCIPAL = Principal(agent_id=FINANCE_ID, role="finance")


def _terminate(session, plan_id, days: int = 45):
    request = TerminateRequest(
        termination_date=TODAY + timedelta(days=days),
        reason="tenant leaves the space early",
    )
    return terminate_plan(session, plan_id, plan_id_org(session, plan_id), request, PRINCIPAL)


def plan_id_org(session, plan_id) -> uuid.UUID:
    from app.models import PaymentPlan

    return session.get(PaymentPlan, plan_id).org_id


def test_terminate_logs_diff_for_cancelled_rows(session):
    plan = seed_plan(session)
    _terminate(session, plan.id)
    session.commit()
    log = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).one()
    diff = log.diff_json
    assert diff["plan"]["changed"]["status"] == {"from": "active", "to": "terminated"}
    changed = {item["seq"]: item["fields"] for item in diff["installments"]["changed"]}
    assert changed[4]["status"] == {"from": INSTALLMENT_PENDING, "to": INSTALLMENT_CANCELLED}
    assert 3 not in changed


def _rows(session, plan_id):
    session.expire_all()
    return {
        row.seq: row
        for row in session.query(PaymentInstallment)
        .filter(PaymentInstallment.plan_id == plan_id)
        .order_by(PaymentInstallment.seq)
        .all()
    }


def test_termination_cancels_only_rows_after_the_date(session):
    plan = seed_plan(session)
    _terminate(session, plan.id, days=45)
    session.commit()
    rows = _rows(session, plan.id)
    assert rows[1].status == INSTALLMENT_RECEIVED
    assert rows[2].status == INSTALLMENT_RECEIVED
    assert rows[3].status == INSTALLMENT_PENDING
    assert rows[4].status == INSTALLMENT_CANCELLED


def test_termination_keeps_installment_due_on_the_date(session):
    plan = seed_plan(session)
    _terminate(session, plan.id, days=30)
    session.commit()
    rows = _rows(session, plan.id)
    assert rows[3].status == INSTALLMENT_PENDING
    assert rows[4].status == INSTALLMENT_CANCELLED


def test_termination_keeps_received_money_after_the_date(session):
    plan = seed_plan(
        session,
        installments=[
            {"seq": 1, "amount_cents": 100000, "due_date": TODAY + timedelta(days=90), "status": "received", "received_cents": 100000},
            {"seq": 2, "amount_cents": 100000, "due_date": TODAY + timedelta(days=120)},
        ],
    )
    _terminate(session, plan.id, days=10)
    session.commit()
    rows = _rows(session, plan.id)
    assert rows[1].status == INSTALLMENT_RECEIVED
    assert rows[2].status == INSTALLMENT_CANCELLED


def test_termination_emits_exactly_one_deposit_event(session):
    plan = seed_plan(session)
    outcome = _terminate(session, plan.id, days=45)
    session.commit()
    events = session.query(OutboundEvent).filter(OutboundEvent.aggregate_id == plan.id).all()
    assert len(events) == 1
    assert events[0].event_type == DEPOSIT_RELEASE_EVENT
    assert events[0].id == outcome.event_id
    assert events[0].aggregate_type == "payment_plan"


def test_termination_event_payload_points_to_deposit_ledger(session):
    plan = seed_plan(session, deposit_cents=350000)
    _terminate(session, plan.id, days=45)
    session.commit()
    event = session.query(OutboundEvent).filter(OutboundEvent.aggregate_id == plan.id).one()
    assert event.payload["deposit_cents"] == 350000
    assert event.payload["handled_by"] == "deposit_ledger"
    assert event.payload["plan_id"] == str(plan.id)
    assert event.payload["termination_date"] == (TODAY + timedelta(days=45)).isoformat()


def test_termination_sets_plan_status_and_writes_log(session):
    plan = seed_plan(session)
    outcome = _terminate(session, plan.id, days=45)
    session.commit()
    assert outcome.plan.status == "terminated"
    assert outcome.cancelled_count == 1
    logs = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).all()
    assert len(logs) == 1
    assert logs[0].change_type == "terminate"
    assert logs[0].after_json["cancelled_installments"] == 1


def test_second_termination_conflicts_and_keeps_one_event(session):
    plan = seed_plan(session)
    _terminate(session, plan.id, days=45)
    session.commit()
    with pytest.raises(PlanConflict) as excinfo:
        _terminate(session, plan.id, days=45)
    session.rollback()
    assert excinfo.value.code == "plan_not_active"
    assert session.query(OutboundEvent).filter(OutboundEvent.aggregate_id == plan.id).count() == 1


def test_termination_http_response_reports_cancelled_rows(session, client):
    plan = seed_plan(session)
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/terminate",
        json={"termination_date": (TODAY + timedelta(days=45)).isoformat(), "reason": "lease ends early"},
        headers=headers(FINANCE_ID, "finance"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["cancelled_installments"] == 1
    assert body["deposit_cents"] == 300000
    assert body["deposit_release_event_id"]
    assert body["plan"]["status"] == "terminated"
