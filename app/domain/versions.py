"""Pure functions that decide what a new plan version looks like.

Nothing in this module touches the database, which keeps the migration rules
testable without PostgreSQL.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Sequence

from app.errors import PlanValidation


@dataclass(frozen=True)
class InstallmentSnapshot:
    seq: int
    amount_cents: int
    due_date: date
    status: str
    received_cents: int = 0
    invoiced_at: datetime | None = None


@dataclass(frozen=True)
class VersionDraft:
    seq: int
    amount_cents: int
    due_date: date
    status: str
    received_cents: int
    invoiced_at: datetime | None
    carried: bool


def is_settled_or_invoiced(snapshot: InstallmentSnapshot) -> bool:
    """Money that already moved, or an invoice that was already issued, is frozen."""
    return snapshot.received_cents > 0 or snapshot.invoiced_at is not None


def is_carried(
    snapshot: InstallmentSnapshot, today: date, rescheduled: Iterable[int] = ()
) -> bool:
    """Money that moved and issued invoices are frozen.

    An overdue row is a receivable and therefore stays as it is, unless the
    caller explicitly lists its seq in the new terms: rescheduling is the only
    way an overdue row may be recalculated, and it keeps the amount accounted
    for instead of silently dropping it.
    """
    if is_settled_or_invoiced(snapshot):
        return True
    if snapshot.due_date >= today:
        return False
    return snapshot.seq not in set(rescheduled)


def split_carried(
    snapshots: Iterable[InstallmentSnapshot],
    today: date,
    rescheduled: Iterable[int] = (),
) -> tuple[list[InstallmentSnapshot], list[InstallmentSnapshot]]:
    carried: list[InstallmentSnapshot] = []
    recomputed: list[InstallmentSnapshot] = []
    planned = set(rescheduled)
    for item in snapshots:
        if is_carried(item, today, planned):
            carried.append(item)
        else:
            recomputed.append(item)
    return carried, recomputed


def build_revised_version(
    snapshots: Sequence[InstallmentSnapshot],
    new_terms: Sequence[Any],
    today: date,
) -> list[VersionDraft]:
    """Compose the next plan version.

    Carried rows keep seq, amount, due date, status, received_cents and
    invoiced_at without any change. Every other row is replaced by the terms
    supplied by the caller, which must describe unpaid periods: rows that are
    still in the future, plus any overdue row the caller names explicitly.
    """
    requested_seqs = {term.seq for term in new_terms}
    carried, _recomputed = split_carried(snapshots, today, requested_seqs)
    carried_seqs = {item.seq for item in carried}
    seen: set[int] = set()
    for term in new_terms:
        if term.seq in carried_seqs:
            raise PlanValidation(f"installment seq {term.seq} is settled or invoiced and cannot be recalculated")
        if term.seq in seen:
            raise PlanValidation(f"installment seq {term.seq} appears twice in new terms")
        if term.amount_cents <= 0:
            raise PlanValidation(f"installment seq {term.seq} must have a positive amount")
        if term.due_date < today:
            raise PlanValidation(f"installment seq {term.seq} is due before the revision date and cannot be added")
        seen.add(term.seq)

    drafts: list[VersionDraft] = [
        VersionDraft(
            seq=item.seq,
            amount_cents=item.amount_cents,
            due_date=item.due_date,
            status=item.status,
            received_cents=item.received_cents,
            invoiced_at=item.invoiced_at,
            carried=True,
        )
        for item in carried
    ]
    for term in new_terms:
        drafts.append(
            VersionDraft(
                seq=term.seq,
                amount_cents=term.amount_cents,
                due_date=term.due_date,
                status="pending",
                received_cents=0,
                invoiced_at=None,
                carried=False,
            )
        )
    drafts.sort(key=lambda draft: draft.seq)
    return drafts


def snapshot_diff(before: Iterable[InstallmentSnapshot], after: Iterable[VersionDraft]) -> dict:
    """Describe a version change without dumping every unchanged row."""
    before_by_seq = {item.seq: item for item in before}
    after_by_seq = {item.seq: item for item in after}
    added = sorted(set(after_by_seq) - set(before_by_seq))
    removed = sorted(set(before_by_seq) - set(after_by_seq))
    changed = []
    for seq in sorted(set(before_by_seq) & set(after_by_seq)):
        old = before_by_seq[seq]
        new = after_by_seq[seq]
        fields = {}
        for name in ("amount_cents", "due_date", "status", "received_cents"):
            old_value = getattr(old, name)
            new_value = getattr(new, name)
            if old_value != new_value:
                fields[name] = {"from": _json_value(old_value), "to": _json_value(new_value)}
        if fields:
            changed.append({"seq": seq, "fields": fields})
    return {"added_seqs": added, "removed_seqs": removed, "changed": changed}


def _json_value(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value
