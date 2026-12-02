"""Fixtures for the database-backed subset.

These tests run against a real PostgreSQL 16 database. DATABASE_URL must be
exported before pytest starts; without it the subset fails loudly instead of
silently skipping.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from tests.db.support import SECRET

REPO_ROOT = Path(__file__).resolve().parents[2]

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL must point at a PostgreSQL 16 database to run tests/db")

os.environ.setdefault("AGENT_TOKEN_SECRET", SECRET)


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(DATABASE_URL, pool_pre_ping=True, future=True)
    with eng.connect() as connection:
        assert connection.execute(text("select 1")).scalar_one() == 1
    yield eng
    eng.dispose()


@pytest.fixture(scope="session", autouse=True)
def applied_migrations(engine):
    environment = dict(os.environ)
    environment["DATABASE_URL"] = DATABASE_URL
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError("alembic upgrade head failed: " + completed.stderr)
    yield completed.stdout


@pytest.fixture()
def clean_tables(engine, applied_migrations):
    with engine.begin() as connection:
        connection.execute(
            text(
                "truncate table payment_installment, plan_change_logs, outbound_event, "
                "payment_plan restart identity cascade"
            )
        )
    yield


@pytest.fixture()
def db(engine, clean_tables):
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    session = factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture()
def client(engine, clean_tables) -> TestClient:
    from app.config import Settings
    from app.main import create_app

    settings = Settings(
        database_url=DATABASE_URL,
        agent_token_secret=SECRET,
        token_ttl_seconds=300,
    )
    application = create_app(settings)
    with TestClient(application) as test_client:
        yield test_client
    application.state.engine.dispose()
