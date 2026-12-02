"""Token verification and role based access control."""

from __future__ import annotations

import time

from tests.db.support import agent_token, days, headers, make_plan


def _plan(db):
    return make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(20)},
            {"seq": 2, "amount_cents": 300000, "due_date": days(50)},
        ],
    )


def _revise_body():
    return {
        "change_type": "expand",
        "reason": "expand the leased area",
        "new_terms": {
            "effective_date": days(0).isoformat(),
            "installments": [
                {"seq": 1, "amount_cents": 380000, "due_date": days(20).isoformat()},
                {"seq": 2, "amount_cents": 380000, "due_date": days(50).isoformat()},
            ],
        },
    }


def test_missing_token_is_rejected(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers={"X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "token_required"


def test_tampered_signature_is_rejected(client, db):
    plan = _plan(db)
    token = agent_token("finance")
    parts = token.split(".")
    parts[3] = "0" * 64
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers={"X-Agent-Token": ".".join(parts), "X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "token_invalid"


def test_stale_token_is_rejected(client, db):
    plan = _plan(db)
    token = agent_token("finance", issued_at=int(time.time()) - 4000)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers={"X-Agent-Token": token, "X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401


def test_malformed_token_is_rejected(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers={"X-Agent-Token": "not-a-token", "X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401


def test_unknown_role_is_rejected(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers={"X-Agent-Token": agent_token("auditor"), "X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "token_invalid"


def test_consultant_can_read_a_plan(client, db):
    plan = _plan(db)
    response = client.get(
        "/api/finance/payment-plans/" + str(plan.id), headers=headers("consultant")
    )
    assert response.status_code == 200
    assert response.json()["plan_version"] == 1


def test_consultant_cannot_revise(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers=headers("consultant"),
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_forbidden"


def test_consultant_cannot_terminate(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/terminate",
        json={"termination_date": days(30).isoformat(), "reason": "early exit request"},
        headers=headers("consultant"),
    )
    assert response.status_code == 403


def test_consultant_cannot_void(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/void",
        json={"reason": "contract cancelled"},
        headers=headers("consultant"),
    )
    assert response.status_code == 403


def test_operations_supervisor_can_revise(client, db):
    plan = _plan(db)
    response = client.post(
        "/api/finance/payment-plans/" + str(plan.id) + "/revise",
        json=_revise_body(),
        headers=headers("ops_supervisor"),
    )
    assert response.status_code == 200
    assert response.json()["plan_version"] == 2
