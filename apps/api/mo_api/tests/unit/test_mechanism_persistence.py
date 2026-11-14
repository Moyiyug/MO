"""Mechanism explainer table, migration 0004, and repository."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect
from sqlmodel import Session, SQLModel

from mo_api.models.enums import EvidenceStrength, SourceType
from mo_api.models.mechanism import (
    CodeLocation,
    Highlight,
    MechanismPath,
    MechanismStep,
    ParamCard,
    RepoMechanism,
)
from mo_api.models.repo_ingest import RepoHit
from mo_api.services.mechanism.evidence import doc_evidence, record_evidence
from mo_api.services.mechanism.source import RepoSource
from mo_api.storage.db import init_db
from mo_api.storage.mechanism_repository import MechanismRepository
from mo_api.storage.migrations import alembic_config, current_revision
from mo_api.storage.vector_store import RepoVectorError
from mo_api.storage.migrations import include_object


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
            MigrationContext.configure(connection, opts={"compare_type": True, "include_object": include_object}),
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
    assert current_revision(engine) == "0023_research_experiments"
    names = set(inspect(engine).get_table_names())
    assert "mechanism_explainers" in names
    assert {"paper_records", "paper_cards", "paper_scout_results"} <= names
    assert "learning_preferences" in names
    _assert_matches_metadata(engine)
    command.downgrade(config, "0015_proposal_projects")
    assert "memory_items" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0014_network_fake_ip_ranges"
    assert "proposal_projects" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0013_network_settings"
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0012_notebook_discovery"
    assert "network_settings" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0011_message_meta"
    assert "notebook_discovery_runs" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0010_learning_preference_defaults"
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0009_lens_preferences"
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0008_guided_learning"
    assert "learning_preferences" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0007_concept_mastery"
    assert "notebook_learning_sessions" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0006_notebooks"
    assert "notebook_concept_mastery" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0005_paper_cache"
    assert "notebook_sources" not in set(inspect(engine).get_table_names())
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0004_mechanism_explainers"
    names = set(inspect(engine).get_table_names())
    assert "paper_records" not in names
    assert "mechanism_explainers" in names
    command.downgrade(config, "-1")
    assert current_revision(engine) == "0003_publication_level"
    assert "mechanism_explainers" not in set(inspect(engine).get_table_names())
    command.upgrade(config, "head")
    assert current_revision(engine) == "0023_research_experiments"
    names = set(inspect(engine).get_table_names())
    assert "mechanism_explainers" in names
    assert "paper_records" in names
    _assert_matches_metadata(engine)
    init_db()
    assert current_revision(engine) == "0023_research_experiments"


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


def _location(path: str, start: int, end: int, symbol: str) -> CodeLocation:
    return CodeLocation(
        path=path, start_line=start, end_line=end, symbol=symbol, language="cpp"
    )


def _step(step_id: str, status: str, location: CodeLocation) -> MechanismStep:
    return MechanismStep(
        step_id=step_id,
        order=1 if step_id.endswith("1") else 2,
        phase="build",
        title="决定层数",
        what="写入一个点。",
        why="因为要先决定层数",
        locations=[location],
        status=status,  # type: ignore[arg-type]
    )


class _Evidence:
    def __init__(self) -> None:
        self.items = []

    def add(self, item):
        self.items.append(item)
        return item.id


def test_record_evidence_locators_and_strength():
    confirmed_loc = _location("hnswalg.h", 1, 2, "addPoint")
    uncertain_loc = _location("bindings.cpp", 1, 2, "addItems")
    param_loc = _location("hnswalg.h", 3, 3, "M")
    confirmed = _step("repo:build:1", "confirmed", confirmed_loc)
    uncertain = _step("repo:build:2", "unconfirmed", uncertain_loc)
    repo = RepoMechanism(
        source_uri="https://example.com/hnsw",
        repo_name="hnsw",
        paths=[
            MechanismPath(
                path_id="build",
                phase="build",
                title="建索引",
                entry=confirmed_loc,
                steps=[confirmed, uncertain],
            )
        ],
        params=[
            ParamCard(
                name="M",
                meaning="邻居数量",
                effect_up="更准",
                effect_down="更慢",
                locations=[param_loc],
                status="confirmed",
            )
        ],
        highlights=[
            Highlight(title="层选择", explanation="先选层再连边", step_ids=["repo:build:1", "repo:build:2"])
        ],
    )
    src = RepoSource(
        source_uri=repo.source_uri,
        snapshot_ref="snap",
        files={
            "hnswalg.h": "void addPoint() {\n  return;\n}\n",
            "bindings.cpp": "void addItems() {\n  addPoint();\n}\n",
        },
    )
    service = _Evidence()
    recorded = record_evidence(service, "task", repo, src)
    assert repo.paths[0].steps[0].evidence_ids == []
    assert [item.locator for item in service.items] == [
        "hnswalg.h#L1-L2",
        "bindings.cpp#L1-L2",
        "hnswalg.h#L3-L3",
    ]
    assert service.items[0].strength is EvidenceStrength.STRONG
    assert service.items[1].strength is EvidenceStrength.MEDIUM
    assert service.items[0].source_type is SourceType.REPO_FILE
    assert recorded.paths[0].steps[0].evidence_ids == [service.items[0].id]
    assert recorded.paths[0].steps[1].evidence_ids == [service.items[1].id]
    assert recorded.highlights[0].evidence_ids == [service.items[0].id, service.items[1].id]
    assert recorded.params[0].locations == repo.params[0].locations


class _Store:
    def __init__(self, hits: list[RepoHit] | None = None, error: bool = False) -> None:
        self.hits = hits or []
        self.error = error
        self.queries: list[tuple[str, str, int]] = []

    async def query_repo(self, source_uri: str, text: str, n: int = 5) -> list[RepoHit]:
        self.queries.append((source_uri, text, n))
        if self.error:
            raise RepoVectorError("unavailable")
        return self.hits[:n]


def test_doc_evidence_only_docs_and_tolerates_vector_error():
    location = _location("hnswalg.h", 1, 2, "addPoint")
    repo = RepoMechanism(
        source_uri="https://example.com/hnsw",
        repo_name="hnsw",
        paths=[
            MechanismPath(
                path_id="build",
                phase="build",
                title="建索引",
                entry=location,
                steps=[
                    _step("repo:build:1", "confirmed", location),
                    _step("repo:build:2", "unconfirmed", location),
                ],
            )
        ],
    )
    src = RepoSource(
        source_uri=repo.source_uri,
        snapshot_ref="snap",
        files={
            "hnswalg.h": "void addPoint() {\n  return;\n}\n",
            "docs/guide.md": "layer selection happens here\n",
            "src/a.cpp": "int unused;\n",
        },
    )
    service = _Evidence()
    store = _Store(
        [
            RepoHit("int unused", "src/a.cpp", repo.source_uri, 0.1),
            RepoHit("layer selection", "docs/guide.md", repo.source_uri, 0.2),
        ]
    )
    asyncio.run(doc_evidence(store, service, "task", repo, src))
    assert store.queries == [(repo.source_uri, "决定层数 addPoint", 3)]
    assert [item.locator for item in service.items] == ["docs/guide.md#L1-L1"]
    assert service.items[0].strength is EvidenceStrength.MEDIUM
    assert repo.paths[0].steps[0].evidence_ids == [service.items[0].id]
    assert repo.paths[0].steps[1].evidence_ids == []

    broken = _Store(error=True)
    before = list(repo.paths[0].steps[0].evidence_ids)
    asyncio.run(doc_evidence(broken, service, "task", repo, src))
    assert repo.paths[0].steps[0].evidence_ids == before
    assert len(service.items) == 1
