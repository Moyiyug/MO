"""ExecutionService 单元测试。"""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approval_binding

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from mo_api.models.enums import NodeStatus, TaskStatus
from mo_api.models.step_approval import capture_step_scope
from mo_api.models.execution_control import InterruptKind, InterruptStatus
from mo_api.models.repo import RepoCard, RepoDigest
from mo_api.services.event_bus import EventBus
from mo_api.services.execution_service import ExecutionService
from mo_api.storage.repositories import (
    EventRepository,
    ExecutionLeaseRepository,
    PendingInterruptRepository,
    RepoCardRepository,
    TaskRepository,
)
from mo_api.storage.tables import TaskTable


class _FakeProfile:
    id = "fake"


@pytest.fixture
def mock_repo_ingest(monkeypatch):
    async def fake_ingest(self, repo_url: str, *, token: str | None = None):
        return RepoDigest(
            summary="summary",
            tree="README.md",
            content={
                "README.md": "# demo",
                "requirements.txt": "requests>=2.0",
            },
            source_uri=repo_url,
        )

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter.GitingestAdapter.ingest",
        fake_ingest,
    )


@pytest.fixture
def mock_gateway(monkeypatch):
    async def fake_complete(self, profile, messages, **kwargs):
        if "core_modules" in messages[0]["content"]:
            return '{"core_modules":["main.py"], "execution_path":"main -> run"}'
        return '{"project_type":"library","entrypoints":["main.py"],"risks":[]}'

    def fake_select(self, **kwargs):
        return _FakeProfile()

    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        fake_complete,
    )
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.select",
        fake_select,
    )


@pytest.fixture
def event_bus(engine, monkeypatch):
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    return EventBus()


@pytest.fixture
def executor(event_bus):
    return ExecutionService(event_bus)


def _seed_task(
    engine,
    task_id: str,
    *,
    status: TaskStatus = TaskStatus.PLAN_APPROVED,
    allow_repo_clone: bool = True,
) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="理解仓库",
                repo_urls=["https://github.com/o/r"],
                paper_urls=[],
                status=status.value,
                permissions={"allow_repo_clone": allow_repo_clone},
            )
        )
        session.commit()


async def _wait_for_task_status(
    engine, task_id: str, expected: TaskStatus, *, timeout: float = 15.0
) -> None:
    # The background workflow commits several stages before publishing the final status.
    # Allow for SQLite and worker contention during parallel test runs.
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        with Session(engine) as session:
            task = TaskRepository(session).get(task_id)
            if task is not None and task.status is expected:
                return
        await asyncio.sleep(0.1)
    with Session(engine) as session:
        task = TaskRepository(session).get(task_id)
    assert task is not None
    assert task.status is expected


async def _wait_for_waiting_event(
    engine, task_id: str, *, timeout: float = 5.0
) -> None:
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        with Session(engine) as session:
            events = EventRepository(session).list_since(task_id, 0)
        if any(event.status is NodeStatus.WAITING_USER for event in events):
            return
        await asyncio.sleep(0.05)
    pytest.fail(f"task {task_id} did not publish a waiting_user event")


@pytest.mark.asyncio
async def test_execute_emits_pending_running_completed(
    engine, executor, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-1"
    _seed_task(engine, task_id, allow_repo_clone=True)

    await executor.start(task_id)
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        statuses = [e.status for e in events]
        assert NodeStatus.PENDING in statuses
        assert NodeStatus.RUNNING in statuses
        assert NodeStatus.COMPLETED in statuses
        nodes = {e.node for e in events}
        assert "repo_ingest" in nodes
        assert "code_understanding" in nodes
        task = TaskRepository(session).get(task_id)
        assert task is not None
        assert task.status is TaskStatus.REPORT_DRAFT


@pytest.mark.asyncio
async def test_report_draft_waits_for_report_writer_generation(
    engine,
    executor,
    mock_repo_ingest,
    mock_gateway,
    monkeypatch,
) -> None:
    task_id = "exec-report-order"
    _seed_task(engine, task_id, allow_repo_clone=True)
    generation_started = asyncio.Event()
    allow_generation_finish = asyncio.Event()
    from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService

    original_generate_for_workflow = ResearchReportOrchestrationService.generate_for_workflow

    async def gated_generate_for_workflow(self, generated_task_id: str):
        assert generated_task_id == task_id
        generation_started.set()
        await allow_generation_finish.wait()
        return await original_generate_for_workflow(self, generated_task_id)

    monkeypatch.setattr(
        "mo_api.services.report_v3_orchestration.ResearchReportOrchestrationService.generate_for_workflow",
        gated_generate_for_workflow,
        raising=False,
    )

    await executor.start(task_id)
    await asyncio.wait_for(generation_started.wait(), timeout=5)

    with Session(engine) as session:
        running_task = TaskRepository(session).get(task_id)
        assert running_task is not None
        assert running_task.status is TaskStatus.EXECUTING

    allow_generation_finish.set()
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)


@pytest.mark.asyncio
async def test_requires_approval_pauses_at_waiting_user(
    engine, executor, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-2"
    _seed_task(engine, task_id, allow_repo_clone=False)

    await executor.start(task_id)
    await _wait_for_waiting_event(engine, task_id)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        assert any(
            e.node == "repo_ingest" and e.status is NodeStatus.WAITING_USER for e in events
        )
        task = TaskRepository(session).get(task_id)
        assert task is not None
        assert task.status is TaskStatus.EXECUTING


@pytest.mark.asyncio
async def test_approve_step_resumes_to_completed(
    engine, executor, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-3"
    _seed_task(engine, task_id, allow_repo_clone=False)

    await executor.start(task_id)
    await _wait_for_waiting_event(engine, task_id)
    await executor.approve_step(task_id, "repo_ingest", True, **approval_binding(engine, task_id))
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        assert any(
            e.node == "code_understanding" and e.status is NodeStatus.COMPLETED
            for e in events
        )
        task = TaskRepository(session).get(task_id)
        assert task is not None
        assert task.status is TaskStatus.REPORT_DRAFT


@pytest.mark.asyncio
async def test_reject_step_fails_task(
    engine, executor, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-4"
    _seed_task(engine, task_id, allow_repo_clone=False)

    await executor.start(task_id)
    await _wait_for_waiting_event(engine, task_id)
    await executor.approve_step(task_id, "repo_ingest", False)
    await asyncio.sleep(0.2)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        assert any(e.status is NodeStatus.FAILED for e in events)
        task = TaskRepository(session).get(task_id)
        assert task is not None
        assert task.status is TaskStatus.FAILED


@pytest.mark.asyncio
async def test_start_idempotent_when_already_running(
    engine, executor, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-6"
    _seed_task(engine, task_id, allow_repo_clone=False)

    await executor.start(task_id)
    executor._running.add(task_id)
    status = await executor.start(task_id)
    assert status is TaskStatus.EXECUTING


@pytest.mark.asyncio
async def test_start_recovers_stale_executing_task(
    engine, executor, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-stale"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING, allow_repo_clone=True)

    status = await executor.start(task_id)
    assert status is TaskStatus.EXECUTING
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        assert any(e.status is NodeStatus.COMPLETED for e in events)
        task = TaskRepository(session).get(task_id)
        assert task is not None
        assert task.status is TaskStatus.REPORT_DRAFT


@pytest.mark.asyncio
async def test_waiting_user_can_be_approved_when_event_is_published(
    engine, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-race"
    _seed_task(engine, task_id, allow_repo_clone=False)

    class AutoApprovingBus(EventBus):
        executor: ExecutionService

        async def publish(self, event):
            saved = await super().publish(event)
            if saved.status is NodeStatus.WAITING_USER:
                await self.executor.approve_step(saved.task_id, saved.node, True, **approval_binding(engine, saved.task_id))
            return saved

    bus = AutoApprovingBus()
    executor = ExecutionService(bus)
    bus.executor = executor

    await executor.start(task_id)
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)

    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        assert any(
            e.node == "code_understanding" and e.status is NodeStatus.COMPLETED
            for e in events
        )
        task = TaskRepository(session).get(task_id)
        assert task is not None
        assert task.status is TaskStatus.REPORT_DRAFT


@pytest.mark.asyncio
async def test_concurrent_start_only_creates_one_run(
    engine, executor, mock_repo_ingest, mock_gateway, monkeypatch
) -> None:
    """两个并发 start() 只触发一次 _run，验证 _start_lock 序列化行为。"""
    task_id = "exec-concurrent"
    _seed_task(engine, task_id, allow_repo_clone=True)

    run_count = 0

    async def counting_run(tid):
        nonlocal run_count
        run_count += 1
        # 保持任务足够长以便第二个 start 被锁阻塞
        await asyncio.sleep(0.3)

    monkeypatch.setattr(executor, "_run", counting_run)

    # 同时发起两个 start()
    statuses = await asyncio.gather(
        executor.start(task_id),
        executor.start(task_id),
    )

    assert all(s == TaskStatus.EXECUTING for s in statuses)
    await asyncio.sleep(0.5)  # 等待 counting_run 完成
    assert run_count == 1, (
        f"预期 _run 只被调用 1 次，实际调用 {run_count} 次。"
        f"_start_lock 应序列化并发 start()。"
    )


@pytest.mark.asyncio
async def test_reconcile_repairs_requested_interrupt_and_keeps_it_paused(
    engine, event_bus
) -> None:
    task_id = "exec-waiting-reconcile"
    _seed_task(
        engine,
        task_id,
        status=TaskStatus.EXECUTING,
        allow_repo_clone=False,
    )
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="repository clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:1",
            status=InterruptStatus.REQUESTED,
        )

    executor = ExecutionService(event_bus)

    assert await executor.reconcile_startup() == []
    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
        restored = PendingInterruptRepository(session).get_by_id(pending.id)
    assert restored is not None
    assert restored.status is InterruptStatus.WAITING_USER
    assert any(
        event.node == "repo_ingest"
        and event.status is NodeStatus.WAITING_USER
        for event in events
    )


@pytest.mark.asyncio
async def test_reconcile_schedules_executing_task_without_interrupt(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-reconcile"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    scheduled: list[str] = []
    executor = ExecutionService(event_bus)

    monkeypatch.setattr(
        executor,
        "_schedule_run",
        lambda recovered_task_id: scheduled.append(recovered_task_id) or True,
        raising=False,
    )

    assert await executor.reconcile_startup() == [task_id]
    assert scheduled == [task_id]


@pytest.mark.asyncio
async def test_reconcile_defers_unexpired_lease_from_previous_process(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-orphaned-lease"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        ExecutionLeaseRepository(session).acquire(
            task_id,
            "previous-process",
            ttl_seconds=300,
        )

    deferred: list[str] = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr(
        executor,
        "_defer_reconciliation",
        lambda recovered_task_id, expires_at: deferred.append(
            recovered_task_id
        ),
    )

    assert await executor.reconcile_startup() == []
    assert deferred == [task_id]


@pytest.mark.asyncio
async def test_reconcile_reclaims_expired_lease_from_previous_process(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-expired-lease"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    expired_now = datetime.now(timezone.utc) - timedelta(seconds=120)
    with Session(engine) as session:
        ExecutionLeaseRepository(
            session,
            now=lambda: expired_now,
        ).acquire(
            task_id,
            "previous-process",
            ttl_seconds=1,
        )

    scheduled: list[str] = []
    executor = ExecutionService(event_bus)

    async def record_run(recovered_task_id: str) -> None:
        scheduled.append(recovered_task_id)

    monkeypatch.setattr(executor, "_run", record_run)

    assert await executor.reconcile_startup() == [task_id]
    await asyncio.sleep(0.05)
    assert scheduled == [task_id]


@pytest.mark.asyncio
async def test_reconcile_resumes_approved_replan_interrupt(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-replan-resume-pending"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="replan_gate",
            kind=InterruptKind.REPLAN,
            reason="evidence conflict",
            required_action="review and approve regenerated plan",
            risk="medium",
            idempotency_key=f"{task_id}:replan:1",
            status=InterruptStatus.WAITING_USER,
        )
        PendingInterruptRepository(session).mark_resume_pending(pending.id)

    resumed: list[str] = []
    executor = ExecutionService(event_bus)

    async def record_resume(recovered_task_id: str) -> None:
        resumed.append(recovered_task_id)

    monkeypatch.setattr(executor, "resume_after_replan", record_resume)

    from mo_api.services.execution_start_intent import record_start_intent

    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=pending.id,
            input_fingerprint="sha256:replan",
            idempotency_key=f"{task_id}:start",
        )
    assert await executor.reconcile_startup() == [task_id]
    assert resumed == [task_id]


@pytest.mark.asyncio
async def test_reconcile_repairs_replan_approval_saga_before_resume(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-replan-saga-repair"
    _seed_task(
        engine,
        task_id,
        status=TaskStatus.WAITING_USER_APPROVAL,
    )
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="replan_gate",
            kind=InterruptKind.REPLAN,
            reason="evidence conflict",
            required_action="review and approve regenerated plan",
            risk="medium",
            idempotency_key=f"{task_id}:replan:1",
            status=InterruptStatus.WAITING_USER,
        )
        PendingInterruptRepository(session).mark_resume_pending(pending.id)

    resumed: list[str] = []
    executor = ExecutionService(event_bus)

    async def record_resume(recovered_task_id: str) -> None:
        resumed.append(recovered_task_id)

    monkeypatch.setattr(executor, "resume_after_replan", record_resume)

    assert await executor.reconcile_startup() == []
    assert resumed == []
    with Session(engine) as session:
        repaired = TaskRepository(session).get(task_id)
    assert repaired is not None
    assert repaired.status is TaskStatus.PLAN_APPROVED


@pytest.mark.asyncio
async def test_approved_step_stays_resume_pending_when_scheduling_conflicts(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-step-resume-pending"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
            approval_scope=capture_step_scope({"action": "repo_clone", "targets": [{"repo_url": "https://github.com/o/r"}]}).model_dump(mode="json"),
        )

    executor = ExecutionService(event_bus)
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: False)

    await executor.approve_step(task_id, "repo_ingest", True, **approval_binding(engine, task_id))

    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
    assert pending is not None
    assert pending.status is InterruptStatus.RESUME_PENDING


@pytest.mark.asyncio
async def test_reconcile_resumes_approved_step_at_interrupt_checkpoint(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-step-reconcile-resume"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
        )
        PendingInterruptRepository(session).mark_resume_pending(pending.id)

    class _FakeGraph:
        async def aget_state(self, config):
            return type("Snapshot", (), {"values": {"task_id": task_id}, "next": ("repo_ingest",)})()

    async def fake_graph():
        return _FakeGraph()

    scheduled: list[tuple[str, bool]] = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr("mo_api.services.execution_service.ensure_execute_graph", fake_graph)
    monkeypatch.setattr(
        executor,
        "_schedule_run",
        lambda recovered_task_id, *, resume=False: scheduled.append(
            (recovered_task_id, resume)
        )
        or True,
    )

    assert await executor.reconcile_startup() == [task_id]
    assert scheduled == [(task_id, True)]


@pytest.mark.asyncio
async def test_reconcile_continues_normally_when_approved_step_already_advanced(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-step-reconcile-advanced"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="clone requires approval",
            required_action="approve or reject",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:1",
            status=InterruptStatus.WAITING_USER,
        )
        PendingInterruptRepository(session).mark_resume_pending(pending.id)

    class _FakeGraph:
        async def aget_state(self, config):
            return type(
                "Snapshot",
                (),
                {
                    "values": {"task_id": task_id},
                    "next": ("code_understanding",),
                },
            )()

    async def fake_graph():
        return _FakeGraph()

    scheduled: list[tuple[str, bool]] = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr("mo_api.services.execution_service.ensure_execute_graph", fake_graph)
    monkeypatch.setattr(
        executor,
        "_schedule_run",
        lambda recovered_task_id, *, resume=False: scheduled.append(
            (recovered_task_id, resume)
        )
        or True,
    )

    assert await executor.reconcile_startup() == [task_id]
    assert scheduled == [(task_id, False)]
    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active(task_id) is None


def _paused_snapshot(task_id: str, repo_url: str, reason: str, checkpoint_id: str):
    class _Item:
        value = {
            "kind": "step_approval",
            "reason": reason,
            "repo": repo_url,
            "required_action": "批准后才继续该仓库的未完成阶段",
        }

    class _Paused:
        interrupts = (_Item(),)

    return type(
        "Snapshot",
        (),
        {
            "values": {"task_id": task_id},
            "next": ("repo_ingest",),
            "tasks": (_Paused(),),
            "config": {"configurable": {"checkpoint_id": checkpoint_id}},
        },
    )()


@pytest.mark.asyncio
async def test_startup_hands_off_a_new_checkpoint_interrupt_without_resuming(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-step-handoff"
    repo_a = "https://github.com/ultralytics/ultralytics"
    repo_b = "https://github.com/huggingface/pytorch-image-models"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        RepoCardRepository(session).create(
            RepoCard(
                id="card-a",
                task_id=task_id,
                repo_url=repo_a,
                repo_name="ultralytics",
                summary="published card",
                evidence_ids=["evidence-a"],
            )
        )
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="MODEL_RESPONSE_INVALID",
            required_action="明确批准后才允许新的一次调用",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:ckpt-a:step_approval:{repo_a}",
            status=InterruptStatus.RESUME_PENDING,
        )
        old_id = pending.id

    class _FakeGraph:
        async def aget_state(self, config):
            return _paused_snapshot(
                task_id,
                repo_b,
                "INDEX_EXPANSION_APPROVAL_REQUIRED",
                "ckpt-b",
            )

    async def fake_graph():
        return _FakeGraph()

    calls = {"model": 0, "embed": 0, "stream": 0}

    async def count_model(self, *args, **kwargs):
        calls["model"] += 1
        raise AssertionError("model call")

    def count_embed(self, texts):
        calls["embed"] += 1
        raise AssertionError("embedding")

    scheduled: list[tuple[str, bool]] = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr("mo_api.services.execution_service.ensure_execute_graph", fake_graph)
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        count_model,
    )
    monkeypatch.setattr(
        "mo_api.adapters.embeddings.local_repo_embedding.LocalRepoEmbedder.embed_documents",
        count_embed,
    )
    monkeypatch.setattr(
        executor,
        "_schedule_run",
        lambda recovered_task_id, *, resume=False: scheduled.append(
            (recovered_task_id, resume)
        )
        or True,
    )

    assert await executor.reconcile_startup() == []
    assert await executor.reconcile_startup() == []
    assert scheduled == []
    assert calls == {"model": 0, "embed": 0, "stream": 0}
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        previous = repo.get_by_id(old_id)
        active = repo.get_active(task_id)
        card = RepoCardRepository(session).get("card-a")
    assert card is not None and card.repo_url == repo_a
    assert previous is not None and previous.status is InterruptStatus.RESOLVED
    assert active is not None
    assert active.status is InterruptStatus.WAITING_USER
    assert active.reason == "INDEX_EXPANSION_APPROVAL_REQUIRED"
    assert repo_b in active.idempotency_key
    assert active.id != old_id

    async def record_stream(*args, **kwargs):
        calls["stream"] += 1

    monkeypatch.setattr(executor, "_stream_graph", record_stream)
    await executor._resume(task_id)
    assert calls["stream"] == 0
    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active(task_id).id == active.id


@pytest.mark.asyncio
async def test_unknown_checkpoint_interrupt_stops_without_resuming(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-step-unknown"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="MODEL_RESPONSE_INVALID",
            required_action="明确批准后才允许新的一次调用",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:ckpt-a:step_approval",
            status=InterruptStatus.RESUME_PENDING,
        )

    class _Opaque:
        value = ["unreadable"]

    class _Paused:
        interrupts = (_Opaque(),)

    class _FakeGraph:
        async def aget_state(self, config):
            return type(
                "Snapshot",
                (),
                {
                    "values": {"task_id": task_id},
                    "next": ("repo_ingest",),
                    "tasks": (_Paused(),),
                    "config": {"configurable": {"checkpoint_id": "ckpt-x"}},
                },
            )()

    async def fake_graph():
        return _FakeGraph()

    scheduled: list[str] = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr("mo_api.services.execution_service.ensure_execute_graph", fake_graph)
    monkeypatch.setattr(
        executor,
        "_schedule_run",
        lambda recovered_task_id, *, resume=False: scheduled.append(recovered_task_id) or True,
    )
    assert await executor.reconcile_startup() == []
    assert scheduled == []
    with Session(engine) as session:
        active = PendingInterruptRepository(session).get_active(task_id)
        events = EventRepository(session).list_since(task_id, 0)
    assert active is not None and active.id == pending.id
    assert any(event.input_summary == "审批身份无法确认" for event in events)


@pytest.mark.asyncio
async def test_committed_handoff_without_event_is_shown_again_without_resume(
    engine, event_bus, monkeypatch
) -> None:
    task_id = "exec-step-event-gap"
    repo_b = "https://github.com/huggingface/pytorch-image-models"
    _seed_task(engine, task_id, status=TaskStatus.EXECUTING)
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        old = repo.request(
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="MODEL_RESPONSE_INVALID",
            required_action="明确批准后才允许新的一次调用",
            risk="medium",
            idempotency_key=f"{task_id}:old",
            status=InterruptStatus.RESUME_PENDING,
        )
        created = repo.handoff_resumed(
            old_id=old.id,
            task_id=task_id,
            node="repo_ingest",
            kind=InterruptKind.STEP_APPROVAL,
            reason="INDEX_EXPANSION_APPROVAL_REQUIRED",
            required_action="批准后才继续该仓库的未完成阶段",
            risk="medium",
            idempotency_key=f"{task_id}:repo_ingest:ckpt-b:step_approval:{repo_b}",
        )
    scheduled: list[str] = []
    executor = ExecutionService(event_bus)
    monkeypatch.setattr(
        executor,
        "_schedule_run",
        lambda recovered_task_id, *, resume=False: scheduled.append(recovered_task_id) or True,
    )
    assert await executor.reconcile_startup() == []
    assert scheduled == []
    with Session(engine) as session:
        active = PendingInterruptRepository(session).get_active(task_id)
        events = EventRepository(session).list_since(task_id, 0)
    assert active is not None and active.id == created.id
    assert any(
        event.input_summary == "INDEX_EXPANSION_APPROVAL_REQUIRED" for event in events
    )


@pytest.mark.asyncio
async def test_step_approval_survives_execution_service_recreation(
    engine, event_bus, mock_repo_ingest, mock_gateway
) -> None:
    task_id = "exec-recreated-service"
    _seed_task(engine, task_id, allow_repo_clone=False)
    original = ExecutionService(event_bus)

    await original.start(task_id)
    await _wait_for_waiting_event(engine, task_id)

    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
    assert pending is not None
    assert pending.node == "repo_ingest"
    assert pending.status is InterruptStatus.WAITING_USER

    recreated = ExecutionService(event_bus)
    await recreated.approve_step(task_id, "repo_ingest", True, **approval_binding(engine, task_id))
    await _wait_for_task_status(engine, task_id, TaskStatus.REPORT_DRAFT)

    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active(task_id) is None


@pytest.mark.asyncio
async def test_checkpoint_read_failure_records_one_terminal_error(
    engine, event_bus
) -> None:
    class _BoomGraph:
        def __init__(self) -> None:
            self.reads = 0

        async def aget_state(self, config):
            del config
            self.reads += 1
            if self.reads == 1:
                return type("Snapshot", (), {"values": {}, "next": ()})()
            raise RuntimeError("InvalidUpdateError concurrent evidence_items")

        async def astream(self, *args, **kwargs):
            del args, kwargs
            raise RuntimeError("InvalidUpdateError concurrent evidence_items")
            yield {}

    recorded: list[tuple[str, str]] = []

    async def record_failure(task_id: str, node: str, message: str) -> None:
        del task_id
        recorded.append((node, message))

    executor = ExecutionService(event_bus)
    executor._fail_task = record_failure  # type: ignore[method-assign]
    await executor._stream_graph(
        "exec-bad-checkpoint",
        _BoomGraph(),
        {},
        {"configurable": {"thread_id": "exec-bad-checkpoint"}},
    )
    assert len(recorded) == 1
    assert "InvalidUpdateError" in recorded[0][1]
