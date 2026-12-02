"""AC1: a supplementary agreement creates version 2 and never rewrites settled money."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.models import PlanChangeLog, PaymentInstallment, PaymentPlan
from tests.db.support import days, headers, make_plan, reload_plan, utc_now

REVISE_URL = "/api/finance/payment-plans/{plan_id}/revise"


def seed_plan(db):
    """Two received, one invoiced and four future instalments."""
    return make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(-60), "received_cents": 300000},
            {"seq": 2, "amount_cents": 300000, "due_date": days(-30), "received_cents": 300000},
            {"seq": 3, "amount_cents": 300000, "due_date": days(10)},
            {"seq": 4, "amount_cents": 300000, "due_date": days(40)},
            {"seq": 5, "amount_cents": 300000, "due_date": days(70)},
            {"seq": 6, "amount_cents": 300000, "due_date": days(100)},
            {
                "seq": 7,
                "amount_cents": 300000,
                "due_date": days(130),
                "invoiced_at": utc_now() - timedelta(days=2),
            },
        ],
        terms={"deposit_cents": 500000},
    )


def revise_body(*, seqs=(3, 4, 5, 6), amount_cents=350000, offsets=(15, 45, 75, 105)):
    return {
        "change_type": "expand",
        "reason": "supplemental agreement A-2026-04: 40 extra workstations",
        "new_terms": {
            "effective_date": days(0).isoformat(),
            "installments": [
                {
                    "seq": seq,
                    "amount_cents": amount_cents,
                    "due_date": days(offset).isoformat(),
                }
                for seq, offset in zip(seqs, offsets)
            ],
            "note": "unit price raised after expansion",
        },
    }


def rows_of(db, plan_id):
    statement = (
        select(PaymentInstallment)
        .where(PaymentInstallment.plan_id == plan_id)
        .order_by(PaymentInstallment.seq)
    )
    return {row.seq: row for row in db.execute(statement).scalars()}


def test_expand_creates_version_two_and_supersedes_old_plan(client, db):
    plan = seed_plan(db)
    response = client.post(
        REVISE_URL.format(plan_id=plan.id), json=revise_body(), headers=headers("finance")
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["plan_version"] == 2
    assert body["status"] == "active"
    assert body["change_type"] == "expand"
    assert body["supersedes_id"] == str(plan.id)
    assert reload_plan(db, plan).status == "superseded"


def test_settled_installments_are_carried_unchanged(client, db):
    plan = seed_plan(db)
    old_rows = rows_of(db, plan.id)
    new_id = client.post(
        REVISE_URL.format(plan_id=plan.id), json=revise_body(), headers=headers()
    ).json()["id"]
    new_rows = rows_of(db, new_id)

    for seq in (1, 2):
        assert new_rows[seq].amount_cents == 300000
        assert new_rows[seq].received_cents == 300000
        assert new_rows[seq].status == "received"
        assert new_rows[seq].due_date == old_rows[seq].due_date
        assert new_rows[seq].carried_from_id == old_rows[seq].id


def test_invoiced_installment_is_carried_unchanged(client, db):
    plan = seed_plan(db)
    old_rows = rows_of(db, plan.id)
    new_id = client.post(
        REVISE_URL.format(plan_id=plan.id), json=revise_body(), headers=headers()
    ).json()["id"]
    new_rows = rows_of(db, new_id)

    assert new_rows[7].amount_cents == 300000
    assert new_rows[7].status == "pending"
    assert new_rows[7].invoiced_at == old_rows[7].invoiced_at
    assert new_rows[7].carried_from_id == old_rows[7].id


def test_future_unpaid_installments_are_recalculated(client, db):
    plan = seed_plan(db)
    new_id = client.post(
        REVISE_URL.format(plan_id=plan.id), json=revise_body(), headers=headers()
    ).json()["id"]
    new_rows = rows_of(db, new_id)

    for seq in (3, 4, 5, 6):
        assert new_rows[seq].amount_cents == 350000
        assert new_rows[seq].status == "pending"
        assert new_rows[seq].received_cents == 0
        assert new_rows[seq].carried_from_id is None


def test_overdue_unpaid_installment_is_not_rescheduled(client, db):
    plan = make_plan(
        db,
        installments=[
            {"seq": 1, "amount_cents": 300000, "due_date": days(-5)},
            {"seq": 2, "amount_cents": 300000, "due_date": days(30)},
            {"seq": 3, "amount_cents": 300000, "due_date": days(60)},
        ],
    )
    old_rows = rows_of(db, plan.id)
    response = client.post(
        REVISE_URL.format(plan_id=plan.id),
        json={
            "change_type": "repricing",
            "reason": "annual unit price reset",
            "new_terms": {
                "effective_date": days(0).isoformat(),
                "installments": [
                    {"seq": 2, "amount_cents": 330000, "due_date": days(30).isoformat()},
                    {"seq": 3, "amount_cents": 330000, "due_date": days(60).isoformat()},
                ],
            },
        },
        headers=headers("finance"),
    )
    assert response.status_code == 200, response.text
    new_rows = rows_of(db, response.json()["id"])
    assert new_rows[1].amount_cents == 300000
    assert new_rows[1].due_date == old_rows[1].due_date
    assert new_rows[1].status == "pending"
    assert new_rows[1].carried_from_id == old_rows[1].id
    assert new_rows[2].amount_cents == 330000


def test_revise_writes_change_log_with_before_and_after(client, db):
    plan = seed_plan(db)
    client.post(REVISE_URL.format(plan_id=plan.id), json=revise_body(), headers=headers())
    db.expire_all()
    logs = list(
        db.execute(select(PlanChangeLog).where(PlanChangeLog.plan_id == plan.id)).scalars()
    )
    assert len(logs) == 1
    log = logs[0]
    assert log.change_type == "revise"
    assert log.operator_role == "finance"
    assert log.reason.startswith("supplemental agreement")
    assert log.before_json["plan_version"] == 1
    assert log.after_json["plan_version"] == 2
    assert log.before_json["installment_count"] == 7
    assert log.after_json["installment_count"] == 7
    assert log.after_json["total_amount_cents"] > log.before_json["total_amount_cents"]


def test_revise_on_superseded_plan_returns_409(client, db):
    plan = make_plan(
        db,
        status="superseded",
        installments=[{"seq": 1, "amount_cents": 300000, "due_date": days(20)}],
    )
    response = client.post(
        REVISE_URL.format(plan_id=plan.id), json=revise_body(seqs=(1,), offsets=(25,)), headers=headers()
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "plan_not_active"


def test_revise_rejects_recalculating_a_settled_seq(client, db):
    plan = seed_plan(db)
    response = client.post(
        REVISE_URL.format(plan_id=plan.id),
        json=revise_body(seqs=(1, 3), offsets=(20, 60)),
        headers=headers(),
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "plan_terms_invalid"


def test_revise_rejects_a_due_date_in_the_past(client, db):
    plan = seed_plan(db)
    payload = revise_body(seqs=(3,), offsets=(0,))
    payload["new_terms"]["installments"][0]["due_date"] = days(-2).isoformat()
    response = client.post(REVISE_URL.format(plan_id=plan.id), json=payload, headers=headers())
    assert response.status_code == 422
    assert "cannot be added" in response.json()["detail"]["message"]


def test_shrink_removes_future_installments(client, db):
    plan = seed_plan(db)
    response = client.post(
        REVISE_URL.format(plan_id=plan.id),
        json=revise_body(seqs=(3, 4), offsets=(15, 45)),
        headers=headers(),
    )
    assert response.status_code == 200, response.text
    new_rows = rows_of(db, response.json()["id"])
    assert sorted(new_rows) == [1, 2, 3, 4, 7]
    assert new_rows[3].amount_cents == 350000


def test_repricing_only_changes_amounts(client, db):
    plan = seed_plan(db)
    response = client.post(
        REVISE_URL.format(plan_id=plan.id),
        json={
            "change_type": "repricing",
            "reason": "index linked price adjustment",
            "new_terms": {
                "effective_date": days(0).isoformat(),
                "installments": [
                    {
                        "seq": seq,
                        "amount_cents": 310000 + seq * 1000,
                        "due_date": days(offset).isoformat(),
                    }
                    for seq, offset in zip((3, 4, 5, 6), (15, 45, 75, 105))
                ],
            },
        },
        headers=headers(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["change_type"] == "repricing"
    new_rows = rows_of(db, body["id"])
    assert new_rows[3].amount_cents == 313000
    assert new_rows[6].amount_cents == 316000


def test_revise_requires_a_reason(client, db):
    plan = seed_plan(db)
    payload = revise_body()
    payload["reason"] = "   "
    response = client.post(REVISE_URL.format(plan_id=plan.id), json=payload, headers=headers())
    assert response.status_code == 422


@pytest.mark.parametrize("change_type", ["expand", "shrink", "repricing"])
def test_every_change_type_is_accepted(client, db, change_type):
    plan = seed_plan(db)
    payload = revise_body()
    payload["change_type"] = change_type
    response = client.post(REVISE_URL.format(plan_id=plan.id), json=payload, headers=headers())
    assert response.status_code == 200, response.text
    assert response.json()["change_type"] == change_type
