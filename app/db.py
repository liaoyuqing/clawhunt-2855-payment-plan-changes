"""Engine and session plumbing."""

from __future__ import annotations

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def build_engine(database_url: str, statement_timeout_ms: int = 15000) -> Engine:
    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_timeout(dbapi_connection, _record):  # pragma: no cover - driver hook
        # SET does not accept a bind parameter, so the value is rendered as an
        # integer that was already validated by the settings loader.
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = " + str(int(statement_timeout_ms)))
        dbapi_connection.commit()

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def ping(engine: Engine) -> str:
    with engine.connect() as connection:
        return str(connection.execute(text("select version()")).scalar_one())
