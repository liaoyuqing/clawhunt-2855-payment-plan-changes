"""Request validation guardrails that must work before touching the database."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.schemas import InstallmentTerm, ReviseRequest, TerminateRequest, VoidRequest

DAY = date(2026, 5, 1)


def test_revise_requires_at_least_one_term() -> None:
    with pytest.raises(ValidationError):
        ReviseRequest(change_type="expand", reason="expansion", effective_date=DAY, new_terms=[])


def test_revise_rejects_unknown_change_type() -> None:
    with pytest.raises(ValidationError):
        ReviseRequest(
            change_type="rename",
            reason="expansion",
            effective_date=DAY,
            new_terms=[{"seq": 1, "amount_cents": 100, "due_date": DAY}],
        )


def test_term_requires_positive_seq_and_amount() -> None:
    with pytest.raises(ValidationError):
        InstallmentTerm(seq=0, amount_cents=100, due_date=DAY)
    with pytest.raises(ValidationError):
        InstallmentTerm(seq=1, amount_cents=0, due_date=DAY)


def test_revise_rejects_duplicate_seq() -> None:
    with pytest.raises(ValidationError):
        ReviseRequest(
            change_type="shrink",
            reason="shrink the space",
            effective_date=DAY,
            new_terms=[
                {"seq": 2, "amount_cents": 100, "due_date": DAY},
                {"seq": 2, "amount_cents": 200, "due_date": DAY + timedelta(days=1)},
            ],
        )


def test_reason_has_a_minimum_length() -> None:
    with pytest.raises(ValidationError):
        VoidRequest(reason="no")
    with pytest.raises(ValidationError):
        TerminateRequest(termination_date=DAY, reason="x")
