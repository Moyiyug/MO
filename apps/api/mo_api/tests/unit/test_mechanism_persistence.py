"""Mechanism explainer table, migration 0004, and repository."""

from __future__ import annotations

from datetime import datetime, timezone

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlmodel import Session, SQLModel

from mo_api.models.mechanism import RepoMechanism
from mo_api.storage.db import init_db
from mo_api.storage.mechanism_repository import MechanismRepository
from mo_api.storage.migrations import alembic_config, current_revision


def _engine(tmp_path, monkeypatch):
    database = tmp_path / "migrations.db"
    engine = create_engine(
        f"sqlite:///{database.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    return engine


def _assert_matches_metadata(engine):
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}),
            SQLModel.metadata,
        )
    assert diff == []


def _repo(name: str, source_uri: str) -> RepoMechanism:
    return RepoMechanism(
        source_uri=source_uri,
        repo_name=name,
        snapshot_ref="snap",
        status="ok",
    )


def test_migration_0004_upgrade_downgrade(tmp_path, monkeypatch):
    engine = _engine(tmp_path, monkeypatch)
    config = alembic_config(engine)
    command.upgrade(config, "head")
    assert current_revision(engine) == "0004_mechanism_explainers"
    assert "mechanism_explainers" in set(inspect(engine).get_table_names())
    _assert_matches_metadata(engine)
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0003_publication_level"
    assert "mechanism_explainers" not in set(inspect(engine).get_table_names())
    command.upgrade(config, "head")
    assert current_revision(engine) == "0004_mechanism_explainers"
    assert "mechanism_explainers" in set(inspect(engine).get_table_names())
    _assert_matches_metadata(engine)
    init_db()
    assert current_revision(engine) == "0004_mechanism_explainers"


def test_repository_save_idempotent_and_latest(engine, monkeypatch):
    clock = iter(
        [
            datetime(2026, 10, 13, 1, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 13, 2, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 13, 3, 0, tzinfo=timezone.utc),
        ]
    )
    monkeypatch.setattr(
        "mo_api.storage.mechanism_repository._utcnow",
        lambda: next(clock),
    )
    with Session(engine) as session:
        repository = MechanismRepository(session)
        first = _repo("one", "https://example.com/a")
        changed = _repo("changed", "https://example.com/a")
        other = _repo("bee", "https://example.com/b")
        saved = repository.save("task", 1, first, "fp")
        again = repository.save("task", 1, changed, "fp")
        assert again == saved
        assert repository.latest("task", 1, first.source_uri).repo_name == "one"
        newer = repository.save("task", 1, changed, "fp-2")
        assert newer != saved
        assert repository.latest("task", 1, first.source_uri).repo_name == "changed"
        repository.save("task", 1, other, "fp-b")
        listed = repository.list_for_task("task", 1)
        assert {item.source_uri: item.repo_name for item in listed} == {
            "https://example.com/a": "changed",
            "https://example.com/b": "bee",
        }
        assert repository.latest("task", 1, "https://example.com/missing") is None
        assert repository.list_for_task("task", None) == []
