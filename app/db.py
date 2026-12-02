"""Engine and session factory helpers."""

from __future__ import annotations

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker


def build_engine(database_url: str, statement_timeout_ms: int = 5000) -> Engine:
    engine = create_engine(database_url, pool_pre_ping=True, future=True)
    timeout = int(statement_timeout_ms)

    @event.listens_for(engine, "connect")
    def _set_statement_timeout(dbapi_connection, _record) -> None:
        # statement_timeout is a server setting; it is not a bind parameter.
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET statement_timeout = " + str(timeout))

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)
