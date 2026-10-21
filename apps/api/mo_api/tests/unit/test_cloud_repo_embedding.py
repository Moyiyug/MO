"""Optional cloud embedder: OpenAI-compatible payload, batching, no key leakage."""

import json

import httpx
import pytest

from mo_api.adapters.embeddings.cloud_embedding import (
    CloudEmbeddingUnavailable,
    CloudRepoEmbedder,
    cloud_embedder_from_settings,
)
from mo_api.config import get_settings


def _embedder(handler, monkeypatch, key="sk-test-123"):
    if key is None:
        monkeypatch.delenv("MO_TEST_EMBED_KEY", raising=False)
    else:
        monkeypatch.setenv("MO_TEST_EMBED_KEY", key)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return CloudRepoEmbedder(
        base_url="https://emb.example.com/v1/",
        model="text-embedding-v4",
        api_key_env="MO_TEST_EMBED_KEY",
        dimensions=4,
        client=client,
    )


def test_batches_of_ten_and_normalizes(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body)
        assert request.url == "https://emb.example.com/v1/embeddings"
        assert request.headers["authorization"] == "Bearer sk-test-123"
        assert body["model"] == "text-embedding-v4" and body["dimensions"] == 4
        data = [{"index": i, "embedding": [3.0, 4.0, 0.0, 0.0]} for i in range(len(body["input"]))][::-1]
        return httpx.Response(200, json={"data": data})

    emb = _embedder(handler, monkeypatch)
    vectors = emb.embed_documents([f"chunk {i}" for i in range(23)])
    assert [len(c["input"]) for c in calls] == [10, 10, 3]
    assert len(vectors) == 23 and abs(vectors[0][0] - 0.6) < 1e-6


def test_missing_key_and_http_errors_have_codes(monkeypatch):
    emb = _embedder(lambda r: httpx.Response(200, json={"data": []}), monkeypatch, key=None)
    assert emb.available() is False
    with pytest.raises(CloudEmbeddingUnavailable) as caught:
        emb.embed_documents(["x"])
    assert caught.value.code == "CLOUD_EMBEDDING_KEY_MISSING"

    emb = _embedder(lambda r: httpx.Response(401, json={"error": "bad key sk-test-123"}), monkeypatch)
    with pytest.raises(CloudEmbeddingUnavailable) as caught:
        emb.embed_documents(["x"])
    assert caught.value.code == "CLOUD_EMBEDDING_HTTP_401"
    assert "sk-test" not in str(caught.value)


def test_fingerprint_depends_on_model_not_key(monkeypatch):
    a = _embedder(lambda r: httpx.Response(200), monkeypatch, key="k1")
    b = _embedder(lambda r: httpx.Response(200), monkeypatch, key="k2")
    assert a.fingerprint == b.fingerprint
    c = CloudRepoEmbedder(base_url="https://emb.example.com/v1", model="bge-m3", api_key_env="X", dimensions=4)
    assert c.fingerprint != a.fingerprint


def test_default_off():
    assert get_settings().repo_embedding_provider == "local"
    assert cloud_embedder_from_settings(get_settings()) is None
