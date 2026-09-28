"""report_writer 节点：在执行图内生成并持久化报告（F-019）。"""

from __future__ import annotations

import logging

from langgraph.types import interrupt
from sqlmodel import Session

from ...models.enums import NodeStatus, TaskStatus
from ...services.reader_report_pipeline import ReaderReportPipelineError
from ...services.report_context import source_fingerprint
from ...services.report_recovery_service import (
    RecoveryWindowHalt,
    ReportRecoveryError,
    ReportRecoveryService,
    report_recovery_interrupt_payload,
)
from ...services.report_v3_orchestration import ResearchReportOrchestrationService
from ...services.report_seed_service import ReportSeedService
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
            events = EventRepository(session).list_since(task_id, 0)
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
        _halt_for_window(ctx, "before_interrupt_create")
        opened = _open_report_recovery(task_id, exc)
        if opened is None:
            raise
        _halt_for_window(ctx, "after_interrupt_create")
    else:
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
            manifest_fingerprint = source_fingerprint(
                {"failure": type(exc).__name__, "task_id": task_id}
            )
            interrupt_id = ReportRecoveryService(session).open_or_replace_wait(
                task_id,
                plan_version=plan_version,
                manifest_fingerprint=manifest_fingerprint,
                failure_code=_recovery_failure_code(exc),
            )
            return interrupt_id, plan_version, manifest_fingerprint
    except ReportRecoveryError:
        return None


def _halt_for_window(ctx: object, window: str) -> None:
    if getattr(ctx, "report_fail_window", None) == window:
        raise RecoveryWindowHalt(window)


def _recovery_failure_code(exc: ReaderReportPipelineError) -> str:
    """A preflight or contract failure is not an unknown paid charge."""
    from ...services.report_chapter_support import UNWRITABLE_RECOVERY_CODES

    explicit = getattr(exc, "failure_code", None)
    if explicit in UNWRITABLE_RECOVERY_CODES:
        return UNWRITABLE_RECOVERY_CODES[explicit]
    if isinstance(explicit, str) and explicit:
        return explicit
    text = str(exc)
    if text in UNWRITABLE_RECOVERY_CODES:
        return UNWRITABLE_RECOVERY_CODES[text]
    if text in {"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY"}:
        return "MODEL_OUTCOME_UNKNOWN"
    if text in {"MODEL_RETRYABLE_FAILURE", "MODEL_OUTPUT_CONTRACT_INVALID"}:
        return text
    if "preflight" in text:
        return "SUPPORT_PLAN_INVALID"
    return "GENERATION_INTERNAL_ERROR"
