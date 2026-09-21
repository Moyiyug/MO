"""Task-scoped gzip snapshots of ``RepoDigest`` (F-004/F-009).

Layout is ``{base}/{task_id}/repo_ingest/snapshots/{digest_hash}.json.gz``.
``snapshot_ref`` is the SHA-256 of the canonical JSON bytes. Public errors are
codes only and must not include filesystem paths.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import uuid
from pathlib import Path

from pydantic import ValidationError

from ..models.repo import RepoDigest

_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_REF = re.compile(r"^[0-9a-f]{64}$")


class RepoSnapshotError(RuntimeError):
    def __init__(self, code: str) -> None:
        if code not in {"SNAPSHOT_INVALID", "SNAPSHOT_WRITE_FAILED"}:
            code = "SNAPSHOT_INVALID"
        self.code = code
        super().__init__(code)


def _canonical_bytes(digest: RepoDigest) -> bytes:
    payload = digest.model_dump(mode="json")
    return json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


class RepoSnapshotStore:
    def __init__(self, base_dir: str | Path) -> None:
        self.base_dir = Path(base_dir)

    def save(self, task_id: str, digest: RepoDigest) -> str:
        if not isinstance(digest, RepoDigest):
            try:
                digest = RepoDigest.model_validate(digest)
            except ValidationError:
                raise RepoSnapshotError("SNAPSHOT_INVALID") from None
        raw = _canonical_bytes(digest)
        snapshot_ref = hashlib.sha256(raw).hexdigest()
        path = self._snapshot_path(task_id, snapshot_ref)
        _atomic_write(path, gzip.compress(raw, mtime=0))
        return snapshot_ref

    def load(self, task_id: str, snapshot_ref: str) -> RepoDigest:
        path = self._snapshot_path(task_id, snapshot_ref)
        try:
            if not path.is_file():
                raise RepoSnapshotError("SNAPSHOT_INVALID")
            payload = gzip.decompress(path.read_bytes())
        except RepoSnapshotError:
            raise
        except Exception:
            raise RepoSnapshotError("SNAPSHOT_INVALID") from None
        if hashlib.sha256(payload).hexdigest() != snapshot_ref:
            raise RepoSnapshotError("SNAPSHOT_INVALID")
        try:
            data = json.loads(payload.decode("utf-8"))
            return RepoDigest.model_validate(data)
        except (UnicodeError, json.JSONDecodeError, ValidationError):
            raise RepoSnapshotError("SNAPSHOT_INVALID") from None

    def verify_content_hash(self, task_id: str, snapshot_ref: str) -> None:
        """Re-read the gzip and require sha256(decompress(bytes)) == ref.

        Publication must call this before marking the snapshot stage completed.
        The error code is ``SNAPSHOT_INVALID`` and does not include a path.
        """
        path = self._snapshot_path(task_id, snapshot_ref)
        try:
            if not path.is_file():
                raise RepoSnapshotError("SNAPSHOT_INVALID")
            payload = gzip.decompress(path.read_bytes())
        except RepoSnapshotError:
            raise
        except Exception:
            raise RepoSnapshotError("SNAPSHOT_INVALID") from None
        if hashlib.sha256(payload).hexdigest() != snapshot_ref:
            raise RepoSnapshotError("SNAPSHOT_INVALID")

    def _snapshot_path(self, task_id: str, snapshot_ref: str) -> Path:
        if _TASK_ID.fullmatch(task_id) is None or _REF.fullmatch(snapshot_ref) is None:
            raise RepoSnapshotError("SNAPSHOT_INVALID")
        if ".." in task_id or ".." in snapshot_ref:
            raise RepoSnapshotError("SNAPSHOT_INVALID")
        root = self.base_dir.resolve()
        target = (
            root / task_id / "repo_ingest" / "snapshots" / f"{snapshot_ref}.json.gz"
        ).resolve()
        if not target.is_relative_to(root) or target == root:
            raise RepoSnapshotError("SNAPSHOT_INVALID")
        return target


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except OSError:
        raise RepoSnapshotError("SNAPSHOT_WRITE_FAILED") from None
    finally:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
