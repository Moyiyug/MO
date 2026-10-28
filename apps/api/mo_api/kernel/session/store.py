"""Append-only JSONL session log (dsh: durable session event log).

One file per session id: ``<dir>/<session_id>.jsonl``. Each line is
``{"seq": n, "ts": t, "type": ..., "payload": {...}}``. Writes are serialized per session,
flushed and fsync'd; a torn last line (crash mid-write) is skipped on read, never fatal.
"""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Iterator

_SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")


def default_session_dir() -> Path:
    raw = os.environ.get("MO_KERNEL_SESSION_DIR")
    if raw:
        return Path(raw)
    return Path(__file__).resolve().parents[5] / "runtime" / "kernel_sessions"


class SessionStore:
    def __init__(self, directory: Path | None = None, *, fsync: bool = True) -> None:
        self.directory = Path(directory) if directory else default_session_dir()
        self.fsync = fsync
        self._locks: dict[str, threading.Lock] = {}
        self._seq: dict[str, int] = {}
        self._guard = threading.Lock()

    def path(self, session_id: str) -> Path:
        if not _SAFE_ID.match(session_id):
            raise ValueError(f"unsafe session id: {session_id!r}")
        return self.directory / f"{session_id}.jsonl"

    def _lock(self, session_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(session_id, threading.Lock())

    def append(self, session_id: str, type_: str, payload: dict[str, Any], ts: float) -> int:
        path = self.path(session_id)
        with self._lock(session_id):
            if session_id not in self._seq:
                self._seq[session_id] = sum(1 for _ in self.read(session_id))
            seq = self._seq[session_id] + 1
            line = json.dumps({"seq": seq, "ts": ts, "type": type_, "payload": payload},
                              ensure_ascii=False, default=str)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
                if self.fsync:
                    os.fsync(fh.fileno())
            self._seq[session_id] = seq
            return seq

    def read(self, session_id: str) -> Iterator[dict[str, Any]]:
        path = self.path(session_id)
        if not path.exists():
            return
        with path.open(encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    yield json.loads(raw)
                except json.JSONDecodeError:
                    continue  # torn tail line

    def exists(self, session_id: str) -> bool:
        return self.path(session_id).exists()
