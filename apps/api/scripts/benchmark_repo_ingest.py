"""Offline repo-ingest benchmark.

Pipeline variants call the production v2 candidate path. Serial variants stay
on the legacy collection writer. Scenarios are in-process fixtures. This
script does not clone a remote repository or download a model.
"""

from __future__ import annotations

import argparse
import atexit
import asyncio
import hashlib
import inspect
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_API_ROOT = Path(__file__).resolve().parents[1]
_WORKSPACE_ROOT = Path(__file__).resolve().parents[3]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from mo_api.services.repo_index_policy import select_index_content  # noqa: E402
from mo_api.services.repo_ingest_acceptance import (  # noqa: E402
    AcceptanceError,
    check_cache_accounting,
    check_cache_events,
    check_must_have,
    check_repo_results,
    check_wall_source,
)
from mo_api.services.repo_ingest_control import (  # noqa: E402
    ExecutionGuard,
    RepoSnapshotHandle,
)
from mo_api.services.repo_ingest_metrics import (  # noqa: E402
    EMBEDDING_MODEL_CACHE_MISSING,
    NETWORK_ATTEMPT,
    OUTPUT_PATH_ESCAPES_ROOT,
    MetricSink,
    onnx_minilm_cache_present,
)
from mo_api.services.repo_ingest_pipeline import (  # noqa: E402
    PipelineHooks,
    RepoIngestPipeline,
    RepoOutcome,
)
from mo_api.storage.repo_chunking import CHUNKER_VERSION  # noqa: E402
from mo_api.storage.vector_store import TaskVectorStore  # noqa: E402
from mo_api.tests.helpers.repo_ingest import (  # noqa: E402
    DeterministicFakeEmbeddingFunction,
    SyntheticDigest,
    generate_synthetic_digest,
    load_manifest,
)

_VARIANTS = ("full-serial", "tiered-serial", "full-pipeline", "tiered-pipeline")
_SCENARIOS = ("small", "medium", "large", "mixed-5", "recovery")
_GOAL = "检查入口与安装方式"
_FINGERPRINT_KEYS = ("scenario", "seed", "variant", "policy", "chunker_version")
_APPROVED_SECONDS = 180
_SECONDS_PER_CHUNK = 0.05
_MAX_INFLIGHT = 1
_MAX_BUFFER_BYTES = 67_108_864
_CARD_CONCURRENCY = 1

_DEFAULT_OUTPUT_ROOT = _WORKSPACE_ROOT / "output" / "benchmarks" / "repo-ingest"
_EXIT_CACHE_MISSING = 2
_EXIT_PATH_ESCAPE = 3
_EXIT_NETWORK = 4
_EXIT_USAGE = 1

clone_hook = None
card_hook = None
clock_factory = None
_HELD_LOCKS: list["WorkLock"] = []


class PathEscapeError(ValueError):
    """Output path is outside the allowed root."""


class BenchClock:
    """Perf counter plus test-injected advances. Wall uses this clock only."""

    def __init__(self) -> None:
        self._origin = time.perf_counter()
        self._extra_ms = 0.0

    def now_ms(self) -> float:
        return (time.perf_counter() - self._origin) * 1000.0 + self._extra_ms

    def advance(self, ms: float) -> None:
        self._extra_ms += float(ms)

    def seconds(self) -> float:
        return self.now_ms() / 1000.0


class WorkLock:
    """Exclusive lock file. A second holder exits without writing a result."""

    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory)
        self.path = self.directory / "benchmark.lock"
        self._held = False

    def acquire(self) -> bool:
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        except FileExistsError:
            return False
        os.close(fd)
        self._held = True
        _HELD_LOCKS.append(self)
        return True

    def release(self) -> None:
        if not self._held:
            return
        self._held = False
        try:
            _HELD_LOCKS.remove(self)
        except ValueError:
            pass
        try:
            self.path.unlink()
        except OSError:
            pass


def _release_held_locks() -> None:
    for lock in list(_HELD_LOCKS):
        lock.release()


atexit.register(_release_held_locks)


def acquire_work_lock(directory: Path) -> WorkLock:
    lock = WorkLock(directory)
    if not lock.acquire():
        raise RuntimeError("BENCHMARK_LOCKED")
    return lock


def network_clone(*_args: Any, **_kwargs: Any) -> Any:
    """Remote clone entry. The benchmark must not call this."""
    _emit(NETWORK_ATTEMPT)
    raise SystemExit(_EXIT_NETWORK)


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


def _policy_for(variant: str) -> str:
    return "tiered" if variant.startswith("tiered") else "full"


def _path_kind(variant: str) -> str:
    return "v2" if variant.endswith("pipeline") else "legacy"


def _fingerprint(scenario: str, seed: int, variant: str) -> dict[str, Any]:
    return {
        "scenario": scenario,
        "seed": int(seed),
        "variant": variant,
        "policy": _policy_for(variant),
        "chunker_version": CHUNKER_VERSION,
    }


def _same_fingerprint(left: dict, right: dict) -> bool:
    return tuple(left.get(key) for key in _FINGERPRINT_KEYS) == tuple(
        right.get(key) for key in _FINGERPRINT_KEYS
    )


def _resolve_seed(seed: int | None) -> int:
    if seed is None:
        return int(load_manifest()["seed"])
    return int(seed)


def _new_clock() -> BenchClock:
    if clock_factory is not None:
        return clock_factory()
    return BenchClock()


def _as_digest(item: Any):
    from mo_api.models.repo import RepoDigest

    if isinstance(item, RepoDigest):
        return item
    return RepoDigest(
        summary=str(getattr(item, "summary", "")),
        tree=str(getattr(item, "tree", "")),
        content=dict(item.content),
        source_uri=str(item.source_uri),
    )


def _simulated_repo(suffix: str, seed: int, label: str) -> SyntheticDigest:
    manifest = load_manifest()
    content = {
        path: f"{label}\n{path}\nfixture\n" for path in manifest["must_have_paths"]
    }
    return SyntheticDigest(
        scenario=suffix.split("/", 1)[0],
        seed=seed,
        content=content,
        tree="\n".join(sorted(content)),
        summary=f"simulated {label}",
        source_uri=f"synthetic://{suffix}",
        file_hashes={
            path: hashlib.sha256(body.encode("utf-8")).hexdigest()
            for path, body in content.items()
        },
        content_hash=hashlib.sha256(label.encode("utf-8")).hexdigest(),
        file_count=len(content),
        chunk_count=len(content),
        kind_counts={"nl": len(content)},
    )


def _load_digests(scenario: str, seed: int) -> list[Any]:
    if scenario == "mixed-5":
        names = ("large", "about-10000", "medium", "small", "controlled-failure")
        return [
            _simulated_repo(f"mixed-5/{seed}/{name}", seed, name) for name in names
        ]
    if scenario == "recovery":
        return [_simulated_repo(f"recovery/{seed}", seed, "recovery")]
    return [generate_synthetic_digest(scenario=scenario, seed=seed)]


def _select_content(digest, variant: str):
    repo_digest = _as_digest(digest)
    selection = select_index_content(
        repo_digest,
        _GOAL,
        5000,
        _policy_for(variant),
        approved_seconds=_APPROVED_SECONDS,
        seconds_per_chunk=_SECONDS_PER_CHUNK,
    )
    content = {
        path: repo_digest.content[path]
        for path in selection.selected_paths
        if path in repo_digest.content
    }
    return repo_digest, content, selection


def _safe_code(exc: BaseException) -> str:
    from mo_api.adapters.repo_ingest.worker_contract import public_error_code

    return public_error_code(exc, fallback="BENCHMARK_REPO_FAILED")


async def _invoke(hook, *args):
    result = hook(*args)
    if inspect.isawaitable(result):
        return await result
    return result


def default_clone(position: int, url: str, digest, clock: BenchClock) -> RepoSnapshotHandle:
    del position, url, clock
    raw = json.dumps(
        sorted(digest.content),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return RepoSnapshotHandle(
        snapshot_ref=hashlib.sha256(raw).hexdigest(),
        utf8_bytes=max(1, len(raw)),
        file_count=len(digest.content),
    )


async def _clone(position: int, url: str, digest, clock: BenchClock) -> RepoSnapshotHandle:
    hook = clone_hook or default_clone
    handle = await _invoke(hook, position, url, digest, clock)
    if not isinstance(handle, RepoSnapshotHandle):
        error = TypeError("clone hook must return RepoSnapshotHandle")
        error.code = "CLONE_HANDLE_INVALID"  # type: ignore[attr-defined]
        raise error
    return handle


async def _card(position: int, url: str, payload, clock: BenchClock):
    if card_hook is None:
        return {"repo_url": url}
    return await _invoke(card_hook, position, url, payload, clock)


def _events_for(
    url: str,
    *,
    hit: int,
    reused_in_batch: int,
    computed: int,
    failed: int,
    not_scheduled: int,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []

    def _add(status: str, count: int, **extra: Any) -> None:
        for index in range(count):
            item: dict[str, Any] = {"key": f"{url}:{status}:{index}", "status": status}
            item.update(extra)
            events.append(item)

    _add("hit", hit, cache_read_ok=True)
    _add("reused_in_batch", reused_in_batch)
    _add("computed", computed)
    _add("failed", failed)
    _add("not_scheduled", not_scheduled)
    return events


def _store(task_id: str, persist_dir: Path, *, plan_version: int | None = None) -> TaskVectorStore:
    return TaskVectorStore(
        task_id,
        persist_dir=str(persist_dir),
        embedding_function=DeterministicFakeEmbeddingFunction(),
        plan_version=plan_version,
    )


def _open_engine(path: Path):
    from sqlmodel import SQLModel, create_engine

    from mo_api.storage import agent_tables as _agent_tables  # noqa: F401
    from mo_api.storage import repo_ingest_tables as _repo_tables  # noqa: F401
    from mo_api.storage import tables as _tables  # noqa: F401

    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(engine)
    return engine


def _seed_lease(engine, task_id: str, owner: str) -> None:
    from sqlmodel import Session

    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.tables import TaskTable

    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal=_GOAL,
                repo_urls=[],
                paper_urls=[],
                output_language="zh",
                permissions={},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=3600)


def _empty_cache() -> dict[str, int]:
    return {
        "requested": 0,
        "hit": 0,
        "reused_in_batch": 0,
        "computed": 0,
        "failed": 0,
        "not_scheduled": 0,
    }


def _add_cache(cache: dict[str, int], **parts: int) -> None:
    for key, value in parts.items():
        cache[key] = cache.get(key, 0) + int(value)


async def _legacy_repo(position: int, digest, variant: str, run_dir: Path, clock: BenchClock):
    url = str(digest.source_uri)
    indexed: set[str] = set()
    events: list[dict[str, Any]] = []
    cache = _empty_cache()
    code = None
    try:
        await _clone(position, url, digest, clock)
        _repo_digest, content, _selection = _select_content(digest, variant)
        store = _store(f"legacy{position}", run_dir / f"legacy-{position}")
        count = await store.add_chunks(content, source_uri=url)
        indexed = set(content)
        computed = int(count)
        _add_cache(cache, requested=computed, computed=computed)
        events = _events_for(
            url,
            hit=0,
            reused_in_batch=0,
            computed=computed,
            failed=0,
            not_scheduled=0,
        )
        await _card(position, url, content, clock)
        status = "ok"
    except Exception as exc:
        if getattr(exc, "needs_review", False):
            raise
        status = "failed"
        code = _safe_code(exc)
    row = {"source_uri": url, "status": status}
    if code:
        row["code"] = code
    return row, indexed, events, cache


async def _v2_repeat(digests, variant: str, run_dir: Path, clock: BenchClock, run_id: str):
    from mo_api.models.repo_ingest import canonical_source_uri
    from mo_api.services.repo_ingest_service import default_input_config
    from mo_api.workflows.nodes.repo_ingest import build_v2_candidate

    task_id = "b" + uuid.uuid4().hex
    owner = "benchmark-owner"
    plan_version = 1
    engine = _open_engine(run_dir / "bench.db")
    try:
        _seed_lease(engine, task_id, owner)
        store = _store(
            task_id,
            run_dir / "chroma",
            plan_version=plan_version,
        )
        ctx = type("BenchCtx", (), {"owner_id": owner})()
        guard = ExecutionGuard(task_id, plan_version, owner, run_id)
        config = default_input_config(None)
        config["policy"] = _policy_for(variant)
        by_url = {str(digest.source_uri): digest for digest in digests}
        indexed_by_uri: dict[str, set[str]] = {}
        events: list[dict[str, Any]] = []
        cache = _empty_cache()

        async def clone(position: int, url: str):
            return await _clone(position, url, by_url[url], clock)

        async def embed(position: int, url: str, _payload):
            del position
            repo_digest, content, selection = _select_content(by_url[url], variant)
            sink = MetricSink(
                task_id,
                plan_version,
                canonical_source_uri(url),
                run_id,
                clock=clock.seconds,
            )
            await build_v2_candidate(
                task_id,
                plan_version,
                url,
                repo_digest,
                store,
                ctx,
                _GOAL,
                selection,
                guard,
                sink,
                snapshot_base=str(run_dir),
                engine=engine,
                input_config=config,
            )
            stats = store.embedding_stats
            hit = int(stats.hit)
            computed = int(stats.computed)
            failed = int(getattr(stats, "failed", 0))
            reused = int(getattr(stats, "reused_in_batch", 0))
            skipped = int(getattr(stats, "not_scheduled", 0))
            requested = int(stats.requested)
            indexed_by_uri[url] = set(content)
            _add_cache(
                cache,
                requested=requested,
                hit=hit,
                reused_in_batch=reused,
                computed=computed,
                failed=failed,
                not_scheduled=skipped,
            )
            events.extend(
                _events_for(
                    url,
                    hit=hit,
                    reused_in_batch=reused,
                    computed=computed,
                    failed=failed,
                    not_scheduled=skipped,
                )
            )
            return content

        async def write(_position: int, _url: str, payload):
            return payload

        async def card(position: int, url: str, payload):
            await _card(position, url, payload, clock)
            return RepoOutcome(position, url, card={"repo_url": url})

        pipeline = RepoIngestPipeline(
            PipelineHooks(clone=clone, embed=embed, write=write, card=card),
            max_inflight=_MAX_INFLIGHT,
            max_buffer_bytes=_MAX_BUFFER_BYTES,
            card_concurrency=_CARD_CONCURRENCY,
        )
        outcomes = await pipeline.run([str(digest.source_uri) for digest in digests])
        rows = []
        for outcome in outcomes:
            row = {
                "source_uri": outcome.repo_url,
                "status": "failed" if outcome.safe_error_code else "ok",
            }
            if outcome.safe_error_code:
                row["code"] = outcome.safe_error_code
            rows.append(row)
        return rows, events, indexed_by_uri, cache
    finally:
        engine.dispose()


async def _index_repeat(scenario: str, seed: int, variant: str, run_dir: Path, clock: BenchClock, run_id: str):
    digests = [_as_digest(item) for item in _load_digests(scenario, seed)]
    expected = {str(digest.source_uri) for digest in digests}
    if _path_kind(variant) == "legacy":
        rows = []
        events: list[dict[str, Any]] = []
        indexed_by_uri: dict[str, set[str]] = {}
        cache = _empty_cache()
        for position, digest in enumerate(digests):
            row, indexed, repo_events, repo_cache = await _legacy_repo(
                position, digest, variant, run_dir, clock
            )
            rows.append(row)
            indexed_by_uri[row["source_uri"]] = indexed
            events.extend(repo_events)
            _add_cache(cache, **repo_cache)
        return rows, events, indexed_by_uri, expected, cache
    rows, events, indexed_by_uri, cache = await _v2_repeat(
        digests, variant, run_dir, clock, run_id
    )
    return rows, events, indexed_by_uri, expected, cache


def _check_repeat(
    rows,
    events,
    indexed_by_uri,
    must_have,
    speed,
    samples,
    expected: set[str],
    cache: dict[str, int],
) -> None:
    reported = {row["source_uri"] for row in rows}
    check_repo_results(expected, reported)
    check_cache_accounting(
        requested=cache["requested"],
        hit=cache["hit"],
        reused_in_batch=cache["reused_in_batch"],
        computed=cache["computed"],
        failed=cache["failed"],
        not_scheduled=cache["not_scheduled"],
    )
    if len(events) != cache["requested"]:
        raise AcceptanceError("CACHE_ACCOUNTING")
    check_cache_events(events)
    for row in rows:
        if row["status"] != "ok":
            continue
        check_must_have(set(indexed_by_uri.get(row["source_uri"], ())), set(must_have))
    check_wall_source(speed, samples)


def _baseline(work: Path, scenario: str) -> dict | None:
    found = []
    if not work.is_dir():
        return None
    for path in work.glob("*/result.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        fingerprint = payload.get("fingerprint")
        if not isinstance(fingerprint, dict) or fingerprint.get("scenario") != scenario:
            continue
        found.append((str(payload.get("started_at") or ""), str(path), fingerprint))
    if not found:
        return None
    found.sort()
    return found[0][2]


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary.replace(path)


def _public_rows(rows: list[dict]) -> list[dict[str, str]]:
    public = []
    for row in rows:
        item = {"source_uri": str(row["source_uri"]), "status": str(row["status"])}
        if row.get("code"):
            item["code"] = str(row["code"])
        public.append(item)
    return public


def _execute(args: argparse.Namespace, work: Path) -> int:
    seed = _resolve_seed(args.seed)
    scenario = args.scenario
    variant = args.variant
    fingerprint = _fingerprint(scenario, seed, variant)
    must_have = list(load_manifest()["must_have_paths"])
    exit_code = 0
    for _index in range(max(1, int(args.repeats))):
        run_id = str(uuid.uuid4())
        run_dir = work / run_id
        clock = _new_clock()
        started = datetime.now(timezone.utc).isoformat()
        start_ms = clock.now_ms()
        rows: list[dict] = []
        events: list[dict[str, Any]] = []
        indexed_by_uri: dict[str, set[str]] = {}
        indexed = False
        cancelled = False
        baseline = _baseline(work, scenario) if scenario == "recovery" else None
        if scenario == "recovery" and baseline is None:
            _load_digests(scenario, seed)
            cancelled = True
            quality = "CANCELLED"
        elif scenario == "recovery" and not _same_fingerprint(baseline or {}, fingerprint):
            _load_digests(scenario, seed)
            _emit("BENCHMARK_FINGERPRINT")
            quality = "BENCHMARK_FINGERPRINT"
        else:
            try:
                rows, events, indexed_by_uri, expected, cache = asyncio.run(
                    _index_repeat(scenario, seed, variant, run_dir, clock, run_id)
                )
                indexed = True
                quality = "pass"
            except Exception as exc:
                quality = _safe_code(exc)
                expected = set()
                cache = _empty_cache()
        end_ms = clock.now_ms()
        speed = end_ms - start_ms
        if indexed:
            try:
                _check_repeat(
                    rows,
                    events,
                    indexed_by_uri,
                    must_have,
                    speed,
                    [(start_ms, end_ms)],
                    expected,
                    cache,
                )
            except AcceptanceError as exc:
                quality = exc.code
        payload = {
            "run_id": run_id,
            "path": _path_kind(variant),
            "simulated": True,
            "variant": variant,
            "dataset": args.dataset,
            "scenario": scenario,
            "seed": seed,
            "policy": _policy_for(variant),
            "chunker_version": CHUNKER_VERSION,
            "fingerprint": fingerprint,
            "cancelled": cancelled,
            "quality": quality,
            "speed": speed,
            "repos": _public_rows(rows),
            "strict_offline": bool(args.strict_offline),
            "started_at": started,
            "performance_claim": "Simulated fixture only. Not a speed comparison.",
        }
        _write_json(run_dir / "result.json", payload)
        if quality != "pass":
            exit_code = 1
    return exit_code


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="MO repo-ingest benchmark")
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
    if args.scenario not in _SCENARIOS:
        _emit("SCENARIO_UNKNOWN")
        return _EXIT_USAGE

    work = output_path.parent / "_work"
    lock = WorkLock(work)
    if not lock.acquire():
        _emit("BENCHMARK_LOCKED")
        return _EXIT_USAGE
    try:
        return _execute(args, work)
    except SystemExit:
        raise
    except Exception as exc:
        _emit("BENCHMARK_FAILED")
        print(type(exc).__name__, file=sys.stderr)
        return _EXIT_USAGE
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
