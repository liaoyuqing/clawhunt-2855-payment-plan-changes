"""Snapshot serialisation works on any duck-typed plan object."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.domain.snapshots import plan_snapshot, to_snapshot


def fake_plan():
    plan_id = uuid.uuid4()
    rows = [
        SimpleNamespace(
            seq=2,
            amount_cents=300000,
            due_date=date(2026, 5, 1),
            status="pending",
            received_cents=0,
            invoiced_at=None,
            carried_from_id=None,
        ),
        SimpleNamespace(
            seq=1,
            amount_cents=300000,
            due_date=date(2026, 4, 1),
            status="received",
            received_cents=300000,
            invoiced_at=datetime(2026, 4, 2, 9, 30, tzinfo=timezone.utc),
            carried_from_id=None,
        ),
    ]
    plan = SimpleNamespace(
        id=plan_id,
        plan_version=1,
        status="active",
        contract_id=uuid.uuid4(),
        effective_date=None,
        installments=rows,
    )
    return plan


def test_snapshot_is_json_safe_and_sorted():
    snapshot = plan_snapshot(fake_plan())
    assert [item["seq"] for item in snapshot["installments"]] == [1, 2]
    assert snapshot["total_amount_cents"] == 600000
    assert snapshot["received_total_cents"] == 300000
    assert snapshot["installments"][0]["due_date"] == "2026-04-01"
    assert snapshot["installments"][0]["invoiced_at"] == "2026-04-02T09:30:00+00:00"


def test_to_snapshot_copies_the_fields_versioning_needs():
    row = [item for item in fake_plan().installments if item.seq == 1][0]
    snapshot = to_snapshot(row)
    assert snapshot.seq == 1
    assert snapshot.received_cents == 300000
    assert snapshot.due_date == date(2026, 4, 1)
