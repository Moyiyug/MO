"""repo_ingest 节点：克隆/摄取仓库并构建 RepoCard。"""

from __future__ import annotations

from mo_api.services.repo_summary_text import readable_summary

import logging

from langgraph.errors import GraphInterrupt
from langgraph.types import Command, interrupt as checkpoint_interrupt
from ..step_approval import request_step_approval as interrupt

logger = logging.getLogger("mo_api.repo_ingest")

from ...agents.repo_card import build_repo_card
from ...config import get_settings
from ...models.enums import NodeStatus
from ...models.repo_ingest import RepoIngestNeedsReview
from sqlmodel import Session

from ...services.repo_ingest_metrics import onnx_minilm_cache_present
from ...storage.vector_store import ingest_needs_local_model
from ...services.repo_ingest_pipeline import PipelineHooks, RepoIngestPipeline, RepoOutcome
from ...services.report_seed_service import ReportSeedService
from ...services.repo_ingest_metrics import safe_metric_line, safe_progress
from ...storage import db
from ...storage.repositories import RepoCardRepository
from ..execute_context import get_context, maybe_skip_node, publish_node_event
from ..state import MOState

NODE_ID = "repo_ingest"


def _remember_sink(ctx, repo_url: str, sink) -> None:
    sinks = getattr(ctx, "ingest_metric_sinks", None)
    if not isinstance(sinks, dict):
        sinks = {}
        ctx.ingest_metric_sinks = sinks
    sinks[repo_url] = sink


def _lookup_sink(ctx, repo_url: str):
    sinks = getattr(ctx, "ingest_metric_sinks", None)
    if isinstance(sinks, dict):
        return sinks.get(repo_url)
    return None


def _metric_log(sink, stage: str) -> str:
    if sink is None:
        return safe_metric_line(stage, 0, 0, 0, 0)
    item = (sink.summary().get("stages") or {}).get(stage) or {}
    return safe_metric_line(
        stage,
        item.get("elapsed_ms", 0),
        item.get("hit", 0),
        item.get("computed", 0),
        item.get("requested", 0),
    )


def _open_metric_sink(task_id: str, plan_version: int, repo_url: str, ctx, ledger=None):
    from ...services.repo_ingest_metrics import MetricSink
    from ...storage.repo_ingest_repository import RepoIngestRepository

    record = _record_for(task_id, plan_version, repo_url)
    if record is None:
        return None
    attempt = record.attempt_id if isinstance(record.attempt_id, str) and record.attempt_id else ""
    if not attempt:
        attempt = ctx.owner_id or "owner"
    prior = record.metric_summary if isinstance(record.metric_summary, dict) else None
    sink = MetricSink(
        record.task_id,
        record.plan_version,
        record.canonical_source_uri,
        attempt,
        prior=prior,
    )
    if isinstance(record.attempt_id, str) and record.attempt_id:
        sink.bind(
            RepoIngestRepository(db.get_engine()),
            record,
            ctx.owner_id or "owner",
            ledger,
        )
    return sink


def _refresh_sink(sink, task_id: str, plan_version: int, repo_url: str, ctx) -> None:
    if sink is None or plan_version is None:
        return
    record = _record_for(task_id, plan_version, repo_url)
    if record is None or not isinstance(record.attempt_id, str) or not record.attempt_id:
        return
    from ...storage.repo_ingest_repository import RepoIngestRepository

    sink.bind(
        RepoIngestRepository(db.get_engine()),
        record,
        ctx.owner_id or "owner",
    )


def _pause_for_window(ctx: object, window: str) -> None:
    """Stop after a durable stage. Resume continues this same call."""
    if getattr(ctx, "ingest_fail_window", None) != window:
        return
    from ...storage.repo_ingest_repository import RepoIngestRepository
    records = RepoIngestRepository(db.get_engine()).list_by_task(ctx.task_id)
    interrupt(
        {
            "action": "repo_ingest_window",
            "targets": [{"repo_url": r.source_uri, "attempt_id": r.attempt_id, "reason_code": window}
                        for r in records if r.plan_version == ctx.plan_version],
            "requires_approval": True,
            "node": NODE_ID,
            "reason": window,
            "required_action": "继续已持久化的摄取阶段",
            "impact": "已完成阶段不会重做",
        }
    )


def _record_for(task_id: str, plan_version: int, repo_url: str):
    from ...models.repo_ingest import canonical_source_uri
    from ...storage.repo_ingest_repository import RepoIngestRepository

    wanted = canonical_source_uri(repo_url)
    for record in RepoIngestRepository(db.get_engine()).list_by_task(task_id):
        if record.plan_version == plan_version and record.source_uri == wanted:
            return record
    return None


def _stage_status(record: object, stage: str) -> str:
    stages = getattr(record, "stages", None) or {}
    raw = stages.get(stage) if isinstance(stages, dict) else None
    if isinstance(raw, dict):
        return str(raw.get("status") or "")
    return ""


def _completed_handle(task_id: str, plan_version: int, repo_url: str):
    from ...services.repo_ingest_control import RepoSnapshotHandle, snapshot_utf8_bytes
    from ...storage.repo_snapshot_store import RepoSnapshotStore

    record = _record_for(task_id, plan_version, repo_url)
    if record is None or _stage_status(record, "snapshot") != "completed":
        return None
    if not record.snapshot_ref:
        return None
    digest = RepoSnapshotStore(get_settings().chroma_index_dir).load(
        task_id, record.snapshot_ref
    )
    try:
        return RepoSnapshotHandle(
            snapshot_ref=record.snapshot_ref,
            utf8_bytes=snapshot_utf8_bytes(digest),
            file_count=len(digest.content),
        )
    finally:
        del digest


def _verified_snapshot_ref(store, task_id: str, digest) -> str | None:
    """Return the digest hash when that gzip is already stored. Does not save."""
    import hashlib

    from ...storage.repo_snapshot_store import RepoSnapshotError, _canonical_bytes

    ref = hashlib.sha256(_canonical_bytes(digest)).hexdigest()
    try:
        store.verify_content_hash(task_id, ref)
    except RepoSnapshotError:
        return None
    return ref


def _persist_snapshot(task_id: str, plan_version: int, repo_url: str, digest, ctx) -> str:
    from ...storage.repo_ingest_repository import RepoIngestRepository
    from ...storage.repo_snapshot_store import RepoSnapshotStore
    from ...services.repo_ingest_service import default_input_config

    base = get_settings().chroma_index_dir
    repo = RepoIngestRepository(db.get_engine(), snapshot_base=base)
    record = repo.get_or_create(
        task_id,
        plan_version,
        repo_url,
        default_input_config(get_settings()),
    )
    if _stage_status(record, "snapshot") == "completed" and record.snapshot_ref:
        return record.snapshot_ref
    owner = ctx.owner_id or "owner"
    attempt = record.attempt_id or owner
    store = RepoSnapshotStore(base)
    ref = _verified_snapshot_ref(store, task_id, digest)
    if ref is None:
        ref = store.save(task_id, digest)
    claimed = repo.claim_stage(record.id, "snapshot", owner, attempt, ref)
    repo.complete_stage(
        record.id,
        "snapshot",
        owner,
        attempt,
        claimed.revision_counter,
        {"snapshot_ref": ref, "output_hash": ref},
    )
    return ref


def _card_output_saved(task_id: str, plan_version: int, repo_url: str) -> bool:
    record = _record_for(task_id, plan_version, repo_url)
    return bool(record and record.card_output and not record.card_id)


def _pending_repo_urls(
    repo_urls: list[str],
    published_canonical: set[str],
    ingested: set[str],
    plan_version: int | None,
) -> list[str]:
    """Skip a published canonical repo. A new plan does not trust raw ingested aliases."""
    from ...models.repo_ingest import canonical_source_uri

    pending: list[str] = []
    seen: set[str] = set()
    for raw in repo_urls:
        try:
            canonical = canonical_source_uri(raw)
        except ValueError:
            continue
        if canonical in seen or canonical in published_canonical:
            continue
        seen.add(canonical)
        if plan_version is None and (raw in ingested or canonical in ingested):
            continue
        pending.append(raw)
    return pending


def _published_urls(task_id: str, plan_version: int) -> set[str]:
    from ...storage.repo_ingest_repository import RepoIngestRepository

    urls: set[str] = set()
    for record in RepoIngestRepository(db.get_engine()).list_by_task(task_id):
        if (
            record.plan_version == plan_version
            and record.published_collection
            and record.card_id
        ):
            urls.add(record.source_uri)
    return urls


# Clone failures worth one more attempt; INGEST_FORBIDDEN/INVALID/CONTENT_LIMIT are final.
_RETRYABLE_INGEST_CODES = frozenset(
    {"INGEST_NOT_FOUND", "INGEST_TRANSIENT", "INGEST_TIMEOUT", "INGEST_RESULT_UNKNOWN", "REPO_STAGE_FAILED"}
)


def _pattern_list(raw: object) -> list[str]:
    if not isinstance(raw, str) or not raw.strip():
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _clone_budget_seconds(settings) -> float:
    from ...adapters.repo_ingest.worker_contract import effective_clone_seconds

    seconds, _source = effective_clone_seconds(
        getattr(settings, "repo_ingest_worker_timeout_seconds", None),
        getattr(settings, "repo_ingest_approved_clone_seconds", None),
    )
    return seconds


def build_worker_ingest_kwargs(task_id: str) -> dict[str, object]:
    """Arguments that keep Git env changes inside the ingest child."""
    import time
    import uuid
    from pathlib import Path

    from ...adapters.repo_ingest.worker_client import RepoIngestWorkerClient

    settings = get_settings()
    base = str(settings.chroma_index_dir)
    attempt = Path(base) / task_id / "repo_ingest" / "attempts" / uuid.uuid4().hex
    attempt.mkdir(parents=True, exist_ok=True)
    return {
        "attempt_dir": str(attempt),
        "settings_snapshot": {
            "max_bytes": int(settings.repo_ingest_max_bytes),
            "include_patterns": _pattern_list(
                getattr(settings, "repo_ingest_include_patterns", "")
            ),
            "exclude_patterns": _pattern_list(
                getattr(settings, "repo_ingest_exclude_patterns", "")
            ),
        },
        "deadline": time.monotonic() + _clone_budget_seconds(settings),
        "task_id": task_id,
        "snapshot_base": base,
        "worker_client": RepoIngestWorkerClient(task_id=task_id, snapshot_base=base),
    }


async def _ingest_repo(ctx, task_id: str, repo_url: str):
    import inspect

    method = ctx.repo_adapter.ingest
    params = inspect.signature(method).parameters
    accepts_worker = "attempt_dir" in params or any(
        item.kind is inspect.Parameter.VAR_KEYWORD for item in params.values()
    )
    if accepts_worker:
        return await method(repo_url, **build_worker_ingest_kwargs(task_id))
    return await method(repo_url)


def _load_grant(record, settings):
    from ...models.repo_ingest import BudgetGrant

    raw = getattr(record, "budget", None)
    if isinstance(raw, dict) and raw.get("schema_version") == 1:
        return BudgetGrant.model_validate(raw)
    config = record.input_config if isinstance(record.input_config, dict) else {}
    max_chunks = config.get("max_chunks")
    if type(max_chunks) is not int or max_chunks < 1:
        max_chunks = int(settings.repo_index_max_chunks_per_repo)
    attempt = record.attempt_id if isinstance(record.attempt_id, str) else ""
    approved = getattr(settings, "repo_index_approved_seconds", 180)
    rate = getattr(settings, "repo_index_seconds_per_chunk", 0.05)
    if getattr(settings, "repo_retrieval_mode", "search_first") == "search_first":
        # Hash vectors at ingest; neural embedding happens per query on a few candidates.
        rate = getattr(settings, "repo_index_lexical_seconds_per_chunk", 0.002)
    return BudgetGrant(
        schema_version=1,
        task_id=record.task_id,
        plan_version=record.plan_version,
        canonical_source_uri=record.canonical_source_uri,
        attempt_id=attempt,
        approved_seconds=float(approved),
        seconds_per_chunk=float(rate),
        max_chunks=max_chunks,
    )


def _stamp_expansion(exc, record, grant) -> None:
    chunks, seconds = grant.cover_shortfall(int(getattr(exc, "estimated_chunks", 0) or 0))
    exc.shortfall_chunks = chunks
    exc.shortfall_seconds = float(seconds)
    exc.repo = record.canonical_source_uri
    exc.attempt_id = record.attempt_id or grant.attempt_id or ""


def _pending_key_names_repo(idempotency_key: str, raising_uri: str) -> bool:
    """True only when the key ends with the same ``:`` suffix persist uses."""
    if not raising_uri:
        return False
    return (idempotency_key or "").endswith(":" + raising_uri)


def _resume_owned_by_other(task_id: str, plan_version: int, raising_uri: str) -> bool:
    """True when a RESUME_PENDING expansion approval was already saved for another repo.

    Startup recovery resends that bare ``{"approved": true}``. It must not stick
    to whichever repo raises next.
    """
    from sqlmodel import Session

    from ...models.execution_control import InterruptKind, InterruptStatus
    from ...storage.repositories import PendingInterruptRepository
    from ...storage.repo_ingest_repository import RepoIngestRepository

    with Session(db.get_engine()) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
    if (
        pending is None
        or pending.kind is not InterruptKind.STEP_APPROVAL
        or pending.status is not InterruptStatus.RESUME_PENDING
        or pending.node != NODE_ID
        or pending.reason != "INDEX_EXPANSION_APPROVAL_REQUIRED"
    ):
        return False
    if _pending_key_names_repo(pending.idempotency_key or "", raising_uri):
        return False
    for record in RepoIngestRepository(db.get_engine()).list_by_task(task_id):
        if record.plan_version != plan_version or record.canonical_source_uri == raising_uri:
            continue
        raw = record.budget if isinstance(record.budget, dict) else {}
        approvals = raw.get("approvals") if isinstance(raw, dict) else None
        if isinstance(approvals, list) and approvals:
            return True
    return False


def _resolve_stale_expansion_resume(task_id: str) -> None:
    """Drop a RESUME_PENDING expansion step once its target grant is already saved."""
    from sqlmodel import Session

    from ...models.execution_control import InterruptKind, InterruptStatus
    from ...storage.repositories import PendingInterruptRepository

    with Session(db.get_engine()) as session:
        repo = PendingInterruptRepository(session)
        pending = repo.get_active(task_id)
        if (
            pending is None
            or pending.kind is not InterruptKind.STEP_APPROVAL
            or pending.status is not InterruptStatus.RESUME_PENDING
            or pending.node != NODE_ID
            or pending.reason != "INDEX_EXPANSION_APPROVAL_REQUIRED"
        ):
            return
        repo.resolve(task_id, pending.idempotency_key)


def _expansion_need(batch_chunks: int, record, grant) -> int:
    """Chunks one expansion approval must cover: the rest of the selection, not one batch.

    The vector store raises on the embed batch that crosses the grant (~32 chunks), so
    granting only that batch asked again on the next batch: ultralytics (selection
    estimated 8915 chunks, base grant 5000) needed 12 approvals of +32 and never
    finished (c028bdb9). The selection's own estimate minus what was already
    reserved is the honest size of the expansion; the batch is the floor.
    """
    selection = getattr(record, "selection", None)
    stats = selection.get("stats") if isinstance(selection, dict) else getattr(selection, "stats", None)
    if stats is not None and not isinstance(stats, dict):
        stats = getattr(stats, "model_dump", lambda: None)()
    estimated = stats.get("estimated_chunks") if isinstance(stats, dict) else None
    reserved = int(getattr(grant, "reserved_chunks", 0) or 0)
    rest = int(estimated) - reserved if isinstance(estimated, (int, float)) else 0
    return max(int(batch_chunks), rest, 0)


def _goal_text(state) -> str:
    raw = state.get("goal") if hasattr(state, "get") else ""
    return raw if isinstance(raw, str) else ""


def _select_index(digest, goal: str, grant):
    from ...services.repo_index_policy import select_index_content
    from ...services.repo_ingest_service import default_input_config

    settings = get_settings()
    config = default_input_config(settings)
    return select_index_content(
        digest,
        goal or "",
        int(config["max_chunks"]),
        str(config["policy"]),
        skip_low_value=bool(getattr(settings, "repo_index_skip_low_value", False)),
        approved_seconds=grant.second_limit(),
        seconds_per_chunk=float(grant.seconds_per_chunk),
        elapsed_seconds=float(grant.elapsed_seconds),
    )


def _guard_recorded_identity(task_id, plan_version, repo_url, goal: str, settings) -> None:
    """Reject a stored goal or config change before any new collection is written."""
    from ...models.repo_ingest import goal_hash
    from ...services.repo_ingest_service import default_input_config
    from ...storage.repo_ingest_repository import RepoIngestConflict, RepoIngestRepository

    try:
        record = _record_for(task_id, plan_version, repo_url)
    except ValueError:
        return
    if record is None:
        return
    RepoIngestRepository(db.get_engine()).get_or_create(
        task_id,
        plan_version,
        repo_url,
        default_input_config(settings),
    )
    raw = record.selection
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        return
    if raw.get("goal_hash") != goal_hash(goal):
        raise RepoIngestConflict("INGEST_GOAL_CHANGED")


def _manifest_payload(record, selection, goal: str, fingerprint: str | None) -> dict:
    from ...models.repo_ingest import SelectionManifest, SelectionStats, goal_hash
    from ...services.repo_index_policy import index_policy_version
    from ...storage.repo_chunking import CHUNKER_VERSION

    policy_name = "full"
    if isinstance(record.input_config, dict):
        raw_policy = record.input_config.get("policy")
        if isinstance(raw_policy, str) and raw_policy:
            policy_name = raw_policy
    policy_version = index_policy_version(policy_name)
    manifest = SelectionManifest(
        schema_version=1,
        snapshot_ref=str(record.snapshot_ref or ""),
        canonical_source_uri=record.canonical_source_uri,
        plan_version=record.plan_version,
        goal_hash=goal_hash(goal),
        config_hash=record.config_hash,
        policy_version=policy_version,
        chunker_version=CHUNKER_VERSION,
        embedding_fingerprint=fingerprint,
        selected_paths=list(selection.selected_paths),
        deferred_paths=list(selection.deferred_paths),
        reasons={str(key): str(value) for key, value in selection.reasons.items()},
        stats=SelectionStats(
            selected_files=len(selection.selected_paths),
            deferred_files=len(selection.deferred_paths),
            estimated_chunks=int(selection.estimated_chunks),
        ),
    )
    return manifest.model_dump(mode="json")


def _indexed_content(digest, manifest: dict) -> dict[str, str]:
    from ...storage.repo_ingest_repository import RepoIngestConflict

    paths = manifest.get("selected_paths")
    if not isinstance(paths, list):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    return {
        path: digest.content[path]
        for path in paths
        if isinstance(path, str) and path in digest.content
    }


def _reusable_candidate(record, store, expected_ids: set[str]):
    from ...models.repo_ingest import selection_manifest_hash
    from ...storage.vector_store import CandidateIndex

    stage = record.stages.get("index") if isinstance(record.stages, dict) else None
    if not isinstance(stage, dict):
        return None
    if stage.get("status") != "completed" or stage.get("verified") is not True:
        return None
    if not isinstance(record.selection, dict):
        return None
    if stage.get("manifest_hash") != selection_manifest_hash(record.selection):
        return None
    name = stage.get("candidate_collection")
    if not isinstance(name, str) or not name:
        return None
    # Cache hits do not skip this read. A missing or different id set rebuilds.
    view = store.read_candidate(name)
    if (
        view is None
        or len(view.chunk_manifest_hash) != 64
        or view.count != len(expected_ids)
        or len(view.ids) != view.count
        or set(view.ids) != expected_ids
    ):
        return None
    fingerprint = record.selection.get("embedding_fingerprint")
    if not isinstance(fingerprint, str) or len(fingerprint) != 64:
        fingerprint = store.embedding_fingerprint()
    if not isinstance(fingerprint, str) or len(fingerprint) != 64:
        return None
    return CandidateIndex(
        collection_name=name,
        fingerprint=fingerprint,
        expected_count=len(expected_ids),
        actual_count=view.count,
        chunk_manifest_hash=view.chunk_manifest_hash,
    )


async def build_v2_candidate(
    task_id,
    plan_version,
    repo_url,
    digest,
    vector_store,
    ctx,
    goal,
    selection,
    guard,
    metric_sink,
    ledger=None,
    *,
    snapshot_base=None,
    engine=None,
    input_config=None,
    snapshot_handle=None,
):
    """Call ``_build_v2_candidate`` with this guard and metric sink."""
    from ...services.repo_ingest_control import ExecutionGuard
    from ...storage.vector_store import RepoVectorError

    if not isinstance(guard, ExecutionGuard) or metric_sink is None:
        raise RepoVectorError("INGEST_EXECUTION_LOST")

    async def _call():
        return await _build_v2_candidate(
            task_id,
            plan_version,
            repo_url,
            digest,
            vector_store,
            ctx,
            goal,
            selection,
            ledger=ledger,
            metric_sink=metric_sink,
            guard=guard,
            snapshot_base=snapshot_base,
            engine=engine,
            input_config=input_config,
            snapshot_handle=snapshot_handle,
        )

    if engine is None:
        return await _call()
    previous = db.get_engine
    db.get_engine = lambda: engine
    try:
        return await _call()
    finally:
        db.get_engine = previous


async def _build_v2_candidate(
    task_id,
    plan_version,
    repo_url,
    digest,
    vector_store,
    ctx,
    goal,
    selection,
    ledger=None,
    metric_sink=None,
    guard=None,
    snapshot_base=None,
    engine=None,
    input_config=None,
    snapshot_handle=None,
):
    from ...models.repo_ingest import RepoIdentity, goal_hash, selection_manifest_hash
    from ...services.repo_ingest_control import ExecutionGuard, RepoSnapshotHandle
    from ...services.repo_ingest_service import default_input_config
    from ...storage.repo_chunking import content_digest_hash, iter_chunks
    from ...storage.repo_ingest_repository import RepoIngestConflict, RepoIngestRepository
    from ...storage.repo_snapshot_store import RepoSnapshotError, RepoSnapshotStore
    from ...storage.vector_store import RepoVectorError

    if snapshot_base is None or input_config is None:
        settings = get_settings()
    else:
        settings = None
    base = snapshot_base if snapshot_base is not None else settings.chroma_index_dir
    eng = engine if engine is not None else db.get_engine()
    config = input_config if input_config is not None else default_input_config(settings)
    repo = RepoIngestRepository(eng, snapshot_base=base)
    record = repo.get_or_create(
        task_id,
        plan_version,
        repo_url,
        config,
    )
    ctx_owner = getattr(ctx, "owner_id", None)
    if guard is not None:
        if (
            not isinstance(guard, ExecutionGuard)
            or guard.task_id != task_id
            or guard.plan_version != plan_version
            or not isinstance(ctx_owner, str)
            or ctx_owner != guard.owner_id
        ):
            raise RepoVectorError("INGEST_EXECUTION_LOST")
        owner = guard.owner_id
        attempt = guard.attempt_id
    else:
        owner = ctx_owner
        if not isinstance(owner, str) or not owner:
            raise RepoVectorError("INGEST_EXECUTION_LOST")
        attempt = record.attempt_id or owner
        guard = ExecutionGuard(task_id, plan_version, owner, attempt)
    digest_hash = content_digest_hash(digest.content)
    snapshot = RepoSnapshotStore(base)
    ref = None
    if isinstance(snapshot_handle, RepoSnapshotHandle):
        try:
            snapshot.verify_content_hash(task_id, snapshot_handle.snapshot_ref)
        except RepoSnapshotError:
            ref = None
        else:
            ref = snapshot_handle.snapshot_ref
    if ref is None:
        ref = snapshot.save(task_id, digest)
    if record.stages.get("snapshot", {}).get("status") != "completed":
        claimed = repo.claim_stage(record.id, "snapshot", owner, attempt, ref)
        record = repo.complete_stage(
            record.id,
            "snapshot",
            owner,
            attempt,
            claimed.revision_counter,
            {"snapshot_ref": ref, "output_hash": ref},
        )
    goal_text = goal if isinstance(goal, str) else ""
    stored = record.selection if isinstance(record.selection, dict) else None
    if stored is not None and stored.get("schema_version") == 1:
        if stored.get("goal_hash") != goal_hash(goal_text):
            raise RepoIngestConflict("INGEST_GOAL_CHANGED")
    from ...services.repo_index_policy import index_policy_version

    policy_name = str(config.get("policy") or "full")
    keep_stored = (
        isinstance(stored, dict)
        and stored.get("schema_version") == 1
        and stored.get("policy_version") == index_policy_version(policy_name)
    )
    if not keep_stored:
        if selection is None:
            raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
        if not isinstance(attempt, str) or not attempt:
            raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
        record = repo.save_selection(
            record.id,
            owner,
            attempt,
            record.revision_counter,
            _manifest_payload(
                record,
                selection,
                goal_text,
                vector_store.embedding_fingerprint(),
            ),
        )
    if ledger is not None:
        ledger.record = record
    if metric_sink is not None and ledger is not None:
        metric_sink.bind(repo, ledger.record, owner, ledger)
    if not isinstance(record.selection, dict):
        raise RepoIngestConflict("INGEST_OUTPUT_INVALID")
    identity = RepoIdentity(task_id, plan_version, repo_url, digest_hash, None)
    import time

    split_started = time.perf_counter()
    chunks = list(iter_chunks(identity, _indexed_content(digest, record.selection)))
    if metric_sink is not None:
        metric_sink.add_elapsed(
            "split",
            (time.perf_counter() - split_started) * 1000.0,
            finished=True,
            new_work=not metric_sink.stage_finished("split"),
            persist=ledger is not None,
        )
    expected_ids = {chunk.id for chunk in chunks}
    reusable = _reusable_candidate(record, vector_store, expected_ids)
    if reusable is not None:
        if metric_sink is not None:
            metric_sink.replay("embed")
            metric_sink.replay("index")
            metric_sink.replay("split")
        return reusable
    if not isinstance(attempt, str) or not attempt:
        raise RepoIngestConflict("INGEST_STAGE_CONFLICT")
    candidate = await vector_store.build_candidate(
        record.id,
        identity,
        chunks,
        attempt,
        guard=guard,
        compute_grant=ledger,
        metric_sink=metric_sink,
    )
    current = ledger.record if ledger is not None else record
    stored_selection = (
        current.selection if isinstance(current.selection, dict) else record.selection
    )
    saved = repo.mark_index_verified(
        current.id,
        owner,
        attempt,
        current.revision_counter,
        collection_name=candidate.collection_name,
        manifest_hash=selection_manifest_hash(stored_selection),
        embedding_fingerprint=candidate.fingerprint,
    )
    if ledger is not None:
        ledger.record = saved
    return candidate


async def _publish_v2_card(
    task_id,
    plan_version,
    repo_url,
    digest,
    candidate,
    ctx,
    failpoint: str | None = None,
    metric_sink=None,
):
    from ...services.repo_ingest_service import RepoIngestService, default_input_config

    service = RepoIngestService(
        db.get_engine(),
        gateway=ctx.model_gateway,
        vector_store=ctx.vector_store_factory(task_id),
        owner_id=ctx.owner_id or "owner",
        task_id=task_id,
        plan_version=plan_version,
        source_uri=repo_url,
        digest=digest,
        candidate=candidate,
        config=default_input_config(get_settings()),
        goal="",
        failpoint=failpoint,
        metric_sink=metric_sink,
    )
    card = await service.run_serial_card()
    if card is None and failpoint == "card_output_saved":
        return None
    if card is None:
        raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", repo_url)
    return card


def _load_published_card(task_id: str, plan_version: int, repo_url: str) -> dict | None:
    from ...storage.repo_ingest_repository import RepoIngestRepository

    for record in RepoIngestRepository(db.get_engine()).list_by_task(task_id):
        if (
            record.plan_version == plan_version
            and record.source_uri == repo_url
            and record.card_id
        ):
            with Session(db.get_engine()) as session:
                row = RepoCardRepository(session).get(record.card_id)
            if row is None:
                return None
            return row.model_dump(mode="json")
    return None


async def _repo_ingest_impl(state: MOState) -> MOState:
    task_id = state.get("task_id", "")
    ctx = get_context(task_id)
    permissions = state.get("permissions") or {}

    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}

    if not permissions.get("allow_repo_clone", True):
        decision = interrupt(
            {
                "action": "repo_clone",
                "targets": [{"repo_url": url} for url in state.get("repo_urls", [])],
                "requires_approval": True,
                "node": NODE_ID,
            }
        )
        if not decision.get("approved"):
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.FAILED,
                error_message="仓库克隆未获批准",
                logs=["repo clone rejected by user"],
            )
            raise RuntimeError("clone not approved")

    await publish_node_event(
        ctx,
        NODE_ID,
        NodeStatus.RUNNING,
        input_summary="正在摄取仓库",
        logs=["repo ingest started"],
    )

    repo_cards = list(state.get("repo_cards") or [])
    evidence_items = list(state.get("evidence_items") or [])
    ingested_repos = list(state.get("ingested_repos") or [])
    errors = list(state.get("errors") or [])
    all_evidence_ids: list[str] = []
    vector_store = ctx.vector_store_factory(task_id)
    repo_urls = list(state.get("repo_urls") or [])
    repo_count = len(repo_urls)
    settings = get_settings()
    plan_version = getattr(ctx, "plan_version", None)
    if plan_version is not None and ingest_needs_local_model() and not onnx_minilm_cache_present():
        decision = interrupt(
            {
                "action": "embedding_cache",
                "targets": [{"repo_url": url} for url in repo_urls],
                "requires_approval": True,
                "node": NODE_ID,
                "reason": "EMBEDDING_MODEL_CACHE_MISSING",
                "required_action": "停止并由部署者预置本地模型缓存",
                "impact": "缺少本地向量模型缓存时不能摄取仓库",
            }
        )
        if not decision.get("approved") or not onnx_minilm_cache_present():
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.FAILED,
                error_message="缺少本地模型缓存",
                logs=["embedding cache missing"],
            )
            raise RuntimeError("embedding cache missing")

    goal_text = _goal_text(state)
    if plan_version is not None:
        for repo_url in repo_urls:
            _guard_recorded_identity(
                task_id, plan_version, repo_url, goal_text, settings
            )

    published_urls = _published_urls(task_id, plan_version) if plan_version is not None else set()
    pending = _pending_repo_urls(
        repo_urls, published_urls, set(ingested_repos), plan_version
    )
    skipped: list[str] = []
    if plan_version is None:
        for repo_url in list(pending):
            with Session(db.get_engine()) as session:
                if RepoCardRepository(session).exists_for_repo(task_id, repo_url):
                    ingested_repos.append(repo_url)
                    skipped.append(repo_url)
        pending = [url for url in pending if url not in skipped]
    else:
        for repo_url in published_urls:
            if repo_url not in ingested_repos:
                ingested_repos.append(repo_url)
                card = _load_published_card(task_id, plan_version, repo_url)
                if card is not None:
                    repo_cards.append(card)

    # Resume skips the pipeline once the repo is published, so this call is the
    # first interrupt of that execution and consumes the saved resume value.
    consumed_publish_pause = False
    if (
        plan_version is not None
        and published_urls
        and getattr(ctx, "ingest_fail_window", None) == "after_publish"
    ):
        _pause_for_window(ctx, "after_publish")
        consumed_publish_pause = True

    prepared_for: dict[str, tuple] = {}
    open_digest: dict[str, object] = {}

    def _load_digest(repo_url: str, handle: object):
        from ...services.repo_ingest_control import RepoSnapshotHandle
        from ...storage.repo_snapshot_store import RepoSnapshotStore

        if plan_version is not None:
            if not isinstance(handle, RepoSnapshotHandle):
                raise RuntimeError("REPO_STAGE_FAILED")
            return RepoSnapshotStore(get_settings().chroma_index_dir).load(
                task_id, handle.snapshot_ref
            )
        cached = open_digest.get(repo_url)
        if cached is None:
            raise RuntimeError("REPO_STAGE_FAILED")
        return cached

    async def _clone(_position: int, repo_url: str):
        import time

        from ...models.repo_ingest import canonical_source_uri
        from ...services.repo_ingest_control import RepoSnapshotHandle, snapshot_utf8_bytes
        from ...services.repo_ingest_metrics import MetricSink

        if plan_version is not None:
            existing = _completed_handle(task_id, plan_version, repo_url)
            if existing is not None:
                sink = _open_metric_sink(task_id, plan_version, repo_url, ctx)
                if sink is not None:
                    sink.replay("ingest")
                    sink.replay("snapshot")
                    sink.open_wall()
                    _remember_sink(ctx, repo_url, sink)
                _pause_for_window(ctx, "after_snapshot")
                return existing
        started = time.perf_counter()
        _mark_progress(task_id, _position + 1, repo_count, repo_url, "克隆并读取仓库")
        digest = await _ingest_repo(ctx, task_id, repo_url)
        ingest_ms = (time.perf_counter() - started) * 1000.0
        if plan_version is not None:
            snap_started = time.perf_counter()
            ref = _persist_snapshot(task_id, plan_version, repo_url, digest, ctx)
            sink = _open_metric_sink(task_id, plan_version, repo_url, ctx)
            if sink is not None:
                sink.open_wall()
                sink.add_elapsed("ingest", ingest_ms, finished=True)
                sink.add_elapsed(
                    "snapshot",
                    (time.perf_counter() - snap_started) * 1000.0,
                    finished=True,
                )
                _remember_sink(ctx, repo_url, sink)
            handle = RepoSnapshotHandle(
                snapshot_ref=ref,
                utf8_bytes=snapshot_utf8_bytes(digest),
                file_count=len(digest.content),
            )
            del digest
            _pause_for_window(ctx, "after_snapshot")
            return handle
        import hashlib

        from ...storage.repo_snapshot_store import _canonical_bytes

        try:
            canonical = canonical_source_uri(repo_url)
        except ValueError:
            canonical = repo_url
        sink = MetricSink(task_id, 0, canonical, "legacy")
        sink.open_wall()
        sink.add_elapsed("ingest", ingest_ms, finished=True, persist=False)
        _remember_sink(ctx, repo_url, sink)
        raw = _canonical_bytes(digest)
        handle = RepoSnapshotHandle(
            snapshot_ref=hashlib.sha256(raw).hexdigest(),
            utf8_bytes=len(raw),
            file_count=len(digest.content),
        )
        open_digest[repo_url] = digest
        return handle

    held: dict[str, object] = {}

    async def _embed(position: int, repo_url: str, handle):
        held[repo_url] = handle
        sink = _lookup_sink(ctx, repo_url)
        logs = [safe_progress(position + 1, repo_count, "ingest", 1, 1)]
        if sink is not None:
            logs.append(_metric_log(sink, "ingest"))
        await publish_node_event(
            ctx,
            NODE_ID,
            NodeStatus.RUNNING,
            logs=logs,
        )
        return handle

    async def _write(position: int, repo_url: str, handle):
        _mark_progress(task_id, position + 1, repo_count, repo_url, "建立索引与生成仓库卡片")
        from ...services.repo_index_policy import IndexExpansionApprovalRequired
        from ...storage.repo_ingest_repository import BudgetLedger, RepoIngestRepository
        from ...storage.vector_store import RepoVectorError

        digest = _load_digest(repo_url, handle)
        try:
            if plan_version is not None:
                record = _record_for(task_id, plan_version, repo_url)
                if record is None:
                    raise RuntimeError("REPO_STAGE_FAILED")
                grant = _load_grant(record, settings)
                ledger = BudgetLedger(
                    RepoIngestRepository(
                        db.get_engine(),
                        snapshot_base=get_settings().chroma_index_dir,
                    ),
                    record,
                    grant,
                    ctx.owner_id or "owner",
                )
                sink = _lookup_sink(ctx, repo_url)
                if sink is not None:
                    sink.bind(
                        RepoIngestRepository(
                            db.get_engine(),
                            snapshot_base=get_settings().chroma_index_dir,
                        ),
                        record,
                        ctx.owner_id or "owner",
                        ledger,
                    )
                from ...services.repo_index_policy import index_policy_version
                from ...services.repo_ingest_service import default_input_config

                stored = record.selection if isinstance(record.selection, dict) else None
                policy_name = str(default_input_config(settings).get("policy") or "full")
                version_ok = (
                    isinstance(stored, dict)
                    and stored.get("schema_version") == 1
                    and stored.get("policy_version") == index_policy_version(policy_name)
                )
                selection = None
                if not version_ok:
                    import time

                    select_started = time.perf_counter()
                    try:
                        selection = _select_index(digest, goal_text, grant)
                    except IndexExpansionApprovalRequired as exc:
                        _stamp_expansion(exc, record, grant)
                        raise
                    if sink is not None:
                        sink.add_elapsed(
                            "select",
                            (time.perf_counter() - select_started) * 1000.0,
                            finished=True,
                            persist=False,
                        )
                try:
                    candidate = await _build_v2_candidate(
                        task_id,
                        plan_version,
                        repo_url,
                        digest,
                        vector_store,
                        ctx,
                        goal_text,
                        selection,
                        ledger,
                        sink,
                        snapshot_handle=handle,
                    )
                except RepoVectorError as exc:
                    if exc.code != "EMBEDDING_COMPUTE_BUDGET_EXCEEDED":
                        raise
                    needed = _expansion_need(
                        int(getattr(exc, "needed_chunks", 0) or 0), ledger.record, ledger.grant
                    )
                    wrapped = IndexExpansionApprovalRequired(estimated_chunks=needed)
                    _stamp_expansion(wrapped, ledger.record, ledger.grant)
                    raise wrapped from None
                _pause_for_window(ctx, "during_index")
                logs = [
                    safe_progress(
                        position + 1,
                        repo_count,
                        "index",
                        candidate.actual_count,
                        candidate.expected_count,
                    )
                ]
                if sink is not None:
                    logs.append(_metric_log(sink, "index"))
                await publish_node_event(
                    ctx,
                    NODE_ID,
                    NodeStatus.RUNNING,
                    logs=logs,
                )
                return candidate
            sink = _lookup_sink(ctx, repo_url)
            if sink is None:
                n_chunks = await vector_store.add_chunks(
                    digest.content, source_uri=digest.source_uri
                )
            else:
                with sink.measure("index", finished=True, persist=False):
                    n_chunks = await vector_store.add_chunks(
                        digest.content, source_uri=digest.source_uri
                    )
            logs = [safe_progress(position + 1, repo_count, "index", n_chunks, n_chunks)]
            if sink is not None:
                logs.append(_metric_log(sink, "index"))
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=logs,
            )
            return handle
        finally:
            if plan_version is not None:
                digest = None

    async def _card(position: int, repo_url: str, prepared) -> RepoOutcome:
        from ...services.repo_ingest_control import RepoSnapshotHandle

        handle = held.get(repo_url)
        if plan_version is not None and isinstance(handle, RepoSnapshotHandle):
            prepared_for[repo_url] = (handle, prepared)
        digest = None
        try:
            digest = _load_digest(repo_url, handle)
            if plan_version is not None:
                window = getattr(ctx, "ingest_fail_window", None)
                failpoint = None
                if window == "after_card_output" and not _card_output_saved(
                    task_id, plan_version, repo_url
                ):
                    failpoint = "card_output_saved"
                card = await _publish_v2_card(
                    task_id,
                    plan_version,
                    repo_url,
                    digest,
                    prepared,
                    ctx,
                    failpoint=failpoint,
                    metric_sink=_lookup_sink(ctx, repo_url),
                )
                if window == "after_card_output":
                    _pause_for_window(ctx, "after_card_output")
                    if card is None:
                        card = await _publish_v2_card(
                            task_id,
                            plan_version,
                            repo_url,
                            digest,
                            prepared,
                            ctx,
                            metric_sink=_lookup_sink(ctx, repo_url),
                        )
                if window == "after_publish" and not consumed_publish_pause:
                    _pause_for_window(ctx, "after_publish")
            else:
                sink = _lookup_sink(ctx, repo_url)
                if sink is None:
                    card = await build_repo_card(
                        task_id,
                        digest,
                        ctx.model_gateway,
                        ctx.evidence_service,
                    )
                else:
                    with sink.measure("card", finished=True, persist=False):
                        card = await build_repo_card(
                            task_id,
                            digest,
                            ctx.model_gateway,
                            ctx.evidence_service,
                        )
                with Session(db.get_engine()) as session:
                    RepoCardRepository(session).create(card)
            sink = _lookup_sink(ctx, repo_url)
            logs = [safe_progress(position + 1, repo_count, "card", 1, 1)]
            if sink is not None:
                logs.append(_metric_log(sink, "card"))
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=logs,
            )
            return RepoOutcome(
                position,
                repo_url,
                card=card.model_dump(mode="json"),
                evidence_ids=list(card.evidence_ids),
            )
        except (RepoIngestNeedsReview, GraphInterrupt):
            raise
        except Exception:
            logger.warning("repo ingest failed code=REPO_STAGE_FAILED")
            sink = _lookup_sink(ctx, repo_url)
            if sink is not None:
                _refresh_sink(sink, task_id, plan_version, repo_url, ctx)
                sink.mark_failed("card")
            logs = ["repo ingest failed"]
            if sink is not None:
                logs.append(_metric_log(sink, "card"))
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=logs,
            )
            return RepoOutcome(position, repo_url, safe_error_code="REPO_STAGE_FAILED")
        finally:
            sink = _lookup_sink(ctx, repo_url)
            if sink is not None:
                _refresh_sink(sink, task_id, plan_version, repo_url, ctx)
                sink.close_wall()
            open_digest.pop(repo_url, None)
            digest = None

    async def _retry_approved_card(repo_url: str):
        from ...services.repo_ingest_control import RepoSnapshotHandle
        from ...services.repo_ingest_service import RepoIngestService, default_input_config
        from ...storage.repo_snapshot_store import RepoSnapshotStore

        handle, candidate = prepared_for[repo_url]
        if not isinstance(handle, RepoSnapshotHandle):
            raise RepoIngestNeedsReview("SNAPSHOT_INVALID", repo_url)
        digest = RepoSnapshotStore(get_settings().chroma_index_dir).load(
            task_id, handle.snapshot_ref
        )
        try:
            service = RepoIngestService(
                db.get_engine(),
                gateway=ctx.model_gateway,
                vector_store=ctx.vector_store_factory(task_id),
                owner_id=ctx.owner_id or "owner",
                task_id=task_id,
                plan_version=plan_version,
                source_uri=repo_url,
                digest=digest,
                candidate=candidate,
                config=default_input_config(get_settings()),
                goal="",
                metric_sink=_lookup_sink(ctx, repo_url),
            )
            service.approve_card_retry()
            card = await service.run_serial_card()
            if card is None:
                raise RepoIngestNeedsReview("CARD_RESULT_UNKNOWN", repo_url)
            sink = _lookup_sink(ctx, repo_url)
            if sink is not None:
                _refresh_sink(sink, task_id, plan_version, repo_url, ctx)
                sink.persist()
            return card
        finally:
            digest = None

    def _stored_evidence() -> list[dict]:
        return [
            item.model_dump(mode="json")
            for item in ctx.evidence_service.list_by_task(task_id)
        ]

    def _state_so_far() -> MOState:
        result: MOState = {
            "repo_cards": repo_cards,
            "evidence_items": _stored_evidence(),
            "ingested_repos": ingested_repos,
        }
        if errors:
            result["errors"] = errors
        return result

    def _absorb(batch: list[RepoOutcome]) -> None:
        seen = set(ingested_repos)
        recorded = {
            (item.get("repo"), item.get("msg"))
            for item in errors
            if isinstance(item, dict)
        }
        for item in batch:
            if item.card and item.repo_url not in seen:
                ingested_repos.append(item.repo_url)
                repo_cards.append(item.card)
                all_evidence_ids.extend(item.evidence_ids)
                seen.add(item.repo_url)
            elif (
                item.safe_error_code
                and item.safe_error_code != "PIPELINE_STOPPED"
                and not item.needs_review
            ):
                key = (item.repo_url, item.safe_error_code)
                if key not in recorded:
                    errors.append(
                        {
                            "node": NODE_ID,
                            "repo": item.repo_url,
                            "msg": item.safe_error_code,
                        }
                    )
                    recorded.add(key)

    def _ask_review(reviews):
        targets = []
        for item in reviews:
            record = _record_for(task_id, plan_version, item.repo_url)
            targets.append({
                "repo_url": item.repo_url,
                "attempt_id": record.attempt_id if record else None,
                "input_fingerprint": (record.stages.get("card", {}).get("input_hash") if record else None),
                "reason_code": item.safe_error_code or "needs_review",
            })
        reason = reviews[0].safe_error_code or "needs_review"
        return interrupt(
            {
                "action": "repo_ingest_retry",
                "targets": targets,
                "requires_approval": True,
                "node": NODE_ID,
                "reason": reason,
                "required_action": "批准后才继续该仓库的未完成阶段",
                "impact": "未批准不会自动重试可能已经产生费用的模型请求",
            }
        )

    from ...models.repo_ingest import BudgetApproval
    from ...services.repo_index_policy import IndexExpansionApprovalRequired
    from ...storage.repo_ingest_repository import BudgetLedger, RepoIngestRepository

    def _budget_ledger(record, grant):
        return BudgetLedger(
            RepoIngestRepository(
                db.get_engine(), snapshot_base=get_settings().chroma_index_dir
            ),
            record,
            grant,
            ctx.owner_id or "owner",
        )

    def _ensure_resume_target(exc):
        from ...models.repo_ingest import BudgetResumeTarget

        record = _record_for(task_id, plan_version, exc.repo)
        if record is None:
            return None
        grant = _load_grant(record, settings)
        if not grant.attempt_id and isinstance(record.attempt_id, str):
            grant.attempt_id = record.attempt_id
        applied = {item.approval_id for item in grant.approvals}
        current = grant.resume_target
        if (
            current is not None
            and current.canonical_source_uri == exc.repo
            and current.approval_id not in applied
        ):
            return grant
        chunks, seconds = grant.cover_shortfall(
            int(getattr(exc, "estimated_chunks", 0) or 0)
        )
        attempt = grant.attempt_id or record.attempt_id or ""
        grant.attempt_id = attempt
        grant.resume_target = BudgetResumeTarget(
            approval_id=f"{record.revision_counter}:INDEX_EXPANSION_APPROVAL_REQUIRED",
            canonical_source_uri=record.canonical_source_uri,
            attempt_id=attempt,
            shortfall_chunks=chunks,
            shortfall_seconds=float(seconds),
        )
        _budget_ledger(record, grant).commit()
        return grant

    def _apply_expansion(exc) -> None:
        record = _record_for(task_id, plan_version, exc.repo)
        if record is None:
            return
        grant = _load_grant(record, settings)
        target = grant.resume_target
        if target is None or target.canonical_source_uri != exc.repo:
            return
        if not grant.attempt_id and isinstance(record.attempt_id, str):
            grant.attempt_id = record.attempt_id
        attempt = grant.attempt_id or target.attempt_id
        grant.attempt_id = attempt
        added = grant.apply_approval(
            BudgetApproval(
                approval_id=target.approval_id,
                chunks_added=target.shortfall_chunks,
                seconds_added=target.shortfall_seconds,
                task_id=grant.task_id,
                plan_version=grant.plan_version,
                canonical_source_uri=grant.canonical_source_uri,
                attempt_id=attempt,
            )
        )
        if not added:
            return
        _budget_ledger(record, grant).commit()

    def _ask_expansion(exc, *, consume_stale=False):
        # The existing cross-repository handoff consumes an old decision only
        # to leave this node, never to apply it to the newly raising repository.
        ask = checkpoint_interrupt if consume_stale else interrupt
        return ask(
            {
                "action": "index_expansion",
                "targets": [{"repo_url": exc.repo, "attempt_id": exc.attempt_id,
                             "chunks_added": exc.shortfall_chunks, "seconds_added": exc.shortfall_seconds}],
                "requires_approval": True,
                "node": NODE_ID,
                "reason": "INDEX_EXPANSION_APPROVAL_REQUIRED",
                "required_action": "批准后才继续该仓库的未完成阶段",
                "impact": "未批准不会自动重试可能已经产生费用的模型请求",
                "repo": exc.repo,
                "attempt_id": exc.attempt_id,
                "shortfall_chunks": exc.shortfall_chunks,
                "shortfall_seconds": exc.shortfall_seconds,
            }
        )

    def _close_open_walls() -> None:
        sinks = getattr(ctx, "ingest_metric_sinks", None)
        if not isinstance(sinks, dict):
            return
        for repo_url, sink in list(sinks.items()):
            if sink is None:
                continue
            _refresh_sink(sink, task_id, plan_version, repo_url, ctx)
            sink.close_wall()

    consumed_expansion = False
    retried_once: set[str] = set()
    remaining = list(pending)
    try:
        while remaining:
            pipeline = RepoIngestPipeline(
                PipelineHooks(clone=_clone, embed=_embed, write=_write, card=_card),
                max_inflight=settings.repo_ingest_max_inflight,
                max_buffer_bytes=settings.repo_ingest_max_buffer_bytes,
                card_concurrency=settings.repo_card_concurrency,
            )
            try:
                batch = await pipeline.run(remaining)
                open_digest.clear()
            except IndexExpansionApprovalRequired as exc:
                open_digest.clear()
                if consumed_expansion:
                    return Command(update=_state_so_far(), goto=NODE_ID)
                if _resume_owned_by_other(task_id, plan_version, exc.repo):
                    decision = _ask_expansion(exc, consume_stale=True)
                    consumed_expansion = True
                    approved = isinstance(decision, dict) and bool(decision.get("approved"))
                    if not approved:
                        errors.append({"node": NODE_ID, "msg": "index expansion rejected"})
                        return _state_so_far()
                    _resolve_stale_expansion_resume(task_id)
                    return Command(update=_state_so_far(), goto=NODE_ID)
                decision = _ask_expansion(exc)
                consumed_expansion = True
                approved = isinstance(decision, dict) and bool(decision.get("approved"))
                if not approved:
                    errors.append({"node": NODE_ID, "msg": "index expansion rejected"})
                    return _state_so_far()
                _ensure_resume_target(exc)
                _apply_expansion(exc)
                continue
            reviews = [
                item
                for item in batch
                if item.needs_review and item.safe_error_code != "PIPELINE_STOPPED"
            ]
            if reviews:
                if consumed_expansion:
                    _absorb(batch)
                    return Command(update=_state_so_far(), goto=NODE_ID)
                decision = _ask_review(reviews)
                if not decision.get("approved"):
                    _absorb(batch)
                    errors.append({"node": NODE_ID, "msg": "ingest review rejected"})
                    return _state_so_far()
                for item in reviews:
                    try:
                        card = await _retry_approved_card(item.repo_url)
                    except RepoIngestNeedsReview:
                        _absorb(batch)
                        return Command(update=_state_so_far(), goto=NODE_ID)
                    item.card = card.model_dump(mode="json")
                    item.evidence_ids = list(card.evidence_ids)
                    item.needs_review = False
                    item.safe_error_code = None
            # A user-approved repo must not vanish on one clone failure (hnswlib dropped
            # with INGEST_NOT_FOUND while the remote was reachable): retry it once in a
            # fresh pipeline after the others finished, then report it by name.
            retry = [
                item.repo_url
                for item in batch
                if item.safe_error_code in _RETRYABLE_INGEST_CODES
                and not item.card
                and item.repo_url not in retried_once
            ]
            retried_once.update(retry)
            if retry:
                await publish_node_event(
                    ctx,
                    NODE_ID,
                    NodeStatus.RUNNING,
                    logs=[f"repo ingest retry: {len(retry)} repo(s) after clone failure"],
                )
            _absorb([item for item in batch if item.repo_url not in retry])
            remaining = [
                item.repo_url for item in batch if item.safe_error_code == "PIPELINE_STOPPED"
            ] + retry
            if not remaining:
                break

        # 从 DB 重建 evidence_items（避免 state 累积重复）
        evidence_items = [
            item.model_dump(mode="json")
            for item in ctx.evidence_service.list_by_task(task_id)
        ]

        if repo_urls and not repo_cards:
            summary = (
                errors[-1].get("msg", "all repositories failed to ingest")
                if errors
                else "no repository content ingested"
            )
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.FAILED,
                error_message=summary[:200],
                logs=[f"repo ingest failed: {summary}"],
            )
            raise RuntimeError(summary)

        failed_repos = [
            item for item in errors
            if isinstance(item, dict) and item.get("repo") and item.get("repo") not in ingested_repos
        ]
        if failed_repos:
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                error_message=(
                    "未能导入："
                    + "、".join(f"{item['repo']}（{item.get('msg')}）" for item in failed_repos)
                )[:200],
                logs=[
                    f"repo ingest failed: {item['repo']} {item.get('msg')}" for item in failed_repos
                ],
            )

        result: MOState = {
            "repo_cards": repo_cards,
            "evidence_items": evidence_items,
            "ingested_repos": ingested_repos,
        }
        if errors:
            result["errors"] = errors

        try:
            with Session(db.get_engine()) as session:
                cards_for_seed = RepoCardRepository(session).list_by_task(task_id)
                if cards_for_seed:
                    narrative_lines = [f"本次共摄取 {len(cards_for_seed)} 个仓库。"]
                    for card in cards_for_seed:
                        narrative_lines.append(
                            f"- {card.repo_name}: "
                            f"{readable_summary(card.summary)[:180] or '暂无摘要'}；"
                            f"主要语言 {card.primary_language or '未知'}；"
                            f"入口 {', '.join(card.entrypoints[:3]) or '未识别'}。"
                        )
                    seed_evidence_ids = list(
                        dict.fromkeys(
                            eid for card in cards_for_seed for eid in card.evidence_ids
                        )
                    )
                    ReportSeedService(session).upsert_seed(
                        task_id=task_id,
                        section_key="repo_overview",
                        node=NODE_ID,
                        narrative_seed="\n".join(narrative_lines),
                        structured_data={
                            "repo_cards": [
                                card.model_dump(mode="json") for card in cards_for_seed
                            ],
                            "ingested_repos": list(ingested_repos),
                            "errors": list(errors),
                        },
                        evidence_ids=seed_evidence_ids or all_evidence_ids,
                        warnings=[
                            str(error.get("msg", ""))
                            for error in errors
                            if isinstance(error, dict) and error.get("msg")
                        ],
                    )
        except Exception as exc:
            logger.warning("repo_overview seed write failed: %s", exc)
        _pause_for_window(ctx, "before_checkpoint")
    finally:
        _close_open_walls()
    return result


HEARTBEAT_SECONDS = 20.0
_PROGRESS: dict[str, dict] = {}


def _mark_progress(task_id: str, position: int, count: int, repo_url: str, stage: str) -> None:
    import time

    _PROGRESS[task_id] = {
        "position": position,
        "count": count,
        "repo": repo_url.rstrip("/").rsplit("/", 1)[-1] or repo_url,
        "stage": stage,
        "stage_started": time.monotonic(),
    }


def heartbeat_line(info: dict, node_elapsed: float) -> str:
    stage_elapsed = int(max(0.0, __import__("time").monotonic() - info["stage_started"]))
    total = int(node_elapsed)
    return (
        f"仓库调研进行中：第 {info['position']}/{info['count']} 个仓库 {info['repo']} · "
        f"{info['stage']} · 本阶段已 {stage_elapsed // 60}分{stage_elapsed % 60:02d}秒"
        f"（调研累计 {total // 60}分{total % 60:02d}秒）。大仓库需要几分钟，请耐心等待"
    )


async def _heartbeat(task_id: str, ctx, started: float) -> None:
    import asyncio
    import time

    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        info = _PROGRESS.get(task_id)
        if info is None:
            continue
        try:
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=[heartbeat_line(info, time.monotonic() - started)],
            )
        except Exception:  # a failed progress event must never break the ingest
            logger.debug("repo_ingest heartbeat publish failed", exc_info=True)


async def repo_ingest(state: MOState) -> MOState:
    """Run the ingest and emit a heartbeat so long clone/index stages do not look frozen."""
    import asyncio
    import time

    task_id = state.get("task_id", "")
    ctx = get_context(task_id)
    _PROGRESS.pop(task_id, None)
    beat = asyncio.create_task(_heartbeat(task_id, ctx, time.monotonic()))
    try:
        return await _repo_ingest_impl(state)
    finally:
        beat.cancel()
        _PROGRESS.pop(task_id, None)
