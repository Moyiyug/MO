"""Restart proof uses a SQLite checkpointer and a new ExecutionService."""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approval_binding

import sqlite3

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from mo_api.services.event_bus import EventBus
from mo_api.services.execution_service import ExecutionService, _whitelist_interrupt
from mo_api.workflows.execute_graph import build_execute_graph


class _AsyncSqliteSaver(SqliteSaver):
    """Async surface over the sync SQLite saver. No extra package."""

    async def aget_tuple(self, config):
        return self.get_tuple(config)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(self, config, checkpoint, metadata, new_versions):
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id):
        return self.put_writes(config, writes, task_id)

    async def adelete_thread(self, thread_id):
        return self.delete_thread(thread_id)


def _saver(path):
    conn = sqlite3.connect(str(path), check_same_thread=False)
    saver = _AsyncSqliteSaver(conn)
    saver.setup()
    return conn, saver


def test_whitelist_interrupt_keeps_cache_reason_only():
    class _Item:
        value = {
            "reason": "EMBEDDING_MODEL_CACHE_MISSING",
            "required_action": "停止并由部署者预置本地模型缓存",
            "path": r"C:\secret\.env",
        }

    class _Task:
        interrupts = (_Item(),)

    class _Snapshot:
        tasks = (_Task(),)

    fields = _whitelist_interrupt(_Snapshot(), "repo_ingest")
    assert fields["reason"] == "EMBEDDING_MODEL_CACHE_MISSING"
    assert "secret" not in fields["required_action"]
    assert "\\" not in fields["reason"]


@pytest.mark.asyncio
async def test_sqlite_checkpoint_is_visible_to_a_new_execution_service(
    tmp_path, engine, monkeypatch
):
    """A new service can see the paused repo_ingest checkpoint. MemorySaver cannot."""
    from mo_api.models.task import TaskCreateRequest
    from mo_api.services.task_service import TaskService
    from sqlmodel import Session

    conn, saver = _saver(tmp_path / "exec.db")
    graph = build_execute_graph(saver)
    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _async_graph(graph),
    )
    with Session(engine) as session:
        task = TaskService(session).create_task(
            TaskCreateRequest.model_validate(
                {
                    "goal": "resume",
                    "repo_urls": ["https://github.com/o/r"],
                    "permissions": {"allow_repo_clone": False},
                }
            )
        )
        from mo_api.models.enums import TaskStatus
        from mo_api.storage.repositories import TaskRepository

        TaskRepository(session).update_status(task.task_id, TaskStatus.PLAN_APPROVED)

    first = ExecutionService(EventBus())
    await first.start(task.task_id)
    await _wait_interrupt(first, task.task_id)
    running = first._background_tasks.get(task.task_id)
    if running is not None:
        await running
    conn.close()

    conn2, saver2 = _saver(tmp_path / "exec.db")
    graph2 = build_execute_graph(saver2)
    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _async_graph(graph2),
    )
    second = ExecutionService(EventBus())
    snapshot = await graph2.aget_state(
        {"configurable": {"thread_id": f"exec:{task.task_id}"}}
    )
    assert snapshot.next == ("repo_ingest",)
    assert second._owner_id != first._owner_id
    conn2.close()


def _async_graph(graph):
    async def _ensure():
        return graph

    return _ensure


async def _wait_interrupt(executor: ExecutionService, task_id: str) -> None:
    import asyncio

    for _ in range(50):
        if executor._pending_interrupt.get(task_id):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("interrupt was not persisted")


_WINDOWS = (
    "after_snapshot",
    "during_index",
    "after_card_output",
    "after_publish",
    "before_checkpoint",
)
_REPO_URL = "https://github.com/example/ingest-window"
_SKIPPED_NODES = (
    "code_understanding",
    "paper_research",
    "reproducibility",
    "sandbox_runner",
    "comparison_builder",
)


class _CardGateway:
    """Shared stand-in so a resumed service cannot hide a second card call."""

    allow_legacy_reader_fallback = True

    def __init__(self) -> None:
        self.recipe_ids: list[str] = []

    def resolve_role(self, role):
        return type("Profile", (), {"id": "fake"})()

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.recipe_ids.append(recipe_id)
        return '{"project_type":"library","entrypoints":["main.py"],"risks":[]}'

    async def complete(self, profile, messages, **kwargs):
        self.recipe_ids.append("complete")
        return '{"project_type":"library","entrypoints":["main.py"],"risks":[]}'


def _node_settings(tmp_path):
    from types import SimpleNamespace

    return SimpleNamespace(
        chroma_index_dir=str(tmp_path / "chroma"),
        repo_ingest_max_inflight=1,
        repo_ingest_max_buffer_bytes=67_108_864,
        repo_card_concurrency=1,
        repo_index_policy="full",
        repo_index_max_chunks_per_repo=20_000,
        repo_ingest_max_bytes=50_000_000,
        repo_ingest_exclude_patterns=".git,.env",
    )


def _arm(service: ExecutionService, window: str | None, gateway: _CardGateway) -> None:
    original = service._build_execute_context

    def _build(task_id: str, session, _original=original):
        ctx = _original(task_id, session)
        ctx.ingest_fail_window = window
        ctx.model_gateway = gateway
        return ctx

    service._build_execute_context = _build  # type: ignore[method-assign]


def _seed_plan(session, task_id: str) -> None:
    import uuid

    from mo_api.models.enums import PlanStepStatus, PlanStepTool, RiskLevel
    from mo_api.models.plan import Plan, PlanStep
    from mo_api.storage.repositories import PlanRepository

    steps = [
        PlanStep(
            id=node_id,
            node_id=node_id,
            title=node_id,
            description="skipped for the ingest restart proof",
            tool=PlanStepTool.CODE_UNDERSTANDING,
            risk_level=RiskLevel.LOW,
            requires_approval=False,
            status=PlanStepStatus.SKIPPED,
        )
        for node_id in _SKIPPED_NODES
    ]
    PlanRepository(session).create(
        plan=Plan(
            id=uuid.uuid4().hex,
            task_id=task_id,
            task_summary="ingest restart",
            proposed_steps=steps,
        ),
        version=1,
        thread_id=f"plan:{task_id}",
        approved=True,
    )


def _record(engine, task_id: str):
    from mo_api.storage.repo_ingest_repository import RepoIngestRepository

    rows = RepoIngestRepository(engine).list_by_task(task_id)
    assert len(rows) == 1
    return rows[0]


def _card_calls(gateway: _CardGateway) -> int:
    from mo_api.agents.repo_card import CARD_RECIPE_ID

    return sum(1 for recipe_id in gateway.recipe_ids if recipe_id == CARD_RECIPE_ID)


def _debug(engine, task_id: str) -> str:
    from sqlmodel import Session

    from mo_api.models.enums import TaskStatus
    from mo_api.storage.repositories import (
        EventRepository,
        PendingInterruptRepository,
        TaskRepository,
    )

    with Session(engine) as session:
        task = TaskRepository(session).get(task_id)
        pending = PendingInterruptRepository(session).get_active(task_id)
        events = EventRepository(session).list_since(task_id, 0)
    status = task.status.value if task is not None else "missing"
    reason = pending.reason if pending is not None else ""
    errors = [event.error_message for event in events if event.error_message]
    if task is not None and task.status is TaskStatus.FAILED and not errors:
        errors.append("task failed")
    return f"status={status} interrupt={reason!r} errors={errors[-3:]}"


async def _open_execute_graph(path):
    import aiosqlite
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

    connection = await aiosqlite.connect(str(path))
    saver = AsyncSqliteSaver(connection)
    await saver.setup()
    return connection, build_execute_graph(saver)


def _use_graph(monkeypatch, graph) -> None:
    async def _ensure():
        return graph

    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _ensure,
    )


async def _wait_for_window(engine, service: ExecutionService, task_id: str, window: str) -> None:
    import asyncio
    import time

    from sqlmodel import Session

    from mo_api.models.enums import TaskStatus
    from mo_api.storage.repositories import PendingInterruptRepository, TaskRepository

    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        with Session(engine) as session:
            pending = PendingInterruptRepository(session).get_active(task_id)
            task = TaskRepository(session).get(task_id)
        if task is not None and task.status is TaskStatus.FAILED:
            raise AssertionError(_debug(engine, task_id))
        if pending is not None and pending.node == "repo_ingest":
            if pending.reason != window:
                raise AssertionError(_debug(engine, task_id))
            running = service._background_tasks.get(task_id)
            if running is not None:
                await running
            return
        await asyncio.sleep(0.05)
    raise AssertionError(_debug(engine, task_id))


async def _wait_until_repo_ingest_returns(engine, graph, task_id: str):
    import asyncio
    import time

    from sqlmodel import Session

    from mo_api.models.enums import TaskStatus
    from mo_api.storage.repositories import TaskRepository

    config = {"configurable": {"thread_id": f"exec:{task_id}"}}
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        snapshot = await graph.aget_state(config)
        nxt = tuple(snapshot.next or ())
        with Session(engine) as session:
            task = TaskRepository(session).get(task_id)
        status = task.status if task is not None else None
        if "repo_ingest" in nxt and status is TaskStatus.FAILED:
            raise AssertionError(_debug(engine, task_id))
        if "repo_ingest" not in nxt and (nxt or status is not TaskStatus.EXECUTING):
            return snapshot
        await asyncio.sleep(0.05)
    raise AssertionError(_debug(engine, task_id))


async def _cancel_run(service: ExecutionService, task_id: str) -> None:
    import asyncio

    running = service._background_tasks.get(task_id)
    if running is None or running.done():
        return
    running.cancel()
    try:
        await running
    except (asyncio.CancelledError, Exception):
        return


@pytest.mark.asyncio
@pytest.mark.parametrize("window", _WINDOWS)
async def test_restart_window_resumes_on_a_new_execution_service(
    window, tmp_path, engine, monkeypatch
):
    """Each durable window pauses, then a new service resumes from SQLite."""
    from mo_api.adapters.repo_ingest.gitingest_adapter import GitingestAdapter
    from mo_api.agents.repo_card import CARD_RECIPE_ID
    from mo_api.models.task import TaskCreateRequest
    from mo_api.services.repo_ingest_metrics import onnx_minilm_cache_present
    from mo_api.services.task_service import TaskService
    from mo_api.tests.helpers.repo_ingest import DeterministicFakeEmbeddingFunction
    from sqlmodel import Session

    assert onnx_minilm_cache_present(), "local MiniLM cache is required; do not download it"
    calls = {"ingest": 0, "embed": 0}
    original_ingest = GitingestAdapter.ingest
    original_embed = DeterministicFakeEmbeddingFunction.__call__

    async def _ingest(self, repo_url: str, *, token: str | None = None):
        calls["ingest"] += 1
        return await original_ingest(self, repo_url, token=token)

    def _embed(self, documents):
        calls["embed"] += 1
        return original_embed(self, documents)

    monkeypatch.setattr(GitingestAdapter, "ingest", _ingest)
    monkeypatch.setattr(DeterministicFakeEmbeddingFunction, "__call__", _embed)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _node_settings(tmp_path),
    )
    gateway = _CardGateway()
    db_path = tmp_path / "exec.db"
    connection, graph = await _open_execute_graph(db_path)
    _use_graph(monkeypatch, graph)
    first: ExecutionService | None = None
    task_id = ""
    try:
        with Session(engine) as session:
            task = TaskService(session).create_task(
                TaskCreateRequest.model_validate(
                    {
                        "goal": "restart window",
                        "repo_urls": [_REPO_URL],
                        "permissions": {"allow_repo_clone": True},
                    }
                )
            )
            from mo_api.models.enums import TaskStatus
            from mo_api.storage.repositories import TaskRepository

            TaskRepository(session).update_status(task.task_id, TaskStatus.PLAN_APPROVED)
            _seed_plan(session, task.task_id)
            task_id = task.task_id

        first = ExecutionService(EventBus())
        _arm(first, window, gateway)
        await first.start(task.task_id)
        await _wait_for_window(engine, first, task.task_id, window)
        paused = _record(engine, task.task_id)
        embed_at_pause = calls["embed"]
        cards_at_pause = _card_calls(gateway)
        if window == "after_snapshot":
            assert _stage_status(paused, "snapshot") == "completed"
            assert calls["ingest"] == 1
            assert cards_at_pause == 0
            assert paused.card_id is None
        elif window == "during_index":
            assert calls["ingest"] == 1
            assert embed_at_pause >= 1
            assert cards_at_pause == 0
        elif window == "after_card_output":
            assert calls["ingest"] == 1
            assert cards_at_pause == 1
            assert isinstance(paused.card_output, dict)
            assert paused.card_id is None
            assert not paused.published_collection
        else:
            assert calls["ingest"] == 1
            assert cards_at_pause == 1
            assert paused.card_id
            assert paused.published_collection
        assert first._owner_id
    finally:
        if first is not None and task_id:
            await _cancel_run(first, task_id)
        await connection.close()

    connection, graph = await _open_execute_graph(db_path)
    _use_graph(monkeypatch, graph)
    second: ExecutionService | None = None
    try:
        snapshot = await graph.aget_state(
            {"configurable": {"thread_id": f"exec:{task.task_id}"}}
        )
        assert snapshot.next == ("repo_ingest",)
        second = ExecutionService(EventBus())
        assert second._owner_id != first._owner_id
        _arm(second, window, gateway)
        await second.approve_step(task.task_id, "repo_ingest", True, **approval_binding(engine, task.task_id))
        await _wait_until_repo_ingest_returns(engine, graph, task.task_id)
        resumed = _record(engine, task.task_id)
        assert calls["ingest"] == 1
        assert _card_calls(gateway) == 1
        assert resumed.card_id
        assert resumed.published_collection
        if window == "during_index":
            assert calls["embed"] == embed_at_pause
        assert gateway.recipe_ids.count(CARD_RECIPE_ID) == 1
    finally:
        if second is not None:
            await _cancel_run(second, task.task_id)
        await connection.close()


def _stage_status(record, stage: str) -> str:
    raw = (record.stages or {}).get(stage)
    if isinstance(raw, dict):
        return str(raw.get("status") or "")
    return ""


@pytest.mark.asyncio
async def test_live_execution_lease_is_not_stolen(tmp_path, engine, monkeypatch):
    """A second service cannot take a lease that the running owner still holds."""
    import asyncio

    from mo_api.adapters.repo_ingest.gitingest_adapter import GitingestAdapter
    from mo_api.models.task import TaskCreateRequest
    from mo_api.services.repo_ingest_metrics import onnx_minilm_cache_present
    from mo_api.services.task_service import TaskService
    from mo_api.storage.repositories import ExecutionLeaseRepository
    from sqlmodel import Session

    assert onnx_minilm_cache_present(), "local MiniLM cache is required; do not download it"
    started = asyncio.Event()
    release = asyncio.Event()
    original_ingest = GitingestAdapter.ingest

    async def _ingest(self, repo_url: str, *, token: str | None = None):
        started.set()
        await release.wait()
        return await original_ingest(self, repo_url, token=token)

    monkeypatch.setattr(GitingestAdapter, "ingest", _ingest)
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: _node_settings(tmp_path),
    )
    connection, graph = await _open_execute_graph(tmp_path / "exec.db")
    _use_graph(monkeypatch, graph)
    first: ExecutionService | None = None
    try:
        with Session(engine) as session:
            task = TaskService(session).create_task(
                TaskCreateRequest.model_validate(
                    {
                        "goal": "lease",
                        "repo_urls": [_REPO_URL],
                        "permissions": {"allow_repo_clone": True},
                    }
                )
            )
            from mo_api.models.enums import TaskStatus
            from mo_api.storage.repositories import TaskRepository

            TaskRepository(session).update_status(task.task_id, TaskStatus.PLAN_APPROVED)
            _seed_plan(session, task.task_id)
        gateway = _CardGateway()
        first = ExecutionService(EventBus())
        _arm(first, None, gateway)
        await first.start(task.task_id)
        await asyncio.wait_for(started.wait(), timeout=90)
        with Session(engine) as session:
            held = ExecutionLeaseRepository(session).get(task.task_id)
        assert held is not None
        assert held.owner_id == first._owner_id
        second = ExecutionService(EventBus())
        assert second._owner_id != first._owner_id
        await second.start(task.task_id)
        with Session(engine) as session:
            again = ExecutionLeaseRepository(session).get(task.task_id)
        assert again is not None
        assert again.owner_id == first._owner_id
        assert task.task_id not in second._background_tasks
    finally:
        release.set()
        if first is not None:
            await _cancel_run(first, task.task_id)
        await connection.close()
