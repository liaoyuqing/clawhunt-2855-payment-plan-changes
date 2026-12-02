"""Serialise a plan into the JSON stored in plan_change_logs."""

from __future__ import annotations

from app.domain.versions import InstallmentSnapshot


def installments_to_snapshots(rows) -> list[InstallmentSnapshot]:
    return [
        InstallmentSnapshot(
            seq=row.seq,
            amount_cents=row.amount_cents,
            due_date=row.due_date,
            status=row.status,
            received_cents=row.received_cents,
            invoiced_at=row.invoiced_at,
        )
        for row in rows
    ]


def plan_state(plan, rows) -> dict:
    return {
        "plan_id": str(plan.id),
        "contract_id": str(plan.contract_id),
        "plan_version": plan.plan_version,
        "status": plan.status,
        "currency": plan.currency,
        "installments": [
            {
                "seq": row.seq,
                "amount_cents": row.amount_cents,
                "due_date": row.due_date.isoformat(),
                "status": row.status,
                "received_cents": row.received_cents,
                "invoiced_at": row.invoiced_at.isoformat() if row.invoiced_at else None,
            }
            for row in rows
        ],
        "total_cents": sum(row.amount_cents for row in rows),
    }
