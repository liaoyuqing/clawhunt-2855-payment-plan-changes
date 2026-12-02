"""Request and response schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InstallmentTerm(BaseModel):
    seq: int = Field(gt=0)
    amount_cents: int = Field(gt=0)
    due_date: date


class ReviseRequest(BaseModel):
    change_type: str = Field(pattern="^(expand|shrink|repricing)$")
    reason: str = Field(min_length=3, max_length=512)
    effective_date: date
    new_terms: list[InstallmentTerm] = Field(min_length=1)
    terms: dict | None = None

    @field_validator("new_terms")
    @classmethod
    def _unique_seq(cls, value: list[InstallmentTerm]) -> list[InstallmentTerm]:
        seen = set()
        for item in value:
            if item.seq in seen:
                raise ValueError("seq " + str(item.seq) + " appears twice")
            seen.add(item.seq)
        return value


class TerminateRequest(BaseModel):
    termination_date: date
    reason: str = Field(min_length=3, max_length=512)


class VoidRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=512)


class InstallmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    amount_cents: int
    due_date: date
    status: str
    received_cents: int
    invoiced_at: datetime | None
    carried_from_id: uuid.UUID | None


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID | None
    contract_id: uuid.UUID
    plan_version: int
    status: str
    supersedes_id: uuid.UUID | None
    change_type: str | None
    effective_date: date | None
    currency: str
    terms: dict
    installments: list[InstallmentOut]


class ChangeLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    plan_id: uuid.UUID
    change_type: str
    reason: str
    operator_id: uuid.UUID
    operator_role: str
    before_json: dict
    after_json: dict
