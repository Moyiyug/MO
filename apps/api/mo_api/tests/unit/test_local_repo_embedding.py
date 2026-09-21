"""T3 local ONNX embedder and task SQLite embedding cache (F-004/F-005)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pytest

from mo_api.adapters.embeddings.local_repo_embedding import (
    DIMENSION,
    NORMALIZATION,
    PREPROCESS_VERSION,
    EmbeddingModelCacheMissing,
    EmbeddingVectorInvalid,
    LocalRepoEmbedder,
    mean_pool_and_l2_normalize,
    validate_embedding_batch,
)
from mo_api.services.repo_ingest_metrics import EMBEDDING_MODEL_CACHE_MISSING
from mo_api.storage.repo_embedding_cache import (
    EmbeddingCacheConflict,
    RepoEmbeddingCache,
    make_cache_key,
)


def test_missing_onnx_cache_raises_without_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import mo_api.adapters.embeddings.local_repo_embedding as embed_mod

    monkeypatch.setattr(
        embed_mod, "default_onnx_minilm_cache_dir", lambda: tmp_path / "empty-cache"
    )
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
    source = Path(embed_mod.__file__).read_text(encoding="utf-8")
    assert "_download_model_if_not_exists" not in source
    assert "MODEL_DOWNLOAD_URL" not in source
    assert "get_available_providers" not in source
    assert "CPUExecutionProvider" in source
    assert LocalRepoEmbedder.DIMENSION == 384
    assert DIMENSION == 384
    assert NORMALIZATION == "l2"
    assert PREPROCESS_VERSION
    with pytest.raises(EmbeddingModelCacheMissing) as exc:
        LocalRepoEmbedder()
    assert exc.value.code == EMBEDDING_MODEL_CACHE_MISSING
    assert str(exc.value) == EMBEDDING_MODEL_CACHE_MISSING
    assert exc.value.__cause__ is None
    assert str(tmp_path) not in str(exc.value)
    assert downloads == []


def test_cache_key_is_stable_json_sha256() -> None:
    key = make_cache_key(
        content_hash="c",
        model_weights_hash="w",
        tokenizer_hash="t",
        preprocess_version="p",
        dimension=384,
        normalization="l2",
    )
    raw = json.dumps(
        ["c", "w", "t", "p", 384, "l2"],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    assert key == hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _vector() -> np.ndarray:
    rng = np.random.default_rng(7)
    vector = rng.standard_normal(384).astype(np.float32)
    vector /= np.linalg.norm(vector)
    return vector


def _key(suffix: str) -> str:
    return hashlib.sha256(suffix.encode("utf-8")).hexdigest()


def test_cache_put_get_roundtrip_fp32(tmp_path: Path) -> None:
    path = tmp_path / "repo_ingest" / "embedding_cache.sqlite3"
    cache = RepoEmbeddingCache(path)
    vector = _vector()
    key = _key("one")
    assert cache.put_many([(key, vector.tolist())]) == 1
    assert cache.put_many([(key, vector.tolist())]) == 0
    found = cache.get_many([key, _key("missing")])
    assert list(found) == [key]
    got = np.asarray(found[key], dtype=np.float32)
    assert np.array_equal(got, vector)
    with sqlite3.connect(path) as conn:
        blob, payload_hash, dimension = conn.execute(
            "SELECT payload, payload_hash, dimension FROM embeddings WHERE cache_key = ?",
            (key,),
        ).fetchone()
    assert dimension == 384
    assert len(blob) == 384 * 4
    assert blob == np.asarray(vector, dtype="<f4").tobytes()
    assert payload_hash == hashlib.sha256(blob).hexdigest()
    assert path.is_file()
    assert not any(path.parent.glob("*.json"))


def test_corrupt_blob_ignored_with_safe_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cache = RepoEmbeddingCache(tmp_path / "embedding_cache.sqlite3")
    key = _key("corrupt")
    vector = _vector()
    cache.put_many([(key, vector.tolist())])
    with sqlite3.connect(cache.path) as conn:
        conn.execute(
            "UPDATE embeddings SET payload = ? WHERE cache_key = ?",
            (b"nope", key),
        )
    caplog.set_level("WARNING")
    assert cache.get_many([key]) == {}
    assert "EMBEDDING_CACHE_CORRUPT" in caplog.text
    assert str(tmp_path) not in caplog.text
    other = _vector()
    other[0] = np.float32(other[0] + 0.25)
    assert cache.put_many([(key, other.tolist())]) == 1
    repaired = np.asarray(cache.get_many([key])[key], dtype=np.float32)
    assert np.array_equal(repaired, other)


def test_conflict_does_not_overwrite(tmp_path: Path) -> None:
    cache = RepoEmbeddingCache(tmp_path / "embedding_cache.sqlite3")
    key = _key("conflict")
    original = _vector()
    changed = original.copy()
    changed[1] = np.float32(changed[1] + 0.5)
    assert cache.put_many([(key, original.tolist())]) == 1
    with pytest.raises(EmbeddingCacheConflict) as exc:
        cache.put_many([(key, changed.tolist())])
    assert exc.value.code == "EMBEDDING_CACHE_CONFLICT"
    assert str(exc.value) == "EMBEDDING_CACHE_CONFLICT"
    assert exc.value.__cause__ is None
    assert str(tmp_path) not in str(exc.value)
    kept = np.asarray(cache.get_many([key])[key], dtype=np.float32)
    assert np.array_equal(kept, original)


def test_put_many_is_one_transaction(tmp_path: Path) -> None:
    cache = RepoEmbeddingCache(tmp_path / "embedding_cache.sqlite3")
    original = _vector()
    changed = original.copy()
    changed[3] = np.float32(0.125)
    existing = _key("existing")
    fresh = _key("fresh")
    cache.put_many([(existing, original.tolist())])
    with pytest.raises(EmbeddingCacheConflict):
        cache.put_many(
            [
                (fresh, original.tolist()),
                (existing, changed.tolist()),
            ]
        )
    assert cache.get_many([fresh]) == {}
    kept = np.asarray(cache.get_many([existing])[existing], dtype=np.float32)
    assert np.array_equal(kept, original)


def test_put_rejects_nan_and_wrong_dimension(tmp_path: Path) -> None:
    cache = RepoEmbeddingCache(tmp_path / "embedding_cache.sqlite3")
    key = _key("bad")
    nan_vector = [0.0] * 384
    nan_vector[0] = float("nan")
    with pytest.raises(EmbeddingVectorInvalid):
        cache.put_many([(key, nan_vector)])
    inf_vector = [0.0] * 384
    inf_vector[0] = float("inf")
    with pytest.raises(EmbeddingVectorInvalid):
        cache.put_many([(key, inf_vector)])
    with pytest.raises(EmbeddingVectorInvalid):
        cache.put_many([(key, [0.0] * 10)])
    assert cache.get_many([key]) == {}


def test_mean_pool_matches_chroma_normalize() -> None:
    hidden = np.array([[[3.0, 4.0], [100.0, 100.0]]], dtype=np.float32)
    mask = np.array([[1, 0]], dtype=np.int64)
    out = mean_pool_and_l2_normalize(hidden, mask)
    assert out.dtype == np.float32
    assert out.shape == (1, 2)
    assert np.allclose(out[0], np.array([0.6, 0.8], dtype=np.float32))
    zeros = mean_pool_and_l2_normalize(
        np.zeros((1, 1, 2), dtype=np.float32), np.array([[1]], dtype=np.int64)
    )
    assert np.allclose(zeros, 0.0)


def test_embedding_batch_validation() -> None:
    good = np.zeros((2, 384), dtype=np.float32)
    good[0, 0] = 1.0
    validate_embedding_batch(good, count=2, dimension=384)
    with pytest.raises(EmbeddingVectorInvalid):
        validate_embedding_batch(good.astype(np.float64), count=2, dimension=384)
    bad = good.copy()
    bad[1, 1] = np.float32("nan")
    with pytest.raises(EmbeddingVectorInvalid):
        validate_embedding_batch(bad, count=2, dimension=384)
    with pytest.raises(EmbeddingVectorInvalid):
        validate_embedding_batch(good, count=1, dimension=384)
    with pytest.raises(EmbeddingVectorInvalid):
        validate_embedding_batch(good[:, :10], count=2, dimension=384)
