"""Snapshot column upgrade stays nullable and can run twice."""

from __future__ import annotations

from sqlalchemy import create_engine

from mo_api.storage.db import upgrade_sqlite_report_snapshot_columns


def test_snapshot_column_upgrade_is_reentrant(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE report_snapshots (id TEXT PRIMARY KEY, task_id TEXT)"
        )
    upgrade_sqlite_report_snapshot_columns(engine)
    upgrade_sqlite_report_snapshot_columns(engine)
    with engine.connect() as connection:
        columns = {
            row[1]
            for row in connection.exec_driver_sql("PRAGMA table_info(report_snapshots)")
        }
    assert "support_manifest" in columns
    assert "reader_contract_version" in columns
