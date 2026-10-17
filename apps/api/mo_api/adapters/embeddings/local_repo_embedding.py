"""Local MiniLM embeddings from an existing ONNX cache (F-004/F-005).

Opens the Chroma all-MiniLM-L6-v2 files already on disk. A missing cache raises
``EMBEDDING_MODEL_CACHE_MISSING``. This module never downloads weights.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ...services.repo_ingest_metrics import (
    EMBEDDING_MODEL_CACHE_MISSING,
    default_onnx_minilm_cache_dir,
    onnx_minilm_cache_present,
)

DIMENSION = 384
NORMALIZATION = "l2"
PREPROCESS_VERSION = "chroma-minilm-mean-pool-256-v1"
_MODEL_BATCH = 32
_MAX_TOKENS = 256


def resolve_embedding_threads() -> int:
    """ONNX intra-op threads. Setting 0 means auto: half the cores, at least 1."""
    try:
        from ...config import get_settings

        configured = int(getattr(get_settings(), "embedding_threads", 0))
    except Exception:
        configured = 0
    if configured > 0:
        return configured
    return max(1, (os.cpu_count() or 2) // 2)


def lower_thread_priority() -> int | None:
    """Raise niceness of the calling thread only (Linux). Returns the value set."""
    try:
        from ...config import get_settings

        nice = int(getattr(get_settings(), "embedding_nice", 0))
    except Exception:
        nice = 0
    if nice <= 0 or not hasattr(os, "setpriority"):
        return None
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), nice)
    except (OSError, AttributeError, ValueError):
        return None
    return nice


class EmbeddingModelCacheMissing(RuntimeError):
    def __init__(self) -> None:
        self.code = EMBEDDING_MODEL_CACHE_MISSING
        super().__init__(self.code)


class EmbeddingVectorInvalid(RuntimeError):
    def __init__(self) -> None:
        self.code = "EMBEDDING_VECTOR_INVALID"
        super().__init__(self.code)


@dataclass(frozen=True)
class EmbeddingIdentity:
    model_weights_hash: str
    tokenizer_hash: str
    preprocess_version: str
    dimension: int
    normalization: str

    def digest(self) -> str:
        raw = json.dumps(
            [
                self.model_weights_hash,
                self.tokenizer_hash,
                self.preprocess_version,
                self.dimension,
                self.normalization,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def mean_pool_and_l2_normalize(
    last_hidden_state: np.ndarray, attention_mask: np.ndarray
) -> np.ndarray:
    """Mean-pool with the attention mask, then L2-normalize like Chroma MiniLM."""
    hidden = np.asarray(last_hidden_state, dtype=np.float32)
    mask = np.asarray(attention_mask)
    expanded = np.broadcast_to(np.expand_dims(mask, -1), hidden.shape)
    pooled = np.sum(hidden * expanded, axis=1) / np.clip(
        expanded.sum(axis=1), a_min=1e-9, a_max=None
    )
    norms = np.linalg.norm(pooled, axis=1)
    norms[norms == 0] = 1e-12
    return (pooled / norms[:, np.newaxis]).astype(np.float32)


def validate_embedding_batch(
    vectors: np.ndarray, *, count: int, dimension: int
) -> None:
    if not isinstance(vectors, np.ndarray) or vectors.dtype != np.float32:
        raise EmbeddingVectorInvalid()
    if vectors.shape != (count, dimension):
        raise EmbeddingVectorInvalid()
    if not np.isfinite(vectors).all():
        raise EmbeddingVectorInvalid()


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


class LocalRepoEmbedder:
    """CPU ONNX MiniLM. Weights and tokenizer stay on the local cache."""

    DIMENSION = DIMENSION
    NORMALIZATION = NORMALIZATION
    PREPROCESS_VERSION = PREPROCESS_VERSION

    def __init__(self, cache_dir: Path | None = None) -> None:
        root = Path(cache_dir) if cache_dir is not None else Path(default_onnx_minilm_cache_dir())
        if not onnx_minilm_cache_present(root):
            raise EmbeddingModelCacheMissing()
        model_path = root / "onnx" / "model.onnx"
        tokenizer_path = root / "onnx" / "tokenizer.json"
        try:
            weights_hash = _sha256_file(model_path)
            tokenizer_hash = _sha256_file(tokenizer_path)
        except OSError:
            raise EmbeddingModelCacheMissing() from None
        self._model_path = model_path
        self._tokenizer_path = tokenizer_path
        self.fingerprint_parts = EmbeddingIdentity(
            model_weights_hash=weights_hash,
            tokenizer_hash=tokenizer_hash,
            preprocess_version=PREPROCESS_VERSION,
            dimension=DIMENSION,
            normalization=NORMALIZATION,
        )
        self._tokenizer: object | None = None
        self._session: object | None = None

    @property
    def fingerprint(self) -> str:
        return self.fingerprint_parts.digest()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        # Length-sorted batches keep padding small. Output order is restored.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        rows: list[np.ndarray] = []
        for start in range(0, len(order), _MODEL_BATCH):
            batch = [texts[i] for i in order[start : start + _MODEL_BATCH]]
            matrix = self._forward(batch)
            validate_embedding_batch(matrix, count=len(batch), dimension=DIMENSION)
            rows.append(matrix)
        sorted_rows = rows[0] if len(rows) == 1 else np.concatenate(rows, axis=0)
        validate_embedding_batch(sorted_rows, count=len(texts), dimension=DIMENSION)
        merged = np.empty_like(sorted_rows)
        merged[order] = sorted_rows
        return [row.tolist() for row in merged]

    def embed_query(self, text: str) -> list[float]:
        rows = self.embed_documents([text])
        if len(rows) != 1:
            raise EmbeddingVectorInvalid()
        return rows[0]

    def _tokenizer_obj(self) -> object:
        if self._tokenizer is None:
            try:
                from tokenizers import Tokenizer

                tokenizer = Tokenizer.from_file(str(self._tokenizer_path))
                tokenizer.enable_truncation(max_length=_MAX_TOKENS)
                # Pad to the longest text in the batch, not always to 256.
                tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
            except EmbeddingModelCacheMissing:
                raise
            except Exception:
                raise EmbeddingModelCacheMissing() from None
            self._tokenizer = tokenizer
        return self._tokenizer

    def _session_obj(self) -> object:
        if self._session is None:
            try:
                import onnxruntime as ort

                options = ort.SessionOptions()
                options.log_severity_level = 3
                threads = resolve_embedding_threads()
                options.intra_op_num_threads = threads
                options.inter_op_num_threads = 1
                options.graph_optimization_level = (
                    ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                )
                self._session = ort.InferenceSession(
                    str(self._model_path),
                    sess_options=options,
                    providers=["CPUExecutionProvider"],
                )
            except Exception:
                raise EmbeddingVectorInvalid() from None
        return self._session

    def _forward(self, documents: list[str]) -> np.ndarray:
        tokenizer = self._tokenizer_obj()
        session = self._session_obj()
        encoded = tokenizer.encode_batch(documents)  # type: ignore[attr-defined]
        input_ids = np.array([item.ids for item in encoded], dtype=np.int64)
        attention_mask = np.array(
            [item.attention_mask for item in encoded], dtype=np.int64
        )
        token_type_ids = np.zeros(input_ids.shape, dtype=np.int64)
        try:
            output = session.run(  # type: ignore[attr-defined]
                None,
                {
                    "input_ids": input_ids,
                    "attention_mask": attention_mask,
                    "token_type_ids": token_type_ids,
                },
            )
        except Exception:
            raise EmbeddingVectorInvalid() from None
        hidden = np.asarray(output[0], dtype=np.float32)
        return mean_pool_and_l2_normalize(hidden, attention_mask)
