"""T1 repo ingest stage metrics, synthetic fixture, and offline benchmark stub."""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approved_resume

import importlib.util
import threading
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlmodel import Session


def _benchmark_script_path() -> Path:
    return Path(__file__).resolve().parents[3] / "scripts" / "benchmark_repo_ingest.py"


def _load_benchmark_module():
    path = _benchmark_script_path()
    spec = importlib.util.spec_from_file_location("mo_benchmark_repo_ingest", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_measure_stage_uses_monotonic_elapsed():
    from mo_api.services.repo_ingest_metrics import measure_stage
    ticks = iter([10.0, 10.125])
    with measure_stage("embed", clock=lambda: next(ticks)) as result:
        pass
    assert result.elapsed_ms == 125.0


def test_measure_stage_records_elapsed_on_exception():
    from mo_api.services.repo_ingest_metrics import (
        clear_recorded_metrics,
        measure_stage,
        recorded_metrics,
    )

    clear_recorded_metrics()
    ticks = iter([5.0, 5.250])
    with pytest.raises(RuntimeError, match="boom"):
        with measure_stage("split", clock=lambda: next(ticks)) as result:
            raise RuntimeError("boom")
    assert result.elapsed_ms == 250.0
    assert result.failed is True
    recorded = recorded_metrics()
    assert len(recorded) == 1
    assert recorded[0].stage == "split"
    assert recorded[0].failed is True
    assert recorded[0].elapsed_ms == 250.0


def test_safe_progress_whitelist_only():
    from mo_api.services.repo_ingest_metrics import safe_progress

    text = safe_progress(1, 3, "index", 10, 20)
    assert "index" in text
    assert "1" in text and "3" in text
    assert "10" in text and "20" in text

    hostile_source = "def leak(): return open('.env').read()  # sk-live-abcdef"
    leaked = safe_progress(
        r"C:\Users\Admin\secret",
        "/Users/foo/.env",
        r"embed; type C:\Users\Admin\.env",
        "sk-live-abcdef012345",
        hostile_source,
    )
    blob = leaked
    assert "\\" not in blob
    assert "C:" not in blob
    assert "/Users" not in blob
    assert ".env" not in blob
    assert "sk-live" not in blob
    assert "def leak" not in blob
    assert "open(" not in blob


@pytest.mark.asyncio
async def test_add_chunks_records_split_and_index_not_embed(tmp_path) -> None:
    from mo_api.services.repo_ingest_metrics import (
        clear_recorded_metrics,
        recorded_metrics,
    )
    from mo_api.storage.vector_store import TaskVectorStore

    clear_recorded_metrics()
    store = TaskVectorStore("t1-add-chunks", persist_dir=str(tmp_path / "chroma"))
    count = await store.add_chunks(
        {
            "README.md": "# demo\n" + ("hello world " * 80),
            "src/main.py": "def main():\n    print('ok')\n" * 40,
        },
        source_uri="https://github.com/o/r",
    )
    assert count >= 2
    stages = [item.stage for item in recorded_metrics()]
    assert "split" in stages
    assert "index" in stages
    assert "embed" not in stages


@pytest.mark.asyncio
async def test_repo_ingest_node_records_ingest_index_and_card(engine, tmp_path) -> None:
    from mo_api.models.repo import RepoCard, RepoDigest
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.services.event_bus import EventBus
    from mo_api.services.repo_ingest_metrics import (
        clear_recorded_metrics,
        recorded_metrics,
    )
    from mo_api.storage.repositories import RepoCardRepository
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.workflows.execute_context import (
        ExecuteContext,
        clear_context,
        register_context,
    )
    from mo_api.workflows.nodes.repo_ingest import repo_ingest

    task_id = "t1-node-metrics"
    skip_url = "https://github.com/o/already"
    new_url = "https://github.com/o/fresh"

    class FakeAdapter:
        def __init__(self) -> None:
            self.calls: list[str] = []

        async def ingest(self, repo_url: str, *, token: str | None = None):
            self.calls.append(repo_url)
            return RepoDigest(
                summary="summary",
                tree="README.md\nsrc/main.py",
                content={
                    "README.md": "# demo repository\n",
                    "src/main.py": "print('ok')\n",
                    "LICENSE": "MIT License\n",
                },
                source_uri=repo_url,
            )

    class FakeGateway:
        async def complete_recipe(self, recipe_id, messages, **kwargs):
            return (
                '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'
            )

    adapter = FakeAdapter()
    existing = RepoCard(
        id="card-existing",
        task_id=task_id,
        repo_url=skip_url,
        repo_name="already",
        summary="already ingested",
    )
    clear_recorded_metrics()
    with Session(engine) as session:
        RepoCardRepository(session).create(existing)
        ctx = ExecuteContext(
            task_id=task_id,
            event_bus=EventBus(),
            evidence_service=EvidenceService(session),
            repo_adapter=adapter,
            paper_adapter=MagicMock(),
            web_adapter=MagicMock(),
            model_gateway=FakeGateway(),
            vector_store_factory=lambda tid: TaskVectorStore(
                tid, persist_dir=str(tmp_path / "chroma")
            ),
            sandbox_runner=MagicMock(),
        )
        ctx.event_bus.publish = AsyncMock(side_effect=ctx.event_bus.publish)
        register_context(task_id, ctx)
        try:
            result = await repo_ingest(
                {
                    "task_id": task_id,
                    "repo_urls": [skip_url, new_url],
                    "permissions": {"allow_repo_clone": True},
                    "repo_cards": [],
                    "evidence_items": [],
                    "ingested_repos": [],
                    "errors": [],
                }
            )
        finally:
            clear_context(task_id)

    assert skip_url in result["ingested_repos"]
    assert new_url in result["ingested_repos"]
    assert adapter.calls == [new_url]
    from mo_api.models.repo_ingest import canonical_source_uri

    sink = ctx.ingest_metric_sinks[new_url]
    summary = sink.summary()
    stages = list(summary["stages"])
    assert summary["schema_version"] == 1
    assert summary["task_id"] == task_id
    assert summary["canonical_source_uri"] == canonical_source_uri(new_url)
    assert "ingest" in stages
    assert "card" in stages
    assert "split" in stages or "index" in stages
    assert "embed" not in stages
    assert summary != recorded_metrics()


def _lease_ingest_record(engine, task_id: str, url: str, *, owner: str = "owner-1", attempt: str = "attempt-m"):
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from mo_api.storage.tables import TaskTable

    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="metrics",
                repo_urls=[url],
                paper_urls=[],
                output_language="zh",
                permissions={"allow_repo_clone": True},
                status="EXECUTING",
            )
        )
        session.commit()
        ExecutionLeaseRepository(session).acquire(task_id, owner, ttl_seconds=120)
    repo = RepoIngestRepository(engine)
    record = repo.get_or_create(
        task_id,
        1,
        url,
        {"policy": "full", "max_chunks": 5000, "policy_version": "index-policy-v1"},
    )
    claimed = repo.claim_stage(record.id, "snapshot", owner, attempt, "metrics-hash")
    return repo, claimed


def _stored_summary(engine, task_id: str, url: str) -> dict:
    from mo_api.models.repo_ingest import canonical_source_uri
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    wanted = canonical_source_uri(url)
    for record in RepoIngestRepository(engine).list_by_task(task_id):
        if record.canonical_source_uri == wanted:
            assert isinstance(record.metric_summary, dict)
            return record.metric_summary
    raise AssertionError("metric summary was not stored")


def test_two_sinks_do_not_mix_task_summaries(engine) -> None:
    from mo_api.services.repo_ingest_metrics import (
        MetricSink,
        clear_recorded_metrics,
        measure_stage,
        recorded_metrics,
    )

    clear_recorded_metrics()
    left_url = "https://github.com/o/metrics-a"
    right_url = "https://github.com/o/metrics-b"
    left_repo, left_record = _lease_ingest_record(engine, "task-metrics-a", left_url, attempt="attempt-a")
    right_repo, right_record = _lease_ingest_record(
        engine, "task-metrics-b", right_url, attempt="attempt-b"
    )
    left = MetricSink(
        left_record.task_id,
        left_record.plan_version,
        left_record.canonical_source_uri,
        left_record.attempt_id or "attempt-a",
    )
    right = MetricSink(
        right_record.task_id,
        right_record.plan_version,
        right_record.canonical_source_uri,
        right_record.attempt_id or "attempt-b",
    )
    left.bind(left_repo, left_record, "owner-1")
    right.bind(right_repo, right_record, "owner-1")
    barrier = threading.Barrier(2)

    def _work(sink: MetricSink, elapsed: float, hit: int) -> None:
        barrier.wait(timeout=5)
        sink.record_batch(
            "embed",
            elapsed_ms=elapsed,
            hit=hit,
            computed=1,
            requested=hit + 1,
            finished=True,
        )
        sink.record_batch("index", elapsed_ms=elapsed + 5, hit=0, computed=0, requested=hit)

    threads = [
        threading.Thread(target=_work, args=(left, 10.0, 3)),
        threading.Thread(target=_work, args=(right, 70.0, 8)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    with measure_stage("publish", clock=lambda: next(iter((1.0, 1.25)))):
        pass
    recorded = recorded_metrics()
    del left, right
    clear_recorded_metrics()
    # The stored rows must still be readable after the sinks and the global list are gone.
    fresh_recorded = recorded_metrics()
    left_summary = _stored_summary(engine, "task-metrics-a", left_url)
    right_summary = _stored_summary(engine, "task-metrics-b", right_url)
    assert left_summary["schema_version"] == 1
    assert right_summary["schema_version"] == 1
    assert left_summary["task_id"] == "task-metrics-a"
    assert right_summary["task_id"] == "task-metrics-b"
    assert left_summary["canonical_source_uri"] == left_record.canonical_source_uri
    assert right_summary["canonical_source_uri"] == right_record.canonical_source_uri
    assert right_record.canonical_source_uri not in str(left_summary)
    assert left_record.task_id not in str(right_summary)
    assert left_summary["stages"]["embed"]["elapsed_ms"] == 10.0
    assert right_summary["stages"]["embed"]["elapsed_ms"] == 70.0
    assert left_summary["stages"]["embed"]["hit"] == 3
    assert right_summary["stages"]["embed"]["hit"] == 8
    assert "publish" not in left_summary["stages"]
    assert "publish" not in right_summary["stages"]
    assert left_summary != recorded
    assert right_summary != recorded
    assert left_summary != fresh_recorded
    assert right_summary != fresh_recorded


def test_resume_without_new_embed_does_not_double(engine) -> None:
    from mo_api.services.repo_ingest_metrics import MetricSink
    from mo_api.storage.repo_ingest_repository import RepoIngestConflict, RepoIngestRepository

    url = "https://github.com/o/metrics-resume"
    repo, claimed = _lease_ingest_record(engine, "task-metrics-resume", url, attempt="attempt-r")
    sink = MetricSink(
        claimed.task_id,
        claimed.plan_version,
        claimed.canonical_source_uri,
        claimed.attempt_id or "attempt-r",
    )
    sink.bind(repo, claimed, "owner-1")
    sink.record_batch(
        "embed",
        elapsed_ms=80,
        hit=1,
        computed=4,
        requested=5,
        finished=True,
    )
    stale_revision = claimed.revision_counter
    stored = _stored_summary(engine, "task-metrics-resume", url)
    assert stored["stages"]["embed"]["elapsed_ms"] == 80
    assert stored["stages"]["embed"]["computed"] == 4
    ticks = {"n": 0.0}

    def _clock() -> float:
        ticks["n"] += 40.0
        return ticks["n"]

    resumed_row = RepoIngestRepository(engine).list_by_task("task-metrics-resume")[0]
    resumed = MetricSink(
        resumed_row.task_id,
        resumed_row.plan_version,
        resumed_row.canonical_source_uri,
        resumed_row.attempt_id or "attempt-r",
        clock=_clock,
        prior=resumed_row.metric_summary,
    )
    resumed.bind(repo, resumed_row, "owner-1")
    with resumed.measure("embed", new_work=False):
        pass
    resumed.replay("embed")
    resumed.persist()
    again = _stored_summary(engine, "task-metrics-resume", url)
    assert again["stages"]["embed"]["elapsed_ms"] == 80
    assert again["stages"]["embed"]["computed"] == 4
    assert again["stages"]["embed"]["hit"] == 1
    with pytest.raises(RepoIngestConflict) as caught:
        repo.save_metric_summary(
            claimed.id,
            "owner-1",
            claimed.attempt_id or "attempt-r",
            stale_revision,
            resumed.summary(),
        )
    assert caught.value.code == "INGEST_STAGE_CONFLICT"


@pytest.mark.asyncio
async def test_all_cache_hits_record_embed_stage_with_zero_computed(engine, tmp_path) -> None:
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.services.repo_ingest_metrics import (
        MetricSink,
        clear_recorded_metrics,
        recorded_metrics,
    )
    from mo_api.storage.repo_chunking import iter_chunks
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.tests.helpers.repo_ingest import AllowExecutionGuard

    url = "https://github.com/o/metrics-hits"
    repo, claimed = _lease_ingest_record(engine, "task-metrics-hits", url, attempt="attempt-h")
    identity = RepoIdentity("task-metrics-hits", 1, url, "digest-hits", None)
    chunks = list(iter_chunks(identity, {"README.md": "cache hit body " * 30}))
    assert chunks
    store = TaskVectorStore(
        "task-metrics-hits", persist_dir=str(tmp_path / "chroma"), plan_version=1
    )
    await store.build_candidate(
        claimed.id, identity, iter(chunks), "attempt-warm", guard=AllowExecutionGuard()
    )
    clear_recorded_metrics()
    sink = MetricSink(
        claimed.task_id,
        claimed.plan_version,
        claimed.canonical_source_uri,
        claimed.attempt_id or "attempt-h",
    )
    sink.bind(repo, claimed, "owner-1")
    await store.build_candidate(
        claimed.id,
        identity,
        iter(chunks),
        "attempt-hits",
        guard=AllowExecutionGuard(),
        metric_sink=sink,
    )
    assert recorded_metrics() == []
    del sink
    clear_recorded_metrics()
    summary = _stored_summary(engine, "task-metrics-hits", url)
    embed = summary["stages"]["embed"]
    assert embed["computed"] == 0
    assert embed["hit"] == len(chunks)
    assert "elapsed_ms" in embed


def test_failed_stage_keeps_finished_batch_counts() -> None:
    from mo_api.services.repo_ingest_metrics import MetricSink

    sink = MetricSink("task-fail", 1, "https://github.com/o/metrics-fail", "attempt-f")
    sink.record_batch("embed", elapsed_ms=30, hit=4, computed=2, requested=6)
    with pytest.raises(RuntimeError, match="EXPLODED"):
        with sink.measure("embed") as observation:
            observation.hit = 99
            observation.computed = 99
            observation.requested = 99
            raise RuntimeError(r"EXPLODED C:\Users\Admin\AppData\Local\Temp\secret UNIQUE_BODY")
    stage = sink.summary()["stages"]["embed"]
    assert stage["failed"] is True
    assert stage["hit"] == 4
    assert stage["computed"] == 2
    assert stage["requested"] == 6
    assert "UNIQUE_BODY" not in str(sink.summary())
    assert "Temp" not in str(sink.summary())


def test_overlapping_index_and_card_use_outer_wall_clock() -> None:
    from mo_api.services.repo_ingest_metrics import MetricSink

    clock = {"t": 0.0}
    sink = MetricSink(
        "task-wall",
        1,
        "https://github.com/o/metrics-wall",
        "attempt-w",
        clock=lambda: clock["t"],
    )
    sink.open_wall()
    clock["t"] = 1.0
    sink.begin_stage("index")
    clock["t"] = 2.0
    sink.begin_stage("card")
    clock["t"] = 3.0
    sink.end_stage("index")
    clock["t"] = 3.5
    sink.end_stage("card")
    clock["t"] = 4.0
    sink.close_wall()
    summary = sink.summary()
    index_ms = summary["stages"]["index"]["elapsed_ms"]
    card_ms = summary["stages"]["card"]["elapsed_ms"]
    assert index_ms == 2000
    assert card_ms == 1500
    assert summary["wall_clock_ms"] == 4000
    assert summary["wall_clock_ms"] != index_ms + card_ms


@pytest.mark.asyncio
async def test_metric_event_line_omits_path_body_and_exception(engine, tmp_path, monkeypatch) -> None:
    from mo_api.models.repo import RepoDigest
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.services.event_bus import EventBus
    from mo_api.storage.repositories import EventRepository
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.workflows.execute_context import (
        ExecuteContext,
        clear_context,
        register_context,
    )
    from mo_api.workflows.nodes.repo_ingest import repo_ingest

    task_id = "t1-metric-event"
    repo_url = "https://github.com/o/metric-event"
    chunk_body = "UNIQUE_CHUNK_BODY_9f3a"
    exploded = f"EXPLODED_TOKEN {tmp_path} {chunk_body}"

    class FakeAdapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return RepoDigest(
                summary="summary",
                tree="README.md",
                content={"README.md": chunk_body},
                source_uri=repo_url,
            )

    class FakeGateway:
        async def complete_recipe(self, recipe_id, messages, **kwargs):
            return '{"project_type":"library","entrypoints":["README.md"],"risks":[]}'

    async def _explode(*_args, **_kwargs):
        raise RuntimeError(exploded)

    monkeypatch.setattr("mo_api.workflows.nodes.repo_ingest.build_repo_card", _explode)
    ctx = ExecuteContext(
        task_id=task_id,
        event_bus=EventBus(),
        evidence_service=EvidenceService(Session(engine)),
        repo_adapter=FakeAdapter(),
        paper_adapter=MagicMock(),
        web_adapter=MagicMock(),
        model_gateway=FakeGateway(),
        vector_store_factory=lambda tid: TaskVectorStore(
            tid, persist_dir=str(tmp_path / "chroma")
        ),
        sandbox_runner=MagicMock(),
    )
    register_context(task_id, ctx)
    try:
        with pytest.raises(RuntimeError):
            await repo_ingest(
                {
                    "task_id": task_id,
                    "repo_urls": [repo_url],
                    "permissions": {"allow_repo_clone": True},
                    "repo_cards": [],
                    "evidence_items": [],
                    "ingested_repos": [],
                    "errors": [],
                }
            )
    finally:
        clear_context(task_id)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
    lines = [line for event in events for line in event.logs]
    summary_lines = [line for line in lines if "elapsed_ms=" in line and "stage=" in line]
    assert summary_lines
    blob = "\n".join(lines)
    assert str(tmp_path) not in blob
    assert chunk_body not in blob
    assert "EXPLODED_TOKEN" not in blob
    assert "\\" not in blob
    for line in summary_lines:
        assert line.count("stage=") == 1
        assert "elapsed_ms=" in line


def _summary_for(engine, task_id: str) -> dict:
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    rows = RepoIngestRepository(engine).list_by_task(task_id)
    assert len(rows) == 1
    assert isinstance(rows[0].metric_summary, dict)
    return rows[0].metric_summary


@pytest.mark.asyncio
async def test_wall_clock_persists_when_the_node_exits_before_card(
    engine, tmp_path, monkeypatch
):
    from mo_api.workflows.nodes import repo_ingest as node_mod
    from mo_api.tests.unit.test_repo_ingest_node_followthrough import (
        _context,
        _digest,
        _graph,
        _seed,
        _settings,
        _state,
        _until_interrupt,
    )
    from langgraph.types import Command

    url = "https://github.com/example/wall-pause"
    content = {"README.md": "hello\n", "src/main.py": "print(1)\n"}
    clock = {"t": 0.0}

    def _now() -> float:
        return clock["t"]

    pauses = {"n": 0}
    real_pause = node_mod._pause_for_window

    def _pause(ctx, window: str) -> None:
        if window == "after_snapshot":
            pauses["n"] += 1
            clock["t"] = 3.0 if pauses["n"] == 1 else 8.0
        return real_pause(ctx, window)

    monkeypatch.setattr(
        "mo_api.services.repo_ingest_metrics.time.perf_counter", _now
    )
    monkeypatch.setattr(node_mod, "_pause_for_window", _pause)
    monkeypatch.setattr(node_mod, "onnx_minilm_cache_present", lambda: True)
    monkeypatch.setattr(node_mod, "get_settings", lambda: _settings(tmp_path))

    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content)

    task_id = "wall-before-card"
    _seed(engine, task_id, url, "owner-1")
    ctx = _context(engine, task_id, Adapter(), _Gateway(), tmp_path, 1)
    ctx.ingest_fail_window = "after_snapshot"
    from mo_api.workflows.execute_context import clear_context, register_context

    register_context(task_id, ctx)
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, url), config)
        paused = _summary_for(engine, task_id)
        assert paused["wall_clock_ms"] == 3000
        ingest_ms = paused["stages"]["ingest"]["elapsed_ms"]
        snapshot_ms = paused["stages"]["snapshot"]["elapsed_ms"]
        await graph.ainvoke(await approved_resume(graph, config), config)
        resumed = _summary_for(engine, task_id)
        assert resumed["wall_clock_ms"] == 8000
        assert resumed["stages"]["ingest"]["elapsed_ms"] == ingest_ms
        assert resumed["stages"]["snapshot"]["elapsed_ms"] == snapshot_ms
        stage_sum = sum(
            float(item["elapsed_ms"]) for item in resumed["stages"].values()
        )
        assert resumed["wall_clock_ms"] != stage_sum
    finally:
        clear_context(task_id)


class _Gateway:
    def __init__(self, fail_first: bool = False) -> None:
        self.calls = 0
        self.fail_first = fail_first

    def resolve_role(self, role):
        return type("Profile", (), {"id": "fake"})()

    def profile_id_for_role(self, role):
        return "fake"

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.calls += 1
        if self.fail_first and self.calls == 1:
            from mo_api.adapters.model_gateway.gateway import ModelCallError

            raise ModelCallError("failed")
        return '{"project_type":"library","entrypoints":["src/main.py"],"risks":[]}'


@pytest.mark.asyncio
async def test_approved_card_retry_persists_finished_card_timing(
    engine, tmp_path, monkeypatch
):
    from langgraph.types import Command

    from mo_api.workflows.execute_context import clear_context, register_context
    from mo_api.workflows.nodes import repo_ingest as node_mod
    from mo_api.tests.unit.test_repo_ingest_node_followthrough import (
        _context,
        _digest,
        _graph,
        _seed,
        _settings,
        _state,
        _until_interrupt,
    )

    url = "https://github.com/example/card-retry-metrics"
    content = {"README.md": "hello\n", "src/main.py": "print(1)\n"}
    monkeypatch.setattr(node_mod, "onnx_minilm_cache_present", lambda: True)
    monkeypatch.setattr(node_mod, "get_settings", lambda: _settings(tmp_path))
    gateway = _Gateway(fail_first=True)

    class Adapter:
        async def ingest(self, repo_url: str, *, token: str | None = None):
            return _digest(repo_url, content)

    task_id = "card-retry-metrics"
    _seed(engine, task_id, url, "owner-1")
    register_context(
        task_id, _context(engine, task_id, Adapter(), gateway, tmp_path, 1)
    )
    graph = _graph()
    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    try:
        await _until_interrupt(graph, _state(task_id, url), config)
        paused = _summary_for(engine, task_id)["stages"]["card"]
        assert paused["cancelled"] is True
        assert paused["finished"] is False
        paused_ms = paused["elapsed_ms"]
        await graph.ainvoke(await approved_resume(graph, config), config)
        stored = _summary_for(engine, task_id)["stages"]["card"]
        assert stored["finished"] is True
        assert stored["elapsed_ms"] > paused_ms
    finally:
        clear_context(task_id)


def test_strict_offline_missing_onnx_cache_does_not_download(monkeypatch, tmp_path, capsys):
    from mo_api.config import Settings

    download_calls: list[str] = []

    def _record_download(*_args, **_kwargs):
        download_calls.append("download")
        raise AssertionError("download helper must not be called")

    monkeypatch.setattr(
        Settings,
        "__init__",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("benchmark must not construct Settings/.env")
        ),
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2._download",
        _record_download,
        raising=False,
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2._download_model_if_not_exists",
        _record_download,
        raising=False,
    )

    mod = _load_benchmark_module()
    monkeypatch.setattr(mod, "onnx_minilm_cache_present", lambda cache_dir=None: False)
    rc = mod.main(
        [
            "--dataset",
            "synthetic",
            "--scenario",
            "large",
            "--variant",
            "full-serial",
            "--repeats",
            "5",
            "--strict-offline",
            "--output-root",
            str(tmp_path),
            "--output",
            str(tmp_path / "full-serial.json"),
        ]
    )
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert rc != 0
    assert "EMBEDDING_MODEL_CACHE_MISSING" in blob
    assert download_calls == []


def test_benchmark_output_path_escape_exits_nonzero(tmp_path, capsys):
    mod = _load_benchmark_module()
    rc = mod.main(
        [
            "--dataset",
            "synthetic",
            "--scenario",
            "large",
            "--variant",
            "full-serial",
            "--repeats",
            "5",
            "--strict-offline",
            "--output",
            str(tmp_path / "escaped.json"),
        ]
    )
    captured = capsys.readouterr()
    blob = captured.out + captured.err
    assert rc != 0
    assert "OUTPUT_PATH_ESCAPES_ROOT" in blob


def test_synthetic_generator_same_seed_same_hashes():
    from mo_api.tests.helpers.repo_ingest import generate_synthetic_digest

    first = generate_synthetic_digest(scenario="small", seed=20260921)
    second = generate_synthetic_digest(scenario="small", seed=20260921)
    assert first.content_hash == second.content_hash
    assert first.file_hashes == second.file_hashes
    assert first.content == second.content
    assert len(set(first.content.values())) == len(first.content)


def test_manifest_declares_scenarios_and_small_gold_queries():
    from mo_api.tests.helpers.repo_ingest import generate_synthetic_digest, load_manifest

    manifest = load_manifest()
    for name in ("small", "medium", "large", "mixed-5", "recovery"):
        assert name in manifest["scenarios"]
    gold = manifest["gold_queries"]["small"]
    assert len(gold) >= 10
    langs = {item["lang"] for item in gold}
    assert "zh" in langs and "en" in langs
    digest = generate_synthetic_digest(scenario="small", seed=int(manifest["seed"]))
    for path in manifest["must_have_paths"]:
        assert path in digest.content


@pytest.mark.asyncio
async def test_fake_embedding_does_not_construct_onnx_downloader(tmp_path, monkeypatch) -> None:
    from mo_api.storage.vector_store import TaskVectorStore
    from mo_api.tests.helpers.repo_ingest import DeterministicFakeEmbeddingFunction

    created = {"onnx": 0, "default": 0}

    def _count_onnx(self, *args, **kwargs):
        created["onnx"] += 1
        raise AssertionError("default ONNX downloader must not be constructed")

    def _count_default(self, *args, **kwargs):
        created["default"] += 1
        raise AssertionError("DefaultEmbeddingFunction must not be constructed")

    monkeypatch.setattr(
        "chromadb.api.types.DefaultEmbeddingFunction.__init__",
        _count_default,
    )
    monkeypatch.setattr(
        "chromadb.utils.embedding_functions.onnx_mini_lm_l6_v2.ONNXMiniLM_L6_V2.__init__",
        _count_onnx,
        raising=False,
    )

    store = TaskVectorStore("t1-fake-embed", persist_dir=str(tmp_path / "chroma"))
    assert isinstance(
        getattr(store, "_embedding_function", None),
        DeterministicFakeEmbeddingFunction,
    )
    count = await store.add_chunks(
        {"README.md": "project readme for fake embedding"},
        source_uri="https://github.com/o/r",
    )
    assert count >= 1
    hits = await store.query("project readme", n=1)
    assert hits
    assert created["onnx"] == 0
    assert created["default"] == 0


def test_benchmark_script_does_not_load_dotenv():
    source = _benchmark_script_path().read_text(encoding="utf-8")
    assert "load_dotenv" not in source
    assert "env_file" not in source
    assert "get_settings" not in source
    assert "from mo_api.config import Settings" not in source
    assert "sys.path" in source
