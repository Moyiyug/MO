"""Recheck the actual resumed object before a node performs side effects."""
from langgraph.types import interrupt

from ..models.step_approval import capture_step_scope

SCOPE_CHANGED_REASON = "审批对象已改变或不可核对；未执行新操作，请重新规划后审阅"


class StepApprovalChanged(ValueError):
    """A reviewed object no longer matches the node's actual operation."""


def request_step_approval(payload: dict) -> dict:
    scope = capture_step_scope(payload)
    decision = interrupt(payload)
    # LangGraph replays the node from its beginning. Never carry an approval
    # forward to a changed command or paid retry. Replanning starts a fresh node
    # attempt; a second interrupt in this task is not a reliable restart boundary.
    if decision.get("approved") and (scope is None or decision.get("approval_fingerprint") != scope.fingerprint):
        raise StepApprovalChanged(SCOPE_CHANGED_REASON)
    return decision
