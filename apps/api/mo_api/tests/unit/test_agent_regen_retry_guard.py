"""After a blocked regeneration the agent explains first and never re-proposes the same request."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import regeneration_retry_refusal
from mo_api.models.agent import AgentToolError, AgentToolResult, ApprovalDecision, MessageRole, TurnStatus
from mo_api.models.model import ModelToolCall
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _Model, _runtime

REGEN = "report_manage.request_regeneration"
ARGS = {"task_id": "t1", "target_kind": "section", "target_key": "research_landscape",
        "feedback": "吸收新证据并补引用", "idempotency_key": "k1", "base_version": 2}
EXPLAIN = "上一次改写被证据核对拦下：没有证据支撑的句子太多，报告没变。这次只改有证据支撑的两句，其余不动。"
NARROW = dict(ARGS, idempotency_key="k2", feedback="只改有证据支撑的两句：补上 YOLO26 引用，其余句子保持原样。")


def _stop(code, args=ARGS, cid="old"):
    return SimpleNamespace(id=cid, tool_name=REGEN, arguments=args, error_code=code)


def _refuse(prior, args, content, approval=True):
    return regeneration_retry_refusal(prior, current_call_id="new", tool_name=REGEN, arguments=args,
                                      content=content, requires_approval=approval)


def test_identical_retry_after_gate_block_is_refused_even_with_new_key():
    err = _refuse([_stop("REPORT_EVIDENCE_GATE_BLOCKED")], dict(ARGS, idempotency_key="k9", base_version=3), EXPLAIN)
    assert err is not None and err.code == "REGEN_RETRY_IDENTICAL"
    assert "NARROWED" in err.resolution and "scout_papers" in err.resolution


def test_narrowed_retry_needs_a_chinese_explanation():
    prior = [_stop("REPORT_EVIDENCE_GATE_BLOCKED")]
    assert _refuse(prior, NARROW, "").code == "REGEN_RETRY_NEEDS_EXPLANATION"
    assert _refuse(prior, NARROW, '{"content": "x"}').code == "REGEN_RETRY_NEEDS_EXPLANATION"
    assert _refuse(prior, NARROW, EXPLAIN) is None


def test_second_gate_block_stops_further_retries():
    prior = [_stop("REPORT_EVIDENCE_GATE_BLOCKED"), _stop("REPORT_EVIDENCE_GATE_BLOCKED", NARROW, "old2")]
    other = dict(ARGS, idempotency_key="k3", feedback="只补一处引用，其余不改。")
    assert _refuse(prior, other, EXPLAIN).code == "REGEN_RETRY_LIMIT"


@pytest.mark.parametrize("code", ["REPORT_BUDGET_EXHAUSTED", "REPORT_BUDGET_UNAVAILABLE"])
def test_budget_stop_refuses_any_regeneration(code):
    assert _refuse([_stop(code)], NARROW, EXPLAIN).code == "REGEN_RETRY_NOT_USEFUL"


def test_scout_after_block_only_needs_the_explanation():
    prior = [_stop("REPORT_EVIDENCE_GATE_BLOCKED")]
    kw = dict(current_call_id="new", tool_name="research_read.scout_papers",
              arguments={"task_id": "t1", "gap_query": "x"}, requires_approval=True)
    assert regeneration_retry_refusal(prior, content="", **kw).code == "REGEN_RETRY_NEEDS_EXPLANATION"
    assert regeneration_retry_refusal(prior, content=EXPLAIN, **kw) is None


def test_no_prior_stop_or_no_approval_is_untouched():
    assert _refuse([], ARGS, "") is None
    assert _refuse([_stop("REPORT_EVIDENCE_GATE_BLOCKED")], ARGS, "", approval=False) is None
    assert _refuse([_stop("VERSION_CONFLICT")], ARGS, "") is None
    other_task = dict(NARROW, task_id="t2")
    assert _refuse([_stop("REPORT_BUDGET_EXHAUSTED")], other_task, EXPLAIN) is None


class _GateFacade(_Facade):
    async def invoke(self, action, arguments, *, mutation_id=None):
        if action == REGEN:
            self.calls.append((action, arguments))
            return AgentToolResult[dict](
                ok=False, task_id="t1",
                error=AgentToolError(code="REPORT_EVIDENCE_GATE_BLOCKED", message="证据核对没有通过",
                                     resolution="先补证据或收窄要求", retryable=False),
            )
        return await super().invoke(action, arguments, mutation_id=mutation_id)


def _tool(args, cid, content=None):
    return AgentModelTurn(content=content, tool_calls=[ModelToolCall(id=cid, name=REGEN, arguments=args)])


@pytest.mark.asyncio
async def test_runtime_refuses_identical_retry_then_shows_explanation_before_narrowed_card(engine) -> None:
    model = _Model("literature-scout", [
        _tool(ARGS, "c1"),                               # first card
        _tool(dict(ARGS, idempotency_key="k9"), "c2"),   # blind identical retry -> refused
        _tool(NARROW, "c3"),                             # changed, but no explanation -> refused
        _tool(NARROW, "c4", content=EXPLAIN),            # explanation + narrowed -> card
    ])
    facade = _GateFacade()
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="更新研究现状", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, facade)
        first = await runtime.run(accepted.turn.id)
        approval = repo.list_pending_approvals(conversation.id)[-1]
        repo.decide_approval_once(approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="d1")
        second = await runtime.resume(approval.id)
        pending = repo.list_pending_approvals(conversation.id)
        messages, _ = repo.page_messages(conversation.id, limit=50)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
    assert first.status is TurnStatus.WAITING_USER and second.status is TurnStatus.WAITING_USER, second.error_code
    assert len(facade.calls) == 1, "the blocked request ran once; no identical rerun"
    assert [c.error_code for c in calls][:3] == ["REPORT_EVIDENCE_GATE_BLOCKED", "REGEN_RETRY_IDENTICAL",
                                                 "REGEN_RETRY_NEEDS_EXPLANATION"]
    card_call = next(c for c in calls if c.id == pending[-1].tool_call_id)
    assert card_call.arguments["feedback"] == NARROW["feedback"]
    assistant = [m for m in messages if m.role is MessageRole.ASSISTANT]
    assert assistant and "证据核对" in assistant[-1].content, "explanation is shown before the new card"


@pytest.mark.asyncio
async def test_runtime_stops_offering_tools_after_budget_stop(engine) -> None:
    class _BudgetFacade(_Facade):
        async def invoke(self, action, arguments, *, mutation_id=None):
            self.calls.append((action, arguments))
            return AgentToolResult[dict](ok=False, task_id="t1", error=AgentToolError(
                code="REPORT_BUDGET_EXHAUSTED", message="预算用完", resolution="批准新预算", retryable=False))

    final = AgentModelTurn(content="报告生成预算已用完，这次没有改动。你想稍后再试、批准新预算，还是换个任务？",
                           response_kind="navigation")
    model = _Model("literature-scout", [_tool(ARGS, "c1"), _tool(NARROW, "c2", content=EXPLAIN), final])
    facade = _BudgetFacade()
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="更新研究现状", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, facade)
        await runtime.run(accepted.turn.id)
        approval = repo.list_pending_approvals(conversation.id)[-1]
        repo.decide_approval_once(approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="d1")
        outcome = await runtime.resume(approval.id)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
    assert outcome.status is TurnStatus.COMPLETED
    assert len(facade.calls) == 1
    assert calls[-1].error_code == "REGEN_RETRY_NOT_USEFUL"
    assert len(model.messages) == 3 and model.messages  # final reply produced without tools
