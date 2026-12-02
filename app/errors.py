from __future__ import annotations


class PlanRuleError(Exception):
    status_code = 400
    code = "plan_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class PlanNotFound(PlanRuleError):
    status_code = 404
    code = "payment_plan_not_found"


class PlanConflict(PlanRuleError):
    status_code = 409

    def __init__(self, message: str, code: str = "plan_conflict") -> None:
        super().__init__(message)
        self.code = code


class PlanValidation(PlanRuleError):
    status_code = 422
    code = "revision_terms_invalid"


class OrgMissing(PlanRuleError):
    status_code = 400
    code = "org_id_missing"
