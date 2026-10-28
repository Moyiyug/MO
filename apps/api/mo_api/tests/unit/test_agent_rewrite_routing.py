"""Chapter rewrites route to a skill that can regenerate; a forbidden tool is not retried."""

from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import is_pick_continuation, rewrite_intent_skill
from mo_api.models.agent import ApprovalDecision, TurnStatus
from mo_api.storage.agent_repository import AgentRepository
from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _Model, _call, _runtime

ASK = ("把 YOLO 对比那个研究报告的「研究现状」一章改写得更有结论性：直接写出 YOLOv8 比 YOLOv5 "
       "在 COCO 上精度高多少个点、推理快多少百分比，并给出明确的选型结论。")
REGEN_ARGS = {"task_id": "t1", "target_kind": "section", "target_key": "research_landscape",
              "feedback": "更有结论性", "idempotency_key": "k1"}


@pytest.mark.parametrize("text,skill", [
    (ASK, "report-critic"),
    ("重写报告第三章，语气更客观", "report-critic"),
    ("把方法对比这一章的数字修正一下", "report-critic"),
    ("给 YOLO 对比那个研究的报告补一轮论文证据，补完后更新受影响的章节。", "literature-scout"),
])
def test_rewrite_intents_route_to_a_regenerating_skill(text, skill):
    assert rewrite_intent_skill(text) == skill


@pytest.mark.parametrize("text", [
    "这份报告讲了什么？", "帮我新建一个研究任务，对比 hnswlib 和 faiss", "任务现在什么状态", "更新一下任务状态", "",
])
def test_other_messages_are_left_to_the_router(text):
    assert rewrite_intent_skill(text) is None


def test_pick_continuation_detection():
    assert is_pick_continuation("就用「对比 ultralytics（YOLOv8/11）与 YOLOv5 的内部机制（…」这个任务，继续刚才的请求。")
    assert not is_pick_continuation("继续")


class _RouterMustNotRun(_Model):
    async def select_skill(self, messages, skills):  # pragma: no cover - asserted below
        raise AssertionError("deterministic route expected")


@pytest.mark.asyncio
async def test_rewrite_request_skips_llm_router_and_reaches_approval(engine) -> None:
    model = _RouterMustNotRun("task-workflow", [_call("report_manage.request_regeneration", REGEN_ARGS, "c1")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content=ASK, idempotency_key="m1", bound_task_id="t1")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
        turn = repo.get_turn(accepted.turn.id)
    assert turn.skill_id == "report-critic"
    assert outcome.status is TurnStatus.WAITING_USER


@pytest.mark.asyncio
async def test_pick_continuation_keeps_previous_turn_skill(engine) -> None:
    first = AgentModelTurn(content="找到多个同名任务，请选一个。", response_kind="navigation")
    model = _Model("report-critic", [first, _call("report_manage.request_regeneration", REGEN_ARGS, "c1")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        a1 = repo.accept_user_message(conversation.id, content="审阅一下 YOLO 那份报告", idempotency_key="m1")
        runtime = _runtime(session, model, _Facade())
        await runtime.run(a1.turn.id)
        model.skill = "task-workflow"  # what the LLM router chose in the real failure
        a2 = repo.accept_user_message(
            conversation.id, content="就用「YOLO 对比」这个任务，继续刚才的请求。", idempotency_key="m2", bound_task_id="t1"
        )
        outcome = await runtime.run(a2.turn.id)
        turn = repo.get_turn(a2.turn.id)
    assert turn.skill_id == "report-critic"
    assert outcome.status is TurnStatus.WAITING_USER


@pytest.mark.asyncio
async def test_forbidden_tool_switches_skill_once_and_runs_after_approval(engine) -> None:
    model = _Model("task-workflow", [
        _call("report_manage.request_regeneration", REGEN_ARGS, "c1"),
        AgentModelTurn(content="「研究现状」一章已更新。", response_kind="action_receipt"),
    ])
    facade = _Facade()
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="继续", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, facade)
        first = await runtime.run(accepted.turn.id)
        assert first.status is TurnStatus.WAITING_USER
        assert repo.get_turn(accepted.turn.id).skill_id == "report-critic"
        approval = repo.list_pending_approvals(conversation.id)[-1]
        repo.decide_approval_once(approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="d1")
        done = await runtime.resume(approval.id)
    assert done.status is TurnStatus.COMPLETED
    assert [a for a, _ in facade.calls] == ["report_manage.request_regeneration"]


@pytest.mark.asyncio
@pytest.mark.parametrize("second,status", [
    # model repeats the refused tool with no text: fail fast (Chinese failure card), no 2nd call
    (_call("report_manage.request_regeneration", dict(REGEN_ARGS, idempotency_key="k2"), "c2"), TurnStatus.FAILED),
    # model explains (even if it still attaches the call): tool call dropped, answer shown
    (AgentModelTurn(content="这里没法直接改写报告章节，你可以换个说法或到任务页操作。",
                    tool_calls=_call("report_manage.request_regeneration", REGEN_ARGS, "c3").tool_calls),
     TurnStatus.COMPLETED),
])
async def test_forbidden_tool_without_owner_fails_fast(engine, second, status) -> None:
    model = _Model("notebook-qa", [_call("report_manage.request_regeneration", REGEN_ARGS, "c1"), second])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="继续", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, _Facade())
        runtime._switch_skill_for = lambda *a, **k: None  # simulate: no skill may own it
        outcome = await runtime.run(accepted.turn.id)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
    assert outcome.status is status
    assert [c.error_code for c in calls] == ["TOOL_NOT_ALLOWED"], "exactly one refusal"
    assert len(model.messages) == 2


def test_raw_evidence_id_citations_are_removed_from_user_text():
    from mo_api.agents.runtime import scrub_internal_codes

    raw = "YOLO26 延迟 1.7–11.8 ms。[cc3f85d9042e4e6eae28a3b93f336b3d][f36e0e2e4c2f49fa80b6c3c2720945b2] 因此【224322be7b6e4759885efb4402926648, 78f2607bd53f4298a107bf3e70f6b01f】结论成立[S1.2]。"
    out = scrub_internal_codes(raw)
    assert "cc3f85d9" not in out and "224322be" not in out
    assert out == "YOLO26 延迟 1.7–11.8 ms。 因此结论成立[S1.2]。"


def test_tool_not_allowed_names_the_owning_skill_and_has_user_copy():
    from mo_api.agents.policy import tool_not_allowed

    err = tool_not_allowed("task-workflow", "report_manage.request_regeneration", ("report-critic",))
    assert "report-critic" in err.message and "task-workflow" in err.message
    assert "Do not call report_manage.request_regeneration again" in err.resolution
    assert err.retryable is False and err.user_message and "改动" in err.user_message
    lonely = tool_not_allowed("guided-tutor", "x.y")
    assert "No skill" in lonely.message


@pytest.mark.asyncio
async def test_switch_skill_handoff_exposes_the_new_tools_in_the_same_turn(engine, monkeypatch) -> None:
    # legacy skill-gated tool exposure; the kernel path freezes one union array instead (test_stable_prefix)
    monkeypatch.setenv("MO_KERNEL_FROZEN_TOOLS", "off")
    from mo_api.models.agent import TurnStatus
    from mo_api.tests.unit.test_agent_guards import REWRITE, _ToolsModel
    from mo_api.tests.unit.test_agent_notebook_runtime import _Facade, _call, _runtime
    from mo_api.storage.agent_repository import AgentRepository
    from sqlmodel import Session

    model = _ToolsModel("task-workflow", [
        _call("agent.switch_skill", {"skill_id": "report-critic", "reason": "改写章节"}, "s1"),
        _call("report_manage.rewrite_sentence", REWRITE, "w1"),
    ])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="把第三章改写", idempotency_key="m1",
                                            bound_task_id="t1", preferred_skill_id="task-workflow")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
        turn = repo.get_turn(accepted.turn.id)
        calls = repo.list_tool_calls_for_turn(accepted.turn.id)
    assert "agent.switch_skill@1" in model.offered[0]
    assert "report_manage.rewrite_sentence@1" in model.offered[1]
    assert "agent.switch_skill@1" not in model.offered[1], "one handoff per turn"
    assert turn.skill_id == "report-critic" and outcome.status is TurnStatus.WAITING_USER
    assert [c.status.value for c in calls] == ["completed", "waiting_user"]



@pytest.mark.asyncio
@pytest.mark.parametrize("raw,kind", [
    ("今天北京天气我这边查不到——我没有联网查天气的工具，只能帮你处理研究任务和证据相关的事情。", "navigation"),
    ("请告诉我你想研究的具体主题或问题，我就可以直接为你创建研究任务。", "navigation"),
    ("当前这个笔记本助手没有导出 Word 的能力，只能读取和检索报告内容，你可以到报告页导出。", "navigation"),
    ("这个操作我这边做不了：当前工具里没有删除研究任务的接口，可以到任务列表里手动删除。", "navigation"),
    ("明白了，那就先到这里。报告草稿和证据都保留在这个任务里，之后想继续核对某个章节，随时说一声就行。", "navigation"),
    ("向量数据库是一种专门存储高维向量并支持相似度检索的数据库。\n\n- 核心操作是近邻查询，返回距离最近的记录。\n- 索引结构用近似换速度，常见的有 HNSW 和 IVF。", "research"),
    ("YOLOv8 比 YOLOv5 快 30%。", None),
])
async def test_plain_text_replies_are_classified_not_blanked(raw, kind):
    from mo_api.agents.model_protocol import UNCLASSIFIED_REPLY_TEXT, GatewayAgentModelClient
    from mo_api.models.model import ModelAssistantTurn

    class _Gateway:
        async def complete_recipe_with_tools(self, recipe_id, messages, **kwargs):
            return ModelAssistantTurn(content=raw, tool_calls=[])

    turn = await GatewayAgentModelClient(_Gateway()).complete([], [], need_reasoning=False, long_context=False)
    if kind is None:
        assert turn.content == UNCLASSIFIED_REPLY_TEXT, "short unsupported assertion stays blanked"
    else:
        assert turn.response_kind == kind and turn.content != UNCLASSIFIED_REPLY_TEXT
        if kind == "research":
            assert all(c.label.value == "pending" for c in turn.claims)


@pytest.mark.parametrize(
    ("text", "nudge_allowed"),
    [
        ("报告最新一版和上一版相比改了什么？", False),
        ("这一章的证据够吗？", False),
        ("帮我把第二章改得更简洁，有什么问题吗？", True),
        ("挑一下这份报告的毛病", True),
        ("这个任务现在进行到哪一步了？", False),
    ],
)
def test_question_only_requests_never_get_a_nudged_action_card(text: str, nudge_allowed: bool) -> None:
    from mo_api.agents import runtime as rt

    blocked = bool(rt._QUESTION_ONLY.search(text)) and not rt._IMPERATIVE.search(text)
    assert blocked is (not nudge_allowed)



def test_task_workflow_nudge_only_for_new_task_requests() -> None:
    from mo_api.agents import runtime as rt

    intent = rt._NUDGE_INTENT["task-workflow"]
    assert intent.search("帮我新建一个研究任务，比较 hnswlib 和 faiss")
    assert not intent.search("把这个研究任务删掉。")
    assert not intent.search("开始执行这个研究任务吧。")


@pytest.mark.parametrize(
    ("text", "is_attempt"),
    [
        ("ef 调大以后召回会变高，但查询会变慢。", True),
        ("searchKnn 先从最高层入口点贪心往下走", True),
        ("ef_construction 和 ef 有什么区别？", False),
        ("给我个提示", False),
        ("我懂了，跳过", False),
        ("直接告诉我答案", False),
    ],
)
def test_guided_answer_attempt_detection(text: str, is_attempt: bool) -> None:
    from mo_api.agents import runtime as rt

    assert (not rt._GUIDED_NOT_ANSWER.search(text)) is is_attempt
