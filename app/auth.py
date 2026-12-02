"""Signed agent tokens and role based access control.

A token has the shape agent_id.role.issued_at.signature where the signature is
the hex HMAC-SHA256 of "agent_id|role|issued_at" keyed with AGENT_TOKEN_SECRET.
Plain role headers are deliberately not accepted: the role is covered by the
signature, so a caller cannot escalate by editing a header.
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request

ROLE_FINANCE = "finance"
ROLE_OPS_SUPERVISOR = "ops_supervisor"
ROLE_CONSULTANT = "consultant"

WRITE_ROLES = (ROLE_FINANCE, ROLE_OPS_SUPERVISOR)
READ_ROLES = (ROLE_FINANCE, ROLE_OPS_SUPERVISOR, ROLE_CONSULTANT)
ALL_ROLES = READ_ROLES


class AuthError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Principal:
    agent_id: str
    role: str

    @property
    def can_write(self) -> bool:
        return self.role in WRITE_ROLES


def sign_token(secret: str, agent_id: str, role: str, issued_at: int | str) -> str:
    message = (agent_id + "|" + role + "|" + str(issued_at)).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def parse_agent_token(
    raw: str,
    secret: str,
    *,
    now: int | None = None,
    ttl_seconds: int = 300,
) -> Principal:
    parts = raw.split(".")
    if len(parts) != 4:
        raise AuthError("token must have four dot separated segments")
    agent_id, role, issued_at, signature = parts
    if not agent_id or len(agent_id) > 64:
        raise AuthError("token agent id is missing or too long")
    if role not in ALL_ROLES:
        raise AuthError("token role is not recognised")
    if not issued_at.isdigit():
        raise AuthError("token issue time is not a unix timestamp")
    expected = sign_token(secret, agent_id, role, issued_at)
    if not hmac.compare_digest(expected, signature):
        raise AuthError("token signature does not verify")
    reference = int(time.time()) if now is None else int(now)
    if abs(reference - int(issued_at)) > ttl_seconds:
        raise AuthError("token is outside the accepted clock window")
    return Principal(agent_id=agent_id, role=role)


def get_principal(request: Request, x_agent_token: str | None = Header(default=None)) -> Principal:
    settings = request.app.state.settings
    if not x_agent_token:
        raise HTTPException(
            status_code=401,
            detail={"code": "token_required", "message": "X-Agent-Token header is required"},
        )
    try:
        return parse_agent_token(
            x_agent_token,
            settings.agent_token_secret,
            ttl_seconds=settings.token_ttl_seconds,
        )
    except AuthError as exc:
        raise HTTPException(
            status_code=401, detail={"code": "token_invalid", "message": exc.message}
        ) from exc


def require_roles(*roles: str):
    allowed = frozenset(roles)

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role not in allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "role_forbidden",
                    "message": "role " + principal.role + " may not perform this operation",
                    "allowed_roles": sorted(allowed),
                },
            )
        return principal

    return dependency


def get_org_id(x_org_id: str | None = Header(default=None)) -> uuid.UUID:
    if not x_org_id:
        raise HTTPException(
            status_code=400,
            detail={"code": "org_header_required", "message": "X-Org-Id header is required"},
        )
    try:
        return uuid.UUID(x_org_id)
    except (ValueError, AttributeError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "org_header_invalid", "message": "X-Org-Id must be a uuid"},
        ) from exc
