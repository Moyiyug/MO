"""Optional cloud embeddings for repository chunks (default off).

OpenAI-compatible ``/embeddings`` endpoint: DashScope compatible mode
(``text-embedding-v4`` / ``text-embedding-v3``), SiliconFlow (``BAAI/bge-m3``)
or any compatible gateway. Enabled with ``REPO_EMBEDDING_PROVIDER=cloud``.

Privacy: when enabled, the text of the chunks being embedded (source code and
docs of the analysed repositories) and the retrieval questions are sent to that
provider. In ``search_first`` mode only the top keyword/symbol candidates of a
question are sent, not the whole repository.

The API key is read from the environment variable named by
``repo_cloud_embedding_api_key_env``; it is never logged or stored.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from urllib.parse import urlsplit

import httpx
import numpy as np

from .local_repo_embedding import EmbeddingIdentity, EmbeddingVectorInvalid

logger = logging.getLogger(__name__)

_BATCH = 10  # DashScope compatible mode accepts at most 10 inputs per call
_MAX_CHARS = 6000


class CloudEmbeddingUnavailable(RuntimeError):
    def __init__(self, code: str = "CLOUD_EMBEDDING_UNAVAILABLE") -> None:
        self.code = code
        super().__init__(code)


class CloudRepoEmbedder:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key_env: str,
        dimensions: int,
        timeout: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.dimensions = int(dimensions)
        self._api_key_env = api_key_env
        self._timeout = timeout
        self._client = client
        host = urlsplit(self.base_url).hostname or self.base_url
        material = f"cloud:{host}:{model}:{self.dimensions}"
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
        self.fingerprint_parts = EmbeddingIdentity(
            model_weights_hash=hashlib.sha256(f"weights:{digest}".encode()).hexdigest(),
            tokenizer_hash=hashlib.sha256(f"tokenizer:{digest}".encode()).hexdigest(),
            preprocess_version=f"cloud-openai-compatible-v1:{model}",
            dimension=self.dimensions,
            normalization="l2",
        )

    @property
    def fingerprint(self) -> str:
        return self.fingerprint_parts.digest()

    def available(self) -> bool:
        return bool(os.environ.get(self._api_key_env, "").strip())

    def _post(self, texts: list[str]) -> list[list[float]]:
        key = os.environ.get(self._api_key_env, "").strip()
        if not key:
            raise CloudEmbeddingUnavailable("CLOUD_EMBEDDING_KEY_MISSING")
        payload = {
            "model": self.model,
            "input": [text[:_MAX_CHARS] or " " for text in texts],
            "dimensions": self.dimensions,
            "encoding_format": "float",
        }
        client = self._client or httpx.Client(timeout=self._timeout, trust_env=False)
        try:
            for attempt in range(3):
                try:
                    response = client.post(
                        f"{self.base_url}/embeddings",
                        json=payload,
                        headers={"Authorization": f"Bearer {key}"},
                    )
                except httpx.HTTPError:
                    if attempt == 2:
                        raise CloudEmbeddingUnavailable("CLOUD_EMBEDDING_REQUEST_FAILED") from None
                    time.sleep(1.0 + attempt)
                    continue
                if response.status_code == 429 or response.status_code >= 500:
                    if attempt == 2:
                        raise CloudEmbeddingUnavailable(f"CLOUD_EMBEDDING_HTTP_{response.status_code}")
                    time.sleep(1.0 + attempt)
                    continue
                if response.status_code >= 400:
                    raise CloudEmbeddingUnavailable(f"CLOUD_EMBEDDING_HTTP_{response.status_code}")
                data = response.json().get("data") or []
                rows = sorted(data, key=lambda item: item.get("index", 0))
                return [list(map(float, row.get("embedding") or [])) for row in rows]
        finally:
            if self._client is None:
                client.close()
        raise CloudEmbeddingUnavailable("CLOUD_EMBEDDING_REQUEST_FAILED")

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        out: list[list[float]] = []
        for start in range(0, len(texts), _BATCH):
            batch = texts[start : start + _BATCH]
            rows = self._post(batch)
            if len(rows) != len(batch):
                raise EmbeddingVectorInvalid()
            for row in rows:
                vector = np.asarray(row, dtype=np.float32)
                if vector.shape != (self.dimensions,) or not np.isfinite(vector).all():
                    raise EmbeddingVectorInvalid()
                norm = float(np.linalg.norm(vector)) or 1.0
                out.append((vector / norm).tolist())
        return out

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]


def cloud_embedder_from_settings(settings: object) -> CloudRepoEmbedder | None:
    if getattr(settings, "repo_embedding_provider", "local") != "cloud":
        return None
    return CloudRepoEmbedder(
        base_url=str(getattr(settings, "repo_cloud_embedding_base_url")),
        model=str(getattr(settings, "repo_cloud_embedding_model")),
        api_key_env=str(getattr(settings, "repo_cloud_embedding_api_key_env")),
        dimensions=int(getattr(settings, "repo_cloud_embedding_dimensions")),
    )
