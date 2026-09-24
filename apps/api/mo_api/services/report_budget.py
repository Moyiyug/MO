"""SQLite budget reservations. Unknown outcomes keep the reservation."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.engine import Engine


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
