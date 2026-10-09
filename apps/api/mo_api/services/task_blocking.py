"""Read-only projection of why a task is waiting or failed."""

from __future__ import annotations

from sqlmodel import Session

from ..models.enums import NodeStatus, TaskStatus
from ..models.execution_control import InterruptStatus
from ..models.research_generation import sanitize_generation_error_summary
from ..models.task import TaskBlocking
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
    if pending is not None and pending.status in _OPEN:
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        return TaskBlocking(
            kind=pending.kind.value,
            reason_code=boundary.failure_code if boundary is not None else None,
            reason=_safe(pending.reason),
            node=pending.node,
            since=pending.created_at,
            required_action=_safe(pending.required_action, 200),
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
