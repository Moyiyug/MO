"""S7: both operation tables, the task, and report_writer events close together."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import (
    EvidenceStrength,
    NodeStatus,
    SourceType,
    TaskStatus,
)
from mo_api.models.evidence import EvidenceItem
from mo_api.models.execution_control import InterruptStatus
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.report_v3 import ReportSnapshotStatus
from mo_api.services.event_bus import EventBus
from mo_api.services.execution_service import ExecutionService
from mo_api.services.reader_report_pipeline import ReaderReportPipelineUnavailable
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_generation_failure import GenerationFailure
from mo_api.services.report_progress import ReportProgressService
from mo_api.services.report_recovery_service import RecoveryWindowHalt
from mo_api.services.state_machine import InvalidTransitionError
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
from mo_api.services.report_v3_renderer import ReportNarrativeRenderer
from mo_api.services.research_quality import ReportQualityGate
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.repositories import EventRepository, PendingInterruptRepository
from mo_api.storage.tables import (
    EvidenceTable,
    ExecutionBoundaryTable,
    ExecutionLeaseTable,
    PendingInterruptTable,
    PlanTable,
    ReportGenerationOperationTable,
    ReportSnapshotTable,
    RepoCardTable,
    ResearchGenerationOperationTable,
    TaskTable,
)
from mo_api.workflows.execute_context import (
    ExecuteContext,
    clear_context,
    register_context,
)


NOW = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("task_status,explicit,expected", [
    (TaskStatus.PLAN_APPROVED.value, False, False),
    (TaskStatus.EXECUTING.value, False, False),
    (TaskStatus.EXECUTING.value, True, True),
])
def test_recovery_reopens_both_operations_only_after_explicit_execute(engine, task_status, explicit, expected):
    from mo_api.services.execution_start_intent import record_start_intent
    from mo_api.services.report_operation_close import reopen_report_operations
    task_id, key = "progress-resume", "progress-resume:report"
    with Session(engine) as session:
        _seed_task(session, task_id, status=task_status)
        _research(session, task_id, key, status="needs_review", completed_at=NOW)
        _reader(session, task_id, key, status="needs_review", completed_at=NOW)
        _interrupt(session, task_id, "approved", status="resume_pending", created_at=NOW, idempotency_key="approved")
        session.add(ExecutionBoundaryTable(interrupt_id="approved", task_id=task_id, plan_version=1, input_fingerprint="manifest"))
        session.commit()
        if explicit:
            record_start_intent(session, task_id=task_id, plan_version=1, interrupt_id="approved", input_fingerprint="manifest", idempotency_key="start")
        assert reopen_report_operations(session, task_id=task_id, operation_key=key) is expected
        for table in (ResearchGenerationOperationTable, ReportGenerationOperationTable):
            row = session.get(table, key)
            assert row.status == ("running" if expected else "needs_review")
            assert (row.completed_at is None) is expected
        progress = ReportProgressService(session).get(task_id)
        if expected:
            assert progress.status == "running"
            assert progress.recovery is None
        else:
            assert progress.recovery is not None


class _FailingRegistry:
    async def build_all_enhanced(self, request):
        raise RuntimeError(
            "failed at C:\\Users\\Admin\\secret.py api_key=top-secret"
        )


class _CountingRegistry:
    def __init__(self) -> None:
        self.calls = 0

    async def build_all_enhanced(self, request):
        del request
        self.calls += 1
        raise AssertionError("builder must not run")


class _FlushSnapshotPipeline:
    def __init__(self, session, *, context, artifacts, operation_key, **kwargs):
        del operation_key, kwargs
        self.session = session
        self.context = context
        self.artifacts = artifacts

    async def generate(self, task_id):
        snapshot = ReportNarrativeRenderer().render(
            task_id=task_id,
            template=self.context.task.template or "research_landscape",
            artifacts=self.artifacts,
            output_language=self.context.task.output_language.value,
        )
        evaluation = ReportQualityGate("deterministic-v1").evaluate(
            task_id=task_id,
            snapshot_id=snapshot.id,
            artifacts=self.artifacts,
            evidence_items=self.context.evidence_items,
            snapshot=snapshot,
            output_language=self.context.task.output_language.value,
        )
        snapshot = snapshot.model_copy(
            update={
                "status": (
                    ReportSnapshotStatus.BLOCKED
                    if evaluation.is_blocked
                    else ReportSnapshotStatus.DRAFT
                ),
                "quality_evaluation_id": evaluation.id,
            }
        )
        snapshot = ReportSnapshotRepository(self.session).create_next(snapshot)
        ReportQualityEvaluationRepository(self.session).add(evaluation)
        self.session.flush()
        return snapshot


class _EmptyGraph:
    def __init__(self, chunks):
        self._chunks = chunks

    async def aget_state(self, config):
        del config
        return SimpleNamespace(values={}, next=(), tasks=())

    async def astream(self, input_state, config, stream_mode="updates"):
        del input_state, config, stream_mode
        for chunk in self._chunks:
            yield chunk


def _close():
    from mo_api.services.report_v3_orchestration import close_report_operations

    return close_report_operations


def _audits(session: Session, task_id: str | None = None):
    from mo_api.storage.tables import ReportOperationReconciliationAuditTable

    statement = select(ReportOperationReconciliationAuditTable)
    if task_id is not None:
        statement = statement.where(
            ReportOperationReconciliationAuditTable.task_id == task_id
        )
    return session.exec(statement).all()


def _seed_context(session: Session, task_id: str, *, status: str = TaskStatus.EXECUTING.value) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="Choose a reproducible method",
            repo_urls=["repo:a", "repo:b"],
            paper_urls=[],
            output_language="en",
            template="method_selection",
            permissions={"allow_repo_clone": True},
            status=status,
            created_at=NOW,
        )
    )
    plan = Plan(
        id=f"{task_id}-plan",
        task_id=task_id,
        task_summary="Approved report workflow",
    )
    session.add(
        PlanTable(
            id=plan.id,
            task_id=task_id,
            version=1,
            thread_id=f"{task_id}:v1",
            plan_data=plan.model_dump(mode="json"),
            approved=True,
            created_at=NOW,
        )
    )
    for card in [
        RepoCard(
            id=f"{task_id}-r1",
            task_id=task_id,
            repo_url="repo:a",
            repo_name="A",
            summary="A",
            project_type="library",
            evidence_ids=[f"{task_id}-e1"],
        ),
        RepoCard(
            id=f"{task_id}-r2",
            task_id=task_id,
            repo_url="repo:b",
            repo_name="B",
            summary="B",
            project_type="library",
            evidence_ids=[f"{task_id}-e1"],
        ),
    ]:
        session.add(
            RepoCardTable(
                id=card.id,
                task_id=task_id,
                repo_url=card.repo_url,
                card_data=card.model_dump(mode="json"),
            )
        )
    for item in [
        EvidenceItem(
            id=f"{task_id}-e1",
            task_id=task_id,
            source_type=SourceType.REPO_FILE,
            source_uri="repo:a",
            quote_or_summary="documented",
            strength=EvidenceStrength.STRONG,
            created_at=NOW,
        ),
        EvidenceItem(
            id=f"{task_id}-run1",
            task_id=task_id,
            source_type=SourceType.RUN_LOG,
            source_uri="run",
            quote_or_summary="passed",
            strength=EvidenceStrength.STRONG,
            created_at=NOW,
        ),
    ]:
        session.add(
            EvidenceTable(
                id=item.id,
                task_id=task_id,
                source_uri=item.source_uri,
                locator=item.locator,
                evidence_data=item.model_dump(mode="json"),
            )
        )
    session.commit()


def _operation_key(session: Session, task_id: str) -> str:
    context = ReportContextService(session).build(task_id)
    return ResearchReportOrchestrationService.operation_key(task_id, context)


def _seed_task(session: Session, task_id: str, *, status: str = TaskStatus.EXECUTING.value) -> None:
    session.add(
        TaskTable(
            id=task_id,
            goal="理解仓库",
            repo_urls=["https://github.com/o/r"],
            paper_urls=[],
            status=status,
            permissions={"allow_repo_clone": True},
            created_at=NOW,
        )
    )


def _research(
    session: Session,
    task_id: str,
    key: str,
    *,
    status: str = "running",
    snapshot_id: str | None = None,
    completed_at: datetime | None = None,
    started_at: datetime | None = None,
    error_summary: str | None = None,
) -> None:
    session.add(
        ResearchGenerationOperationTable(
            operation_key=key,
            task_id=task_id,
            owner="test-owner",
            target_kind="report",
            target_key="full",
            input_fingerprint="sha256:s7",
            status=status,
            result_snapshot_id=snapshot_id,
            started_at=started_at or NOW - timedelta(minutes=5),
            completed_at=completed_at,
            error_summary=error_summary,
        )
    )


def _reader(
    session: Session,
    task_id: str,
    key: str,
    *,
    status: str = "running",
    report_id: str | None = None,
    completed_at: datetime | None = None,
    reader_contract_version: str | None = "legacy",
) -> None:
    session.add(
        ReportGenerationOperationTable(
            operation_key=key,
            task_id=task_id,
            owner_id="reader-pipeline",
            status=status,
            started_at=NOW - timedelta(minutes=5),
            completed_at=completed_at,
            report_id=report_id,
            reader_contract_version=reader_contract_version,
        )
    )


def _snapshot(session: Session, task_id: str, snapshot_id: str, *, version: int = 1) -> None:
    session.add(
        ReportSnapshotTable(
            id=snapshot_id,
            task_id=task_id,
            version=version,
            schema_version="reader-report-v3",
            report_template="method_selection",
            markdown="# kept",
            status="draft",
            reader_ready=True,
            created_at=NOW - timedelta(minutes=30),
        )
    )


def _interrupt(
    session: Session,
    task_id: str,
    interrupt_id: str,
    *,
    status: str,
    created_at: datetime,
    idempotency_key: str,
) -> None:
    session.add(
        PendingInterruptTable(
            id=interrupt_id,
            task_id=task_id,
            node="report_writer",
            kind="report_recovery",
            status=status,
            reason="report generation needs review",
            required_action="choose the next research step",
            risk="medium",
            idempotency_key=idempotency_key,
            created_at=created_at,
        )
    )


def _rows(session: Session, task_id: str, key: str):
    reader = session.get(ReportGenerationOperationTable, key)
    research = session.get(ResearchGenerationOperationTable, key)
    snapshots = session.exec(
        select(ReportSnapshotTable).where(ReportSnapshotTable.task_id == task_id)
    ).all()
    return reader, research, snapshots


def _last_report_event(session: Session, task_id: str):
    found = None
    for event in EventRepository(session).list_since(task_id, 0):
        if event.node == "report_writer":
            found = event
    return found


def _register(task_id: str, window: str | None) -> None:
    ctx = ExecuteContext(
        task_id=task_id,
        event_bus=EventBus(),
        evidence_service=object(),  # type: ignore[arg-type]
        repo_adapter=object(),  # type: ignore[arg-type]
        paper_adapter=object(),  # type: ignore[arg-type]
        web_adapter=object(),  # type: ignore[arg-type]
        model_gateway=object(),  # type: ignore[arg-type]
        vector_store_factory=lambda _task: object(),  # type: ignore[arg-type]
        sandbox_runner=object(),  # type: ignore[arg-type]
        report_fail_window=window,
    )
    register_context(task_id, ctx)


@pytest.mark.asyncio
async def test_failure_closes_both_tables_and_waits_without_a_snapshot(engine) -> None:
    task_id = "s7-failure"
    with Session(engine) as session:
        _seed_context(session, task_id)
        key = _operation_key(session, task_id)
        _reader(session, task_id, key)
        session.commit()
        with pytest.raises(RuntimeError):
            await ResearchReportOrchestrationService(
                session,
                builder_registry=_FailingRegistry(),
            ).generate_for_workflow(task_id)

    executor = ExecutionService(EventBus())
    await executor._stream_graph(
        task_id,
        _EmptyGraph([{"report_writer": {}}]),
        None,
        {"configurable": {"thread_id": task_id}},
    )

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
        event = _last_report_event(session, task_id)
        progress = ReportProgressService(session, now=lambda: NOW).get(task_id)
        dumped = "" if event is None else str(event.model_dump(mode="json"))

    assert len(snapshots) == 0
    assert reader is not None and research is not None
    assert reader.status == research.status == "needs_review"
    assert reader.completed_at is not None
    assert event is not None
    assert event.status.value == "waiting_user"
    assert event.input_summary
    assert event.next_action
    assert progress.percent < 100
    assert "top-secret" not in dumped
    assert "Users" not in dumped
    assert "operation_key" not in dumped


@pytest.mark.asyncio
async def test_empty_report_writer_update_does_not_publish_completed(engine) -> None:
    task_id = "s7-empty-update"
    key = f"{task_id}:workflow:v3:plan:1:empty"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(session, task_id, key)
        _reader(session, task_id, key)
        session.commit()

    executor = ExecutionService(EventBus())
    await executor._stream_graph(
        task_id,
        _EmptyGraph([{"report_writer": {"report_id": "fake-snapshot"}}]),
        None,
        {"configurable": {"thread_id": task_id}},
    )

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
        events = EventRepository(session).list_since(task_id, 0)
        task = session.get(TaskTable, task_id)

    completed = [
        event
        for event in events
        if event.node == "report_writer" and event.status is NodeStatus.COMPLETED
    ]
    assert snapshots == []
    assert completed == []
    assert reader is not None and reader.status == "running"
    assert research is not None and research.status == "running"
    assert task is not None
    assert task.status != TaskStatus.REPORT_DRAFT.value
    assert task.status != TaskStatus.FAILED.value


@pytest.mark.asyncio
async def test_second_failure_does_not_keep_old_resume_beside_completed(engine) -> None:
    task_id = "s7-second-failure"
    key = f"{task_id}:workflow:v3:plan:1:second"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(session, task_id, key)
        _reader(session, task_id, key)
        _interrupt(
            session,
            task_id,
            "s7-old-resume",
            status="resume_pending",
            created_at=NOW - timedelta(minutes=10),
            idempotency_key=f"{task_id}:old-resume",
        )
        _interrupt(
            session,
            task_id,
            "s7-new-wait",
            status="waiting_user",
            created_at=NOW - timedelta(minutes=1),
            idempotency_key=f"{task_id}:new-wait",
        )
        session.add(
            ExecutionBoundaryTable(
                interrupt_id="s7-new-wait",
                task_id=task_id,
                plan_version=1,
                input_fingerprint="sha256:" + "c" * 64,
                failure_code="EVIDENCE_INSUFFICIENT",
                failure_data={"issue_codes": ["EMPTY_SUPPORT_PACKET"]},
            )
        )
        session.commit()

    executor = ExecutionService(EventBus())
    await executor._stream_graph(
        task_id,
        _EmptyGraph([{"report_writer": {}}]),
        None,
        {"configurable": {"thread_id": task_id}},
    )
    await executor.reconcile_startup()

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
        events = EventRepository(session).list_since(task_id, 0)
        active = PendingInterruptRepository(session).get_active(task_id)
        old = session.get(PendingInterruptTable, "s7-old-resume")

    assert snapshots == []
    assert [
        event
        for event in events
        if event.node == "report_writer" and event.status is NodeStatus.COMPLETED
    ] == []
    assert reader is not None and research is not None
    assert reader.status == research.status == "needs_review"
    assert reader.completed_at is not None
    assert active is not None
    assert active.id == "s7-new-wait"
    assert active.status is InterruptStatus.WAITING_USER
    assert old is not None and old.status == "resolved"
    with Session(engine) as session:
        audits = _audits(session, task_id)
    assert any(row.evidence == "superseded_resume" for row in audits)
    waiting = [
        event
        for event in events
        if event.node == "report_writer" and event.status is NodeStatus.WAITING_USER
    ]
    assert waiting
    assert waiting[-1].input_summary
    assert waiting[-1].next_action


@pytest.mark.asyncio
async def test_before_operation_close_keeps_both_rows_running(engine) -> None:
    task_id = "s7-before-close"
    _register(task_id, "before_operation_close")
    try:
        with Session(engine) as session:
            _seed_context(session, task_id)
            key = _operation_key(session, task_id)
            _reader(session, task_id, key)
            session.commit()
            with pytest.raises(RecoveryWindowHalt) as caught:
                await ResearchReportOrchestrationService(
                    session,
                    builder_registry=_FailingRegistry(),
                ).generate_for_workflow(task_id)
            assert caught.value.window == "before_operation_close"
        with Session(engine) as session:
            reader, research, snapshots = _rows(session, task_id, key)
    finally:
        clear_context(task_id)

    assert snapshots == []
    assert reader is not None and reader.status == "running"
    assert reader.completed_at is None
    assert research is not None and research.status == "running"


@pytest.mark.asyncio
async def test_after_close_before_event_is_repaired_on_startup(engine) -> None:
    task_id = "s7-after-close"
    _register(task_id, "after_close_before_event")
    try:
        with Session(engine) as session:
            _seed_context(session, task_id)
            key = _operation_key(session, task_id)
            _reader(session, task_id, key)
            session.commit()
            with pytest.raises(RecoveryWindowHalt) as caught:
                await ResearchReportOrchestrationService(
                    session,
                    builder_registry=_FailingRegistry(),
                ).generate_for_workflow(task_id)
            assert caught.value.window == "after_close_before_event"
    finally:
        clear_context(task_id)

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
        assert _last_report_event(session, task_id) is None
    assert snapshots == []
    assert reader is not None and research is not None
    assert reader.status == research.status == "needs_review"

    executor = ExecutionService(EventBus())
    try:
        assert await executor.reconcile_startup() == []
        assert executor._background_tasks == {}
    finally:
        for job in list(executor._background_tasks.values()):
            job.cancel()
    with Session(engine) as session:
        event = _last_report_event(session, task_id)
        reader, research, snapshots = _rows(session, task_id, key)
        task = session.get(TaskTable, task_id)
        pending = PendingInterruptRepository(session).get_active(task_id)
    assert snapshots == []
    assert reader.status == research.status == "needs_review"
    assert event is not None and event.status.value == "waiting_user"
    assert event.input_summary
    assert event.next_action
    assert task is not None and task.status == TaskStatus.WAITING_USER_APPROVAL.value
    assert pending is None


@pytest.mark.asyncio
async def test_closed_report_is_not_rerun_on_startup(engine, monkeypatch) -> None:
    needs_review_task = "s7-closed-needs-review"
    failed_task = "s7-closed-failed"
    failed_key = f"{failed_task}:op"
    with Session(engine) as session:
        _seed_context(session, needs_review_task)
        needs_key = _operation_key(session, needs_review_task)
        _reader(session, needs_review_task, needs_key)
        _seed_task(session, failed_task)
        _research(
            session,
            failed_task,
            failed_key,
            status="failed",
            completed_at=NOW,
            error_summary="OPERATOR_REVIEW",
        )
        _reader(
            session,
            failed_task,
            failed_key,
            status="failed",
            completed_at=NOW,
        )
        session.commit()
        with pytest.raises(RuntimeError):
            await ResearchReportOrchestrationService(
                session,
                builder_registry=_FailingRegistry(),
            ).generate_for_workflow(needs_review_task)
    with Session(engine) as session:
        assert _last_report_event(session, needs_review_task) is None
        assert _last_report_event(session, failed_task) is None
        assert PendingInterruptRepository(session).get_active(needs_review_task) is None
        assert PendingInterruptRepository(session).get_active(failed_task) is None

    calls = {"generate": 0, "model": 0}

    async def _generate(self, task_id):
        del self, task_id
        calls["generate"] += 1
        raise AssertionError("generate_for_workflow")

    async def _model(*args, **kwargs):
        del args, kwargs
        calls["model"] += 1
        raise AssertionError("model call")

    monkeypatch.setattr(
        ResearchReportOrchestrationService,
        "generate_for_workflow",
        _generate,
    )
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        _model,
    )
    executor = ExecutionService(EventBus())
    try:
        assert await executor.reconcile_startup() == []
        assert executor._background_tasks == {}
        with pytest.raises(InvalidTransitionError):
            await executor.start(needs_review_task)
        with pytest.raises(InvalidTransitionError):
            await executor.start(failed_task)
    finally:
        for job in list(executor._background_tasks.values()):
            job.cancel()
        for job in list(executor._deferred_reconciliations.values()):
            job.cancel()

    with Session(engine) as session:
        needs_reader, needs_research, needs_snapshots = _rows(
            session, needs_review_task, needs_key
        )
        failed_reader = session.get(ReportGenerationOperationTable, failed_key)
        failed_research = session.get(ResearchGenerationOperationTable, failed_key)
        needs_task = session.get(TaskTable, needs_review_task)
        failed_row = session.get(TaskTable, failed_task)
        needs_event = _last_report_event(session, needs_review_task)
        failed_event = _last_report_event(session, failed_task)
    assert calls == {"generate": 0, "model": 0}
    assert needs_snapshots == []
    assert needs_reader is not None and needs_research is not None
    assert needs_reader.status == needs_research.status == "needs_review"
    assert failed_reader is not None and failed_research is not None
    assert failed_reader.status == failed_research.status == "failed"
    assert needs_task is not None
    assert needs_task.status == TaskStatus.WAITING_USER_APPROVAL.value
    assert failed_row is not None
    assert failed_row.status == TaskStatus.WAITING_USER_APPROVAL.value
    assert needs_event is not None and needs_event.status.value == "waiting_user"
    assert needs_event.input_summary and needs_event.next_action
    assert failed_event is not None and failed_event.status.value == "waiting_user"
    assert failed_event.input_summary and failed_event.next_action


@pytest.mark.asyncio
async def test_snapshot_close_halts_before_the_event_and_startup_publishes_it(
    engine, monkeypatch
) -> None:
    task_id = "s7-after-snapshot"
    _register(task_id, "after_snapshot_before_event")
    try:
        with Session(engine) as session:
            _seed_context(session, task_id)
            key = _operation_key(session, task_id)
            _reader(session, task_id, key, reader_contract_version="legacy")
            session.commit()
            with pytest.raises(RecoveryWindowHalt) as caught:
                await ResearchReportOrchestrationService(
                    session,
                    reader_pipeline_factory=_FlushSnapshotPipeline,
                ).generate_for_workflow(task_id)
            assert caught.value.window == "after_snapshot_before_event"
    finally:
        clear_context(task_id)

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
        assert _last_report_event(session, task_id) is None
        assert len(snapshots) == 1
        assert reader is not None and research is not None
        assert reader.status == research.status == "completed"
        assert reader.report_id == research.result_snapshot_id == snapshots[0].id
        assert reader.reader_contract_version == "legacy"
        assert reader.completed_at is not None

    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: False)
    await executor.reconcile_startup()
    with Session(engine) as session:
        event = _last_report_event(session, task_id)
        audits = _audits(session, task_id)
    assert event is not None and event.status is NodeStatus.COMPLETED
    assert event.output_summary
    assert audits == []


@pytest.mark.asyncio
async def test_before_success_close_rolls_the_snapshot_back(engine) -> None:
    task_id = "s7-before-success"
    _register(task_id, "before_operation_close")
    try:
        with Session(engine) as session:
            _seed_context(session, task_id)
            key = _operation_key(session, task_id)
            _reader(session, task_id, key)
            session.commit()
            with pytest.raises(RecoveryWindowHalt) as caught:
                await ResearchReportOrchestrationService(
                    session,
                    reader_pipeline_factory=_FlushSnapshotPipeline,
                ).generate_for_workflow(task_id)
            assert caught.value.window == "before_operation_close"
    finally:
        clear_context(task_id)

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
    assert snapshots == []
    assert reader is not None and reader.status == "running"
    assert research is not None and research.status == "running"


@pytest.mark.asyncio
async def test_approved_recovery_does_not_execute_on_startup(engine, monkeypatch) -> None:
    task_id = "s7-approved-not-executed"
    key = f"{task_id}:workflow:v3:plan:1:approved"
    with Session(engine) as session:
        _seed_task(session, task_id, status=TaskStatus.PLAN_APPROVED.value)
        _research(session, task_id, key)
        _reader(session, task_id, key)
        _interrupt(
            session,
            task_id,
            "s7-approved",
            status="resume_pending",
            created_at=NOW,
            idempotency_key=f"{task_id}:approved",
        )
        session.commit()

    calls = {"model": 0}

    async def _model(*args, **kwargs):
        del args, kwargs
        calls["model"] += 1
        raise AssertionError("model call")

    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        _model,
    )
    executor = ExecutionService(EventBus())
    assert await executor.reconcile_startup() == []
    with Session(engine) as session:
        pending = session.get(PendingInterruptTable, "s7-approved")
        reader = session.get(ReportGenerationOperationTable, key)
        research = session.get(ResearchGenerationOperationTable, key)
        task = session.get(TaskTable, task_id)
    assert calls["model"] == 0
    assert pending is not None and pending.status == "resume_pending"
    assert reader is not None and reader.status == "running"
    assert research is not None and research.status == "running"
    assert task is not None and task.status == TaskStatus.PLAN_APPROVED.value


@pytest.mark.asyncio
async def test_expired_lease_repairs_reader_and_live_lease_does_not(
    engine, monkeypatch
) -> None:
    expired_task = "s7-lease-expired"
    live_task = "s7-lease-live"
    expired_key = f"{expired_task}:op"
    live_key = f"{live_task}:op"
    with Session(engine) as session:
        _seed_task(session, expired_task)
        _seed_task(session, live_task)
        _research(
            session,
            expired_task,
            expired_key,
            status="needs_review",
            completed_at=NOW,
            error_summary="EVIDENCE_INSUFFICIENT",
        )
        _reader(session, expired_task, expired_key)
        _research(
            session,
            live_task,
            live_key,
            status="needs_review",
            completed_at=NOW,
            error_summary="EVIDENCE_INSUFFICIENT",
        )
        _reader(session, live_task, live_key)
        wall = datetime.now(timezone.utc)
        session.add(
            ExecutionLeaseTable(
                task_id=expired_task,
                owner_id="other-worker",
                acquired_at=wall - timedelta(minutes=30),
                heartbeat_at=wall - timedelta(minutes=30),
                expires_at=wall - timedelta(minutes=5),
            )
        )
        session.add(
            ExecutionLeaseTable(
                task_id=live_task,
                owner_id="other-worker",
                acquired_at=wall,
                heartbeat_at=wall,
                expires_at=wall + timedelta(hours=1),
            )
        )
        session.commit()

    calls = {"model": 0}

    async def _model(*args, **kwargs):
        del args, kwargs
        calls["model"] += 1
        raise AssertionError("model call")

    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.ModelGateway.complete",
        _model,
    )
    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: False)
    await executor.reconcile_startup()
    for job in list(executor._deferred_reconciliations.values()):
        job.cancel()
    with Session(engine) as session:
        expired_reader = session.get(ReportGenerationOperationTable, expired_key)
        live_reader = session.get(ReportGenerationOperationTable, live_key)
        audits = _audits(session)
    assert calls["model"] == 0
    assert expired_reader is not None and expired_reader.status == "needs_review"
    assert expired_reader.completed_at is not None
    assert live_reader is not None and live_reader.status == "running"
    assert any(
        row.task_id == expired_task and row.evidence == "research_terminal"
        for row in audits
    )
    assert all(row.task_id != live_task for row in audits)


@pytest.mark.asyncio
async def test_progress_get_does_not_repair_or_publish(client, engine) -> None:
    task_id = "s7-get-readonly"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(
            session,
            task_id,
            key,
            status="needs_review",
            completed_at=NOW,
        )
        _reader(session, task_id, key)
        session.commit()
        before_reader = session.get(ReportGenerationOperationTable, key).status
        before_events = len(EventRepository(session).list_since(task_id, 0))
        before_audits = len(_audits(session))

    response = await client.get(f"/api/tasks/{task_id}/report/progress")
    assert response.status_code == 200
    payload = response.json()
    assert payload["progress_percent"] < 100
    assert "operation_key" not in payload

    with Session(engine) as session:
        reader = session.get(ReportGenerationOperationTable, key)
        assert reader is not None and reader.status == before_reader == "running"
        assert len(EventRepository(session).list_since(task_id, 0)) == before_events
        assert (
            len(_audits(session))
            == before_audits
        )


def test_terminal_close_is_one_commit_and_refuses_a_false_completion(engine) -> None:
    close_report_operations = _close()
    task_id = "s7-one-commit"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(session, task_id, key)
        _reader(session, task_id, key, reader_contract_version=None)
        session.commit()
        seen: list[tuple[str | None, str | None, bool]] = []
        real_commit = session.commit

        def _spy() -> None:
            real_commit()
            with Session(engine) as other:
                reader = other.get(ReportGenerationOperationTable, key)
                research = other.get(ResearchGenerationOperationTable, key)
                snapshots = other.exec(
                    select(ReportSnapshotTable).where(
                        ReportSnapshotTable.task_id == task_id
                    )
                ).all()
                seen.append(
                    (
                        None if reader is None else reader.status,
                        None if research is None else research.status,
                        bool(snapshots),
                    )
                )

        session.commit = _spy  # type: ignore[method-assign]
        close_report_operations(
            session,
            operation_key=key,
            status="needs_review",
            error_summary="RuntimeError: failed at C:\\secret\\x api_key=top-secret",
        )
        assert seen == [("needs_review", "needs_review", False)]
        with pytest.raises(Exception):
            close_report_operations(
                session,
                operation_key=key,
                status="completed",
                snapshot_id="missing-snapshot",
            )

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
    assert snapshots == []
    assert reader is not None and research is not None
    assert reader.status == research.status == "needs_review"
    assert reader.reader_contract_version is None
    assert "top-secret" not in (research.error_summary or "")
    assert "secret" not in (research.error_summary or "")


def test_success_close_consumes_one_resume_and_keeps_the_old_snapshot(engine) -> None:
    close_report_operations = _close()
    task_id = "s7-consume-approval"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _snapshot(session, task_id, "s7-old", version=1)
        _snapshot(session, task_id, "s7-new", version=2)
        _research(session, task_id, key)
        _reader(session, task_id, key, reader_contract_version="legacy")
        _interrupt(
            session,
            task_id,
            "s7-resume-once",
            status="resume_pending",
            created_at=NOW,
            idempotency_key=f"{task_id}:once",
        )
        session.commit()
        close_report_operations(
            session,
            operation_key=key,
            status="completed",
            snapshot_id="s7-new",
            result_artifact_ids=["artifact-1"],
        )
        close_report_operations(
            session,
            operation_key=key,
            status="completed",
            snapshot_id="s7-new",
            result_artifact_ids=["artifact-1"],
        )
        with pytest.raises(Exception):
            close_report_operations(
                session,
                operation_key=key,
                status="needs_review",
                error_summary="later failure",
            )

    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
        pending = session.get(PendingInterruptTable, "s7-resume-once")
        old = session.get(ReportSnapshotTable, "s7-old")
        progress = ReportProgressService(session, now=lambda: NOW).get(task_id)
    assert len(snapshots) == 2
    assert old is not None and old.markdown == "# kept"
    assert reader is not None and research is not None
    assert reader.status == research.status == "completed"
    assert reader.report_id == research.result_snapshot_id == "s7-new"
    assert reader.reader_contract_version == "legacy"
    assert pending is not None and pending.status == "resolved"
    assert progress.percent == 100


def test_failure_close_does_not_resolve_resume_pending(engine) -> None:
    close_report_operations = _close()
    task_id = "s7-keep-resume"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(session, task_id, key)
        _reader(session, task_id, key)
        _interrupt(
            session,
            task_id,
            "s7-still-resume",
            status="resume_pending",
            created_at=NOW,
            idempotency_key=f"{task_id}:still",
        )
        session.commit()
        close_report_operations(
            session,
            operation_key=key,
            status="failed",
            failure=GenerationFailure(
                code="GENERATION_INTERNAL_ERROR",
                category="invariant",
                stage_name="report_writer",
                attempt=1,
                request_state="not_sent",
                retry_action="operator_review",
                issue_codes=["BUDGET_EXHAUSTED"],
            ),
        )
    with Session(engine) as session:
        reader = session.get(ReportGenerationOperationTable, key)
        research = session.get(ResearchGenerationOperationTable, key)
        pending = session.get(PendingInterruptTable, "s7-still-resume")
        progress = ReportProgressService(session, now=lambda: NOW).get(task_id)
    assert reader is not None and research is not None
    assert reader.status == research.status == "failed"
    assert reader.completed_at is not None
    assert research.result_snapshot_id is None
    assert pending is not None and pending.status == "resume_pending"
    assert progress.percent < 100
    assert progress.status != "completed"


def test_waiting_interrupt_refuses_completed_without_a_snapshot(engine) -> None:
    close_report_operations = _close()
    task_id = "s7-block-complete"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _snapshot(session, task_id, "s7-blocked-snap")
        _research(session, task_id, key)
        _reader(session, task_id, key)
        _interrupt(
            session,
            task_id,
            "s7-waiting",
            status="waiting_user",
            created_at=NOW,
            idempotency_key=f"{task_id}:waiting",
        )
        session.commit()
        with pytest.raises(Exception):
            close_report_operations(
                session,
                operation_key=key,
                status="completed",
                snapshot_id="s7-blocked-snap",
            )
    with Session(engine) as session:
        reader, research, snapshots = _rows(session, task_id, key)
    assert len(snapshots) == 1
    assert reader is not None and reader.status == "running"
    assert research is not None and research.status == "running"


def test_concurrent_closes_leave_matching_statuses(engine) -> None:
    close_report_operations = _close()
    task_id = "s7-race"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _snapshot(session, task_id, "s7-race-snap")
        _research(session, task_id, key)
        _reader(session, task_id, key)
        session.commit()

    errors: list[BaseException] = []

    def _worker(status: str, snapshot_id: str | None) -> None:
        try:
            with Session(engine) as session:
                close_report_operations(
                    session,
                    operation_key=key,
                    status=status,  # type: ignore[arg-type]
                    snapshot_id=snapshot_id,
                    error_summary="race",
                )
        except Exception as exc:
            errors.append(exc)

    import threading

    threads = [
        threading.Thread(target=_worker, args=("completed", "s7-race-snap")),
        threading.Thread(target=_worker, args=("needs_review", None)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
    with Session(engine) as session:
        reader = session.get(ReportGenerationOperationTable, key)
        research = session.get(ResearchGenerationOperationTable, key)
    assert reader is not None and research is not None
    assert reader.status == research.status
    assert reader.status in {"completed", "needs_review"}
    assert all(
        exc.__class__.__name__ == "OperationCloseRejected" for exc in errors
    )


def test_reconciliation_is_idempotent_and_missing_snapshot_is_not_complete(engine) -> None:
    from mo_api.services.report_v3_orchestration import (
        reconcile_report_operation_projections,
    )

    task_id = "s7-reconcile-twice"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _snapshot(session, task_id, "s7-unreferenced")
        _research(
            session,
            task_id,
            key,
            status="completed",
            snapshot_id="missing-snap",
            completed_at=NOW,
        )
        _reader(session, task_id, key)
        session.commit()
        assert reconcile_report_operation_projections(session, task_id=task_id) is True
        session.commit()
        assert reconcile_report_operation_projections(session, task_id=task_id) is False
        session.commit()
        reader = session.get(ReportGenerationOperationTable, key)
        research = session.get(ResearchGenerationOperationTable, key)
        audits = _audits(session, task_id)
        progress = ReportProgressService(session, now=lambda: NOW).get(task_id)
        kept = session.get(ReportSnapshotTable, "s7-unreferenced")
    assert reader is not None and reader.status == "needs_review"
    assert research is not None and research.status == "needs_review"
    assert [row.evidence for row in audits] == ["snapshot_missing"]
    assert progress.percent < 100
    assert progress.status != "completed"
    assert kept is not None and kept.markdown == "# kept"


@pytest.mark.asyncio
async def test_missing_snapshot_is_parked_on_startup(engine) -> None:
    task_id = "s7-missing-snapshot-parked"
    key = f"{task_id}:workflow:v3:plan:1:missing"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(
            session,
            task_id,
            key,
            status="completed",
            snapshot_id="missing-snap",
            completed_at=NOW,
        )
        _reader(session, task_id, key)
        session.commit()

    executor = ExecutionService(EventBus())
    scheduled = await executor.reconcile_startup()
    assert task_id not in scheduled
    with Session(engine) as session:
        reader = session.get(ReportGenerationOperationTable, key)
        research = session.get(ResearchGenerationOperationTable, key)
        task = session.get(TaskTable, task_id)
    assert reader is not None and reader.status == "needs_review"
    assert research is not None and research.status == "needs_review"
    assert task is not None and task.status == TaskStatus.WAITING_USER_APPROVAL.value


@pytest.mark.asyncio
async def test_completed_missing_snapshot_does_not_build(engine) -> None:
    from mo_api.storage.report_v3_repository import GenerationOperationAmbiguous

    task_id = "s7-missing-snapshot-build"
    registry = _CountingRegistry()
    with Session(engine) as session:
        _seed_context(session, task_id)
        context = ReportContextService(session).build(task_id)
        key = ResearchReportOrchestrationService.operation_key(task_id, context)
        _research(
            session,
            task_id,
            key,
            status="completed",
            snapshot_id="missing-snap",
            completed_at=NOW,
        )
        research = session.get(ResearchGenerationOperationTable, key)
        assert research is not None
        research.input_fingerprint = context.source_fingerprint()
        session.add(research)
        session.commit()
        with pytest.raises(GenerationOperationAmbiguous) as caught:
            await ResearchReportOrchestrationService(
                session,
                builder_registry=registry,
            ).generate_for_workflow(task_id)
    assert caught.value.args[0] == key
    assert registry.calls == 0


def test_recovery_actions_stay_distinct(engine) -> None:
    task_id = "s7-actions"
    cases = [
        (
            "empty",
            "EVIDENCE_INSUFFICIENT",
            {"issue_codes": ["EMPTY_SUPPORT_PACKET"]},
            ["request_replan", "reject"],
            False,
        ),
        (
            "evidence",
            "EVIDENCE_INSUFFICIENT",
            {"issue_codes": ["REQUIREMENT_UNSATISFIED"]},
            ["choose_bounded_report", "request_replan", "reject"],
            False,
        ),
        (
            "format",
            "MODEL_OUTPUT_CONTRACT_INVALID",
            {"issue_codes": ["SCHEMA_INVALID"]},
            ["approve_retry", "reject"],
            False,
        ),
        (
            "unknown",
            "MODEL_OUTCOME_UNKNOWN",
            {"request_state": "unknown"},
            [
                "approve_retry",
                "choose_bounded_report",
                "request_replan",
                "reject",
            ],
            True,
        ),
        (
            "budget",
            "GENERATION_INTERNAL_ERROR",
            {"issue_codes": ["BUDGET_EXHAUSTED"], "request_state": "unknown"},
            ["approve_retry", "request_replan", "reject"],
            True,
        ),
    ]
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(session, task_id, f"{task_id}:op")
        for name, code, data, _actions, _ack in cases:
            session.add(
                PendingInterruptTable(
                    id=f"int-{name}",
                    task_id=task_id,
                    node="report_writer",
                    kind="report_recovery",
                    status="resolved" if name != "empty" else "waiting_user",
                    reason="safe",
                    required_action="safe",
                    risk="medium",
                    idempotency_key=f"{task_id}:{name}",
                    created_at=NOW,
                    resolved_at=None if name == "empty" else NOW,
                )
            )
        session.commit()

    for name, code, data, actions, ack in cases:
        with Session(engine) as session:
            row = session.get(PendingInterruptTable, f"int-{name}")
            assert row is not None
            row.status = "waiting_user"
            row.resolved_at = None
            for other_name, *_rest in cases:
                if other_name == name:
                    continue
                other = session.get(PendingInterruptTable, f"int-{other_name}")
                assert other is not None
                other.status = "resolved"
                other.resolved_at = NOW
            boundary = session.get(ExecutionBoundaryTable, f"int-{name}")
            if boundary is None:
                session.add(
                    ExecutionBoundaryTable(
                        interrupt_id=f"int-{name}",
                        task_id=task_id,
                        plan_version=1,
                        input_fingerprint="sha256:" + "d" * 64,
                        failure_code=code,
                        failure_data=data,
                    )
                )
            else:
                boundary.failure_code = code
                boundary.failure_data = data
            session.commit()
            progress = ReportProgressService(session, now=lambda: NOW).get(task_id)
        assert progress.recovery is not None
        assert progress.recovery.allowed_actions == actions
        assert progress.recovery.requires_unknown_charge_ack is ack
        from mo_api.services.decision_token import verify

        assert progress.recovery.available_actions
        assert [item.action for item in progress.recovery.available_actions] == actions
        for item in progress.recovery.available_actions:
            claims = verify(item.decision_token)
            assert claims.task_id == task_id
            assert claims.interrupt_id == f"int-{name}"
            assert claims.action == item.action
            assert claims.plan_version == 1


def test_running_projection_without_evidence_is_left_alone(engine) -> None:
    from mo_api.services.report_v3_orchestration import (
        reconcile_report_operation_projections,
    )

    task_id = "s7-no-evidence"
    key = f"{task_id}:op"
    with Session(engine) as session:
        _seed_task(session, task_id)
        _research(session, task_id, key)
        _reader(session, task_id, key)
        session.commit()
        assert reconcile_report_operation_projections(session, task_id=task_id) is False
        session.commit()
        reader = session.get(ReportGenerationOperationTable, key)
        research = session.get(ResearchGenerationOperationTable, key)
        audits = _audits(session)
    assert reader is not None and reader.status == "running"
    assert research is not None and research.status == "running"
    assert audits == []


@pytest.mark.asyncio
async def test_unavailable_pipeline_inserts_reader_without_stamping_current_mode(
    engine, monkeypatch
) -> None:
    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", "v2")
    task_id = "s7-insert-reader"
    with Session(engine) as session:
        _seed_context(session, task_id)
        key = _operation_key(session, task_id)

        def _unavailable(inner_session, **kwargs):
            del inner_session, kwargs
            raise ReaderReportPipelineUnavailable("missing configured route")

        with pytest.raises(ReaderReportPipelineUnavailable):
            await ResearchReportOrchestrationService(
                session,
                reader_pipeline_factory=_unavailable,
            ).generate_for_workflow(task_id)
    with Session(engine) as session:
        reader = session.get(ReportGenerationOperationTable, key)
    assert reader is not None
    assert reader.status == "needs_review"
    assert reader.reader_contract_version is None


class _CrashedReportWriterGraph:
    """report_writer raised after its own close failed (e.g. "database is locked")."""

    async def aget_state(self, config):
        del config
        return SimpleNamespace(values={"task_id": "x"}, next=("report_writer",), tasks=())

    async def astream(self, input_state, config, stream_mode="updates"):
        del input_state, config, stream_mode
        import sqlite3

        raise sqlite3.OperationalError("database is locked")
        yield {}  # pragma: no cover


@pytest.mark.asyncio
async def test_crashed_report_writer_with_a_running_operation_fails_the_task(engine) -> None:
    from mo_api.storage.repositories import TaskRepository

    task_id = "s7-orphaned-running"
    with Session(engine) as session:
        _seed_context(session, task_id)
        key = _operation_key(session, task_id)
        _research(session, task_id, key)
        _reader(session, task_id, key)
        session.commit()

    executor = ExecutionService(EventBus())
    await executor._stream_graph(
        task_id,
        _CrashedReportWriterGraph(),
        None,
        {"configurable": {"thread_id": task_id}},
    )

    with Session(engine) as session:
        reader, research, _snapshots = _rows(session, task_id, key)
        task = TaskRepository(session).get(task_id)
    assert reader is not None and research is not None
    assert reader.status == research.status == "needs_review"
    assert task is not None and task.status is TaskStatus.FAILED
