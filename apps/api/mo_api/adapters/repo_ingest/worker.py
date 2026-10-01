"""Fixed ingest worker. Reads one JSON request and writes one candidate file.

The process must not open the business database, build an index, call a model,
or run repository code. Git's own clone is upstream ingest, not a repo script.
Protocol bytes go to the inherited stdout dup. Library logs go to diagnostics.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from ...config import (
    REPO_INGEST_CLONE_TIMEOUT_DEFAULT,
    REPO_INGEST_CLONE_TIMEOUT_MAX,
    REPO_INGEST_CLONE_TIMEOUT_MIN,
)
from ...models.repo import RepoDigest
from ...models.validators import is_valid_github_repo_url
from ...storage.repo_snapshot_store import _canonical_bytes
from .gitingest_adapter import (
    GitingestAdapter,
    RepoIngestError,
    RepoIngestWorkerError,
)

REQUEST_KEYS = frozenset(
    {
        "v",
        "repo_url",
        "attempt_dir",
        "max_bytes",
        "include_patterns",
        "exclude_patterns",
    }
)
CANDIDATE_NAME = "candidate.json"
_DIAGNOSTICS = "diagnostics.log"
_FAKE_UPSTREAM_ENV = "MO_REPO_INGEST_FAKE_UPSTREAM"
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_MAX_REQUEST = 65_536
_DIAG_STREAMS: list[object] = []


def _safe_code(code: str) -> str:
    if _SAFE_CODE.fullmatch(code):
        return code
    return "INGEST_FAILED"


def parse_request(payload: dict) -> dict:
    """Reject commands, modules, and any write path other than the attempt dir."""
    if (
        not isinstance(payload, dict)
        or payload.get("v") != 1
        or not REQUEST_KEYS <= set(payload)
        or not set(payload) <= REQUEST_KEYS | {"deadline", "clone_timeout_seconds"}
    ):
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    repo_url = payload.get("repo_url")
    if not isinstance(repo_url, str) or not is_valid_github_repo_url(repo_url):
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    repo_url = repo_url.strip()
    attempt_raw = payload.get("attempt_dir")
    if not isinstance(attempt_raw, str) or not attempt_raw:
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    attempt = Path(attempt_raw)
    if not attempt.is_dir():
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    resolved = attempt.resolve()
    candidate = (resolved / CANDIDATE_NAME).resolve()
    if candidate.parent != resolved or not candidate.is_relative_to(resolved):
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    max_bytes = payload.get("max_bytes")
    from .worker_contract import IngestLimitError, validate_max_content_bytes

    try:
        max_bytes = validate_max_content_bytes(max_bytes)
    except IngestLimitError:
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST") from None
    patterns: dict[str, list[str]] = {}
    for key in ("include_patterns", "exclude_patterns"):
        values = payload.get(key)
        if not isinstance(values, list) or len(values) > 100:
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        cleaned: list[str] = []
        for item in values:
            if (
                not isinstance(item, str)
                or not item
                or len(item) > 200
                or "\n" in item
                or "\x00" in item
                or "," in item
            ):
                raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
            cleaned.append(item)
        patterns[key] = cleaned
    deadline = None
    if "deadline" in payload:
        raw_deadline = payload.get("deadline")
        if isinstance(raw_deadline, bool) or type(raw_deadline) not in (int, float):
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        deadline = float(raw_deadline)
    raw_clone_timeout = payload.get("clone_timeout_seconds", REPO_INGEST_CLONE_TIMEOUT_DEFAULT)
    if (
        isinstance(raw_clone_timeout, bool)
        or type(raw_clone_timeout) is not int
        or raw_clone_timeout < REPO_INGEST_CLONE_TIMEOUT_MIN
        or raw_clone_timeout > REPO_INGEST_CLONE_TIMEOUT_MAX
    ):
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    return {
        "v": 1,
        "repo_url": repo_url,
        "attempt_dir": str(resolved),
        "max_bytes": max_bytes,
        "include_patterns": patterns["include_patterns"],
        "exclude_patterns": patterns["exclude_patterns"],
        "deadline": deadline,
        "clone_timeout_seconds": raw_clone_timeout,
    }


def perform_ingest(request: dict) -> RepoDigest:
    """In-process ingest inside this child. Never calls ``ingest``.

    ``ingest`` spawns a worker when the isolated flag is on. Calling it here
    would raise ``WORKER_BAD_REQUEST`` and never read the repo.
    """
    if os.environ.get(_FAKE_UPSTREAM_ENV) == "1":
        return RepoDigest(
            summary="fake",
            tree="README.md",
            content={"README.md": "fake-ingest"},
            source_uri=request["repo_url"],
        )
    adapter = GitingestAdapter(
        max_bytes=request["max_bytes"],
        include_patterns=",".join(request["include_patterns"]),
        exclude_patterns=",".join(request["exclude_patterns"]),
    )
    return asyncio.run(
        adapter._ingest_in_process(
            request["repo_url"],
            deadline=request.get("deadline"),
            clone_timeout_seconds=int(request["clone_timeout_seconds"]),
        )
    )


def _redirect_stdio(attempt: Path) -> None:
    global _DIAG_STREAMS
    diagnostics = attempt / _DIAGNOSTICS
    descriptor = os.open(
        os.fspath(diagnostics),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        0o600,
    )
    try:
        os.dup2(descriptor, 1)
        os.dup2(descriptor, 2)
    finally:
        os.close(descriptor)
    stdout = open(1, "w", encoding="utf-8", errors="replace", closefd=False)
    stderr = open(2, "w", encoding="utf-8", errors="replace", closefd=False)
    sys.stdout = stdout
    sys.stderr = stderr
    _DIAG_STREAMS = [stdout, stderr]


def _flush_and_close_diagnostics() -> None:
    """Push block-buffered text into the diagnostics file before redaction."""
    global _DIAG_STREAMS
    for stream in list(_DIAG_STREAMS):
        try:
            stream.flush()
        except Exception:
            pass
    for fd in (1, 2):
        try:
            os.fsync(fd)
        except OSError:
            pass
    for stream in list(_DIAG_STREAMS):
        try:
            stream.close()
        except Exception:
            pass
    _DIAG_STREAMS = []


def _scrub_diagnostics(attempt: Path) -> None:
    _flush_and_close_diagnostics()
    path = attempt / _DIAGNOSTICS
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    token = os.environ.get("GITHUB_TOKEN", "")
    if token:
        text = text.replace(token, "[REDACTED]")
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    text = re.sub(r"github_pat_[A-Za-z0-9_]+", "[REDACTED]", text)
    path.write_text(text, encoding="utf-8")


def _write_protocol(protocol_fd: int, payload: dict) -> None:
    os.write(
        protocol_fd,
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
    )


def _write_candidate(attempt: Path, raw: bytes) -> None:
    target = (attempt / CANDIDATE_NAME).resolve()
    root = attempt.resolve()
    if target.parent != root or not target.is_relative_to(root):
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    temporary = attempt / f".candidate.{os.getpid()}.tmp"
    temporary.write_bytes(raw)
    os.replace(temporary, target)


def _error_code(exc: BaseException) -> str:
    if isinstance(exc, RepoIngestError):
        return _safe_code(str(getattr(exc, "code", "")))
    return "INGEST_FAILED"


def execute_payload(request: dict, ingest_fn, protocol_fd: int) -> int:
    """Run ingest after moving stdout/stderr off the protocol fd."""
    parsed = parse_request(request)
    attempt = Path(parsed["attempt_dir"])
    _redirect_stdio(attempt)
    try:
        try:
            digest = ingest_fn(parsed)
        except RepoIngestError as exc:
            _write_protocol(protocol_fd, {"v": 1, "error": _error_code(exc)})
            return 1
        except Exception:
            _write_protocol(protocol_fd, {"v": 1, "error": "INGEST_FAILED"})
            return 1
        if not isinstance(digest, RepoDigest) or not digest.content:
            _write_protocol(protocol_fd, {"v": 1, "error": "INGEST_FAILED"})
            return 1
        raw = _canonical_bytes(digest)
        _write_candidate(attempt, raw)
        ref = hashlib.sha256(raw).hexdigest()
        _write_protocol(
            protocol_fd,
            {
                "v": 1,
                "snapshot_ref": ref,
                "count": len(digest.content),
                "content_hash": ref,
            },
        )
        return 0
    finally:
        _scrub_diagnostics(attempt)


def main() -> int:
    raw = sys.stdin.buffer.read(_MAX_REQUEST + 1)
    if len(raw) > _MAX_REQUEST or not raw.strip():
        _write_protocol(1, {"v": 1, "error": "WORKER_BAD_REQUEST"})
        return 1
    try:
        request = parse_request(json.loads(raw.decode("utf-8")))
    except Exception:
        _write_protocol(1, {"v": 1, "error": "WORKER_BAD_REQUEST"})
        return 1
    protocol_fd = os.dup(1)
    try:
        return execute_payload(request, perform_ingest, protocol_fd)
    except Exception:
        _write_protocol(protocol_fd, {"v": 1, "error": "INGEST_FAILED"})
        return 1
    finally:
        os.close(protocol_fd)


if __name__ == "__main__":
    raise SystemExit(main())
