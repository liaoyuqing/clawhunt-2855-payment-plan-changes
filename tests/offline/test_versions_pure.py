"""Version math is pure: no database, no clock other than the argument."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.domain.versions import (
    InstallmentSnapshot,
    build_revised_version,
    is_carried,
    is_settled_or_invoiced,
    snapshot_diff,
    split_carried,
)
from app.errors import PlanValidation

ESCROW = date(2026, 5, 1)


def _term(seq: int, amount: int, due: date):
    return SimpleNamespace(seq=seq, amount_cents=amount, due_date=due)


def _row(seq: int, amount: int, due: date, **kwargs) -> InstallmentSnapshot:
    kwargs.setdefault("status", "pending")
    return InstallmentSnapshot(seq=seq, amount_cents=amount, due_date=due, **kwargs)


def test_paid_row_is_settled() -> None:
    assert is_settled_or_invoiced(_row(1, 100, ESCROW, received_cents=100)) is True


def test_invoiced_row_is_settled() -> None:
    assert is_settled_or_invoiced(_row(1, 100, ESCROW, invoiced_at=datetime.now(timezone.utc))) is True


def test_plain_pending_row_is_not_settled() -> None:
    assert is_settled_or_invoiced(_row(1, 100, ESCROW)) is False


def test_overdue_row_is_carried_even_without_money() -> None:
    row = _row(1, 100, ESCROW - timedelta(days=1))
    assert is_carried(row, ESCROW) is True


def test_overdue_row_can_be_rescheduled_when_named() -> None:
    row = _row(1, 100, ESCROW - timedelta(days=1))
    assert is_carried(row, ESCROW, {1}) is False


def test_build_reschedules_named_overdue_row() -> None:
    rows = [_row(1, 100, ESCROW - timedelta(days=5))]
    terms = [_term(1, 250, ESCROW + timedelta(days=30))]
    drafts = build_revised_version(rows, terms, ESCROW)
    assert [draft.seq for draft in drafts] == [1]
    assert drafts[0].amount_cents == 250
    assert drafts[0].carried is False
    assert drafts[0].status == "pending"


def test_future_row_without_money_is_recomputed() -> None:
    row = _row(1, 100, ESCROW + timedelta(days=1))
    assert is_carried(row, ESCROW) is False


def test_split_separates_carried_and_recomputed_rows() -> None:
    rows = [
        _row(1, 100, ESCROW - timedelta(days=10), received_cents=100),
        _row(2, 100, ESCROW + timedelta(days=10)),
        _row(3, 100, ESCROW + timedelta(days=20)),
    ]
    carried, recomputed = split_carried(rows, ESCROW)
    assert [row.seq for row in carried] == [1]
    assert [row.seq for row in recomputed] == [2, 3]


def test_build_copies_carried_rows_verbatim() -> None:
    rows = [
        _row(1, 100, ESCROW - timedelta(days=10), received_cents=100, status="received"),
        _row(2, 100, ESCROW + timedelta(days=10)),
    ]
    drafts = build_revised_version(rows, [_term(2, 130, ESCROW + timedelta(days=15))], ESCROW)
    carried = [draft for draft in drafts if draft.carried]
    assert len(carried) == 1
    assert carried[0].seq == 1
    assert carried[0].amount_cents == 100
    assert carried[0].received_cents == 100
    assert carried[0].status == "received"


def test_build_replaces_recomputed_rows_with_new_terms() -> None:
    rows = [_row(1, 100, ESCROW + timedelta(days=10))]
    drafts = build_revised_version(rows, [_term(1, 130, ESCROW + timedelta(days=12))], ESCROW)
    assert len(drafts) == 1
    assert drafts[0].amount_cents == 130
    assert drafts[0].carried is False
    assert drafts[0].status == "pending"


def test_build_sorts_by_seq() -> None:
    rows = [_row(1, 100, ESCROW + timedelta(days=10))]
    drafts = build_revised_version(
        rows,
        [_term(3, 50, ESCROW + timedelta(days=30)), _term(2, 60, ESCROW + timedelta(days=20))],
        ESCROW,
    )
    assert [draft.seq for draft in drafts] == [2, 3]


def test_build_rejects_new_terms_for_carried_seq() -> None:
    rows = [_row(1, 100, ESCROW - timedelta(days=5), received_cents=100)]
    with pytest.raises(PlanValidation) as excinfo:
        build_revised_version(rows, [_term(1, 120, ESCROW + timedelta(days=5))], ESCROW)
    assert excinfo.value.status_code == 422


def test_build_rejects_past_due_date() -> None:
    rows = [_row(1, 100, ESCROW + timedelta(days=30))]
    with pytest.raises(PlanValidation):
        build_revised_version(rows, [_term(1, 100, ESCROW - timedelta(days=1))], ESCROW)


def test_build_rejects_non_positive_amount() -> None:
    rows = [_row(1, 100, ESCROW + timedelta(days=30))]
    with pytest.raises(PlanValidation):
        build_revised_version(rows, [_term(1, -1, ESCROW + timedelta(days=30))], ESCROW)


def test_build_rejects_duplicate_terms() -> None:
    rows = [_row(1, 100, ESCROW + timedelta(days=30))]
    with pytest.raises(PlanValidation):
        build_revised_version(
            rows,
            [_term(2, 10, ESCROW + timedelta(days=31)), _term(2, 20, ESCROW + timedelta(days=32))],
            ESCROW,
        )


def test_diff_reports_added_removed_and_changed() -> None:
    before = [_row(1, 100, ESCROW), _row(2, 100, ESCROW)]
    after_rows = [_row(1, 150, ESCROW + timedelta(days=5)), _row(3, 100, ESCROW)]
    from app.domain.versions import VersionDraft

    after = [
        VersionDraft(seq=1, amount_cents=150, due_date=ESCROW + timedelta(days=5), status="pending", received_cents=0, invoiced_at=None, carried=False),
        VersionDraft(seq=3, amount_cents=100, due_date=ESCROW, status="pending", received_cents=0, invoiced_at=None, carried=False),
    ]
    diff = snapshot_diff(before, after)
    assert diff["added_seqs"] == [3]
    assert diff["removed_seqs"] == [2]
    assert diff["changed"][0]["seq"] == 1
    assert diff["changed"][0]["fields"]["amount_cents"] == {"from": 100, "to": 150}
