"""Plain-dict snapshots used for change logs and for version planning."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Iterable

from app.domain.versions import InstallmentSnapshot


def to_snapshot(row: Any) -> InstallmentSnapshot:
    return InstallmentSnapshot(
        seq=int(row.seq),
        amount_cents=int(row.amount_cents),
        due_date=row.due_date,
        status=str(row.status),
        received_cents=int(row.received_cents or 0),
        invoiced_at=row.invoiced_at,
    )


def _iso(value: date | datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def plan_snapshot(plan: Any, installments: Iterable[Any] | None = None) -> dict:
    """Serialise a plan and its instalments into a JSON-safe dict.

    Works on the ORM object as well as on any duck-typed stand-in, which keeps
    it usable from the offline test subset.
    """
    rows = list(installments if installments is not None else plan.installments)
    rows.sort(key=lambda row: int(row.seq))
    items = [
        {
            "seq": int(row.seq),
            "amount_cents": int(row.amount_cents),
            "due_date": _iso(row.due_date),
            "status": str(row.status),
            "received_cents": int(row.received_cents or 0),
            "invoiced_at": _iso(row.invoiced_at),
            "carried_from_id": str(getattr(row, "carried_from_id", "") or "") or None,
        }
        for row in rows
    ]
    return {
        "plan_id": str(plan.id),
        "plan_version": int(plan.plan_version),
        "status": str(plan.status),
        "contract_id": str(plan.contract_id),
        "effective_date": _iso(getattr(plan, "effective_date", None)),
        "installment_count": len(items),
        "total_amount_cents": sum(item["amount_cents"] for item in items),
        "received_total_cents": sum(item["received_cents"] for item in items),
        "installments": items,
    }
