"""AC2: void is refused with 409 as soon as money or an invoice exists."""

from __future__ import annotations

from sqlalchemy import func, select

from app.models import OutboundEvent, PlanChangeLog, PaymentInstallment
from tests.db.support import days, headers, make_plan, reload_plan, utc_now

VOID_URL = "/api/finance/payment-plans/{plan_id}/void"


def seed_with_deposit_received(db):
    return make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(-40), "received_cents": 300000},
            {"seq": 2, "amount_cents": 300000, "due_date": days(20)},
            {"seq": 3, "amount_cents": 300000, "due_date": days(50)},
        ],
    )


def test_void_with_received_money_returns_409(client, db):
    plan = seed_with_deposit_received(db)
    response = client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "contract signed in error"},
        headers=headers("finance"),
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "plan_has_settlement_records"


def test_rejected_void_leaves_plan_and_installments_untouched(client, db):
    plan = seed_with_deposit_received(db)
    client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "contract signed in error"},
        headers=headers("finance"),
    )
    refreshed = reload_plan(db, plan)
    assert refreshed.status == "active"
    rows = list(
        db.execute(
            select(PaymentInstallment)
            .where(PaymentInstallment.plan_id == plan.id)
            .order_by(PaymentInstallment.seq)
        ).scalars()
    )
    assert [row.status for row in rows] == ["received", "pending", "pending"]
    assert db.execute(select(func.count()).select_from(PlanChangeLog)).scalar_one() == 0
    assert db.execute(select(func.count()).select_from(OutboundEvent)).scalar_one() == 0


def test_void_with_invoice_only_returns_409(client, db):
    plan = make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(15), "invoiced_at": utc_now()},
            {"seq": 2, "amount_cents": 300000, "due_date": days(45)},
        ],
    )
    response = client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "duplicate contract"},
        headers=headers("ops_supervisor"),
    )
    assert response.status_code == 409


def test_void_without_money_voids_plan_and_installments(client, db):
    plan = make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(20)},
            {"seq": 2, "amount_cents": 300000, "due_date": days(50)},
        ],
    )
    response = client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "contract cancelled before first instalment"},
        headers=headers("finance"),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "voided"
    assert {row["status"] for row in body["installments"]} == {"voided"}
    assert reload_plan(db, plan).status == "voided"


def test_void_writes_one_change_log(client, db):
    plan = make_plan(
        db, installments=[{"seq": 1, "amount_cents": 300000, "due_date": days(20)}]
    )
    client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "contract cancelled before first instalment"},
        headers=headers("finance"),
    )
    db.expire_all()
    logs = list(
        db.execute(select(PlanChangeLog).where(PlanChangeLog.plan_id == plan.id)).scalars()
    )
    assert len(logs) == 1
    assert logs[0].change_type == "void"
    assert logs[0].after_json["status"] == "voided"
    assert logs[0].before_json["status"] == "active"


def test_void_twice_returns_409(client, db):
    plan = make_plan(
        db, installments=[{"seq": 1, "amount_cents": 300000, "due_date": days(20)}]
    )
    first = client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "contract cancelled"},
        headers=headers("finance"),
    )
    assert first.status_code == 200
    second = client.post(
        VOID_URL.format(plan_id=plan.id),
        json={"reason": "contract cancelled again"},
        headers=headers("finance"),
    )
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "plan_not_active"
