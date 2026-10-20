"""Chroma indexes per task (legacy collection plus v2 candidates)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..adapters.embeddings.cloud_embedding import cloud_embedder_from_settings
from ..adapters.embeddings.local_repo_embedding import (
    DIMENSION,
    EmbeddingIdentity,
    EmbeddingModelCacheMissing,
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
from .repo_retrieval import (
    LexicalHashEmbedder,
    blend,
    expand_query,
    lexical_fingerprint,
    lexical_is_confident,
    load_collection_index,
)

logger = logging.getLogger(__name__)

_WRITE_BATCH_CAP = 512


def retrieval_mode() -> str:
    mode = str(getattr(get_settings(), "repo_retrieval_mode", "search_first") or "search_first")
    return mode if mode in {"search_first", "dense"} else "search_first"


def ingest_needs_local_model() -> bool:
    """Only dense ingest with the local provider needs the ONNX MiniLM files."""
    settings = get_settings()
    return retrieval_mode() == "dense" and getattr(settings, "repo_embedding_provider", "local") == "local"
COMPUTE_BATCH = 32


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


@dataclass(frozen=True)
class CandidateView:
    """Ids already stored in a candidate collection. This is not a cache lookup."""

    ids: tuple[str, ...]
    count: int
    chunk_manifest_hash: str


def chroma_write_batch_size(client: Any) -> int:
    limit = int(client.get_max_batch_size())
    if limit < 1:
        raise RepoVectorError("CHROMA_BATCH_SIZE_UNSUPPORTED")
    return min(_WRITE_BATCH_CAP, limit)


def _checkpoint_guard(guard: Any) -> None:
    if guard is None:
        raise RepoVectorError("INGEST_EXECUTION_LOST")
    checkpoint = getattr(guard, "checkpoint", None)
    if not callable(checkpoint):
        raise RepoVectorError("INGEST_EXECUTION_LOST")
    checkpoint()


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
            from ..adapters.embeddings.local_repo_embedding import lower_thread_priority

            lower_thread_priority()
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


def read_published_hits(collection, embedder, *, text: str, n: int, canonical: str) -> list[RepoHit]:
    """Read one published collection. A broken index is a gap, not a successful empty search."""
    try:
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
    except RepoVectorError:
        raise
    except Exception:
        raise RepoVectorError("REPO_INDEX_DAMAGED") from None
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


_SEED_LOCK = threading.Lock()
_SEED_MARKER = ".legacy_task_caches_imported_v1"


def _seed_shared_cache_once(cache: RepoEmbeddingCache, index_root: Path) -> int:
    """Import the old per-task ``embedding_cache.sqlite3`` files into the shared cache.

    Runs once per runtime (marker file next to the shared cache). The task
    files are left in place; GC of task directories stays as before.
    """
    marker = cache.path.parent / _SEED_MARKER
    with _SEED_LOCK:
        if marker.exists():
            return 0
        imported = 0
        try:
            for legacy in sorted(index_root.glob("*/repo_ingest/embedding_cache.sqlite3")):
                imported += cache.import_from(legacy)
            cache.prune()
            marker.write_text(str(imported), encoding="utf-8")
        except OSError:
            logger.warning("EMBEDDING_CACHE_SEED_FAILED")
        if imported:
            logger.info("EMBEDDING_CACHE_SEEDED rows=%s", imported)
        return imported


class TaskVectorStore:
    """Legacy ``mo_task_*`` collection plus one v2 candidate per repo attempt."""

    def __init__(
        self,
        task_id: str,
        persist_dir: str | None = None,
        embedding_function: Any | None = None,
        *,
        plan_version: int | None = None,
    ) -> None:
        self.task_id = task_id
        self.plan_version = plan_version
        if persist_dir:
            base = persist_dir
        else:
            base = get_settings().chroma_index_dir
        self._persist_dir = os.path.join(base, task_id)
        # Production passes the configured index dir explicitly; only a different
        # directory (tests, tools) opts out of the shared runtime cache.
        self._explicit_persist_dir = bool(persist_dir) and os.path.abspath(
            str(persist_dir)
        ) != os.path.abspath(str(get_settings().chroma_index_dir))
        self._collection_name = f"mo_task_{task_id}"
        self._embedding_function = embedding_function
        self._client: Any = None
        self._collection: Any = None
        self._v2_client: Any = None
        self._local_embedder: LocalRepoEmbedder | None = None
        self._lexical_embedder: LexicalHashEmbedder | None = None
        self._dense: Any | None = None
        # Last search_first query: which path ran (for metrics and tests).
        self.last_retrieval: dict[str, object] = {}
        self._embedding_cache: RepoEmbeddingCache | None = None
        self.embedding_stats = EmbeddingCacheStats()
        self.embedding_events: list[dict[str, object]] | None = []
        self._compute_grant = None
        self._clock = time.monotonic

    @property
    def legacy_persist_dir(self) -> str:
        return self._persist_dir

    @property
    def v2_persist_dir(self) -> str:
        return os.path.join(self._persist_dir, "repo_ingest", "chroma")

    def _cache_path(self) -> Path:
        return Path(self._persist_dir) / "repo_ingest" / "embedding_cache.sqlite3"

    def _active_plan_version(self) -> int | None:
        version = self.plan_version
        if isinstance(version, bool) or not isinstance(version, int):
            return None
        return version

    def _published_for_source(self, canonical: str) -> tuple[str, str | None] | None:
        """Collection name and embedding fingerprint for this plan version only."""
        version = self._active_plan_version()
        if version is None:
            return None
        from sqlmodel import Session, select

        from .db import get_engine
        from .repo_ingest_tables import RepoIngestRecordTable

        with Session(get_engine()) as session:
            row = session.exec(
                select(RepoIngestRecordTable)
                .where(RepoIngestRecordTable.task_id == self.task_id)
                .where(RepoIngestRecordTable.plan_version == version)
                .where(RepoIngestRecordTable.canonical_source_uri == canonical)
            ).first()
            if row is None:
                return None
            name = row.published_collection
            if not isinstance(name, str) or not name:
                return None
            fingerprint = row.embedding_fingerprint
            if fingerprint is not None and not isinstance(fingerprint, str):
                fingerprint = None
            return name, fingerprint

    def _collection_is_committed(self, name: str) -> bool:
        """True when any plan version of this task has published this collection.

        Query does not fall back across versions. Delete must not remove a
        collection a committed row still names.
        """
        from sqlmodel import Session, select

        from .db import get_engine
        from .repo_ingest_tables import RepoIngestRecordTable

        with Session(get_engine()) as session:
            found = session.exec(
                select(RepoIngestRecordTable.id)
                .where(RepoIngestRecordTable.task_id == self.task_id)
                .where(RepoIngestRecordTable.published_collection == name)
            ).first()
        return found is not None

    def _reserve_compute(self, count: int) -> None:
        if count <= 0:
            return
        grant = self._compute_grant
        if grant is not None:
            if not grant.covers(count):
                error = RepoVectorError("EMBEDDING_COMPUTE_BUDGET_EXCEEDED")
                error.needed_chunks = count
                raise error
            grant.reserve(count)
            return
        budget = getattr(self, "compute_budget", None)
        if budget is None:
            return
        if not isinstance(budget, int) or budget < count:
            raise RepoVectorError("EMBEDDING_COMPUTE_BUDGET_EXCEEDED")
        self.compute_budget = budget - count

    def _embedder(self) -> Any:
        """The ingest-time embedder. ``search_first`` uses the lexical hash vector."""
        function = self._embedding_function
        if function is not None:
            return _CallableEmbedder(function)
        if retrieval_mode() == "search_first":
            return self._lexical()
        return self._dense_embedder(required=True)

    def _lexical(self) -> LexicalHashEmbedder:
        if self._lexical_embedder is None:
            self._lexical_embedder = LexicalHashEmbedder()
        return self._lexical_embedder

    def _dense_embedder(self, *, required: bool) -> Any | None:
        """Cloud embedder when enabled, else local MiniLM. ``None`` if unavailable and optional."""
        if self._dense is not None:
            return self._dense
        cloud = cloud_embedder_from_settings(get_settings())
        if cloud is not None:
            if cloud.available() or required:
                self._dense = cloud
                return cloud
            logger.warning("CLOUD_EMBEDDING_KEY_MISSING")
        try:
            if self._local_embedder is None:
                self._local_embedder = LocalRepoEmbedder()
            self._dense = self._local_embedder
        except EmbeddingModelCacheMissing:
            if required:
                raise
            return None
        return self._dense

    def embedding_fingerprint(self) -> str | None:
        value = getattr(self._embedder(), "fingerprint", None)
        if isinstance(value, str) and len(value) == 64:
            return value
        return None

    def read_candidate(self, name: str) -> CandidateView | None:
        """Return stored chunk ids, or None when the collection is missing.

        A warm embedding cache is not consulted and is not a reason to skip this.
        """
        if not isinstance(name, str) or not name:
            return None
        try:
            client = self._v2_client_open(create=False)
        except RepoVectorError:
            return None
        if name not in self._collection_names(client):
            return None
        try:
            collection = client.get_collection(name, embedding_function=None)
            count = int(collection.count())
            ids, metas = self._read_records(collection)
        except RepoVectorError:
            return None
        except Exception:
            return None
        if count != len(ids) or len(metas) != len(ids):
            return CandidateView(ids=tuple(ids), count=count, chunk_manifest_hash="")
        manifest = bytes(32)
        try:
            for chunk_id, meta in zip(ids, metas, strict=True):
                if not isinstance(meta, dict):
                    return CandidateView(ids=tuple(ids), count=count, chunk_manifest_hash="")
                piece = _manifest_piece(
                    chunk_id=chunk_id,
                    source_uri=str(meta["source_uri"]),
                    locator=str(meta["locator"]),
                    ordinal=int(meta["ordinal"]),
                    content_hash=str(meta["content_hash"]),
                )
                manifest = _xor(manifest, piece)
        except (KeyError, TypeError, ValueError):
            return CandidateView(ids=tuple(ids), count=count, chunk_manifest_hash="")
        return CandidateView(
            ids=tuple(ids), count=count, chunk_manifest_hash=manifest.hex()
        )

    def _global_cache_path(self) -> Path | None:
        """Shared cache path, or None when the per-task cache must be used."""
        if self._explicit_persist_dir:
            return None
        settings = get_settings()
        if getattr(settings, "embedding_cache_scope", "task") != "global":
            return None
        return Path(settings.runtime_dir) / "cache" / "embeddings.sqlite3"

    def _cache_for(self, dimension: int) -> RepoEmbeddingCache:
        if self._embedding_cache is None:
            shared = self._global_cache_path()
            if shared is not None:
                try:
                    self._embedding_cache = RepoEmbeddingCache(
                        shared,
                        dimension=dimension,
                        max_bytes=int(get_settings().embedding_cache_max_mb) * 1024 * 1024,
                        busy_timeout_ms=30_000,
                        wal=True,
                    )
                except Exception:  # fall back to the per-task cache
                    logger.warning("EMBEDDING_GLOBAL_CACHE_UNAVAILABLE")
                else:
                    _seed_shared_cache_once(self._embedding_cache, Path(self._persist_dir).parent)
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

    def _delete_collection(self, name: str) -> None:
        client = self._v2_client
        if client is None or self._collection_is_committed(name):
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
            if self._collection_is_committed(name):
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

    def _embed_compute_group(
        self,
        group: list[RepoChunk],
        *,
        embedder: Any,
        parts: EmbeddingIdentity,
        canonical: str,
        seen: set[str],
        cache: RepoEmbeddingCache,
        metric_sink: Any = None,
    ) -> list[list[float]]:
        for chunk in group:
            if chunk.source_uri != canonical:
                raise RepoVectorError("CANDIDATE_SOURCE_MISMATCH")
            if chunk.id in seen:
                raise RepoVectorError("CANDIDATE_DUPLICATE_ID")
        self.embedding_stats.requested += len(group)
        keys = [
            make_cache_key(
                content_hash=chunk.content_hash,
                model_weights_hash=parts.model_weights_hash,
                tokenizer_hash=parts.tokenizer_hash,
                preprocess_version=parts.preprocess_version,
                dimension=parts.dimension,
                normalization=parts.normalization,
            )
            for chunk in group
        ]
        started = self._clock()
        hit_n = 0
        computed_n = 0
        terminal: set[str] = set()
        try:
            found = cache.get_many(keys)
            hit_n = sum(1 for key in keys if key in found)
            self.embedding_stats.hit += hit_n
            vectors: list[list[float] | None] = [found.get(key) for key in keys]
            missing = [index for index, key in enumerate(keys) if key not in found]
            for key in keys:
                if key in found:
                    self._append_cache_event(key, "hit", cache_read_ok=True)
                    terminal.add(key)
            unique_missing: list[int] = []
            seen_missing: set[str] = set()
            for index in missing:
                key = keys[index]
                if key in seen_missing:
                    continue
                seen_missing.add(key)
                unique_missing.append(index)
            if unique_missing:
                # One embed per key, but the grant counts every source chunk.
                self._reserve_compute(len(missing))
                compute_started = self._clock() if self._compute_grant is not None else None
                texts = [group[index].document for index in unique_missing]
                if metric_sink is None:
                    with measure_stage("embed"):
                        computed = _compute_in_thread(embedder, texts)
                else:
                    computed = _compute_in_thread(embedder, texts)
                if len(computed) != len(unique_missing):
                    raise EmbeddingVectorInvalid()
                computed_n = len(unique_missing)
                self.embedding_stats.computed += computed_n
                by_key: dict[str, list[float]] = {}
                entries: list[tuple[str, list[float]]] = []
                for index, vector in zip(unique_missing, computed, strict=True):
                    by_key[keys[index]] = vector
                    entries.append((keys[index], vector))
                for index in missing:
                    vectors[index] = by_key[keys[index]]
                self.embedding_stats.stored += cache.put_many(entries)
                grant = self._compute_grant
                if grant is not None and compute_started is not None:
                    grant.add_elapsed(self._clock() - compute_started)
                    grant.commit()
                for index in unique_missing:
                    self._append_cache_event(keys[index], "computed")
                    terminal.add(keys[index])
            if any(vector is None for vector in vectors):
                raise EmbeddingVectorInvalid()
            ready: list[list[float]] = []
            for vector in vectors:
                if vector is None:
                    raise EmbeddingVectorInvalid()
                ready.append(vector)
        except BaseException as exc:
            for key in keys:
                if key not in terminal:
                    self._append_cache_event(key, "failed")
            # Approval interrupts are not a failed embed. Counts already stored stay.
            if (
                metric_sink is not None
                and getattr(exc, "code", None) != "EMBEDDING_COMPUTE_BUDGET_EXCEEDED"
            ):
                metric_sink.mark_failed("embed")
            raise
        if metric_sink is not None:
            metric_sink.record_batch(
                "embed",
                elapsed_ms=(self._clock() - started) * 1000.0,
                hit=hit_n,
                computed=computed_n,
                requested=len(group),
            )
        return ready

    def _append_cache_event(
        self, key: str, status: str, *, cache_read_ok: bool = False
    ) -> None:
        """One terminal status for a real cache key. A hit is verified only after a read."""
        events = self.embedding_events
        if not isinstance(events, list):
            return
        for event in events:
            if event.get("key") == key:
                return
        recorded: dict[str, object] = {"key": key, "status": status}
        if status == "hit":
            recorded["cache_read_ok"] = cache_read_ok is True
        events.append(recorded)

    def _build_candidate(
        self,
        record_id: str,
        identity: RepoIdentity,
        chunks: Iterable[RepoChunk],
        attempt_id: str,
        guard: Any = None,
        compute_grant: Any = None,
        clock: Any = None,
        metric_sink: Any = None,
    ) -> CandidateIndex:
        previous_grant = self._compute_grant
        previous_clock = self._clock
        self._compute_grant = compute_grant
        if clock is not None:
            self._clock = clock
        try:
            return self._build_candidate_body(
                record_id, identity, chunks, attempt_id, guard, metric_sink
            )
        finally:
            self._compute_grant = previous_grant
            self._clock = previous_clock

    def _build_candidate_body(
        self,
        record_id: str,
        identity: RepoIdentity,
        chunks: Iterable[RepoChunk],
        attempt_id: str,
        guard: Any = None,
        metric_sink: Any = None,
    ) -> CandidateIndex:
        self.embedding_stats = EmbeddingCacheStats()
        self.embedding_events = []
        _checkpoint_guard(guard)
        embedder = self._embedder()
        parts: EmbeddingIdentity = embedder.fingerprint_parts
        fingerprint = str(embedder.fingerprint)
        canonical = canonical_source_uri(identity.source_uri)
        name = self._candidate_name(record_id, identity, canonical, attempt_id, fingerprint)
        if self._collection_is_committed(name):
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
            for write_batch in _batches(chunks, batch_size):
                ids: list[str] = []
                documents: list[str] = []
                metadatas: list[dict[str, Any]] = []
                embeddings: list[list[float]] = []
                for group in _batches(write_batch, COMPUTE_BATCH):
                    _checkpoint_guard(guard)
                    vectors = self._embed_compute_group(
                        group,
                        embedder=embedder,
                        parts=parts,
                        canonical=canonical,
                        seen=seen,
                        cache=cache,
                        metric_sink=metric_sink,
                    )
                    _checkpoint_guard(guard)
                    for chunk, vector in zip(group, vectors, strict=True):
                        ids.append(chunk.id)
                        documents.append(chunk.document)
                        embeddings.append(vector)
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
                _checkpoint_guard(guard)
                if metric_sink is None:
                    with measure_stage("index"):
                        collection.add(
                            ids=ids,
                            documents=documents,
                            embeddings=embeddings,
                            metadatas=metadatas,
                        )
                else:
                    with metric_sink.measure("index", persist=True):
                        collection.add(
                            ids=ids,
                            documents=documents,
                            embeddings=embeddings,
                            metadatas=metadatas,
                        )
            if metric_sink is None:
                actual = self._verify(
                    collection, seen=seen, expected=expected, manifest=manifest
                )
            else:
                with metric_sink.measure("index", persist=True):
                    actual = self._verify(
                        collection, seen=seen, expected=expected, manifest=manifest
                    )
                metric_sink.finish_stage("embed")
                metric_sink.finish_stage("index")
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
        guard: Any = None,
        *,
        compute_grant: Any = None,
        clock: Any = None,
        metric_sink: Any = None,
    ) -> CandidateIndex:
        return await asyncio.to_thread(
            self._build_candidate,
            record_id,
            identity,
            chunks,
            attempt_id,
            guard,
            compute_grant,
            clock,
            metric_sink,
        )

    def _query_repo(self, source_uri: str, text: str, n: int) -> list[RepoHit]:
        canonical = canonical_source_uri(source_uri)
        published = self._published_for_source(canonical)
        if published is None:
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED")
        name, stored_fingerprint = published
        lexical_index = stored_fingerprint == lexical_fingerprint() and self._embedding_function is None
        if lexical_index:
            embedder: Any = self._lexical()
        elif self._embedding_function is None and retrieval_mode() == "search_first":
            # A collection published before search_first: query it with its own model.
            embedder = self._dense_embedder(required=True)
            if stored_fingerprint and embedder.fingerprint != stored_fingerprint:
                if self._local_embedder is None:
                    self._local_embedder = LocalRepoEmbedder()
                embedder = self._local_embedder
        else:
            embedder = self._embedder()
        if stored_fingerprint and embedder.fingerprint != stored_fingerprint:
            raise RepoVectorError("EMBEDDING_FINGERPRINT_MISMATCH")
        client = self._v2_client_open(create=False)
        try:
            collection = client.get_collection(name, embedding_function=None)
        except RepoVectorError:
            raise
        except Exception:
            raise RepoVectorError("REPO_INDEX_NOT_PUBLISHED") from None
        if lexical_index:
            return self._search_first_hits(collection, text=text, n=n, canonical=canonical)
        return read_published_hits(
            collection,
            embedder,
            text=text,
            n=n,
            canonical=canonical,
        )


    def _search_first_hits(self, collection: Any, *, text: str, n: int, canonical: str) -> list[RepoHit]:
        """Keyword/symbol candidates, then a lazy dense rerank of those candidates only."""
        settings = get_settings()
        started = self._clock()
        try:
            index, metas = load_collection_index(
                collection, key_root=self.v2_persist_dir, canonical=canonical
            )
        except Exception:
            raise RepoVectorError("REPO_INDEX_DAMAGED") from None
        if n <= 0 or index.n == 0:
            return []
        pool = max(int(getattr(settings, "repo_retrieval_candidates", 40)), n * 4)
        lexical = index.search(text, pool)
        info: dict[str, object] = {"mode": "search_first", "candidates": len(lexical), "dense": "skipped"}
        if not lexical:
            # Nothing matched a term: fall back to the hashed vectors (fuzzy lexical).
            info["dense"] = "fallback_hash"
            self.last_retrieval = info
            return read_published_hits(collection, self._lexical(), text=text, n=n, canonical=canonical)
        dense_scores: dict[int, float] | None = None
        want_dense = bool(getattr(settings, "repo_retrieval_dense_rerank", True))
        if want_dense and lexical_is_confident(lexical, n):
            info["dense"] = "confident_lexical"
        elif want_dense:
            dense = self._dense_embedder(required=False)
            if dense is None:
                info["dense"] = "unavailable"
            else:
                try:
                    dense_scores = self._dense_scores(dense, index, metas, lexical, text)
                    info["dense"] = "reranked"
                    info["embedded"] = self.embedding_stats.computed
                except Exception as exc:  # noqa: BLE001 - lexical order still stands
                    info["dense"] = getattr(exc, "code", "failed")
                    dense_scores = None
        ranked = blend(lexical, dense_scores, n)
        info["elapsed_ms"] = round((self._clock() - started) * 1000.0, 1)
        self.last_retrieval = info
        hits: list[RepoHit] = []
        for item in ranked:
            meta = metas[item.index]
            hits.append(
                RepoHit(
                    document=index.documents[item.index],
                    locator=str(meta.get("locator", "")),
                    source_uri=str(meta.get("source_uri", "")),
                    distance=round(1.0 - float(item.score), 6),
                )
            )
        return hits

    def _dense_scores(
        self,
        dense: Any,
        index: Any,
        metas: list[dict[str, Any]],
        lexical: list[Any],
        text: str,
    ) -> dict[int, float]:
        """Cosine of query vs candidates. Candidate vectors come from the shared cache."""
        import numpy as np

        parts: EmbeddingIdentity = dense.fingerprint_parts
        cache = self._cache_for_dense(parts.dimension)
        self.embedding_stats = EmbeddingCacheStats()
        keys: list[str] = []
        for hit in lexical:
            chash = str(metas[hit.index].get("content_hash") or "")
            if not chash:
                chash = hashlib.sha256(index.documents[hit.index].encode("utf-8")).hexdigest()
            keys.append(
                make_cache_key(
                    content_hash=chash,
                    model_weights_hash=parts.model_weights_hash,
                    tokenizer_hash=parts.tokenizer_hash,
                    preprocess_version=parts.preprocess_version,
                    dimension=parts.dimension,
                    normalization=parts.normalization,
                )
            )
        found = cache.get_many(keys)
        self.embedding_stats.requested = len(keys)
        self.embedding_stats.hit = sum(1 for key in keys if key in found)
        # Identical chunks (vendored copies, licence headers) share a key: embed once.
        missing: dict[str, int] = {}
        for i, key in enumerate(keys):
            if key not in found and key not in missing:
                missing[key] = i
        if missing:
            with measure_stage("embed"):
                computed = _compute_in_thread(
                    dense, [index.documents[lexical[i].index] for i in missing.values()]
                )
            if len(computed) != len(missing):
                raise EmbeddingVectorInvalid()
            entries = []
            for key, vector in zip(missing, computed, strict=True):
                found[key] = vector
                entries.append((key, vector))
            self.embedding_stats.computed = len(missing)
            try:
                self.embedding_stats.stored = cache.put_many(entries)
            except Exception as exc:  # noqa: BLE001 - a cache write never fails a query
                logger.warning("EMBEDDING_CACHE_WRITE_FAILED: %s", type(exc).__name__)
        expanded = " ".join(term for term, weight in expand_query(text) if weight >= 0.6)
        query_vector = np.asarray(dense.embed_query(f"{text}\n{expanded}".strip()), dtype=np.float32)
        qn = float(np.linalg.norm(query_vector)) or 1.0
        scores: dict[int, float] = {}
        for hit, key in zip(lexical, keys, strict=True):
            vector = np.asarray(found[key], dtype=np.float32)
            vn = float(np.linalg.norm(vector)) or 1.0
            scores[hit.index] = float(np.dot(query_vector, vector) / (qn * vn))
        return scores

    def _cache_for_dense(self, dimension: int) -> RepoEmbeddingCache:
        if dimension == DIMENSION:
            return self._cache_for(dimension)
        cache = self._cache_for(DIMENSION)
        return RepoEmbeddingCache(
            cache.path,
            dimension=dimension,
            max_bytes=cache.max_bytes,
            busy_timeout_ms=30_000,
            wal=cache.path.name == "embeddings.sqlite3",
        )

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
                batch_size = chroma_write_batch_size(self._client)
                with measure_stage("index"):
                    for start in range(0, len(ids), batch_size):
                        collection.add(
                            ids=ids[start : start + batch_size],
                            documents=documents[start : start + batch_size],
                            metadatas=metadatas[start : start + batch_size],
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
