"""Read-only projection of why a task is waiting or failed."""

from __future__ import annotations

from sqlmodel import Session

from ..models.enums import NodeStatus, TaskStatus
from ..models.execution_control import InterruptStatus
from ..models.research_generation import sanitize_generation_error_summary
from ..models.task import TaskBlocking
from ..models.step_approval import public_step_scope
from ..storage.repositories import EventRepository, PendingInterruptRepository
from ..storage.tables import ExecutionBoundaryTable

_OPEN = {
    InterruptStatus.REQUESTED,
    InterruptStatus.WAITING_USER,
    InterruptStatus.RESUME_PENDING,
}


def _safe(text: str | None, limit: int = 300) -> str | None:
    if not text:
        return None
    return sanitize_generation_error_summary(text)[:limit]


def public_task_blocking(
    session: Session, task_id: str, status: TaskStatus
) -> TaskBlocking | None:
    pending = PendingInterruptRepository(session).get_active(task_id)
    # An approved step stays RESUME_PENDING until the resumed node finishes, which can
    # take minutes (repo indexing). The user has already decided, so do not ask again:
    # a second approve would only 409.
    approved_and_running = (
        pending is not None
        and pending.kind.value == "step_approval"
        and pending.status is InterruptStatus.RESUME_PENDING
    )
    if pending is not None and pending.status in _OPEN and not approved_and_running:
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        available_actions = []
        if pending.kind.value == "report_recovery" and boundary is not None:
            from .report_operation_close import recovery_action_descriptors, recovery_allowed_actions

            failure_data = boundary.failure_data if isinstance(boundary.failure_data, dict) else None
            actions, ack = recovery_allowed_actions(
                failure_code=boundary.failure_code,
                failure_data=failure_data,
            )
            available_actions = recovery_action_descriptors(
                task_id=task_id,
                interrupt_id=pending.id,
                plan_version=boundary.plan_version,
                input_fingerprint=boundary.input_fingerprint,
                actions=actions,
                requires_ack=ack,
            )
        scope = public_step_scope(pending.approval_scope) if pending.kind.value == "step_approval" else None
        return TaskBlocking(
            kind=pending.kind.value,
            reason_code=boundary.failure_code if boundary is not None else None,
            reason=_safe(pending.reason),
            node=pending.node,
            since=pending.created_at,
            required_action=_safe(pending.required_action, 200),
            available_actions=available_actions,
            interrupt_id=pending.id,
            approval_scope=scope,
            approval_unavailable_reason=("此次审批缺少可安全展示的完整对象，无法批准。请拒绝或重新规划。" if pending.kind.value == "step_approval" and scope is None else None),
        )
    if status is TaskStatus.FAILED:
        events = EventRepository(session).list_since(task_id, 0)
        for event in reversed(events):
            if event.status is NodeStatus.FAILED:
                return TaskBlocking(
                    kind="failure",
                    reason_code=None,
                    reason=_safe(event.error_message),
                    node=event.node,
                    since=event.created_at,
                )
        return TaskBlocking(kind="failure")
    return None
