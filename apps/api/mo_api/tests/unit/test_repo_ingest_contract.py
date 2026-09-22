"""S0 contract: content-byte limits, URL aliases, and public error codes."""

from __future__ import annotations

import pytest

from mo_api.adapters.repo_ingest.worker import parse_request
from mo_api.adapters.repo_ingest.worker_client import _validate_settings
from mo_api.adapters.repo_ingest.worker_contract import (
    IngestLimitError,
    public_error_code,
    validate_max_content_bytes,
)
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


def test_public_error_code_drops_raw_exception_text() -> None:
    class _Boom(Exception):
        pass

    secret = r"D:\secret\sk-live-token"
    assert public_error_code(_Boom(secret)) == "REPO_STAGE_FAILED"
    assert secret not in public_error_code(_Boom(secret))

    class _Coded(Exception):
        code = "CARD_RESULT_UNKNOWN"

    assert public_error_code(_Coded("hidden")) == "CARD_RESULT_UNKNOWN"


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
