"""Isolated ingest worker: process shape, protocol, and Windows tree kill (F-004/R-004).

Run as ``python -m mo_api.tests.unit.test_repo_ingest_worker`` to act as the
synthetic worker. That entry returns before the test imports below so the
child does not open Chroma, the business DB, or a model client.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

_SECRET_NAME = "secret.txt"
_MODE_NAME = "worker-mode.txt"
_CANDIDATE_NAME = "candidate.json"


def _synthetic_main() -> None:
    raw = sys.stdin.buffer.read()
    request = json.loads(raw.decode("utf-8"))
    attempt = Path(request["attempt_dir"])
    mode = (attempt / _MODE_NAME).read_text(encoding="utf-8").strip()
    (attempt / "worker.pid").write_text(str(os.getpid()), encoding="utf-8")
    if mode == "bad-json":
        sys.stdout.buffer.write(b"{not-json")
        return
    if mode == "silent":
        return
    if mode == "stderr-secret":
        secret = (attempt / _SECRET_NAME).read_text(encoding="utf-8")
        sys.stderr.write(secret)
        sys.stderr.flush()
        raise SystemExit(1)
    if mode == "stdout-secret":
        secret = (attempt / _SECRET_NAME).read_text(encoding="utf-8")
        sys.stdout.buffer.write(
            json.dumps({"v": 1, "error": f"leak {secret}"}).encode("utf-8")
        )
        raise SystemExit(1)
    if mode == "hang":
        _spawn_grandchild(attempt)
        _wait_grandchild_pid(attempt)
        time.sleep(180)
        return
    if mode == "hang-secret":
        secret = os.environ.get("GITHUB_TOKEN", "")
        (attempt / "diagnostics.log").write_text(
            f"upstream {secret}\n", encoding="utf-8"
        )
        (attempt / "notes.txt").write_text(secret, encoding="utf-8")
        _spawn_grandchild(attempt)
        _wait_grandchild_pid(attempt)
        time.sleep(180)
        return
    if mode == "leftover":
        _spawn_grandchild(attempt)
        _wait_grandchild_pid(attempt)
        _emit_ok(request, attempt)
        return
    if mode == "slow-ok":
        time.sleep(0.6)
        _emit_ok(request, attempt)
        return
    if mode == "report-env":
        (attempt / "child-env.json").write_text(
            json.dumps(
                {
                    "GIT_SSL_BACKEND": os.environ.get("GIT_SSL_BACKEND"),
                    "GIT_LFS_SKIP_SMUDGE": os.environ.get("GIT_LFS_SKIP_SMUDGE"),
                    "GIT_CONFIG_COUNT": os.environ.get("GIT_CONFIG_COUNT"),
                    "GIT_CONFIG_KEY_0": os.environ.get("GIT_CONFIG_KEY_0"),
                    "GIT_CONFIG_VALUE_0": os.environ.get("GIT_CONFIG_VALUE_0"),
                    "GITHUB_TOKEN": os.environ.get("GITHUB_TOKEN", ""),
                }
            ),
            encoding="utf-8",
        )
        _emit_ok(request, attempt)
        return
    if mode == "bad-hash":
        _emit_ok(request, attempt, hash_override="0" * 64)
        return
    if mode == "extra-key":
        _emit_ok(request, attempt, extra={"path": "C:/Windows/System32"})
        return
    if mode == "ok":
        _emit_ok(request, attempt)
        return
    raise SystemExit(2)


def _spawn_grandchild(attempt: Path) -> None:
    pid_path = attempt / "grandchild.pid"
    script = attempt / "grandchild.py"
    script.write_text(
        "import os, pathlib, time\n"
        f"path = pathlib.Path({str(pid_path)!r})\n"
        "path.write_text(str(os.getpid()), encoding='utf-8')\n"
        "time.sleep(180)\n",
        encoding="utf-8",
    )
    flags = 0x08000000 if sys.platform == "win32" else 0
    subprocess.Popen(
        [sys.executable, str(script)],
        creationflags=flags,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait_grandchild_pid(attempt: Path) -> None:
    path = attempt / "grandchild.pid"
    for _ in range(200):
        if path.is_file() and path.stat().st_size > 0:
            return
        time.sleep(0.02)
    raise SystemExit(3)


def _emit_ok(
    request: dict,
    attempt: Path,
    *,
    hash_override: str | None = None,
    extra: dict | None = None,
) -> None:
    from mo_api.models.repo import RepoDigest
    from mo_api.storage.repo_snapshot_store import _canonical_bytes

    digest = RepoDigest(
        summary="summary",
        tree="README.md",
        content={"README.md": "hello"},
        source_uri=request["repo_url"],
    )
    raw = _canonical_bytes(digest)
    (attempt / _CANDIDATE_NAME).write_bytes(raw)
    ref = __import__("hashlib").sha256(raw).hexdigest()
    payload = {
        "v": 1,
        "snapshot_ref": hash_override or ref,
        "count": 1,
        "content_hash": hash_override or ref,
    }
    if extra:
        payload.update(extra)
    sys.stdout.buffer.write(json.dumps(payload).encode("utf-8"))


if __name__ == "__main__":
    _synthetic_main()
    raise SystemExit(0)

import asyncio
import ctypes
import hashlib
import threading
from ctypes import wintypes

import pytest

from mo_api.adapters.repo_ingest.gitingest_adapter import (
    GitingestAdapter,
    RepoIngestWorkerError,
)
from mo_api.adapters.repo_ingest.worker import execute_payload
from mo_api.adapters.repo_ingest.worker_client import (
    ISOLATED_WORKER_ENABLED,
    MAX_INFLIGHT,
    RepoIngestWorkerClient,
    _api_root,
    isolated_worker_enabled,
)
from mo_api.models.repo import RepoDigest
from mo_api.services.repo_ingest_service import RepoIngestService
from mo_api.storage.repo_snapshot_store import RepoSnapshotStore, _canonical_bytes
from mo_api.storage.vector_store import CandidateIndex

_REPO = "https://github.com/o/r"
_TOKEN = "ghp_ParentMustNotStoreThis0123456789"
_CREATE_NO_WINDOW = 0x08000000
_SYNTHETIC_ARGV = [
    sys.executable,
    "-m",
    "mo_api.tests.unit.test_repo_ingest_worker",
]
_STILL_ACTIVE = 259
_CHILD_ENV_ALLOWED = frozenset(
    {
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
        "PYTHONPATH",
        "GITHUB_TOKEN",
        "GIT_SSL_BACKEND",
        "GIT_LFS_SKIP_SMUDGE",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
    }
)
_WINDOWS = sys.platform == "win32"
_KERNEL32 = None
if _WINDOWS:
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _KERNEL32.OpenProcess.restype = wintypes.HANDLE
    _KERNEL32.GetExitCodeProcess.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _KERNEL32.GetExitCodeProcess.restype = wintypes.BOOL
    _KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
    _KERNEL32.CloseHandle.restype = wintypes.BOOL


def _settings() -> dict[str, object]:
    return {
        "max_bytes": 50_000_000,
        "include_patterns": ["*.md"],
        "exclude_patterns": [".git"],
    }


def _deadline(seconds: float = 20.0) -> float:
    return time.monotonic() + seconds


def _attempt(root: Path, name: str = "a1", task_id: str = "task-a") -> Path:
    path = root / task_id / "repo_ingest" / "attempts" / name
    path.mkdir(parents=True)
    return path


def _client(root: Path, **kwargs: object) -> RepoIngestWorkerClient:
    return RepoIngestWorkerClient(task_id="task-a", snapshot_base=root, **kwargs)


def _mode(attempt: Path, mode: str) -> None:
    (attempt / _MODE_NAME).write_text(mode, encoding="utf-8")


def _alive(pid: int) -> bool:
    if not _WINDOWS:
        try:
            waited, _status = os.waitpid(pid, os.WNOHANG)
            if waited == pid:
                return False
        except ChildProcessError:
            pass
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        try:
            with open(f"/proc/{pid}/stat", encoding="ascii") as handle:
                return handle.read().split(") ", 1)[1][:1] != "Z"
        except OSError:
            return True
    handle = _KERNEL32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    code = wintypes.DWORD()
    ok = _KERNEL32.GetExitCodeProcess(handle, ctypes.byref(code))
    _KERNEL32.CloseHandle(handle)
    return bool(ok) and code.value == _STILL_ACTIVE


async def _wait_pid(path: Path) -> int:
    for _ in range(200):
        if path.is_file() and path.stat().st_size > 0:
            return int(path.read_text(encoding="utf-8").strip())
        await asyncio.sleep(0.05)
    raise AssertionError(f"missing pid file {path.name}")


def _sample_digest() -> RepoDigest:
    return RepoDigest(
        summary="summary",
        tree="README.md",
        content={"README.md": "hello"},
        source_uri=_REPO,
    )


def _assert_no_token(text: str) -> None:
    assert _TOKEN not in text
    assert "ghp_" not in text


class _FakeProc:
    def __init__(self, env: dict[str, str], calls: list[dict[str, str]]) -> None:
        self.env = env
        self.pid = 4242
        self.returncode: int | None = None
        self._handle = None
        self.payload = b""
        self.calls = calls

    def communicate(self, payload: bytes, timeout: float | None = None):
        del timeout
        self.payload = payload
        request = json.loads(payload.decode("utf-8"))
        digest = RepoDigest(
            summary="summary",
            tree="README.md",
            content={"README.md": "hello"},
            source_uri=request["repo_url"],
        )
        raw = _canonical_bytes(digest)
        (Path(request["attempt_dir"]) / _CANDIDATE_NAME).write_bytes(raw)
        ref = hashlib.sha256(raw).hexdigest()
        body = json.dumps(
            {"v": 1, "snapshot_ref": ref, "count": 1, "content_hash": ref}
        ).encode("utf-8")
        self.calls.append(self.env)
        self.returncode = 0
        return body, b""

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.returncode = 1

    def kill(self) -> None:
        self.returncode = 1

    def wait(self, timeout: float | None = None) -> int | None:
        del timeout
        return self.returncode


def test_worker_flag_defaults_off_and_max_inflight_is_one() -> None:
    assert ISOLATED_WORKER_ENABLED is False
    assert isolated_worker_enabled() is False
    assert MAX_INFLIGHT == 1


@pytest.mark.asyncio
async def test_process_factory_uses_fixed_module_and_hides_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not _WINDOWS:
        pytest.skip("Windows-only: asserts Windows process creation flags")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    before = dict(os.environ)
    spawned: list[tuple[list[str], dict]] = []
    procs: list[_FakeProc] = []

    def factory(argv, **kwargs):
        spawned.append((list(argv), kwargs))
        proc = _FakeProc(kwargs["env"], [])
        procs.append(proc)
        return proc

    attempt = _attempt(tmp_path)
    client = _client(tmp_path, popen=factory)
    ref = await client.ingest(
        _REPO, attempt, _settings(), _deadline(), token=_TOKEN
    )

    assert len(spawned) == 1
    argv, kwargs = spawned[0]
    assert argv == [sys.executable, "-m", "mo_api.adapters.repo_ingest.worker"]
    assert kwargs["shell"] is False
    assert kwargs["creationflags"] & _CREATE_NO_WINDOW == _CREATE_NO_WINDOW
    joined = " ".join(argv)
    assert _TOKEN not in joined
    assert kwargs["env"] is not os.environ
    assert kwargs["env"]["GITHUB_TOKEN"] == _TOKEN
    assert kwargs["env"]["GIT_SSL_BACKEND"] == "openssl"
    assert kwargs["env"]["GIT_LFS_SKIP_SMUDGE"] == "1"
    assert kwargs["env"]["GIT_CONFIG_COUNT"] == "1"
    assert kwargs["env"]["GIT_CONFIG_KEY_0"] == "core.longpaths"
    assert kwargs["env"]["GIT_CONFIG_VALUE_0"] == "true"
    assert _TOKEN.encode() not in procs[0].payload
    request = json.loads(procs[0].payload.decode("utf-8"))
    assert "token" not in request
    assert "command" not in request
    assert "module" not in request
    stored = RepoSnapshotStore(tmp_path).load("task-a", ref)
    assert stored.content["README.md"] == "hello"
    assert dict(os.environ) == before
    assert _TOKEN not in "".join(os.environ.values())


@pytest.mark.asyncio
async def test_parent_env_unchanged_when_two_calls_overlap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    before = dict(os.environ)
    seen: list[dict[str, str]] = []
    barrier = threading.Barrier(2)

    class OverlapProc(_FakeProc):
        def communicate(self, payload: bytes, timeout: float | None = None):
            assert dict(os.environ) == before
            barrier.wait(timeout=5)
            return super().communicate(payload, timeout)

    def factory(argv, **kwargs):
        del argv
        return OverlapProc(kwargs["env"], seen)

    attempts = [_attempt(tmp_path, "left"), _attempt(tmp_path, "right")]
    client = _client(tmp_path, popen=factory)
    await asyncio.gather(
        client.ingest(_REPO, attempts[0], _settings(), _deadline(), token=_TOKEN),
        client.ingest(_REPO, attempts[1], _settings(), _deadline(), token=_TOKEN),
    )
    assert dict(os.environ) == before
    assert len(seen) == 2
    assert all(item["GIT_SSL_BACKEND"] == "openssl" for item in seen)
    assert all(item["GITHUB_TOKEN"] == _TOKEN for item in seen)
    assert os.environ["GIT_SSL_BACKEND"] == "schannel"


@pytest.mark.asyncio
async def test_rejects_command_module_and_arbitrary_path(tmp_path: Path) -> None:
    spawned: list[object] = []

    def factory(*args, **kwargs):
        del args, kwargs
        spawned.append(True)
        raise AssertionError("must not spawn")

    client = _client(tmp_path, popen=factory)
    attempt = _attempt(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    bad_settings = [
        {**_settings(), "command": "calc.exe"},
        {**_settings(), "module": "os"},
        {**_settings(), "write_path": "C:/Windows"},
        {**_settings(), "argv": ["git", "clone"]},
        {**_settings(), "token": _TOKEN},
    ]
    for settings in bad_settings:
        with pytest.raises(RepoIngestWorkerError) as caught:
            await client.ingest(_REPO, attempt, settings, _deadline())
        _assert_no_token(str(caught.value))
        assert str(caught.value) == caught.value.code
    with pytest.raises(RepoIngestWorkerError):
        await client.ingest(_REPO, outside, _settings(), _deadline())
    with pytest.raises(RepoIngestWorkerError):
        await client.ingest("file:///tmp/repo", attempt, _settings(), _deadline())
    with pytest.raises(RepoIngestWorkerError):
        await client.ingest(
            "https://github.com/o/r && calc", attempt, _settings(), _deadline()
        )
    assert spawned == []


@pytest.mark.asyncio
async def test_synthetic_worker_normal_result_publishes_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    before = dict(os.environ)
    attempt = _attempt(tmp_path)
    _mode(attempt, "ok")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    ref = await client.ingest(
        _REPO, attempt, _settings(), _deadline(), token=_TOKEN
    )
    loaded = RepoSnapshotStore(tmp_path).load("task-a", ref)
    assert loaded.model_dump() == _sample_digest().model_dump()
    gzip_path = (
        tmp_path / "task-a" / "repo_ingest" / "snapshots" / f"{ref}.json.gz"
    )
    assert gzip_path.is_file()
    assert dict(os.environ) == before
    assert _TOKEN not in gzip_path.read_bytes().decode("utf-8", errors="replace")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("mode", "code"),
    [("bad-json", "WORKER_BAD_JSON"), ("silent", "WORKER_NO_OUTPUT")],
)
async def test_synthetic_bad_json_and_no_output(
    tmp_path: Path, mode: str, code: str
) -> None:
    attempt = _attempt(tmp_path, mode)
    _mode(attempt, mode)
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    with pytest.raises(RepoIngestWorkerError) as caught:
        await client.ingest(_REPO, attempt, _settings(), _deadline())
    assert caught.value.code == code
    assert str(caught.value) == code
    snap = tmp_path / "task-a" / "repo_ingest" / "snapshots"
    assert not snap.exists()


@pytest.mark.asyncio
async def test_stderr_secret_not_in_parent_error(tmp_path: Path) -> None:
    attempt = _attempt(tmp_path)
    _mode(attempt, "stderr-secret")
    secret = "ghp_FakeSecretForWorkerStderr0123456789"
    (attempt / _SECRET_NAME).write_text(secret, encoding="utf-8")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    with pytest.raises(RepoIngestWorkerError) as caught:
        await client.ingest(_REPO, attempt, _settings(), _deadline(), token=secret)
    rendered = " ".join(
        [
            str(caught.value),
            repr(caught.value.args),
            repr(caught.value.__cause__),
            repr(caught.value.__dict__),
        ]
    )
    assert secret not in rendered
    assert "ghp_" not in rendered
    assert "\\" not in str(caught.value)
    assert "/" not in str(caught.value)


@pytest.mark.asyncio
async def test_stdout_secret_is_not_echoed(tmp_path: Path) -> None:
    attempt = _attempt(tmp_path, "stdout-secret")
    _mode(attempt, "stdout-secret")
    secret = "ghp_FakeSecretForWorkerStdout0123456789"
    (attempt / _SECRET_NAME).write_text(secret, encoding="utf-8")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    with pytest.raises(RepoIngestWorkerError) as caught:
        await client.ingest(_REPO, attempt, _settings(), _deadline())
    assert secret not in str(caught.value)
    assert caught.value.code == "WORKER_FAILED"


@pytest.mark.asyncio
async def test_timeout_kills_worker(tmp_path: Path) -> None:
    pids: list[int] = []
    real_popen = subprocess.Popen

    def tracking(argv, **kwargs):
        proc = real_popen(argv, **kwargs)
        pids.append(proc.pid)
        return proc

    attempt = _attempt(tmp_path)
    client = _client(
        tmp_path,
        popen=tracking,
        worker_argv=[sys.executable, "-c", "import time; time.sleep(60)"],
    )
    with pytest.raises(RepoIngestWorkerError) as caught:
        await client.ingest(_REPO, attempt, _settings(), _deadline(1.0))
    assert caught.value.code == "WORKER_TIMEOUT"
    assert str(caught.value) == "WORKER_TIMEOUT"
    for _ in range(40):
        if pids and not _alive(pids[0]):
            break
        await asyncio.sleep(0.05)
    assert pids and not _alive(pids[0])


@pytest.mark.asyncio
async def test_cancel_kills_synthetic_grandchild(tmp_path: Path) -> None:
    """Windows process-tree proof: a grandchild must die with this worker."""
    if not _WINDOWS:
        pytest.skip("Windows-only: Job Object process-tree kill")
    attempt = _attempt(tmp_path, "tree")
    _mode(attempt, "hang")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    task = asyncio.create_task(
        client.ingest(_REPO, attempt, _settings(), _deadline(30))
    )
    grandchild = await _wait_pid(attempt / "grandchild.pid")
    worker_pid = await _wait_pid(attempt / "worker.pid")
    assert _alive(grandchild)
    assert _alive(worker_pid)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(40):
        if not _alive(grandchild) and not _alive(worker_pid):
            break
        await asyncio.sleep(0.05)
    assert not _alive(worker_pid)
    assert not _alive(grandchild)


@pytest.mark.asyncio
async def test_cancel_removes_token_from_attempt_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    token = "ghp_CancelMustNotLeaveThis0123456789"
    attempt = _attempt(tmp_path, "hang-secret")
    _mode(attempt, "hang-secret")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    task = asyncio.create_task(
        client.ingest(_REPO, attempt, _settings(), _deadline(30), token=token)
    )
    for _ in range(200):
        diag = attempt / "diagnostics.log"
        if diag.is_file() and token in diag.read_text(encoding="utf-8", errors="replace"):
            break
        await asyncio.sleep(0.05)
    else:
        raise AssertionError("diagnostics never received the token")
    grandchild = await _wait_pid(attempt / "grandchild.pid")
    assert _alive(grandchild)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(40):
        if not _alive(grandchild):
            break
        await asyncio.sleep(0.05)
    assert not _alive(grandchild)
    for path in attempt.rglob("*"):
        if not path.is_file():
            continue
        blob = path.read_bytes()
        assert token.encode("utf-8") not in blob
        assert b"ghp_" not in blob


@pytest.mark.asyncio
async def test_flag_on_uses_real_client_without_reentry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Flag true must not make the child call ingest() and raise WORKER_BAD_REQUEST."""
    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.worker_client.ISOLATED_WORKER_ENABLED",
        True,
    )
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("MO_REPO_INGEST_FAKE_UPSTREAM", raising=False)
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    before = dict(os.environ)
    assert os.environ.get("MO_REPO_INGEST_ISOLATED_WORKER") in {None, ""}
    attempt = _attempt(tmp_path, "flag-on")
    client = _client(tmp_path)
    ref = await client.ingest(
        _REPO,
        attempt,
        _settings(),
        _deadline(),
        token=_TOKEN,
        extra_env={"MO_REPO_INGEST_FAKE_UPSTREAM": "1"},
    )
    loaded = RepoSnapshotStore(tmp_path).load("task-a", ref)
    assert loaded.content["README.md"] == "fake-ingest"
    assert loaded.source_uri == _REPO
    assert dict(os.environ) == before
    assert os.environ["GIT_SSL_BACKEND"] == "schannel"
    assert "GITHUB_TOKEN" not in os.environ
    diag = attempt / "diagnostics.log"
    if diag.is_file():
        text = diag.read_text(encoding="utf-8", errors="replace")
        assert "WORKER_BAD_REQUEST" not in text
        assert _TOKEN not in text


def test_diagnostics_flush_before_token_scrub(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "ghp_FlushThisToken0123456789"
    monkeypatch.setenv("GITHUB_TOKEN", token)
    attempt = _attempt(tmp_path, "flush")
    request = {
        "v": 1,
        "repo_url": _REPO,
        "attempt_dir": str(attempt),
        "max_bytes": 50_000_000,
        "include_patterns": ["*.md"],
        "exclude_patterns": [".git"],
    }
    proto_r, proto_w = os.pipe()
    saved_out = os.dup(1)
    saved_err = os.dup(2)
    saved_stdout = sys.stdout
    saved_stderr = sys.stderr

    def ingest_fn(_request: dict) -> RepoDigest:
        sys.stdout.write(token)
        sys.stderr.write(token)
        return _sample_digest()

    try:
        code = execute_payload(request, ingest_fn, proto_w)
    finally:
        os.dup2(saved_out, 1)
        os.dup2(saved_err, 2)
        os.close(saved_out)
        os.close(saved_err)
        sys.stdout = saved_stdout
        sys.stderr = saved_stderr
    os.close(proto_w)
    os.close(proto_r)
    assert code == 0
    text = (attempt / "diagnostics.log").read_text(encoding="utf-8")
    assert token not in text
    assert "[REDACTED]" in text


@pytest.mark.asyncio
async def test_leftover_grandchild_reaped_after_worker_exit(tmp_path: Path) -> None:
    attempt = _attempt(tmp_path, "leftover")
    _mode(attempt, "leftover")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    ref = await client.ingest(_REPO, attempt, _settings(), _deadline())
    assert RepoSnapshotStore(tmp_path).load("task-a", ref).content["README.md"] == "hello"
    grandchild = int((attempt / "grandchild.pid").read_text(encoding="utf-8"))
    for _ in range(40):
        if not _alive(grandchild):
            break
        await asyncio.sleep(0.05)
    assert not _alive(grandchild)


@pytest.mark.asyncio
async def test_parent_event_loop_heartbeat_while_child_runs(tmp_path: Path) -> None:
    attempt = _attempt(tmp_path, "slow")
    _mode(attempt, "slow-ok")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    ticks = 0

    async def heartbeat() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.05)

    beater = asyncio.create_task(heartbeat())
    await asyncio.sleep(0)
    try:
        await client.ingest(_REPO, attempt, _settings(), _deadline())
    finally:
        beater.cancel()
        with pytest.raises(asyncio.CancelledError):
            await beater
    assert ticks >= 3


def _assert_absent(env: dict[str, str], *names: str) -> None:
    present = [name for name in names if name in env]
    if present:
        raise AssertionError("unexpected names: " + ",".join(present))


def _assert_value(env: dict[str, str], name: str, expected: str) -> None:
    if env.get(name) != expected:
        raise AssertionError(name + " did not match the expected whitelist value")


def _assert_whitelist(env: dict[str, str]) -> None:
    extra = sorted(set(env) - _CHILD_ENV_ALLOWED)
    if extra:
        raise AssertionError(f"unexpected child env name count: {len(extra)}")


def test_child_env_drops_model_keys_and_keeps_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("MO_MODEL_KEY", "secret")
    monkeypatch.setenv("PYTEST_FAKE_UPSTREAM", "1")
    monkeypatch.setenv("PATH", r"C:\Windows\System32")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    env = _client(tmp_path)._child_env(None)
    _assert_absent(env, "OPENAI_API_KEY", "MO_MODEL_KEY", "PYTEST_FAKE_UPSTREAM")
    _assert_value(env, "PATH", r"C:\Windows\System32")
    if env is os.environ:
        raise AssertionError("child env must be a new dict")
    _assert_whitelist(env)
    _assert_value(env, "GIT_SSL_BACKEND", "openssl")
    _assert_value(env, "GIT_LFS_SKIP_SMUDGE", "1")
    _assert_value(env, "GIT_CONFIG_COUNT", "1")
    _assert_value(env, "GIT_CONFIG_KEY_0", "core.longpaths")
    _assert_value(env, "GIT_CONFIG_VALUE_0", "true")


def test_child_env_strips_github_token_and_drops_other_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "  ghp_example  ")
    monkeypatch.setenv("OTHER_TOKEN", "other-token")
    env = _client(tmp_path)._child_env(None)
    _assert_value(env, "GITHUB_TOKEN", "ghp_example")
    _assert_absent(env, "OTHER_TOKEN")
    _assert_whitelist(env)


def test_child_env_keeps_https_proxy_and_ssl_cert_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("SSL_CERT_FILE", r"C:\certs\test.pem")
    env = _client(tmp_path)._child_env(None)
    _assert_value(env, "HTTPS_PROXY", "http://127.0.0.1:9")
    _assert_value(env, "SSL_CERT_FILE", r"C:\certs\test.pem")
    _assert_whitelist(env)


def test_child_env_pythonpath_is_api_root_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONPATH", r"C:\not-api")
    env = _client(tmp_path)._child_env(None)
    _assert_value(env, "PYTHONPATH", _api_root())
    if r"C:\not-api" in env.get("PYTHONPATH", ""):
        raise AssertionError("PYTHONPATH appended the parent value")
    _assert_whitelist(env)


def test_child_env_fake_switch_requires_extra_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_FAKE_UPSTREAM", "1")
    blocked = _client(tmp_path)._child_env(None)
    _assert_absent(blocked, "PYTEST_FAKE_UPSTREAM")
    allowed = _client(tmp_path)._child_env(
        None, extra_env={"PYTEST_FAKE_UPSTREAM": "1"}
    )
    _assert_value(allowed, "PYTEST_FAKE_UPSTREAM", "1")
    _assert_whitelist(blocked)


def test_explicit_ingest_limits_do_not_build_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"n": 0}

    def _settings() -> object:
        calls["n"] += 1
        return type(
            "S",
            (),
            {
                "repo_ingest_max_bytes": 123,
                "repo_ingest_exclude_patterns": ".git",
                "repo_ingest_include_patterns": "*.md",
            },
        )()

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.get_settings",
        _settings,
    )
    explicit = GitingestAdapter(
        max_bytes=50_000_000,
        include_patterns="*.py",
        exclude_patterns="node_modules",
    )
    assert calls["n"] == 0
    assert explicit._max_bytes == 50_000_000
    assert explicit._include_patterns == ["*.py"]
    assert explicit._exclude_patterns == ["node_modules"]
    defaulted = GitingestAdapter()
    assert calls["n"] >= 1
    assert defaulted._max_bytes == 123
    assert defaulted._include_patterns == ["*.md"]


@pytest.mark.asyncio
async def test_real_child_git_env_override_keeps_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    before = dict(os.environ)
    attempt = _attempt(tmp_path, "env")
    _mode(attempt, "report-env")
    client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
    await client.ingest(_REPO, attempt, _settings(), _deadline(), token=_TOKEN)
    child = json.loads((attempt / "child-env.json").read_text(encoding="utf-8"))
    assert child["GIT_SSL_BACKEND"] == "openssl"
    assert child["GIT_LFS_SKIP_SMUDGE"] == "1"
    assert child["GIT_CONFIG_VALUE_0"] == "true"
    assert child["GITHUB_TOKEN"] == _TOKEN
    assert dict(os.environ) == before
    assert "GITHUB_TOKEN" not in os.environ


@pytest.mark.asyncio
async def test_hash_or_extra_key_does_not_publish(tmp_path: Path) -> None:
    for mode in ("bad-hash", "extra-key"):
        attempt = _attempt(tmp_path, mode)
        _mode(attempt, mode)
        client = _client(tmp_path, worker_argv=_SYNTHETIC_ARGV)
        with pytest.raises(RepoIngestWorkerError) as caught:
            await client.ingest(_REPO, attempt, _settings(), _deadline())
        assert caught.value.code == "WORKER_RESULT_INVALID"
    snap = tmp_path / "task-a" / "repo_ingest" / "snapshots"
    assert not snap.exists()


def test_protocol_stream_excludes_upstream_stdout(tmp_path: Path) -> None:
    attempt = _attempt(tmp_path, "proto")
    request = {
        "v": 1,
        "repo_url": _REPO,
        "attempt_dir": str(attempt),
        "max_bytes": 50_000_000,
        "include_patterns": ["*.md"],
        "exclude_patterns": [".git"],
    }
    proto_r, proto_w = os.pipe()
    saved_out = os.dup(1)
    saved_err = os.dup(2)
    saved_stdout = sys.stdout
    saved_stderr = sys.stderr

    def ingest_fn(_request: dict) -> RepoDigest:
        print("UPSTREAM-LOG", flush=True)
        sys.stderr.write("ERR-LOG\n")
        sys.stderr.flush()
        return _sample_digest()

    try:
        execute_payload(request, ingest_fn, proto_w)
    finally:
        os.dup2(saved_out, 1)
        os.dup2(saved_err, 2)
        os.close(saved_out)
        os.close(saved_err)
        sys.stdout = saved_stdout
        sys.stderr = saved_stderr
    os.close(proto_w)
    data = os.read(proto_r, 100_000)
    os.close(proto_r)
    assert b"UPSTREAM-LOG" not in data
    assert b"ERR-LOG" not in data
    assert b"snapshot_ref" in data
    diagnostics = (attempt / "diagnostics.log").read_text(encoding="utf-8")
    assert "UPSTREAM-LOG" in diagnostics
    assert "ERR-LOG" in diagnostics
    assert list(attempt.glob("*.json.gz")) == []
    assert not (attempt / "chroma").exists()


def test_worker_source_does_not_open_stores_or_call_llm() -> None:
    from mo_api.adapters.repo_ingest import worker as worker_module

    text = Path(worker_module.__file__).read_text(encoding="utf-8").lower()
    for banned in (
        "chromadb",
        "vector_store",
        "repoingestrepository",
        "litellm",
        "openai",
        "get_recipe",
        "sqlite3",
        "subprocess",
    ):
        assert banned not in text


@pytest.mark.asyncio
async def test_service_ingest_boundary_calls_worker_without_card_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_SSL_BACKEND", "schannel")
    before = dict(os.environ)
    calls: list[tuple] = []

    class _Gateway:
        call_count = 0

        def profile_id_for_role(self, role: str) -> str:
            del role
            self.call_count += 1
            return "unused"

    class _Client:
        async def ingest(
            self,
            repo_url,
            attempt_dir,
            settings_snapshot,
            deadline,
            token=None,
            extra_env=None,
        ):
            if extra_env is not None:
                raise AssertionError("production ingest passes extra_env=None")
            calls.append((repo_url, attempt_dir, settings_snapshot, deadline, token))
            assert dict(os.environ) == before
            return "ab" * 32

    gateway = _Gateway()
    service = RepoIngestService(
        engine=object(),
        gateway=gateway,
        vector_store=object(),
        owner_id="owner-1",
        task_id="task-a",
        plan_version=1,
        source_uri=_REPO,
        digest=_sample_digest(),
        candidate=CandidateIndex("collection", "f" * 64, 1, 1, "a" * 64),
        config={"policy": "tiered", "max_chunks": 5000},
        goal="keep tiered",
    )
    attempt = _attempt(tmp_path)
    with pytest.raises(RepoIngestWorkerError) as disabled:
        await service.ingest_snapshot(attempt, _settings(), _deadline(), snapshot_base=tmp_path)
    assert disabled.value.code == "WORKER_DISABLED"
    ref = await service.ingest_snapshot(
        attempt,
        _settings(),
        _deadline(),
        snapshot_base=tmp_path,
        client=_Client(),
    )
    assert ref == "ab" * 32
    assert calls[0][0] == _REPO
    assert calls[0][1] == attempt
    assert gateway.call_count == 0
    assert service.config["policy"] == "tiered"
    assert service.failpoint is None
    assert dict(os.environ) == before



