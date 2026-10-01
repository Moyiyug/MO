"""report_writer 节点：在执行图内生成并持久化报告（F-019）。"""

from __future__ import annotations

import logging

from langgraph.types import interrupt
from sqlmodel import Session

from ...models.enums import NodeStatus, TaskStatus
from ...services.reader_report_pipeline import ReaderReportPipelineError
from ...services.report_generation_failure import (
    GenerationFailure,
    boundary_failure_code,
    ensure_failure,
    failure_data_payload,
    recovery_manifest_fingerprint,
)
from ...services.report_recovery_service import (
    RecoveryWindowHalt,
    ReportRecoveryError,
    ReportRecoveryService,
    report_recovery_interrupt_payload,
)
from ...services.report_v3_orchestration import ResearchReportOrchestrationService
from ...services.report_seed_service import ReportSeedService, research_execution_events
from ...storage import db
from ...storage.repositories import EventRepository, PlanRepository, TaskRepository
from ..execute_context import get_context, maybe_skip_node, publish_node_event
from ..node_contract import WorkflowNode
from ..state import MOState

logger = logging.getLogger("mo_api.report_writer")

NODE_ID = WorkflowNode.REPORT_WRITER.value  # "report_writer"


async def report_writer(state: MOState) -> MOState:
    task_id = state.get("task_id", "")
    ctx = get_context(task_id)

    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}

    await publish_node_event(
        ctx,
        NODE_ID,
        NodeStatus.RUNNING,
        input_summary="基于结构化科研产物生成读者就绪报告",
        logs=["reader-ready report_writer started"],
    )
    try:
        with Session(db.get_engine()) as session:
            events = research_execution_events(EventRepository(session).list_since(task_id, 0))
            completed = [e.node for e in events if e.status is NodeStatus.COMPLETED]
            failed = [e.node for e in events if e.status is NodeStatus.FAILED]
            evidence_ids = list(
                dict.fromkeys(eid for e in events for eid in (e.evidence_ids or []))
            )
            ReportSeedService(session).upsert_seed(
                task_id=task_id,
                section_key="execution_summary",
                node=NODE_ID,
                narrative_seed=(
                    "执行流程已进入报告撰写阶段。"
                    f"已完成节点：{', '.join(completed[:10]) or '暂无'}。"
                    f"失败节点：{', '.join(failed) or '无'}。"
                ),
                structured_data={
                    "completed_nodes": completed,
                    "failed_nodes": failed,
                    "event_count": len(events),
                },
                evidence_ids=evidence_ids,
                warnings=[f"失败节点：{node}" for node in failed],
            )
    except Exception as exc:
        logger.warning("execution_summary seed write failed: %s", exc)

    # 报告生成是本节点的真实职责。异常必须向上传播，使执行任务失败，
    # 不能在没有报告产物时提前进入 REPORT_DRAFT。
    _halt_for_window(ctx, "before_model_call")
    opened = None
    try:
        with Session(db.get_engine()) as session:
            snapshot = await ResearchReportOrchestrationService(
                session,
                allow_legacy_reader_fallback=getattr(
                    ctx,
                    "allow_legacy_reader_fallback",
                    False,
                ),
            ).generate_for_workflow(task_id)
    except ReaderReportPipelineError as exc:
        _align_closed_projection(task_id)
        _halt_for_window(ctx, "before_interrupt_create")
        opened = _open_report_recovery(task_id, exc)
        if opened is None:
            raise
        _halt_for_window(ctx, "after_interrupt_create")
    else:
        _align_closed_projection(task_id)
        _halt_for_window(ctx, "after_model_return")
    if opened is not None:
        interrupt_id, plan_version, manifest_fingerprint = opened
        details = report_recovery_interrupt_payload(
            interrupt_id=interrupt_id,
            plan_version=plan_version,
            manifest_fingerprint=manifest_fingerprint,
        )
        # The first call pauses a new failure. On resume it returns the approval,
        # and the failed attempt must pause again instead of finishing the node.
        resumed = interrupt(details)
        if isinstance(resumed, dict):
            interrupt(details)
        return {}
    return {"report_id": snapshot.id, "report_snapshot_id": snapshot.id}


def _align_closed_projection(task_id: str) -> None:
    """Repair one task when the closer already committed. No event is published."""
    from ...services.report_operation_close import reconcile_report_operation_projections

    with Session(db.get_engine()) as session:
        if reconcile_report_operation_projections(session, task_id=task_id):
            session.commit()


def _open_report_recovery(
    task_id: str,
    exc: ReaderReportPipelineError,
) -> tuple[str, int, str] | None:
    """Open the approval boundary for a recoverable report failure."""
    try:
        with Session(db.get_engine()) as session:
            task = TaskRepository(session).get(task_id)
            if task is None or task.status is not TaskStatus.EXECUTING:
                return None
            plan_row = PlanRepository(session).get_latest_row(task_id)
            plan_version = int(plan_row.version) if plan_row is not None else 1
            failure = _recovery_failure(exc)
            manifest_fingerprint = recovery_manifest_fingerprint(
                task_id=task_id,
                plan_version=plan_version,
                stage_name=failure.stage_name,
                section_key=failure.section_key,
                input_fingerprint=getattr(exc, "stage_input_fingerprint", None) or "",
                issue_fingerprint=failure.issue_fingerprint,
                strategy=failure.retry_action,
                request_state=failure.request_state,
            )
            interrupt_id = ReportRecoveryService(session).open_or_replace_wait(
                task_id,
                plan_version=plan_version,
                manifest_fingerprint=manifest_fingerprint,
                failure_code=boundary_failure_code(failure),
                failure_data=failure_data_payload(
                    failure,
                    stage_id=getattr(exc, "stage_id", None),
                    provider_meta=getattr(exc, "provider_meta", None),
                ),
                stage_id=getattr(exc, "stage_id", None),
            )
            return interrupt_id, plan_version, manifest_fingerprint
    except ReportRecoveryError:
        return None


def _halt_for_window(ctx: object, window: str) -> None:
    if getattr(ctx, "report_fail_window", None) == window:
        raise RecoveryWindowHalt(window)


def _ledger_for_exception(exc: ReaderReportPipelineError):
    """Read only this logical call. Another call's rows do not decide it."""
    logical_call_id = getattr(exc, "logical_call_id", None)
    operation_key = getattr(exc, "operation_key", None)
    attached = getattr(exc, "failure", None)
    if logical_call_id is None and attached is not None:
        logical_call_id = getattr(attached, "logical_call_id", None)
    if not isinstance(logical_call_id, str) or not isinstance(operation_key, str):
        return ()
    from ...services.report_budget import list_transport_attempts

    return list_transport_attempts(
        db.get_engine(),
        operation_key=operation_key,
        logical_call_id=logical_call_id,
    )


def _recovery_failure(exc: ReaderReportPipelineError) -> GenerationFailure:
    """Project the stored object or rebuild it from this call's ledger."""
    return ensure_failure(
        exc,
        stage_name="report_writer",
        ledger=_ledger_for_exception(exc),
    )


def _recovery_failure_code(exc: ReaderReportPipelineError) -> str:
    """A preflight or contract failure is not an unknown paid charge."""
    return boundary_failure_code(_recovery_failure(exc))
