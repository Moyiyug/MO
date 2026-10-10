"""Unit tests for git ls-remote existence checks. No real git process is started."""

from __future__ import annotations

import subprocess

import pytest

from mo_api.adapters.repo_ingest.gitingest_adapter import (
    _LS_REMOTE_TIMEOUT_SECONDS,
    _ls_remote_exists,
)

_URL = "https://github.com/example/repo"


def _install_run(monkeypatch, *, returncode: int = 0, stderr: bytes = b"", exc: BaseException | None = None):
    calls: list[tuple[list[str], dict]] = []

    def fake_run(args, **kwargs):
        calls.append((list(args), kwargs))
        if exc is not None:
            raise exc
        return subprocess.CompletedProcess(args=args, returncode=returncode, stdout=b"", stderr=stderr)

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def _assert_public_command(calls: list[tuple[list[str], dict]]) -> None:
    assert calls, "git ls-remote was not invoked"
    command, kwargs = calls[0]
    assert kwargs["timeout"] == 15
    assert kwargs["timeout"] == _LS_REMOTE_TIMEOUT_SECONDS
    assert command == ["git", "ls-remote", "--heads", "--", _URL]
    blob = " ".join(command).lower()
    assert "token" not in blob
    assert "ghp_" not in blob
    assert "github_pat_" not in blob
    assert "bearer" not in blob


@pytest.mark.asyncio
async def test_ls_remote_returncode_zero_is_true(monkeypatch) -> None:
    calls = _install_run(monkeypatch, returncode=0)
    assert await _ls_remote_exists(_URL) is True
    _assert_public_command(calls)


@pytest.mark.asyncio
async def test_ls_remote_not_found_stderr_is_false(monkeypatch) -> None:
    calls = _install_run(monkeypatch, returncode=128, stderr=b"fatal: not found\n")
    assert await _ls_remote_exists(_URL) is False
    _assert_public_command(calls)


@pytest.mark.asyncio
async def test_ls_remote_repository_not_found_stderr_is_false(monkeypatch) -> None:
    calls = _install_run(
        monkeypatch,
        returncode=128,
        stderr=b"remote: Repository not found.\n",
    )
    assert await _ls_remote_exists(_URL) is False
    _assert_public_command(calls)


@pytest.mark.asyncio
async def test_ls_remote_timeout_is_unknown(monkeypatch) -> None:
    calls = _install_run(
        monkeypatch,
        exc=subprocess.TimeoutExpired(cmd=["git", "ls-remote"], timeout=15),
    )
    assert await _ls_remote_exists(_URL) is None
    _assert_public_command(calls)


@pytest.mark.asyncio
async def test_ls_remote_oserror_is_unknown(monkeypatch) -> None:
    calls = _install_run(monkeypatch, exc=OSError("git executable not found"))
    assert await _ls_remote_exists(_URL) is None
    _assert_public_command(calls)


@pytest.mark.asyncio
async def test_ls_remote_other_stderr_is_unknown(monkeypatch) -> None:
    calls = _install_run(
        monkeypatch,
        returncode=128,
        stderr=b"fatal: unable to access: Could not resolve host\n",
    )
    assert await _ls_remote_exists(_URL) is None
    _assert_public_command(calls)
