"""T3 repo-scoped chunk ids, candidate index, and embedding cache (F-004/F-005)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from mo_api.models.repo_ingest import RepoIdentity
from mo_api.services.repo_ingest_metrics import (
    clear_recorded_metrics,
    recorded_metrics,
)
from mo_api.storage.repo_chunking import CHUNKER_VERSION, iter_chunks
from mo_api.storage.repo_embedding_cache import make_cache_key
from mo_api.storage.vector_store import (
    CandidateIndex,
    RepoVectorError,
    TaskVectorStore,
    _chunk_text,
    chroma_write_batch_size,
    read_published_hits,
)
from mo_api.tests.helpers.repo_ingest import (
    AllowExecutionGuard,
    DeterministicFakeEmbeddingFunction,
)

_ALLOW = AllowExecutionGuard()


def test_chunk_identity_includes_repo():
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    a = RepoIdentity("t", 1, "https://github.com/o/a", "digest-a", None)
    b = RepoIdentity("t", 1, "https://github.com/o/b", "digest-b", None)
    ca = list(iter_chunks(a, {"README.md": "same"}))
    cb = list(iter_chunks(b, {"README.md": "same"}))
    assert ca[0].id != cb[0].id
    assert ca == list(iter_chunks(a, {"README.md": "same"}))


def _identity(url: str, digest: str = "digest-a") -> RepoIdentity:
    return RepoIdentity("t", 1, url, digest, None)


def _chunk_id_material(
    canonical: str, digest: str, locator: str, ordinal: int, content_hash: str
) -> str:
    raw = json.dumps(
        [canonical, digest, locator, ordinal, CHUNKER_VERSION, content_hash],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def test_chunk_id_uses_canonical_json_sha256() -> None:
    assert CHUNKER_VERSION == "chunker-v2"
    identity = _identity("https://github.com/o/a.git?tab=readme")
    chunks = list(iter_chunks(identity, {"README.md": "说明"}))
    content_hash = hashlib.sha256("说明".encode("utf-8")).hexdigest()
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.document == "说明"
    assert chunk.content_hash == content_hash
    assert chunk.source_uri == "https://github.com/o/a"
    assert chunk.locator == "README.md"
    assert chunk.ordinal == 0
    assert chunk.id == _chunk_id_material(
        "https://github.com/o/a", "digest-a", "README.md", 0, content_hash
    )
    other_case = list(iter_chunks(_identity("https://github.com/o/A"), {"README.md": "说明"}))
    assert other_case[0].id != chunk.id
    assert other_case[0].source_uri == "https://github.com/o/A"
    iterator = iter_chunks(identity, {"README.md": "说明"})
    assert not isinstance(iterator, list)


def test_chunker_v1_matches_legacy_windows() -> None:
    from mo_api.storage.repo_chunking import CHUNK_OVERLAP, CHUNK_SIZE

    text = "b" * (CHUNK_SIZE + 1)
    chunks = list(iter_chunks(_identity("https://github.com/o/a"), {"f.txt": text}))
    assert [item.document for item in chunks] == _chunk_text(text)
    assert [item.ordinal for item in chunks] == [0, 1]
    assert chunks[0].document == "b" * CHUNK_SIZE
    assert chunks[1].document == "b" * (CHUNK_OVERLAP + 1)
    assert chunks[0].id != chunks[1].id
    ordered = list(
        iter_chunks(_identity("https://github.com/o/a"), {"b.md": "x", "a.md": "y"})
    )
    assert [item.locator for item in ordered] == ["b.md", "a.md"]
    assert [item.ordinal for item in ordered] == [0, 0]


def test_chunk_locator_does_not_create_directories() -> None:
    marker_dir = Path("nested-mo-t3")
    marker_file = Path("mo-t3-escape")
    assert not marker_dir.exists()
    assert not marker_file.exists()
    list(
        iter_chunks(
            _identity("https://github.com/o/a"),
            {"nested-mo-t3/README.md": "x", "../mo-t3-escape": "y"},
        )
    )
    assert not marker_dir.exists()
    assert not marker_file.exists()


def _commit_published(engine, store: TaskVectorStore, source_uri: str, candidate: CandidateIndex) -> None:
    """Set published_collection through RepoIngestRepository.complete_stage."""
    from sqlmodel import Session

    from mo_api.storage.repo_ingest_repository import RepoIngestRepository
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.tables import TaskTable

    version = store.plan_version
    if isinstance(version, bool) or not isinstance(version, int):
        raise AssertionError("store plan_version is required")
    task_id = store.task_id
    owner = "owner-t3"
    with Session(engine) as session:
        if session.get(TaskTable, task_id) is None:
            session.add(
                TaskTable(
                    id=task_id,
                    goal="t3 publish",
                    repo_urls=[source_uri],
                    paper_urls=[],
                    output_language="zh",
                    permissions={},
                    status="EXECUTING",
                )
            )
            session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=120)
    repo = RepoIngestRepository(engine)
    record = repo.get_or_create(task_id, version, source_uri, {"policy": "full"})
    claimed = repo.claim_stage(record.id, "publish", owner, "publish", "candidate")
    done = repo.complete_stage(
        record.id,
        "publish",
        owner,
        "publish",
        claimed.revision_counter,
        {
            "output_hash": candidate.chunk_manifest_hash,
            "published_collection": candidate.collection_name,
            "embedding_fingerprint": candidate.fingerprint,
        },
    )
    assert done.published_collection == candidate.collection_name
    assert done.plan_version == version
    assert done.embedding_fingerprint == candidate.fingerprint


def _assert_safe(exc: BaseException, code: str, tmp_path: Path) -> None:
    assert getattr(exc, "code", None) == code
    assert str(exc) == code
    assert exc.__cause__ is None
    message = str(exc)
    assert str(tmp_path) not in message
    assert "\\" not in message
    assert "/" not in message


def _readme_pair() -> tuple[RepoIdentity, RepoIdentity, list, list]:
    left = RepoIdentity("task-repos", 1, "https://github.com/o/a", "digest-a", None)
    right = RepoIdentity("task-repos", 1, "https://github.com/o/b", "digest-b", None)
    return (
        left,
        right,
        list(iter_chunks(left, {"README.md": "same"})),
        list(iter_chunks(right, {"README.md": "same"})),
    )


@pytest.mark.asyncio
async def test_two_repos_same_readme_stay_distinct(tmp_path: Path, engine) -> None:
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    left, right, left_chunks, right_chunks = _readme_pair()
    assert left_chunks[0].id != right_chunks[0].id
    store = TaskVectorStore(
        "task-repos", persist_dir=str(tmp_path / "chroma"), plan_version=1
    )
    clear_recorded_metrics()
    first = await store.build_candidate(
        "rec-a", left, iter(left_chunks), "../attempt-a", guard=_ALLOW
    )
    assert isinstance(first, CandidateIndex)
    assert first.expected_count == 1
    assert first.actual_count == 1
    assert first.collection_name.startswith("c")
    assert "github" not in first.collection_name
    assert "/" not in first.collection_name
    assert store.embedding_stats.requested == 1
    assert store.embedding_stats.hit == 0
    assert store.embedding_stats.computed == 1
    assert store.embedding_stats.stored == 1
    stages = [item.stage for item in recorded_metrics()]
    assert "embed" in stages
    assert "index" in stages
    published = Path(store.legacy_persist_dir) / "repo_ingest" / "published.json"
    assert not published.exists()
    with pytest.raises(RepoVectorError) as pending:
        await store.query_repo(left.source_uri, "same", 3)
    _assert_safe(pending.value, "REPO_INDEX_NOT_PUBLISHED", tmp_path)

    second = await store.build_candidate(
        "rec-b", right, iter(right_chunks), "attempt-b", guard=_ALLOW
    )
    assert second.collection_name != first.collection_name
    assert second.chunk_manifest_hash != first.chunk_manifest_hash
    assert store.embedding_stats.requested == 1
    assert store.embedding_stats.hit == 1
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0
    cache_path = Path(store.legacy_persist_dir) / "repo_ingest" / "embedding_cache.sqlite3"
    assert cache_path.is_file()
    assert not Path("attempt-a").exists()
    assert not (tmp_path / "attempt-a").exists()

    _commit_published(engine, store, left.source_uri, first)
    _commit_published(engine, store, right.source_uri, second)
    assert not published.exists()
    rows = {
        row.canonical_source_uri: row.published_collection
        for row in RepoIngestRepository(engine).list_by_task(store.task_id)
    }
    assert rows["https://github.com/o/a"] == first.collection_name
    assert rows["https://github.com/o/b"] == second.collection_name
    other_plan = TaskVectorStore(
        store.task_id, persist_dir=str(tmp_path / "chroma"), plan_version=2
    )
    with pytest.raises(RepoVectorError) as wrong_plan:
        await other_plan.query_repo(left.source_uri, "same", 1)
    _assert_safe(wrong_plan.value, "REPO_INDEX_NOT_PUBLISHED", tmp_path)
    hits_left = await store.query_repo("https://github.com/o/a.git", "same", 3)
    hits_right = await store.query_repo(right.source_uri, "same", 3)
    assert [hit.document for hit in hits_left] == ["same"]
    assert [hit.document for hit in hits_right] == ["same"]
    assert hits_left[0].source_uri == "https://github.com/o/a"
    assert hits_right[0].source_uri == "https://github.com/o/b"
    assert hits_left[0].locator == "README.md"
    assert hits_right[0].locator == "README.md"
    assert isinstance(hits_left[0].distance, float)
    assert hits_left[0].source_uri != hits_right[0].source_uri
    assert left_chunks[0].id != right_chunks[0].id
    with pytest.raises(RepoVectorError) as blocked:
        await other_plan.build_candidate(
            "rec-a", left, iter(left_chunks), "../attempt-a", guard=_ALLOW
        )
    _assert_safe(blocked.value, "CANDIDATE_ALREADY_PUBLISHED", tmp_path)
    again = await store.query_repo(left.source_uri, "same", 1)
    assert again[0].document == "same"
    assert again[0].source_uri == "https://github.com/o/a"


@pytest.mark.asyncio
async def test_source_mismatch_is_not_indexed(tmp_path: Path) -> None:
    left, _right, _left_chunks, right_chunks = _readme_pair()
    store = TaskVectorStore("task-repos", persist_dir=str(tmp_path / "chroma"))
    with pytest.raises(RepoVectorError) as exc:
        await store.build_candidate(
            "rec-a", left, iter(right_chunks), "attempt", guard=_ALLOW
        )
    _assert_safe(exc.value, "CANDIDATE_SOURCE_MISMATCH", tmp_path)
    published = Path(store.legacy_persist_dir) / "repo_ingest" / "published.json"
    assert not published.exists()


def _many_chunks(count: int) -> tuple[RepoIdentity, list]:
    identity = RepoIdentity("task-batch", 1, "https://github.com/o/batch", "digest-b", None)
    content = {f"f{index}.txt": f"body-{index}-unique" for index in range(count)}
    return identity, list(iter_chunks(identity, content))


@pytest.mark.asyncio
async def test_build_streams_batches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "mo_api.storage.vector_store.chroma_write_batch_size", lambda _client: 2
    )
    identity, chunks = _many_chunks(5)
    pulled = {"n": 0}

    def _gen():
        for chunk in chunks:
            pulled["n"] += 1
            yield chunk

    import chromadb.api.models.Collection as collection_mod

    original = collection_mod.Collection.add
    seen: list[int] = []

    def _add(self, ids, documents=None, embeddings=None, metadatas=None, **kwargs):
        seen.append(pulled["n"])
        assert documents is not None
        assert embeddings is not None
        assert len(ids) == len(documents) == len(embeddings)
        return original(
            self,
            ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
            **kwargs,
        )

    monkeypatch.setattr(collection_mod.Collection, "add", _add)
    store = TaskVectorStore("task-batch", persist_dir=str(tmp_path / "chroma"))
    candidate = await store.build_candidate("rec", identity, _gen(), "attempt-s", guard=_ALLOW)
    assert seen[0] <= 2
    assert seen == [2, 4, 5]
    assert candidate.actual_count == 5
    assert store.embedding_stats.requested == 5
    assert store.embedding_stats.computed == 5
    assert store.embedding_stats.stored == 5


@pytest.mark.asyncio
async def test_third_batch_failure_then_resume_from_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "mo_api.storage.vector_store.chroma_write_batch_size", lambda _client: 2
    )
    identity, chunks = _many_chunks(5)
    import chromadb.api.models.Collection as collection_mod

    original = collection_mod.Collection.add
    calls = {"n": 0}

    def _flaky(self, *args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("injected batch failure")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(collection_mod.Collection, "add", _flaky)
    store = TaskVectorStore("task-batch", persist_dir=str(tmp_path / "chroma"))
    with pytest.raises(RepoVectorError) as exc:
        await store.build_candidate("rec", identity, iter(chunks), "attempt-1", guard=_ALLOW)
    _assert_safe(exc.value, "CANDIDATE_BATCH_FAILED", tmp_path)
    assert "injected" not in str(exc.value)
    published = Path(store.legacy_persist_dir) / "repo_ingest" / "published.json"
    assert not published.exists()
    with pytest.raises(RepoVectorError) as pending:
        await store.query_repo(identity.source_uri, "body-0-unique", 2)
    _assert_safe(pending.value, "REPO_INDEX_NOT_PUBLISHED", tmp_path)

    monkeypatch.setattr(collection_mod.Collection, "add", original)
    clear_recorded_metrics()
    resumed = await store.build_candidate("rec", identity, iter(chunks), "attempt-1", guard=_ALLOW)
    assert resumed.actual_count == 5
    assert resumed.expected_count == 5
    assert store.embedding_stats.requested == 5
    assert store.embedding_stats.hit == 5
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0
    assert "embed" not in [item.stage for item in recorded_metrics()]
    assert "index" in [item.stage for item in recorded_metrics()]

    repeated = await store.build_candidate("rec", identity, iter(chunks), "attempt-2", guard=_ALLOW)
    assert repeated.actual_count == 5
    assert repeated.collection_name != resumed.collection_name
    assert repeated.chunk_manifest_hash == resumed.chunk_manifest_hash
    assert repeated.fingerprint == resumed.fingerprint
    assert store.embedding_stats.hit == 5
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0
    assert not published.exists()


class _FlippedFake(DeterministicFakeEmbeddingFunction):
    @staticmethod
    def name() -> str:
        return "mo_deterministic_fake_flipped"

    def __call__(self, input):
        vectors = super().__call__(input)
        return [(-row).astype(np.float32) for row in vectors]


@pytest.mark.asyncio
async def test_fingerprint_change_recomputes_and_new_collection(tmp_path: Path, engine) -> None:
    identity, chunks = _many_chunks(1)
    store = TaskVectorStore(
        "task-fp", persist_dir=str(tmp_path / "chroma"), plan_version=1
    )
    first = await store.build_candidate("rec", identity, iter(chunks), "attempt-1", guard=_ALLOW)
    _commit_published(engine, store, identity.source_uri, first)
    store._embedding_function = _FlippedFake()
    with pytest.raises(RepoVectorError) as mismatch:
        await store.query_repo(identity.source_uri, "body-0-unique", 1)
    _assert_safe(mismatch.value, "EMBEDDING_FINGERPRINT_MISMATCH", tmp_path)
    second = await store.build_candidate("rec", identity, iter(chunks), "attempt-2", guard=_ALLOW)
    assert second.fingerprint != first.fingerprint
    assert second.collection_name != first.collection_name
    assert store.embedding_stats.requested == 1
    assert store.embedding_stats.hit == 0
    assert store.embedding_stats.computed == 1
    assert store.embedding_stats.stored == 1
    _commit_published(engine, store, identity.source_uri, second)
    hits = await store.query_repo(identity.source_uri, chunks[0].document, 1)
    assert hits[0].document == chunks[0].document
    assert hits[0].source_uri == identity.source_uri
    with pytest.raises(RepoVectorError) as republish:
        await store.build_candidate("rec", identity, iter(chunks), "attempt-2", guard=_ALLOW)
    _assert_safe(republish.value, "CANDIDATE_ALREADY_PUBLISHED", tmp_path)
    hits_again = await store.query_repo(identity.source_uri, chunks[0].document, 1)
    assert hits_again[0].document == chunks[0].document


@pytest.mark.asyncio
async def test_legacy_only_query_repo_does_not_read_old_collection(tmp_path: Path) -> None:
    store = TaskVectorStore("task-legacy", persist_dir=str(tmp_path / "chroma"))
    count = await store.add_chunks(
        {"README.md": "LEGACY_MARKER"},
        source_uri="https://github.com/o/legacy",
    )
    assert count >= 1
    legacy_hits = await store.query("LEGACY_MARKER", n=3)
    assert legacy_hits
    assert legacy_hits[0]["document"] == "LEGACY_MARKER"
    assert legacy_hits[0]["source_uri"] == "https://github.com/o/legacy"
    with pytest.raises(RepoVectorError) as exc:
        await store.query_repo("https://github.com/o/legacy", "LEGACY_MARKER", 3)
    _assert_safe(exc.value, "REPO_INDEX_NOT_PUBLISHED", tmp_path)
    v2 = Path(store.v2_persist_dir)
    assert not v2.exists()


@pytest.mark.asyncio
async def test_legacy_and_candidate_coexist(tmp_path: Path, engine) -> None:
    store = TaskVectorStore(
        "task-both", persist_dir=str(tmp_path / "chroma"), plan_version=1
    )
    await store.add_chunks(
        {"README.md": "LEGACY_MARKER"},
        source_uri="https://github.com/o/both",
    )
    identity = RepoIdentity(
        "task-both", 1, "https://github.com/o/both", "digest-both", None
    )
    chunks = list(iter_chunks(identity, {"README.md": "V2_MARKER"}))
    candidate = await store.build_candidate("rec", identity, iter(chunks), "attempt-v2", guard=_ALLOW)
    _commit_published(engine, store, identity.source_uri, candidate)
    legacy_hits = await store.query("LEGACY_MARKER", n=5)
    legacy_docs = {hit["document"] for hit in legacy_hits}
    assert "LEGACY_MARKER" in legacy_docs
    assert all("V2_MARKER" not in doc for doc in legacy_docs)
    v2_hits = await store.query_repo(identity.source_uri, "V2_MARKER", 5)
    assert [hit.document for hit in v2_hits] == ["V2_MARKER"]
    assert v2_hits[0].source_uri == "https://github.com/o/both"
    assert all(hit.document != "LEGACY_MARKER" for hit in v2_hits)
    assert chunks[0].id != "README.md::0"


@pytest.mark.asyncio
async def test_query_repo_does_not_write_or_download(
    tmp_path: Path, engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    downloads: list[str] = []

    def _boom(*_args, **_kwargs):
        downloads.append("download")
        raise AssertionError("download")

    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2._download",
        _boom,
        raising=False,
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2._download_model_if_not_exists",
        _boom,
        raising=False,
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2.__init__",
        _boom,
        raising=False,
    )
    store = TaskVectorStore(
        "task-read", persist_dir=str(tmp_path / "chroma"), plan_version=1
    )
    with pytest.raises(RepoVectorError) as missing:
        await store.query_repo("https://github.com/o/a", "same", 1)
    _assert_safe(missing.value, "REPO_INDEX_NOT_PUBLISHED", tmp_path)
    assert not Path(store.v2_persist_dir).exists()

    identity = RepoIdentity("task-read", 1, "https://github.com/o/a", "digest-a", None)
    chunks = list(iter_chunks(identity, {"README.md": "same"}))
    candidate = await store.build_candidate("rec", identity, iter(chunks), "attempt-r", guard=_ALLOW)
    _commit_published(engine, store, identity.source_uri, candidate)
    published = Path(store.legacy_persist_dir) / "repo_ingest" / "published.json"
    assert not published.exists()
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    before_name = RepoIngestRepository(engine).list_by_task(store.task_id)[0].published_collection
    cache_path = Path(store.legacy_persist_dir) / "repo_ingest" / "embedding_cache.sqlite3"
    import sqlite3

    with sqlite3.connect(cache_path) as conn:
        before_rows = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]

    import chromadb.api.client as client_mod
    import chromadb.api.models.Collection as collection_mod

    creates = {"n": 0}
    adds = {"n": 0}
    original_create = client_mod.Client.create_collection
    original_get_or_create = client_mod.Client.get_or_create_collection
    original_add = collection_mod.Collection.add

    def _create(self, *args, **kwargs):
        creates["n"] += 1
        return original_create(self, *args, **kwargs)

    def _get_or_create(self, *args, **kwargs):
        creates["n"] += 1
        return original_get_or_create(self, *args, **kwargs)

    def _add(self, *args, **kwargs):
        adds["n"] += 1
        return original_add(self, *args, **kwargs)

    monkeypatch.setattr(client_mod.Client, "create_collection", _create)
    monkeypatch.setattr(client_mod.Client, "get_or_create_collection", _get_or_create)
    monkeypatch.setattr(collection_mod.Collection, "add", _add)
    hits = await store.query_repo(identity.source_uri, "same", 1)
    assert hits[0].document == "same"
    assert creates["n"] == 0
    assert adds["n"] == 0
    assert downloads == []
    assert not published.exists()
    after_name = RepoIngestRepository(engine).list_by_task(store.task_id)[0].published_collection
    assert after_name == before_name == candidate.collection_name
    with sqlite3.connect(cache_path) as conn:
        after_rows = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0]
    assert after_rows == before_rows


def test_chroma_write_batch_size_contract(tmp_path: Path) -> None:
    import chromadb

    client = chromadb.PersistentClient(path=str(tmp_path / "contract"))
    limit = client.get_max_batch_size()
    assert isinstance(limit, int)
    assert limit >= 5000
    assert chroma_write_batch_size(client) == min(512, limit)
    assert chroma_write_batch_size(client) <= 512
    assert chroma_write_batch_size(client) <= limit
    assert hasattr(client, "get_max_batch_size")


@pytest.mark.asyncio
async def test_compute_budget_blocks_recompute(tmp_path: Path) -> None:
    identity, chunks = _many_chunks(1)
    store = TaskVectorStore("task-budget", persist_dir=str(tmp_path / "chroma"))
    store.compute_budget = 0
    with pytest.raises(RepoVectorError) as exc:
        await store.build_candidate("rec", identity, iter(chunks), "attempt-b", guard=_ALLOW)
    _assert_safe(exc.value, "EMBEDDING_COMPUTE_BUDGET_EXCEEDED", tmp_path)
    assert store.embedding_stats.requested == 1
    assert store.embedding_stats.hit == 0
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0
    published = Path(store.legacy_persist_dir) / "repo_ingest" / "published.json"
    assert not published.exists()


@pytest.mark.asyncio
async def test_corrupt_cache_row_recomputed_when_budget_allows(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    identity, chunks = _many_chunks(1)
    store = TaskVectorStore("task-corrupt", persist_dir=str(tmp_path / "chroma"))
    await store.build_candidate("rec", identity, iter(chunks), "attempt-1", guard=_ALLOW)
    cache_path = Path(store.legacy_persist_dir) / "repo_ingest" / "embedding_cache.sqlite3"
    import sqlite3

    with sqlite3.connect(cache_path) as conn:
        conn.execute("UPDATE embeddings SET payload = ?", (b"not-a-vector",))
    store.compute_budget = 0
    caplog.set_level("WARNING")
    with pytest.raises(RepoVectorError) as blocked:
        await store.build_candidate("rec", identity, iter(chunks), "attempt-2", guard=_ALLOW)
    _assert_safe(blocked.value, "EMBEDDING_COMPUTE_BUDGET_EXCEEDED", tmp_path)
    assert "EMBEDDING_CACHE_CORRUPT" in caplog.text
    assert str(tmp_path) not in caplog.text
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0

    store.compute_budget = None
    repaired = await store.build_candidate("rec", identity, iter(chunks), "attempt-3", guard=_ALLOW)
    assert repaired.actual_count == 1
    assert store.embedding_stats.hit == 0
    assert store.embedding_stats.computed == 1
    assert store.embedding_stats.stored == 1
    await store.build_candidate("rec", identity, iter(chunks), "attempt-4", guard=_ALLOW)
    assert store.embedding_stats.hit == 1
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0


@pytest.mark.asyncio
async def test_lost_lease_stops_after_the_current_compute_batch(
    tmp_path: Path, engine
) -> None:
    """First real embed_documents may finish; the next compute batch must not start."""
    import threading

    from sqlmodel import Session

    from mo_api.services.repo_ingest_control import ExecutionGuard
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.tables import ExecutionLeaseTable, TaskTable
    from mo_api.tests.helpers.repo_ingest import DeterministicFakeEmbeddingFunction

    identity, chunks = _many_chunks(40)
    assert len(chunks) > 32
    task_id = "task-guard-batch"
    owner = "owner-guard"
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="guard batch",
                repo_urls=[identity.source_uri],
                paper_urls=[],
                output_language="zh",
                permissions={},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=120)

    class _BarrierEmbedder:
        def __init__(self) -> None:
            self.calls = 0
            self.lengths: list[int] = []
            self.started = threading.Event()
            self.release = threading.Event()
            self._fake = DeterministicFakeEmbeddingFunction()

        def name(self) -> str:
            return "mo_barrier_embedder"

        def get_config(self) -> dict[str, int]:
            return {"dim": 384}

        def __call__(self, texts: list[str]) -> list:
            self.calls += 1
            self.lengths.append(len(texts))
            vectors = self._fake(texts)
            if self.calls == 1:
                self.started.set()
                assert self.release.wait(15)
            return vectors

    embedder = _BarrierEmbedder()
    store = TaskVectorStore(
        task_id,
        persist_dir=str(tmp_path / "chroma"),
        embedding_function=embedder,
        plan_version=1,
    )
    guard = ExecutionGuard(task_id, 1, owner, "attempt-g")

    async def _build() -> None:
        await store.build_candidate(
            "rec", identity, iter(chunks), "attempt-g", guard=guard
        )

    build_task = asyncio.create_task(_build())
    started = await asyncio.to_thread(embedder.started.wait, 15)
    assert started is True
    with Session(engine) as session:
        row = session.get(ExecutionLeaseTable, task_id)
        assert row is not None
        row.owner_id = "other-owner"
        session.add(row)
        session.commit()
    embedder.release.set()
    with pytest.raises(RepoVectorError) as exc:
        await build_task
    _assert_safe(exc.value, "INGEST_EXECUTION_LOST", tmp_path)
    assert embedder.calls == 1
    assert embedder.lengths == [32]
    with pytest.raises(RepoVectorError) as pending:
        await store.query_repo(identity.source_uri, chunks[0].document, 1)
    _assert_safe(pending.value, "REPO_INDEX_NOT_PUBLISHED", tmp_path)
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    assert RepoIngestRepository(engine).list_by_task(task_id) == []

    with Session(engine) as session:
        row = session.get(ExecutionLeaseTable, task_id)
        assert row is not None
        row.owner_id = owner
        session.add(row)
        session.commit()
    resumed = await store.build_candidate(
        "rec", identity, iter(chunks), "attempt-g2", guard=guard
    )
    assert resumed.actual_count == len(chunks)
    assert embedder.calls == 2
    assert embedder.lengths == [32, len(chunks) - 32]
    assert store.embedding_stats.requested == len(chunks)
    assert store.embedding_stats.hit == 32
    assert store.embedding_stats.computed == len(chunks) - 32
    assert store.embedding_stats.stored == len(chunks) - 32


def test_damaged_index_is_a_gap_and_does_not_clear_the_collection() -> None:
    class _Embedder:
        fingerprint = "embed"

        def embed_query(self, text: str) -> list[float]:
            return [1.0]

    class _Collection:
        def __init__(self) -> None:
            self.deleted = False

        def count(self) -> int:
            return 3

        def query(self, **_kwargs):
            raise RuntimeError("Nothing found on disk")

        def delete(self, **_kwargs) -> None:
            self.deleted = True

    collection = _Collection()
    with pytest.raises(RepoVectorError) as caught:
        read_published_hits(
            collection,
            _Embedder(),
            text="query",
            n=2,
            canonical="https://github.com/tensorflow/tensorflow",
        )
    assert caught.value.code == "REPO_INDEX_DAMAGED"
    assert "Nothing found" not in str(caught.value)
    assert collection.deleted is False


@pytest.mark.asyncio
async def test_execution_lost_does_not_write(tmp_path: Path) -> None:
    identity, chunks = _many_chunks(1)
    class _DenyGuard:
        def checkpoint(self) -> None:
            raise RepoVectorError("INGEST_EXECUTION_LOST")

    store = TaskVectorStore("task-rights", persist_dir=str(tmp_path / "chroma"))
    with pytest.raises(RepoVectorError) as exc:
        await store.build_candidate(
            "rec", identity, iter(chunks), "attempt-x", guard=_DenyGuard()
        )
    _assert_safe(exc.value, "INGEST_EXECUTION_LOST", tmp_path)
    assert store.embedding_stats.computed == 0
    assert store.embedding_stats.stored == 0
    assert not Path(store.v2_persist_dir).exists()
    cache_path = Path(store.legacy_persist_dir) / "repo_ingest" / "embedding_cache.sqlite3"
    assert not cache_path.exists()


@pytest.mark.asyncio
async def test_add_chunks_still_labels_index_not_embed(tmp_path: Path) -> None:
    clear_recorded_metrics()
    store = TaskVectorStore("task-legacy-stage", persist_dir=str(tmp_path / "chroma"))
    count = await store.add_chunks(
        {"README.md": "project readme " * 40},
        source_uri="https://github.com/o/r",
    )
    assert count >= 1
    stages = [item.stage for item in recorded_metrics()]
    assert "split" in stages
    assert "index" in stages
    assert "embed" not in stages


def test_cache_key_changes_with_model_not_source() -> None:
    content_hash = hashlib.sha256(b"same").hexdigest()
    left = make_cache_key(
        content_hash=content_hash,
        model_weights_hash="w",
        tokenizer_hash="t",
        preprocess_version="p",
        dimension=384,
        normalization="l2",
    )
    right = make_cache_key(
        content_hash=content_hash,
        model_weights_hash="w2",
        tokenizer_hash="t",
        preprocess_version="p",
        dimension=384,
        normalization="l2",
    )
    assert left != right
    assert "github" not in left
