"""The app engine runs SQLite in WAL so long readers never block writers."""

from __future__ import annotations

import sqlite3
import threading

from sqlmodel import create_engine

from mo_api.storage.db import enable_sqlite_wal


def test_open_read_transaction_does_not_block_a_writer(tmp_path) -> None:
    path = tmp_path / "mo.db"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 1})
    enable_sqlite_wal(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE t (v INTEGER)")
        connection.exec_driver_sql("INSERT INTO t VALUES (1)")
    assert sqlite3.connect(path).execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    reader = engine.connect()
    reader.exec_driver_sql("BEGIN")
    reader.exec_driver_sql("SELECT * FROM t").fetchall()  # SHARED lock held, like a session awaiting an LLM
    errors: list[Exception] = []

    def write() -> None:
        try:
            with engine.begin() as connection:
                connection.exec_driver_sql("INSERT INTO t VALUES (2)")
        except Exception as exc:  # pragma: no cover - the failure we guard against
            errors.append(exc)

    thread = threading.Thread(target=write)
    thread.start()
    thread.join(5)
    reader.exec_driver_sql("ROLLBACK")
    reader.close()
    assert not errors
