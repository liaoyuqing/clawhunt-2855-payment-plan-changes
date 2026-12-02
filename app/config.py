"""Runtime settings.

Every secret and every connection string is read from the process environment.
A missing mandatory variable aborts start-up instead of falling back to a
default, so a half-configured deployment can never authenticate a request.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


class SettingsError(RuntimeError):
    """Raised when a mandatory environment variable is missing."""


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SettingsError("environment variable " + name + " is required")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    agent_token_secret: str
    token_ttl_seconds: int = 300
    statement_timeout_ms: int = 15000


def load_settings() -> Settings:
    ttl = os.environ.get("AGENT_TOKEN_TTL_SECONDS", "300").strip() or "300"
    timeout_ms = os.environ.get("DB_STATEMENT_TIMEOUT_MS", "15000").strip() or "15000"
    return Settings(
        database_url=_required("DATABASE_URL"),
        agent_token_secret=_required("AGENT_TOKEN_SECRET"),
        token_ttl_seconds=int(ttl),
        statement_timeout_ms=int(timeout_ms),
    )
