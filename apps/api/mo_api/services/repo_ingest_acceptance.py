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


_CACHE_STATUSES = ("hit", "reused_in_batch", "computed", "failed", "not_scheduled")


def _cache_count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise AcceptanceError("CACHE_ACCOUNTING")
    return value


def check_cache_accounting(
    *,
    requested: int,
    hit: int,
    computed: int,
    failed: int,
    reused_in_batch: int = 0,
    not_scheduled: int = 0,
) -> None:
    """Require one non-negative partition of every requested cache key."""
    requested_n = _cache_count(requested)
    hit_n = _cache_count(hit)
    reused_n = _cache_count(reused_in_batch)
    computed_n = _cache_count(computed)
    failed_n = _cache_count(failed)
    skipped_n = _cache_count(not_scheduled)
    if requested_n != hit_n + reused_n + computed_n + failed_n + skipped_n:
        raise AcceptanceError("CACHE_ACCOUNTING")


def check_cache_events(events: list) -> None:
    """One terminal status per cache key. A hit must be a verified cache read."""
    if not isinstance(events, list):
        raise AcceptanceError("CACHE_KEY_STATUS")
    allowed = set(_CACHE_STATUSES)
    seen: dict[str, str] = {}
    totals = {name: 0 for name in _CACHE_STATUSES}
    for event in events:
        if not isinstance(event, dict):
            raise AcceptanceError("CACHE_KEY_STATUS")
        key = event.get("key")
        status = event.get("status")
        if not isinstance(key, str) or not key:
            raise AcceptanceError("CACHE_KEY_STATUS")
        if not isinstance(status, str) or status not in allowed:
            raise AcceptanceError("CACHE_KEY_STATUS")
        if key in seen:
            raise AcceptanceError("CACHE_KEY_OVERLAP")
        if status == "hit" and event.get("cache_read_ok") is not True:
            raise AcceptanceError("CACHE_HIT_UNVERIFIED")
        seen[key] = status
        totals[status] += 1
    check_cache_accounting(
        requested=len(events),
        hit=totals["hit"],
        reused_in_batch=totals["reused_in_batch"],
        computed=totals["computed"],
        failed=totals["failed"],
        not_scheduled=totals["not_scheduled"],
    )


def phase_wall_time(stage_cpu_ms: list[float], wall_ms: float) -> float:
    """Return the node wall time. Concurrent stage CPU must not be summed into it."""
    if wall_ms < 0:
        raise AcceptanceError("NEGATIVE_WALL")
    return wall_ms


def check_wall_source(wall_ms: float, samples: list) -> None:
    """Wall is max(end) - min(start) from the injected clock, not the sum of spans."""
    if isinstance(wall_ms, bool) or not isinstance(wall_ms, (int, float)) or wall_ms < 0:
        raise AcceptanceError("WALL_SOURCE")
    if not isinstance(samples, list) or not samples:
        raise AcceptanceError("WALL_SOURCE")
    starts: list[float] = []
    ends: list[float] = []
    for sample in samples:
        if not isinstance(sample, tuple) or len(sample) != 2:
            raise AcceptanceError("WALL_SOURCE")
        start, end = sample
        if isinstance(start, bool) or not isinstance(start, (int, float)):
            raise AcceptanceError("WALL_SOURCE")
        if isinstance(end, bool) or not isinstance(end, (int, float)):
            raise AcceptanceError("WALL_SOURCE")
        if end < start:
            raise AcceptanceError("WALL_SOURCE")
        starts.append(float(start))
        ends.append(float(end))
    if float(wall_ms) != max(ends) - min(starts):
        raise AcceptanceError("WALL_SOURCE")
