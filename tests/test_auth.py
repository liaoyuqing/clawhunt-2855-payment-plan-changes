"""AC3: sales consultants are read only on every mutation endpoint."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.auth import Principal, sign_token
from app.services.payment_plans import revise_plan
from app.schemas import ReviseRequest
from tests.support import (
    CONSULTANT_ID,
    FINANCE_ID,
    OPS_ID,
    SECRET,
    TODAY,
    headers,
    revise_payload,
    seed_plan,
)


def _paths(plan_id) -> list[str]:
    base = f"/api/finance/payment-plans/{plan_id}"
    return [base + "/revise", base + "/terminate", base + "/void"]


def test_consultant_is_forbidden_on_revise(session, client):
    plan = seed_plan(session)
    response = client.post(
        _paths(plan.id)[0],
        json=revise_payload(),
        headers=headers(CONSULTANT_ID, "consultant"),
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "role_forbidden"


def test_consultant_is_forbidden_on_terminate(session, client):
    plan = seed_plan(session)
    response = client.post(
        _paths(plan.id)[1],
        json={"termination_date": (TODAY + timedelta(days=30)).isoformat(), "reason": "tenant leaves"},
        headers=headers(CONSULTANT_ID, "consultant"),
    )
    assert response.status_code == 403


def test_consultant_is_forbidden_on_void(session, client):
    plan = seed_plan(session)
    response = client.post(
        _paths(plan.id)[2],
        json={"reason": "contract withdrawn"},
        headers=headers(CONSULTANT_ID, "consultant"),
    )
    assert response.status_code == 403


def test_consultant_can_read_plan(session, client):
    plan = seed_plan(session)
    response = client.get(_paths(plan.id)[0].replace("/revise", ""), headers=headers(CONSULTANT_ID, "consultant"))
    assert response.status_code == 200
    assert response.json()["plan_version"] == 1


def test_finance_can_revise(session, client):
    plan = seed_plan(session)
    response = client.post(
        _paths(plan.id)[0],
        json=revise_payload(),
        headers=headers(FINANCE_ID, "finance"),
    )
    assert response.status_code == 200
    assert response.json()["plan_version"] == 2


def test_ops_supervisor_can_void(session, client):
    plan = seed_plan(
        session,
        installments=[{"seq": 1, "amount_cents": 50000, "due_date": TODAY + timedelta(days=15)}],
    )
    response = client.post(
        _paths(plan.id)[2],
        json={"reason": "operator voids the contract"},
        headers=headers(OPS_ID, "ops_supervisor"),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "voided"


def test_missing_token_is_401(session, client):
    plan = seed_plan(session)
    response = client.post(_paths(plan.id)[2], json={"reason": "no token at all"})
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "token_missing"


def test_tampered_signature_is_401(session, client):
    plan = seed_plan(session)
    token = headers(FINANCE_ID, "finance")["X-Agent-Token"]
    tampered = token[:-4] + "0000"
    response = client.post(
        _paths(plan.id)[2],
        json={"reason": "tampered signature"},
        headers={"X-Agent-Token": tampered, "X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "token_invalid"


def test_expired_token_is_401(session, client):
    plan = seed_plan(session)
    stamp = int((datetime.now(timezone.utc) - timedelta(seconds=3600)).timestamp())
    response = client.post(
        _paths(plan.id)[2],
        json={"reason": "expired token"},
        headers=headers(FINANCE_ID, "finance", ts=stamp),
    )
    assert response.status_code == 401


def test_unknown_role_is_401(session, client):
    plan = seed_plan(session)
    token = sign_token(SECRET, str(FINANCE_ID), "admin", int(datetime.now(timezone.utc).timestamp()))
    response = client.post(
        _paths(plan.id)[2],
        json={"reason": "unknown role"},
        headers={"X-Agent-Token": token, "X-Org-Id": str(plan.org_id)},
    )
    assert response.status_code == 401


def test_service_layer_accepts_ops_supervisor(session):
    plan = seed_plan(session)
    principal = Principal(agent_id=OPS_ID, role="ops_supervisor")
    revised = revise_plan(session, plan.id, plan.org_id, ReviseRequest(**revise_payload()), principal)
    session.commit()
    assert revised.plan_version == 2
