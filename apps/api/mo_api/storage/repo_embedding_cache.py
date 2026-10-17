"""One SQLite embedding cache per task (F-004/F-005).

Key is ``sha256`` of content hash plus model fingerprint parts. Payloads are
little-endian FP32. A verified row with a different payload is a conflict and
is not overwritten. Corrupt rows are skipped and may be replaced.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..adapters.embeddings.local_repo_embedding import EmbeddingVectorInvalid

logger = logging.getLogger(__name__)


class EmbeddingCacheConflict(RuntimeError):
    def __init__(self) -> None:
        self.code = "EMBEDDING_CACHE_CONFLICT"
        super().__init__(self.code)


@dataclass
class EmbeddingCacheStats:
    requested: int = 0
    hit: int = 0
    computed: int = 0
    stored: int = 0


def make_cache_key(
    *,
    content_hash: str,
    model_weights_hash: str,
    tokenizer_hash: str,
    preprocess_version: str,
    dimension: int,
    normalization: str,
) -> str:
    raw = json.dumps(
        [
            content_hash,
            model_weights_hash,
            tokenizer_hash,
            preprocess_version,
            dimension,
            normalization,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class RepoEmbeddingCache:
    def __init__(
        self,
        path: str | Path,
        *,
        dimension: int = 384,
        max_bytes: int | None = None,
        busy_timeout_ms: int = 2000,
        wal: bool = False,
    ) -> None:
        self.path = Path(path)
        self.dimension = dimension
        self.max_bytes = max_bytes
        self._busy_timeout_ms = int(busy_timeout_ms)
        self._wal = wal
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, isolation_level=None)
        connection.execute(f"PRAGMA busy_timeout={self._busy_timeout_ms}")
        return connection

    def _ensure_schema(self) -> None:
        with self._connect() as connection:
            if self._wal:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS embeddings (
                    cache_key TEXT PRIMARY KEY,
                    dimension INTEGER NOT NULL,
                    payload BLOB NOT NULL,
                    payload_hash TEXT NOT NULL
                )
                """
            )

    def _encode(self, vector: Sequence[float]) -> tuple[bytes, str]:
        array = np.asarray(vector, dtype="<f4")
        if array.ndim != 1 or int(array.shape[0]) != self.dimension:
            raise EmbeddingVectorInvalid()
        if not np.isfinite(array).all():
            raise EmbeddingVectorInvalid()
        blob = array.tobytes()
        if len(blob) != self.dimension * 4:
            raise EmbeddingVectorInvalid()
        return blob, hashlib.sha256(blob).hexdigest()

    def _decode(self, blob: object, dimension: int, payload_hash: str) -> np.ndarray | None:
        if dimension != self.dimension or not isinstance(blob, (bytes, bytearray, memoryview)):
            return None
        raw = bytes(blob)
        if len(raw) != self.dimension * 4:
            return None
        if hashlib.sha256(raw).hexdigest() != payload_hash:
            return None
        array = np.frombuffer(raw, dtype="<f4").copy()
        if array.shape != (self.dimension,) or not np.isfinite(array).all():
            return None
        return array

    def get_many(self, keys: Iterable[str]) -> dict[str, list[float]]:
        unique = list(dict.fromkeys(keys))
        if not unique:
            return {}
        placeholders = ",".join("?" for _ in unique)
        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT cache_key, dimension, payload, payload_hash
                FROM embeddings
                WHERE cache_key IN ({placeholders})
                """,
                unique,
            ).fetchall()
        found: dict[str, list[float]] = {}
        for key, dimension, payload, payload_hash in rows:
            vector = self._decode(payload, int(dimension), str(payload_hash))
            if vector is None:
                logger.warning("EMBEDDING_CACHE_CORRUPT")
                continue
            found[str(key)] = vector.tolist()
        return found

    def put_many(self, entries: Iterable[tuple[str, Sequence[float]]]) -> int:
        encoded: list[tuple[str, bytes, str]] = []
        for key, vector in entries:
            if not isinstance(key, str) or not key or "/" in key or "\\" in key:
                raise EmbeddingVectorInvalid()
            blob, payload_hash = self._encode(vector)
            encoded.append((key, blob, payload_hash))
        if not encoded:
            return 0
        stored = 0
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            for key, blob, payload_hash in encoded:
                row = connection.execute(
                    """
                    SELECT dimension, payload, payload_hash
                    FROM embeddings
                    WHERE cache_key = ?
                    """,
                    (key,),
                ).fetchone()
                if row is None:
                    connection.execute(
                        """
                        INSERT INTO embeddings (
                            cache_key, dimension, payload, payload_hash
                        ) VALUES (?, ?, ?, ?)
                        """,
                        (key, self.dimension, blob, payload_hash),
                    )
                    stored += 1
                    continue
                existing = self._decode(row[1], int(row[0]), str(row[2]))
                if existing is not None and str(row[2]) == payload_hash:
                    continue
                if existing is not None and np.allclose(
                    existing, np.frombuffer(blob, dtype="<f4"), atol=1e-4
                ):
                    continue  # same vector up to float noise (e.g. padding)
                if existing is not None:
                    raise EmbeddingCacheConflict()
                connection.execute(
                    """
                    UPDATE embeddings
                    SET dimension = ?, payload = ?, payload_hash = ?
                    WHERE cache_key = ?
                    """,
                    (self.dimension, blob, payload_hash, key),
                )
                stored += 1
            connection.execute("COMMIT")
        except Exception:
            try:
                connection.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            connection.close()
        if stored:
            self.prune()
        return stored

    def size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            try:
                total += Path(str(self.path) + suffix).stat().st_size
            except OSError:
                pass
        return total

    def prune(self) -> int:
        """Drop oldest rows (lowest rowid) once the file passes ``max_bytes``.

        Frees down to 80% of the cap. Returns the number of rows removed.
        """
        if not self.max_bytes or self.size_bytes() <= self.max_bytes:
            return 0
        row_size = self.dimension * 4 + 160
        connection = self._connect()
        try:
            count = int(connection.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0])
            keep = max(0, int(self.max_bytes * 0.8 / row_size))
            drop = count - keep
            if drop <= 0:
                return 0
            connection.execute(
                "DELETE FROM embeddings WHERE rowid IN "
                "(SELECT rowid FROM embeddings ORDER BY rowid LIMIT ?)",
                (drop,),
            )
            if self._wal:
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            return drop
        except sqlite3.Error:
            return 0
        finally:
            connection.close()
