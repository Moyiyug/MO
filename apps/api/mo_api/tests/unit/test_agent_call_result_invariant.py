"""Invariant (dsh/Codex/Gemini rule): every proposed tool call gets a TOOL result message."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.models.agent import MessageRole
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _Model, _call, _runtime

FINAL = AgentModelTurn(content="好的，我先说明一下目前的情况。", response_kind="navigation")
REGEN = {"task_id": "t1", "target_kind": "section", "target_key": "research_landscape",
         "feedback": "更新", "idempotency_key": "k1"}


def _assert_every_call_has_result(repo, conversation_id, turn_id):
    calls = repo.list_tool_calls_for_turn(turn_id)
    messages, _ = repo.page_messages(conversation_id, limit=200)
    answered = {m.tool_call_id for m in messages if m.role is MessageRole.TOOL}
    pending = {a.tool_call_id for a in repo.list_pending_approvals(conversation_id)}
    missing = [c.tool_name for c in calls if c.id not in answered and c.id not in pending]
    assert not missing, f"calls without a TOOL result: {missing}"
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("skill,first,code", [
    ("evidence-qa", _call("no_such.tool", {}, "c1"), "TOOL_NOT_FOUND"),
    ("evidence-qa", _call("research_read.list_evidence", {"bogus": 1}, "c1"), "INVALID_TOOL_ARGUMENTS"),
    # decision.error: research-design cannot regenerate and has no switch for a read tool it lacks
    ("guided-tutor", _call("report_manage.request_regeneration", REGEN, "c1"), "TOOL_NOT_ALLOWED"),
    ("report-critic", _call("report_manage.request_regeneration", dict(REGEN, target_kind="full"), "c1"),
     "FULL_REGEN_NOT_AVAILABLE"),
])
async def test_refused_calls_reply_to_the_model(engine, skill, first, code) -> None:
    model = _Model(skill, [first, FINAL, FINAL])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="继续", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, _Facade())
        if skill == "guided-tutor":
            runtime._forced_skill = lambda turn: ("guided-tutor", "1")
        await runtime.run(accepted.turn.id)
        calls = _assert_every_call_has_result(repo, conversation.id, accepted.turn.id)
    assert calls[0].error_code == code
    seen = "".join(str(m.get("content") or "") for m in model.messages[1])
    assert code in seen, "the refusal must be in the model's next context"
    assert "user_message" not in seen, "Chinese user copy is not model context"
    stored = (calls[0].result_summary or {}).get("error") or {}
    assert stored.get("user_message"), "the tool card gets Chinese copy"


@pytest.mark.asyncio
async def test_calls_after_an_approval_pause_get_not_executed(engine) -> None:
    from mo_api.agents.model_protocol import ModelToolCall
    from mo_api.models.agent import ApprovalDecision, TurnStatus
    from mo_api.tests.unit.test_agent_guards import REWRITE

    batch = AgentModelTurn(tool_calls=[
        ModelToolCall(id="a", name="report_manage.get_quality", arguments={"task_id": "t1"}),
        ModelToolCall(id="b", name="report_manage.rewrite_sentence", arguments=REWRITE),
        ModelToolCall(id="c", name="research_read.list_evidence", arguments={"task_id": "t1"}),
    ])
    model = _Model("report-critic", [batch, FINAL])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="改写", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, _Facade())
        first = await runtime.run(accepted.turn.id)
        calls = _assert_every_call_has_result(repo, conversation.id, accepted.turn.id)
        assert first.status is TurnStatus.WAITING_USER
        assert [c.error_code for c in calls] == [None, None, "NOT_EXECUTED"]
        approval = repo.list_pending_approvals(conversation.id)[-1]
        repo.decide_approval_once(approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="d1")
        second = await runtime.resume(approval.id)
        _assert_every_call_has_result(repo, conversation.id, accepted.turn.id)
    assert second.status is TurnStatus.COMPLETED
    replay = model.messages[-1]
    ids = [tc["id"] for m in replay if m.get("tool_calls") for tc in m["tool_calls"]]
    answered = [m.get("tool_call_id") for m in replay if m.get("role") == "tool"]
    assert ids == answered and len(ids) == 3, "replayed history pairs every call with its result"
