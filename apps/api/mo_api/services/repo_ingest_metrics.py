"""Repo ingest stage timing and whitelist progress copy (T1)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

STAGE_NAMES = frozenset(
    {
        "ingest",
        "snapshot",
        "select",
        "split",
        "embed",
        "index",
        "card",
        "publish",
    }
)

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
