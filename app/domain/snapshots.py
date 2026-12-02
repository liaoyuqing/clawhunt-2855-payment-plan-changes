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

_PLAN_FIELDS = ("plan_id", "contract_id", "plan_version", "status", "currency", "total_cents")
_INSTALLMENT_FIELDS = ("amount_cents", "due_date", "status", "received_cents", "invoiced_at")


def _changed_fields(before: dict, after: dict, keys) -> dict:
    changed: dict = {}
    for key in keys:
        old_value = before.get(key)
        new_value = after.get(key)
        if old_value != new_value:
            changed[key] = {"from": old_value, "to": new_value}
    return changed


def diff_states(before: dict, after: dict) -> dict:
    """Describe what actually changed between two plan states.

    Every partition is always present, so a machine checker can assert on
    keys without worrying about which branch of the change happened.
    """
    old_rows = {row["seq"]: row for row in before.get("installments", [])}
    new_rows = {row["seq"]: row for row in after.get("installments", [])}
    changed_rows = []
    for seq in sorted(set(old_rows) & set(new_rows)):
        fields = _changed_fields(old_rows[seq], new_rows[seq], _INSTALLMENT_FIELDS)
        if fields:
            changed_rows.append({"seq": seq, "fields": fields})
    return {
        "plan": {"changed": _changed_fields(before, after, _PLAN_FIELDS)},
        "installments": {
            "added": sorted(set(new_rows) - set(old_rows)),
            "removed": sorted(set(old_rows) - set(new_rows)),
            "changed": changed_rows,
        },
    }
