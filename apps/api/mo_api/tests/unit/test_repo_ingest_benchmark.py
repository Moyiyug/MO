"""Quality gates for ingest acceptance. They do not invent a speedup."""

from __future__ import annotations

import pytest

from mo_api.services.repo_ingest_acceptance import (
    AcceptanceError,
    check_cache_accounting,
    check_must_have,
    check_repo_results,
    check_source_uri,
    phase_wall_time,
)


def test_dropped_must_have_fails():
    with pytest.raises(AcceptanceError) as caught:
        check_must_have({"README.md"}, {"README.md", "LICENSE"})
    assert caught.value.code == "MUST_HAVE_MISSING"


def test_swallowed_repo_fails():
    with pytest.raises(AcceptanceError):
        check_repo_results({"https://github.com/o/a", "https://github.com/o/b"}, {"https://github.com/o/a"})


def test_wrong_source_uri_fails():
    with pytest.raises(AcceptanceError):
        check_source_uri("https://github.com/o/a", "https://github.com/o/b")


def test_failure_is_not_a_cache_hit():
    with pytest.raises(AcceptanceError):
        check_cache_accounting(requested=4, hit=4, computed=0, failed=1)


def test_phase_wall_is_not_the_sum_of_concurrent_stages():
    assert phase_wall_time([300.0, 300.0], 300.0) == 300.0
