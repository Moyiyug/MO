"""Repo ingest stage timing and whitelist progress copy (T1)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from ..models.repo_ingest import StageName

STAGE_NAMES = frozenset(get_args(StageName))

EMBEDDING_MODEL_CACHE_MISSING = "EMBEDDING_MODEL_CACHE_MISSING"
OUTPUT_PATH_ESCAPES_ROOT = "OUTPUT_PATH_ESCAPES_ROOT"
NETWORK_ATTEMPT = "NETWORK_ATTEMPT"

ONNX_MINILM_REQUIRED_FILES = (
    "config.json",
    "model.onnx",
    "special_tokens_map.json",
    "tokenizer_config.json",
    "tokenizer.json",
    "vocab.txt",
)

_LOCK = threading.Lock()
_RECORDED: list[StageMetricResult] = []


@dataclass
class StageMetricResult:
    stage: str
    elapsed_ms: float = 0.0
    failed: bool = False


def clear_recorded_metrics() -> None:
    with _LOCK:
        _RECORDED.clear()


def recorded_metrics() -> list[StageMetricResult]:
    with _LOCK:
        return list(_RECORDED)


def _record(result: StageMetricResult) -> None:
    with _LOCK:
        _RECORDED.append(result)


def default_onnx_minilm_cache_dir() -> Path:
    return Path.home() / ".cache" / "chroma" / "onnx_models" / "all-MiniLM-L6-v2"


def onnx_minilm_cache_present(cache_dir: Path | None = None) -> bool:
    root = Path(cache_dir) if cache_dir is not None else default_onnx_minilm_cache_dir()
    extracted = root / "onnx"
    if not extracted.is_dir():
        return False
    return all((extracted / name).is_file() for name in ONNX_MINILM_REQUIRED_FILES)


@contextmanager
def measure_stage(
    stage: str, clock: Callable[[], float] = time.perf_counter
) -> Iterator[StageMetricResult]:
    if stage not in STAGE_NAMES:
        raise ValueError(f"unknown ingest stage: {stage}")
    result = StageMetricResult(stage=stage)
    start = clock()
    try:
        yield result
    except BaseException:
        result.failed = True
        raise
    finally:
        result.elapsed_ms = (clock() - start) * 1000.0
        _record(result)


def _as_count(value: object) -> int:
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return number if number >= 0 else 0


def safe_progress(
    repo_position: object,
    repo_count: object,
    stage: object,
    processed: object,
    total: object,
) -> str:
    stage_name = stage if isinstance(stage, str) and stage in STAGE_NAMES else "unknown"
    return (
        f"repo {_as_count(repo_position)}/{_as_count(repo_count)} "
        f"stage={stage_name} {_as_count(processed)}/{_as_count(total)}"
    )


def safe_metric_line(
    stage: object,
    elapsed_ms: object,
    hit: object = None,
    computed: object = None,
    requested: object = None,
) -> str:
    """One NodeEvent line: stage name, integer milliseconds, and integer counts."""
    stage_name = stage if isinstance(stage, str) and stage in STAGE_NAMES else "unknown"
    return (
        f"stage={stage_name} elapsed_ms={_as_count(elapsed_ms)} "
        f"hit={_as_count(hit)} computed={_as_count(computed)} "
        f"requested={_as_count(requested)}"
    )


def _is_cancelled(exc: BaseException) -> bool:
    if getattr(exc, "needs_review", False):
        return True
    return type(exc).__name__ in {"CancelledError", "GraphInterrupt"}


@dataclass
class StageObservation:
    stage: str
    elapsed_ms: float = 0.0
    failed: bool = False
    cancelled: bool = False
    hit: int | None = None
    computed: int | None = None
    requested: int | None = None


@dataclass
class _StageTotal:
    elapsed_ms: float = 0.0
    failed: bool = False
    cancelled: bool = False
    hit: int = 0
    computed: int = 0
    requested: int = 0
    finished: bool = False
    seen: bool = False


class MetricSink:
    """Timings for one task, plan, repo, and attempt. Not the process-global list."""

    def __init__(
        self,
        task_id: str,
        plan_version: int,
        canonical_source_uri: str,
        attempt_id: str,
        *,
        clock: Callable[[], float] | None = None,
        prior: dict | None = None,
    ) -> None:
        self.task_id = task_id
        self.plan_version = plan_version
        self.canonical_source_uri = canonical_source_uri
        self.attempt_id = attempt_id
        self._clock = clock or time.perf_counter
        self._lock = threading.RLock()
        self._stages: dict[str, _StageTotal] = {}
        self._open: dict[str, float] = {}
        self._wall_start: float | None = None
        self._wall_ms: float | None = None
        self._repo = None
        self._record = None
        self._owner_id: str | None = None
        self._ledger = None
        if isinstance(prior, dict):
            self._load_prior(prior)

    def bind(self, repository, record, owner_id: str, ledger=None) -> None:
        self._repo = repository
        self._record = record
        self._owner_id = owner_id
        self._ledger = ledger

    def summary(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._payload()))

    def stage_finished(self, stage: str) -> bool:
        with self._lock:
            total = self._stages.get(stage)
            return bool(total and total.finished)

    def record_batch(
        self,
        stage: str,
        *,
        elapsed_ms: float,
        hit: int = 0,
        computed: int = 0,
        requested: int = 0,
        failed: bool = False,
        cancelled: bool = False,
        finished: bool = False,
    ) -> None:
        with self._lock:
            total = self._total(stage)
            total.seen = True
            total.elapsed_ms += float(elapsed_ms)
            total.hit += _as_count(hit)
            total.computed += _as_count(computed)
            total.requested += _as_count(requested)
            if failed:
                total.failed = True
            if cancelled:
                total.cancelled = True
            if finished and not total.failed and not total.cancelled:
                total.finished = True
        self.persist()

    def add_elapsed(
        self,
        stage: str,
        elapsed_ms: float,
        *,
        finished: bool = False,
        failed: bool = False,
        cancelled: bool = False,
        new_work: bool = True,
        persist: bool = True,
    ) -> None:
        with self._lock:
            if self._skip(stage, new_work):
                return
            total = self._total(stage)
            total.seen = True
            total.elapsed_ms += float(elapsed_ms)
            if failed:
                total.failed = True
            if cancelled:
                total.cancelled = True
            if finished and not total.failed and not total.cancelled:
                total.finished = True
        if persist:
            self.persist()

    def mark_failed(self, stage: str) -> None:
        with self._lock:
            total = self._total(stage)
            total.seen = True
            total.failed = True
        self.persist()

    def finish_stage(self, stage: str) -> None:
        with self._lock:
            total = self._total(stage)
            total.seen = True
            if not total.failed and not total.cancelled:
                total.finished = True
        self.persist()

    def replay(self, stage: str) -> None:
        """Re-enter a finished stage that does no new work. Duration stays put."""
        if stage not in STAGE_NAMES:
            raise ValueError(f"unknown ingest stage: {stage}")

    def open_wall(self) -> None:
        with self._lock:
            self._wall_start = self._clock()

    def close_wall(self) -> None:
        with self._lock:
            if self._wall_start is None:
                return
            span = (self._clock() - self._wall_start) * 1000.0
            self._wall_start = None
            self._wall_ms = span if self._wall_ms is None else self._wall_ms + span
        self.persist()

    def begin_stage(self, stage: str) -> None:
        with self._lock:
            if stage not in STAGE_NAMES:
                raise ValueError(f"unknown ingest stage: {stage}")
            self._open[stage] = self._clock()

    def end_stage(
        self,
        stage: str,
        *,
        failed: bool = False,
        cancelled: bool = False,
        hit: int | None = None,
        computed: int | None = None,
        requested: int | None = None,
        finished: bool = False,
        new_work: bool = True,
    ) -> None:
        with self._lock:
            start = self._open.pop(stage)
            if self._skip(stage, new_work):
                return
            total = self._total(stage)
            total.seen = True
            total.elapsed_ms += (self._clock() - start) * 1000.0
            if failed:
                total.failed = True
            if cancelled:
                total.cancelled = True
            if hit is not None:
                total.hit += _as_count(hit)
            if computed is not None:
                total.computed += _as_count(computed)
            if requested is not None:
                total.requested += _as_count(requested)
            if finished and not total.failed and not total.cancelled:
                total.finished = True
        self.persist()

    @contextmanager
    def measure(
        self,
        stage: str,
        *,
        new_work: bool = True,
        finished: bool = False,
        persist: bool = False,
    ) -> Iterator[StageObservation]:
        if stage not in STAGE_NAMES:
            raise ValueError(f"unknown ingest stage: {stage}")
        with self._lock:
            skip = self._skip(stage, new_work)
        observation = StageObservation(stage=stage)
        if skip:
            yield observation
            return
        start = self._clock()
        try:
            yield observation
        except BaseException as exc:
            if observation.cancelled or _is_cancelled(exc):
                observation.cancelled = True
            else:
                observation.failed = True
            raise
        finally:
            observation.elapsed_ms = (self._clock() - start) * 1000.0
            with self._lock:
                total = self._total(stage)
                total.seen = True
                total.elapsed_ms += observation.elapsed_ms
                if observation.failed:
                    total.failed = True
                if observation.cancelled:
                    total.cancelled = True
                if not observation.failed and not observation.cancelled:
                    if observation.hit is not None:
                        total.hit += _as_count(observation.hit)
                    if observation.computed is not None:
                        total.computed += _as_count(observation.computed)
                    if observation.requested is not None:
                        total.requested += _as_count(observation.requested)
                    if finished:
                        total.finished = True
            if persist:
                self.persist()

    def persist(self) -> None:
        repo = self._repo
        owner = self._owner_id
        if repo is None or owner is None:
            return
        record = self._record
        ledger = self._ledger
        if ledger is not None and getattr(ledger, "record", None) is not None:
            record = ledger.record
        if record is None:
            return
        attempt = record.attempt_id if isinstance(record.attempt_id, str) else ""
        if not attempt:
            attempt = self.attempt_id
        saved = repo.save_metric_summary(
            record.id,
            owner,
            attempt,
            record.revision_counter,
            self.summary(),
        )
        self._record = saved
        if ledger is not None:
            ledger.record = saved

    def _skip(self, stage: str, new_work: bool) -> bool:
        total = self._stages.get(stage)
        return bool(total and total.finished and not new_work)

    def _total(self, stage: str) -> _StageTotal:
        if stage not in STAGE_NAMES:
            raise ValueError(f"unknown ingest stage: {stage}")
        total = self._stages.get(stage)
        if total is None:
            total = _StageTotal()
            self._stages[stage] = total
        return total

    def _payload(self) -> dict:
        stages: dict[str, dict[str, object]] = {}
        for name, total in self._stages.items():
            if not total.seen:
                continue
            stages[name] = {
                "elapsed_ms": total.elapsed_ms,
                "failed": total.failed,
                "cancelled": total.cancelled,
                "hit": total.hit,
                "computed": total.computed,
                "requested": total.requested,
                "finished": total.finished,
            }
        payload: dict[str, object] = {
            "schema_version": 1,
            "task_id": self.task_id,
            "plan_version": self.plan_version,
            "canonical_source_uri": self.canonical_source_uri,
            "attempt_id": self.attempt_id,
            "stages": stages,
        }
        if self._wall_ms is not None:
            payload["wall_clock_ms"] = self._wall_ms
        return payload

    def _load_prior(self, prior: dict) -> None:
        if prior.get("schema_version") != 1:
            return
        if prior.get("task_id") != self.task_id:
            return
        if prior.get("canonical_source_uri") != self.canonical_source_uri:
            return
        wall = prior.get("wall_clock_ms")
        if isinstance(wall, (int, float)) and not isinstance(wall, bool):
            self._wall_ms = float(wall)
        raw_stages = prior.get("stages")
        if not isinstance(raw_stages, dict):
            return
        for name, raw in raw_stages.items():
            if name not in STAGE_NAMES or not isinstance(raw, dict):
                continue
            self._stages[name] = _StageTotal(
                elapsed_ms=_as_elapsed(raw.get("elapsed_ms")),
                failed=bool(raw.get("failed")),
                cancelled=bool(raw.get("cancelled")),
                hit=_as_count(raw.get("hit")),
                computed=_as_count(raw.get("computed")),
                requested=_as_count(raw.get("requested")),
                finished=bool(raw.get("finished")),
                seen=True,
            )


def _as_elapsed(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)
