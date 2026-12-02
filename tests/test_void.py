"""AC2: void is refused once any money or invoice exists."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.auth import Principal
from app.errors import PlanConflict, PlanNotFound
from app.models import PaymentInstallment, PaymentPlan, PlanChangeLog
from app.schemas import VoidRequest
from app.services.payment_plans import void_plan
from tests.support import FINANCE_ID, ORG_A, TODAY, headers, seed_plan

PRINCIPAL = Principal(agent_id=FINANCE_ID, role="finance")


def _void(session, plan_id, org_id=ORG_A):
    return void_plan(session, plan_id, org_id, VoidRequest(reason="contract is withdrawn"), PRINCIPAL)


def _rows(session, plan_id):
    session.expire_all()
    return session.query(PaymentInstallment).filter(PaymentInstallment.plan_id == plan_id).all()


def test_void_logs_diff_of_status_change(session):
    plan = seed_plan(
        session,
        installments=[
            {"seq": 1, "amount_cents": 100000, "due_date": TODAY + timedelta(days=10)},
            {"seq": 2, "amount_cents": 100000, "due_date": TODAY + timedelta(days=40)},
        ],
    )
    _void(session, plan.id)
    session.commit()
    log = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).one()
    diff = log.diff_json
    assert diff["plan"]["changed"]["status"]["to"] == "voided"
    changed = {item["seq"]: item["fields"] for item in diff["installments"]["changed"]}
    assert changed[1]["status"] == {"from": "pending", "to": "voided"}
    assert changed[2]["status"] == {"from": "pending", "to": "voided"}


def test_void_without_payments_succeeds(session):
    plan = seed_plan(
        session,
        installments=[
            {"seq": 1, "amount_cents": 100000, "due_date": TODAY + timedelta(days=10)},
            {"seq": 2, "amount_cents": 100000, "due_date": TODAY + timedelta(days=40)},
        ],
    )
    voided = _void(session, plan.id)
    session.commit()
    assert voided.status == "voided"
    assert all(row.status == "voided" for row in _rows(session, plan.id))


def test_void_writes_change_log(session):
    plan = seed_plan(
        session,
        installments=[{"seq": 1, "amount_cents": 100000, "due_date": TODAY + timedelta(days=10)}],
    )
    _void(session, plan.id)
    session.commit()
    log = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).one()
    assert log.change_type == "void"
    assert log.before_json["status"] == "active"
    assert log.after_json["status"] == "voided"


def test_void_with_received_money_returns_409(session):
    plan = seed_plan(session)
    with pytest.raises(PlanConflict) as excinfo:
        _void(session, plan.id)
    session.rollback()
    assert excinfo.value.status_code == 409
    assert excinfo.value.code == "plan_has_settlement_records"


def test_conflicting_void_writes_nothing(session):
    plan = seed_plan(session)
    before_rows = {row.seq: (row.status, row.amount_cents) for row in _rows(session, plan.id)}
    with pytest.raises(PlanConflict):
        _void(session, plan.id)
    session.rollback()
    session.expire_all()
    assert session.get(PaymentPlan, plan.id).status == "active"
    assert {row.seq: (row.status, row.amount_cents) for row in _rows(session, plan.id)} == before_rows
    assert session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).count() == 0


def test_void_with_invoice_returns_409(session):
    plan = seed_plan(
        session,
        installments=[
            {
                "seq": 1,
                "amount_cents": 100000,
                "due_date": TODAY + timedelta(days=20),
                "invoiced_at": datetime.now(timezone.utc) - timedelta(days=1),
            },
        ],
    )
    with pytest.raises(PlanConflict) as excinfo:
        _void(session, plan.id)
    session.rollback()
    assert excinfo.value.code == "plan_has_settlement_records"


def test_void_http_conflict_body(session, client):
    plan = seed_plan(session)
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/void",
        json={"reason": "contract is withdrawn"},
        headers=headers(FINANCE_ID, "finance"),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "plan_has_settlement_records"


def test_void_after_void_conflicts(session):
    plan = seed_plan(
        session,
        installments=[{"seq": 1, "amount_cents": 100000, "due_date": TODAY + timedelta(days=10)}],
    )
    _void(session, plan.id)
    session.commit()
    with pytest.raises(PlanConflict) as excinfo:
        _void(session, plan.id)
    session.rollback()
    assert excinfo.value.code == "plan_not_active"


def test_void_unknown_plan_returns_404(session):
    with pytest.raises(PlanNotFound):
        _void(session, uuid.uuid4())
    session.rollback()
