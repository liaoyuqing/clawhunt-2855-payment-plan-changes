"""AC1: an expansion revision creates v2 and keeps settled rows untouched."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.auth import Principal
from app.errors import PlanConflict, PlanValidation
from app.models import INSTALLMENT_RECEIVED, PaymentInstallment, PaymentPlan, PlanChangeLog
from app.schemas import ReviseRequest
from app.services.payment_plans import revise_plan
from tests.support import (
    CONTRACT_A,
    FINANCE_ID,
    ORG_A,
    ORG_B,
    TODAY,
    headers,
    revise_payload,
    seed_plan,
)

PRINCIPAL = Principal(agent_id=FINANCE_ID, role="finance")


def _revise(session, plan_id, payload: dict, org_id=ORG_A):
    request = ReviseRequest(**payload)
    return revise_plan(session, plan_id, org_id, request, PRINCIPAL)


def _installments(session, plan_id):
    session.expire_all()
    rows = session.query(PaymentInstallment).filter(PaymentInstallment.plan_id == plan_id).order_by(PaymentInstallment.seq).all()
    return rows


def test_revision_creates_second_version(session):
    plan = seed_plan(session)
    new_plan = _revise(session, plan.id, revise_payload())
    session.commit()
    session.expire_all()
    assert new_plan.plan_version == 2
    assert new_plan.supersedes_id == plan.id
    assert new_plan.status == "active"
    assert session.get(PaymentPlan, plan.id).status == "superseded"


def test_revision_keeps_received_amount_and_status(session):
    plan = seed_plan(session)
    old_rows = _installments(session, plan.id)
    old_by_seq = {row.seq: row for row in old_rows}
    new_plan = _revise(session, plan.id, revise_payload())
    session.commit()
    new_rows = _installments(session, new_plan.id)
    new_by_seq = {row.seq: row for row in new_rows}
    for seq in (1, 2):
        old = old_by_seq[seq]
        new = new_by_seq[seq]
        assert new.amount_cents == old.amount_cents
        assert new.status == INSTALLMENT_RECEIVED
        assert new.received_cents == old.received_cents
        assert new.due_date == old.due_date
        assert new.carried_from_id == old.id


def test_revision_keeps_invoiced_installment(session):
    invoiced_at = datetime.now(timezone.utc) - timedelta(days=5)
    plan = seed_plan(
        session,
        installments=[
            {"seq": 1, "amount_cents": 150000, "due_date": TODAY - timedelta(days=40), "status": "received", "received_cents": 150000},
            {"seq": 2, "amount_cents": 150000, "due_date": TODAY + timedelta(days=20), "invoiced_at": invoiced_at},
            {"seq": 3, "amount_cents": 150000, "due_date": TODAY + timedelta(days=50)},
        ],
    )
    new_plan = _revise(
        session,
        plan.id,
        revise_payload([{"seq": 3, "amount_cents": 170000, "due_date": (TODAY + timedelta(days=50)).isoformat()}]),
    )
    session.commit()
    new_rows = {row.seq: row for row in _installments(session, new_plan.id)}
    assert new_rows[2].amount_cents == 150000
    assert new_rows[2].invoiced_at is not None
    assert new_rows[2].carried_from_id is not None
    assert new_rows[3].amount_cents == 170000


def test_revision_recalculates_future_unpaid_installments(session):
    plan = seed_plan(session)
    new_plan = _revise(session, plan.id, revise_payload())
    session.commit()
    rows = {row.seq: row for row in _installments(session, new_plan.id)}
    assert rows[3].amount_cents == 120000
    assert rows[4].amount_cents == 120000
    assert rows[5].amount_cents == 120000
    assert rows[3].carried_from_id is None
    assert rows[5].status == "pending"


def test_revision_keeps_overdue_installment_as_is(session):
    plan = seed_plan(
        session,
        installments=[
            {"seq": 1, "amount_cents": 90000, "due_date": TODAY - timedelta(days=3)},
            {"seq": 2, "amount_cents": 90000, "due_date": TODAY + timedelta(days=40)},
        ],
    )
    new_plan = _revise(
        session,
        plan.id,
        revise_payload([{"seq": 2, "amount_cents": 110000, "due_date": (TODAY + timedelta(days=40)).isoformat()}]),
    )
    session.commit()
    rows = {row.seq: row for row in _installments(session, new_plan.id)}
    assert rows[1].amount_cents == 90000
    assert rows[1].status == "pending"
    assert rows[2].amount_cents == 110000


def test_revision_can_reschedule_overdue_installment_when_named(session):
    plan = seed_plan(
        session,
        installments=[
            {"seq": 1, "amount_cents": 90000, "due_date": TODAY - timedelta(days=7)},
            {"seq": 2, "amount_cents": 90000, "due_date": TODAY + timedelta(days=40)},
        ],
    )
    new_plan = _revise(
        session,
        plan.id,
        revise_payload(
            [
                {"seq": 1, "amount_cents": 95000, "due_date": (TODAY + timedelta(days=15)).isoformat()},
                {"seq": 2, "amount_cents": 90000, "due_date": (TODAY + timedelta(days=40)).isoformat()},
            ]
        ),
    )
    session.commit()
    rows = {row.seq: row for row in _installments(session, new_plan.id)}
    assert rows[1].amount_cents == 95000
    assert rows[1].carried_from_id is None
    assert rows[1].due_date == TODAY + timedelta(days=15)


def test_revision_logs_structured_diff(session):
    plan = seed_plan(session)
    new_plan = _revise(session, plan.id, revise_payload())
    session.commit()
    log = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).one()
    diff = log.diff_json
    assert diff["plan"]["changed"]["plan_version"] == {"from": 1, "to": 2}
    assert diff["plan"]["changed"]["total_cents"] == {"from": 400000, "to": 560000}
    assert diff["installments"]["added"] == [5]
    assert diff["installments"]["removed"] == []
    changed = {item["seq"]: item["fields"] for item in diff["installments"]["changed"]}
    assert changed[3]["amount_cents"] == {"from": 100000, "to": 120000}
    assert changed[4]["amount_cents"] == {"from": 100000, "to": 120000}
    assert 1 not in changed
    assert 2 not in changed


def test_diff_omits_rows_that_did_not_change(session):
    plan = seed_plan(session)
    _revise(
        session,
        plan.id,
        revise_payload(
            [
                {"seq": 3, "amount_cents": 120000, "due_date": (TODAY + timedelta(days=30)).isoformat()},
                {"seq": 4, "amount_cents": 100000, "due_date": (TODAY + timedelta(days=60)).isoformat()},
            ]
        ),
    )
    session.commit()
    log = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).one()
    changed = [item["seq"] for item in log.diff_json["installments"]["changed"]]
    assert changed == [3]
    assert log.diff_json["installments"]["added"] == []


def test_revision_writes_change_log(session):
    plan = seed_plan(session)
    new_plan = _revise(session, plan.id, revise_payload())
    session.commit()
    logs = session.query(PlanChangeLog).filter(PlanChangeLog.plan_id == plan.id).all()
    assert len(logs) == 1
    log = logs[0]
    assert log.change_type == "revise"
    assert log.operator_id == FINANCE_ID
    assert log.operator_role == "finance"
    assert log.before_json["plan_version"] == 1
    assert log.after_json["plan_version"] == 2
    assert log.after_json["new_plan_id"] == str(new_plan.id)
    assert len(log.before_json["installments"]) == 4


def test_revision_rejects_new_terms_for_settled_seq(session):
    plan = seed_plan(session)
    with pytest.raises(PlanValidation) as excinfo:
        _revise(
            session,
            plan.id,
            revise_payload([{"seq": 1, "amount_cents": 130000, "due_date": (TODAY + timedelta(days=10)).isoformat()}]),
        )
    session.rollback()
    assert excinfo.value.status_code == 422
    assert "settled or invoiced" in excinfo.value.message


def test_revision_rejects_past_due_date(session):
    plan = seed_plan(session)
    with pytest.raises(PlanValidation):
        _revise(
            session,
            plan.id,
            revise_payload([{"seq": 3, "amount_cents": 100000, "due_date": (TODAY - timedelta(days=1)).isoformat()}]),
        )
    session.rollback()


def test_revision_rejects_non_positive_amount(session, client):
    plan = seed_plan(session)
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/revise",
        json=revise_payload([{"seq": 3, "amount_cents": 0, "due_date": (TODAY + timedelta(days=20)).isoformat()}]),
        headers=headers(FINANCE_ID, "finance"),
    )
    assert response.status_code == 422


def test_revision_rejects_duplicate_seq_at_schema_level() -> None:
    with pytest.raises(ValueError):
        ReviseRequest(
            change_type="expand",
            reason="duplicate seq guard",
            effective_date=TODAY,
            new_terms=[
                {"seq": 3, "amount_cents": 1, "due_date": TODAY + timedelta(days=5)},
                {"seq": 3, "amount_cents": 2, "due_date": TODAY + timedelta(days=6)},
            ],
        )


def test_revision_of_superseded_plan_conflicts(session):
    plan = seed_plan(session)
    _revise(session, plan.id, revise_payload())
    session.commit()
    with pytest.raises(PlanConflict) as excinfo:
        _revise(session, plan.id, revise_payload())
    session.rollback()
    assert excinfo.value.code == "plan_not_active"


def test_revision_of_unknown_plan_returns_404(session):
    from app.errors import PlanNotFound

    with pytest.raises(PlanNotFound):
        _revise(session, uuid.uuid4(), revise_payload())
    session.rollback()


def test_revision_http_returns_version_two(session, client):
    plan = seed_plan(session)
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/revise",
        json=revise_payload(),
        headers=headers(FINANCE_ID, "finance"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plan_version"] == 2
    assert body["status"] == "active"
    assert body["supersedes_id"] == str(plan.id)
    assert [row["seq"] for row in body["installments"]] == [1, 2, 3, 4, 5]


def test_revision_requires_org_header(session, client):
    plan = seed_plan(session)
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/revise",
        json=revise_payload(),
        headers={"X-Agent-Token": headers(FINANCE_ID, "finance")["X-Agent-Token"]},
    )
    assert response.status_code == 400


def test_revision_cross_org_returns_404(session, client):
    plan = seed_plan(session)
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/revise",
        json=revise_payload(),
        headers=headers(FINANCE_ID, "finance", org_id=ORG_B),
    )
    assert response.status_code == 404