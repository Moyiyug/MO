"""SQLite budget reservations. Unknown outcomes keep the reservation."""

from __future__ import annotations

import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select

INITIAL_MAX_LOGICAL_CALLS = 128
INITIAL_MAX_TRANSPORT_ATTEMPTS = 1024
INITIAL_MAX_WALL_SECONDS = 7 * 24 * 3600
SECTION_LOCAL_REPAIR = "section-local-repair"


def try_reserve(
    engine: Engine,
    *,
    operation_key: str,
    stage_key: str,
    attempt: int,
    maximum: int,
    state: str = "reserved",
    grant_id: str | None = None,
) -> bool:
    with engine.connect() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        columns = {
            info[1]
            for info in connection.exec_driver_sql(
                "PRAGMA table_info(report_call_reservations)"
            )
        }
        # An explicitly approved recovery grant is a new bounded execution.
        # Keep old usage in its grant; do not exhaust a renewal using all prior
        # operations' stage attempts. The transport gate still validates and
        # charges the durable grant across every operation before any send.
        grant_scope = " AND grant_id = ?" if grant_id is not None and "grant_id" in columns else ""
        count_params = (operation_key, grant_id) if grant_scope else (operation_key,)
        count = connection.exec_driver_sql(
            """
            SELECT COUNT(*) FROM report_call_reservations
            WHERE operation_key = ? AND state != 'not_sent'
              AND stage_key NOT LIKE 'logical:%'
            """ + grant_scope,
            count_params,
        ).scalar_one()
        if int(count) >= maximum:
            connection.exec_driver_sql("ROLLBACK")
            return False
        created_at = datetime.now(timezone.utc).isoformat()
        if "grant_id" in columns:
            connection.exec_driver_sql(
                """
                INSERT INTO report_call_reservations (
                    reservation_id, operation_key, stage_key, attempt, state,
                    created_at, grant_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    uuid4().hex,
                    operation_key,
                    stage_key,
                    attempt,
                    state,
                    created_at,
                    grant_id,
                ),
            )
        else:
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
                    created_at,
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
    grant_id: str | None = None,
    stage_key: str | None = None,
) -> bool:
    """Insert one transport row. A repeated attempt id does not add another charge."""
    ensure_budget_schema(engine)
    with engine.begin() as connection:
        _ensure_transport_ledger(connection)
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
                parent_call_id, request_state, issue_fingerprint, repair_strategy,
                created_at, grant_id, stage_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                grant_id,
                stage_key,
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
    grant_id: str | None = None,
) -> bool:
    try:
        with engine.connect() as connection:
            if grant_id:
                row = connection.exec_driver_sql(
                    """
                    SELECT 1 FROM report_transport_ledger
                    WHERE grant_id = ? AND issue_fingerprint = ? AND repair_strategy = ?
                        AND request_state != 'not_sent'
                    """,
                    (grant_id, issue_fingerprint, repair_strategy),
                ).first()
            else:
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
    grant_id: str | None = None,
) -> None:
    """Allow one local repair per budget grant. The same fingerprint does not pay twice.

    Scoped like ``section_repair_already_used``: inside an approved recovery
    grant the user explicitly paid for a new attempt, so the one local repair
    is available again under that grant. Without a grant scope the check
    stays operation-wide (unchanged behaviour).
    """
    from .report_stage_identity import repeated_issue_action

    if grant_id is None:
        scope = _repair_scope.get()
        if scope is not None and scope[1] == operation_key:
            grant_id = scope[2]
    seen = issue_already_repaired(
        engine,
        operation_key=operation_key,
        issue_fingerprint=issue_fingerprint,
        repair_strategy=repair_strategy,
        grant_id=grant_id,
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


_repair_scope: ContextVar[tuple[Engine, str, str | None] | None] = ContextVar(
    "mo_report_repair_scope", default=None
)
_bound_generation_grant: ContextVar[str | None] = ContextVar(
    "mo_bound_generation_grant", default=None
)


@contextmanager
def bind_generation_grant(grant_id: str | None):
    """Prefer this grant for nested report sends. None leaves the start intent in place."""
    if not grant_id:
        yield
        return
    token = _bound_generation_grant.set(grant_id)
    try:
        yield
    finally:
        _bound_generation_grant.reset(token)


def section_repair_already_used(section_key: str) -> bool:
    """The shared section repair is one ledger row, not one flag per failure kind."""
    scope = _repair_scope.get()
    if scope is None:
        return False
    engine, operation_key, grant_id = scope
    return issue_already_repaired(
        engine,
        operation_key=operation_key,
        issue_fingerprint=section_local_repair_fingerprint(section_key),
        repair_strategy=SECTION_LOCAL_REPAIR,
        grant_id=grant_id,
    )


@contextmanager
def operation_transport_scope(
    engine: Engine,
    operation_key: str,
    grant_id: str | None = None,
    *,
    require_grant: bool = False,
):
    """Count provider attempts. A grant guard runs before the observer records."""
    from ..adapters.model_gateway.gateway import (
        push_report_timeout_cap,
        push_transport_guard,
        push_transport_observer,
        reset_report_timeout_cap,
        reset_transport_guard,
        reset_transport_observer,
    )

    parents: dict[str, str | None] = {}
    open_ids: dict[str, str] = {}
    lock = threading.Lock()

    def guard(attempt: int) -> None:
        del attempt
        if not grant_id:
            if require_grant:
                raise ReportBudgetExceeded("report budget grant is missing")
            return
        logical = _logical_call_id.get()
        mark = _repair_mark.get()
        transport_id = f"{logical}:{uuid4().hex}"
        now = datetime.now(timezone.utc)
        reserve_transport(
            engine,
            grant_id,
            logical,
            transport_id,
            now,
            operation_key=operation_key,
            issue_fingerprint=None if mark is None else mark[0],
            repair_strategy=None if mark is None else mark[1],
            stage_key=logical,
        )
        from ..adapters.model_gateway.gateway import set_report_timeout_cap

        remaining = grant_remaining_seconds(engine, grant_id, now)
        if remaining is not None:
            set_report_timeout_cap(remaining)
        with lock:
            parents[logical] = transport_id
            open_ids[logical] = transport_id

    def observe(phase: str, attempt: int) -> None:
        del attempt
        logical = _logical_call_id.get()
        mark = _repair_mark.get()
        fingerprint = None if mark is None else mark[0]
        strategy = None if mark is None else mark[1]
        if phase == "start":
            if grant_id:
                return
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
                    grant_id=None,
                    stage_key=logical,
                )
                parents[logical] = transport_id
                open_ids[logical] = transport_id
            return
        with lock:
            transport_id = open_ids.get(logical)
        if not transport_id:
            return
        if grant_id:
            record_transport_outcome(engine, grant_id, transport_id, phase)
        else:
            update_transport_state(engine, operation_key, transport_id, phase)

    observer_token = push_transport_observer(observe)
    guard_token = push_transport_guard(guard if grant_id or require_grant else None)
    cap_token = push_report_timeout_cap(None)
    repair_token = _repair_scope.set((engine, operation_key, grant_id))
    try:
        yield
    finally:
        _repair_scope.reset(repair_token)
        reset_report_timeout_cap(cap_token)
        reset_transport_guard(guard_token)
        reset_transport_observer(observer_token)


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


class ReportBudgetExceeded(RuntimeError):
    """A pre-send refusal. The provider is not called and this is not an unknown charge."""

    code = "BUDGET_EXHAUSTED"
    failure_code = "BUDGET_EXHAUSTED"
    request_state = "not_sent"

    def __init__(self, message: str = "report budget exhausted") -> None:
        super().__init__(message)


def section_local_repair_fingerprint(section_key: str) -> str:
    """One fingerprint covers empty, length, schema, and anchor repair for a section."""
    from .report_stage_identity import issue_set_fingerprint

    return issue_set_fingerprint(
        research_fingerprint=str(section_key),
        draft_fingerprint=str(section_key),
        strategy=SECTION_LOCAL_REPAIR,
        issue_codes=("shared-local-repair",),
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_time(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _as_utc(value)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if " " in text and "T" not in text:
        text = text.replace(" ", "T", 1)
    parsed = datetime.fromisoformat(text)
    return _as_utc(parsed)


def ensure_budget_schema(engine: Engine) -> None:
    """Create the grant table and add ledger columns on engines that predate them."""
    if engine.dialect.name != "sqlite":
        return
    from ..storage.db import upgrade_sqlite_report_budget_columns

    upgrade_sqlite_report_budget_columns(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS report_budget_grants (
                id TEXT NOT NULL PRIMARY KEY,
                task_id TEXT NOT NULL,
                plan_version INTEGER NOT NULL,
                research_fingerprint TEXT NOT NULL,
                interrupt_id TEXT,
                source_request_id TEXT NOT NULL,
                mode TEXT NOT NULL,
                max_logical_calls INTEGER NOT NULL,
                max_transport_attempts INTEGER NOT NULL,
                max_wall_seconds INTEGER NOT NULL,
                activated_at DATETIME,
                deadline_at DATETIME,
                acknowledge_unknown BOOLEAN NOT NULL,
                status TEXT NOT NULL,
                CONSTRAINT uq_report_budget_grant_source UNIQUE (source_request_id)
            )
            """
        )
        _ensure_transport_ledger(connection)
        connection.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS report_call_reservations (
                reservation_id TEXT NOT NULL PRIMARY KEY,
                operation_key TEXT NOT NULL,
                stage_key TEXT NOT NULL,
                attempt INTEGER NOT NULL,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL,
                grant_id TEXT,
                CONSTRAINT uq_report_call_reservation UNIQUE (
                    operation_key, stage_key, attempt
                )
            )
            """
        )
        reservation_columns = {
            row[1]
            for row in connection.exec_driver_sql(
                "PRAGMA table_info(report_call_reservations)"
            )
        }
        if "grant_id" not in reservation_columns:
            connection.exec_driver_sql(
                "ALTER TABLE report_call_reservations ADD COLUMN grant_id TEXT"
            )


def _ensure_transport_ledger(connection) -> None:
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
            grant_id TEXT,
            stage_key TEXT,
            UNIQUE (operation_key, transport_attempt_id)
        )
        """
    )
    present = {
        row[1]
        for row in connection.exec_driver_sql("PRAGMA table_info(report_transport_ledger)")
    }
    for name, column_type in (("grant_id", "TEXT"), ("stage_key", "TEXT")):
        if name not in present:
            connection.exec_driver_sql(
                f"ALTER TABLE report_transport_ledger ADD COLUMN {name} {column_type}"
            )


def _grant_table():
    from ..storage.tables import ReportBudgetGrantTable

    return ReportBudgetGrantTable


def persist_grant_in_session(
    session: Session,
    *,
    task_id: str,
    plan_version: int,
    research_fingerprint: str,
    interrupt_id: str | None,
    source_request_id: str,
    mode: str,
    max_logical_calls: int,
    max_transport_attempts: int,
    max_wall_seconds: int,
    acknowledge_unknown: bool,
) -> str:
    """Return the grant for this approval. A changed fingerprint does not mint another."""
    table = _grant_table()
    existing = session.exec(
        select(table).where(table.source_request_id == source_request_id)
    ).first()
    if existing is not None:
        return existing.id
    row = table(
        id=uuid4().hex,
        task_id=task_id,
        plan_version=int(plan_version),
        research_fingerprint=research_fingerprint,
        interrupt_id=interrupt_id,
        source_request_id=source_request_id,
        mode=mode,
        max_logical_calls=int(max_logical_calls),
        max_transport_attempts=int(max_transport_attempts),
        max_wall_seconds=int(max_wall_seconds),
        activated_at=None,
        deadline_at=None,
        acknowledge_unknown=bool(acknowledge_unknown),
        status="approved",
    )
    session.add(row)
    session.flush()
    return row.id


def persist_grant(engine: Engine, **kwargs: object) -> str:
    ensure_budget_schema(engine)
    with Session(engine) as session:
        grant_id = persist_grant_in_session(session, **kwargs)  # type: ignore[arg-type]
        session.commit()
        return grant_id


def _activate_row(row, now: datetime) -> bool:
    now = _as_utc(now)
    if row.activated_at is not None and row.deadline_at is not None and row.status == "active":
        return False
    if row.activated_at is None:
        row.activated_at = now
        row.deadline_at = now + timedelta(seconds=int(row.max_wall_seconds))
    row.status = "active"
    return True


def activate_grant_in_session(session: Session, grant_id: str, now: datetime) -> bool:
    row = session.get(_grant_table(), grant_id)
    if row is None:
        raise ReportBudgetExceeded("report budget grant is missing")
    changed = _activate_row(row, now)
    if changed:
        session.add(row)
    return changed


def activate_grant(engine: Engine, grant_id: str, now: datetime) -> None:
    ensure_budget_schema(engine)
    with Session(engine) as session:
        activate_grant_in_session(session, grant_id, now)
        session.commit()


def activate_source_grant(
    session: Session,
    source_request_id: str,
    now: datetime | None = None,
) -> str | None:
    table = _grant_table()
    row = session.exec(
        select(table).where(table.source_request_id == source_request_id)
    ).first()
    if row is None:
        return None
    if _activate_row(row, now or datetime.now(timezone.utc)):
        session.add(row)
    return row.id


def grant_id_for_interrupt(session: Session, interrupt_id: str) -> str | None:
    table = _grant_table()
    rows = list(
        session.exec(select(table).where(table.interrupt_id == interrupt_id)).all()
    )
    if not rows:
        return None
    active = [row for row in rows if row.status == "active"]
    if active:
        return active[-1].id
    approved = [row for row in rows if row.status == "approved"]
    if approved:
        return approved[-1].id
    return rows[-1].id


def grant_remaining_seconds(engine: Engine, grant_id: str, now: datetime) -> float | None:
    """Remaining wall time from SQLite. Callers cap one provider timeout with it."""
    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT deadline_at FROM report_budget_grants WHERE id = ?",
                (grant_id,),
            ).first()
    except (OperationalError, sqlite3.OperationalError):
        return None
    if row is None:
        return None
    deadline = _parse_time(row[0])
    if deadline is None:
        return None
    return max(0.0, (deadline - _as_utc(now)).total_seconds())


def reservation_grant_id(
    engine: Engine,
    *,
    operation_key: str,
    stage_key: str,
    attempt: int,
) -> str | None:
    """Grant already stored on one reservation. Empty means it is not bound yet."""
    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                """
                SELECT grant_id FROM report_call_reservations
                WHERE operation_key = ? AND stage_key = ? AND attempt = ?
                """,
                (operation_key, stage_key, attempt),
            ).first()
    except (OperationalError, sqlite3.OperationalError):
        return None
    if row is None or row[0] in (None, ""):
        return None
    return str(row[0])


def _previous_start_grant_id(engine: Engine, task_id: str) -> str | None:
    """The start intent before the latest one. The latest grant is not reused."""
    try:
        with engine.connect() as connection:
            rows = connection.exec_driver_sql(
                """
                SELECT approved_budget_id
                FROM execution_start_intents
                WHERE task_id = ?
                  AND status IN ('claimed', 'requested')
                ORDER BY requested_at DESC, rowid DESC
                LIMIT 2
                """,
                (task_id,),
            ).all()
    except (OperationalError, sqlite3.OperationalError):
        return None
    if len(rows) < 2 or rows[1][0] in (None, ""):
        return None
    return str(rows[1][0])


def bind_historical_unknown_charges(
    engine: Engine,
    *,
    task_id: str,
    operation_key: str,
) -> str | None:
    """Attach unbound unknown charges to the previous grant. Do not release them."""
    previous = _previous_start_grant_id(engine, task_id)
    if not previous:
        return None
    ensure_budget_schema(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            UPDATE report_call_reservations
            SET grant_id = ?
            WHERE operation_key = ?
              AND state = 'unknown'
              AND (grant_id IS NULL OR grant_id = '')
            """,
            (previous, operation_key),
        )
        ledger = connection.exec_driver_sql(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'report_transport_ledger'"
        ).first()
        if ledger is not None:
            connection.exec_driver_sql(
                """
                UPDATE report_transport_ledger
                SET grant_id = ?
                WHERE operation_key = ?
                  AND request_state = 'unknown'
                  AND (grant_id IS NULL OR grant_id = '')
                """,
                (previous, operation_key),
            )
    return previous


def lookup_active_grant_id(engine: Engine, task_id: str) -> str | None:
    """Grant bound to this execution's latest start intent, not the newest active row.

    A regeneration bind wins until it exits. A missing table, a lookup error,
    or a latest intent with no grant returns None. Callers must not send then.
    """
    bound = _bound_generation_grant.get()
    if bound:
        return bound
    row = None
    for attempt in range(_GRANT_LOOKUP_ATTEMPTS):
        try:
            with engine.connect() as connection:
                row = connection.exec_driver_sql(
                    """
                    SELECT approved_budget_id
                    FROM execution_start_intents
                    WHERE task_id = ?
                      AND status IN ('claimed', 'requested')
                    ORDER BY requested_at DESC, rowid DESC
                    LIMIT 1
                    """,
                    (task_id,),
                ).first()
            break
        except (OperationalError, sqlite3.OperationalError) as exc:
            # A missing table stays None. "database is locked" is a concurrent writer
            # (another request committing): retry briefly instead of reporting a
            # missing grant, which callers surface as "report budget exhausted".
            if "locked" not in str(exc).lower() and "busy" not in str(exc).lower():
                return None
            logging.getLogger(__name__).warning(
                "REPORT_GRANT_LOOKUP_BUSY task=%s attempt=%d", task_id, attempt + 1
            )
            if attempt + 1 >= _GRANT_LOOKUP_ATTEMPTS:
                return None
            time.sleep(_GRANT_LOOKUP_BACKOFF_SECONDS * (attempt + 1))
    if row is None or row[0] is None:
        return None
    return str(row[0])


_GRANT_LOOKUP_ATTEMPTS = 4
_GRANT_LOOKUP_BACKOFF_SECONDS = 0.5


def _charged_logical_ids(connection, grant_id: str) -> set[str]:
    found: set[str] = set()
    transports = connection.exec_driver_sql(
        """
        SELECT logical_call_id FROM report_transport_ledger
        WHERE grant_id = ? AND request_state != 'not_sent'
        """,
        (grant_id,),
    ).all()
    found.update(str(row[0]) for row in transports if row[0] is not None)
    reservations = connection.exec_driver_sql(
        """
        SELECT stage_key FROM report_call_reservations
        WHERE grant_id = ? AND state != 'not_sent' AND stage_key LIKE 'logical:%'
        """,
        (grant_id,),
    ).all()
    for row in reservations:
        key = str(row[0])
        if key.startswith("logical:"):
            found.add(key[len("logical:") :])
    return found


def _charged_transport_count(connection, grant_id: str) -> int:
    value = connection.exec_driver_sql(
        """
        SELECT COUNT(*) FROM report_transport_ledger
        WHERE grant_id = ? AND request_state != 'not_sent'
        """,
        (grant_id,),
    ).scalar_one()
    return int(value)


def count_charged_transports(engine: Engine, grant_id: str) -> int:
    ensure_budget_schema(engine)
    with engine.connect() as connection:
        _ensure_transport_ledger(connection)
        return _charged_transport_count(connection, grant_id)


def count_charged_logical_calls(engine: Engine, grant_id: str) -> int:
    ensure_budget_schema(engine)
    with engine.connect() as connection:
        _ensure_transport_ledger(connection)
        return len(_charged_logical_ids(connection, grant_id))


def _load_grant(connection, grant_id: str):
    return connection.exec_driver_sql(
        """
        SELECT status, max_logical_calls, max_transport_attempts, deadline_at, activated_at
        FROM report_budget_grants
        WHERE id = ?
        """,
        (grant_id,),
    ).first()


def _insert_transport(
    connection,
    *,
    operation_key: str,
    logical_call_id: str,
    transport_id: str,
    request_state: str,
    issue_fingerprint: str | None,
    repair_strategy: str | None,
    grant_id: str,
    stage_key: str | None,
    created_at: str,
) -> str:
    ledger_id = uuid4().hex
    connection.exec_driver_sql(
        """
        INSERT INTO report_transport_ledger (
            ledger_id, operation_key, logical_call_id, transport_attempt_id,
            parent_call_id, request_state, issue_fingerprint, repair_strategy,
            created_at, grant_id, stage_key
        ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?)
        """,
        (
            ledger_id,
            operation_key,
            logical_call_id,
            transport_id,
            request_state,
            issue_fingerprint,
            repair_strategy,
            created_at,
            grant_id,
            stage_key,
        ),
    )
    return ledger_id


def _insert_logical_reservation(
    connection,
    *,
    operation_key: str,
    logical_call_id: str,
    state: str,
    grant_id: str,
    created_at: str,
) -> str:
    reservation_id = uuid4().hex
    stage_key = f"logical:{logical_call_id}"
    # Content attempt 1 can already own this logical row on an older grant.
    # A later grant appends its own row and does not rewrite that charge.
    taken = connection.exec_driver_sql(
        """
        SELECT COALESCE(MAX(attempt), 0) FROM report_call_reservations
        WHERE operation_key = ? AND stage_key = ?
        """,
        (operation_key, stage_key),
    ).scalar_one()
    connection.exec_driver_sql(
        """
        INSERT INTO report_call_reservations (
            reservation_id, operation_key, stage_key, attempt, state, created_at, grant_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            reservation_id,
            operation_key,
            stage_key,
            int(taken or 0) + 1,
            state,
            created_at,
            grant_id,
        ),
    )
    return reservation_id


def _existing_logical_reservation(connection, grant_id: str, logical_call_id: str):
    return connection.exec_driver_sql(
        """
        SELECT reservation_id, state FROM report_call_reservations
        WHERE grant_id = ? AND stage_key = ?
        ORDER BY rowid
        LIMIT 1
        """,
        (grant_id, f"logical:{logical_call_id}"),
    ).first()


def _refuse_transport(
    connection,
    *,
    operation_key: str,
    logical_call_id: str,
    transport_id: str | None,
    issue_fingerprint: str | None,
    repair_strategy: str | None,
    grant_id: str,
    stage_key: str | None,
    created_at: str,
) -> None:
    if transport_id is not None:
        existing = connection.exec_driver_sql(
            """
            SELECT 1 FROM report_transport_ledger
            WHERE operation_key = ? AND transport_attempt_id = ?
            """,
            (operation_key, transport_id),
        ).first()
        if existing is None:
            _insert_transport(
                connection,
                operation_key=operation_key,
                logical_call_id=logical_call_id,
                transport_id=transport_id,
                request_state="not_sent",
                issue_fingerprint=issue_fingerprint,
                repair_strategy=repair_strategy,
                grant_id=grant_id,
                stage_key=stage_key,
                created_at=created_at,
            )
    else:
        existing = _existing_logical_reservation(connection, grant_id, logical_call_id)
        if existing is None:
            _insert_logical_reservation(
                connection,
                operation_key=operation_key,
                logical_call_id=logical_call_id,
                state="not_sent",
                grant_id=grant_id,
                created_at=created_at,
            )


def _occupy(
    engine: Engine,
    grant_id: str,
    logical_call_id: str,
    now: datetime,
    *,
    operation_key: str,
    transport_id: str | None,
    issue_fingerprint: str | None = None,
    repair_strategy: str | None = None,
    stage_key: str | None = None,
) -> str:
    ensure_budget_schema(engine)
    now = _as_utc(now)
    created_at = now.isoformat()
    connection = engine.connect()
    refused = False
    reservation_id = ""
    try:
        connection.exec_driver_sql("PRAGMA busy_timeout = 5000")
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        _ensure_transport_ledger(connection)
        grant = _load_grant(connection, grant_id)
        if grant is None:
            connection.exec_driver_sql("ROLLBACK")
            raise ReportBudgetExceeded("report budget grant is missing")
        status = str(grant[0])
        max_logical = int(grant[1])
        max_transport = int(grant[2])
        deadline = _parse_time(grant[3])
        activated = grant[4]
        active = status == "active" and activated is not None and deadline is not None
        if not active or deadline is None or now >= deadline:
            _refuse_transport(
                connection,
                operation_key=operation_key,
                logical_call_id=logical_call_id,
                transport_id=transport_id,
                issue_fingerprint=issue_fingerprint,
                repair_strategy=repair_strategy,
                grant_id=grant_id,
                stage_key=stage_key,
                created_at=created_at,
            )
            connection.exec_driver_sql("COMMIT")
            refused = True
        else:
            if transport_id is not None:
                existing_transport = connection.exec_driver_sql(
                    """
                    SELECT ledger_id, request_state FROM report_transport_ledger
                    WHERE operation_key = ? AND transport_attempt_id = ?
                    """,
                    (operation_key, transport_id),
                ).first()
                if existing_transport is not None:
                    reservation_id = str(existing_transport[0])
                    refused = str(existing_transport[1]) == "not_sent"
                    connection.exec_driver_sql("COMMIT")
                else:
                    logical_ids = _charged_logical_ids(connection, grant_id)
                    needs_logical = logical_call_id not in logical_ids
                    transport_count = _charged_transport_count(connection, grant_id)
                    if (needs_logical and len(logical_ids) >= max_logical) or (
                        transport_count >= max_transport
                    ):
                        _refuse_transport(
                            connection,
                            operation_key=operation_key,
                            logical_call_id=logical_call_id,
                            transport_id=transport_id,
                            issue_fingerprint=issue_fingerprint,
                            repair_strategy=repair_strategy,
                            grant_id=grant_id,
                            stage_key=stage_key,
                            created_at=created_at,
                        )
                        connection.exec_driver_sql("COMMIT")
                        refused = True
                    else:
                        if needs_logical and _existing_logical_reservation(
                            connection, grant_id, logical_call_id
                        ) is None:
                            _insert_logical_reservation(
                                connection,
                                operation_key=operation_key,
                                logical_call_id=logical_call_id,
                                state="reserved",
                                grant_id=grant_id,
                                created_at=created_at,
                            )
                        reservation_id = _insert_transport(
                            connection,
                            operation_key=operation_key,
                            logical_call_id=logical_call_id,
                            transport_id=transport_id,
                            request_state="reserved",
                            issue_fingerprint=issue_fingerprint,
                            repair_strategy=repair_strategy,
                            grant_id=grant_id,
                            stage_key=stage_key,
                            created_at=created_at,
                        )
                        connection.exec_driver_sql("COMMIT")
            else:
                existing_logical = _existing_logical_reservation(
                    connection, grant_id, logical_call_id
                )
                if existing_logical is not None and str(existing_logical[1]) != "not_sent":
                    reservation_id = str(existing_logical[0])
                    connection.exec_driver_sql("COMMIT")
                else:
                    logical_ids = _charged_logical_ids(connection, grant_id)
                    if logical_call_id not in logical_ids and len(logical_ids) >= max_logical:
                        _refuse_transport(
                            connection,
                            operation_key=operation_key,
                            logical_call_id=logical_call_id,
                            transport_id=None,
                            issue_fingerprint=None,
                            repair_strategy=None,
                            grant_id=grant_id,
                            stage_key=None,
                            created_at=created_at,
                        )
                        connection.exec_driver_sql("COMMIT")
                        refused = True
                    else:
                        if existing_logical is None:
                            reservation_id = _insert_logical_reservation(
                                connection,
                                operation_key=operation_key,
                                logical_call_id=logical_call_id,
                                state="reserved",
                                grant_id=grant_id,
                                created_at=created_at,
                            )
                        else:
                            reservation_id = str(existing_logical[0])
                            connection.exec_driver_sql(
                                """
                                UPDATE report_call_reservations
                                SET state = 'reserved'
                                WHERE reservation_id = ?
                                """,
                                (reservation_id,),
                            )
                        connection.exec_driver_sql("COMMIT")
    except ReportBudgetExceeded:
        raise
    except Exception:
        try:
            connection.exec_driver_sql("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        connection.close()
    if refused:
        raise ReportBudgetExceeded("report budget exhausted")
    return reservation_id


def reserve_logical_call(
    engine: Engine,
    grant_id: str,
    logical_call_id: str,
    now: datetime,
    *,
    operation_key: str = "",
) -> str:
    return _occupy(
        engine,
        grant_id,
        logical_call_id,
        now,
        operation_key=operation_key,
        transport_id=None,
    )


def reserve_transport(
    engine: Engine,
    grant_id: str,
    logical_call_id: str,
    transport_id: str,
    now: datetime,
    *,
    operation_key: str = "",
    issue_fingerprint: str | None = None,
    repair_strategy: str | None = None,
    stage_key: str | None = None,
) -> str:
    """Occupy one transport before the provider send. Refusal is not_sent."""
    return _occupy(
        engine,
        grant_id,
        logical_call_id,
        now,
        operation_key=operation_key,
        transport_id=transport_id,
        issue_fingerprint=issue_fingerprint,
        repair_strategy=repair_strategy,
        stage_key=stage_key,
    )


def record_transport_outcome(
    engine: Engine,
    grant_id: str,
    transport_id: str,
    outcome: str,
    now: datetime | None = None,
) -> None:
    """Return a confirmed not_sent slot once. Unknown and recorded responses stay charged."""
    del now
    ensure_budget_schema(engine)
    connection = engine.connect()
    try:
        connection.exec_driver_sql("PRAGMA busy_timeout = 5000")
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        _ensure_transport_ledger(connection)
        row = connection.exec_driver_sql(
            """
            SELECT request_state, logical_call_id, operation_key
            FROM report_transport_ledger
            WHERE grant_id = ? AND transport_attempt_id = ?
            """,
            (grant_id, transport_id),
        ).first()
        if row is None:
            connection.exec_driver_sql("COMMIT")
            return
        current = str(row[0])
        logical_id = str(row[1])
        operation_key = str(row[2])
        if outcome == "not_sent":
            if current != "reserved":
                connection.exec_driver_sql("COMMIT")
                return
            connection.exec_driver_sql(
                """
                UPDATE report_transport_ledger
                SET request_state = 'not_sent'
                WHERE grant_id = ? AND transport_attempt_id = ?
                """,
                (grant_id, transport_id),
            )
        elif current == "not_sent":
            connection.exec_driver_sql("COMMIT")
            return
        else:
            connection.exec_driver_sql(
                """
                UPDATE report_transport_ledger
                SET request_state = ?
                WHERE grant_id = ? AND transport_attempt_id = ?
                """,
                (outcome, grant_id, transport_id),
            )
        still = connection.exec_driver_sql(
            """
            SELECT 1 FROM report_transport_ledger
            WHERE grant_id = ? AND logical_call_id = ? AND request_state != 'not_sent'
            """,
            (grant_id, logical_id),
        ).first()
        if still is None:
            connection.exec_driver_sql(
                """
                UPDATE report_call_reservations
                SET state = 'not_sent'
                WHERE grant_id = ? AND stage_key = ? AND state != 'not_sent'
                """,
                (grant_id, f"logical:{logical_id}"),
            )
        del operation_key
        connection.exec_driver_sql("COMMIT")
    except Exception:
        try:
            connection.exec_driver_sql("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        connection.close()
