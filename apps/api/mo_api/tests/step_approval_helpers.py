"""Test clients explicitly review the same durable object as the workflow UI."""
from langgraph.types import Command
from sqlmodel import Session

from mo_api.models.step_approval import capture_step_scope, public_step_scope
from mo_api.storage.repositories import PendingInterruptRepository


def approval_binding(engine, task_id):
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active(task_id)
    assert pending is not None
    scope = public_step_scope(pending.approval_scope)
    assert scope is not None, pending
    return {"interrupt_id": pending.id, "approval_fingerprint": scope.fingerprint}


async def approved_resume(graph, config):
    snapshot = await graph.aget_state(config)
    payload = next(item.value for task in snapshot.tasks for item in task.interrupts)
    scope = capture_step_scope(payload)
    assert scope is not None, payload
    return Command(resume={"approved": True, "approval_fingerprint": scope.fingerprint})
