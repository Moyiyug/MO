"""SQLite budget reservations. Unknown outcomes keep the reservation."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError


def try_reserve(
    engine: Engine,
    *,
    operation_key: str,
    stage_key: str,
    attempt: int,
    maximum: int,
    state: str = "reserved",
) -> bool:
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        count = connection.exec_driver_sql(
            "SELECT COUNT(*) FROM report_call_reservations WHERE operation_key = ?",
            (operation_key,),
        ).scalar_one()
        if int(count) >= maximum:
            connection.exec_driver_sql("ROLLBACK")
            return False
        connection.exec_driver_sql(
            """
            INSERT INTO report_call_reservations (
                reservation_id, operation_key, stage_key, attempt, state, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                uuid4().hex,
                operation_key,
                stage_key,
                attempt,
                state,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        connection.exec_driver_sql("COMMIT")
        return True


def lookup_reservation_state(
    engine: Engine,
    *,
    operation_key: str,
    stage_key: str,
    attempt: int,
) -> str | None:
    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            """
            SELECT state FROM report_call_reservations
            WHERE operation_key = ? AND stage_key = ? AND attempt = ?
            """,
            (operation_key, stage_key, attempt),
        ).first()
    return None if row is None else str(row[0])


def record_reservation_state(
    engine: Engine,
    *,
    operation_key: str,
    stage_key: str,
    attempt: int,
    state: str,
) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            UPDATE report_call_reservations
            SET state = ?
            WHERE operation_key = ? AND stage_key = ? AND attempt = ?
            """,
            (state, operation_key, stage_key, attempt),
        )


def record_transport_attempt(
    engine: Engine,
    *,
    operation_key: str,
    logical_call_id: str,
    transport_attempt_id: str,
    parent_call_id: str | None,
    request_state: str,
    issue_fingerprint: str | None = None,
    repair_strategy: str | None = None,
) -> bool:
    """Insert one transport row. A repeated attempt id does not add another charge."""
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS report_transport_ledger (
                ledger_id TEXT NOT NULL PRIMARY KEY,
                operation_key TEXT NOT NULL,
                logical_call_id TEXT NOT NULL,
                transport_attempt_id TEXT NOT NULL,
                parent_call_id TEXT,
                request_state TEXT NOT NULL,
                issue_fingerprint TEXT,
                repair_strategy TEXT,
                created_at TEXT NOT NULL,
                UNIQUE (operation_key, transport_attempt_id)
            )
            """
        )
        existing = connection.exec_driver_sql(
            """
            SELECT 1 FROM report_transport_ledger
            WHERE operation_key = ? AND transport_attempt_id = ?
            """,
            (operation_key, transport_attempt_id),
        ).first()
        if existing is not None:
            return False
        connection.exec_driver_sql(
            """
            INSERT INTO report_transport_ledger (
                ledger_id, operation_key, logical_call_id, transport_attempt_id,
                parent_call_id, request_state, issue_fingerprint, repair_strategy, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uuid4().hex,
                operation_key,
                logical_call_id,
                transport_attempt_id,
                parent_call_id,
                request_state,
                issue_fingerprint,
                repair_strategy,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    return True


def list_transport_attempts(
    engine: Engine,
    *,
    operation_key: str,
    logical_call_id: str,
) -> list[dict[str, object]]:
    """Return one logical call's ledger in write order. Missing table is an empty ledger."""
    try:
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                """
                SELECT transport_attempt_id, request_state
                FROM report_transport_ledger
                WHERE operation_key = ? AND logical_call_id = ?
                ORDER BY rowid
                """,
                (operation_key, logical_call_id),
            ).all()
    except (OperationalError, sqlite3.OperationalError):
        return []
    return [
        {
            "transport_attempt_id": str(row[0]),
            "request_state": str(row[1]),
        }
        for row in rows
    ]


def count_transports(engine: Engine, operation_key: str) -> int:
    try:
        with engine.connect() as connection:
            value = connection.exec_driver_sql(
                "SELECT COUNT(*) FROM report_transport_ledger WHERE operation_key = ?",
                (operation_key,),
            ).scalar_one()
    except (OperationalError, sqlite3.OperationalError):
        return 0
    return int(value)


def issue_already_repaired(
    engine: Engine,
    *,
    operation_key: str,
    issue_fingerprint: str,
    repair_strategy: str,
) -> bool:
    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                """
                SELECT 1 FROM report_transport_ledger
                WHERE operation_key = ? AND issue_fingerprint = ? AND repair_strategy = ?
                """,
                (operation_key, issue_fingerprint, repair_strategy),
            ).first()
    except (OperationalError, sqlite3.OperationalError):
        return False
    return row is not None


def update_transport_state(
    engine: Engine,
    operation_key: str,
    transport_attempt_id: str,
    request_state: str,
) -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            UPDATE report_transport_ledger
            SET request_state = ?
            WHERE operation_key = ? AND transport_attempt_id = ?
            """,
            (request_state, operation_key, transport_attempt_id),
        )


class RepeatedIssueBlocked(RuntimeError):
    """The same issue set and repair strategy already used its one local repair."""


def assert_issue_repair_allowed(
    engine: Engine,
    *,
    operation_key: str,
    issue_fingerprint: str,
    repair_strategy: str,
) -> None:
    """Allow one local repair. The same fingerprint does not pay again."""
    from .report_stage_identity import repeated_issue_action

    seen = issue_already_repaired(
        engine,
        operation_key=operation_key,
        issue_fingerprint=issue_fingerprint,
        repair_strategy=repair_strategy,
    )
    if repeated_issue_action(already_seen=seen) == "operator_review":
        raise RepeatedIssueBlocked("same issue set requires operator review")


_logical_call_id: ContextVar[str] = ContextVar("mo_logical_call_id", default="logical")
_repair_mark: ContextVar[tuple[str, str] | None] = ContextVar(
    "mo_repair_mark", default=None
)


@contextmanager
def logical_call(logical_call_id: str):
    token = _logical_call_id.set(logical_call_id)
    try:
        yield
    finally:
        _logical_call_id.reset(token)


@contextmanager
def repair_mark(issue_fingerprint: str, repair_strategy: str):
    token = _repair_mark.set((issue_fingerprint, repair_strategy))
    try:
        yield
    finally:
        _repair_mark.reset(token)


@contextmanager
def operation_transport_scope(engine: Engine, operation_key: str):
    """Count provider attempts on this operation, including gateway retries."""
    from ..adapters.model_gateway.gateway import (
        push_transport_observer,
        reset_transport_observer,
    )

    parents: dict[str, str | None] = {}
    open_ids: dict[str, str] = {}
    lock = threading.Lock()

    def observe(phase: str, attempt: int) -> None:
        del attempt
        logical = _logical_call_id.get()
        mark = _repair_mark.get()
        fingerprint = None if mark is None else mark[0]
        strategy = None if mark is None else mark[1]
        if phase == "start":
            with lock:
                parent = parents.get(logical)
                transport_id = f"{logical}:{uuid4().hex}"
                record_transport_attempt(
                    engine,
                    operation_key=operation_key,
                    logical_call_id=logical,
                    transport_attempt_id=transport_id,
                    parent_call_id=parent,
                    request_state="reserved",
                    issue_fingerprint=fingerprint,
                    repair_strategy=strategy,
                )
                parents[logical] = transport_id
                open_ids[logical] = transport_id
            return
        with lock:
            transport_id = open_ids.get(logical)
        if transport_id:
            update_transport_state(engine, operation_key, transport_id, phase)

    token = push_transport_observer(observe)
    try:
        yield
    finally:
        reset_transport_observer(token)


def reserve_concurrently(
    engine: Engine,
    *,
    operation_key: str,
    requests: int,
    remaining: int,
) -> list[bool]:
    from concurrent.futures import ThreadPoolExecutor

    def one(index: int) -> bool:
        return try_reserve(
            engine,
            operation_key=operation_key,
            stage_key=f"stage-{index}",
            attempt=1,
            maximum=remaining,
        )

    with ThreadPoolExecutor(max_workers=requests) as pool:
        return list(pool.map(one, range(requests)))
