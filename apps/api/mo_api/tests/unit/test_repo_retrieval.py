"""Search-first retrieval: lexical/symbol ranking, lazy dense rerank, old collections."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from mo_api.config import get_settings
from mo_api.models.repo_ingest import RepoIdentity
from mo_api.storage import vector_store as vs
from mo_api.storage.repo_chunking import iter_chunks
from mo_api.storage.repo_retrieval import (
    LexicalHashEmbedder,
    LexicalIndex,
    defined_symbols,
    expand_query,
    lexical_fingerprint,
    split_identifier,
)
from mo_api.tests.helpers.repo_ingest import AllowExecutionGuard
from mo_api.tests.unit.test_repo_vector_store import _commit_published

URL = "https://github.com/o/ann"

FILES = {
    "README.md": "# ann\nA small approximate nearest neighbor library. Install with pip.\n",
    "ann/graph.h": (
        "class HierarchicalGraph {\n"
        "  std::vector<int> searchKnn(const float* q, size_t k) const {\n"
        "    // greedy search from the entry point down every layer\n"
        "    return searchBaseLayer(q, k);\n"
        "  }\n"
        "  void addPoint(const float* v, int label) {\n"
        "    int level = getRandomLevel(mult_);\n"
        "  }\n"
        "};\n"
    ),
    "ann/space_l2.h": "float L2Sqr(const float* a, const float* b, size_t dim) {\n  float d = 0; return d;\n}\n",
    "ann/serialize.py": "def save_index(path):\n    '''write the graph to disk'''\n    open(path, 'wb')\n\n\ndef load_index(path):\n    return path\n",
}


class _Dense:
    """Deterministic dense embedder; counts the texts it embedded."""

    def __init__(self) -> None:
        from mo_api.adapters.embeddings.local_repo_embedding import EmbeddingIdentity

        self.fingerprint_parts = EmbeddingIdentity("w" * 64, "t" * 64, "fake-dense", 384, "l2")
        self.embedded: list[str] = []
        self._hash = LexicalHashEmbedder()

    @property
    def fingerprint(self) -> str:
        return self.fingerprint_parts.digest()

    def embed_documents(self, texts):
        self.embedded.extend(texts)
        return self._hash.embed_documents(texts)

    def embed_query(self, text):
        return self._hash.embed_query(text)


@pytest.fixture
def search_first(monkeypatch, tmp_path):
    cfg = get_settings().model_copy(
        update={
            "repo_retrieval_mode": "search_first",
            "repo_retrieval_dense_rerank": True,
            "runtime_dir": str(tmp_path / "rt"),
            "chroma_index_dir": str(tmp_path / "idx"),
        }
    )
    monkeypatch.setattr(vs, "get_settings", lambda: cfg)
    return cfg


def test_identifier_split_and_glossary():
    assert split_identifier("searchKnnCloserFirst")[:3] == ["searchknncloserfirst", "search", "knn"]
    terms = dict(expand_query("k 近邻搜索怎么实现"))
    assert terms["knn"] == 0.6 and terms["search"] >= 0.6
    assert "怎么" not in terms
    assert {"searchKnn", "addPoint", "HierarchicalGraph"} <= defined_symbols(FILES["ann/graph.h"])


def test_symbol_definition_beats_mentions():
    docs = ["calls searchKnn(q) twice: searchKnn searchKnn", FILES["ann/graph.h"], FILES["README.md"]]
    index = LexicalIndex(docs, ["a.py", "ann/graph.h", "README.md"])
    hits = index.search("searchKnn", 3)
    assert hits[0].index == 1


def _store(task_id: str, tmp_path) -> vs.TaskVectorStore:
    store = vs.TaskVectorStore(task_id, persist_dir=str(tmp_path / "idx"), plan_version=1)
    # conftest injects a fake embedding function everywhere; this module tests the real default.
    store._embedding_function = None
    return store


async def _published_store(engine, tmp_path):
    identity = RepoIdentity("task-sf", 1, URL, "digest-1", None)
    chunks = list(iter_chunks(identity, FILES))
    store = _store("task-sf", tmp_path)
    candidate = await store.build_candidate("rec-1", identity, iter(chunks), "att-1", guard=AllowExecutionGuard())
    _commit_published(engine, store, URL, candidate)
    return store, candidate


@pytest.mark.asyncio
async def test_ingest_uses_hash_vectors_and_no_neural_model(search_first, engine, tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("ingest must not load the neural embedder")

    monkeypatch.setattr(vs, "LocalRepoEmbedder", boom)
    store, candidate = await _published_store(engine, tmp_path)
    assert candidate.fingerprint == lexical_fingerprint()
    assert store.embedding_stats.computed == candidate.expected_count


@pytest.mark.asyncio
async def test_query_reranks_only_candidates_and_caches(search_first, engine, tmp_path, monkeypatch):
    store, candidate = await _published_store(engine, tmp_path)
    dense = _Dense()
    store._dense = dense
    hits = await store.query_repo(URL, "图的分层搜索入口在哪里", n=2)
    assert hits and hits[0].locator.startswith("ann/graph.h")
    assert store.last_retrieval["dense"] == "reranked"
    first = len(dense.embedded)
    assert 0 < first < candidate.expected_count + 1
    # Same question again: candidate vectors come from the shared cache.
    fresh = _store("task-sf", tmp_path)
    fresh._dense = dense
    again = await fresh.query_repo(URL, "图的分层搜索入口在哪里", n=2)
    assert [h.locator for h in again] == [h.locator for h in hits]
    assert len(dense.embedded) == first
    assert fresh.embedding_stats.hit == fresh.embedding_stats.requested


@pytest.mark.asyncio
async def test_exact_symbol_question_skips_vectors(search_first, engine, tmp_path):
    store, _candidate = await _published_store(engine, tmp_path)
    dense = _Dense()
    store._dense = dense
    hits = await store.query_repo(URL, "load_index save_index", n=1)
    assert hits[0].locator.startswith("ann/serialize.py")
    assert store.last_retrieval["dense"] == "confident_lexical"
    assert dense.embedded == []


@pytest.mark.asyncio
async def test_no_dense_model_still_answers(search_first, engine, tmp_path, monkeypatch):
    store, _candidate = await _published_store(engine, tmp_path)
    from mo_api.adapters.embeddings.local_repo_embedding import EmbeddingModelCacheMissing

    def missing(*_a, **_k):
        raise EmbeddingModelCacheMissing()

    monkeypatch.setattr(vs, "LocalRepoEmbedder", missing)
    hits = await store.query_repo(URL, "L2 distance between vectors", n=1)
    assert hits[0].locator.startswith("ann/space_l2.h")
    assert store.last_retrieval["dense"] in {"unavailable", "confident_lexical"}


@pytest.mark.asyncio
async def test_dense_collections_published_before_still_query(search_first, engine, tmp_path, monkeypatch):
    dense = _Dense()
    identity = RepoIdentity("task-old", 1, URL, "digest-1", None)
    chunks = list(iter_chunks(identity, FILES))
    monkeypatch.setattr(search_first, "repo_retrieval_mode", "dense")
    old = _store("task-old", tmp_path)
    old._dense = dense
    candidate = await old.build_candidate("rec-o", identity, iter(chunks), "att-o", guard=AllowExecutionGuard())
    assert candidate.fingerprint == dense.fingerprint
    _commit_published(engine, old, URL, candidate)
    monkeypatch.setattr(search_first, "repo_retrieval_mode", "search_first")
    store = _store("task-old", tmp_path)
    store._dense = dense
    hits = await store.query_repo(URL, "save index to disk", n=2)
    assert hits  # dense path, not EMBEDDING_FINGERPRINT_MISMATCH


def test_hash_vectors_are_normalized_and_stable():
    emb = LexicalHashEmbedder()
    a = np.asarray(emb.embed_query("searchKnn layer"))
    b = np.asarray(emb.embed_documents(["searchKnn layer"])[0])
    assert np.allclose(a, b) and abs(float(np.linalg.norm(a)) - 1.0) < 1e-5
    assert emb.fingerprint == LexicalHashEmbedder().fingerprint


def test_ingest_needs_model_only_for_dense_local(search_first, monkeypatch):
    assert vs.ingest_needs_local_model() is False
    monkeypatch.setattr(search_first, "repo_retrieval_mode", "dense")
    assert vs.ingest_needs_local_model() is True
    monkeypatch.setattr(search_first, "repo_embedding_provider", "cloud")
    assert vs.ingest_needs_local_model() is False
    assert Path(search_first.runtime_dir).name == "rt"


@pytest.mark.asyncio
async def test_identical_candidates_are_embedded_once(search_first, engine, tmp_path):
    files = dict(FILES, **{"vendor/ann/graph.h": FILES["ann/graph.h"]})
    identity = RepoIdentity("task-dup", 1, URL, "digest-dup", None)
    store = _store("task-dup", tmp_path)
    candidate = await store.build_candidate(
        "rec-dup", identity, iter(list(iter_chunks(identity, files))), "att-dup", guard=AllowExecutionGuard()
    )
    _commit_published(engine, store, URL, candidate)
    dense = _Dense()
    store._dense = dense
    await store.query_repo(URL, "图的分层搜索入口在哪里", n=3)
    assert store.last_retrieval["dense"] == "reranked"
    assert len(dense.embedded) == len(set(dense.embedded))
    assert store.embedding_stats.stored == store.embedding_stats.computed
