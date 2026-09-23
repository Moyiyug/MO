"""One snapshot save, one embed per cache key, and preview-before-reap."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_NOW = datetime(2026, 9, 1, tzinfo=timezone.utc)
_GOAL = "检查入口与安装方式"
_URL = "https://github.com/example/once"
_NAMED = "c" + "2" * 32
_UNNAMED = "c" + "1" * 32
_LIVE_COLLECTION = "c" + "4" * 32
_PUBLISHED_REF = "ab" * 32


def _gc():
    from mo_api.storage.repo_ingest_gc import (
        RepoIngestGcError,
        preview_unreferenced,
        reap_preview,
    )

    return RepoIngestGcError, preview_unreferenced, reap_preview


def _age(path: Path, now: datetime) -> None:
    stamp = (now - timedelta(days=8)).timestamp()
    targets = [path]
    if path.is_dir():
        targets.extend(item for item in path.rglob("*") if item.is_file())
    for item in targets:
        os.utime(item, (stamp, stamp))


def _record(engine, task_id: str) -> object:
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    rows = [
        row
        for row in RepoIngestRepository(engine).list_by_task(task_id)
        if row.plan_version == 1
    ]
    assert len(rows) == 1
    return rows[0]


def _add_record(
    engine,
    *,
    task_id: str,
    plan_version: int,
    snapshot_ref: str | None = None,
    candidate_collection: str | None = None,
    published_collection: str | None = None,
) -> None:
    from sqlmodel import Session

    from mo_api.storage.repo_ingest_tables import RepoIngestRecordTable

    with Session(engine) as session:
        session.add(
            RepoIngestRecordTable(
                id=f"{task_id}-v{plan_version}",
                task_id=task_id,
                plan_version=plan_version,
                source_uri="https://github.com/o/r",
                canonical_source_uri="https://github.com/o/r",
                input_config={"policy": "full"},
                config_hash="a" * 64,
                stages={},
                snapshot_ref=snapshot_ref,
                candidate_collection=candidate_collection,
                published_collection=published_collection,
            )
        )
        session.commit()


def _add_lease(engine, task_id: str, expires_at: datetime) -> None:
    from sqlmodel import Session

    from mo_api.storage.tables import ExecutionLeaseTable

    with Session(engine) as session:
        session.add(
            ExecutionLeaseTable(
                task_id=task_id,
                owner_id="owner",
                acquired_at=expires_at,
                heartbeat_at=expires_at,
                expires_at=expires_at,
            )
        )
        session.commit()


def _vector_segment(chroma_dir: Path, name: str) -> Path:
    connection = sqlite3.connect(chroma_dir / "chroma.sqlite3")
    try:
        row = connection.execute(
            """
            SELECT segments.id
            FROM collections
            JOIN segments ON segments.collection = collections.id
            WHERE collections.name = ? AND segments.scope = 'VECTOR'
            """,
            (name,),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None
    return chroma_dir / str(row[0])


def _make_collection(chroma_dir: Path, name: str) -> Path:
    import chromadb

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))
    try:
        collection = client.create_collection(name)
        collection.add(ids=["chunk"], documents=["text"], embeddings=[[0.1, 0.2]])
    finally:
        client.close()
    segment = _vector_segment(chroma_dir, name)
    assert segment.is_dir()
    _age(segment, _NOW)
    return segment


def _settings(tmp_path: Path):
    from types import SimpleNamespace

    return SimpleNamespace(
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


@pytest.mark.asyncio
async def test_one_digest_is_saved_once(engine, tmp_path: Path, monkeypatch) -> None:
    """Production ingest saves one digest once. The same handle does not save again."""
    from langgraph.checkpoint.memory import MemorySaver
    from langgraph.graph import END, START, StateGraph
    from sqlmodel import Session

    from mo_api.models.repo import RepoDigest
    from mo_api.services.event_bus import EventBus
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.services.repo_ingest_control import RepoSnapshotHandle, snapshot_utf8_bytes
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.repo_snapshot_store import RepoSnapshotStore
    from mo_api.storage.tables import TaskTable
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.workflows.execute_context import (
        ExecuteContext,
        clear_context,
        register_context,
    )
    from mo_api.workflows.nodes.repo_ingest import _build_v2_candidate, repo_ingest
    from mo_api.workflows.state import MOState

    content = {"README.md": "# demo\n", "src/main.py": "def main():\n    return 1\n"}
    digest = RepoDigest(summary="summary", tree="tree", content=content, source_uri=_URL)
    counts = {"save": 0}
    real_save = RepoSnapshotStore.save

    def _save(self, task_id: str, item: RepoDigest) -> str:
        counts["save"] += 1
        return real_save(self, task_id, item)

    monkeypatch.setattr(RepoSnapshotStore, "save", _save)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _settings(tmp_path),
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.onnx_minilm_cache_present",
        lambda: True,
    )
    task_id = "snapshot-once"
    owner = "owner-1"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal=_GOAL,
                repo_urls=[_URL],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=120)

    class _Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            assert repo_url == _URL
            return digest

    class _Gateway:
        def resolve_role(self, role):
            return type("Profile", (), {"id": "fake"})()

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'

    stores: list[TaskVectorStore] = []

    def _factory(tid: str) -> TaskVectorStore:
        store = TaskVectorStore(
            tid, persist_dir=str(tmp_path / "chroma"), plan_version=1
        )
        stores.append(store)
        return store

    ctx = ExecuteContext(
        task_id=task_id,
        event_bus=EventBus(),
        evidence_service=EvidenceService(Session(engine)),
        repo_adapter=_Adapter(),
        paper_adapter=None,  # type: ignore[arg-type]
        web_adapter=None,  # type: ignore[arg-type]
        model_gateway=_Gateway(),
        vector_store_factory=_factory,
        sandbox_runner=None,  # type: ignore[arg-type]
        owner_id=owner,
        plan_version=1,
    )
    ctx.ingest_fail_window = "during_index"
    state: MOState = {
        "task_id": task_id,
        "goal": _GOAL,
        "repo_urls": [_URL],
        "permissions": {"allow_repo_clone": True},
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "errors": [],
    }
    graph = StateGraph(MOState)
    graph.add_node("repo_ingest", repo_ingest)
    graph.add_edge(START, "repo_ingest")
    graph.add_edge("repo_ingest", END)
    compiled = graph.compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    register_context(task_id, ctx)
    try:
        async for _chunk in compiled.astream(state, config, stream_mode="updates"):
            pass
        paused = await compiled.aget_state(config)
        assert paused.next == ("repo_ingest",)
        assert counts["save"] == 1
        record = _record(engine, task_id)
        assert isinstance(record.snapshot_ref, str)
        handle = RepoSnapshotHandle(
            snapshot_ref=record.snapshot_ref,
            utf8_bytes=snapshot_utf8_bytes(digest),
            file_count=len(digest.content),
        )
        before = counts["save"]
        await _build_v2_candidate(
            task_id,
            1,
            _URL,
            digest,
            stores[0],
            ctx,
            _GOAL,
            None,
            snapshot_handle=handle,
        )
        assert counts["save"] == before
    finally:
        clear_context(task_id)


@pytest.mark.asyncio
async def test_same_text_embeds_once_and_keeps_two_chunk_ids(
    tmp_path: Path, monkeypatch
) -> None:
    import mo_api.storage.vector_store as vector_store
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.tests.helpers.repo_ingest import AllowExecutionGuard

    text = "same-text\n"
    identity = RepoIdentity("task-dup", 1, "https://github.com/o/dup", "digest-dup", None)
    chunks = list(iter_chunks(identity, {"a.py": text, "b.py": text}))
    assert len(chunks) == 2
    assert chunks[0].document == chunks[1].document == text
    assert chunks[0].content_hash == chunks[1].content_hash
    assert chunks[0].id != chunks[1].id
    calls: list[list[str]] = []
    real = vector_store._CallableEmbedder.embed_documents

    def _spy(self, texts: list[str]):
        calls.append(list(texts))
        return real(self, texts)

    monkeypatch.setattr(vector_store._CallableEmbedder, "embed_documents", _spy)
    store = TaskVectorStore("task-dup", persist_dir=str(tmp_path / "chroma"), plan_version=1)
    candidate = await store.build_candidate(
        "rec-dup", identity, chunks, "attempt-dup", guard=AllowExecutionGuard()
    )
    assert calls == [[text]]
    assert store.embedding_stats.requested == 2
    assert store.embedding_stats.hit == 0
    assert store.embedding_stats.computed == 1
    view = store.read_candidate(candidate.collection_name)
    assert view is not None
    assert set(view.ids) == {chunks[0].id, chunks[1].id}
    assert len(view.ids) == 2


def test_preview_reaps_only_unreferenced_old_leftovers(engine, tmp_path: Path) -> None:
    _, preview_unreferenced, reap_preview = _gc()
    root = tmp_path / "root"
    stale = root / "task-old" / "repo_ingest" / "attempts" / "stale"
    stale_file = stale / "candidate.json"
    stale_file.parent.mkdir(parents=True)
    stale_file.write_bytes(b"attempt")
    _age(stale_file, _NOW)
    _add_lease(engine, "task-old", _NOW - timedelta(days=1))
    _add_record(engine, task_id="task-old", plan_version=1, snapshot_ref=_PUBLISHED_REF)

    snapshot = root / "task-snap" / "repo_ingest" / "snapshots" / f"{_PUBLISHED_REF}.json.gz"
    snapshot.parent.mkdir(parents=True)
    snapshot.write_bytes(b"published-snapshot")
    _age(snapshot, _NOW)
    _add_record(engine, task_id="task-snap", plan_version=1, snapshot_ref=_PUBLISHED_REF)
    _add_record(engine, task_id="task-snap", plan_version=2)

    chroma = root / "task-cand" / "repo_ingest" / "chroma"
    named = _make_collection(chroma, _NAMED)
    unnamed = _make_collection(chroma, _UNNAMED)
    _add_record(engine, task_id="task-cand", plan_version=1)
    _add_record(
        engine,
        task_id="task-cand",
        plan_version=2,
        candidate_collection=_NAMED,
    )

    live_attempt = root / "task-live" / "repo_ingest" / "attempts" / "running"
    live_file = live_attempt / "candidate.json"
    live_file.parent.mkdir(parents=True)
    live_file.write_bytes(b"live")
    _age(live_file, _NOW)
    live_segment = _make_collection(
        root / "task-live" / "repo_ingest" / "chroma", _LIVE_COLLECTION
    )
    _add_lease(engine, "task-live", _NOW + timedelta(days=1))

    young = root / "task-young" / "repo_ingest" / "attempts" / "fresh" / "note.txt"
    young.parent.mkdir(parents=True)
    young.write_bytes(b"young")

    listed = preview_unreferenced(root, _NOW)
    assert {path.resolve() for path in listed} == {stale.resolve(), unnamed.resolve()}
    assert stale_file.read_bytes() == b"attempt"
    assert unnamed.is_dir()
    assert named.is_dir()
    assert snapshot.is_file()
    assert live_file.is_file()
    assert live_segment.is_dir()
    assert young.is_file()

    relative_stale = Path("task-old") / "repo_ingest" / "attempts" / "stale"
    removed = reap_preview(root, [relative_stale, unnamed], _NOW)
    assert {path.resolve() for path in removed} == {stale.resolve(), unnamed.resolve()}
    assert not stale.exists()
    assert not unnamed.exists()
    assert named.is_dir()
    assert snapshot.is_file()
    assert live_file.is_file()
    assert live_segment.is_dir()
    assert young.is_file()
    assert (chroma / "chroma.sqlite3").is_file()


def _collection_row(chroma_dir: Path, name: str) -> bool:
    connection = sqlite3.connect(chroma_dir / "chroma.sqlite3")
    try:
        row = connection.execute(
            "SELECT id FROM collections WHERE name = ?",
            (name,),
        ).fetchone()
    finally:
        connection.close()
    return row is not None


def _segment_storage_rows(chroma_dir: Path, segment_id: str) -> int:
    connection = sqlite3.connect(chroma_dir / "chroma.sqlite3")
    try:
        segments = connection.execute(
            "SELECT COUNT(*) FROM segments WHERE id = ?",
            (segment_id,),
        ).fetchone()
        embeddings = connection.execute(
            "SELECT COUNT(*) FROM embeddings WHERE segment_id = ?",
            (segment_id,),
        ).fetchone()
    finally:
        connection.close()
    return int(segments[0]) + int(embeddings[0])


def _client_collection_names(chroma_dir: Path) -> set[str]:
    import chromadb

    client = chromadb.PersistentClient(path=str(chroma_dir))
    try:
        return {
            item.name
            for item in client.list_collections()
            if isinstance(getattr(item, "name", None), str)
        }
    finally:
        client.close()


def test_reap_removes_unreferenced_chroma_collection_rows(engine, tmp_path: Path) -> None:
    _, preview_unreferenced, reap_preview = _gc()
    root = tmp_path / "root"
    chroma = root / "task-cand" / "repo_ingest" / "chroma"
    unnamed = _make_collection(chroma, _UNNAMED)
    named = _make_collection(chroma, _NAMED)
    _add_record(engine, task_id="task-cand", plan_version=1)
    _add_record(
        engine,
        task_id="task-cand",
        plan_version=2,
        published_collection=_NAMED,
    )
    live_chroma = root / "task-live" / "repo_ingest" / "chroma"
    live_segment = _make_collection(live_chroma, _LIVE_COLLECTION)
    _add_lease(engine, "task-live", _NOW + timedelta(days=1))

    listed = preview_unreferenced(root, _NOW)
    assert unnamed.resolve() in {path.resolve() for path in listed}
    assert named.resolve() not in {path.resolve() for path in listed}
    assert live_segment.resolve() not in {path.resolve() for path in listed}
    for item in unnamed.rglob("*"):
        if item.is_file():
            os.utime(item, (_NOW.timestamp(), _NOW.timestamp()))
    assert reap_preview(root, listed, _NOW) == []
    assert _collection_row(chroma, _UNNAMED)
    assert unnamed.is_dir()

    _age(unnamed, _NOW)
    reap_preview(root, [unnamed], _NOW)
    assert not _collection_row(chroma, _UNNAMED)
    assert _segment_storage_rows(chroma, unnamed.name) == 0
    assert _UNNAMED not in _client_collection_names(chroma)
    assert _collection_row(chroma, _NAMED)
    assert _NAMED in _client_collection_names(chroma)
    assert named.is_dir()
    assert _collection_row(live_chroma, _LIVE_COLLECTION)
    assert _LIVE_COLLECTION in _client_collection_names(live_chroma)
    assert live_segment.is_dir()


def test_preview_does_not_delete(tmp_path: Path) -> None:
    _, preview_unreferenced, reap_preview = _gc()
    root = tmp_path / "root"
    marker = root / "task-old" / "repo_ingest" / "attempts" / "stale" / "candidate.json"
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"keep")
    _age(marker, _NOW)
    listed = preview_unreferenced(root, _NOW)
    assert marker.parent.resolve() in {path.resolve() for path in listed}
    assert marker.read_bytes() == b"keep"
    assert reap_preview is not None


def test_reap_refuses_path_outside_root(tmp_path: Path) -> None:
    error_type, _, reap_preview = _gc()
    root = tmp_path / "root"
    marker = root / "task-old" / "repo_ingest" / "attempts" / "stale" / "candidate.json"
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"keep")
    _age(marker, _NOW)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")
    prefix = tmp_path / "root-evil" / "x.txt"
    prefix.parent.mkdir()
    prefix.write_bytes(b"prefix")
    with pytest.raises(error_type) as caught:
        reap_preview(
            root,
            [marker.parent, outside, root / ".." / "outside.txt", prefix],
            _NOW,
        )
    assert caught.value.code == "GC_PATH_OUTSIDE_ROOT"
    assert str(caught.value) == "GC_PATH_OUTSIDE_ROOT"
    assert caught.value.__cause__ is None
    text = str(caught.value)
    assert "\\" not in text
    assert "/" not in text
    assert str(tmp_path) not in text
    assert marker.is_file()
    assert outside.is_file()
    assert prefix.is_file()


def test_reap_deletes_only_paths_still_in_a_fresh_preview(tmp_path: Path) -> None:
    _, preview_unreferenced, reap_preview = _gc()
    root = tmp_path / "root"
    marker = root / "task-old" / "repo_ingest" / "attempts" / "stale" / "candidate.json"
    marker.parent.mkdir(parents=True)
    marker.write_bytes(b"keep")
    _age(marker, _NOW)
    listed = preview_unreferenced(root, _NOW)
    assert marker.parent.resolve() in {path.resolve() for path in listed}
    os.utime(marker, (_NOW.timestamp(), _NOW.timestamp()))
    assert reap_preview(root, listed, _NOW) == []
    assert marker.is_file()
    _age(marker, _NOW)
    removed = reap_preview(root, listed, _NOW)
    assert {path.resolve() for path in removed} == {marker.parent.resolve()}
    assert not marker.parent.exists()


def test_two_chroma_pages_are_a_set(tmp_path: Path) -> None:
    """Two pages compare as a set. This does not claim stored data is corrupt."""
    from mo_api.storage.vector_store import TaskVectorStore, _manifest_piece, _xor

    ids = ["id-b", "id-a", "id-d", "id-c"]
    metas = [
        {
            "source_uri": "https://github.com/o/a",
            "locator": f"f{index}.py",
            "ordinal": index,
            "content_hash": "ab" * 32,
        }
        for index in range(4)
    ]
    manifest = bytes(32)
    for chunk_id, meta in zip(ids, metas, strict=True):
        manifest = _xor(
            manifest,
            _manifest_piece(
                chunk_id=chunk_id,
                source_uri=str(meta["source_uri"]),
                locator=str(meta["locator"]),
                ordinal=int(meta["ordinal"]),
                content_hash=str(meta["content_hash"]),
            ),
        )

    class _Pages:
        def count(self) -> int:
            return 4

        def get(self, include, limit, offset):
            if offset == 0:
                return {"ids": ids[:2], "metadatas": metas[:2]}
            if offset == 2:
                return {"ids": ids[2:], "metadatas": metas[2:]}
            return {"ids": [], "metadatas": []}

    store = TaskVectorStore("task-pages", persist_dir=str(tmp_path / "chroma"))
    read_ids, _read_metas = store._read_records(_Pages())
    assert set(read_ids) == set(ids)
    assert len(read_ids) == len(set(read_ids))
    assert store._verify(_Pages(), seen=set(ids), expected=4, manifest=manifest) == 4


def test_reaper_is_not_registered_at_startup() -> None:
    import mo_api.main as main

    source = Path(main.__file__).read_text(encoding="utf-8")
    assert "preview_unreferenced" not in source
    assert "reap_preview" not in source
    assert "repo_ingest_gc" not in source
