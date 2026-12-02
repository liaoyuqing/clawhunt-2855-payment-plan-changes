"""Shared constants and seed helpers for the database test subset."""

from __future__ import annotations

import time
import uuid
from datetime import date, datetime, timedelta, timezone

from app.auth import sign_token
from app.models import PaymentInstallment, PaymentPlan

SECRET = "unit-test-agent-token-secret"
ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
OTHER_ORG_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
SITE_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")


def agent_token(
    role: str,
    *,
    agent_id: str = "agent-1812",
    issued_at: int | None = None,
    secret: str = SECRET,
) -> str:
    stamp = int(time.time()) if issued_at is None else int(issued_at)
    signature = sign_token(secret, agent_id, role, stamp)
    return agent_id + "." + role + "." + str(stamp) + "." + signature


def headers(role: str = "finance", *, org_id: uuid.UUID | None = ORG_ID) -> dict:
    result = {"X-Agent-Token": agent_token(role)}
    if org_id is not None:
        result["X-Org-Id"] = str(org_id)
    return result


def make_plan(
    db,
    *,
    installments: list[dict],
    status: str = "active",
    plan_version: int = 1,
    org_id: uuid.UUID = ORG_ID,
    contract_id: uuid.UUID | None = None,
    terms: dict | None = None,
    supersedes_id: uuid.UUID | None = None,
    change_type: str | None = None,
) -> PaymentPlan:
    plan = PaymentPlan(
        org_id=org_id,
        site_id=SITE_ID,
        contract_id=contract_id or uuid.uuid4(),
        plan_version=plan_version,
        status=status,
        supersedes_id=supersedes_id,
        change_type=change_type,
        effective_date=None,
        currency="CNY",
        terms=terms if terms is not None else {"deposit_cents": 500000},
        created_by="seed",
    )
    for spec in installments:
        received = int(spec.get("received_cents", 0) or 0)
        invoiced_at = spec.get("invoiced_at")
        default_status = "received" if received > 0 else "pending"
        plan.installments.append(
            PaymentInstallment(
                org_id=org_id,
                site_id=SITE_ID,
                seq=int(spec["seq"]),
                amount_cents=int(spec["amount_cents"]),
                due_date=spec["due_date"],
                status=spec.get("status", default_status),
                received_cents=received,
                invoiced_at=invoiced_at,
                created_by="seed",
            )
        )
    db.add(plan)
    db.commit()
    return plan


def schedule(
    offsets_and_amounts: list[tuple[int, int]],
    *,
    today: date | None = None,
) -> list[dict]:
    reference = today or date.today()
    return [
        {"seq": index + 1, "amount_cents": amount, "due_date": reference + timedelta(days=offset)}
        for index, (offset, amount) in enumerate(offsets_and_amounts)
    ]


def reload_plan(db, plan: PaymentPlan) -> PaymentPlan:
    db.expire_all()
    return db.get(PaymentPlan, plan.id)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def days(offset: int, *, today: date | None = None) -> date:
    return (today or date.today()) + timedelta(days=offset)
