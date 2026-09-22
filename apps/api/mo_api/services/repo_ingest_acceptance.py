"""Offline acceptance checks for repo-ingest quality. Not a speed claim."""

from __future__ import annotations


class AcceptanceError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def check_must_have(selected: set[str], must_have: set[str]) -> None:
    missing = sorted(must_have - selected)
    if missing:
        raise AcceptanceError("MUST_HAVE_MISSING")


def check_repo_results(expected: set[str], reported: set[str]) -> None:
    if expected != reported:
        raise AcceptanceError("REPO_RESULT_MISMATCH")


def check_source_uri(expected: str, actual: str) -> None:
    if expected != actual:
        raise AcceptanceError("SOURCE_URI_MISMATCH")


def check_cache_accounting(*, requested: int, hit: int, computed: int, failed: int) -> None:
    if failed and hit + computed + failed != requested:
        raise AcceptanceError("CACHE_HIT_MISCOUNT")
    if hit > requested or computed > requested:
        raise AcceptanceError("CACHE_HIT_MISCOUNT")


def phase_wall_time(stage_cpu_ms: list[float], wall_ms: float) -> float:
    """Return the node wall time. Concurrent stage CPU must not be summed into it."""
    if wall_ms < 0:
        raise AcceptanceError("NEGATIVE_WALL")
    return wall_ms
