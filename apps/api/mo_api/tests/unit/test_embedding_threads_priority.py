import os
import threading

import numpy as np

import mo_api.adapters.embeddings.local_repo_embedding as mod
from mo_api.config import get_settings


def _patch(monkeypatch, **kw):
    cfg = get_settings().model_copy(update=kw)
    monkeypatch.setattr("mo_api.config.get_settings", lambda: cfg)


def test_auto_threads_is_half_cores(monkeypatch):
    _patch(monkeypatch, embedding_threads=0)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    assert mod.resolve_embedding_threads() == 4
    monkeypatch.setattr(os, "cpu_count", lambda: 1)
    assert mod.resolve_embedding_threads() == 1


def test_explicit_threads(monkeypatch):
    _patch(monkeypatch, embedding_threads=3)
    assert mod.resolve_embedding_threads() == 3


def test_nice_applies_to_calling_thread_only(monkeypatch):
    _patch(monkeypatch, embedding_nice=5)
    calls = []
    monkeypatch.setattr(os, "setpriority", lambda which, who, val: calls.append((who, val)))
    assert mod.lower_thread_priority() == 5
    assert calls == [(threading.get_native_id(), 5)]
    _patch(monkeypatch, embedding_nice=0)
    assert mod.lower_thread_priority() is None


def test_length_sorted_batches_keep_input_order():
    emb = object.__new__(mod.LocalRepoEmbedder)

    def fake_forward(docs):
        out = np.zeros((len(docs), mod.DIMENSION), dtype=np.float32)
        for i, d in enumerate(docs):
            out[i, len(d) % mod.DIMENSION] = 1.0
        return out

    emb._forward = fake_forward
    texts = ["a" * n for n in (50, 3, 200, 7, 90, 1, 120, 33, 5, 9) * 5]
    got = emb.embed_documents(texts)
    for t, v in zip(texts, got):
        assert v[len(t) % mod.DIMENSION] == 1.0
