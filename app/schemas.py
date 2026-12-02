"""Request and response payloads."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ChangeType = Literal["expand", "shrink", "repricing"]


class NewInstallmentIn(BaseModel):
    seq: int = Field(ge=1, le=240)
    amount_cents: int = Field(gt=0, le=10**12)
    due_date: date


class NewTermsIn(BaseModel):
    effective_date: date
    installments: list[NewInstallmentIn] = Field(min_length=1, max_length=120)
    note: str | None = Field(default=None, max_length=500)


class ReviseRequest(BaseModel):
    change_type: ChangeType
    reason: str = Field(min_length=1, max_length=500)
    new_terms: NewTermsIn

    @field_validator("reason")
    @classmethod
    def _reason_stripped(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("reason must not be blank")
        return cleaned


class TerminateRequest(BaseModel):
    termination_date: date
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_stripped(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("reason must not be blank")
        return cleaned


class VoidRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def _reason_stripped(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("reason must not be blank")
        return cleaned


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
    terms: dict | None
    installments: list[InstallmentOut]


class ChangeLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    plan_id: uuid.UUID
    change_type: str
    reason: str
    operator_id: str
    operator_role: str
    before_json: dict
    after_json: dict
    created_at: datetime


class ErrorOut(BaseModel):
    detail: dict
