from __future__ import annotations

import os
import uuid
from datetime import date, datetime, timedelta, timezone

from app.auth import sign_token
from app.models import PaymentInstallment, PaymentPlan

SECRET = os.environ.get("AGENT_TOKEN_SECRET", "test-secret-2855")
ORG_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
ORG_B = uuid.UUID("22222222-2222-4222-8222-222222222222")
SITE_A = uuid.UUID("33333333-3333-4333-8333-333333333333")
CONTRACT_A = uuid.UUID("44444444-4444-4444-8444-444444444444")
FINANCE_ID = uuid.UUID("55555555-5555-4555-8555-555555555555")
OPS_ID = uuid.UUID("66666666-6666-4666-8666-666666666666")
CONSULTANT_ID = uuid.UUID("77777777-7777-4777-8777-777777777777")

TODAY = date.today()


def headers(agent_id: uuid.UUID, role: str, org_id: uuid.UUID = ORG_A, ts: int | None = None) -> dict:
    stamp = ts if ts is not None else int(datetime.now(timezone.utc).timestamp())
    token = sign_token(SECRET, str(agent_id), role, stamp)
    return {"X-Agent-Token": token, "X-Org-Id": str(org_id)}


def seed_plan(
    session,
    org_id: uuid.UUID = ORG_A,
    contract_id: uuid.UUID = CONTRACT_A,
    plan_version: int = 1,
    status: str = "active",
    deposit_cents: int = 300000,
    installments: list[dict] | None = None,
) -> PaymentPlan:
    plan = PaymentPlan(
        org_id=org_id,
        site_id=SITE_A,
        contract_id=contract_id,
        plan_version=plan_version,
        status=status,
        currency="CNY",
        terms={"deposit_cents": deposit_cents, "lease_months": len(installments or [])},
    )
    session.add(plan)
    session.flush()
    for item in installments or _default_installments():
        session.add(
            PaymentInstallment(
                org_id=org_id,
                site_id=SITE_A,
                plan_id=plan.id,
                seq=item["seq"],
                amount_cents=item["amount_cents"],
                due_date=item["due_date"],
                status=item.get("status", "pending"),
                received_cents=item.get("received_cents", 0),
                invoiced_at=item.get("invoiced_at"),
            )
        )
    session.commit()
    return plan


def _default_installments() -> list[dict]:
    return [
        {"seq": 1, "amount_cents": 100000, "due_date": TODAY - timedelta(days=60), "status": "received", "received_cents": 100000},
        {"seq": 2, "amount_cents": 100000, "due_date": TODAY - timedelta(days=30), "status": "received", "received_cents": 100000},
        {"seq": 3, "amount_cents": 100000, "due_date": TODAY + timedelta(days=30)},
        {"seq": 4, "amount_cents": 100000, "due_date": TODAY + timedelta(days=60)},
    ]


def revise_payload(new_terms: list[dict] | None = None, change_type: str = "expand") -> dict:
    return {
        "change_type": change_type,
        "reason": "tenant expands the leased area from next month",
        "effective_date": (TODAY + timedelta(days=15)).isoformat(),
        "new_terms": new_terms
        or [
            {"seq": 3, "amount_cents": 120000, "due_date": (TODAY + timedelta(days=30)).isoformat()},
            {"seq": 4, "amount_cents": 120000, "due_date": (TODAY + timedelta(days=60)).isoformat()},
            {"seq": 5, "amount_cents": 120000, "due_date": (TODAY + timedelta(days=90)).isoformat()},
        ],
    }
