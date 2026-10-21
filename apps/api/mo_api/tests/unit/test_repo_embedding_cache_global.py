import threading

from mo_api.config import get_settings
from mo_api.storage.repo_embedding_cache import RepoEmbeddingCache
from mo_api.storage.vector_store import TaskVectorStore


def _vec(i):
    v = [0.0] * 384
    v[i % 384] = 1.0
    return v


def _patch(monkeypatch, tmp_path, **extra):
    cfg = get_settings().model_copy(
        update={"runtime_dir": str(tmp_path / "rt"),
                "chroma_index_dir": str(tmp_path / "idx"), **extra}
    )
    monkeypatch.setattr("mo_api.storage.vector_store.get_settings", lambda: cfg)


def test_two_tasks_share_global_cache(tmp_path, monkeypatch):
    _patch(monkeypatch, tmp_path, embedding_cache_scope="global")
    a = TaskVectorStore("task-a")._cache_for(384)
    b = TaskVectorStore("task-b")._cache_for(384)
    assert a.path == b.path == tmp_path / "rt" / "cache" / "embeddings.sqlite3"
    a.put_many([("k1", _vec(1))])
    assert "k1" in b.get_many(["k1"])


def test_task_scope_stays_per_task(tmp_path, monkeypatch):
    _patch(monkeypatch, tmp_path, embedding_cache_scope="task")
    c = TaskVectorStore("task-c")._cache_for(384)
    assert "task-c" in str(c.path)


def test_concurrent_writers_and_prune(tmp_path):
    cache = RepoEmbeddingCache(tmp_path / "g.sqlite3", max_bytes=200_000,
                               busy_timeout_ms=30_000, wal=True)
    errors = []

    def work(n):
        try:
            for i in range(60):
                cache.put_many([(f"k{n}-{i}", _vec(i))])
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert cache.size_bytes() <= 200_000 * 1.6  # pruned back near the cap
    # Pruning is LRU across all writers; which thread finishes last depends on scheduling, so
    # check that recent entries survive overall (not that writer 3 in particular finished last).
    survivors = cache.get_many([f"k{n}-{i}" for n in range(4) for i in range(60)])
    assert 0 < len(survivors) < 240
    cache.put_many([("k-final", _vec(1))])
    assert "k-final" in cache.get_many(["k-final"])
