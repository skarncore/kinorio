from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings
from .db_stats import db_stats

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _make_engine(url: str) -> Engine:
    if url.startswith("postgres"):
        # Postgres: несколько воркеров uvicorn и отдельный worker пишут
        # параллельно. lock_timeout не даёт запросу ждать чужую блокировку
        # минутами (в SQLite это был busy_timeout=15s), statement_timeout
        # ограничивает совсем тяжёлые запросы.
        engine = create_engine(
            url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            connect_args={
                "options": "-c lock_timeout=5000 -c statement_timeout=120000",
                "application_name": "cinepick",
            },
            future=True,
        )
    else:
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        if url.startswith("sqlite:///"):
            db_path = Path(url.removeprefix("sqlite:///"))
            db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(url, connect_args=connect_args, future=True)

    # диагностика: медленные запросы и «database is locked»
    @event.listens_for(engine, "before_cursor_execute")
    def _query_started(conn, cursor, statement, parameters, context, executemany):
        context._query_started_at = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def _query_finished(conn, cursor, statement, parameters, context, executemany):
        started = getattr(context, "_query_started_at", None)
        if started is None:
            return
        elapsed_ms = (time.perf_counter() - started) * 1000
        if db_stats.record(elapsed_ms, statement):
            log.warning(
                "slow db query %.0f ms: %s",
                elapsed_ms,
                " ".join(statement.split())[:200],
            )

    @event.listens_for(engine, "handle_error")
    def _query_failed(context):  # pragma: no cover - зависит от СУБД
        message = str(getattr(context, "original_exception", "")).lower()
        if (
            "database is locked" in message
            or "lock timeout" in message
            or "lock wait timeout" in message
            or "deadlock detected" in message
        ):
            db_stats.record_locked(getattr(context, "statement", None))
            log.error("database is locked: %s", message[:200])

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - trivial
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            cursor.close()
    return engine


engine = _make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


BASELINE_REVISION = "0001"


def _alembic_config(url: str):
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def run_migrations(url: str | None = None) -> None:
    """Применяет миграции Alembic.

    Существующая БД без таблицы версий (всё, что до 15.11) сначала
    помечается baseline-ревизией, затем применяются остальные.
    """
    from alembic import command
    from sqlalchemy import create_engine, inspect

    target = url or get_settings().database_url
    probe = create_engine(target)
    try:
        with probe.connect() as connection:
            inspector = inspect(connection)
            has_titles = inspector.has_table("titles")
            versioned = inspector.has_table("alembic_version")
    finally:
        probe.dispose()

    cfg = _alembic_config(target)
    if has_titles and not versioned:
        command.stamp(cfg, BASELINE_REVISION)
    command.upgrade(cfg, "head")


def init_db() -> None:
    from . import models  # noqa: F401  (register mappings)

    run_migrations()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def session_scope() -> Session:
    """Explicit session for workers/services that are not request-scoped."""
    return SessionLocal()
