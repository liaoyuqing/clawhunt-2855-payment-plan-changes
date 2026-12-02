"""Configuration is read from the environment only."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    agent_token_secret: str
    statement_timeout_ms: int = 5000
    token_ttl_seconds: int = 300


def load_settings() -> Settings:
    database_url = os.environ.get("DATABASE_URL", "").strip()
    secret = os.environ.get("AGENT_TOKEN_SECRET", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL must be set in the environment")
    if not secret:
        raise RuntimeError("AGENT_TOKEN_SECRET must be set in the environment")
    timeout = int(os.environ.get("STATEMENT_TIMEOUT_MS", "5000"))
    ttl = int(os.environ.get("AGENT_TOKEN_TTL_SECONDS", "300"))
    return Settings(
        database_url=database_url,
        agent_token_secret=secret,
        statement_timeout_ms=timeout,
        token_ttl_seconds=ttl,
    )
