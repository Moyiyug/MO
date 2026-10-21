"""Shared embedding cache: production wiring, legacy seeding, LRU pruning."""

import sqlite3
import time

from mo_api.config import get_settings
from mo_api.storage.repo_embedding_cache import RepoEmbeddingCache
from mo_api.storage.vector_store import TaskVectorStore


def _vec(i):
    v = [0.0] * 384
    v[i % 384] = 1.0
    return v


def _patch(monkeypatch, tmp_path):
    cfg = get_settings().model_copy(
        update={
            "runtime_dir": str(tmp_path / "rt"),
            "chroma_index_dir": str(tmp_path / "idx"),
            "embedding_cache_scope": "global",
        }
    )
    monkeypatch.setattr("mo_api.storage.vector_store.get_settings", lambda: cfg)
    return cfg


def test_production_factory_with_configured_dir_uses_shared_cache(tmp_path, monkeypatch):
    cfg = _patch(monkeypatch, tmp_path)
    # execution_service passes persist_dir=settings.chroma_index_dir explicitly.
    a = TaskVectorStore("task-a", persist_dir=cfg.chroma_index_dir)._cache_for(384)
    b = TaskVectorStore("task-b", persist_dir=cfg.chroma_index_dir + "/")._cache_for(384)
    assert a.path == b.path == tmp_path / "rt" / "cache" / "embeddings.sqlite3"


def test_other_explicit_dir_keeps_per_task_cache(tmp_path, monkeypatch):
    _patch(monkeypatch, tmp_path)
    c = TaskVectorStore("task-c", persist_dir=str(tmp_path / "elsewhere"))._cache_for(384)
    assert "task-c" in str(c.path)


def test_legacy_task_caches_are_imported_once(tmp_path, monkeypatch):
    cfg = _patch(monkeypatch, tmp_path)
    legacy = RepoEmbeddingCache(tmp_path / "idx" / "old-task" / "repo_ingest" / "embedding_cache.sqlite3")
    legacy.put_many([("k-old-1", _vec(1)), ("k-old-2", _vec(2))])
    shared = TaskVectorStore("new-task", persist_dir=cfg.chroma_index_dir)._cache_for(384)
    assert set(shared.get_many(["k-old-1", "k-old-2"])) == {"k-old-1", "k-old-2"}
    assert (shared.path.parent / ".legacy_task_caches_imported_v1").read_text() == "2"
    # A second store does not re-import (marker present).
    legacy.put_many([("k-old-3", _vec(3))])
    again = TaskVectorStore("new-task-2", persist_dir=cfg.chroma_index_dir)._cache_for(384)
    assert "k-old-3" not in again.get_many(["k-old-3"])


def test_old_schema_is_migrated_and_prune_is_lru(tmp_path):
    path = tmp_path / "c.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE embeddings (cache_key TEXT PRIMARY KEY, dimension INTEGER NOT NULL,"
            " payload BLOB NOT NULL, payload_hash TEXT NOT NULL)"
        )
    cache = RepoEmbeddingCache(path)
    cols = {row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(embeddings)")}
    assert "last_used" in cols
    cache.put_many([(f"k{i}", _vec(i)) for i in range(40)])
    # Make k0 the most recently used; it must survive pruning.
    with sqlite3.connect(path) as conn:
        conn.execute("UPDATE embeddings SET last_used = 1")
    cache.get_many(["k0"])
    row = sqlite3.connect(path).execute("SELECT last_used FROM embeddings WHERE cache_key='k0'").fetchone()
    assert row[0] >= int(time.time()) - 5
    cache.max_bytes = (384 * 4 + 160) * 10 * 5 // 4  # keeps ~10 rows after pruning
    import os

    real_size = cache.size_bytes
    cache.size_bytes = lambda: real_size() + 10**9  # type: ignore[method-assign]
    dropped = cache.prune()
    assert dropped > 0
    assert "k0" in cache.get_many(["k0"])
    assert os.path.exists(path)
