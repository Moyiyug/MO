"""P5-05 paper cache repository and migration 0005. Temporary SQLite only."""

from __future__ import annotations

from datetime import datetime, timezone

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlmodel import Session, SQLModel, select

from mo_api.models.paper import PaperCard, PaperIds, PaperRecord, PaperScoutResult
from mo_api.storage.db import init_db
from mo_api.storage.migrations import alembic_config, current_revision
from mo_api.storage.paper_repository import PaperRepository
from mo_api.storage.tables import PaperCardTable
from mo_api.storage.migrations import include_object


def _record(title: str = "HNSW") -> PaperRecord:
    return PaperRecord(
        ids=PaperIds(arxiv_id="1603.09320"),
        title=title,
        abstract="A hierarchical graph.",
        year=2016,
        sources=["arxiv"],
    )


def _card(status: str = "extracted") -> PaperCard:
    return PaperCard(
        paper_key="arxiv:1603.09320",
        title="HNSW",
        year=2016,
        url="https://arxiv.org/abs/1603.09320",
        fulltext_kind="abstract_only",
        status=status,
    )


def test_record_roundtrip_and_fulltext_not_overwritten_by_none(engine):
    repository = PaperRepository(engine)
    repository.upsert_record(_record(), fulltext_kind="arxiv_html", fulltext="SECTION BODY")
    loaded, kind, text = repository.get_record("arxiv:1603.09320")
    assert loaded.title == "HNSW"
    assert loaded.ids.arxiv_id == "1603.09320"
    assert kind == "arxiv_html"
    assert text == "SECTION BODY"
    repository.upsert_record(_record("HNSW revised"), fulltext_kind=None, fulltext=None)
    loaded, kind, text = repository.get_record("arxiv:1603.09320")
    assert loaded.title == "HNSW revised"
    assert kind == "arxiv_html"
    assert text == "SECTION BODY"


def test_card_unique_and_template_not_cached(engine):
    repository = PaperRepository(engine)
    card = _card("extracted")
    repository.save_card(card, "abcdef1234567890")
    repository.save_card(card, "abcdef1234567890")
    loaded = repository.get_card(card.paper_key, card.card_version, "abcdef1234567890")
    assert loaded is not None
    assert loaded.status == "extracted"
    assert loaded.title == "HNSW"
    repository.save_card(_card("template"), "templatefingerprint")
    assert repository.get_card(card.paper_key, card.card_version, "templatefingerprint") is None
    with Session(engine) as session:
        rows = session.exec(select(PaperCardTable)).all()
    assert len(rows) == 1


def test_result_latest_by_task_and_version(engine, monkeypatch):
    clock = iter(
        [
            datetime(2026, 10, 15, 1, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 15, 2, 0, tzinfo=timezone.utc),
            datetime(2026, 10, 15, 3, 0, tzinfo=timezone.utc),
        ]
    )
    monkeypatch.setattr("mo_api.storage.paper_repository._utcnow", lambda: next(clock))
    repository = PaperRepository(engine)
    first = PaperScoutResult(status="ok", calls_used=1)
    second = PaperScoutResult(status="partial", calls_used=2)
    other_version = PaperScoutResult(status="skipped", skip_reason="论文来源暂不可用", calls_used=0)
    repository.save_result("task-1", 1, "fp-a", first)
    repository.save_result("task-1", 1, "fp-b", second)
    repository.save_result("task-1", 2, "fp-a", other_version)
    latest = repository.latest_result("task-1", 1)
    assert latest is not None
    assert latest.status == "partial"
    assert latest.calls_used == 2
    version_two = repository.latest_result("task-1", 2)
    assert version_two is not None and version_two.status == "skipped"
    assert repository.latest_result("task-1", None) is None
    assert repository.latest_result("missing", 1) is None


def _assert_matches_metadata(db_engine):
    with db_engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True, "include_object": include_object}),
            SQLModel.metadata,
        )
    assert diff == []


def test_migration_upgrade_idempotent(tmp_path, monkeypatch):
    empty = tmp_path / "empty.db"
    empty_engine = create_engine(
        f"sqlite:///{empty.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    command.upgrade(alembic_config(empty_engine), "head")
    command.upgrade(alembic_config(empty_engine), "head")
    assert current_revision(empty_engine) == "0023_research_experiments"
    names = set(inspect(empty_engine).get_table_names())
    assert {"paper_records", "paper_cards", "paper_scout_results"} <= names
    _assert_matches_metadata(empty_engine)

    existing = tmp_path / "created.db"
    created = create_engine(
        f"sqlite:///{existing.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(created)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: created)
    init_db()
    assert current_revision(created) == "0023_research_experiments"
    _assert_matches_metadata(created)
    empty_engine.dispose()
    created.dispose()
