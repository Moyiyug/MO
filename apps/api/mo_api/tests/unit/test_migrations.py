"""Alembic baseline: empty, legacy, refused startup, and the migrate CLI."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlmodel import Session, SQLModel, create_engine

from mo_api.storage.db import init_db
from mo_api.storage.migrations import current_revision, head_revision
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
    assert current_revision(engine) == head_revision(engine) == "0001_baseline"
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
    assert current_revision(engine) == "0001_baseline"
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
    assert "head=0001_baseline" in capsys.readouterr().out
