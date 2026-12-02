"""Pure version arithmetic: no database, no session, no HTTP."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from app.domain.versions import (
    InstallmentSnapshot,
    NewInstallment,
    build_revised_version,
    partition_installments,
)
from app.errors import PlanValidation

TODAY = date(2026, 4, 1)


def snapshot(seq, *, amount_cents=300000, due_offset=-30, status="pending", received=0, invoiced=None):
    return InstallmentSnapshot(
        seq=seq,
        amount_cents=amount_cents,
        due_date=TODAY + timedelta(days=due_offset),
        status=status,
        received_cents=received,
        invoiced_at=invoiced,
    )


def test_settled_rows_are_carried_verbatim():
    rows = [
        snapshot(1, due_offset=-120, status="received", received=300000),
        snapshot(2, due_offset=30),
    ]
    drafts = build_revised_version(rows, [NewInstallment(2, 350000, TODAY + timedelta(days=45))], TODAY)
    first = drafts[0]
    assert first.carried is True
    assert first.amount_cents == 300000
    assert first.received_cents == 300000
    assert first.status == "received"
    assert drafts[1].carried is False
    assert drafts[1].amount_cents == 350000


def test_invoiced_rows_are_carried_even_when_unpaid():
    invoiced = datetime(2026, 3, 20, tzinfo=timezone.utc)
    rows = [snapshot(1, due_offset=10, invoiced=invoiced), snapshot(2, due_offset=40)]
    drafts = build_revised_version(rows, [NewInstallment(2, 320000, TODAY + timedelta(days=40))], TODAY)
    assert drafts[0].invoiced_at == invoiced
    assert drafts[0].carried is True


def test_overdue_unpaid_rows_are_carried_not_rescheduled():
    rows = [snapshot(1, due_offset=-5), snapshot(2, due_offset=30)]
    carried, recomputed = partition_installments(rows, TODAY)
    assert [item.seq for item in carried] == [1]
    assert [item.seq for item in recomputed] == [2]


def test_settled_seq_cannot_be_recalculated():
    rows = [snapshot(1, due_offset=-90, status="received", received=300000)]
    with pytest.raises(PlanValidation) as error:
        build_revised_version(rows, [NewInstallment(1, 310000, TODAY + timedelta(days=10))], TODAY)
    assert "cannot be recalculated" in str(error.value)


def test_new_term_in_the_past_is_rejected():
    rows = [snapshot(1, due_offset=30)]
    with pytest.raises(PlanValidation) as error:
        build_revised_version(rows, [NewInstallment(1, 310000, TODAY - timedelta(days=1))], TODAY)
    assert "cannot be added" in str(error.value)


def test_duplicate_seq_in_new_terms_is_rejected():
    rows = [snapshot(1, due_offset=30)]
    terms = [
        NewInstallment(1, 310000, TODAY + timedelta(days=10)),
        NewInstallment(1, 310000, TODAY + timedelta(days=20)),
    ]
    with pytest.raises(PlanValidation) as error:
        build_revised_version(rows, terms, TODAY)
    assert "appears twice" in str(error.value)


def test_result_is_ordered_by_seq():
    rows = [
        snapshot(5, due_offset=30),
        snapshot(1, due_offset=-90, status="received", received=300000),
        snapshot(3, due_offset=-10),
    ]
    drafts = build_revised_version(
        rows,
        [
            NewInstallment(2, 300000, TODAY + timedelta(days=10)),
            NewInstallment(5, 300000, TODAY + timedelta(days=30)),
        ],
        TODAY,
    )
    assert [draft.seq for draft in drafts] == [1, 2, 3, 5]
    assert [draft.carried for draft in drafts] == [True, False, True, False]


def test_a_version_may_not_be_empty():
    rows = [snapshot(1, due_offset=30)]
    with pytest.raises(PlanValidation) as error:
        build_revised_version(rows, [], TODAY)
    assert "at least one installment" in str(error.value)
