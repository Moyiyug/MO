"""SelectionManifest is the execution record shared by index and card."""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approved_resume

import hashlib
import json
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command
from sqlmodel import Session

from mo_api.models.repo import RepoDigest
from mo_api.services.event_bus import EventBus
from mo_api.services.evidence_service import EvidenceService
from mo_api.storage.repositories import ExecutionLeaseRepository
from mo_api.storage.tables import TaskTable
from mo_api.workflows.execute_context import ExecuteContext, clear_context, register_context
from mo_api.workflows.nodes.repo_ingest import repo_ingest
from mo_api.workflows.state import MOState

_GOAL = "检查入口与安装方式"
_URL = "https://github.com/example/selection"


def _settings(tmp_path, **overrides):
    values = dict(
        chroma_index_dir=str(tmp_path / "chroma"),
        repo_ingest_max_inflight=1,
        repo_ingest_max_buffer_bytes=67_108_864,
        repo_card_concurrency=1,
        repo_index_policy="full",
        repo_index_max_chunks_per_repo=5000,
        repo_index_approved_seconds=180,
        repo_index_seconds_per_chunk=0.05,
        repo_ingest_max_bytes=50_000_000,
        repo_ingest_exclude_patterns=".git,.env",
        repo_ingest_include_patterns="",
        repo_ingest_worker_timeout_seconds=180,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _digest(url: str, content: dict[str, str]) -> RepoDigest:
    return RepoDigest(summary="summary", tree="tree", content=content, source_uri=url)


def _content_digest(content: dict[str, str]) -> str:
    """Same byte string the node hashes before iter_chunks."""
    raw = json.dumps(content, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _manifest_hash(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class _Gateway:
    allow_legacy_reader_fallback = True

    def resolve_role(self, role):
        return type("Profile", (), {"id": "fake"})()

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'

    async def complete(self, profile, messages, **kwargs):
        return await self.complete_recipe("complete", messages)


def _seed(engine, task_id: str, url: str, owner: str) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal=_GOAL,
                repo_urls=[url],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=120)


def _context(engine, task_id: str, adapter, gateway, tmp_path, stores: list):
    from mo_api.storage.vector_store import TaskVectorStore

    def _factory(tid: str):
        store = TaskVectorStore(
            tid, persist_dir=str(tmp_path / "chroma"), plan_version=1
        )
        stores.append(store)
        return store

    return ExecuteContext(
        task_id=task_id,
        event_bus=EventBus(),
        evidence_service=EvidenceService(Session(engine)),
        repo_adapter=adapter,
        paper_adapter=None,  # type: ignore[arg-type]
        web_adapter=None,  # type: ignore[arg-type]
        model_gateway=gateway,
        vector_store_factory=_factory,
        sandbox_runner=None,  # type: ignore[arg-type]
        owner_id="owner-1",
        plan_version=1,
    )


def _state(task_id: str, url: str, goal: str = _GOAL) -> MOState:
    return {
        "task_id": task_id,
        "goal": goal,
        "repo_urls": [url],
        "permissions": {"allow_repo_clone": True},
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "errors": [],
    }


def _graph():
    graph = StateGraph(MOState)
    graph.add_node("repo_ingest", repo_ingest)
    graph.add_edge(START, "repo_ingest")
    graph.add_edge("repo_ingest", END)
    return graph.compile(checkpointer=MemorySaver())


def _spy(monkeypatch) -> dict[str, int]:
    import mo_api.services.repo_index_policy as policy
    import mo_api.services.repo_ingest_service as service_module
    from chromadb.api.models.Collection import Collection
    from mo_api.storage.vector_store import TaskVectorStore

    counts = {"select": 0, "card": 0, "build": 0, "add": 0}
    real_select = policy.select_index_content
    real_build = TaskVectorStore.build_candidate
    real_add = Collection.add

    def _select(*args, **kwargs):
        counts["select"] += 1
        return real_select(*args, **kwargs)

    def _card(*args, **kwargs):
        counts["card"] += 1
        return real_select(*args, **kwargs)

    async def _build(self, *args, **kwargs):
        counts["build"] += 1
        return await real_build(self, *args, **kwargs)

    def _add(self, *args, **kwargs):
        counts["add"] += 1
        return real_add(self, *args, **kwargs)

    monkeypatch.setattr(policy, "select_index_content", _select)
    monkeypatch.setattr(service_module, "select_index_content", _card)
    monkeypatch.setattr(TaskVectorStore, "build_candidate", _build)
    monkeypatch.setattr(Collection, "add", _add)
    return counts


def _bind(monkeypatch, tmp_path, **overrides):
    settings = _settings(tmp_path, **overrides)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings", lambda: settings
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.onnx_minilm_cache_present", lambda: True
    )
    return settings


def _adapter(content: dict[str, str]):
    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content)

    return Adapter()


def _record(engine, task_id: str):
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    rows = [
        row
        for row in RepoIngestRepository(engine).list_by_task(task_id)
        if row.plan_version == 1
    ]
    assert len(rows) == 1
    return rows[0]


def _reset(counts: dict[str, int]) -> None:
    for key in counts:
        counts[key] = 0


def _manifest_hash_of(record) -> str:
    from mo_api.models.repo_ingest import canonical_source_uri

    manifest = record.selection
    assert isinstance(manifest, dict)
    assert manifest.get("schema_version") == 1
    assert manifest.get("goal_hash") == hashlib.sha256(_GOAL.encode("utf-8")).hexdigest()
    assert manifest.get("chunker_version") == "chunker-v2"
    assert manifest.get("policy_version") == "index-policy-v1"
    assert manifest.get("snapshot_ref")
    assert manifest.get("canonical_source_uri") == canonical_source_uri(_URL)
    assert manifest.get("plan_version") == 1
    assert manifest.get("config_hash") == record.config_hash
    stats = manifest.get("stats")
    assert isinstance(stats, dict)
    for key in ("selected_files", "deferred_files", "estimated_chunks"):
        assert isinstance(stats.get(key), int)
    assert isinstance(manifest.get("selected_paths"), list)
    assert isinstance(manifest.get("deferred_paths"), list)
    assert isinstance(manifest.get("reasons"), dict)
    fingerprint = manifest.get("embedding_fingerprint")
    assert isinstance(fingerprint, str) and len(fingerprint) == 64
    stage = (record.stages or {}).get("index") or {}
    digest = _manifest_hash(manifest)
    assert stage.get("verified") is True
    assert stage.get("manifest_hash") == digest
    assert isinstance(stage.get("candidate_collection"), str)
    assert stage["candidate_collection"]
    return digest


def _ids_from_manifest(content: dict[str, str], manifest: dict) -> set[str]:
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks

    indexed = {
        path: content[path]
        for path in manifest["selected_paths"]
        if path in content
    }
    identity = RepoIdentity("task", 1, _URL, _content_digest(content), None)
    return {chunk.id for chunk in iter_chunks(identity, indexed)}


def _collection_ids(store, name: str) -> set[str]:
    client = store._v2_client_open(create=False)
    collection = client.get_collection(name, embedding_function=None)
    total = int(collection.count())
    found: list[str] = []
    offset = 0
    while offset < total:
        page = collection.get(include=["metadatas"], limit=1000, offset=offset)
        batch = [str(item) for item in (page.get("ids") or [])]
        if not batch:
            break
        found.extend(batch)
        offset += len(batch)
    assert len(found) == total
    return set(found)


def _chroma_names(tmp_path, task_id: str) -> set[str]:
    from mo_api.storage.vector_store import TaskVectorStore

    store = TaskVectorStore(
        task_id, persist_dir=str(tmp_path / "chroma"), plan_version=1
    )
    client = store._v2_client_open(create=False)
    return store._collection_names(client)


async def _until_interrupt(graph, state, config):
    async for _chunk in graph.astream(state, config, stream_mode="updates"):
        pass
    snapshot = await graph.aget_state(config)
    assert snapshot.next == ("repo_ingest",)
    return snapshot


@pytest.mark.asyncio
async def test_restart_reuses_manifest_without_selecting_or_writing(
    engine, tmp_path, monkeypatch
):
    content = {
        "README.md": "# demo\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    _bind(monkeypatch, tmp_path)
    counts = _spy(monkeypatch)
    stores: list = []
    task_id = "selection-restart"
    _seed(engine, task_id, _URL, "owner-1")
    ctx = _context(engine, task_id, _adapter(content), _Gateway(), tmp_path, stores)
    ctx.ingest_fail_window = "during_index"
    register_context(task_id, ctx)
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, _URL), config)
        paused = _record(engine, task_id)
        paused_hash = _manifest_hash_of(paused)
        assert counts["select"] == 1
        assert counts["card"] == 0
        assert counts["build"] == 1
        assert counts["add"] >= 1
        _reset(counts)
        await graph.ainvoke(await approved_resume(graph, config), config)
        snapshot = await graph.aget_state(config)
        assert snapshot.next == ()
        assert counts["select"] == 0
        assert counts["card"] == 0
        assert counts["build"] == 0
        assert counts["add"] == 0
        resumed = _record(engine, task_id)
        assert _manifest_hash_of(resumed) == paused_hash
        assert resumed.published_collection
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_goal_or_config_change_does_not_publish_a_new_collection(
    engine, tmp_path, monkeypatch
):
    from mo_api.storage.repo_ingest_repository import RepoIngestConflict

    content = {
        "README.md": "# demo\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    settings = _bind(monkeypatch, tmp_path)
    counts = _spy(monkeypatch)
    stores: list = []
    task_id = "selection-goal"
    _seed(engine, task_id, _URL, "owner-1")
    register_context(
        task_id,
        _context(engine, task_id, _adapter(content), _Gateway(), tmp_path, stores),
    )
    try:
        result = await repo_ingest(_state(task_id, _URL))
        assert result["repo_cards"]
        published = _record(engine, task_id)
        published_name = published.published_collection
        card_id = published.card_id
        names = _chroma_names(tmp_path, task_id)
        assert published_name
        assert names
        _reset(counts)
        with pytest.raises(RepoIngestConflict) as changed_goal:
            await repo_ingest(_state(task_id, _URL, goal=_GOAL + " 另一个目标"))
        assert changed_goal.value.code == "INGEST_GOAL_CHANGED"
        assert counts["build"] == 0
        assert counts["add"] == 0
        after_goal = _record(engine, task_id)
        assert after_goal.published_collection == published_name
        assert after_goal.card_id == card_id
        assert _chroma_names(tmp_path, task_id) == names
        assert after_goal.selection["goal_hash"] == hashlib.sha256(
            _GOAL.encode("utf-8")
        ).hexdigest()
        _reset(counts)
        settings.repo_index_policy = "tiered"
        with pytest.raises(RepoIngestConflict) as changed_config:
            await repo_ingest(_state(task_id, _URL))
        assert changed_config.value.code == "INGEST_CONFIG_CHANGED"
        assert counts["build"] == 0
        assert counts["add"] == 0
        after_config = _record(engine, task_id)
        assert after_config.published_collection == published_name
        assert after_config.card_id == card_id
        assert _chroma_names(tmp_path, task_id) == names
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_tiered_does_not_reuse_v1_manifest(engine, tmp_path, monkeypatch):
    from mo_api.models.repo_ingest import canonical_source_uri
    from mo_api.services.repo_ingest_service import default_input_config
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    content = {
        "README.md": "See examples/quickstart.py\n",
        "examples/quickstart.py": "print('go')\n",
        "docs/guide.md": "guide\n",
    }
    settings = _bind(monkeypatch, tmp_path, repo_index_policy="tiered")
    task_id = "selection-v1-manifest"
    _seed(engine, task_id, _URL, "owner-1")
    repo = RepoIngestRepository(engine)
    record = repo.get_or_create(task_id, 1, _URL, default_input_config(settings))
    claimed = repo.claim_stage(record.id, "snapshot", "owner-1", "attempt-v1", "snap")
    planted = {
        "schema_version": 1,
        "snapshot_ref": "a" * 64,
        "canonical_source_uri": canonical_source_uri(_URL),
        "plan_version": 1,
        "goal_hash": hashlib.sha256(_GOAL.encode("utf-8")).hexdigest(),
        "config_hash": claimed.config_hash,
        "policy_version": "index-policy-v1",
        "chunker_version": "chunker-v2",
        "selected_paths": ["README.md"],
        "deferred_paths": ["docs/guide.md", "examples/quickstart.py"],
        "reasons": {
            "docs/guide.md": "over_budget",
            "examples/quickstart.py": "over_budget",
        },
        "stats": {"selected_files": 1, "deferred_files": 2, "estimated_chunks": 1},
    }
    repo.save_selection(claimed.id, "owner-1", "attempt-v1", claimed.revision_counter, planted)
    register_context(
        task_id,
        _context(engine, task_id, _adapter(content), _Gateway(), tmp_path, []),
    )
    try:
        await repo_ingest(_state(task_id, _URL))
        saved = _record(engine, task_id)
        manifest = saved.selection
        assert isinstance(manifest, dict)
        assert manifest.get("policy_version") == "index-policy-v2"
        assert "examples/quickstart.py" in manifest["selected_paths"]
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_missing_collection_rebuilds_cached_vectors_for_manifest_ids(
    engine, tmp_path, monkeypatch
):
    content = {
        "README.md": "# demo\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    _bind(monkeypatch, tmp_path)
    counts = _spy(monkeypatch)
    stores: list = []
    task_id = "selection-rebuild"
    _seed(engine, task_id, _URL, "owner-1")
    ctx = _context(engine, task_id, _adapter(content), _Gateway(), tmp_path, stores)
    ctx.ingest_fail_window = "during_index"
    register_context(task_id, ctx)
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, _URL), config)
        paused = _record(engine, task_id)
        name = (paused.stages.get("index") or {}).get("candidate_collection")
        assert isinstance(name, str) and name
        client = stores[-1]._v2_client_open(create=False)
        client.delete_collection(name)
        _reset(counts)
        marked = len(stores)
        await graph.ainvoke(await approved_resume(graph, config), config)
        assert counts["select"] == 0
        assert counts["card"] == 0
        assert counts["build"] == 1
        assert counts["add"] >= 1
        resumed_stats = [
            store.embedding_stats
            for store in stores[marked:]
            if store.embedding_stats.requested
        ]
        assert len(resumed_stats) == 1
        assert resumed_stats[0].computed == 0
        assert resumed_stats[0].hit == resumed_stats[0].requested
        resumed = _record(engine, task_id)
        manifest = resumed.selection
        assert isinstance(manifest, dict)
        expected = _ids_from_manifest(content, manifest)
        actual = _collection_ids(stores[-1], name)
        assert actual == expected
        assert expected
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_collection_ids_equal_manifest_chunk_ids(engine, tmp_path, monkeypatch):
    content = {
        "README.md": "# demo\n",
        "LICENSE": "MIT\n",
        "pyproject.toml": "[project]\nname='demo'\n",
        "src/main.py": "def main():\n    return 1\n",
    }
    content.update({f"notes/note_{index}.txt": f"note {index}\n" for index in range(12)})
    _bind(
        monkeypatch,
        tmp_path,
        repo_index_policy="tiered",
        repo_index_max_chunks_per_repo=8,
    )
    stores: list = []
    task_id = "selection-ids"
    _seed(engine, task_id, _URL, "owner-1")
    register_context(
        task_id,
        _context(engine, task_id, _adapter(content), _Gateway(), tmp_path, stores),
    )
    try:
        result = await repo_ingest(_state(task_id, _URL))
        assert result["repo_cards"]
        record = _record(engine, task_id)
        manifest = record.selection
        assert isinstance(manifest, dict)
        assert set(manifest["deferred_paths"])
        assert set(manifest["selected_paths"]) != set(content)
        expected = _ids_from_manifest(content, manifest)
        name = record.stages["index"]["candidate_collection"]
        actual = _collection_ids(stores[0], name)
        assert actual == expected
        assert len(actual) == len(expected)
        assert expected
    finally:
        clear_context(task_id)
