"""Every mutation and read is scoped to the caller organisation."""

from __future__ import annotations

from datetime import timedelta

from app.models import PlanChangeLog
from tests.support import CONSULTANT_ID, FINANCE_ID, ORG_B, TODAY, headers, revise_payload, seed_plan


def test_read_from_other_org_is_404(session, client):
    plan = seed_plan(session)
    response = client.get(
        f"/api/finance/payment-plans/{plan.id}",
        headers=headers(FINANCE_ID, "finance", org_id=ORG_B),
    )
    assert response.status_code == 404


def test_void_from_other_org_is_404(session, client):
    plan = seed_plan(
        session,
        installments=[{"seq": 1, "amount_cents": 1000, "due_date": TODAY + timedelta(days=5)}],
    )
    response = client.post(
        f"/api/finance/payment-plans/{plan.id}/void",
        json={"reason": "other org tries to void"},
        headers=headers(FINANCE_ID, "finance", org_id=ORG_B),
    )
    assert response.status_code == 404
    assert session.query(PlanChangeLog).count() == 0


def test_change_logs_only_return_rows_for_the_caller_org(session, client):
    plan = seed_plan(session)
    client.post(
        f"/api/finance/payment-plans/{plan.id}/revise",
        json=revise_payload(),
        headers=headers(FINANCE_ID, "finance"),
    )
    own = client.get(
        f"/api/finance/payment-plans/{plan.id}/change-logs",
        headers=headers(CONSULTANT_ID, "consultant"),
    )
    assert own.status_code == 200
    assert own.json()["total"] >= 1
    foreign = client.get(
        f"/api/finance/payment-plans/{plan.id}/change-logs",
        headers=headers(CONSULTANT_ID, "consultant", org_id=ORG_B),
    )
    assert foreign.status_code == 200
    assert foreign.json()["total"] == 0
