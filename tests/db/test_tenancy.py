"""Organisation scoping and the required tenant header."""

from __future__ import annotations

from tests.db.support import ORG_ID, OTHER_ORG_ID, days, headers, agent_token, make_plan

REVISE_URL = "/api/finance/payment-plans/{plan_id}/revise"


def _body():
    return {
        "change_type": "expand",
        "reason": "tenancy probe",
        "new_terms": {
            "effective_date": days(0).isoformat(),
            "installments": [
                {"seq": 1, "amount_cents": 310000, "due_date": days(30).isoformat()}
            ],
        },
    }


def test_plan_from_another_organisation_is_invisible(client, db):
    plan = make_plan(
        db,
        org_id=OTHER_ORG_ID,
        installments=[{"seq": 1, "amount_cents": 300000, "due_date": days(30)}],
    )
    response = client.post(
        REVISE_URL.format(plan_id=plan.id), json=_body(), headers=headers("finance", org_id=ORG_ID)
    )
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "plan_not_found"


def test_missing_org_header_returns_400(client, db):
    plan = make_plan(
        db, installments=[{"seq": 1, "amount_cents": 300000, "due_date": days(30)}]
    )
    response = client.post(
        REVISE_URL.format(plan_id=plan.id),
        json=_body(),
        headers={"X-Agent-Token": agent_token("finance")},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "org_header_required"


def test_invalid_org_header_returns_400(client, db):
    plan = make_plan(
        db, installments=[{"seq": 1, "amount_cents": 300000, "due_date": days(30)}]
    )
    response = client.post(
        REVISE_URL.format(plan_id=plan.id),
        json=_body(),
        headers={"X-Agent-Token": agent_token("finance"), "X-Org-Id": "not-a-uuid"},
    )
    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "org_header_invalid"
