from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.agents.guards import TurnToolGuard, signature
from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.models.agent import ToolCallStatus, TurnStatus
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _Model, _call, _runtime


def _c(seq, name, args=None, status=ToolCallStatus.COMPLETED, code=None):
    return SimpleNamespace(call_seq=seq, tool_name=name, arguments=args or {}, status=status, error_code=code)


def _refused(seq, name, args=None, code="TOOL_NOT_ALLOWED"):
    return _c(seq, name, args, ToolCallStatus.FAILED, code)


def test_signature_ignores_key_order_and_idempotency():
    assert signature("t", {"a": 1, "b": 2, "idempotency_key": "x"}) == signature("t", {"b": 2, "a": 1})


def test_two_refusals_in_a_row_force_an_answer():
    guard = TurnToolGuard.from_calls([_refused(1, "a"), _refused(2, "b", code="TOOL_NOT_FOUND")])
    assert guard.force_answer() and guard.productive == 0 and guard.mistakes == 2


def test_an_unrelated_call_resets_the_mistake_streak():
    guard = TurnToolGuard.from_calls([_refused(1, "a"), _c(2, "ok"), _refused(3, "b")])
    assert guard.force_answer() is None and guard.mistake_streak == 1
    assert guard.productive == 1


def test_same_failed_signature_is_refused_then_forces():
    guard = TurnToolGuard.from_calls([_refused(1, "a", {"x": 1}), _c(2, "ok"), _refused(3, "a", {"x": 1})])
    assert guard.force_answer() is None
    assert guard.check("a", {"x": 1}).code == "REPEATED_TOOL_CALL"
    third = TurnToolGuard.from_calls([_refused(1, "a", {"x": 1}), _c(2, "ok"), _refused(3, "a", {"x": 1}),
                                      _c(4, "ok"), _refused(5, "a", {"x": 1})])
    assert third.force_answer() is not None
    assert guard.check("a", {"x": 2}) is None


def test_identical_successes_get_a_reminder_then_a_refusal():
    one = TurnToolGuard.from_calls([_c(1, "s", {"q": "hnsw"})])
    assert one.reminder() is None and one.check("s", {"q": "hnsw"}) is None
    two = TurnToolGuard.from_calls([_c(1, "s", {"q": "hnsw"}), _c(2, "s", {"q": "hnsw"})])
    assert "identical arguments 2 times" in two.reminder()
    assert two.check("s", {"q": "hnsw"}).code == "REPEATED_TOOL_CALL"
    assert two.check("s", {"q": "ivf"}) is None
    broken = TurnToolGuard.from_calls([_c(1, "s", {"q": "hnsw"}), _c(2, "o"), _c(3, "s", {"q": "hnsw"})])
    assert broken.reminder() is None


def test_neutral_results_do_not_count():
    guard = TurnToolGuard.from_calls([_refused(1, "a", code="NOT_EXECUTED"), _c(2, "b", status=ToolCallStatus.PROPOSED)])
    assert (guard.productive, guard.mistakes) == (0, 0)


class _ToolsModel(_Model):
    def __init__(self, skill, turns):
        super().__init__(skill, turns)
        self.offered: list[list[str]] = []
        self.choices: list[str] = []

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.offered.append([t.qualified_name for t in tools])
        self.choices.append(tool_choice)
        return await super().complete(messages, tools, need_reasoning=need_reasoning, long_context=long_context)


REWRITE = {"task_id": "t1", "section_key": "method_comparison", "original_sentence": "YOLOv8 更快",
           "rewritten_sentence": "在 COCO 基准下 YOLOv8 推理更快（推断）", "reason": "缺跑分", "idempotency_key": "k"}


async def _run(engine, model, content="把方法对比改写得更明确"):
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content=content, idempotency_key="m1", bound_task_id="t1")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
        approvals = repo.list_pending_approvals(conversation.id)
    return outcome, calls, approvals


@pytest.mark.asyncio
async def test_two_refusals_turn_tools_off(engine) -> None:
    model = _ToolsModel("report-critic", [
        _call("no_such.tool", {}, "c1"),
        _call("no_such.other", {}, "c2"),
        AgentModelTurn(content="这里暂时做不到，我先说明一下原因。", response_kind="navigation"),
    ])
    outcome, calls, _ = await _run(engine, model)
    assert outcome.status is TurnStatus.COMPLETED
    # 670cd1d (dsh cache prefix): schemas stay identical, tools are turned off via tool_choice
    assert model.choices[2] == "none", "after two refusals in a row the model must answer"
    assert model.offered[2] == model.offered[0]


@pytest.mark.asyncio
async def test_mistakes_do_not_eat_the_useful_budget(engine) -> None:
    turns = []
    for i in range(3):
        turns += [_call("no_such.tool", {"i": i}, f"bad{i}"),
                  _call("report_manage.get_quality", {"task_id": "t1", "n": i} if False else {"task_id": "t1"}, f"q{i}")]
    turns[3] = _call("report_manage.get_report", {"task_id": "t1"}, "r1")
    turns += [_call("research_read.list_evidence", {"task_id": "t1"}, "e1"),
              _call("report_manage.rewrite_sentence", REWRITE, "w1")]
    model = _ToolsModel("report-critic", turns)
    outcome, calls, approvals = await _run(engine, model)
    assert len(calls) == 8, [c.tool_name for c in calls]
    assert outcome.status is TurnStatus.WAITING_USER and approvals, (
        "3 mistakes + 4 reads still leave room for the approval call (old rule failed at 6 proposals)"
    )


@pytest.mark.asyncio
async def test_identical_search_is_reminded_then_refused(engine) -> None:
    search = {"task_id": "t1"}
    model = _ToolsModel("report-critic", [
        _call("research_read.list_evidence", search, "s1"),
        _call("research_read.list_evidence", search, "s2"),
        _call("research_read.list_evidence", search, "s3"),
        AgentModelTurn(content="根据已有证据，结论如下。", response_kind="navigation"),
    ])
    outcome, calls, _ = await _run(engine, model, content="这些证据说明了什么")
    assert [c.error_code for c in calls] == [None, None, "REPEATED_TOOL_CALL"]
    seen = " ".join(str(m.get("content") or "") for m in model.messages[2])
    assert "identical arguments 2 times" in seen
    assert model.choices[3] == "none"


@pytest.mark.asyncio
async def test_prompt_mentions_regeneration_only_when_the_skill_can_regenerate(engine, monkeypatch) -> None:
    # legacy skill-gated tool exposure; the kernel path freezes one union array instead (test_stable_prefix)
    monkeypatch.setenv("MO_KERNEL_FROZEN_TOOLS", "off")
    final = AgentModelTurn(content="任务处于规划中。", response_kind="navigation")
    workflow = _ToolsModel("task-workflow", [final])
    await _run(engine, workflow, content="任务状态如何")
    system = " ".join(m.get("content") or "" for m in workflow.messages[0] if m["role"] == "system")
    # 670cd1d froze the system head across skills (cache prefix); skill gating is by tools
    assert not any("request_regeneration" in t for t in workflow.offered[0])
    critic = _ToolsModel("report-critic", [AgentModelTurn(content="报告整体不错。", response_kind="navigation")])
    await _run(engine, critic, content="评一下这份报告")
    system = " ".join(m.get("content") or "" for m in critic.messages[0] if m["role"] == "system")
    assert "regeneration comes back blocked" in system


def test_user_rejection_starts_a_fresh_useful_budget():
    calls = [_c(i, f"r{i}") for i in range(1, 4)] + [_c(4, "w", {"a": 1}, ToolCallStatus.REJECTED, "USER_REJECTED")]
    guard = TurnToolGuard.from_calls(calls + [_c(5, "r5")])
    assert guard.productive == 1
    assert guard.check("w", {"a": 1}).code == "REPEATED_TOOL_CALL"


def test_a_plan_replanned_in_this_turn_is_not_self_approved():
    """Eval x01: '去掉一步重新规划' → request_replan, then the model approved its own new plan."""
    guard = TurnToolGuard.from_calls([_c(1, "plan_manage.get_plan"), _c(2, "plan_manage.request_replan", {"task_id": "t"})])
    refusal = guard.check("plan_manage.approve_plan", {"task_id": "t"})
    assert refusal is not None and refusal.code == "PLAN_REVIEW_REQUIRED"
    # a plain approval request (no replan in this turn) is untouched
    assert TurnToolGuard.from_calls([_c(1, "plan_manage.get_plan")]).check("plan_manage.approve_plan", {"task_id": "t"}) is None
    # a replan that only waits for its approval card does not count as done
    waiting = TurnToolGuard.from_calls([_c(1, "plan_manage.request_replan", status=ToolCallStatus.WAITING_USER)])
    assert waiting.check("plan_manage.approve_plan", {"task_id": "t"}) is None


def test_held_off_tools_only_when_every_mention_is_negated():
    from mo_api.agents.runtime import held_off_tools

    regen = {"report_manage.request_regeneration", "report_manage.rewrite_sentence"}
    assert regen <= held_off_tools("先别重新生成，先说说哪里有问题")
    assert regen <= held_off_tools("先别真的改，告诉我你会怎么改")
    assert held_off_tools("不要去搜新论文，就用现有证据回答") == {"research_read.scout_papers"}
    assert "plan_manage.approve_plan" in held_off_tools("计划先别批准，我再看看")
    assert not held_off_tools("不用改代码，直接帮我把第3章重写")
    assert not held_off_tools("不要改结论，只润色语言")
    assert not held_off_tools("把第3章重写得更具体")
    assert not held_off_tools("别人怎么评价这个方法的区别")
