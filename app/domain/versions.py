"""Version arithmetic for payment plans.

These helpers are deliberately free of any SQLAlchemy session: the caller reads
the current instalments into immutable snapshots, the pure functions decide how
the next version is composed, and the service layer turns the result into rows.
That split is what makes the version rules testable without a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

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
class NewInstallment:
    seq: int
    amount_cents: int
    due_date: date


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
    """A row that already produced money or an invoice may never be rewritten."""
    return snapshot.received_cents > 0 or snapshot.invoiced_at is not None


def is_carried(snapshot: InstallmentSnapshot, today: date) -> bool:
    """Rows carried verbatim into the next version.

    Settled or invoiced rows are immutable. A row whose due date has already
    passed is also kept as-is: it is an overdue receivable, not a future term,
    so a revision must not silently reschedule it.
    """
    return is_settled_or_invoiced(snapshot) or snapshot.due_date < today


def partition_installments(
    snapshots: list[InstallmentSnapshot], today: date
) -> tuple[list[InstallmentSnapshot], list[InstallmentSnapshot]]:
    carried: list[InstallmentSnapshot] = []
    recomputed: list[InstallmentSnapshot] = []
    for snapshot in snapshots:
        if is_carried(snapshot, today):
            carried.append(snapshot)
        else:
            recomputed.append(snapshot)
    carried.sort(key=lambda item: item.seq)
    recomputed.sort(key=lambda item: item.seq)
    return carried, recomputed


def build_revised_version(
    snapshots: list[InstallmentSnapshot],
    new_terms: list[NewInstallment],
    today: date,
) -> list[VersionDraft]:
    """Compose the next plan version.

    Carried rows keep seq, amount, due date, status, received_cents and
    invoiced_at without any change. Every other row is replaced by the terms
    supplied by the caller, which must only describe future, unpaid periods.
    """
    carried, _recomputed = partition_installments(snapshots, today)
    carried_seqs = {item.seq for item in carried}
    seen: set[int] = set()
    for term in new_terms:
        if term.seq in carried_seqs:
            raise PlanValidation(
                "installment seq " + str(term.seq) + " is settled, invoiced or overdue and cannot be recalculated"
            )
        if term.seq in seen:
            raise PlanValidation("installment seq " + str(term.seq) + " appears twice in new terms")
        if term.amount_cents <= 0:
            raise PlanValidation("installment seq " + str(term.seq) + " must have a positive amount")
        if term.due_date < today:
            raise PlanValidation(
                "installment seq " + str(term.seq) + " is due before the revision date and cannot be added"
            )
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
    drafts.extend(
        VersionDraft(
            seq=term.seq,
            amount_cents=term.amount_cents,
            due_date=term.due_date,
            status="pending",
            received_cents=0,
            invoiced_at=None,
            carried=False,
        )
        for term in new_terms
    )
    if not drafts:
        raise PlanValidation("a plan version must keep at least one installment")
    drafts.sort(key=lambda item: item.seq)
    return drafts


def carried_total_cents(snapshots: list[InstallmentSnapshot], today: date) -> int:
    carried, _ = partition_installments(snapshots, today)
    return sum(item.received_cents for item in carried)
