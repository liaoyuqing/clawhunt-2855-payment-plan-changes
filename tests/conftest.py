from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]
SECRET = os.environ.get("AGENT_TOKEN_SECRET", "test-secret-2855")
TEST_DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()


def _require_database() -> str:
    if not TEST_DATABASE_URL:
        pytest.skip("DATABASE_URL is not set; database tests are skipped")
    return TEST_DATABASE_URL


@pytest.fixture(scope="session")
def database_url() -> str:
    return _require_database()


@pytest.fixture(scope="session")
def migrated(database_url: str) -> None:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")


@pytest.fixture()
def db(database_url: str, migrated: None):
    engine = create_engine(database_url, future=True)
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE payment_plan, payment_installment, plan_change_logs, outbound_event "
                "RESTART IDENTITY CASCADE"
            )
        )
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session(db):
    factory = sessionmaker(bind=db, expire_on_commit=False, future=True)
    db = factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def client(db, database_url: str):
    settings = Settings(
        database_url=database_url,
        agent_token_secret=SECRET,
        statement_timeout_ms=5000,
        token_ttl_seconds=300,
    )
    application = create_app(settings)
    with TestClient(application) as test_client:
        yield test_client
    application.state.engine.dispose()
