"""ASGI entry point.

Run with: uvicorn app.main:create_app --factory
Both DATABASE_URL and AGENT_TOKEN_SECRET must be present, otherwise the process
refuses to start (see app.config.load_settings).
"""

from __future__ import annotations

from fastapi import FastAPI

from app import __version__
from app.api.finance import router as finance_router
from app.config import Settings, load_settings
from app.db import build_engine, build_session_factory


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or load_settings()
    application = FastAPI(
        title="Member space platform - payment plan versioning",
        version=__version__,
        description=(
            "Revision, early termination and void of payment plans with an "
            "append-only change log and a transactional outbox."
        ),
    )
    engine = build_engine(resolved.database_url, resolved.statement_timeout_ms)
    application.state.settings = resolved
    application.state.engine = engine
    application.state.session_factory = build_session_factory(engine)
    application.include_router(finance_router)

    @application.get("/healthz", tags=["ops"])
    def healthz() -> dict:
        return {"status": "ok", "version": __version__}

    return application
