"""DashScope embedding defaults and base URL selection."""

from __future__ import annotations

import httpx
import pytest
import respx

from mo_api.adapters.embeddings.dashscope_embedding import (
    DashScopeEmbeddingModel,
    _embedding_url,
)


def test_embedding_url_defaults_and_strips_suffixes() -> None:
    assert _embedding_url(None).startswith(
        "https://dashscope.aliyuncs.com/api/v1/services/embeddings/"
    )
    assert _embedding_url("").startswith(
        "https://dashscope.aliyuncs.com/api/v1/services/embeddings/"
    )
    assert _embedding_url(
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    ).startswith("https://dashscope-intl.aliyuncs.com/api/v1/services/embeddings/")
    assert _embedding_url("https://example.test/api/v1").startswith(
        "https://example.test/api/v1/services/embeddings/"
    )


@pytest.mark.asyncio
@respx.mock
async def test_embed_uses_configured_base_url() -> None:
    route = respx.post(
        "https://example.test/api/v1/services/embeddings/"
        "multimodal-embedding/multimodal-embedding"
    ).mock(
        return_value=httpx.Response(
            200,
            json={"output": {"embeddings": [{"index": 0, "embedding": [0.1, 0.2]}]}},
        )
    )
    model = DashScopeEmbeddingModel(
        api_key="k", base_url="https://example.test", dimension=2
    )
    out = await model.embed_documents(["hi"])
    assert route.called and out == [[0.1, 0.2]]
    assert b"tongyi-embedding-vision-flash" in route.calls[0].request.content


def test_default_model_is_free_flash() -> None:
    assert DashScopeEmbeddingModel().name == "tongyi-embedding-vision-flash"
