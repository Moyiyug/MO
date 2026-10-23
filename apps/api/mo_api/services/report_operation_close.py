"""Close the research and reader operation rows in one transaction.

Events and startup repair read those rows. They do not keep a third status.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlmodel import Session, select

from ..models.execution_control import InterruptKind, InterruptStatus
from ..models.report_operation import OperationCloseRejected
from ..models.research_generation import (
    GenerationOperationStatus,
    sanitize_generation_error_summary,
)
from ..storage.report_v3_repository import ResearchGenerationOperationRepository
from ..storage.repositories import (
    PendingInterruptRepository,
    ReportGenerationOperationRepository,
)
from ..storage.tables import (
    ExecutionBoundaryTable,
    PendingInterruptTable,
    ReportGenerationOperationTable,
    ReportOperationReconciliationAuditTable,
    ReportSnapshotTable,
    ResearchGenerationOperationTable,
)
from .report_generation_failure import (
    GenerationFailure,
    boundary_failure_code,
    unknown_charge_pending,
)

_TERMINAL = (
    GenerationOperationStatus.COMPLETED.value,
    GenerationOperationStatus.NEEDS_REVIEW.value,
    GenerationOperationStatus.FAILED.value,
)
_BLOCKING = (
    InterruptStatus.REQUESTED.value,
    InterruptStatus.WAITING_USER.value,
)
_FALLBACK_REASON = "报告生成已暂停，需要检查后再继续。"
_FALLBACK_NEXT = "查看恢复说明后再决定；批准不会自动开始执行。"
_RESUME_REASON = "已批准的恢复还没有执行。"
_RESUME_NEXT = "需要显式执行；批准不会自动开始。"
_COMPLETED_SUMMARY = "最终报告已生成，可以进入报告页阅读。"
_WAITING_COPY = {
    "EMPTY_SUPPORT_PACKET": (
        "这一章没有可写的支持，报告还不能完成。",
        "补上可引用的材料或回到研究计划。",
    ),
    "EVIDENCE_INSUFFICIENT": (
        "现有证据不够，报告还不能完成。",
        "补研究或改为有限报告；批准不会自动开始执行。",
    ),
    "RESEARCH_QUESTION_UNSATISFIED": (
        "研究问题还没有写完，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "APPROVED_OBJECT_COVERAGE_GAP": (
        "批准的对象还没有覆盖完，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "REQUIREMENT_UNSATISFIED": (
        "现有证据不够，报告还不能完成。",
        "补研究或改为有限报告；批准不会自动开始执行。",
    ),
    "MODEL_OUTPUT_CONTRACT_INVALID": (
        "模型输出不符合格式，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "SCHEMA_INVALID": (
        "模型输出不符合格式，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "DUPLICATE_JSON_KEY": (
        "模型输出不符合格式，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "BINDING_INVALID": (
        "模型输出不符合格式，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "MODEL_OUTCOME_UNKNOWN": (
        "模型结果无法确定，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "UNKNOWN_LEGACY": (
        "模型结果无法确定，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "BUDGET_EXHAUSTED": (
        "批准的生成额度已用完，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
    "OPERATOR_REVIEW": (
        "这次失败需要新的输入，报告还不能完成。",
        _FALLBACK_NEXT,
    ),
}
_ISSUE_PRIORITY = (
    "EMPTY_SUPPORT_PACKET",
    "BUDGET_EXHAUSTED",
    "EVIDENCE_INSUFFICIENT",
    "RESEARCH_QUESTION_UNSATISFIED",
    "APPROVED_OBJECT_COVERAGE_GAP",
    "REQUIREMENT_UNSATISFIED",
    "MODEL_OUTPUT_CONTRACT_INVALID",
    "SCHEMA_INVALID",
    "DUPLICATE_JSON_KEY",
    "BINDING_INVALID",
    "MODEL_OUTCOME_UNKNOWN",
    "UNKNOWN_LEGACY",
    "OPERATOR_REVIEW",
)
_ALL_ACTIONS = [
    "approve_retry",
    "choose_bounded_report",
    "request_replan",
    "reject",
]


@dataclass(frozen=True)
class ReportWriterDurableOutcome:
    status: str
    input_summary: str | None = None
    output_summary: str | None = None
    next_action: str | None = None
    operation_key: str | None = None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _snapshot_for(
    session: Session,
    task_id: str,
    snapshot_id: str | None,
) -> ReportSnapshotTable | None:
    if not snapshot_id:
        return None
    row = session.get(ReportSnapshotTable, snapshot_id)
    if row is None or row.task_id != task_id:
        return None
    return row


def _open_report_recoveries(
    session: Session,
    task_id: str,
) -> list[PendingInterruptTable]:
    return list(
        session.exec(
            select(PendingInterruptTable)
            .where(PendingInterruptTable.task_id == task_id)
            .where(PendingInterruptTable.kind == InterruptKind.REPORT_RECOVERY.value)
            .where(PendingInterruptTable.status != InterruptStatus.RESOLVED.value)
            .order_by(PendingInterruptTable.created_at.desc())
        ).all()
    )


def _has_blocking_wait(session: Session, task_id: str) -> bool:
    return any(row.status in _BLOCKING for row in _open_report_recoveries(session, task_id))


def _issue_codes(failure_data: object) -> list[str]:
    if not isinstance(failure_data, Mapping):
        return []
    raw = failure_data.get("issue_codes")
    if not isinstance(raw, (list, tuple)):
        return []
    return [item for item in raw if isinstance(item, str)]


def _preferred_code(failure_code: object, failure_data: object) -> str | None:
    issues = _issue_codes(failure_data)
    for code in _ISSUE_PRIORITY:
        if code in issues:
            return code
    if isinstance(failure_code, str) and failure_code:
        return failure_code
    return None


def _summary_text(
    *,
    status: str,
    failure: GenerationFailure | None,
    error_summary: str | None,
) -> str | None:
    if status == GenerationOperationStatus.COMPLETED.value:
        return None
    if failure is not None:
        return sanitize_generation_error_summary(boundary_failure_code(failure))
    if error_summary:
        return sanitize_generation_error_summary(error_summary)
    return "Generation failed; details were sanitized"


def _assert_close_allowed(
    session: Session,
    research: ResearchGenerationOperationTable,
    *,
    status: str,
    snapshot_id: str | None,
) -> None:
    if status == GenerationOperationStatus.COMPLETED.value:
        if _snapshot_for(session, research.task_id, snapshot_id) is None:
            raise OperationCloseRejected("report operation close rejected")
        if _has_blocking_wait(session, research.task_id):
            raise OperationCloseRejected("report operation close rejected")
        if (
            research.status == GenerationOperationStatus.COMPLETED.value
            and research.result_snapshot_id
            and research.result_snapshot_id != snapshot_id
            and _snapshot_for(session, research.task_id, research.result_snapshot_id)
            is not None
        ):
            raise OperationCloseRejected("report operation close rejected")
        return
    if status not in _TERMINAL:
        raise OperationCloseRejected("report operation close rejected")
    if (
        research.status == GenerationOperationStatus.COMPLETED.value
        and research.result_snapshot_id
        and _snapshot_for(session, research.task_id, research.result_snapshot_id)
        is not None
    ):
        raise OperationCloseRejected("report operation close rejected")


def _resolve_completed_resumes(session: Session, task_id: str) -> None:
    repository = PendingInterruptRepository(session)
    for row in _open_report_recoveries(session, task_id):
        if row.status != InterruptStatus.RESUME_PENDING.value:
            continue
        repository.resolve_in_transaction(task_id, row.idempotency_key)


def close_report_operations(
    session: Session,
    *,
    operation_key: str,
    status: str,
    snapshot_id: str | None = None,
    failure: GenerationFailure | None = None,
    error_summary: str | None = None,
    result_artifact_ids: list[str] | None = None,
    task_id: str | None = None,
    now: datetime | None = None,
) -> None:
    """Commit both operation rows, or leave both as they were."""
    if status not in {
        GenerationOperationStatus.COMPLETED.value,
        GenerationOperationStatus.NEEDS_REVIEW.value,
        GenerationOperationStatus.FAILED.value,
    }:
        raise OperationCloseRejected("report operation close rejected")
    moment = now or datetime.now(timezone.utc)
    research = session.get(ResearchGenerationOperationTable, operation_key)
    if research is None:
        raise OperationCloseRejected("report operation close rejected")
    if task_id is not None and task_id != research.task_id:
        raise OperationCloseRejected("report operation close rejected")
    try:
        _assert_close_allowed(
            session,
            research,
            status=status,
            snapshot_id=snapshot_id,
        )
        summary = _summary_text(
            status=status,
            failure=failure,
            error_summary=error_summary,
        )
        ResearchGenerationOperationRepository(session).apply_terminal(
            operation_key,
            status=status,
            completed_at=moment,
            result_snapshot_id=snapshot_id,
            result_artifact_ids=result_artifact_ids,
            error_summary=summary,
        )
        ReportGenerationOperationRepository(session).apply_terminal(
            operation_key=operation_key,
            task_id=research.task_id,
            status=status,
            completed_at=moment,
            report_id=snapshot_id if status == GenerationOperationStatus.COMPLETED.value else None,
            error_summary=summary,
            started_at=research.started_at,
        )
        if status == GenerationOperationStatus.COMPLETED.value:
            _resolve_completed_resumes(session, research.task_id)
        session.commit()
    except Exception:
        session.rollback()
        raise


def _latest_report_operation(
    session: Session,
    task_id: str,
) -> ResearchGenerationOperationTable | None:
    return session.exec(
        select(ResearchGenerationOperationTable)
        .where(ResearchGenerationOperationTable.task_id == task_id)
        .where(ResearchGenerationOperationTable.target_kind.in_(["report", "section"]))
        .order_by(ResearchGenerationOperationTable.started_at.desc())
    ).first()


def reopen_report_operations(session: Session, *, task_id: str, operation_key: str) -> bool:
    """Reopen a failed attempt only after durable approval and explicit execute."""
    from ..models.enums import TaskStatus
    from ..storage.repositories import TaskRepository
    from .execution_start_intent import claimed_start_intent

    task = TaskRepository(session).get(task_id)
    pending = PendingInterruptRepository(session).get_active(task_id)
    if (task is None or task.status is not TaskStatus.EXECUTING or pending is None
        or pending.kind is not InterruptKind.REPORT_RECOVERY
        or pending.status is not InterruptStatus.RESUME_PENDING):
        return False
    intent = claimed_start_intent(session, task_id, pending.id)
    boundary = session.get(ExecutionBoundaryTable, pending.id)
    if (intent is None or boundary is None or intent.plan_version != boundary.plan_version
        or intent.input_fingerprint != boundary.input_fingerprint):
        return False
    research = session.get(ResearchGenerationOperationTable, operation_key)
    reader = session.get(ReportGenerationOperationTable, operation_key)
    rows = [row for row in (research, reader) if row is not None]
    if not research or any(row.task_id != task_id or row.status == "completed" for row in rows):
        return False
    for row in rows:
        row.status = "running"
        row.completed_at = None
        row.error_summary = None
        session.add(row)
    session.commit()
    return True


def report_attempt_closed(session: Session, task_id: str) -> bool:
    """The latest report attempt already ended. Startup must not run it again."""
    operation = _latest_report_operation(session, task_id)
    if operation is None:
        return False
    return operation.status in {
        GenerationOperationStatus.NEEDS_REVIEW.value,
        GenerationOperationStatus.FAILED.value,
    }


def _waiting_copy(
    session: Session,
    operation: ResearchGenerationOperationTable,
    recoveries: Sequence[PendingInterruptTable],
) -> tuple[str, str]:
    waiting = [row for row in recoveries if row.status in _BLOCKING]
    resumes = [
        row
        for row in recoveries
        if row.status == InterruptStatus.RESUME_PENDING.value
    ]
    if resumes and not waiting and operation.status == GenerationOperationStatus.RUNNING.value:
        return _RESUME_REASON, _RESUME_NEXT
    if not waiting:
        return _FALLBACK_REASON, _FALLBACK_NEXT
    boundary = session.get(ExecutionBoundaryTable, waiting[0].id)
    code = None
    if boundary is not None:
        code = _preferred_code(boundary.failure_code, boundary.failure_data)
    if code is None:
        return _FALLBACK_REASON, _FALLBACK_NEXT
    return _WAITING_COPY.get(code, (_FALLBACK_REASON, _FALLBACK_NEXT))


def report_writer_durable_outcome(
    session: Session,
    task_id: str,
) -> ReportWriterDurableOutcome | None:
    """Read the durable report result. This function does not write."""
    operation = _latest_report_operation(session, task_id)
    if operation is None:
        return None
    recoveries = _open_report_recoveries(session, operation.task_id)
    waiting = any(row.status in _BLOCKING for row in recoveries)
    resume = any(
        row.status == InterruptStatus.RESUME_PENDING.value for row in recoveries
    )
    snapshot_ready = (
        _snapshot_for(session, operation.task_id, operation.result_snapshot_id)
        is not None
    )
    if (
        operation.status == GenerationOperationStatus.COMPLETED.value
        and snapshot_ready
        and not waiting
        and not resume
    ):
        return ReportWriterDurableOutcome(
            status="completed",
            output_summary=_COMPLETED_SUMMARY,
            operation_key=operation.operation_key,
        )
    if operation.status in {
        GenerationOperationStatus.NEEDS_REVIEW.value,
        GenerationOperationStatus.FAILED.value,
        GenerationOperationStatus.COMPLETED.value,
    } or waiting or resume:
        reason, nxt = _waiting_copy(session, operation, recoveries)
        return ReportWriterDurableOutcome(
            status="waiting_user",
            input_summary=reason,
            next_action=nxt,
            operation_key=operation.operation_key,
        )
    return ReportWriterDurableOutcome(
        status="in_progress",
        operation_key=operation.operation_key,
    )


def recovery_allowed_actions(
    *,
    failure_code: str | None,
    failure_data: Mapping[str, object] | None,
) -> tuple[list[str], bool]:
    """One action list per failure. Empty support is not insufficient evidence."""
    data = failure_data if isinstance(failure_data, Mapping) else {}
    issues = set(_issue_codes(data))
    code = failure_code or ""
    ack = unknown_charge_pending(failure_code=failure_code, failure_data=data)
    if code in {"MODEL_QUOTA_EXHAUSTED", "MODEL_AUTH_FAILED"} or issues & {
        "MODEL_QUOTA_EXHAUSTED",
        "MODEL_AUTH_FAILED",
    }:
        # Retrying cannot help until the user tops up / fixes the key; the retry stays for
        # after that, it is never offered as a transient "try again".
        return ["approve_retry", "reject"], False
    if "EMPTY_SUPPORT_PACKET" in issues or code == "EMPTY_SUPPORT_PACKET":
        return ["request_replan", "reject"], False
    if code in {
        "EVIDENCE_INSUFFICIENT",
        "RESEARCH_QUESTION_UNSATISFIED",
        "APPROVED_OBJECT_COVERAGE_GAP",
        "REQUIREMENT_UNSATISFIED",
    } or issues & {
        "REQUIREMENT_UNSATISFIED",
        "RESEARCH_QUESTION_UNSATISFIED",
        "APPROVED_OBJECT_COVERAGE_GAP",
        "EVIDENCE_INSUFFICIENT",
    }:
        return ["choose_bounded_report", "request_replan", "reject"], False
    if code == "BUDGET_EXHAUSTED" or "BUDGET_EXHAUSTED" in issues:
        return ["approve_retry", "request_replan", "reject"], ack
    if code == "MODEL_OUTPUT_CONTRACT_INVALID" or data.get("code") == "MODEL_OUTPUT_CONTRACT_INVALID" or issues & {
        "SCHEMA_INVALID",
        "DUPLICATE_JSON_KEY",
        "BINDING_INVALID",
    }:
        return ["approve_retry", "reject"], False
    if code == "OPERATOR_REVIEW" or "OPERATOR_REVIEW" in issues:
        return ["request_replan", "reject"], False
    if ack or code in {"MODEL_OUTCOME_UNKNOWN", "UNKNOWN_LEGACY"}:
        return list(_ALL_ACTIONS), True
    return list(_ALL_ACTIONS), False


# A recovery resumes report writing and may have to write every chapter again (outline, table
# fills, per-section verbalize, repair batch, stance check, final polish): a fresh report uses
# about 12 logical calls. The old 2-call grant ran out after the outline and the remaining
# chapters fell back to template sentences. Size it like a whole-report regeneration.
DEFAULT_RECOVERY_BUDGET = {"max_logical_calls": 24, "max_transport_attempts": 48, "max_wall_seconds": 1200}
_PAID_ACTIONS = {"approve_retry", "choose_bounded_report"}
CHARGE_ACK_MESSAGE = "上一次模型调用结果未知，可能已经计费；继续可能产生重复费用。"


def recovery_action_descriptors(*, task_id, interrupt_id, plan_version, input_fingerprint, actions, requires_ack):
    from ..models.report_progress import ActionDescriptor, SuggestedBudget
    from .decision_token import issue

    descriptors = []
    for action in actions:
        paid = action in _PAID_ACTIONS
        requires = []
        if paid:
            requires.append("budget")
        if paid and requires_ack:
            requires.append("charge_ack")
        descriptors.append(
            ActionDescriptor(
                action=action,
                decision_token=issue({
                    "task_id": task_id,
                    "interrupt_id": interrupt_id,
                    "plan_version": plan_version,
                    "input_fingerprint": input_fingerprint,
                    "action": action,
                }),
                requires=requires,
                suggested_budget=SuggestedBudget(**DEFAULT_RECOVERY_BUDGET) if paid else None,
                charge_ack_message=CHARGE_ACK_MESSAGE if "charge_ack" in requires else None,
            )
        )
    return descriptors


def _reader_status(session: Session, operation_key: str) -> str | None:
    row = session.get(ReportGenerationOperationTable, operation_key)
    return None if row is None else row.status


def _audit(
    session: Session,
    *,
    task_id: str,
    operation_key: str,
    evidence: str,
    previous_reader: str | None,
    previous_research: str | None,
    applied_status: str,
    moment: datetime,
) -> None:
    session.add(
        ReportOperationReconciliationAuditTable(
            id=uuid.uuid4().hex,
            task_id=task_id,
            operation_key=operation_key,
            evidence=evidence,
            previous_reader_status=previous_reader,
            previous_research_status=previous_research,
            applied_status=applied_status,
            created_at=moment,
        )
    )


def _recovery_summary(
    session: Session,
    recoveries: Sequence[PendingInterruptTable],
) -> str:
    waiting = [row for row in recoveries if row.status in _BLOCKING]
    if waiting:
        boundary = session.get(ExecutionBoundaryTable, waiting[0].id)
        if boundary is not None:
            code = _preferred_code(boundary.failure_code, boundary.failure_data)
            if code:
                return sanitize_generation_error_summary(code)
    return sanitize_generation_error_summary("OPERATOR_REVIEW")


def _reconcile_operation(
    session: Session,
    operation: ResearchGenerationOperationTable,
    recoveries: Sequence[PendingInterruptTable],
    moment: datetime,
) -> bool:
    reader = session.get(ReportGenerationOperationTable, operation.operation_key)
    reader_status = None if reader is None else reader.status
    waiting = any(row.status in _BLOCKING for row in recoveries)
    resume = any(
        row.status == InterruptStatus.RESUME_PENDING.value for row in recoveries
    )
    snapshot = _snapshot_for(session, operation.task_id, operation.result_snapshot_id)
    if operation.status == GenerationOperationStatus.COMPLETED.value and snapshot is not None:
        if waiting:
            return False
        changed = False
        same_reader = (
            reader is not None
            and reader.status == GenerationOperationStatus.COMPLETED.value
            and reader.report_id == operation.result_snapshot_id
        )
        if (
            reader is not None
            and reader.status == GenerationOperationStatus.COMPLETED.value
            and reader.report_id
            and reader.report_id != operation.result_snapshot_id
        ):
            return False
        if not same_reader:
            ReportGenerationOperationRepository(session).apply_terminal(
                operation_key=operation.operation_key,
                task_id=operation.task_id,
                status=GenerationOperationStatus.COMPLETED.value,
                completed_at=operation.completed_at or moment,
                report_id=operation.result_snapshot_id,
                started_at=operation.started_at,
            )
            changed = True
        if resume:
            for row in recoveries:
                if row.status != InterruptStatus.RESUME_PENDING.value:
                    continue
                row.status = InterruptStatus.RESOLVED.value
                row.resolved_at = moment
                session.add(row)
                changed = True
        if not changed:
            return False
        _audit(
            session,
            task_id=operation.task_id,
            operation_key=operation.operation_key,
            evidence="committed_snapshot",
            previous_reader=reader_status,
            previous_research=operation.status,
            applied_status=GenerationOperationStatus.COMPLETED.value,
            moment=moment,
        )
        return True
    if operation.status == GenerationOperationStatus.COMPLETED.value and snapshot is None:
        applied = (
            GenerationOperationStatus.FAILED.value
            if reader is not None
            and reader.status == GenerationOperationStatus.FAILED.value
            else GenerationOperationStatus.NEEDS_REVIEW.value
        )
        summary = operation.error_summary or "OPERATOR_REVIEW"
        ResearchGenerationOperationRepository(session).apply_terminal(
            operation.operation_key,
            status=applied,
            completed_at=operation.completed_at or moment,
            error_summary=summary,
        )
        if reader is None or reader.status != applied:
            ReportGenerationOperationRepository(session).apply_terminal(
                operation_key=operation.operation_key,
                task_id=operation.task_id,
                status=applied,
                completed_at=operation.completed_at or moment,
                error_summary=summary,
                started_at=operation.started_at,
            )
        _audit(
            session,
            task_id=operation.task_id,
            operation_key=operation.operation_key,
            evidence="snapshot_missing",
            previous_reader=reader_status,
            previous_research=operation.status,
            applied_status=applied,
            moment=moment,
        )
        return True
    if operation.status in {
        GenerationOperationStatus.NEEDS_REVIEW.value,
        GenerationOperationStatus.FAILED.value,
    } and (operation.completed_at is not None or waiting or resume):
        if reader is not None and reader.status == operation.status:
            return False
        ReportGenerationOperationRepository(session).apply_terminal(
            operation_key=operation.operation_key,
            task_id=operation.task_id,
            status=operation.status,
            completed_at=operation.completed_at or moment,
            error_summary=operation.error_summary,
            started_at=operation.started_at,
        )
        _audit(
            session,
            task_id=operation.task_id,
            operation_key=operation.operation_key,
            evidence="research_terminal",
            previous_reader=reader_status,
            previous_research=operation.status,
            applied_status=operation.status,
            moment=moment,
        )
        return True
    if (
        operation.status == GenerationOperationStatus.RUNNING.value
        and waiting
        and (reader is None or reader.status == GenerationOperationStatus.RUNNING.value)
    ):
        summary = _recovery_summary(session, recoveries)
        ResearchGenerationOperationRepository(session).apply_terminal(
            operation.operation_key,
            status=GenerationOperationStatus.NEEDS_REVIEW.value,
            completed_at=moment,
            error_summary=summary,
        )
        ReportGenerationOperationRepository(session).apply_terminal(
            operation_key=operation.operation_key,
            task_id=operation.task_id,
            status=GenerationOperationStatus.NEEDS_REVIEW.value,
            completed_at=moment,
            error_summary=summary,
            started_at=operation.started_at,
        )
        _audit(
            session,
            task_id=operation.task_id,
            operation_key=operation.operation_key,
            evidence="recovery_interrupt",
            previous_reader=reader_status,
            previous_research=operation.status,
            applied_status=GenerationOperationStatus.NEEDS_REVIEW.value,
            moment=moment,
        )
        return True
    return False


def reconcile_report_operation_projections(
    session: Session,
    *,
    owner_id: str | None = None,
    now: datetime | None = None,
    task_id: str | None = None,
) -> bool:
    """Align historical projections when the durable evidence is already there.

    A completed row whose snapshot does not load becomes needs_review or failed.
    The caller commits. A matching pair writes no audit.
    """
    del owner_id
    moment = now or datetime.now(timezone.utc)
    statement = select(ResearchGenerationOperationTable).where(
        ResearchGenerationOperationTable.target_kind.in_(["report", "section"])
    )
    if task_id is not None:
        statement = statement.where(ResearchGenerationOperationTable.task_id == task_id)
    operations = list(session.exec(statement).all())
    if not operations:
        return False
    grouped: dict[str, list[ResearchGenerationOperationTable]] = {}
    for operation in operations:
        grouped.setdefault(operation.task_id, []).append(operation)
    changed = False
    for current_task, rows in grouped.items():
        recoveries = _open_report_recoveries(session, current_task)
        waiting = [row for row in recoveries if row.status in _BLOCKING]
        resumes = [
            row
            for row in recoveries
            if row.status == InterruptStatus.RESUME_PENDING.value
        ]
        anchor = max(rows, key=lambda row: _as_utc(row.started_at))
        if waiting and resumes:
            newest_wait = max(waiting, key=lambda row: _as_utc(row.created_at))
            for resume in resumes:
                if _as_utc(resume.created_at) >= _as_utc(newest_wait.created_at):
                    continue
                previous_reader = _reader_status(session, anchor.operation_key)
                resume.status = InterruptStatus.RESOLVED.value
                resume.resolved_at = moment
                session.add(resume)
                _audit(
                    session,
                    task_id=current_task,
                    operation_key=anchor.operation_key,
                    evidence="superseded_resume",
                    previous_reader=previous_reader,
                    previous_research=anchor.status,
                    applied_status=anchor.status,
                    moment=moment,
                )
                changed = True
            recoveries = [
                row
                for row in recoveries
                if row.status != InterruptStatus.RESOLVED.value
            ]
        for operation in rows:
            if _reconcile_operation(session, operation, recoveries, moment):
                changed = True
    if changed:
        session.flush()
    return changed
