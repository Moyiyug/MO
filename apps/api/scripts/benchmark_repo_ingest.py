"""Offline repo-ingest benchmark stub (T1 B0 / full-serial).

Run from repository root. Prepends apps/api onto sys.path; no persistent env var.
Does not load production .env or construct Settings.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import platform
import statistics
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_API_ROOT = Path(__file__).resolve().parents[1]
_WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from mo_api.services.repo_index_policy import select_index_content  # noqa: E402
from mo_api.services.repo_ingest_control import RepoSnapshotHandle  # noqa: E402
from mo_api.services.repo_ingest_metrics import (  # noqa: E402
    EMBEDDING_MODEL_CACHE_MISSING,
    NETWORK_ATTEMPT,
    OUTPUT_PATH_ESCAPES_ROOT,
    clear_recorded_metrics,
    measure_stage,
    onnx_minilm_cache_present,
    recorded_metrics,
)
from mo_api.services.repo_ingest_pipeline import (  # noqa: E402
    PipelineHooks,
    RepoIngestPipeline,
    RepoOutcome,
)
from mo_api.storage.vector_store import TaskVectorStore  # noqa: E402
from mo_api.tests.helpers.repo_ingest import generate_synthetic_digest  # noqa: E402

_VARIANTS = ("full-serial", "tiered-serial", "full-pipeline", "tiered-pipeline")
_GOAL = "检查入口与安装方式"

_DEFAULT_OUTPUT_ROOT = _WORKSPACE_ROOT / "output" / "benchmarks" / "repo-ingest"
_EXIT_CACHE_MISSING = 2
_EXIT_PATH_ESCAPE = 3
_EXIT_NETWORK = 4
_EXIT_USAGE = 1


class PathEscapeError(ValueError):
    """Output path is outside the allowed root."""


def _emit(code: str) -> None:
    print(code)
    print(code, file=sys.stderr)


def _resolve_under(base: Path, raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def validate_output_path(output: str, output_root: str | None) -> Path:
    if output_root:
        root = _resolve_under(_WORKSPACE_ROOT, output_root)
    else:
        root = _DEFAULT_OUTPUT_ROOT.resolve()
    resolved = _resolve_under(_WORKSPACE_ROOT, output)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PathEscapeError(OUTPUT_PATH_ESCAPES_ROOT) from exc
    return resolved


def _fail_network(*_args: Any, **_kwargs: Any) -> Any:
    _emit(NETWORK_ATTEMPT)
    raise SystemExit(_EXIT_NETWORK)


def install_network_guard() -> None:
    import httpx
    import urllib.request

    httpx.stream = _fail_network  # type: ignore[assignment]
    httpx.request = _fail_network  # type: ignore[assignment]
    urllib.request.urlopen = _fail_network  # type: ignore[assignment]


def _dependency_versions() -> dict[str, str]:
    versions: dict[str, str] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    try:
        import chromadb

        versions["chromadb"] = chromadb.__version__
    except Exception:
        versions["chromadb"] = "unavailable"
    try:
        import onnxruntime

        versions["onnxruntime"] = onnxruntime.__version__
    except Exception:
        versions["onnxruntime"] = "unavailable"
    return versions


def _selection(digest, variant: str):
    policy = "tiered" if variant.startswith("tiered") else "full"
    selection = select_index_content(
        digest,
        _GOAL,
        5000,
        policy,
        approved_seconds=180,
        seconds_per_chunk=0.05,
    )
    content = {
        path: digest.content[path]
        for path in selection.selected_paths
        if path in digest.content
    }
    return content, selection


async def _index_content(store: TaskVectorStore, digest, content: dict[str, str]) -> None:
    await store.add_chunks(content, source_uri=digest.source_uri)


async def _run_serial_once(digest, persist_dir: Path, variant: str):
    content, selection = _selection(digest, variant)
    store = TaskVectorStore(persist_dir.name, persist_dir=str(persist_dir))
    with measure_stage("ingest"):
        indexed = dict(content)
    await _index_content(store, digest, indexed)
    with measure_stage("card"):
        _ = len(digest.content)
    return selection


async def _run_pipeline_once(digest, persist_dir: Path, variant: str):
    content, selection = _selection(digest, variant)
    store = TaskVectorStore(persist_dir.name, persist_dir=str(persist_dir))

    async def clone(_position: int, _url: str):
        with measure_stage("ingest"):
            raw = json.dumps(
                sorted(content),
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            return RepoSnapshotHandle(
                snapshot_ref=hashlib.sha256(raw).hexdigest(),
                utf8_bytes=max(1, len(raw)),
                file_count=len(content),
            )

    async def embed(_position: int, _url: str, payload):
        return payload

    async def write(_position: int, _url: str, _payload):
        await _index_content(store, digest, content)
        return content

    async def card(_position: int, url: str, _payload):
        with measure_stage("card"):
            return RepoOutcome(_position, url, card={"repo_url": url})

    pipeline = RepoIngestPipeline(
        PipelineHooks(clone=clone, embed=embed, write=write, card=card),
        max_inflight=1,
        max_buffer_bytes=67_108_864,
        card_concurrency=1,
    )
    await pipeline.run([digest.source_uri])
    return selection


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MO repo-ingest benchmark stub (T1)")
    parser.add_argument("--dataset", required=True, choices=["synthetic"])
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--strict-offline", action="store_true")
    parser.add_argument("--output", required=True)
    parser.add_argument("--output-root", default=None)
    parser.add_argument("--seed", type=int, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        output_path = validate_output_path(args.output, args.output_root)
    except PathEscapeError:
        _emit(OUTPUT_PATH_ESCAPES_ROOT)
        return _EXIT_PATH_ESCAPE

    if args.strict_offline:
        if not onnx_minilm_cache_present():
            _emit(EMBEDDING_MODEL_CACHE_MISSING)
            return _EXIT_CACHE_MISSING
        install_network_guard()

    if args.variant not in _VARIANTS:
        _emit("VARIANT_NOT_SUPPORTED")
        return _EXIT_USAGE

    try:
        digest = generate_synthetic_digest(scenario=args.scenario, seed=args.seed)
        raw_seconds: list[float] = []
        stage_repeats: list[list[dict[str, Any]]] = []
        selection_summary: dict[str, Any] | None = None
        output_path.parent.mkdir(parents=True, exist_ok=True)
        started = datetime.now(timezone.utc).isoformat()
        runner = _run_pipeline_once if args.variant.endswith("pipeline") else _run_serial_once
        for index in range(max(1, args.repeats)):
            persist_dir = output_path.parent / "_work" / f"{args.variant}-repeat-{index}"
            persist_dir.mkdir(parents=True, exist_ok=True)
            clear_recorded_metrics()
            t0 = time.perf_counter()
            selection = asyncio.run(runner(digest, persist_dir, args.variant))
            raw_seconds.append(time.perf_counter() - t0)
            selection_summary = {
                "selected_files": len(selection.selected_paths),
                "deferred_files": len(selection.deferred_paths),
                "estimated_chunks": selection.estimated_chunks,
                "requires_full": selection.requires_full,
            }
            stage_repeats.append(
                [
                    {
                        "stage": item.stage,
                        "elapsed_ms": item.elapsed_ms,
                        "failed": item.failed,
                    }
                    for item in recorded_metrics()
                ]
            )
        payload = {
            "variant": args.variant,
            "dataset": args.dataset,
            "scenario": args.scenario,
            "repeats": args.repeats,
            "strict_offline": bool(args.strict_offline),
            "cache_present": onnx_minilm_cache_present(),
            "content_hash": digest.content_hash,
            "file_count": digest.file_count,
            "chunk_count": digest.chunk_count,
            "selection": selection_summary,
            "performance_claim": (
                "Local ONNX timing for this scenario only. "
                "Not a large or mixed-5 C-vs-B1 result."
            ),
            "kind_counts": digest.kind_counts,
            "file_hashes_sample": dict(list(digest.file_hashes.items())[:12]),
            "raw_seconds": raw_seconds,
            "median_seconds": statistics.median(raw_seconds),
            "stage_metrics": stage_repeats,
            "dependency_versions": _dependency_versions(),
            "machine_notes": {
                "cpu_count": os.cpu_count(),
                "platform": platform.platform(),
            },
            "cold_warm": {
                "definition": (
                    "Each repeat uses a new empty persist dir so collection writes "
                    "stay cold. MiniLM ONNX is used only from the local cache; "
                    "repeat 0 may be cold-session, later repeats may be warm-session. "
                    "index is collection.add wall (embed+write together). T1 does "
                    "not invent a pure embed number from add."
                ),
                "model_cache_present_before_run": True,
            },
            "started_at": started,
        }
        tmp = output_path.with_suffix(output_path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        tmp.replace(output_path)
        return 0
    except SystemExit:
        raise
    except Exception as exc:
        if str(exc) == NETWORK_ATTEMPT or type(exc).__name__ == "SystemExit":
            _emit(NETWORK_ATTEMPT)
            return _EXIT_NETWORK
        print(f"BENCHMARK_FAILED: {type(exc).__name__}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        return _EXIT_USAGE


if __name__ == "__main__":
    raise SystemExit(main())
