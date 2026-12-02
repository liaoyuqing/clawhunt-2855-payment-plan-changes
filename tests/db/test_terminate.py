"""AC4: early termination cancels future receivables and releases the deposit once."""

from __future__ import annotations

from sqlalchemy import func, select

from app.models import EVENT_DEPOSIT_RELEASE, OutboundEvent, PlanChangeLog, PaymentInstallment
from tests.db.support import days, headers, make_plan, reload_plan, utc_now

TERMINATE_URL = "/api/finance/payment-plans/{plan_id}/terminate"


def seed_terminating_plan(db):
    return make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(-30), "received_cents": 300000},
            {"seq": 2, "amount_cents": 300000, "due_date": days(10)},
            {"seq": 3, "amount_cents": 300000, "due_date": days(40)},
            {"seq": 4, "amount_cents": 300000, "due_date": days(70)},
            {"seq": 5, "amount_cents": 300000, "due_date": days(100), "invoiced_at": utc_now()},
        ],
        terms={"deposit_cents": 500000},
    )


def termination_body(*, offset_days: int = 40):
    return {
        "termination_date": days(offset_days).isoformat(),
        "reason": "tenant returns the space at the end of the notice period",
    }


def statuses_of(db, plan_id):
    db.expire_all()
    rows = list(
        db.execute(
            select(PaymentInstallment)
            .where(PaymentInstallment.plan_id == plan_id)
            .order_by(PaymentInstallment.seq)
        ).scalars()
    )
    return {row.seq: row.status for row in rows}


def test_terminate_cancels_only_installments_after_the_termination_date(client, db):
    plan = seed_terminating_plan(db)
    response = client.post(
        TERMINATE_URL.format(plan_id=plan.id), json=termination_body(), headers=headers("finance")
    )
    assert response.status_code == 200, response.text
    # seq 3 is due on the termination date itself, so only seq 4 is cancelled;
    # seq 5 was already invoiced and keeps its financial obligation.
    assert response.json()["cancelled_installments"] == 1
    assert statuses_of(db, plan.id) == {
        1: "received",
        2: "pending",
        3: "pending",
        4: "cancelled",
        5: "pending",
    }
    assert reload_plan(db, plan).status == "cancelled"


def test_terminate_emits_exactly_one_deposit_release_event(client, db):
    plan = seed_terminating_plan(db)
    response = client.post(
        TERMINATE_URL.format(plan_id=plan.id), json=termination_body(), headers=headers("finance")
    )
    assert response.status_code == 200, response.text
    db.expire_all()
    events = list(
        db.execute(
            select(OutboundEvent).where(
                OutboundEvent.event_type == EVENT_DEPOSIT_RELEASE,
                OutboundEvent.aggregate_id == plan.id,
            )
        ).scalars()
    )
    assert len(events) == 1
    assert str(events[0].id) == response.json()["deposit_release_event_id"]
    assert events[0].payload["deposit_cents"] == 500000
    assert events[0].payload["termination_date"] == days(40).isoformat()
    assert events[0].status == "pending"


def test_installment_due_on_the_termination_date_is_not_cancelled(client, db):
    plan = make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(40)},
            {"seq": 2, "amount_cents": 300000, "due_date": days(41)},
        ],
    )
    response = client.post(
        TERMINATE_URL.format(plan_id=plan.id),
        json=termination_body(offset_days=40),
        headers=headers(),
    )
    assert response.status_code == 200, response.text
    assert statuses_of(db, plan.id) == {1: "pending", 2: "cancelled"}


def test_paid_installment_after_the_termination_date_stays_received(client, db):
    plan = make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(50), "received_cents": 300000},
            {"seq": 2, "amount_cents": 300000, "due_date": days(60)},
        ],
    )
    response = client.post(
        TERMINATE_URL.format(plan_id=plan.id),
        json=termination_body(offset_days=10),
        headers=headers("ops_supervisor"),
    )
    assert response.status_code == 200, response.text
    assert statuses_of(db, plan.id) == {1: "received", 2: "cancelled"}


def test_second_terminate_returns_409_and_keeps_a_single_event(client, db):
    plan = seed_terminating_plan(db)
    first = client.post(
        TERMINATE_URL.format(plan_id=plan.id), json=termination_body(), headers=headers("finance")
    )
    assert first.status_code == 200
    second = client.post(
        TERMINATE_URL.format(plan_id=plan.id), json=termination_body(), headers=headers("finance")
    )
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "plan_not_active"
    db.expire_all()
    count = db.execute(
        select(func.count())
        .select_from(OutboundEvent)
        .where(
            OutboundEvent.event_type == EVENT_DEPOSIT_RELEASE,
            OutboundEvent.aggregate_id == plan.id,
        )
    ).scalar_one()
    assert count == 1


def test_terminate_writes_a_change_log(client, db):
    plan = seed_terminating_plan(db)
    client.post(
        TERMINATE_URL.format(plan_id=plan.id), json=termination_body(), headers=headers("finance")
    )
    db.expire_all()
    logs = list(
        db.execute(select(PlanChangeLog).where(PlanChangeLog.plan_id == plan.id)).scalars()
    )
    assert len(logs) == 1
    assert logs[0].change_type == "terminate"
    assert logs[0].reason.startswith("tenant returns")
    after_statuses = [item["status"] for item in logs[0].after_json["installments"]]
    assert after_statuses.count("cancelled") == 1
