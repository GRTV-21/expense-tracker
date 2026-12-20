"""SQLite database setup.

The database file lives in .local/ (git-ignored). Tests use an in-memory database
through `configure_engine("sqlite://")`.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime

from sqlalchemy import DateTime, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import TypeDecorator
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import LIMA_TZ, get_settings


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetimes on SQLite: stored as UTC, read back in Lima time.

    SQLite has no timezone support, so a naive value would silently lose its offset.
    Passing a naive datetime is a bug and raises.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime; use a timezone-aware value")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC).astimezone(LIMA_TZ)


def utcnow() -> datetime:
    return datetime.now(UTC)


_engine: Engine | None = None


def configure_engine(url: str | None = None) -> Engine:
    """Create the engine. Default: .local/expense_tracker.db (or DATABASE_URL)."""
    global _engine
    url = url or os.getenv("DATABASE_URL") or None
    if url is None:
        settings = get_settings()
        settings.local_dir.mkdir(exist_ok=True)
        url = f"sqlite:///{settings.local_dir / 'expense_tracker.db'}"
    kwargs: dict = {"connect_args": {"check_same_thread": False}}
    if url in ("sqlite://", "sqlite:///:memory:"):
        kwargs["poolclass"] = StaticPool  # one shared in-memory DB across threads
    _engine = create_engine(url, **kwargs)
    event.listen(_engine, "connect", _enable_foreign_keys)
    return _engine


def _enable_foreign_keys(dbapi_conn, _record) -> None:
    dbapi_conn.execute("PRAGMA foreign_keys=ON")


def get_engine() -> Engine:
    return _engine or configure_engine()


def init_db() -> None:
    """Create tables and the default user and categories (safe to run every start)."""
    from app import models  # noqa: F401  (registers the tables)

    engine = get_engine()
    SQLModel.metadata.create_all(engine)
    _add_missing_columns(engine)
    scope_dedupe_keys(engine)
    with Session(engine) as session:
        models.seed_defaults(session, owner_names=get_settings().own_account_names)


def _add_missing_columns(engine: Engine) -> None:
    """Tiny migration: add new nullable columns (and their indexes) to existing tables.

    `create_all` only creates missing tables. New columns must be nullable.
    """
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            existing = {c["name"] for c in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing:
                    continue
                if not column.nullable:
                    raise RuntimeError(f"can't add NOT NULL column {table.name}.{column.name} automatically")
                ddl = column.type.compile(dialect=engine.dialect)
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl}'))
            for index in table.indexes:
                index.create(conn, checkfirst=True)


DEDUPE_USER_PREFIX = "user:"  # Transaction.dedupe_key starts with "user:<id>|"


def scope_dedupe_keys(engine: Engine) -> int:
    """Give every duplicate key its owner (safe to run every start).

    Keys used to be global, so when two people shared a card the second one's copy of
    the alert was dropped as a duplicate. Keys now start with "user:<id>|"; this moves
    keys saved before that change to the new form. Returns how many it changed.
    """
    with engine.begin() as conn:
        result = conn.execute(text(
            'UPDATE "transaction" SET dedupe_key = :prefix || user_id || \'|\' || dedupe_key '
            "WHERE dedupe_key IS NOT NULL AND dedupe_key NOT LIKE :prefix || '%'"
        ), {"prefix": DEDUPE_USER_PREFIX})
        return result.rowcount or 0


def get_session() -> Iterator[Session]:
    """FastAPI dependency."""
    with Session(get_engine()) as session:
        yield session


__all__ = ["Session", "select", "UTCDateTime", "utcnow", "configure_engine", "get_engine", "init_db", "get_session"]
