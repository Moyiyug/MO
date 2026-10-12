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


@pytest.mark.asyncio
async def test_approved_recovery_reenters_report_from_legacy_terminal_checkpoint(
    engine, monkeypatch, execute_graph, failing_generate
) -> None:
    task_id = "report-terminal-recovery"
    _patch_engines(monkeypatch, engine)
    _seed(engine, task_id)
    service = ExecutionService(EventBus())
    await service.start(task_id)
    await service._background_tasks[task_id]
    active = _active(engine, task_id)
    assert active is not None
    config = service._graph_config(task_id)
    # Historical report retries incorrectly consumed the interrupt and reached END.
    await execute_graph.aupdate_state(config, {}, as_node="report_writer")
    assert (await execute_graph.aget_state(config)).next == ()
    decision = _approve(engine, task_id, active.id)
    context = decision.execution_context
    await service.start(task_id, ExecuteStartRequest(
        idempotency_key="execute-terminal-recovery",
        interrupt_id=context.interrupt_id,
        expected_plan_version=context.expected_plan_version,
        expected_input_fingerprint=context.expected_input_fingerprint,
    ))
    await service._background_tasks[task_id]
    assert failing_generate["n"] == 2
    assert _status(engine, task_id) is TaskStatus.WAITING_USER_APPROVAL
    assert (await execute_graph.aget_state(config)).next == ("report_writer",)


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


_SECRET = "sk-live-secret-value"
_PROVIDER_TEXT = "provider said the hidden body"
_SECRET_PATH = "C:\\Users\\Admin\\secret.py"


class _EventBus:
    def __init__(self) -> None:
        self.events: list[object] = []

    async def publish(self, event):
        self.events.append(event)
        return event


def _section_key_from_messages(messages: list[dict]) -> str:
    from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS

    user_content = messages[-1]["content"]
    try:
        payload_text = user_content.split("<untrusted_source_data>\n", 1)[1].split(
            "\n</untrusted_source_data>", 1
        )[0]
        payload = __import__("json").loads(payload_text)
        return str(payload["section_evidence_packet"]["section_key"])
    except (IndexError, KeyError, TypeError, ValueError):
        blob = user_content
        for key in CANONICAL_SECTION_KEYS:
            if f'"{key}"' in blob:
                return key
        return ""


def _scripted_gateway(monkeypatch, mode: str):
    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.models.model import ModelCapability, ModelProfile
    from mo_api.tests.unit.test_reader_report_llm import _draft

    profile = ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
    )

    class _Store:
        def resolve_api_key(self, profile) -> str:
            return "test-key"

        def resolve_base_url(self, profile):
            return None

        def profile_for_role(self, role):
            return profile

        def by_id(self, profile_id: str):
            return profile

    drafts = {
        key: _draft(key).model_dump_json()
        for key in (
            "conclusion",
            "problem_framing",
            "research_landscape",
        )
    }
    leak = f"{_SECRET} {_PROVIDER_TEXT} {_SECRET_PATH}"

    async def respond(**kwargs):
        messages = kwargs["messages"]
        section_key = _section_key_from_messages(messages)
        if section_key == "method_comparison" and mode == "timeout":
            raise TimeoutError(leak)
        if section_key == "method_comparison":
            if mode == "empty":
                content = ""
            elif mode == "schema":
                content = "{}"
            else:
                content = '{"title":"a","title":' + __import__("json").dumps(leak) + "}"
        else:
            content = drafts.get(section_key) or drafts["conclusion"]
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        usage = type(
            "U",
            (),
            {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        )()
        return type("R", (), {"choices": [choice], "usage": usage})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(respond)})(),
    )
    gateway = ModelGateway(_Store())
    gateway.max_retries = 0
    return gateway


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["duplicate", "schema", "empty", "timeout"])
async def test_section_failure_survives_to_the_recovery_boundary(
    engine, monkeypatch, mode: str
) -> None:
    """Duplicate keys, schema, empty body, and timeout stay classified."""
    from langgraph.errors import GraphInterrupt

    from mo_api.services.reader_report_llm import ReaderReportOutlinePlanner
    from mo_api.services.report_progress import ReportProgressService
    from mo_api.storage.tables import (
        ReportCallReservationTable,
        ReportGenerationStageTable,
        ResearchGenerationOperationTable,
    )
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _outline,
        _seed_approved_context,
    )
    from mo_api.workflows.nodes import report_writer as report_writer_module

    task_id = f"diag-{mode}"
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    gateway = _scripted_gateway(monkeypatch, mode)
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    async def plan(self, context, artifact_summaries, **kwargs):
        usable = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending" and claim.get("evidence_ids") and claim.get("id")
        ]
        language = getattr(getattr(context, "task", None), "output_language", "en")
        language = getattr(language, "value", language) or "en"
        return _outline(str(language), required_claim_ids=usable[:1])

    monkeypatch.setattr(ReaderReportOutlinePlanner, "plan", plan)
    bus = _EventBus()

    class _Ctx:
        allow_legacy_reader_fallback = False
        report_fail_window = None

        def __init__(self) -> None:
            self.task_id = task_id
            self.event_bus = bus

    monkeypatch.setattr(report_writer_module, "get_context", lambda _task_id: _Ctx())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
    from mo_api.services.report_budget import activate_grant, persist_grant

    diag_grant = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-diag",
        interrupt_id=None,
        source_request_id=f"{task_id}:diag",
        mode="initial",
        max_logical_calls=128,
        max_transport_attempts=1024,
        max_wall_seconds=3600,
        acknowledge_unknown=False,
    )
    activate_grant(engine, diag_grant, datetime.now(timezone.utc))
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint="manifest-diag",
            idempotency_key=f"{task_id}:initial:1",
            approved_budget_id=diag_grant,
        )
    try:
        await report_writer_module.report_writer({"task_id": task_id})
    except GraphInterrupt:
        pass
    except RuntimeError as exc:
        if "runnable context" not in str(exc):
            raise

    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        assert boundary is not None
        reservations = session.exec(select(ReportCallReservationTable)).all()
        stage = session.exec(
            select(ReportGenerationStageTable).where(
                ReportGenerationStageTable.task_id == task_id,
                ReportGenerationStageTable.stage_name == "section_write",
                ReportGenerationStageTable.section_key == "method_comparison",
            )
        ).first()
        progress = ReportProgressService(session).get(task_id)
        operation_summaries = [
            row.error_summary
            for row in session.exec(
                select(ResearchGenerationOperationTable).where(
                    ResearchGenerationOperationTable.task_id == task_id
                )
            ).all()
        ]
    method_rows = [
        row
        for row in reservations
        if ":method_comparison:" in row.stage_key
        and not str(row.stage_key).startswith("logical:")
    ]
    assert method_rows
    reservation = method_rows[-1]
    if mode == "timeout":
        assert boundary.failure_code == "MODEL_OUTCOME_UNKNOWN"
        assert reservation.state == "unknown"
        assert reservation.state != "not_sent"
    else:
        assert boundary.failure_code == "MODEL_OUTPUT_CONTRACT_INVALID"
        assert boundary.failure_code != "GENERATION_INTERNAL_ERROR"
        assert reservation.state == "response_recorded"
        assert reservation.state != "unknown"
    assert stage is not None
    assert stage.status == "needs_review"
    recorded = {
        "boundary": boundary.failure_data,
        "stage": stage.failure_data,
        "summary": stage.error_summary,
        "progress": progress.model_dump(mode="json"),
        "events": [
            item.model_dump(mode="json") if hasattr(item, "model_dump") else str(item)
            for item in bus.events
        ],
        "operation_summaries": operation_summaries,
    }
    blob = __import__("json").dumps(recorded, default=str)
    assert _SECRET not in blob
    assert _PROVIDER_TEXT not in blob
    assert "Users\\Admin" not in blob
    assert "Users/Admin" not in blob
    assert boundary.failure_data["section_key"] == "method_comparison"
    assert boundary.failure_data["stage_id"] == stage.id
    assert stage.failure_data["code"] == boundary.failure_data["code"]
    assert stage.failure_data["request_state"] == boundary.failure_data["request_state"]
    if mode == "duplicate":
        assert boundary.failure_data["request_state"] == "response_recorded"
        assert boundary.failure_data["code"] == "MODEL_OUTPUT_CONTRACT_INVALID"
        assert "DUPLICATE_JSON_KEY" in boundary.failure_data["issue_codes"]
        assert reservation.state == "response_recorded"
    elif mode == "schema":
        assert "SCHEMA_INVALID" in boundary.failure_data["issue_codes"]
        assert boundary.failure_data["request_state"] == "response_recorded"
    elif mode == "empty":
        assert boundary.failure_data["request_state"] == "response_recorded"
        assert boundary.failure_data["response_arrived"] is True
    else:
        assert boundary.failure_data["request_state"] == "unknown"
        assert boundary.failure_data["response_arrived"] is False
    assert progress.recovery is not None
    assert progress.recovery.failure_code == boundary.failure_code
    if mode == "timeout":
        assert progress.next_action == "确认费用后批准；批准不会开始执行"
    else:
        assert progress.next_action != "确认费用后批准；批准不会开始执行"


def test_pre_send_boundary_does_not_ask_for_an_unknown_charge(engine, monkeypatch) -> None:
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.services.report_generation_failure import unknown_charge_pending
    from mo_api.workflows.nodes import report_writer as report_writer_module

    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    task_id = "pre-send-boundary"
    _seed(engine, task_id)
    with Session(engine) as session:
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)
    opened = report_writer_module._open_report_recovery(
        task_id,
        ReaderReportPipelineError(
            "V2 packet is missing",
            failure_code="V2_PACKET_MISSING",
        ),
    )
    assert opened is not None
    with Session(engine) as session:
        boundary = session.get(ExecutionBoundaryTable, opened[0])
    assert boundary is not None
    assert boundary.failure_code == "V2_PACKET_MISSING"
    assert boundary.failure_code != "UNKNOWN_LEGACY"
    assert boundary.failure_data["request_state"] == "not_sent"
    assert boundary.failure_data["retry_action"] != "approved_retry"
    assert unknown_charge_pending(
        failure_code=boundary.failure_code,
        failure_data=boundary.failure_data,
    ) is False


@pytest.mark.asyncio
async def test_rate_limit_reservation_matches_the_recorded_response(engine, monkeypatch) -> None:
    from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelCallFailureKind
    from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
    from mo_api.storage.tables import ReportCallReservationTable
    from mo_api.tests.unit.test_reader_report_pipeline import FakeStages, _pipeline, _seed_approved_context

    class _RateLimitStages(FakeStages):
        async def plan_outline(self, context, artifact_summaries, **kwargs):
            self._called("outline")
            raise ModelCallError(
                kind=ModelCallFailureKind.RATE_LIMIT,
                code="MODEL_UPSTREAM_UNAVAILABLE",
            )

    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    stages = _RateLimitStages()
    with Session(engine) as session:
        _seed_approved_context(session, task_id="rate-limit-task")
        pipeline = _pipeline(session, stages, task_id="rate-limit-task", operation_key="rate-limit-task:reader")
        with pytest.raises(ReaderReportPipelineError) as caught:
            await pipeline.generate("rate-limit-task")
        failure = caught.value.failure
        assert failure is not None
        assert failure.request_state == "response_recorded"
        assert failure.code != "MODEL_OUTCOME_UNKNOWN"
        rows = session.exec(select(ReportCallReservationTable)).all()
    assert rows
    assert {row.state for row in rows} == {"response_recorded"}
    with Session(engine) as session:
        again = _pipeline(
            session,
            _RateLimitStages(),
            task_id="rate-limit-task",
            operation_key="rate-limit-task:reader",
        )
        with pytest.raises(ReaderReportPipelineError) as second:
            await again.generate("rate-limit-task")
        assert second.value.failure_code != "MODEL_OUTPUT_CONTRACT_INVALID"
        rows = session.exec(select(ReportCallReservationTable)).all()
    assert {row.state for row in rows} == {"response_recorded"}


def test_paid_recovery_actions_require_an_unknown_charge_ack(engine) -> None:
    _seed(engine, "ack-boundary")
    _seed(engine, "ack-recorded")
    with Session(engine) as session:
        TaskRepository(session).update_status("ack-boundary", TaskStatus.EXECUTING)
        service = ReportRecoveryService(session)
        unknown_id = service.open_wait(
            "ack-boundary",
            plan_version=1,
            manifest_fingerprint="sha256:" + "a" * 64,
            failure_code="MODEL_OUTCOME_UNKNOWN",
            failure_data={"request_state": "unknown", "code": "MODEL_OUTCOME_UNKNOWN"},
        )
        for action in ("approve_retry", "choose_bounded_report"):
            with pytest.raises(Exception) as caught:
                service.decide(
                    "ack-boundary",
                    ReportRecoveryRequest(
                        interrupt_id=unknown_id,
                        idempotency_key=f"ack-missing-{action}",
                        expected_plan_version=1,
                        expected_manifest_fingerprint="sha256:" + "a" * 64,
                        action=action,  # type: ignore[arg-type]
                        approved_budget=_budget(),
                        acknowledge_possible_duplicate_charge=False,
                    ),
                )
            assert caught.value.code == "RECOVERY_ACK_REQUIRED"
        TaskRepository(session).update_status("ack-recorded", TaskStatus.EXECUTING)
        recorded_id = service.open_wait(
            "ack-recorded",
            plan_version=1,
            manifest_fingerprint="sha256:" + "b" * 64,
            failure_code="MODEL_OUTPUT_CONTRACT_INVALID",
            failure_data={
                "request_state": "response_recorded",
                "code": "MODEL_OUTPUT_CONTRACT_INVALID",
            },
        )
        decision = service.decide(
            "ack-recorded",
            ReportRecoveryRequest(
                interrupt_id=recorded_id,
                idempotency_key="ack-recorded-bounded",
                expected_plan_version=1,
                expected_manifest_fingerprint="sha256:" + "b" * 64,
                action="choose_bounded_report",
                approved_budget=_budget(),
                acknowledge_possible_duplicate_charge=False,
            ),
        )
    assert decision.status == "resume_pending"


def test_replaced_failure_rejects_the_previous_manifest(engine) -> None:
    from mo_api.services.report_generation_failure import (
        failure_data_payload,
        failure_for_output,
        recovery_manifest_fingerprint,
    )

    task_id = "replace-manifest"
    _seed(engine, task_id)
    first_failure = failure_for_output(
        stage_name="section_write",
        section_key="method_comparison",
        issue_codes=("DUPLICATE_JSON_KEY",),
    )
    second_failure = failure_for_output(
        stage_name="section_write",
        section_key="method_comparison",
        issue_codes=("SCHEMA_INVALID",),
    )
    first_manifest = recovery_manifest_fingerprint(
        task_id=task_id,
        plan_version=1,
        stage_name=first_failure.stage_name,
        section_key=first_failure.section_key,
        input_fingerprint="sha256:" + "1" * 64,
        issue_fingerprint=first_failure.issue_fingerprint,
        strategy=first_failure.retry_action,
        request_state=first_failure.request_state,
    )
    second_manifest = recovery_manifest_fingerprint(
        task_id=task_id,
        plan_version=1,
        stage_name=second_failure.stage_name,
        section_key=second_failure.section_key,
        input_fingerprint="sha256:" + "2" * 64,
        issue_fingerprint=second_failure.issue_fingerprint,
        strategy=second_failure.retry_action,
        request_state=second_failure.request_state,
    )
    assert first_manifest != second_manifest
    with Session(engine) as session:
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)
        service = ReportRecoveryService(session)
        first_id = service.open_wait(
            task_id,
            plan_version=1,
            manifest_fingerprint=first_manifest,
            failure_code="MODEL_OUTPUT_CONTRACT_INVALID",
            failure_data=failure_data_payload(first_failure, stage_id="stage-a"),
            stage_id="stage-a",
        )
        PendingInterruptRepository(session).mark_resume_pending(first_id)
        TaskRepository(session).update_status(task_id, TaskStatus.EXECUTING)
        second_id = service.open_or_replace_wait(
            task_id,
            plan_version=1,
            manifest_fingerprint=second_manifest,
            failure_code="MODEL_OUTPUT_CONTRACT_INVALID",
            failure_data=failure_data_payload(second_failure, stage_id="stage-b"),
            stage_id="stage-b",
        )
        assert second_id != first_id
        with pytest.raises(Exception) as stale:
            service.decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id=second_id,
                    idempotency_key="replace-old-manifest",
                    expected_plan_version=1,
                    expected_manifest_fingerprint=first_manifest,
                    action="approve_retry",
                    approved_budget=_budget(),
                ),
            )
        assert stale.value.code == "RECOVERY_CONFLICT"
        with pytest.raises(Exception) as consumed:
            service.decide(
                task_id,
                ReportRecoveryRequest(
                    interrupt_id=first_id,
                    idempotency_key="replace-old-interrupt",
                    expected_plan_version=1,
                    expected_manifest_fingerprint=first_manifest,
                    action="approve_retry",
                    approved_budget=_budget(),
                ),
            )
        assert consumed.value.code == "RECOVERY_CONFLICT"


@pytest.mark.asyncio
async def test_repeated_recovery_reuses_chapters_without_minting_a_grant(
    engine, monkeypatch
) -> None:
    """Same research input reuses finished chapters and does not mint a cache-hit grant."""
    from mo_api.config import get_settings

    # Legacy writer contract: one bindings call per section (write_first has its own tests).
    monkeypatch.setattr(get_settings(), "report_section_write_contract", "bindings")
    from langgraph.errors import GraphInterrupt

    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.models.model import ModelCapability, ModelProfile
    from mo_api.services.reader_report_llm import ReaderReportOutlinePlanner
    from mo_api.services.report_budget import count_charged_transports, persist_grant, activate_grant
    from mo_api.storage.tables import (
        ReportBudgetGrantTable,
        ReportCallReservationTable,
        ReportTransportLedgerTable,
        ResearchArtifactTable,
    )
    from mo_api.tests.unit.test_reader_report_llm import _draft
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _outline,
        _seed_approved_context,
    )
    from mo_api.workflows.nodes import report_writer as report_writer_module

    task_id = "reuse-s6"
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    profile = ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
        default_temperature=0.0,
    )

    class _Store:
        def resolve_api_key(self, profile) -> str:
            return "test-key"

        def resolve_base_url(self, profile):
            return None

        def profile_for_role(self, role):
            return profile

        def by_id(self, profile_id: str):
            return profile

    calls = {"outline": 0, "conclusion": 0, "problem_framing": 0, "research_landscape": 0, "method_comparison": 0}
    phase = {"second": False, "checked": False, "old_grant": ""}

    async def respond(**kwargs):
        section_key = _section_key_from_messages(kwargs["messages"])
        if phase["second"] and not phase["checked"]:
            phase["checked"] = True
            with Session(engine) as session:
                unknown_rows = session.exec(
                    select(ReportCallReservationTable).where(
                        ReportCallReservationTable.state == "unknown"
                    )
                ).all()
                unknown_ledger = session.exec(
                    select(ReportTransportLedgerTable).where(
                        ReportTransportLedgerTable.request_state == "unknown"
                    )
                ).all()
            assert unknown_rows
            assert {row.grant_id for row in unknown_rows} == {phase["old_grant"]}
            if unknown_ledger:
                assert {row.grant_id for row in unknown_ledger} == {phase["old_grant"]}
        calls[section_key] = calls.get(section_key, 0) + 1
        if section_key == "method_comparison":
            raise TimeoutError("response never arrived")
        content = _draft(section_key).model_dump_json() if section_key in {
            "conclusion", "problem_framing", "research_landscape"
        } else _draft("conclusion").model_dump_json()
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        usage = type("U", (), {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})()
        return type("R", (), {"choices": [choice], "usage": usage})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(respond)})(),
    )
    gateway = ModelGateway(_Store())
    gateway.max_retries = 0
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    async def plan(self, context, artifact_summaries, **kwargs):
        calls["outline"] += 1
        usable = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending" and claim.get("evidence_ids") and claim.get("id")
        ]
        language = getattr(getattr(context, "task", None), "output_language", "en")
        language = getattr(language, "value", language) or "en"
        return _outline(str(language), required_claim_ids=usable[:1])

    monkeypatch.setattr(ReaderReportOutlinePlanner, "plan", plan)
    bus = _EventBus()

    class _Ctx:
        allow_legacy_reader_fallback = False
        report_fail_window = None

        def __init__(self) -> None:
            self.task_id = task_id
            self.event_bus = bus

    monkeypatch.setattr(report_writer_module, "get_context", lambda _task_id: _Ctx())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
    old_grant = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-reuse",
        interrupt_id=None,
        source_request_id=f"{task_id}:initial",
        mode="initial",
        max_logical_calls=128,
        max_transport_attempts=1024,
        max_wall_seconds=3600,
        acknowledge_unknown=False,
    )
    activate_grant(engine, old_grant, datetime.now(timezone.utc))
    phase["old_grant"] = old_grant
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint="manifest-reuse",
            idempotency_key=f"{task_id}:initial:1",
            approved_budget_id=old_grant,
        )

    async def run_writer() -> None:
        try:
            await report_writer_module.report_writer({"task_id": task_id})
        except GraphInterrupt:
            return
        except ReaderReportPipelineError:
            return
        except RuntimeError as exc:
            if "runnable context" not in str(exc):
                raise

    await run_writer()
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        assert boundary is not None
        decision = ReportRecoveryService(session).decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=pending.id,
                idempotency_key="approve-s6-retry",
                expected_plan_version=boundary.plan_version,
                expected_manifest_fingerprint=boundary.input_fingerprint,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=32,
                    max_transport_attempts=64,
                    max_wall_seconds=3600,
                ),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        recovery_grant = session.get(ReportBudgetGrantTable, decision.grant_id)
        assert recovery_grant is not None
        assert recovery_grant.activated_at is None
        interrupt_id = pending.id
        plan_version = boundary.plan_version
        manifest_fingerprint = boundary.input_fingerprint
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_report_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: None)
    await executor.start(
        task_id,
        ExecuteStartRequest(
            idempotency_key="execute-s6-retry",
            interrupt_id=interrupt_id,
            expected_plan_version=plan_version,
            expected_input_fingerprint=manifest_fingerprint,
        ),
    )
    with Session(engine) as session:
        activated = session.get(ReportBudgetGrantTable, decision.grant_id)
        assert activated is not None
        assert activated.activated_at is not None
    old_transports = count_charged_transports(engine, old_grant)
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "UPDATE report_call_reservations SET grant_id = NULL WHERE state = 'unknown'"
        )
        connection.exec_driver_sql(
            "UPDATE report_transport_ledger SET grant_id = NULL WHERE request_state = 'unknown'"
        )
    with Session(engine) as session:
        artifact_count = len(session.exec(select(ResearchArtifactTable)).all())
        grant_count = len(session.exec(select(ReportBudgetGrantTable)).all())
    before_calls = dict(calls)
    new_transports = count_charged_transports(engine, decision.grant_id)
    phase["second"] = True
    await run_writer()
    assert phase["checked"] is True
    assert calls["outline"] == before_calls["outline"]
    assert calls["conclusion"] == before_calls["conclusion"]
    assert calls["problem_framing"] == before_calls["problem_framing"]
    assert calls["research_landscape"] == before_calls["research_landscape"]
    assert calls["method_comparison"] == before_calls["method_comparison"] + 1
    assert count_charged_transports(engine, old_grant) == old_transports
    assert count_charged_transports(engine, decision.grant_id) == (
        new_transports + (calls["method_comparison"] - before_calls["method_comparison"])
    )
    with Session(engine) as session:
        assert len(session.exec(select(ResearchArtifactTable)).all()) == artifact_count
        assert len(session.exec(select(ReportBudgetGrantTable)).all()) == grant_count
        unknown_rows = session.exec(
            select(ReportCallReservationTable).where(
                ReportCallReservationTable.state == "unknown"
            )
        ).all()
    assert unknown_rows
    assert any(row.grant_id == old_grant for row in unknown_rows)
    profile.default_temperature = 0.7
    phase["second"] = False
    invalidated = dict(calls)
    await run_writer()
    assert calls["outline"] > invalidated["outline"]
    assert calls["conclusion"] > invalidated["conclusion"]
    assert calls["problem_framing"] > invalidated["problem_framing"]
    assert calls["research_landscape"] > invalidated["research_landscape"]
    with Session(engine) as session:
        assert len(session.exec(select(ResearchArtifactTable)).all()) == artifact_count


def _bump_execution_summary_write_time(engine, task_id: str) -> None:
    """Move the stored execution-summary write time without rewriting research text."""
    from datetime import timedelta

    from mo_api.storage.tables import ReportSectionSeedTable

    with Session(engine) as session:
        rows = list(
            session.exec(
                select(ReportSectionSeedTable).where(
                    ReportSectionSeedTable.task_id == task_id
                )
            ).all()
        )
        summary = next(
            (row for row in rows if row.section_key == "execution_summary"),
            None,
        )
        assert summary is not None
        current = summary.updated_at or summary.created_at
        if isinstance(current, str):
            current = datetime.fromisoformat(current)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        bumped = current + timedelta(seconds=1)
        payload = dict(summary.seed_data or {})
        payload["updated_at"] = bumped.isoformat()
        summary.seed_data = payload
        summary.updated_at = bumped
        session.add(summary)
        session.commit()


@pytest.mark.asyncio
async def test_seed_write_time_bump_reuses_chapter_stored_fingerprint(
    engine, monkeypatch
) -> None:
    """Find a completed chapter by the fingerprint stored on its row.

    The first run persists the pre-change fingerprint. A later
    execution_summary write-time bump makes a recomputed version-1 fingerprint
    miss that row. The retry must reuse the chapter: provider increment 0, no
    new artifact, and the stored snapshot and stage key stay unchanged.
    """
    from langgraph.errors import GraphInterrupt

    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.models.model import ModelCapability, ModelProfile
    from mo_api.services.reader_report_llm import ReaderReportOutlinePlanner
    from mo_api.services.report_budget import activate_grant, persist_grant
    from mo_api.services.report_context import ReportContext
    from mo_api.storage.tables import (
        ReportBudgetGrantTable,
        ReportCallReservationTable,
        ResearchArtifactTable,
    )
    from mo_api.tests.unit.test_reader_report_llm import _draft
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _outline,
        _seed_approved_context,
    )
    from mo_api.workflows.nodes import report_writer as report_writer_module

    task_id = "reuse-stored-fp"
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    profile = ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
        default_temperature=0.0,
    )

    class _Store:
        def resolve_api_key(self, profile) -> str:
            return "test-key"

        def resolve_base_url(self, profile):
            return None

        def profile_for_role(self, role):
            return profile

        def by_id(self, profile_id: str):
            return profile

    calls = {"provider": 0, "outline": 0}

    async def respond(**kwargs):
        section_key = _section_key_from_messages(kwargs["messages"])
        calls["provider"] += 1
        calls[section_key] = calls.get(section_key, 0) + 1
        if section_key == "method_comparison":
            raise TimeoutError("response never arrived")
        content = _draft(section_key).model_dump_json() if section_key in {
            "conclusion", "problem_framing", "research_landscape"
        } else _draft("conclusion").model_dump_json()
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        usage = type("U", (), {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})()
        return type("R", (), {"choices": [choice], "usage": usage})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(respond)})(),
    )
    gateway = ModelGateway(_Store())
    gateway.max_retries = 0
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    async def plan(self, context, artifact_summaries, **kwargs):
        calls["outline"] += 1
        usable = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending" and claim.get("evidence_ids") and claim.get("id")
        ]
        language = getattr(getattr(context, "task", None), "output_language", "en")
        language = getattr(language, "value", language) or "en"
        return _outline(str(language), required_claim_ids=usable[:1])

    monkeypatch.setattr(ReaderReportOutlinePlanner, "plan", plan)
    bus = _EventBus()

    class _Ctx:
        allow_legacy_reader_fallback = False
        report_fail_window = None

        def __init__(self) -> None:
            self.task_id = task_id
            self.event_bus = bus

    monkeypatch.setattr(report_writer_module, "get_context", lambda _task_id: _Ctx())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
    old_grant = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint="manifest-stored-fp",
        interrupt_id=None,
        source_request_id=f"{task_id}:initial",
        mode="initial",
        max_logical_calls=128,
        max_transport_attempts=1024,
        max_wall_seconds=3600,
        acknowledge_unknown=False,
    )
    activate_grant(engine, old_grant, datetime.now(timezone.utc))
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint="manifest-stored-fp",
            idempotency_key=f"{task_id}:initial:1",
            approved_budget_id=old_grant,
        )

    historical = ReportContext.source_fingerprint

    def _prechange_fingerprint(self, version=None):
        return historical(self, 1 if version is None else version)

    monkeypatch.setattr(ReportContext, "source_fingerprint", _prechange_fingerprint)

    async def run_writer() -> None:
        try:
            await report_writer_module.report_writer({"task_id": task_id})
        except GraphInterrupt:
            return
        except ReaderReportPipelineError:
            return
        except RuntimeError as exc:
            if "runnable context" not in str(exc):
                raise

    await run_writer()
    monkeypatch.setattr(ReportContext, "source_fingerprint", historical)
    _bump_execution_summary_write_time(engine, task_id)

    with Session(engine) as session:
        context = ReportContextService(session).build(task_id)
        artifacts = list(session.exec(select(ResearchArtifactTable)).all())
        assert artifacts
        stored_fingerprints = {
            row.provenance["source_fingerprint"] for row in artifacts
        }
        assert len(stored_fingerprints) == 1
        stored_fingerprint = next(iter(stored_fingerprints))
        fresh_v2 = context.source_fingerprint()
        recomputed_v1 = context.source_fingerprint(version=1)
        assert fresh_v2 == context.source_fingerprint(version=2)
        assert stored_fingerprint != fresh_v2
        assert stored_fingerprint != recomputed_v1
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        completed_sections = {
            row.section_key
            for row in stages
            if row.stage_name == "section_write" and row.status == "completed"
        }
        assert completed_sections
        stage_keys = {
            (row.id, row.artifact_source_fingerprint, row.input_fingerprint)
            for row in stages
        }
        snapshots = {
            (row.id, row.provenance.get("source_fingerprint"))
            for row in session.exec(select(ReportSnapshotTable)).all()
        }
        unknown_ids = {
            row.reservation_id
            for row in session.exec(
                select(ReportCallReservationTable).where(
                    ReportCallReservationTable.state == "unknown"
                )
            ).all()
        }
        needs_review_ids = {
            row.id
            for row in stages
            if row.status == "needs_review"
        }
        artifact_ids = {row.id for row in artifacts}
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        assert boundary is not None
        decision = ReportRecoveryService(session).decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=pending.id,
                idempotency_key="approve-stored-fp",
                expected_plan_version=boundary.plan_version,
                expected_manifest_fingerprint=boundary.input_fingerprint,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=32,
                    max_transport_attempts=64,
                    max_wall_seconds=3600,
                ),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        assert session.get(ReportBudgetGrantTable, decision.grant_id) is not None
        interrupt_id = pending.id
        plan_version = boundary.plan_version
        manifest_fingerprint = boundary.input_fingerprint
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_report_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: None)
    await executor.start(
        task_id,
        ExecuteStartRequest(
            idempotency_key="execute-stored-fp",
            interrupt_id=interrupt_id,
            expected_plan_version=plan_version,
            expected_input_fingerprint=manifest_fingerprint,
        ),
    )
    before_calls = dict(calls)
    await run_writer()

    for section_key in completed_sections:
        assert calls.get(section_key, 0) == before_calls.get(section_key, 0)
    assert sum(
        calls.get(section_key, 0) - before_calls.get(section_key, 0)
        for section_key in completed_sections
    ) == 0
    open_sections = {
        key for key in calls
        if key not in {"provider", "outline"} and key not in completed_sections
    }
    assert calls["provider"] - before_calls["provider"] == sum(
        calls.get(key, 0) - before_calls.get(key, 0) for key in open_sections
    )
    with Session(engine) as session:
        artifacts = list(session.exec(select(ResearchArtifactTable)).all())
        assert {row.id for row in artifacts} == artifact_ids
        assert {
            row.provenance["source_fingerprint"] for row in artifacts
        } == {stored_fingerprint}
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        assert stage_keys <= {
            (row.id, row.artifact_source_fingerprint, row.input_fingerprint)
            for row in stages
        }
        assert snapshots == {
            (row.id, row.provenance.get("source_fingerprint"))
            for row in session.exec(select(ReportSnapshotTable)).all()
        }
        remaining_unknown = {
            row.reservation_id
            for row in session.exec(
                select(ReportCallReservationTable).where(
                    ReportCallReservationTable.state == "unknown"
                )
            ).all()
        }
        assert unknown_ids <= remaining_unknown
        assert needs_review_ids <= {row.id for row in stages if row.status == "needs_review"}


def _replace_research_content(engine, task_id: str, change: str) -> None:
    """Replace one version-2 research field without touching stored fingerprints."""
    from mo_api.storage.tables import (
        ComparisonTable,
        EvidenceTable,
        RepoCardTable,
        TaskTable,
    )

    with Session(engine) as session:
        if change == "goal":
            task = session.get(TaskTable, task_id)
            assert task is not None
            task.goal = "A genuinely different research question"
            session.add(task)
        elif change == "evidence":
            rows = list(
                session.exec(
                    select(EvidenceTable).where(EvidenceTable.task_id == task_id)
                ).all()
            )
            assert rows
            for row in rows:
                payload = dict(row.evidence_data or {})
                payload["quote_or_summary"] = "A genuinely different evidence body"
                row.evidence_data = payload
                session.add(row)
        elif change == "repo_card":
            rows = list(
                session.exec(
                    select(RepoCardTable).where(RepoCardTable.task_id == task_id)
                ).all()
            )
            assert rows
            for row in rows:
                payload = dict(row.card_data or {})
                payload["summary"] = "A genuinely different repository summary"
                row.card_data = payload
                session.add(row)
        elif change == "comparison":
            rows = list(
                session.exec(
                    select(ComparisonTable).where(ComparisonTable.task_id == task_id)
                ).all()
            )
            assert rows
            for row in rows:
                payload = dict(row.comparison_data or {})
                scores = [dict(score) for score in payload.get("scores") or []]
                assert scores
                for score in scores:
                    score["rationale"] = "A genuinely different comparison rationale"
                payload["scores"] = scores
                row.comparison_data = payload
                session.add(row)
        elif change == "strength":
            rows = list(
                session.exec(
                    select(EvidenceTable).where(EvidenceTable.task_id == task_id)
                ).all()
            )
            assert rows
            for row in rows:
                payload = dict(row.evidence_data or {})
                payload["strength"] = "weak"
                row.evidence_data = payload
                session.add(row)
        elif change == "source_uri":
            rows = list(
                session.exec(
                    select(EvidenceTable).where(EvidenceTable.task_id == task_id)
                ).all()
            )
            assert rows
            for row in rows:
                payload = dict(row.evidence_data or {})
                payload["source_uri"] = "https://example.com/different-source"
                row.evidence_data = payload
                row.source_uri = "https://example.com/different-source"
                session.add(row)
        else:
            raise AssertionError(change)
        session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    ["goal", "evidence", "repo_card", "comparison", "strength", "source_uri"],
)
async def test_research_content_change_does_not_reuse_stored_pre_v2_chapter(
    engine, monkeypatch, change: str
) -> None:
    """A version-2 research-field change must not reuse a pre-version-2 chapter.

    The stored provenance stays the pre-change fingerprint, and a seed write
    time has already moved. Version 2 of the new content differs. The retry
    builds new artifacts and calls the completed chapter again. The old
    snapshot fingerprint and stage key stay as stored.
    """
    from langgraph.errors import GraphInterrupt

    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.models.model import ModelCapability, ModelProfile
    from mo_api.services.reader_report_llm import ReaderReportOutlinePlanner
    from mo_api.services.report_budget import activate_grant, persist_grant
    from mo_api.services.report_context import ReportContext
    from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
    from mo_api.storage.tables import (
        ReportBudgetGrantTable,
        ResearchArtifactTable,
        ResearchGenerationOperationTable,
    )
    from mo_api.tests.unit.test_reader_report_llm import _draft
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _outline,
        _seed_approved_context,
    )
    from mo_api.workflows.nodes import report_writer as report_writer_module

    task_id = f"content-{change}"
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    profile = ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
        default_temperature=0.0,
    )

    class _Store:
        def resolve_api_key(self, profile) -> str:
            return "test-key"

        def resolve_base_url(self, profile):
            return None

        def profile_for_role(self, role):
            return profile

        def by_id(self, profile_id: str):
            return profile

    calls = {"provider": 0, "outline": 0}

    async def respond(**kwargs):
        section_key = _section_key_from_messages(kwargs["messages"])
        calls["provider"] += 1
        calls[section_key] = calls.get(section_key, 0) + 1
        if section_key == "method_comparison":
            raise TimeoutError("response never arrived")
        content = _draft(section_key).model_dump_json() if section_key in {
            "conclusion", "problem_framing", "research_landscape"
        } else _draft("conclusion").model_dump_json()
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        usage = type("U", (), {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})()
        return type("R", (), {"choices": [choice], "usage": usage})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(respond)})(),
    )
    gateway = ModelGateway(_Store())
    gateway.max_retries = 0
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    async def plan(self, context, artifact_summaries, **kwargs):
        calls["outline"] += 1
        usable = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending" and claim.get("evidence_ids") and claim.get("id")
        ]
        language = getattr(getattr(context, "task", None), "output_language", "en")
        language = getattr(language, "value", language) or "en"
        return _outline(str(language), required_claim_ids=usable[:1])

    monkeypatch.setattr(ReaderReportOutlinePlanner, "plan", plan)
    bus = _EventBus()

    class _Ctx:
        allow_legacy_reader_fallback = False
        report_fail_window = None

        def __init__(self) -> None:
            self.task_id = task_id
            self.event_bus = bus

    monkeypatch.setattr(report_writer_module, "get_context", lambda _task_id: _Ctx())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
    old_grant = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint=f"manifest-{task_id}",
        interrupt_id=None,
        source_request_id=f"{task_id}:initial",
        mode="initial",
        max_logical_calls=128,
        max_transport_attempts=1024,
        max_wall_seconds=3600,
        acknowledge_unknown=False,
    )
    activate_grant(engine, old_grant, datetime.now(timezone.utc))
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint=f"manifest-{task_id}",
            idempotency_key=f"{task_id}:initial:1",
            approved_budget_id=old_grant,
        )

    historical = ReportContext.source_fingerprint

    def _prechange_fingerprint(self, version=None):
        return historical(self, 1 if version is None else version)

    monkeypatch.setattr(ReportContext, "source_fingerprint", _prechange_fingerprint)

    async def run_writer() -> None:
        try:
            await report_writer_module.report_writer({"task_id": task_id})
        except GraphInterrupt:
            return
        except ReaderReportPipelineError:
            return
        except RuntimeError as exc:
            if "runnable context" not in str(exc):
                raise

    await run_writer()
    monkeypatch.setattr(ReportContext, "source_fingerprint", historical)
    _bump_execution_summary_write_time(engine, task_id)

    with Session(engine) as session:
        context = ReportContextService(session).build(task_id)
        artifacts = list(
            session.exec(
                select(ResearchArtifactTable).where(
                    ResearchArtifactTable.task_id == task_id
                )
            ).all()
        )
        assert artifacts
        stored_fingerprints = {
            row.provenance["source_fingerprint"] for row in artifacts
        }
        assert len(stored_fingerprints) == 1
        stored_fingerprint = next(iter(stored_fingerprints))
        fresh_v2 = context.source_fingerprint()
        assert stored_fingerprint != fresh_v2
        assert stored_fingerprint != context.source_fingerprint(version=1)
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        completed_sections = {
            row.section_key
            for row in stages
            if row.stage_name == "section_write" and row.status == "completed"
        }
        assert completed_sections
        stage_keys = {
            (row.id, row.artifact_source_fingerprint, row.input_fingerprint)
            for row in stages
        }
        snapshots = {
            (row.id, row.provenance.get("source_fingerprint"))
            for row in session.exec(
                select(ReportSnapshotTable).where(ReportSnapshotTable.task_id == task_id)
            ).all()
        }
        artifact_ids = {row.id for row in artifacts}
        operation_rows = list(
            session.exec(
                select(ResearchGenerationOperationTable).where(
                    ResearchGenerationOperationTable.task_id == task_id
                )
            ).all()
        )
        assert operation_rows
        operation_fingerprints = {
            row.operation_key: row.input_fingerprint for row in operation_rows
        }
        assert stored_fingerprint in set(operation_fingerprints.values())
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        assert boundary is not None
        decision = ReportRecoveryService(session).decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=pending.id,
                idempotency_key=f"approve-{task_id}",
                expected_plan_version=boundary.plan_version,
                expected_manifest_fingerprint=boundary.input_fingerprint,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=32,
                    max_transport_attempts=64,
                    max_wall_seconds=3600,
                ),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        assert session.get(ReportBudgetGrantTable, decision.grant_id) is not None
        interrupt_id = pending.id
        plan_version = boundary.plan_version
        manifest_fingerprint = boundary.input_fingerprint
    _replace_research_content(engine, task_id, change)
    with Session(engine) as session:
        changed = ReportContextService(session).build(task_id)
        assert changed.source_fingerprint() != fresh_v2
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_report_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: None)
    await executor.start(
        task_id,
        ExecuteStartRequest(
            idempotency_key=f"execute-{task_id}",
            interrupt_id=interrupt_id,
            expected_plan_version=plan_version,
            expected_input_fingerprint=manifest_fingerprint,
        ),
    )
    before_calls = dict(calls)
    await run_writer()

    for section_key in completed_sections:
        assert calls.get(section_key, 0) > before_calls.get(section_key, 0)
    with Session(engine) as session:
        latest = ResearchArtifactRepository(session).list_latest_set(task_id)
        after = ReportContextService(session).build(task_id)
        assert after.source_fingerprint() != fresh_v2
        assert {artifact.id for artifact in latest.values()}.isdisjoint(artifact_ids)
        assert {
            artifact.provenance.source_fingerprint for artifact in latest.values()
        } == {after.source_fingerprint()}
        retained = list(
            session.exec(
                select(ResearchArtifactTable).where(
                    ResearchArtifactTable.task_id == task_id
                )
            ).all()
        )
        assert {
            row.provenance["source_fingerprint"]
            for row in retained
            if row.id in artifact_ids
        } == {stored_fingerprint}
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        assert stage_keys <= {
            (row.id, row.artifact_source_fingerprint, row.input_fingerprint)
            for row in stages
        }
        assert snapshots <= {
            (row.id, row.provenance.get("source_fingerprint"))
            for row in session.exec(
                select(ReportSnapshotTable).where(ReportSnapshotTable.task_id == task_id)
            ).all()
        }
        operations = {
            row.operation_key: row.input_fingerprint
            for row in session.exec(
                select(ResearchGenerationOperationTable).where(
                    ResearchGenerationOperationTable.task_id == task_id
                )
            ).all()
        }
        for key, fingerprint in operation_fingerprints.items():
            assert operations[key] == fingerprint
        assert after.source_fingerprint() in set(operations.values())
        assert after.source_fingerprint() != stored_fingerprint


def _packet_stage_input(pipeline, outline, section_key: str, composite: str) -> str:
    """Rebuild the evidence-packet cache input for one stored chapter."""
    from mo_api.models.research_artifact import ArtifactType

    chapter = next(
        plan
        for plan in outline.chapter_plans
        if str(getattr(plan.section_key, "value", plan.section_key)) == section_key
    )
    scope = list(pipeline.artifacts[ArtifactType.RESEARCH_BRIEF].payload.scope)
    return pipeline._stage_input_fingerprint(
        stage_name="evidence_packet",
        section_key=chapter.section_key,
        inputs={
            "chapter": chapter.model_dump(mode="json"),
            "outline_question": outline.central_question,
            "scope": scope,
            "artifacts": composite,
            "evidence": [item.id for item in pipeline.context.evidence_items],
        },
        identity=pipeline.stages.identity("evidence_packet"),
    )


def _stamp_pre_capture_rows(engine, task_id: str) -> str:
    """Turn the latest rows into a pre-capture provenance.

    The builder wrote a version-2 hash and ``research_consumer_payload``.
    A row from before that field keeps the version-1 hash and omits the key.
    ``source_fingerprint`` is not patched. Stage rows keep the content key the
    retry will look up: the artifact composite changes, and each evidence
    packet input embeds that composite. Cached packet bodies are not rewritten,
    so section prompt hashes stay. The operation key becomes the stored hash
    so a later version-2 lookup has to read that row. Snapshots are not rewritten.
    """
    from sqlalchemy import update
    from sqlalchemy.orm.attributes import flag_modified

    from mo_api.models.reader_report import ReaderReportOutline
    from mo_api.models.research_artifact import ArtifactType
    from mo_api.services.reader_report_pipeline import (
        ReaderReadyReportPipeline,
        ReaderReportStageIdentity,
    )
    from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
    from mo_api.storage.tables import (
        ReportCallReservationTable,
        ReportGenerationOperationTable,
        ReportGenerationStageTable,
        ReportTransportLedgerTable,
        ResearchArtifactTable,
        ResearchGenerationOperationTable,
    )

    class _PacketStages:
        def identity(self, stage_name: str) -> ReaderReportStageIdentity:
            assert stage_name == "evidence_packet"
            return ReaderReportStageIdentity(
                logical_route="deterministic",
                prompt_version="deterministic-v1",
                model_profile_id="deterministic",
                paid=False,
            )

    with Session(engine) as session:
        context = ReportContextService(session).build(task_id)
        historical = context.source_fingerprint(version=1)
        assert historical != context.source_fingerprint()
        before = ResearchArtifactRepository(session).list_latest_set(task_id)
        assert set(before) == set(ArtifactType)
        old_composite = ReaderReadyReportPipeline._fingerprint_artifacts(before)
        rows = list(
            session.exec(
                select(ResearchArtifactTable).where(
                    ResearchArtifactTable.task_id == task_id
                )
            ).all()
        )
        assert {row.id for row in rows} == {artifact.id for artifact in before.values()}
        for row in rows:
            provenance = dict(row.provenance or {})
            assert isinstance(provenance.get("research_consumer_payload"), dict)
            provenance.pop("research_consumer_payload")
            provenance["source_fingerprint"] = historical
            row.provenance = provenance
            flag_modified(row, "provenance")
            session.add(row)
        session.flush()
        session.expire_all()
        stamped = ResearchArtifactRepository(session).list_latest_set(task_id)
        assert {
            artifact.provenance.research_consumer_payload for artifact in stamped.values()
        } == {None}
        assert {
            artifact.provenance.source_fingerprint for artifact in stamped.values()
        } == {historical}
        new_composite = ReaderReadyReportPipeline._fingerprint_artifacts(stamped)
        assert new_composite != old_composite
        outline_row = session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.task_id == task_id)
            .where(ReportGenerationStageTable.stage_name == "outline_candidate")
            .where(ReportGenerationStageTable.status == "completed")
            .order_by(ReportGenerationStageTable.created_at.desc())
        ).first()
        assert outline_row is not None and isinstance(outline_row.structured_output, dict)
        outline = ReaderReportOutline.model_validate(outline_row.structured_output)
        pipeline = ReaderReadyReportPipeline(
            session,
            context=context,
            artifacts=stamped,
            operation_key="pre-capture-fingerprint",
            stages=_PacketStages(),
        )
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        assert stages
        assert {row.artifact_source_fingerprint for row in stages} == {old_composite}
        packet_rows = [row for row in stages if row.stage_name == "evidence_packet"]
        assert packet_rows
        operations = list(
            session.exec(
                select(ResearchGenerationOperationTable).where(
                    ResearchGenerationOperationTable.task_id == task_id
                )
            ).all()
        )
        assert len(operations) == 1
        old_key = operations[0].operation_key
        historical_key = (
            f"{task_id}:workflow:v3:plan:{context.plan_version}:{historical}"
        )
        assert old_key != historical_key
        for row in packet_rows:
            assert row.input_fingerprint == _packet_stage_input(
                pipeline, outline, row.section_key, old_composite
            )
            row.input_fingerprint = _packet_stage_input(
                pipeline, outline, row.section_key, new_composite
            )
        for row in stages:
            row.artifact_source_fingerprint = new_composite
            row.operation_key = historical_key
            session.add(row)
        session.flush()
        session.expire_all()
        for table in (
            ReportCallReservationTable,
            ReportTransportLedgerTable,
            ReportGenerationOperationTable,
        ):
            session.exec(
                update(table)
                .where(table.operation_key == old_key)
                .values(operation_key=historical_key)
            )
        session.exec(
            update(ResearchGenerationOperationTable)
            .where(ResearchGenerationOperationTable.operation_key == old_key)
            .values(operation_key=historical_key, input_fingerprint=historical)
        )
        session.commit()
    return historical


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["write_time", "goal", "evidence"])
async def test_pre_capture_chapter_without_consumer_payload(
    engine, monkeypatch, change: str
) -> None:
    """A row with no consumer payload still reuses after a write-time bump.

    The artifact is built by the current builder, then the payload key is
    removed and the stored hash is the version-1 hash from before the bump.
    ``source_fingerprint`` is not monkeypatched. A bump alone reuses the
    completed chapter. A goal or evidence-body change that the old artifact
    already records does not.
    """
    from langgraph.errors import GraphInterrupt

    from mo_api.adapters.model_gateway.gateway import ModelGateway
    from mo_api.models.model import ModelCapability, ModelProfile
    from mo_api.services.reader_report_llm import ReaderReportOutlinePlanner
    from mo_api.services.report_budget import activate_grant, persist_grant
    from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
    from mo_api.storage.tables import (
        ReportBudgetGrantTable,
        ReportCallReservationTable,
        ResearchArtifactTable,
        ResearchGenerationOperationTable,
    )
    from mo_api.tests.unit.test_reader_report_llm import _draft
    from mo_api.tests.unit.test_reader_report_pipeline import (
        _outline,
        _seed_approved_context,
    )
    from mo_api.workflows.nodes import report_writer as report_writer_module

    task_id = f"pre-capture-{change}"
    monkeypatch.setattr(
        "mo_api.services.report_reader_mode.reader_contract_mode",
        lambda: "legacy",
    )
    profile = ModelProfile(
        id="fast-profile",
        provider="fake",
        model_name="offline",
        api_key_env="IGNORED_TEST_KEY",
        capabilities=ModelCapability(text=True, json_mode=True),
        default_temperature=0.0,
    )

    class _Store:
        def resolve_api_key(self, profile) -> str:
            return "test-key"

        def resolve_base_url(self, profile):
            return None

        def profile_for_role(self, role):
            return profile

        def by_id(self, profile_id: str):
            return profile

    calls = {"provider": 0, "outline": 0}

    async def respond(**kwargs):
        section_key = _section_key_from_messages(kwargs["messages"])
        calls["provider"] += 1
        calls[section_key] = calls.get(section_key, 0) + 1
        if section_key == "method_comparison":
            raise TimeoutError("response never arrived")
        content = _draft(section_key).model_dump_json() if section_key in {
            "conclusion", "problem_framing", "research_landscape"
        } else _draft("conclusion").model_dump_json()
        message = type("M", (), {"content": content})()
        choice = type("C", (), {"message": message, "finish_reason": "stop"})()
        usage = type("U", (), {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18})()
        return type("R", (), {"choices": [choice], "usage": usage})()

    monkeypatch.setattr(
        ModelGateway,
        "_import_litellm",
        lambda self: type("L", (), {"acompletion": staticmethod(respond)})(),
    )
    gateway = ModelGateway(_Store())
    gateway.max_retries = 0
    monkeypatch.setattr(
        "mo_api.adapters.model_gateway.gateway.get_model_gateway",
        lambda: gateway,
    )

    async def plan(self, context, artifact_summaries, **kwargs):
        calls["outline"] += 1
        usable = [
            claim["id"]
            for artifact in artifact_summaries
            for claim in artifact.get("claims", [])
            if claim.get("label") != "pending" and claim.get("evidence_ids") and claim.get("id")
        ]
        language = getattr(getattr(context, "task", None), "output_language", "en")
        language = getattr(language, "value", language) or "en"
        return _outline(str(language), required_claim_ids=usable[:1])

    monkeypatch.setattr(ReaderReportOutlinePlanner, "plan", plan)
    bus = _EventBus()

    class _Ctx:
        allow_legacy_reader_fallback = False
        report_fail_window = None

        def __init__(self) -> None:
            self.task_id = task_id
            self.event_bus = bus

    monkeypatch.setattr(report_writer_module, "get_context", lambda _task_id: _Ctx())
    monkeypatch.setattr(report_writer_module.db, "get_engine", lambda: engine)
    with Session(engine) as session:
        _seed_approved_context(session, task_id=task_id)
    old_grant = persist_grant(
        engine,
        task_id=task_id,
        plan_version=1,
        research_fingerprint=f"manifest-{task_id}",
        interrupt_id=None,
        source_request_id=f"{task_id}:initial",
        mode="initial",
        max_logical_calls=128,
        max_transport_attempts=1024,
        max_wall_seconds=3600,
        acknowledge_unknown=False,
    )
    activate_grant(engine, old_grant, datetime.now(timezone.utc))
    with Session(engine) as session:
        record_start_intent(
            session,
            task_id=task_id,
            plan_version=1,
            interrupt_id=None,
            input_fingerprint=f"manifest-{task_id}",
            idempotency_key=f"{task_id}:initial:1",
            approved_budget_id=old_grant,
        )

    async def run_writer() -> None:
        try:
            await report_writer_module.report_writer({"task_id": task_id})
        except GraphInterrupt:
            return
        except ReaderReportPipelineError:
            return
        except RuntimeError as exc:
            if "runnable context" not in str(exc):
                raise

    await run_writer()
    stored_fingerprint = _stamp_pre_capture_rows(engine, task_id)
    _bump_execution_summary_write_time(engine, task_id)

    with Session(engine) as session:
        context = ReportContextService(session).build(task_id)
        artifacts = list(
            session.exec(
                select(ResearchArtifactTable).where(
                    ResearchArtifactTable.task_id == task_id
                )
            ).all()
        )
        assert artifacts
        assert all(
            "research_consumer_payload" not in row.provenance for row in artifacts
        )
        assert {
            row.provenance["source_fingerprint"] for row in artifacts
        } == {stored_fingerprint}
        fresh_v2 = context.source_fingerprint()
        assert fresh_v2 == context.source_fingerprint(version=2)
        assert stored_fingerprint != fresh_v2
        assert stored_fingerprint != context.source_fingerprint(version=1)
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        completed_sections = {
            row.section_key
            for row in stages
            if row.stage_name == "section_write" and row.status == "completed"
        }
        assert completed_sections
        stage_keys = {
            (row.id, row.artifact_source_fingerprint, row.input_fingerprint)
            for row in stages
        }
        snapshots = {
            (row.id, row.provenance.get("source_fingerprint"))
            for row in session.exec(
                select(ReportSnapshotTable).where(ReportSnapshotTable.task_id == task_id)
            ).all()
        }
        unknown_ids = {
            row.reservation_id
            for row in session.exec(
                select(ReportCallReservationTable).where(
                    ReportCallReservationTable.state == "unknown"
                )
            ).all()
        }
        needs_review_ids = {
            row.id for row in stages if row.status == "needs_review"
        }
        artifact_ids = {row.id for row in artifacts}
        operation_rows = list(
            session.exec(
                select(ResearchGenerationOperationTable).where(
                    ResearchGenerationOperationTable.task_id == task_id
                )
            ).all()
        )
        assert operation_rows
        operation_fingerprints = {
            row.operation_key: row.input_fingerprint for row in operation_rows
        }
        assert stored_fingerprint in set(operation_fingerprints.values())
        pending = PendingInterruptRepository(session).get_active(task_id)
        assert pending is not None
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        assert boundary is not None
        decision = ReportRecoveryService(session).decide(
            task_id,
            ReportRecoveryRequest(
                interrupt_id=pending.id,
                idempotency_key=f"approve-{task_id}",
                expected_plan_version=boundary.plan_version,
                expected_manifest_fingerprint=boundary.input_fingerprint,
                action="approve_retry",
                approved_budget=ApprovedBudget(
                    max_logical_calls=32,
                    max_transport_attempts=64,
                    max_wall_seconds=3600,
                ),
                acknowledge_possible_duplicate_charge=True,
            ),
        )
        assert session.get(ReportBudgetGrantTable, decision.grant_id) is not None
        interrupt_id = pending.id
        plan_version = boundary.plan_version
        manifest_fingerprint = boundary.input_fingerprint
    if change != "write_time":
        _replace_research_content(engine, task_id, change)
        with Session(engine) as session:
            changed = ReportContextService(session).build(task_id)
            assert changed.source_fingerprint() != fresh_v2
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_report_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(executor, "_schedule_run", lambda *args, **kwargs: None)
    await executor.start(
        task_id,
        ExecuteStartRequest(
            idempotency_key=f"execute-{task_id}",
            interrupt_id=interrupt_id,
            expected_plan_version=plan_version,
            expected_input_fingerprint=manifest_fingerprint,
        ),
    )
    before_calls = dict(calls)
    await run_writer()

    with Session(engine) as session:
        retained = list(
            session.exec(
                select(ResearchArtifactTable).where(
                    ResearchArtifactTable.task_id == task_id
                )
            ).all()
        )
        original = [row for row in retained if row.id in artifact_ids]
        assert original
        assert all(
            "research_consumer_payload" not in row.provenance for row in original
        )
        assert {
            row.provenance["source_fingerprint"] for row in original
        } == {stored_fingerprint}
        stages = list(
            session.exec(
                select(ReportGenerationStageTable).where(
                    ReportGenerationStageTable.task_id == task_id
                )
            ).all()
        )
        assert stage_keys <= {
            (row.id, row.artifact_source_fingerprint, row.input_fingerprint)
            for row in stages
        }
        assert snapshots <= {
            (row.id, row.provenance.get("source_fingerprint"))
            for row in session.exec(
                select(ReportSnapshotTable).where(ReportSnapshotTable.task_id == task_id)
            ).all()
        }
        if change == "write_time":
            for section_key in completed_sections:
                assert calls.get(section_key, 0) == before_calls.get(section_key, 0)
            assert sum(
                calls.get(section_key, 0) - before_calls.get(section_key, 0)
                for section_key in completed_sections
            ) == 0
            open_sections = {
                key
                for key in calls
                if key not in {"provider", "outline"} and key not in completed_sections
            }
            assert calls["provider"] - before_calls["provider"] == sum(
                calls.get(key, 0) - before_calls.get(key, 0) for key in open_sections
            )
            assert {row.id for row in retained} == artifact_ids
            remaining_unknown = {
                row.reservation_id
                for row in session.exec(
                    select(ReportCallReservationTable).where(
                        ReportCallReservationTable.state == "unknown"
                    )
                ).all()
            }
            assert unknown_ids <= remaining_unknown
            assert needs_review_ids <= {
                row.id for row in stages if row.status == "needs_review"
            }
            return
        for section_key in completed_sections:
            assert calls.get(section_key, 0) > before_calls.get(section_key, 0)
        latest = ResearchArtifactRepository(session).list_latest_set(task_id)
        after = ReportContextService(session).build(task_id)
        assert {artifact.id for artifact in latest.values()}.isdisjoint(artifact_ids)
        assert {
            artifact.provenance.source_fingerprint for artifact in latest.values()
        } == {after.source_fingerprint()}
        assert all(
            isinstance(artifact.provenance.research_consumer_payload, dict)
            for artifact in latest.values()
        )
        operations = {
            row.operation_key: row.input_fingerprint
            for row in session.exec(
                select(ResearchGenerationOperationTable).where(
                    ResearchGenerationOperationTable.task_id == task_id
                )
            ).all()
        }
        for key, fingerprint in operation_fingerprints.items():
            assert operations[key] == fingerprint
        assert after.source_fingerprint() in set(operations.values())
        assert after.source_fingerprint() != stored_fingerprint
