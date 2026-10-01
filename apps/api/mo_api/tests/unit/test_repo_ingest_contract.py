"""S0 contract: content-byte limits, URL aliases, and public error codes."""

from __future__ import annotations

import time

import pytest

from pydantic import ValidationError

from mo_api.adapters.repo_ingest.gitingest_adapter import install_gitingest_clone_timeout
from mo_api.adapters.repo_ingest.worker import parse_request
from mo_api.config import Settings
from mo_api.adapters.repo_ingest.worker_client import _validate_settings
from mo_api.adapters.repo_ingest.worker_contract import (
    IngestLimitError,
    effective_clone_seconds,
    public_error_code,
    validate_max_content_bytes,
)
from mo_api.models.repo_ingest import visible_ingest_stages
from mo_api.models.repo import RepoCard
from mo_api.workflows.nodes.comparison_builder import _card_context
from mo_api.workflows.nodes.repo_ingest import _pending_repo_urls


def _request(max_bytes: int) -> dict:
    return {
        "v": 1,
        "repo_url": "https://github.com/o/r",
        "attempt_dir": ".",
        "max_bytes": max_bytes,
        "include_patterns": [],
        "exclude_patterns": [".git"],
    }


@pytest.mark.parametrize("limit", [50_000_000, 100_000_000, 200_000_000])
def test_content_limit_accepts_shared_upper_bound(limit: int, tmp_path) -> None:
    assert validate_max_content_bytes(limit) == limit
    assert _validate_settings(
        {
            "max_bytes": limit,
            "include_patterns": [],
            "exclude_patterns": [".git"],
        }
    )["max_bytes"] == limit
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    payload = _request(limit)
    payload["attempt_dir"] = str(attempt)
    assert parse_request(payload)["max_bytes"] == limit


@pytest.mark.parametrize("limit", [0, -1, 200_000_001])
def test_content_limit_rejects_outside_contract(limit: int) -> None:
    with pytest.raises(IngestLimitError):
        validate_max_content_bytes(limit)
    with pytest.raises(Exception, match="WORKER_BAD_REQUEST"):
        _validate_settings(
            {
                "max_bytes": limit,
                "include_patterns": [],
                "exclude_patterns": [".git"],
            }
        )


def test_clone_timeout_defaults_to_150_seconds() -> None:
    assert Settings.model_fields["repo_ingest_clone_timeout_seconds"].default == 150
    assert Settings(_env_file=None, repo_ingest_clone_timeout_seconds=150).repo_ingest_clone_timeout_seconds == 150
    with pytest.raises(ValidationError):
        Settings(_env_file=None, repo_ingest_clone_timeout_seconds=29)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, repo_ingest_clone_timeout_seconds=601)


def test_worker_request_uses_configured_clone_timeout(tmp_path) -> None:
    attempt = tmp_path / "attempt"
    attempt.mkdir()
    payload = _request(50_000_000)
    payload["attempt_dir"] = str(attempt)
    assert parse_request(payload)["clone_timeout_seconds"] == 150
    payload["clone_timeout_seconds"] = 90
    assert parse_request(payload)["clone_timeout_seconds"] == 90
    payload["clone_timeout_seconds"] = True
    with pytest.raises(Exception, match="WORKER_BAD_REQUEST"):
        parse_request(payload)
    payload["clone_timeout_seconds"] = 10
    with pytest.raises(Exception, match="WORKER_BAD_REQUEST"):
        parse_request(payload)


def test_installed_clone_timeout_replaces_gitingest_default() -> None:
    import gitingest.entrypoint as entry_mod

    install_gitingest_clone_timeout(150)
    cells = [cell.cell_contents for cell in entry_mod.clone_repo.__closure__ or ()]
    assert 150 in cells
    assert 60 not in cells


@pytest.mark.asyncio
async def test_parent_sends_clone_timeout(tmp_path, monkeypatch) -> None:
    from mo_api.adapters.repo_ingest.worker_client import RepoIngestWorkerClient

    class _Settings:
        repo_ingest_clone_timeout_seconds = 90

    class _Proc:
        def __init__(self) -> None:
            self.payload = b""
            self.returncode: int | None = None
            self._handle = None

        def communicate(self, payload: bytes, timeout: float | None = None):
            del timeout
            self.payload = payload
            self.returncode = 1
            return b"", b""

        def poll(self) -> int | None:
            return self.returncode

        def terminate(self) -> None:
            self.returncode = 1

        def wait(self, timeout: float | None = None) -> int:
            del timeout
            return 1

    monkeypatch.setattr("mo_api.config.get_settings", lambda: _Settings())
    proc = _Proc()
    attempt = tmp_path / "task-a" / "repo_ingest" / "attempts" / "a1"
    attempt.mkdir(parents=True)
    client = RepoIngestWorkerClient(task_id="task-a", snapshot_base=tmp_path, popen=lambda *a, **k: proc)
    with pytest.raises(Exception):
        await client.ingest(
            "https://github.com/o/r",
            attempt,
            {
                "max_bytes": 50_000_000,
                "include_patterns": [],
                "exclude_patterns": [".git"],
            },
            time.monotonic() + 20.0,
        )
    request = __import__("json").loads(proc.payload.decode("utf-8"))
    assert request["clone_timeout_seconds"] == 90


@pytest.mark.asyncio
async def test_git_command_uses_the_configured_clone_timeout() -> None:
    import sys
    import time

    import gitingest.clone as clone_mod

    install_gitingest_clone_timeout(1)
    started = time.monotonic()
    try:
        with pytest.raises(RuntimeError, match="timed out after 1 seconds"):
            await clone_mod.run_command(sys.executable, "-c", "import time; time.sleep(8)")
        assert time.monotonic() - started < 4
    finally:
        install_gitingest_clone_timeout(150)


def test_public_error_code_drops_raw_exception_text() -> None:
    class _Boom(Exception):
        pass

    secret = r"D:\secret\sk-live-token"
    assert public_error_code(_Boom(secret)) == "REPO_STAGE_FAILED"
    assert secret not in public_error_code(_Boom(secret))

    class _Coded(Exception):
        code = "CARD_RESULT_UNKNOWN"

    assert public_error_code(_Coded("hidden")) == "CARD_RESULT_UNKNOWN"


def test_clone_budget_uses_the_smaller_limit_and_rejects_a_negative() -> None:
    assert effective_clone_seconds(600, 90) == (90.0, "smaller")
    assert effective_clone_seconds(90, 600) == (90.0, "worker")
    assert effective_clone_seconds(180, None) == (180.0, "worker")
    with pytest.raises(IngestLimitError):
        effective_clone_seconds(-1, 90)
    with pytest.raises(IngestLimitError):
        effective_clone_seconds(None, None)


def test_published_index_does_not_rewrite_pending_early_stages() -> None:
    stored = {
        name: {"status": "pending", "output_hash": None, "completed_at": None}
        for name in (
            "ingest",
            "snapshot",
            "select",
            "split",
            "embed",
            "index",
            "card",
            "publish",
        )
    }
    for name in ("index", "card", "publish"):
        stored[name] = {
            "status": "completed",
            "output_hash": "abc",
            "completed_at": "2026-09-27T00:00:00Z",
        }
    view = visible_ingest_stages(stored)
    assert stored["ingest"]["status"] == "pending"
    assert view["ingest"]["status"] == "folded"
    assert view["ingest"]["covered_by"] == "publish"
    assert view["select"]["record"] == "absent"
    assert view["index"]["status"] == "completed"
    assert view["index"]["record"] == "own"
    assert view["publish"]["status"] == "completed"


def test_pending_urls_collapse_git_alias_when_published() -> None:
    published = {"https://github.com/o/r"}
    pending = _pending_repo_urls(
        [
            "https://github.com/o/r.git",
            "https://github.com/o/r/",
            "HTTPS://GitHub.com/o/r",
            "https://github.com/o/other",
        ],
        published,
        {"https://github.com/o/other"},
        1,
    )
    assert pending == ["https://github.com/o/other"]


def test_comparison_matches_git_alias_to_canonical_insight() -> None:
    card = RepoCard(
        id="c",
        task_id="t",
        repo_url="https://github.com/o/r.git",
        repo_name="r",
        summary="summary",
    )
    text = _card_context(
        card,
        [
            {
                "repo_url": "https://github.com/o/r",
                "type": "execution_path",
                "path": "main",
            }
        ],
    )
    assert "execution_path" in text
    other = _card_context(
        card,
        [{"repo_url": "https://github.com/o/other", "type": "execution_path"}],
    )
    assert "execution_path" not in other
