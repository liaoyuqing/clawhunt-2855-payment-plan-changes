"""Plan state serialisation used by the change log."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.domain.snapshots import installments_to_snapshots, plan_state


def _row(seq: int, amount: int, due: date, **kwargs):
    defaults = {
        "seq": seq,
        "amount_cents": amount,
        "due_date": due,
        "status": "pending",
        "received_cents": 0,
        "invoiced_at": None,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _plan():
    return SimpleNamespace(
        id=uuid.uuid4(),
        contract_id=uuid.uuid4(),
        plan_version=2,
        status="active",
        currency="CNY",
    )


def test_plan_state_reports_totals() -> None:
    rows = [_row(1, 100, date(2026, 5, 1)), _row(2, 250, date(2026, 6, 1))]
    state = plan_state(_plan(), rows)
    assert state["total_cents"] == 350
    assert len(state["installments"]) == 2
    assert state["plan_version"] == 2


def test_plan_state_serialises_dates() -> None:
    stamp = datetime(2026, 4, 1, 9, 30, tzinfo=timezone.utc)
    rows = [_row(1, 100, date(2026, 5, 1), invoiced_at=stamp)]
    state = plan_state(_plan(), rows)
    assert state["installments"][0]["due_date"] == "2026-05-01"
    assert state["installments"][0]["invoiced_at"].startswith("2026-04-01T09:30")


def test_snapshots_copy_money_fields() -> None:
    rows = [_row(1, 100, date(2026, 5, 1), status="received", received_cents=100)]
    snapshots = installments_to_snapshots(rows)
    assert snapshots[0].received_cents == 100
    assert snapshots[0].status == "received"
