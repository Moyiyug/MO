"""Alembic baseline: empty, legacy, refused startup, and the migrate CLI."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect
from sqlmodel import Session, SQLModel, create_engine

from mo_api.storage.db import init_db
from mo_api.storage.migrations import alembic_config, current_revision, head_revision
from mo_api.storage.migrate import main
from mo_api.storage.tables import TaskTable


def _engine(tmp_path, monkeypatch):
    database = tmp_path / "migrations.db"
    engine = create_engine(
        f"sqlite:///{database.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    return engine


def test_empty_database_matches_metadata(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    init_db()
    assert current_revision(engine) == head_revision(engine) == "0004_mechanism_explainers"
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}),
            SQLModel.metadata,
        )
    assert diff == []


def test_legacy_database_is_stamped_without_losing_rows(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(TaskTable(id="t1", goal="keep", status="DRAFT"))
        session.commit()
    init_db()
    assert current_revision(engine) == "0004_mechanism_explainers"
    with Session(engine) as session:
        row = session.get(TaskTable, "t1")
    assert row is not None
    assert row.goal == "keep"


def test_stale_revision_without_auto_upgrade_refuses_startup(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        )
        connection.exec_driver_sql(
            "INSERT INTO alembic_version (version_num) VALUES ('0000_fake')"
        )
    monkeypatch.setattr(
        "mo_api.storage.db.get_settings",
        lambda: SimpleNamespace(db_auto_upgrade=False),
    )
    with pytest.raises(RuntimeError, match="migrate upgrade"):
        init_db()


def test_cli_current_prints_head(tmp_path, monkeypatch, capsys):
    _engine(tmp_path, monkeypatch)
    init_db()
    assert main(["current"]) == 0
    assert "head=0004_mechanism_explainers" in capsys.readouterr().out


def _assert_matches_metadata(engine):
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}),
            SQLModel.metadata,
        )
    assert diff == []


def _seed_legacy(engine):
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(TaskTable(id="t1", goal="keep", status="DRAFT"))
        session.commit()


def test_cli_upgrade_adopts_legacy_database(tmp_path, monkeypatch, capsys):
    engine = _engine(tmp_path, monkeypatch)
    _seed_legacy(engine)
    assert main(["upgrade"]) == 0
    out = capsys.readouterr().out
    assert "stamped legacy database at 0001_baseline" in out
    assert "upgraded to 0004_mechanism_explainers" in out
    assert current_revision(engine) == head_revision(engine)
    with Session(engine) as session:
        assert session.get(TaskTable, "t1").goal == "keep"
    _assert_matches_metadata(engine)


def test_empty_version_table_with_business_tables_is_adopted(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    _seed_legacy(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"
        )
    monkeypatch.setattr(
        "mo_api.storage.db.get_settings",
        lambda: SimpleNamespace(db_auto_upgrade=False),
    )
    with pytest.raises(RuntimeError, match="migrate upgrade"):
        init_db()
    assert current_revision(engine) == "0001_baseline"
    with Session(engine) as session:
        assert session.get(TaskTable, "t1").goal == "keep"
    _assert_matches_metadata(engine)


def test_legacy_database_missing_old_columns_gets_them_added(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    _seed_legacy(engine)
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE repo_ingest_records DROP COLUMN budget")
    init_db()
    assert current_revision(engine) == "0004_mechanism_explainers"
    _assert_matches_metadata(engine)


def test_evidence_ledger_migration_round_trips(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "head")
    names = set(inspect(engine).get_table_names())
    assert {"report_ledger_claims", "report_ledger_links"} <= names
    _assert_matches_metadata(engine)
    command.downgrade(config, "0001_baseline")
    names = set(inspect(engine).get_table_names())
    assert "report_ledger_claims" not in names
    assert "report_ledger_links" not in names
    command.upgrade(config, "head")
    names = set(inspect(engine).get_table_names())
    assert {"report_ledger_claims", "report_ledger_links"} <= names
    _assert_matches_metadata(engine)


def test_publication_level_backfill_round_trips(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "0002_evidence_ledger")
    with engine.begin() as connection:
        for snapshot_id, status, reader_ready, version in (
            ("s-blocked", "blocked", 0, 1),
            ("s-ready", "draft", 1, 2),
            ("s-legacy", "draft", 0, 3),
        ):
            connection.exec_driver_sql(
                "INSERT INTO report_snapshots "
                "(id, task_id, version, schema_version, report_template, markdown, status, created_at, reader_ready) "
                "VALUES (?, 'task-1', ?, '1', 'method_selection', '', ?, '2026-10-11 00:00:00', ?)",
                (snapshot_id, version, status, reader_ready),
            )
    command.upgrade(config, "head")
    with engine.connect() as connection:
        rows = connection.exec_driver_sql(
            "SELECT id, publication_level, gap_summary FROM report_snapshots ORDER BY id"
        ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("s-blocked", "blocked", None),
        ("s-legacy", "legacy", None),
        ("s-ready", "reader_ready", None),
    ]
    command.downgrade(config, "0002_evidence_ledger")
    names = {column["name"] for column in inspect(engine).get_columns("report_snapshots")}
    assert "publication_level" not in names
    assert "gap_summary" not in names
