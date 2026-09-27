"""Execute, approved resume, and startup share one report-recovery lifecycle."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from sqlmodel import Session, func, select

from mo_api.models.enums import PlanStepStatus, PlanStepTool, RiskLevel, TaskStatus
from mo_api.models.execution_control import InterruptKind, InterruptStatus
from mo_api.models.plan import Plan, PlanStep
from mo_api.models.report_recovery import (
    ApprovedBudget,
    ExecuteStartRequest,
    ReportRecoveryRequest,
)
from mo_api.models.report_v3 import (
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from mo_api.services.event_bus import EventBus
from mo_api.services.execution_service import (
    ExecutionConflictError,
    ExecutionService,
    inspect_checkpoint_copy,
)
from mo_api.services.execution_start_intent import record_start_intent
from mo_api.models.report_generation_stage import (
    ReportGenerationStageResult,
    ReportGenerationStageStatus,
)
from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
from mo_api.services.report_generation_failure import version_bump_authorizes_paid_call
from mo_api.storage.report_v3_repository import ReportGenerationStageRepository
from mo_api.storage.tables import ReportGenerationStageTable
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_recovery_service import (
    RecoveryWindowHalt,
    ReportRecoveryService,
)
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
from mo_api.services.state_machine import InvalidTransitionError
from mo_api.storage.report_v3_repository import (
    ReportSnapshotRepository,
    ResearchGenerationOperationRepository,
)
from mo_api.storage.repositories import (
    ExecutionLeaseRepository,
    PendingInterruptRepository,
    PlanRepository,
    TaskRepository,
)
from mo_api.storage.tables import ExecutionBoundaryTable, ReportSnapshotTable, TaskTable
from mo_api.workflows.execute_context import get_context, register_context
from mo_api.workflows.node_contract import WorkflowNode

NOW = datetime.now(timezone.utc)
SKIPPED = [
    node.value for node in WorkflowNode if node is not WorkflowNode.REPORT_WRITER
]


def _patch_engines(monkeypatch, engine) -> None:
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)


def _seed(engine, task_id: str) -> None:
    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal="recover the report",
                repo_urls=["https://github.com/owner/repo-a"],
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status=TaskStatus.PLAN_APPROVED.value,
                created_at=NOW,
            )
        )
        session.commit()
        PlanRepository(session).create(
            plan=Plan(
                id=f"plan-{task_id}",
                task_id=task_id,
                task_summary="report recovery",
                proposed_steps=[
                    PlanStep(
                        id=node_id,
                        node_id=node_id,
                        title=node_id,
                        description="skipped so the report boundary is reached",
                        tool=PlanStepTool.CODE_UNDERSTANDING,
                        risk_level=RiskLevel.LOW,
                        requires_approval=False,
                        status=PlanStepStatus.SKIPPED,
                    )
                    for node_id in SKIPPED
                ],
            ),
            version=1,
            thread_id=f"plan:{task_id}",
            approved=True,
        )


def _status(engine, task_id: str) -> TaskStatus:
    with Session(engine) as session:
        task = TaskRepository(session).get(task_id)
        assert task is not None
        return task.status


def _active(engine, task_id: str):
    with Session(engine) as session:
        return PendingInterruptRepository(session).get_active(task_id)


def _snapshot_count(engine, task_id: str) -> int:
    with Session(engine) as session:
        return int(
            session.exec(
                select(func.count())
                .select_from(ReportSnapshotTable)
                .where(ReportSnapshotTable.task_id == task_id)
            ).one()
        )


def _budget() -> ApprovedBudget:
    return ApprovedBudget(
        max_logical_calls=1,
        max_transport_attempts=1,
        max_wall_seconds=30,
    )


def _approve(engine, task_id: str, interrupt_id: str):
    with Session(engine) as session:
        boundary = session.get(ExecutionBoundaryTable, interrupt_id)
        assert boundary is not None
        return ReportRecoveryService(session).decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=interrupt_id,
                idempotency_key=f"approve-{interrupt_id[:8]}",
                expected_plan_version=boundary.plan_version,
                expected_manifest_fingerprint=boundary.input_fingerprint,
                action="approve_retry",
                approved_budget=_budget(),
            ),
        )


@pytest.fixture
def failing_generate(monkeypatch):
    calls = {"n": 0}

    async def generate(self, task_id: str):
        calls["n"] += 1
        raise ReaderReportPipelineError(
            "model output invalid",
            failure_code="MODEL_OUTPUT_CONTRACT_INVALID",
        )

    monkeypatch.setattr(
        "mo_api.workflows.nodes.report_writer.ResearchReportOrchestrationService.generate_for_workflow",
        generate,
    )

    async def no_paid(self, *args, **kwargs):
        raise AssertionError("paid model call")

    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        no_paid,
    )
    return calls


@pytest.mark.asyncio
async def test_second_failure_waits_and_resume_registers_context(
    engine, monkeypatch, failing_generate
) -> None:
    task_id = "report-lifecycle"
    _patch_engines(monkeypatch, engine)
    _seed(engine, task_id)
    registered: list[str] = []

    def spy(registered_task_id, ctx, _real=register_context):
        registered.append(registered_task_id)
        _real(registered_task_id, ctx)

    monkeypatch.setattr("mo_api.services.execution_service.register_context", spy)
    service = ExecutionService(EventBus())
    await service.start(task_id)
    await service._background_tasks[task_id]

    assert failing_generate["n"] == 1
    assert _status(engine, task_id) is TaskStatus.WAITING_USER_APPROVAL
    first = _active(engine, task_id)
    assert first is not None
    assert first.kind is InterruptKind.REPORT_RECOVERY
    with pytest.raises(KeyError):
        get_context(task_id)

    decision = _approve(engine, task_id, first.id)
    assert decision.task_status == "PLAN_APPROVED"
    assert decision.requires_explicit_execute is True
    assert failing_generate["n"] == 1
    assert decision.execution_context is not None

    request = ExecuteStartRequest(
        idempotency_key="recover-execute-01",
        expected_plan_version=decision.execution_context.expected_plan_version,
        interrupt_id=decision.execution_context.interrupt_id,
        expected_input_fingerprint=decision.execution_context.expected_input_fingerprint,
    )
    await service.start(task_id, request)
    await service._background_tasks[task_id]

    assert failing_generate["n"] == 2
    assert registered.count(task_id) >= 2
    assert _status(engine, task_id) is TaskStatus.WAITING_USER_APPROVAL
    second = _active(engine, task_id)
    assert second is not None
    assert second.id != first.id
    assert second.status is InterruptStatus.WAITING_USER
    with Session(engine) as session:
        consumed = PendingInterruptRepository(session).get_by_id(first.id)
    assert consumed is not None
    assert consumed.status is InterruptStatus.RESOLVED
    with pytest.raises((ExecutionConflictError, InvalidTransitionError)):
        await service.start(task_id, request)
    assert failing_generate["n"] == 2
    with pytest.raises(KeyError):
        get_context(task_id)


@pytest.mark.asyncio
async def test_startup_reconciliation_resumes_with_the_same_context(
    engine, monkeypatch, failing_generate
) -> None:
    task_id = "report-startup"
    _patch_engines(monkeypatch, engine)
    _seed(engine, task_id)
    registered: list[str] = []

    def spy(registered_task_id, ctx, _real=register_context):
        registered.append(registered_task_id)
        _real(registered_task_id, ctx)

    monkeypatch.setattr("mo_api.services.execution_service.register_context", spy)
    service = ExecutionService(EventBus())
    await service.start(task_id)
    await service._background_tasks[task_id]
    first = _active(engine, task_id)
    assert first is not None
    decision = _approve(engine, task_id, first.id)
    assert decision.execution_context is not None
    before = failing_generate["n"]
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=decision.execution_context.expected_plan_version,
            interrupt_id=decision.execution_context.interrupt_id,
            input_fingerprint=decision.execution_context.expected_input_fingerprint,
            idempotency_key="startup-execute-01",
        )
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)

    fresh = ExecutionService(EventBus())
    scheduled = await fresh.reconcile_startup()
    assert task_id in scheduled
    await fresh._background_tasks[task_id]

    assert failing_generate["n"] == before + 1
    assert task_id in registered
    assert _status(engine, task_id) is TaskStatus.WAITING_USER_APPROVAL
    second = _active(engine, task_id)
    assert second is not None
    assert second.id != first.id
    with pytest.raises(KeyError):
        get_context(task_id)


@pytest.mark.asyncio
async def test_completed_operation_does_not_append_a_second_snapshot(engine) -> None:
    task_id = "report-once"
    _seed(engine, task_id)
    with Session(engine) as session:
        context = ReportContextService(session).build(task_id)
        service = ResearchReportOrchestrationService(session)
        key = service.operation_key(task_id, context)
        snapshot = ReportSnapshotRepository(session).create_next(
            ReportSnapshot(
                id="snapshot-once",
                task_id=task_id,
                version=1,
                report_template="method_selection",
                artifact_references=[],
                sections=[],
                markdown="",
                status=ReportSnapshotStatus.DRAFT,
                provenance=ReportSnapshotProvenance(
                    renderer_name="v3",
                    renderer_version="1",
                    source_fingerprint=context.source_fingerprint(),
                ),
                created_at=NOW,
            )
        )
        operation = service.new_operation(key, task_id, context)
        ResearchGenerationOperationRepository(session).claim(operation)
        ResearchGenerationOperationRepository(session).complete(
            key,
            result_artifact_ids=[],
            result_snapshot_id=snapshot.id,
            completed_at=NOW,
        )
        session.commit()
        first = await service.generate_for_workflow(task_id)
        second = await service.generate_for_workflow(task_id)
        assert first.id == snapshot.id
        assert second.id == snapshot.id
    assert _snapshot_count(engine, task_id) == 1


@pytest.mark.asyncio
async def test_failure_windows_do_not_call_the_model_or_finish(
    engine, monkeypatch, failing_generate
) -> None:
    task_id = "report-window"
    _patch_engines(monkeypatch, engine)
    _seed(engine, task_id)
    service = ExecutionService(EventBus())
    await service.start(task_id)
    await service._background_tasks[task_id]
    first = _active(engine, task_id)
    assert first is not None
    before = failing_generate["n"]

    recovery = None
    with Session(engine) as session:
        recovery = ReportRecoveryService(session)
        recovery.fail_window = "after_approval_commit"
        boundary = session.get(ExecutionBoundaryTable, first.id)
        assert boundary is not None
        with pytest.raises(RecoveryWindowHalt):
            recovery.decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id=first.id,
                    idempotency_key="approve-window-01",
                    expected_plan_version=boundary.plan_version,
                    expected_manifest_fingerprint=boundary.input_fingerprint,
                    action="approve_retry",
                    approved_budget=_budget(),
                ),
            )
    assert _status(engine, task_id) is TaskStatus.PLAN_APPROVED
    assert failing_generate["n"] == before
    with Session(engine) as session:
        boundary = session.get(ExecutionBoundaryTable, first.id)
    assert boundary is not None
    request = ExecuteStartRequest(
        idempotency_key="window-execute-01",
        expected_plan_version=boundary.plan_version,
        interrupt_id=first.id,
        expected_input_fingerprint=boundary.input_fingerprint,
    )
    runner = ExecutionService(EventBus())
    runner.recovery_fail_window = "after_execute_intent"
    with pytest.raises(RecoveryWindowHalt):
        await runner.start(task_id, request)
    assert failing_generate["n"] == before
    assert _status(engine, task_id) is TaskStatus.EXECUTING
    assert _snapshot_count(engine, task_id) == 0

    resumed = ExecutionService(EventBus())
    resumed.recovery_fail_window = "before_context"
    await resumed.start(task_id, request)
    with pytest.raises(RecoveryWindowHalt):
        await resumed._background_tasks[task_id]
    assert failing_generate["n"] == before
    assert _status(engine, task_id) is not TaskStatus.FAILED
    assert _status(engine, task_id) is not TaskStatus.REPORT_DRAFT

    again = ExecutionService(EventBus())
    again.recovery_fail_window = "before_model_call"
    await again.start(task_id, request)
    with pytest.raises(RecoveryWindowHalt):
        await again._background_tasks[task_id]
    assert failing_generate["n"] == before
    assert _status(engine, task_id) is not TaskStatus.REPORT_DRAFT


@pytest.mark.asyncio
async def test_foreign_lease_does_not_resume_the_model(
    engine, monkeypatch, failing_generate
) -> None:
    task_id = "report-lease"
    _patch_engines(monkeypatch, engine)
    _seed(engine, task_id)
    service = ExecutionService(EventBus())
    await service.start(task_id)
    await service._background_tasks[task_id]
    first = _active(engine, task_id)
    assert first is not None
    decision = _approve(engine, task_id, first.id)
    assert decision.execution_context is not None
    before = failing_generate["n"]
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=decision.execution_context.expected_plan_version,
            interrupt_id=decision.execution_context.interrupt_id,
            input_fingerprint=decision.execution_context.expected_input_fingerprint,
            idempotency_key="lease-execute-01",
        )
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)
        ExecutionLeaseRepository(session).acquire(
            task_id, "other-owner", ttl_seconds=60
        )
    fresh = ExecutionService(EventBus())
    scheduled = await fresh.reconcile_startup()
    assert task_id not in scheduled
    assert failing_generate["n"] == before
    assert _status(engine, task_id) is TaskStatus.EXECUTING
    for job in list(fresh._deferred_reconciliations.values()):
        job.cancel()


def test_damaged_checkpoint_copy_is_not_auto_resumed(tmp_path: Path) -> None:
    source = tmp_path / "checkpoints.db"
    connection = sqlite3.connect(source)
    try:
        SqliteSaver(connection).setup()
    finally:
        connection.close()
    original = source.read_bytes()
    damaged = tmp_path / "checkpoints-copy.db"
    damaged.write_bytes(original)
    with damaged.open("r+b") as handle:
        handle.seek(0)
        handle.write(b"not a sqlite database!!!!")
    assert inspect_checkpoint_copy(str(source)) == "readable"
    assert inspect_checkpoint_copy(str(damaged)) == "unrecoverable"
    assert source.read_bytes() == original
    assert source.exists()


@pytest.mark.asyncio
async def test_unreadable_checkpoint_does_not_change_task_status(
    engine, monkeypatch, execute_graph
) -> None:
    task_id = "report-damaged"
    _patch_engines(monkeypatch, engine)
    _seed(engine, task_id)
    with Session(engine) as session:
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)

    async def broken(_config):
        raise sqlite3.DatabaseError("file is not a database")

    monkeypatch.setattr(execute_graph, "aget_state", broken)
    service = ExecutionService(EventBus())
    await service.reconcile_startup()
    job = service._background_tasks.get(task_id)
    if job is not None:
        await job
    assert _status(engine, task_id) is TaskStatus.EXECUTING
    assert task_id in service._unrecoverable_checkpoints


def test_prompt_change_recomputes_only_that_stage_and_does_not_authorize_payment(engine) -> None:
    now = datetime(2026, 9, 27, tzinfo=timezone.utc)
    boundary = {
        "task_id": "report-stages",
        "plan_version": 2,
        "artifact_source_fingerprint": "sha256:artifacts",
        "stage_name": "section_write",
        "input_fingerprint": "sha256:same-input",
        "logical_route": "report_section",
        "model_profile_id": "research-writer",
    }
    with Session(engine) as session:
        repo = ReportGenerationStageRepository(session)

        def _open(stage_id: str, section_key: str, prompt_version: str) -> None:
            repo.claim(
                ReportGenerationStageResult(
                    id=stage_id,
                    operation_key="report-stages:reader",
                    task_id="report-stages",
                    plan_version=2,
                    artifact_source_fingerprint="sha256:artifacts",
                    stage_name="section_write",
                    section_key=section_key,
                    input_fingerprint="sha256:same-input",
                    prompt_version=prompt_version,
                    logical_route="report_section",
                    model_profile_id="research-writer",
                    status=ReportGenerationStageStatus.RUNNING,
                    created_at=now,
                    updated_at=now,
                )
            )

        _open("stage-plan", "experiment_plan", "section.v1")
        repo.mark_needs_review(
            "stage-plan",
            error_summary="duplicate json key",
            updated_at=now,
        )
        _open("stage-conclusion", "conclusion", "section.v1")
        repo.complete(
            "stage-conclusion",
            structured_output={"markdown": "kept"},
            output_fingerprint="sha256:conclusion",
            completed_at=now,
        )
        session.commit()

        kept = repo.find_reusable(**boundary, section_key="conclusion", prompt_version="section.v1")
        changed = repo.find_reusable(
            **boundary, section_key="experiment_plan", prompt_version="section.v2"
        )
        still_kept = repo.find_reusable(
            **boundary, section_key="conclusion", prompt_version="section.v1"
        )
        session.commit()
        review = session.get(ReportGenerationStageTable, "stage-plan")
        conclusion = session.get(ReportGenerationStageTable, "stage-conclusion")

    assert kept is not None
    assert kept.status is ReportGenerationStageStatus.COMPLETED
    assert changed is None
    assert still_kept is not None
    assert still_kept.output_fingerprint == "sha256:conclusion"
    assert version_bump_authorizes_paid_call(
        previous_request_state="unknown", version_changed=True
    ) is False
    assert version_bump_authorizes_paid_call(
        previous_request_state="response_recorded", version_changed=True
    ) is False
    assert review is not None and review.status == "needs_review"
    assert conclusion is not None and conclusion.status == "completed"


@pytest.mark.asyncio
async def test_zero_page_research_stays_a_gap_on_the_progress_read(engine) -> None:
    from sqlmodel import Session

    from mo_api.adapters.paper_research.base import WebResearchResult
    from mo_api.models.enums import EvidenceStrength
    from mo_api.services.evidence_service import EvidenceService
    from mo_api.services.report_progress import ReportProgressService
    from mo_api.workflows.execute_context import ExecuteContext, clear_context, register_context
    from mo_api.workflows.nodes.paper_research import paper_research

    class _Bus:
        async def publish(self, event):
            return event

    class _Web:
        def __init__(self) -> None:
            self.calls = 0

        async def research(self, query: str, report_type: str = "research_report"):
            self.calls += 1
            return WebResearchResult(report="一段没有来源的摘要", sources=[])

    web = _Web()
    now = datetime(2026, 9, 27, tzinfo=timezone.utc)
    with Session(engine) as session:
        ctx = ExecuteContext(
            task_id="paper-gap",
            event_bus=_Bus(),
            evidence_service=EvidenceService(session),
            repo_adapter=object(),  # type: ignore[arg-type]
            paper_adapter=object(),  # type: ignore[arg-type]
            web_adapter=web,  # type: ignore[arg-type]
            model_gateway=object(),  # type: ignore[arg-type]
            vector_store_factory=lambda _task: object(),  # type: ignore[arg-type]
            sandbox_runner=object(),  # type: ignore[arg-type]
        )
        register_context("paper-gap", ctx)
        try:
            await paper_research(
                {
                    "task_id": "paper-gap",
                    "goal": "比较三个图像仓库",
                    "permissions": {"allow_web_search": True},
                    "paper_urls": [],
                    "repo_urls": [],
                }
            )
            items = ctx.evidence_service.list_by_task("paper-gap")
            progress = ReportProgressService(session, now=lambda: now).get("paper-gap")
        finally:
            clear_context("paper-gap")

    assert web.calls == 1
    assert items
    assert all(item.strength is EvidenceStrength.MISSING for item in items)
    text = " ".join(item.quote_or_summary for item in items)
    assert "可引用" in text
    assert "充分" not in text
    assert progress.literature_note == "调研调用已完成，但没有抓到可引用页面。"
