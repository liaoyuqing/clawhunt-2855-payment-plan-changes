"""Domain errors mapped to HTTP responses by the API layer."""

from __future__ import annotations


class PlanRuleError(Exception):
    """A business rule rejected the requested change."""

    default_code = "plan_rule_violation"
    default_status = 409

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.status_code = status_code or self.default_status


class PlanConflict(PlanRuleError):
    """The plan state does not allow the requested transition."""

    default_code = "plan_state_conflict"


class PlanValidation(PlanRuleError):
    """The requested version payload is internally inconsistent."""

    default_code = "plan_terms_invalid"
    default_status = 422
