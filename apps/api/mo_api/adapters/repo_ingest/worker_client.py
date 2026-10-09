"""Parent side of the isolated ingest worker (F-004/R-004).

Spawns ``sys.executable -m mo_api.adapters.repo_ingest.worker`` with
``shell=False``. The child environment is a whitelist, not a copy of
the parent.
On Windows the child is placed in a job so terminate/kill covers that
process tree and no other job. ``ISOLATED_WORKER_ENABLED`` stays off:
the legacy in-process adapter remains the default until a caller opts in.
``MAX_INFLIGHT`` stays 1; this client does not grow a clone pool.
"""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

from pydantic import ValidationError

from ...models.repo import RepoDigest
from ...models.validators import is_valid_github_repo_url
from ...storage.repo_snapshot_store import (
    RepoSnapshotError,
    RepoSnapshotStore,
    _canonical_bytes,
)
from .gitingest_adapter import RepoIngestWorkerError

ISOLATED_WORKER_ENABLED = False
MAX_INFLIGHT = 1
WORKER_MODULE = "mo_api.adapters.repo_ingest.worker"
_WORKER_FLAG_ENV = "MO_REPO_INGEST_ISOLATED_WORKER"
_DIAGNOSTICS_NAME = "diagnostics.log"
_CREATE_NO_WINDOW = 0x08000000
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_GRACE_SECONDS = 0.3
_SNAPSHOT_KEYS = frozenset({"max_bytes", "include_patterns", "exclude_patterns"})
_RESULT_KEYS = frozenset({"v", "snapshot_ref", "count", "content_hash"})
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_GIT_OVERRIDES = {
    "GIT_SSL_BACKEND": "openssl",
    "GIT_LFS_SKIP_SMUDGE": "1",
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.longpaths",
    "GIT_CONFIG_VALUE_0": "true",
}
# Parent names the child may see. Anything else stays in the parent.
_CHILD_ENV_KEYS = (
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "SYSTEMDRIVE",
    "TEMP",
    "TMP",
    "PATH",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
    "CURL_CA_BUNDLE",
    "GIT_SSL_CAINFO",
)

_KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True) if sys.platform == "win32" else None


class _BasicLimit(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint64)] * 6


class _ExtendedLimit(ctypes.Structure):
    _fields_ = [
        ("Basic", _BasicLimit),
        ("Io", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


if _KERNEL32 is not None:
    _KERNEL32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _KERNEL32.CreateJobObjectW.restype = wintypes.HANDLE
    _KERNEL32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _KERNEL32.SetInformationJobObject.restype = wintypes.BOOL
    _KERNEL32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _KERNEL32.AssignProcessToJobObject.restype = wintypes.BOOL
    _KERNEL32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _KERNEL32.TerminateJobObject.restype = wintypes.BOOL
    _KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
    _KERNEL32.CloseHandle.restype = wintypes.BOOL


def _kill_posix_group(proc) -> None:
    """POSIX twin of the Windows job kill: SIGKILL the worker's own session."""
    if sys.platform == "win32":
        return
    pid = getattr(proc, "pid", None)
    if not isinstance(pid, int) or pid <= 0:
        return
    import signal

    try:
        if os.getpgid(pid) != pid:
            return
    except (ProcessLookupError, PermissionError, OSError):
        # Leader already reaped: the group id is still the old pid.
        pass
    try:
        if os.getpgrp() == pid:
            return
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass


def isolated_worker_enabled() -> bool:
    """Constant stays false. A child copy may carry the gate without writing the parent."""
    raw = os.environ.get(_WORKER_FLAG_ENV, "").strip()
    if raw == "1":
        return True
    if raw == "0":
        return False
    return ISOLATED_WORKER_ENABLED


def _creation_flags() -> int:
    if sys.platform == "win32":
        return _CREATE_NO_WINDOW
    return 0


def _api_root() -> str:
    return str(Path(__file__).resolve().parents[3])


def _pattern_list(values: object) -> list[str]:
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
    return cleaned


def _validate_settings(settings: object) -> dict:
    if not isinstance(settings, dict) or set(settings) != _SNAPSHOT_KEYS:
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
    max_bytes = settings["max_bytes"]
    from .worker_contract import IngestLimitError, validate_max_content_bytes

    try:
        max_bytes = validate_max_content_bytes(max_bytes)
    except IngestLimitError:
        raise RepoIngestWorkerError("WORKER_BAD_REQUEST") from None
    return {
        "max_bytes": max_bytes,
        "include_patterns": _pattern_list(settings["include_patterns"]),
        "exclude_patterns": _pattern_list(settings["exclude_patterns"]),
    }


def _job_create():
    if _KERNEL32 is None:
        return None
    job = _KERNEL32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _ExtendedLimit()
    info.Basic.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not _KERNEL32.SetInformationJobObject(
        job,
        _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(info),
        ctypes.sizeof(info),
    ):
        _KERNEL32.CloseHandle(job)
        return None
    return job


def _job_assign(job, proc) -> bool:
    if _KERNEL32 is None or job is None:
        return False
    handle = getattr(proc, "_handle", None)
    if handle is None:
        return False
    return bool(_KERNEL32.AssignProcessToJobObject(job, int(handle)))


def _close_job(job) -> None:
    if _KERNEL32 is None or not job:
        return
    _KERNEL32.CloseHandle(job)


def _redact_text(text: str, token: str | None) -> str:
    if token:
        text = text.replace(token, "[REDACTED]")
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    text = re.sub(r"github_pat_[A-Za-z0-9_]+", "[REDACTED]", text)
    return text


def _redact_file(path: Path, token: str | None) -> None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    cleaned = _redact_text(text, token)
    if cleaned == text:
        return
    try:
        path.write_text(cleaned, encoding="utf-8")
    except OSError:
        return


class RepoIngestWorkerClient:
    """One public-repo ingest. The parent env is not written."""

    def __init__(
        self,
        *,
        task_id: str,
        snapshot_base: str | Path,
        popen=None,
        worker_argv: list[str] | None = None,
    ) -> None:
        self._task_id = task_id
        self._snapshot_base = Path(snapshot_base)
        self._popen = popen or subprocess.Popen
        self._argv = list(worker_argv) if worker_argv is not None else [
            sys.executable,
            "-m",
            WORKER_MODULE,
        ]

    async def ingest(
        self,
        repo_url: str,
        attempt_dir,
        settings_snapshot: dict,
        deadline: float,
        *,
        token: str | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> str:
        """Return the published snapshot ref. Does not touch ``os.environ``."""
        if not isinstance(repo_url, str) or not is_valid_github_repo_url(repo_url):
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        repo_url = repo_url.strip()
        if isinstance(deadline, bool) or type(deadline) not in (int, float):
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        if token is not None and (
            not isinstance(token, str) or not token or any(char in token for char in "\r\n\x00")
        ):
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        settings = _validate_settings(settings_snapshot)
        attempt = self._attempt_dir(attempt_dir)
        from ...config import get_settings

        request = {
            "v": 1,
            "repo_url": repo_url,
            "attempt_dir": str(attempt),
            "max_bytes": settings["max_bytes"],
            "include_patterns": settings["include_patterns"],
            "exclude_patterns": settings["exclude_patterns"],
            "deadline": float(deadline),
            "clone_timeout_seconds": int(get_settings().repo_ingest_clone_timeout_seconds),
        }
        payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        if token and token.encode("utf-8") in payload:
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        env = self._child_env(token, extra_env=extra_env)
        proc = None
        job = None
        scrub_tree = True
        try:
            proc, job = self._spawn(env)
            try:
                stdout, _stderr = await self._wait(proc, job, payload, float(deadline))
            except asyncio.CancelledError:
                self._reap(proc, job)
                raise
            self._reap(proc, job)
            try:
                return self._publish(stdout, proc, attempt, settings["max_bytes"], repo_url)
            finally:
                # Success keeps non-log attempt files. Cancel and timeout scrub the tree.
                scrub_tree = False
                self._scrub_attempt(attempt, token, tree=False)
        finally:
            if proc is not None and proc.poll() is None:
                self._reap(proc, job)
            if scrub_tree:
                self._scrub_attempt(attempt, token, tree=True)
            _close_job(job)

    def _attempt_dir(self, attempt_dir) -> Path:
        root = (
            self._snapshot_base / self._task_id / "repo_ingest" / "attempts"
        ).resolve()
        target = Path(attempt_dir)
        if not target.is_dir():
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        resolved = target.resolve()
        if resolved == root or not resolved.is_relative_to(root):
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        candidate = (resolved / "candidate.json").resolve()
        if candidate.parent != resolved:
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        return resolved

    def _child_env(
        self,
        token: str | None,
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, str]:
        """New whitelist dict. Does not start from a copy of the parent."""
        env: dict[str, str] = {}
        for name in _CHILD_ENV_KEYS:
            if name in os.environ:
                env[name] = os.environ[name]
        env["PYTHONPATH"] = _api_root()
        env.update(_GIT_OVERRIDES)
        if isolated_worker_enabled():
            env[_WORKER_FLAG_ENV] = "1"
        if token is not None:
            cleaned = token.strip()
        else:
            cleaned = os.environ.get("GITHUB_TOKEN", "").strip()
        if cleaned:
            env["GITHUB_TOKEN"] = cleaned
        if extra_env:
            env.update(extra_env)
        return env

    def _spawn(self, env: dict[str, str]):
        try:
            proc = self._popen(
                self._argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                env=env,
                creationflags=_creation_flags(),
                # POSIX: own process group so _reap can kill grandchildren
                # (git etc.), mirroring the Windows Job Object below.
                **({} if sys.platform == "win32" else {"start_new_session": True}),
            )
        except OSError:
            raise RepoIngestWorkerError("WORKER_FAILED") from None
        job = None
        if sys.platform == "win32" and getattr(proc, "_handle", None) is not None:
            job = _job_create()
            if job is None or not _job_assign(job, proc):
                self._reap(proc, job)
                _close_job(job)
                raise RepoIngestWorkerError("WORKER_JOB_FAILED")
        return proc, job

    async def _wait(self, proc, job, payload: bytes, deadline: float):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self._reap(proc, job)
            raise RepoIngestWorkerError("WORKER_TIMEOUT")
        await asyncio.sleep(0)
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(proc.communicate, payload),
                timeout=remaining,
            )
        except TimeoutError:
            self._reap(proc, job)
            raise RepoIngestWorkerError("WORKER_TIMEOUT") from None
        except asyncio.CancelledError:
            self._reap(proc, job)
            raise
        except Exception:
            self._reap(proc, job)
            raise RepoIngestWorkerError("WORKER_FAILED") from None

    def _reap(self, proc, job) -> None:
        """Terminate, short grace, then kill only this worker's job."""
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=_GRACE_SECONDS)
                except subprocess.TimeoutExpired:
                    pass
        except OSError:
            pass
        if job is not None and _KERNEL32 is not None:
            _KERNEL32.TerminateJobObject(job, 1)
        _kill_posix_group(proc)
        try:
            if proc.poll() is None:
                proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=5)
        except (subprocess.TimeoutExpired, OSError):
            pass

    def _scrub_attempt(self, attempt: Path, token: str | None, *, tree: bool) -> None:
        """Drop tokens left in diagnostics after a normal exit, timeout, or cancel."""
        paths = [attempt / _DIAGNOSTICS_NAME]
        if tree and attempt.is_dir():
            paths = [path for path in attempt.rglob("*") if path.is_file()]
        for path in paths:
            if path.is_file():
                _redact_file(path, token)

    def _publish(
        self,
        stdout: bytes | None,
        proc,
        attempt: Path,
        max_bytes: int,
        repo_url: str,
    ) -> str:
        data = self._result_object(stdout, proc)
        ref = data["snapshot_ref"]
        content_hash = data["content_hash"]
        count = data["count"]
        if (
            not isinstance(ref, str)
            or not isinstance(content_hash, str)
            or ref != content_hash
            or _HEX64.fullmatch(ref) is None
            or type(count) is not int
            or count < 1
        ):
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        if proc.returncode not in (0, None):
            raise RepoIngestWorkerError("WORKER_FAILED")
        candidate = (attempt / "candidate.json").resolve()
        root = attempt.resolve()
        if (
            not candidate.is_file()
            or candidate.parent != root
            or not candidate.is_relative_to(root)
        ):
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        try:
            raw = candidate.read_bytes()
        except OSError:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID") from None
        from .worker_contract import MAX_CONTENT_BYTES

        if len(raw) > max_bytes + 2_097_152 or len(raw) > MAX_CONTENT_BYTES + 2_097_152:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        if hashlib.sha256(raw).hexdigest() != content_hash:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        try:
            digest = RepoDigest.model_validate_json(raw)
        except (ValidationError, ValueError, UnicodeError):
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID") from None
        if _canonical_bytes(digest) != raw or digest.source_uri != repo_url:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        if len(digest.content) != count:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        size = sum(
            len(value.encode("utf-8", errors="ignore")) for value in digest.content.values()
        )
        if size > max_bytes:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        try:
            published = RepoSnapshotStore(self._snapshot_base).save(self._task_id, digest)
        except RepoSnapshotError:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID") from None
        if published != ref:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        return published

    def _result_object(self, stdout: bytes | None, proc) -> dict:
        if not stdout or not stdout.strip():
            if proc.returncode not in (0, None):
                raise RepoIngestWorkerError("WORKER_FAILED")
            raise RepoIngestWorkerError("WORKER_NO_OUTPUT")
        if len(stdout) > 65_536:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        try:
            data = json.loads(stdout.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError):
            raise RepoIngestWorkerError("WORKER_BAD_JSON") from None
        if not isinstance(data, dict):
            raise RepoIngestWorkerError("WORKER_BAD_JSON")
        if "error" in data or set(data) != _RESULT_KEYS:
            code = data.get("error") if isinstance(data, dict) else None
            if (
                isinstance(code, str)
                and _SAFE_CODE.fullmatch(code)
                and set(data) <= {"v", "error"}
            ):
                raise RepoIngestWorkerError(code)
            if "error" in data:
                raise RepoIngestWorkerError("WORKER_FAILED")
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        if data.get("v") != 1:
            raise RepoIngestWorkerError("WORKER_RESULT_INVALID")
        return data
