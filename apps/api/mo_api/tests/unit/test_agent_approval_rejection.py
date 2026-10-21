"""Approval rejection: "No" ends the turn; "No + comment" continues and adapts."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.models.agent import ApprovalDecision, MessageRole, TurnStatus
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_agent_guards import REWRITE, _ToolsModel
from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _call, _runtime

NARROW = dict(REWRITE, rewritten_sentence="第二段：在 COCO 基准下 YOLOv8 推理更快（推断）", idempotency_key="k2")


async def _reject(engine, model, comment):
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="把方法对比改写得更明确",
                                            idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, _Facade())
        first = await runtime.run(accepted.turn.id)
        approval = repo.list_pending_approvals(conversation.id)[-1]
        repo.decide_approval_once(approval.id, decision=ApprovalDecision.REJECT, idempotency_key="d1")
        if comment:
            repo.set_rejection_comment(approval.id, comment)
        second = await runtime.resume(approval.id)
        pending = repo.list_pending_approvals(conversation.id)
        messages, _ = repo.page_messages(conversation.id, limit=50)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
    return first, second, pending, messages, calls


@pytest.mark.asyncio
async def test_reject_without_comment_ends_the_turn(engine) -> None:
    model = _ToolsModel("report-critic", [_call("report_manage.rewrite_sentence", REWRITE, "w1"),
                                          _call("report_manage.rewrite_sentence", REWRITE, "w2")])
    first, second, pending, messages, calls = await _reject(engine, model, None)
    assert first.status is TurnStatus.WAITING_USER
    assert second.status is TurnStatus.COMPLETED and not pending
    assert len(model.messages) == 1, "no model step after a plain rejection"
    assert len(calls) == 1 and calls[0].error_code == "USER_REJECTED"
    assert "没有改动" in [m for m in messages if m.role is MessageRole.ASSISTANT][-1].content


@pytest.mark.asyncio
async def test_reject_with_comment_continues_with_a_different_card(engine) -> None:
    model = _ToolsModel("report-critic", [
        _call("report_manage.rewrite_sentence", REWRITE, "w1"),
        _call("report_manage.rewrite_sentence", dict(REWRITE, idempotency_key="again"), "w2"),  # same -> refused
        AgentModelTurn(content="明白，只改第二段。", tool_calls=_call("report_manage.rewrite_sentence", NARROW, "w3").tool_calls),
    ])
    first, second, pending, messages, calls = await _reject(engine, model, "只改第二段")
    seen = " ".join(str(m.get("content") or "") for m in model.messages[1])
    assert "只改第二段" in seen, "the comment reaches the model"
    assert [c.error_code for c in calls][:2] == ["USER_REJECTED", "REPEATED_TOOL_CALL"]
    # the identical re-proposal turned tools off, so the model must answer instead of a new card
    assert second.status is TurnStatus.COMPLETED and not pending


@pytest.mark.asyncio
async def test_reject_with_comment_allows_a_narrowed_card(engine) -> None:
    model = _ToolsModel("report-critic", [
        _call("report_manage.rewrite_sentence", REWRITE, "w1"),
        AgentModelTurn(content="明白，只改第二段。", tool_calls=_call("report_manage.rewrite_sentence", NARROW, "w3").tool_calls),
    ])
    first, second, pending, messages, calls = await _reject(engine, model, "只改第二段")
    assert second.status is TurnStatus.WAITING_USER and len(pending) == 1
    card = next(c for c in calls if c.id == pending[0].tool_call_id)
    assert card.arguments["rewritten_sentence"].startswith("第二段")
