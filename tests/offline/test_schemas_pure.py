"""Request schema validation without a database."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas import ReviseRequest, TerminateRequest, VoidRequest


def test_revise_request_accepts_the_three_change_types():
    for change_type in ("expand", "shrink", "repricing"):
        parsed = ReviseRequest.model_validate(
            {
                "change_type": change_type,
                "reason": "supplemental agreement",
                "new_terms": {
                    "effective_date": "2026-04-01",
                    "installments": [
                        {"seq": 1, "amount_cents": 300000, "due_date": "2026-05-01"}
                    ],
                },
            }
        )
        assert parsed.change_type == change_type


def test_revise_request_rejects_an_unknown_change_type():
    with pytest.raises(ValidationError):
        ReviseRequest.model_validate(
            {
                "change_type": "transfer",
                "reason": "not supported",
                "new_terms": {
                    "effective_date": "2026-04-01",
                    "installments": [
                        {"seq": 1, "amount_cents": 300000, "due_date": "2026-05-01"}
                    ],
                },
            }
        )


def test_revise_request_rejects_a_blank_reason():
    with pytest.raises(ValidationError):
        ReviseRequest.model_validate(
            {
                "change_type": "expand",
                "reason": "   ",
                "new_terms": {
                    "effective_date": "2026-04-01",
                    "installments": [
                        {"seq": 1, "amount_cents": 300000, "due_date": "2026-05-01"}
                    ],
                },
            }
        )


def test_revise_request_rejects_a_zero_amount():
    with pytest.raises(ValidationError):
        ReviseRequest.model_validate(
            {
                "change_type": "expand",
                "reason": "zero amount",
                "new_terms": {
                    "effective_date": "2026-04-01",
                    "installments": [{"seq": 1, "amount_cents": 0, "due_date": "2026-05-01"}],
                },
            }
        )


def test_terminate_and_void_require_a_reason():
    with pytest.raises(ValidationError):
        TerminateRequest.model_validate({"termination_date": "2026-05-01", "reason": ""})
    with pytest.raises(ValidationError):
        VoidRequest.model_validate({"reason": " "})
