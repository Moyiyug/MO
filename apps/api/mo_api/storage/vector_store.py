"""Chroma indexes per task (legacy collection plus v2 candidates)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import threading
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..adapters.embeddings.local_repo_embedding import (
    DIMENSION,
    EmbeddingIdentity,
    EmbeddingVectorInvalid,
    LocalRepoEmbedder,
    validate_embedding_batch,
)
from ..config import get_settings
from ..models.repo_ingest import (
    RepoChunk,
    RepoHit,
    RepoIdentity,
    canonical_source_uri,
)
from ..services.repo_ingest_metrics import measure_stage
from .repo_chunking import CHUNK_OVERLAP, CHUNK_SIZE, CHUNKER_VERSION, chunk_text
from .repo_embedding_cache import (
    EmbeddingCacheStats,
    RepoEmbeddingCache,
    make_cache_key,
)

logger = logging.getLogger(__name__)

_WRITE_BATCH_CAP = 5000


def _chunk_text(
    text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[str]:
    return chunk_text(text, size=size, overlap=overlap)


class RepoVectorError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class CandidateIndex:
    collection_name: str
    fingerprint: str
    expected_count: int
    actual_count: int
    chunk_manifest_hash: str


def chroma_write_batch_size(client: Any) -> int:
    limit = int(client.get_max_batch_size())
    if limit <= 0:
        raise RepoVectorError("CHROMA_BATCH_SIZE_UNSUPPORTED")
    return min(_WRITE_BATCH_CAP, limit)


def _manifest_piece(
    *,
    chunk_id: str,
    source_uri: str,
    locator: str,
    ordinal: int,
    content_hash: str,
) -> bytes:
    raw = json.dumps(
        {
            "content_hash": str(content_hash),
            "id": str(chunk_id),
            "locator": str(locator),
            "ordinal": int(ordinal),
            "source_uri": str(source_uri),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _xor(left: bytes, right: bytes) -> bytes:
    return bytes(a ^ b for a, b in zip(left, right, strict=True))


def _identity_for_function(fn: Any) -> EmbeddingIdentity:
    parts = getattr(fn, "fingerprint_parts", None)
    if isinstance(parts, EmbeddingIdentity):
        return parts
    name = fn.name() if hasattr(fn, "name") else type(fn).__name__
    config = fn.get_config() if hasattr(fn, "get_config") else {}
    material = json.dumps(
        [str(name), config],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()
    return EmbeddingIdentity(
        model_weights_hash=hashlib.sha256(f"weights:{digest}".encode("utf-8")).hexdigest(),
        tokenizer_hash=hashlib.sha256(f"tokenizer:{digest}".encode("utf-8")).hexdigest(),
        preprocess_version="deterministic-fake-v1",
        dimension=DIMENSION,
        normalization="l2",
    )


class _CallableEmbedder:
    def __init__(self, fn: Any) -> None:
        self._fn = fn
        self.fingerprint_parts = _identity_for_function(fn)

    @property
    def fingerprint(self) -> str:
        return self.fingerprint_parts.digest()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        raw = self._fn(texts)
        matrix = _stack_float32(raw)
        validate_embedding_batch(
            matrix, count=len(texts), dimension=self.fingerprint_parts.dimension
        )
        return [row.tolist() for row in matrix]

    def embed_query(self, text: str) -> list[float]:
        rows = self.embed_documents([text])
        if len(rows) != 1:
            raise EmbeddingVectorInvalid()
        return rows[0]


def _stack_float32(raw: Any) -> Any:
    import numpy as np

    rows = [np.asarray(item, dtype=np.float32) for item in raw]
    return np.stack(rows)


def _batches(chunks: Iterable[RepoChunk], size: int) -> Iterator[list[RepoChunk]]:
    batch: list[RepoChunk] = []
    for chunk in chunks:
        batch.append(chunk)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _compute_in_thread(embedder: Any, texts: list[str]) -> list[list[float]]:
    box: dict[str, object] = {}

    def _run() -> None:
        try:
            box["value"] = embedder.embed_documents(texts)
        except BaseException as exc:
            box["error"] = exc

    worker = threading.Thread(target=_run, name="repo-embed-compute")
    worker.start()
    worker.join()
    error = box.get("error")
    if error is not None:
        raise error
    value = box.get("value")
    if not isinstance(value, list):
        raise EmbeddingVectorInvalid()
    return value


class TaskVectorStore:
    """Legacy ``mo_task_*`` collection plus one v2 candidate per repo attempt."""

    def __init__(
        self,
        task_id: str,
        persist_dir: str | None = None,
        embedding_function: Any | None = None,
    ) -> None:
        self.task_id = task_id
        if persist_dir:
            base = persist_dir
        else:
            base = get_settings().chroma_index_dir
        self._persist_dir = os.path.join(base, task_id)
        self._collection_name = f"mo_task_{task_id}"
        self._embedding_function = embedding_function
        self._client: Any = None
        self._collection: Any = None
        self._v2_client: Any = None
        self._local_embedder: LocalRepoEmbedder | None = None
        self._embedding_cache: RepoEmbeddingCache | None = None
        self._publish_lock = threading.Lock()
        self.embedding_stats = EmbeddingCacheStats()

    @property
    def legacy_persist_dir(self) -> str:
        return self._persist_dir

    @property
    def v2_persist_dir(self) -> str:
        return os.path.join(self._persist_dir, "repo_ingest", "chroma")

    def _published_path(self) -> Path:
        return Path(self._persist_dir) / "repo_ingest" / "published.json"

    def _cache_path(self) -> Path:
        return Path(self._persist_dir) / "repo_ingest" / "embedding_cache.sqlite3"

    def _rights_ok(self) -> bool:
        check = getattr(self, "execution_check", None)
        if check is None:
            return True
        return bool(check())

    def _reserve_compute(self, count: int) -> None:
        if count <= 0:
            return
        budget = getattr(self, "compute_budget", None)
        if budget is None:
            return
        if not isinstance(budget, int) or budget < count:
            raise RepoVectorError("EMBEDDING_COMPUTE_BUDGET_EXCEEDED")
        self.compute_budget = budget - count

    def _embedder(self) -> Any:
        function = self._embedding_function
        if function is None:
            if self._local_embedder is None:
                self._local_embedder = LocalRepoEmbedder()
            return self._local_embedder
        return _CallableEmbedder(function)

    def _cache_for(self, dimension: int) -> RepoEmbeddingCache:
        if self._embedding_cache is None:
            self._embedding_cache = RepoEmbeddingCache(
                self._cache_path(), dimension=dimension
            )
        return self._embedding_cache

    def _v2_client_open(self, *, create: bool) -> Any:
        if self._v2_client is not None:
            return self._v2_client
        path = self.v2_persist_dir
        sqlite_path = os.path.join(path, "chroma.sqlite3")
        if not create and (not os.path.isdir(path) or not os.path.isfile(sqlite_path)):
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED")
        if create:
            os.makedirs(path, exist_ok=True)
        import chromadb

        self._v2_client = chromadb.PersistentClient(path=path)
        return self._v2_client

    def _load_published(self) -> dict[str, dict[str, Any]]:
        path = self._published_path()
        if not path.is_file():
            return {}
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED") from None
        sources = payload.get("by_source") if isinstance(payload, dict) else None
        if not isinstance(sources, dict):
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED") from None
        return sources

    def _write_published(self, sources: dict[str, dict[str, Any]]) -> None:
        path = self._published_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(
            {"by_source": sources, "version": 1},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("wb") as handle:
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise RepoVectorError("CANDIDATE_PUBLISH_FAILED") from None

    def _collection_is_published(self, name: str) -> bool:
        try:
            sources = self._load_published()
        except RepoVectorError:
            return False
        return any(
            isinstance(item, dict) and item.get("collection_name") == name
            for item in sources.values()
        )

    def _delete_collection(self, name: str) -> None:
        client = self._v2_client
        if client is None or self._collection_is_published(name):
            return
        try:
            client.delete_collection(name)
        except Exception:
            logger.warning("CANDIDATE_DISCARD_FAILED")

    def _collection_names(self, client: Any) -> set[str]:
        names: set[str] = set()
        for item in client.list_collections():
            name = getattr(item, "name", None)
            if isinstance(name, str):
                names.add(name)
        return names

    def _candidate_name(
        self,
        record_id: str,
        identity: RepoIdentity,
        canonical: str,
        attempt_id: str,
        fingerprint: str,
    ) -> str:
        raw = json.dumps(
            [
                "repo-candidate-v1",
                record_id,
                canonical,
                identity.digest_hash,
                identity.plan_version,
                attempt_id,
                fingerprint,
                CHUNKER_VERSION,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return "c" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]

    def _reset_candidate(self, client: Any, name: str, metadata: dict[str, str]) -> Any:
        if name in self._collection_names(client):
            if self._collection_is_published(name):
                raise RepoVectorError("CANDIDATE_ALREADY_PUBLISHED")
            client.delete_collection(name)
        return client.create_collection(
            name=name,
            metadata=metadata,
            embedding_function=None,
        )

    def _read_records(self, collection: Any) -> tuple[list[str], list[Any]]:
        total = int(collection.count())
        ids: list[str] = []
        metas: list[Any] = []
        offset = 0
        while offset < total:
            page = collection.get(include=["metadatas"], limit=1000, offset=offset)
            batch_ids = [str(item) for item in (page.get("ids") or [])]
            batch_metas = list(page.get("metadatas") or [])
            if not batch_ids:
                break
            ids.extend(batch_ids)
            metas.extend(batch_metas)
            offset += len(batch_ids)
            if offset > total:
                break
        return ids, metas

    def _verify(
        self,
        collection: Any,
        *,
        seen: set[str],
        expected: int,
        manifest: bytes,
    ) -> int:
        actual = int(collection.count())
        ids, metas = self._read_records(collection)
        if actual != expected or len(ids) != expected or set(ids) != seen or len(metas) != len(ids):
            raise RepoVectorError("CANDIDATE_VERIFY_FAILED")
        check = bytes(32)
        for chunk_id, meta in zip(ids, metas, strict=True):
            if not isinstance(meta, dict):
                raise RepoVectorError("CANDIDATE_VERIFY_FAILED")
            try:
                piece = _manifest_piece(
                    chunk_id=chunk_id,
                    source_uri=str(meta["source_uri"]),
                    locator=str(meta["locator"]),
                    ordinal=int(meta["ordinal"]),
                    content_hash=str(meta["content_hash"]),
                )
            except (KeyError, TypeError, ValueError):
                raise RepoVectorError("CANDIDATE_VERIFY_FAILED") from None
            check = _xor(check, piece)
        if check != manifest:
            raise RepoVectorError("CANDIDATE_VERIFY_FAILED")
        return actual

    def _build_candidate(
        self,
        record_id: str,
        identity: RepoIdentity,
        chunks: Iterable[RepoChunk],
        attempt_id: str,
    ) -> CandidateIndex:
        self.embedding_stats = EmbeddingCacheStats()
        if not self._rights_ok():
            raise RepoVectorError("INGEST_EXECUTION_LOST")
        embedder = self._embedder()
        parts: EmbeddingIdentity = embedder.fingerprint_parts
        fingerprint = str(embedder.fingerprint)
        canonical = canonical_source_uri(identity.source_uri)
        name = self._candidate_name(record_id, identity, canonical, attempt_id, fingerprint)
        if self._collection_is_published(name):
            raise RepoVectorError("CANDIDATE_ALREADY_PUBLISHED")
        created = False
        try:
            client = self._v2_client_open(create=True)
            batch_size = chroma_write_batch_size(client)
            collection = self._reset_candidate(
                client,
                name,
                {
                    "hnsw:space": "l2",
                    "source_uri": canonical,
                    "task_id": self.task_id,
                },
            )
            created = True
            seen: set[str] = set()
            manifest = bytes(32)
            expected = 0
            cache = self._cache_for(parts.dimension)
            for batch in _batches(chunks, batch_size):
                for chunk in batch:
                    if chunk.source_uri != canonical:
                        raise RepoVectorError("CANDIDATE_SOURCE_MISMATCH")
                    if chunk.id in seen:
                        raise RepoVectorError("CANDIDATE_DUPLICATE_ID")
                self.embedding_stats.requested += len(batch)
                keys = [
                    make_cache_key(
                        content_hash=chunk.content_hash,
                        model_weights_hash=parts.model_weights_hash,
                        tokenizer_hash=parts.tokenizer_hash,
                        preprocess_version=parts.preprocess_version,
                        dimension=parts.dimension,
                        normalization=parts.normalization,
                    )
                    for chunk in batch
                ]
                found = cache.get_many(keys)
                self.embedding_stats.hit += sum(1 for key in keys if key in found)
                vectors: list[list[float] | None] = [found.get(key) for key in keys]
                missing = [index for index, key in enumerate(keys) if key not in found]
                if missing:
                    self._reserve_compute(len(missing))
                    if not self._rights_ok():
                        raise RepoVectorError("INGEST_EXECUTION_LOST")
                    with measure_stage("embed"):
                        computed = _compute_in_thread(
                            embedder, [batch[index].document for index in missing]
                        )
                    if len(computed) != len(missing):
                        raise EmbeddingVectorInvalid()
                    self.embedding_stats.computed += len(missing)
                    entries: list[tuple[str, list[float]]] = []
                    for index, vector in zip(missing, computed, strict=True):
                        vectors[index] = vector
                        entries.append((keys[index], vector))
                    if not self._rights_ok():
                        raise RepoVectorError("INGEST_EXECUTION_LOST")
                    self.embedding_stats.stored += cache.put_many(entries)
                if any(vector is None for vector in vectors):
                    raise EmbeddingVectorInvalid()
                if not self._rights_ok():
                    raise RepoVectorError("INGEST_EXECUTION_LOST")
                ids: list[str] = []
                documents: list[str] = []
                metadatas: list[dict[str, Any]] = []
                embeddings: list[list[float]] = []
                for chunk, vector in zip(batch, vectors, strict=True):
                    ids.append(chunk.id)
                    documents.append(chunk.document)
                    embeddings.append(vector)  # type: ignore[arg-type]
                    metadatas.append(
                        {
                            "locator": chunk.locator,
                            "source_uri": chunk.source_uri,
                            "ordinal": int(chunk.ordinal),
                            "content_hash": chunk.content_hash,
                        }
                    )
                    seen.add(chunk.id)
                    expected += 1
                    manifest = _xor(
                        manifest,
                        _manifest_piece(
                            chunk_id=chunk.id,
                            source_uri=chunk.source_uri,
                            locator=chunk.locator,
                            ordinal=chunk.ordinal,
                            content_hash=chunk.content_hash,
                        ),
                    )
                with measure_stage("index"):
                    collection.add(
                        ids=ids,
                        documents=documents,
                        embeddings=embeddings,
                        metadatas=metadatas,
                    )
            actual = self._verify(
                collection, seen=seen, expected=expected, manifest=manifest
            )
            return CandidateIndex(
                collection_name=name,
                fingerprint=fingerprint,
                expected_count=expected,
                actual_count=actual,
                chunk_manifest_hash=manifest.hex(),
            )
        except RepoVectorError:
            if created:
                self._delete_collection(name)
            raise
        except Exception:
            if created:
                self._delete_collection(name)
            logger.warning("CANDIDATE_BATCH_FAILED")
            raise RepoVectorError("CANDIDATE_BATCH_FAILED") from None

    async def build_candidate(
        self,
        record_id: str,
        identity: RepoIdentity,
        chunks: Iterable[RepoChunk],
        attempt_id: str,
    ) -> CandidateIndex:
        return await asyncio.to_thread(
            self._build_candidate, record_id, identity, chunks, attempt_id
        )

    def _note_published(self, source_uri: str, candidate: CandidateIndex) -> None:
        canonical = canonical_source_uri(source_uri)
        with self._publish_lock:
            client = self._v2_client_open(create=False)
            try:
                collection = client.get_collection(
                    candidate.collection_name, embedding_function=None
                )
            except RepoVectorError:
                raise
            except Exception:
                raise RepoVectorError("CANDIDATE_VERIFY_FAILED") from None
            if int(collection.count()) != candidate.actual_count:
                raise RepoVectorError("CANDIDATE_VERIFY_FAILED")
            if candidate.actual_count != candidate.expected_count:
                raise RepoVectorError("CANDIDATE_VERIFY_FAILED")
            sources = self._load_published()
            sources[canonical] = {
                "actual_count": candidate.actual_count,
                "chunk_manifest_hash": candidate.chunk_manifest_hash,
                "collection_name": candidate.collection_name,
                "expected_count": candidate.expected_count,
                "fingerprint": candidate.fingerprint,
            }
            self._write_published(sources)

    async def note_published(self, source_uri: str, candidate: CandidateIndex) -> None:
        await asyncio.to_thread(self._note_published, source_uri, candidate)

    def _query_repo(self, source_uri: str, text: str, n: int) -> list[RepoHit]:
        canonical = canonical_source_uri(source_uri)
        sources = self._load_published()
        pointer = sources.get(canonical)
        if not isinstance(pointer, dict):
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED")
        name = pointer.get("collection_name")
        stored_fingerprint = pointer.get("fingerprint")
        if not isinstance(name, str) or not isinstance(stored_fingerprint, str):
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED")
        embedder = self._embedder()
        if embedder.fingerprint != stored_fingerprint:
            raise RepoVectorError("EMBEDDING_FINGERPRINT_MISMATCH")
        client = self._v2_client_open(create=False)
        try:
            collection = client.get_collection(name, embedding_function=None)
        except RepoVectorError:
            raise
        except Exception:
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED") from None
        count = int(collection.count())
        if count <= 0 or n <= 0:
            return []
        with measure_stage("embed"):
            vector = embedder.embed_query(text)
        result = collection.query(
            query_embeddings=[vector],
            n_results=min(int(n), count),
            where={"source_uri": canonical},
            include=["documents", "metadatas", "distances"],
        )
        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits: list[RepoHit] = []
        for document, meta, distance in zip(documents, metadatas, distances, strict=False):
            meta = meta or {}
            hits.append(
                RepoHit(
                    document=str(document or ""),
                    locator=str(meta.get("locator", "")),
                    source_uri=str(meta.get("source_uri", "")),
                    distance=float(distance),
                )
            )
        return hits

    async def query_repo(self, source_uri: str, text: str, n: int = 5) -> list[RepoHit]:
        return await asyncio.to_thread(self._query_repo, source_uri, text, n)

    def _ensure_collection(self) -> Any:
        if self._collection is not None:
            return self._collection
        os.makedirs(self._persist_dir, exist_ok=True)
        import chromadb

        self._client = chromadb.PersistentClient(path=self._persist_dir)
        kwargs: dict[str, Any] = {
            "name": self._collection_name,
            "metadata": {"task_id": self.task_id},
        }
        if self._embedding_function is not None:
            kwargs["embedding_function"] = self._embedding_function
        self._collection = self._client.get_or_create_collection(**kwargs)
        return self._collection

    async def add_chunks(self, content: dict[str, str], *, source_uri: str) -> int:
        """将文件内容切块写入向量库，metadata 含 locator 与 source_uri。"""

        def _add() -> int:
            collection = self._ensure_collection()
            ids: list[str] = []
            documents: list[str] = []
            metadatas: list[dict[str, str]] = []
            count = 0
            with measure_stage("split"):
                for path, file_content in content.items():
                    chunks = _chunk_text(file_content)
                    for idx, chunk in enumerate(chunks):
                        chunk_id = f"{path}::{idx}"
                        ids.append(chunk_id)
                        documents.append(chunk)
                        metadatas.append({"locator": path, "source_uri": source_uri})
                        count += 1
            if ids:
                # ChromaDB Rust 后端单批上限 5461；大仓库分批写入
                _BATCH = 5000
                with measure_stage("index"):
                    for start in range(0, len(ids), _BATCH):
                        collection.add(
                            ids=ids[start : start + _BATCH],
                            documents=documents[start : start + _BATCH],
                            metadatas=metadatas[start : start + _BATCH],
                        )
            return count

        return await asyncio.to_thread(_add)

    async def query(self, text: str, n: int = 5) -> list[dict[str, str]]:
        """检索相似块，返回 document / locator / source_uri。"""

        def _query() -> list[dict[str, str]]:
            collection = self._ensure_collection()
            if collection.count() == 0:
                return []
            result = collection.query(
                query_texts=[text], n_results=min(n, collection.count())
            )
            documents = (result.get("documents") or [[]])[0]
            metadatas = (result.get("metadatas") or [[]])[0]
            rows: list[dict[str, str]] = []
            for doc, meta in zip(documents, metadatas):
                meta = meta or {}
                rows.append(
                    {
                        "document": doc or "",
                        "locator": str(meta.get("locator", "")),
                        "source_uri": str(meta.get("source_uri", "")),
                    }
                )
            return rows

        return await asyncio.to_thread(_query)
