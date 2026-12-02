"""Signed agent tokens and role checks."""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Depends, Header, HTTPException, Request

WRITE_ROLES = ("finance", "ops_supervisor")
READ_ROLES = ("finance", "ops_supervisor", "consultant")


@dataclass(frozen=True)
class Principal:
    agent_id: uuid.UUID
    role: str


def sign_token(secret: str, agent_id: str, role: str, ts: int) -> str:
    payload = agent_id + "|" + role + "|" + str(ts)
    digest = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return agent_id + "." + role + "." + str(ts) + "." + digest


def parse_token(secret: str, token: str, ttl_seconds: int) -> Principal:
    parts = token.split(".")
    if len(parts) != 4:
        raise ValueError("token must have four dot separated parts")
    agent_raw, role, ts_raw, signature = parts
    try:
        agent_id = uuid.UUID(agent_raw)
        ts = int(ts_raw)
    except ValueError as exc:
        raise ValueError("agent id or timestamp is not valid") from exc
    if abs(time.time() - ts) > ttl_seconds:
        raise ValueError("token is expired")
    expected = hmac.new(
        secret.encode("utf-8"),
        (agent_raw + "|" + role + "|" + ts_raw).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise ValueError("signature mismatch")
    if role not in READ_ROLES:
        raise ValueError("unknown role")
    return Principal(agent_id=agent_id, role=role)


def get_principal(
    request: Request,
    x_agent_token: str | None = Header(default=None, alias="X-Agent-Token"),
) -> Principal:
    settings = request.app.state.settings
    if not x_agent_token:
        raise HTTPException(
            status_code=401,
            detail={"code": "token_missing", "message": "X-Agent-Token header is required"},
        )
    try:
        return parse_token(settings.agent_token_secret, x_agent_token, settings.token_ttl_seconds)
    except ValueError as exc:
        raise HTTPException(
            status_code=401,
            detail={"code": "token_invalid", "message": str(exc)},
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


def get_org_id(
    request: Request,
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> uuid.UUID:
    if not x_org_id:
        raise HTTPException(
            status_code=400,
            detail={"code": "org_id_missing", "message": "X-Org-Id header is required"},
        )
    try:
        return uuid.UUID(x_org_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "org_id_invalid", "message": "X-Org-Id is not a UUID"},
        ) from exc
