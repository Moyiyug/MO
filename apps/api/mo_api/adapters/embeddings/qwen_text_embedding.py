"""Qwen text-embedding (v4 / v3) over DashScope's OpenAI-compatible endpoint.

Used by PaperQA (as an ``lmi.EmbeddingModel``) and, when the user opts in, by
repository retrieval (``REPO_EMBEDDING_PROVIDER=qwen``). Text goes to an
external service, so repository use stays off by default.

The key is read from ``QWEN_API_KEY`` at call time and never logged.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

import httpx
from lmi import EmbeddingModel, EmbeddingModes

logger = logging.getLogger("mo_api.qwen_text_embedding")

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "text-embedding-v4"
DEFAULT_DIMENSION = 1024
# DashScope caps text-embedding-v3/v4 at 10 inputs per request and 8192 tokens
# per input. Chars are cut conservatively (CJK ~1 char/token).
MAX_BATCH = 10
MAX_INPUT_CHARS = 8000


class EmbeddingQuotaError(RuntimeError):
    """The account refused the call for quota reasons (e.g. free quota only)."""


def compatible_base_url(raw: str | None) -> str:
    base = (raw or "").strip().rstrip("/")
    if not base:
        return DEFAULT_BASE_URL
    if base.endswith("/compatible-mode/v1"):
        return base
    for suffix in ("/api/v1",):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return base + "/compatible-mode/v1"


def _redact(text: str) -> str:
    key = os.environ.get("QWEN_API_KEY", "")
    if key and key in text:
        text = text.replace(key, "[REDACTED]")
    return text[:300]


async def embed_texts(
    texts: list[str],
    *,
    model: str = DEFAULT_MODEL,
    dimension: int = DEFAULT_DIMENSION,
    base_url: str | None = None,
    api_key: str | None = None,
    concurrency: int = 4,
    timeout_s: float = 60.0,
    client: httpx.AsyncClient | None = None,
) -> list[list[float]]:
    """Embed ``texts`` in order. Raises EmbeddingQuotaError / RuntimeError."""
    if not texts:
        return []
    key = api_key or os.environ.get("QWEN_API_KEY", "")
    if not key:
        raise RuntimeError("QWEN_API_KEY is not set")
    url = compatible_base_url(base_url or os.environ.get("QWEN_BASE_URL")) + "/embeddings"
    batches = [texts[i : i + MAX_BATCH] for i in range(0, len(texts), MAX_BATCH)]
    results: list[list[list[float]] | None] = [None] * len(batches)
    gate = asyncio.Semaphore(max(1, concurrency))
    own = client is None
    http = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=10.0))

    async def one(index: int, batch: list[str]) -> None:
        payload: dict[str, Any] = {
            "model": model,
            "input": [(t or " ")[:MAX_INPUT_CHARS] for t in batch],
            "dimensions": dimension,
            "encoding_format": "float",
        }
        async with gate:
            for attempt in range(4):
                try:
                    response = await http.post(
                        url, json=payload, headers={"Authorization": f"Bearer {key}"}
                    )
                except httpx.HTTPError as exc:
                    if attempt == 3:
                        raise RuntimeError(f"embedding request failed: {type(exc).__name__}") from exc
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                if response.status_code == 200:
                    data = response.json().get("data") or []
                    data.sort(key=lambda row: row.get("index", 0))
                    vectors = [[float(v) for v in row.get("embedding") or []] for row in data]
                    if len(vectors) != len(batch):
                        raise RuntimeError("embedding response size mismatch")
                    results[index] = vectors
                    return
                body = _redact(response.text)
                lowered = body.lower()
                if response.status_code in (401, 403) and (
                    "quota" in lowered or "free" in lowered or "arrearage" in lowered
                ):
                    raise EmbeddingQuotaError(f"embedding quota refused: HTTP {response.status_code} {body}")
                if response.status_code in (429, 500, 502, 503) and attempt < 3:
                    await asyncio.sleep(2.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"embedding HTTP {response.status_code}: {body}")

    try:
        await asyncio.gather(*(one(i, b) for i, b in enumerate(batches)))
    finally:
        if own:
            await http.aclose()
    out: list[list[float]] = []
    for part in results:
        out.extend(part or [])
    return out


class QwenTextEmbeddingModel(EmbeddingModel):
    """lmi EmbeddingModel for PaperQA."""

    name: str = DEFAULT_MODEL
    dimension: int = DEFAULT_DIMENSION
    base_url: str | None = None
    concurrency: int = 4
    _mode: EmbeddingModes = EmbeddingModes.DOCUMENT

    def model_post_init(self, __context: Any) -> None:  # noqa: D401
        if self.ndim is None:
            self.ndim = self.dimension

    def set_mode(self, mode: EmbeddingModes) -> None:
        self._mode = mode

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await embed_texts(
            list(texts),
            model=self.name,
            dimension=self.dimension,
            base_url=self.base_url,
            concurrency=self.concurrency,
        )
