"""Preview then delete unreferenced repo-ingest leftovers.

Not registered at startup. A caller must invoke these functions.
Published snapshot refs, named candidate or published collections, and a
task with a live execution lease are kept. Snapshot files are not leftovers.
An unreferenced Chroma collection is removed with the client's delete_collection.
"""

from __future__ import annotations

import re
import shutil
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

_RETENTION = timedelta(days=7)
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SEGMENT_ID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_CODES = frozenset({"GC_PATH_OUTSIDE_ROOT", "GC_DELETE_FAILED"})


class RepoIngestGcError(RuntimeError):
    def __init__(self, code: str) -> None:
        if code not in _CODES:
            code = "GC_PATH_OUTSIDE_ROOT"
        self.code = code
        super().__init__(code)


def preview_unreferenced(root: str | Path, now: datetime) -> list[Path]:
    """List old unreferenced attempt dirs and candidate segments. Does not delete."""
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    root_resolved = root_path.resolve()
    moment = _as_utc(now)
    names, live = _load_refs(moment)
    found: list[Path] = []
    for task_dir in _task_dirs(root_resolved):
        if task_dir.name in live:
            continue
        ingest = task_dir / "repo_ingest"
        if not _real_dir(ingest, root_resolved):
            continue
        for path in _leftovers(ingest, names, root_resolved):
            if _named(path, root_resolved, names):
                continue
            if not _is_old(path, moment):
                continue
            found.append(path)
    found.sort(key=lambda item: item.as_posix())
    return found


def reap_preview(root: str | Path, preview, now: datetime) -> list[Path]:
    """Delete paths that a fresh preview still lists and that stay inside root.

    An escaping path raises ``GC_PATH_OUTSIDE_ROOT`` before any delete.
    The error code does not include a path.
    """
    root_path = Path(root)
    requested = [_require_under_root(root_path, item) for item in preview]
    fresh = {
        _require_under_root(root_path, item)
        for item in preview_unreferenced(root_path, now)
    }
    deleted: list[Path] = []
    for path in requested:
        if path not in fresh:
            continue
        _delete_under(root_path.resolve(), path)
        deleted.append(path)
    return deleted


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _load_refs(now: datetime) -> tuple[set[str], set[str]]:
    from sqlmodel import Session, select

    from . import db
    from .repo_ingest_tables import RepoIngestRecordTable
    from .tables import ExecutionLeaseTable

    names: set[str] = set()
    live: set[str] = set()
    with Session(db.get_engine()) as session:
        for row in session.exec(select(RepoIngestRecordTable)).all():
            for value in (
                row.snapshot_ref,
                row.candidate_collection,
                row.published_collection,
            ):
                if isinstance(value, str) and value:
                    names.add(value)
        for row in session.exec(select(ExecutionLeaseTable)).all():
            expires = row.expires_at
            task_id = row.task_id
            if isinstance(task_id, str) and isinstance(expires, datetime):
                if _as_utc(expires) > now:
                    live.add(task_id)
    return names, live


def _task_dirs(root: Path) -> list[Path]:
    found: list[Path] = []
    try:
        children = list(root.iterdir())
    except OSError:
        return []
    for child in children:
        if child.is_symlink() or not child.is_dir():
            continue
        if _TASK_ID.fullmatch(child.name) is None:
            continue
        resolved = _contained(root, child)
        if resolved is not None:
            found.append(resolved)
    return found


def _leftovers(ingest: Path, names: set[str], root: Path) -> list[Path]:
    found: list[Path] = []
    attempts = ingest / "attempts"
    if _real_dir(attempts, root):
        try:
            children = list(attempts.iterdir())
        except OSError:
            children = []
        for child in children:
            if child.is_symlink():
                continue
            resolved = _contained(root, child)
            if resolved is not None and (resolved.is_dir() or resolved.is_file()):
                found.append(resolved)
    chroma = ingest / "chroma"
    if _real_dir(chroma, root):
        found.extend(_unreferenced_segments(chroma, names, root))
    return found


def _unreferenced_segments(chroma_dir: Path, names: set[str], root: Path) -> list[Path]:
    sqlite_path = chroma_dir / "chroma.sqlite3"
    if not sqlite_path.is_file() or sqlite_path.is_symlink():
        return []
    try:
        connection = sqlite3.connect(str(sqlite_path))
        try:
            connection.execute("PRAGMA query_only=ON")
            rows = connection.execute(
                """
                SELECT collections.name, segments.id
                FROM collections
                JOIN segments ON segments.collection = collections.id
                WHERE segments.scope = 'VECTOR'
                """
            ).fetchall()
        finally:
            connection.close()
    except sqlite3.Error:
        return []
    chroma_resolved = chroma_dir.resolve()
    found: list[Path] = []
    for name, segment_id in rows:
        if not isinstance(name, str) or name in names:
            continue
        if not isinstance(segment_id, str) or _SEGMENT_ID.fullmatch(segment_id) is None:
            continue
        raw = chroma_dir / segment_id
        if raw.is_symlink() or not raw.is_dir():
            continue
        resolved = _contained(root, raw)
        if resolved is None or not resolved.is_relative_to(chroma_resolved):
            continue
        found.append(resolved)
    return found


def _named(path: Path, root: Path, names: set[str]) -> bool:
    if not names:
        return False
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return True
    for part in parts:
        if part in names:
            return True
        if part.endswith(".json.gz") and part[: -len(".json.gz")] in names:
            return True
    if path.is_dir():
        try:
            children = path.rglob("*")
        except OSError:
            return True
        for child in children:
            if child.is_symlink():
                continue
            if child.name in names:
                return True
            if child.name.endswith(".json.gz") and child.name[: -len(".json.gz")] in names:
                return True
    return False


def _is_old(path: Path, now: datetime) -> bool:
    newest = _newest_file_time(path)
    if newest is None:
        return False
    return newest < now - _RETENTION


def _newest_file_time(path: Path) -> datetime | None:
    if path.is_symlink():
        return None
    files: list[Path] = []
    if path.is_file():
        files = [path]
    elif path.is_dir():
        try:
            children = list(path.rglob("*"))
        except OSError:
            return None
        for child in children:
            if child.is_symlink():
                continue
            if child.is_file():
                files.append(child)
        if not files:
            files = [path]
    else:
        return None
    newest: datetime | None = None
    for item in files:
        try:
            stamp = datetime.fromtimestamp(item.stat().st_mtime, timezone.utc)
        except OSError:
            return None
        if newest is None or stamp > newest:
            newest = stamp
    return newest


def _real_dir(path: Path, root: Path) -> bool:
    if path.is_symlink() or not path.is_dir():
        return False
    return _contained(root, path) is not None


def _contained(root: Path, path: Path) -> Path | None:
    try:
        resolved = path.resolve()
    except OSError:
        return None
    root_resolved = root.resolve()
    if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
        return None
    return resolved


def _require_under_root(root: Path, raw: object) -> Path:
    if not isinstance(raw, (str, Path)):
        raise RepoIngestGcError("GC_PATH_OUTSIDE_ROOT")
    root_resolved = root.resolve()
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = root_resolved / candidate
    try:
        resolved = candidate.resolve()
    except OSError:
        raise RepoIngestGcError("GC_PATH_OUTSIDE_ROOT") from None
    if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
        raise RepoIngestGcError("GC_PATH_OUTSIDE_ROOT")
    return resolved


def _delete_under(root: Path, path: Path) -> None:
    resolved = _require_under_root(root, path)
    chroma = _segment_collection(resolved)
    if chroma is not None:
        chroma_dir, name = chroma
        _delete_chroma_collection(chroma_dir, name)
        if resolved.exists():
            _remove_tree(_require_under_root(root, resolved))
        return
    _remove_tree(resolved)


def _segment_collection(path: Path) -> tuple[Path, str] | None:
    """Map a Chroma VECTOR segment directory to its collection name."""
    if path.parent.name != "chroma" or _SEGMENT_ID.fullmatch(path.name) is None:
        return None
    sqlite_path = path.parent / "chroma.sqlite3"
    if not sqlite_path.is_file() or sqlite_path.is_symlink():
        return None
    try:
        connection = sqlite3.connect(str(sqlite_path))
        try:
            connection.execute("PRAGMA query_only=ON")
            row = connection.execute(
                """
                SELECT collections.name
                FROM collections
                JOIN segments ON segments.collection = collections.id
                WHERE segments.id = ? AND segments.scope = 'VECTOR'
                """,
                (path.name,),
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return None
    if row is None or not isinstance(row[0], str) or not row[0]:
        return None
    return path.parent, row[0]


def _delete_chroma_collection(chroma_dir: Path, name: str) -> None:
    """Remove the collection row and its segments. Does not report a path."""
    import chromadb

    client = chromadb.PersistentClient(path=str(chroma_dir))
    try:
        client.delete_collection(name)
    except Exception:
        raise RepoIngestGcError("GC_DELETE_FAILED") from None
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass


def _remove_tree(path: Path) -> None:
    try:
        if path.is_symlink():
            path.unlink()
            return
        if path.is_dir():
            shutil.rmtree(path)
            return
        if path.exists():
            path.unlink()
    except OSError:
        raise RepoIngestGcError("GC_DELETE_FAILED") from None
