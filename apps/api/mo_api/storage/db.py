"""数据库引擎与会话管理。

MVP 使用 SQLite。engine 在首次访问时按配置创建（lru_cache 单例），
便于测试通过覆盖 get_session 依赖注入临时库。
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from ..config import get_settings

# 确保表模型在 create_all 之前被导入注册
from . import tables as _tables  # noqa: F401
from . import agent_tables as _agent_tables  # noqa: F401
from . import repo_ingest_tables as _repo_ingest_tables  # noqa: F401
from . import repro_memory_tables as _repro_memory_tables  # noqa: F401


def _ensure_sqlite_dir(database_url: str) -> None:
    """对 sqlite 文件库，确保其所在目录存在。"""
    prefix = "sqlite:///"
    if database_url.startswith(prefix):
        path = database_url[len(prefix):]
        if path and path != ":memory:":
            directory = os.path.dirname(path)
            if directory:
                os.makedirs(directory, exist_ok=True)


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    database_url = settings.database_url
    _ensure_sqlite_dir(database_url)
    connect_args = (
        # timeout: wait for a concurrent writer instead of failing with "database is locked"
        # (a long report generation and a new chat message can overlap).
        {"check_same_thread": False, "timeout": 30}
        if database_url.startswith("sqlite")
        else {}
    )
    engine = create_engine(database_url, connect_args=connect_args)
    if database_url.startswith("sqlite") and ":memory:" not in database_url:
        enable_sqlite_wal(engine)
    return engine


def enable_sqlite_wal(engine: Engine) -> None:
    """Use WAL so a reader never blocks a writer.

    In the default rollback journal an open read transaction (a session that read a row
    and then awaits minutes of LLM work, e.g. a report regeneration or a learning plan)
    keeps a SHARED lock, and every commit elsewhere waits 30 s and fails with
    "database is locked". Real run: a chat turn and a paper scout failed that way while a
    section regeneration ran. WAL lets readers and the single writer proceed together.
    """
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def _wal(dbapi_connection, _record) -> None:  # pragma: no cover - exercised via engine
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            # Explicit (pysqlite's timeout already sets it; keep it for other drivers/tools).
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()


from .legacy_sqlite_patches import (  # noqa: F401  re-exported for tests
    upgrade_sqlite_report_snapshot_columns,
    upgrade_sqlite_report_generation_stage_route,
    upgrade_sqlite_repo_ingest_budget_column,
    upgrade_sqlite_report_operation_contract,
    upgrade_sqlite_stage_validation_status,
    upgrade_sqlite_failure_data_columns,
    upgrade_sqlite_report_budget_columns,
    upgrade_sqlite_stage_attempt_identity,
)

def _legacy_upgrade(engine: Engine) -> None:
    """旧库（Alembic 之前）：补齐缺失的表；列级补丁由迁移 0016 统一执行（冻结在
    legacy_sqlite_patches.py）。"""
    SQLModel.metadata.create_all(engine)


def adopt_legacy_database(engine: Engine) -> bool:
    """Business tables but no recorded revision (no or empty alembic_version): upgrade in place, stamp.

    Covers databases created before Alembic and half-stamped ones (version table created, row missing).
    Returns True when the database was adopted.
    """
    from sqlalchemy import inspect

    from .migrations import current_revision, stamp_baseline

    business = set(inspect(engine).get_table_names()) - {"alembic_version"}
    if not business or current_revision(engine) is not None:
        return False
    _legacy_upgrade(engine)   # 旧库：沿用就地升级，带到基线
    stamp_baseline(engine)
    return True


def init_db() -> None:
    """Bring the database to the Alembic head. Legacy databases are upgraded in place, then stamped."""
    from .migrations import current_revision, head_revision, upgrade_to_head

    engine = get_engine()
    adopt_legacy_database(engine)
    current = current_revision(engine)
    head = head_revision(engine)
    if current == head:
        return
    if current is None or get_settings().db_auto_upgrade:
        upgrade_to_head(engine)   # 新库（current 为空）总是迁移建表
        return
    raise RuntimeError(
        f"database schema is at {current}, expected {head}; "
        "run: python -m mo_api.storage.migrate upgrade"
    )


def sqlite_db_path(engine: Engine) -> str | None:
    """File path of a file-backed SQLite engine, else None (memory DB / other dialects)."""
    if engine.dialect.name != "sqlite":
        return None
    path = engine.url.database
    return path if path and path != ":memory:" else None


def backup_sqlite(engine: Engine, backup_dir: str, *, keep: int = 7, now=None) -> str | None:
    """Daily consistent snapshot with ``VACUUM INTO`` (works under WAL, readers not blocked).

    One file per UTC day (``mo-YYYYMMDD.db``); an existing file for today means done. Only
    the newest ``keep`` snapshots are retained. Returns the snapshot path or None.
    """
    from datetime import datetime, timezone

    if sqlite_db_path(engine) is None:
        return None
    os.makedirs(backup_dir, exist_ok=True)
    day = (now or datetime.now(timezone.utc)).strftime("%Y%m%d")
    target = os.path.join(backup_dir, f"mo-{day}.db")
    if not os.path.exists(target):
        tmp = target + ".tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        with engine.connect() as connection:
            connection.exec_driver_sql("VACUUM INTO ?", (tmp,))
        os.replace(tmp, target)
    snaps = sorted(f for f in os.listdir(backup_dir) if f.startswith("mo-") and f.endswith(".db"))
    for old in snaps[:-keep] if keep > 0 else []:
        os.remove(os.path.join(backup_dir, old))
    return target


_AWAIT_SESSIONS: ContextVar[tuple[Session, ...]] = ContextVar("mo_await_sessions", default=())
_log = logging.getLogger(__name__)


@contextmanager
def release_during_model_calls(session: Session) -> Iterator[Session]:
    """Mark ``session`` so every model call inside this context first ends its open
    *read-only* transaction (#10): a long report generation must not pin a SQLite snapshot /
    connection while it awaits the provider for minutes. A pending write is never committed
    behind the caller's back; it is left in place and logged."""
    token = _AWAIT_SESSIONS.set((*_AWAIT_SESSIONS.get(), session))
    try:
        yield session
    finally:
        _AWAIT_SESSIONS.reset(token)


def _holds_write(session: Session) -> bool:
    if session.new or session.dirty or session.deleted:
        return True
    try:
        dbapi = session.connection().connection.dbapi_connection
    except Exception:  # noqa: BLE001
        return True
    # pysqlite opens a transaction only for DML: True here means rows were flushed, uncommitted.
    return bool(getattr(dbapi, "in_transaction", True))


def release_sessions_for_await() -> int:
    """End the read transaction of every marked session; returns how many were released."""
    released = 0
    for session in _AWAIT_SESSIONS.get():
        if not session.in_transaction():
            continue
        if _holds_write(session):
            _log.warning("model call awaited with an uncommitted DB write; transaction kept open")
            continue
        session.commit()  # nothing to write: just closes the snapshot and returns the connection
        released += 1
    return released


def get_session() -> Iterator[Session]:
    """FastAPI 依赖：每请求一个会话。"""
    with Session(get_engine()) as session:
        yield session
