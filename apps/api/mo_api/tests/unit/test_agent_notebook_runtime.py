"""Runtime: one-sentence actions reach approval, scout follow-up, source/ledger citations."""

from __future__ import annotations

from collections import deque

import pytest
from pydantic import BaseModel
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import AgentToolResult, ApprovalDecision, MessageRole, TurnStatus
from mo_api.models.model import ModelToolCall
from mo_api.services.notebook_service import NotebookService
from mo_api.storage.agent_repository import AgentRepository


class _Facade:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def invoke(self, action, arguments, *, mutation_id=None):
        self.calls.append((action, arguments))
        if action == "research_read.list_evidence":
            return AgentToolResult[dict](
                ok=True,
                data={"items": [{"ref": "E01", "id": "ev-a"}, {"ref": "E02", "id": "ev-b"}]},
                task_id=arguments["task_id"],
                evidence_ids=["ev-a", "ev-b"],
            )
        if action == "research_read.scout_papers":
            return AgentToolResult[dict](
                ok=True,
                data={"status": "ok", "new_evidence_ids": ["ev-new-1", "ev-new-2"]},
                task_id=arguments["task_id"],
                evidence_ids=["ev-new-1", "ev-new-2"],
            )
        return AgentToolResult[dict](ok=True, data={"summary": "ok"}, task_id=arguments.get("task_id"))


class _Model:
    def __init__(self, skill: str, turns: list[object]) -> None:
        self.skill = skill
        self.turns = deque(turns)
        self.messages: list[list[dict]] = []

    async def select_skill(self, messages, skills):
        return self.skill, "1"

    async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
        self.messages.append(messages)
        return self.turns.popleft()


def _runtime(session, model, facade):
    from mo_api.agents.policy import EvidenceDescriptor

    return AgentTurnRuntime(
        repository=AgentRepository(session),
        skills=build_skill_catalog(),
        registry=build_agent_tool_registry(facade),
        model=model,
        evidence_loader=lambda task_id: {
            eid: EvidenceDescriptor(id=eid, task_id=task_id, source_type="paper")
            for eid in ("ev-a", "ev-b", "ev-new-1")
        } if task_id else {},
        notebook=NotebookService(session),
    )


def _call(name: str, arguments: dict, call_id: str) -> AgentModelTurn:
    return AgentModelTurn(tool_calls=[ModelToolCall(id=call_id, name=name, arguments=arguments)])


@pytest.mark.asyncio
async def test_critic_proposal_without_tool_is_nudged_into_approval(engine) -> None:
    critique = AgentModelTurn(
        content="1. 原句「YOLOv8 更快」缺少跑分。section_key=method_comparison。是否需要我改写？",
        response_kind="research",
        claims=[{"task_id": "t1", "label": "pending", "text": "缺跑分"}],
    )
    rewrite = _call(
        "report_manage.rewrite_sentence",
        {
            "task_id": "t1",
            "section_key": "method_comparison",
            "original_sentence": "YOLOv8 更快",
            "rewritten_sentence": "在官方 COCO 基准下 YOLOv8 推理更快（推断）",
            "reason": "缺少跑分",
            "idempotency_key": "k",
        },
        "c1",
    )
    model = _Model("report-critic", [critique, rewrite])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="审阅这份报告", idempotency_key="m1", bound_task_id="t1")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
        approval = repo.list_pending_approvals(conversation.id)
    assert outcome.status is TurnStatus.WAITING_USER
    assert approval, "one sentence must yield an approval card"
    assert [m.role.value for m in messages] == ["user", "assistant"]
    assert "原句" in messages[1].content
    # second model call carries the runtime nudge
    assert any("Runtime notice" in (m.get("content") or "") for m in model.messages[1])


@pytest.mark.asyncio
async def test_navigation_reply_is_not_nudged(engine) -> None:
    model = _Model("task-workflow", [AgentModelTurn(content="任务处于规划中。", response_kind="navigation")])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="任务状态", idempotency_key="m1")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
    assert outcome.status is TurnStatus.COMPLETED
    assert len(model.messages) == 1


@pytest.mark.asyncio
async def test_scout_approval_proposes_section_regeneration(engine) -> None:
    scout = _call(
        "research_read.scout_papers",
        {"task_id": "t1", "gap_query": "缺少 mAP 跑分", "focus_section": "方法对比", "idempotency_key": "k"},
        "c1",
    )
    facade = _Facade()
    model = _Model(
        "literature-scout",
        [scout, AgentModelTurn(content="已补证据并更新方法对比。", response_kind="action_receipt")],
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="补证据", idempotency_key="m1", bound_task_id="t1")
        runtime = _runtime(session, model, facade)
        first = await runtime.run(accepted.turn.id)
        assert first.status is TurnStatus.WAITING_USER
        approval = repo.list_pending_approvals(conversation.id)[-1]
        repo.decide_approval_once(approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="d1")
        second = await runtime.resume(approval.id)
        assert second.status is TurnStatus.WAITING_USER
        pending = repo.list_pending_approvals(conversation.id)[-1]
        call = repo.get_tool_call(pending.tool_call_id)
        assert call.tool_name == "report_manage.request_regeneration"
        assert call.arguments["target_key"] == "method_comparison"
        assert "2 条证据" in call.arguments["feedback"]
        repo.decide_approval_once(pending.id, decision=ApprovalDecision.APPROVE, idempotency_key="d2")
        third = await runtime.resume(pending.id)
    assert third.status is TurnStatus.COMPLETED
    assert [action for action, _ in facade.calls] == [
        "research_read.scout_papers",
        "report_manage.request_regeneration",
    ]


@pytest.mark.asyncio
async def test_source_and_ledger_citations_resolve_to_stable_ids(engine) -> None:
    list_call = _call("research_read.list_evidence", {"task_id": "t1"}, "c1")
    final = AgentModelTurn(
        content="HNSW 适合低延迟 [S1.1]；基准见 [E02, E01]。",
        response_kind="research",
        claims=[
            {"task_id": None, "label": "fact", "text": "HNSW 适合低延迟", "evidence_ids": ["S1.1"]},
            {"task_id": "t1", "label": "fact", "text": "基准", "evidence_ids": ["E02"]},
        ],
    )
    model = _Model("notebook-qa", [list_call, final])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        NotebookService(session).add_text(conversation.id, title="笔记", text="HNSW 适合低延迟检索。")
        accepted = repo.accept_user_message(conversation.id, content="HNSW 适合什么？", idempotency_key="m1", bound_task_id="t1")
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
        system_context = "\n".join(m.get("content") or "" for m in model.messages[0] if m["role"] == "system")
    assert outcome.status is TurnStatus.COMPLETED
    answer = [m for m in messages if m.role is MessageRole.ASSISTANT][-1]
    # ledger refs renumbered in order of appearance; E01 -> ev-b
    assert answer.content == "HNSW 适合低延迟 [S1.1]；基准见 [E01][E02]。"
    assert answer.evidence_ids[:2] == ["ev-b", "ev-a"]
    assert answer.evidence_ids[2].startswith("nbchunk:")
    assert "[S1.1]" in system_context


def test_call_budget_note_and_ambiguous_lookup_helpers() -> None:
    from types import SimpleNamespace

    from mo_api.agents.runtime import _ambiguous_task_lookup, _budget_note

    assert _budget_note(0) is None
    assert "还可调用 2 次" in (_budget_note(3) or "")
    assert "不要再调用任何工具" in (_budget_note(5) or "")
    two = {"data": {"candidates": [{"task_id": "a"}, {"task_id": "b"}]}}
    one = {"data": {"candidates": [{"task_id": "a"}]}}
    assert _ambiguous_task_lookup(SimpleNamespace(tool_name="task_manage.find_tasks", result_summary=two))
    assert not _ambiguous_task_lookup(SimpleNamespace(tool_name="task_manage.find_tasks", result_summary=one))
    assert not _ambiguous_task_lookup(SimpleNamespace(tool_name="report_manage.get_report", result_summary=two))


def test_skill_router_gets_text_transcript_and_tolerates_fenced_json() -> None:
    from mo_api.agents.model_protocol import _json_object, _routing_transcript

    transcript = _routing_transcript(
        [
            {"role": "system", "content": "secret system"},
            {"role": "user", "content": "审阅 YOLO 报告"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "x"}]},
            {"role": "tool", "content": '{"ok": true}'},
            {"role": "assistant", "content": "请选择任务"},
            {"role": "user", "content": "就用最新那份"},
        ]
    )
    assert "secret system" not in transcript and '"ok"' not in transcript
    assert transcript.rstrip().endswith("用户：就用最新那份")
    assert _json_object('```json\n{"skill_id": "a", "skill_version": "1"}\n```') == '{"skill_id": "a", "skill_version": "1"}'


def test_plain_text_clarifying_question_is_kept() -> None:
    from mo_api.agents.model_protocol import _is_clarifying_question

    assert _is_clarifying_question("找到 5 个同名任务，请在卡片里选一个：你想审阅哪一份？")
    assert not _is_clarifying_question("YOLOv5 比 YOLOv8 快 30%。")
    assert not _is_clarifying_question('{"content": "x"}')


def test_path_redaction_spares_chinese_prose_with_slashes() -> None:
    from mo_api.agents.tools.registry import _UNIX_PATH

    assert _UNIX_PATH.sub("[redacted]", "复现难度/可复现性 0.60") == "复现难度/可复现性 0.60"
    assert _UNIX_PATH.sub("[redacted]", "读取 /workspace/x/mo.db 失败") == "读取 [redacted] 失败"
    assert _UNIX_PATH.sub("[redacted]", "推理延迟/FPS、显存占用") == "推理延迟/FPS、显存占用"
    assert _UNIX_PATH.sub("[redacted]", "读取/workspace/x/mo.db失败") == "读取[redacted]失败"
    assert _UNIX_PATH.sub("[redacted]", "path=/home/box/.env") == "path=[redacted]"


@pytest.mark.asyncio
async def test_full_report_regeneration_is_steered_to_a_section_before_approval(engine) -> None:
    full = _call(
        "report_manage.request_regeneration",
        {"task_id": "t1", "target_kind": "full", "feedback": "吸收新证据", "idempotency_key": "k1"},
        "c1",
    )
    section = _call(
        "report_manage.request_regeneration",
        {"task_id": "t1", "target_kind": "section", "target_key": "research_landscape",
         "feedback": "吸收新证据", "idempotency_key": "k2"},
        "c2",
    )
    model = _Model("literature-scout", [full, section])
    facade = _Facade()
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="更新报告", idempotency_key="m1", bound_task_id="t1")
        outcome = await _runtime(session, model, facade).run(accepted.turn.id)
        pending = repo.list_pending_approvals(conversation.id)
        assert outcome.status is TurnStatus.WAITING_USER
        assert len(pending) == 1
        call = repo.get_tool_call(pending[0].tool_call_id)
        assert call.arguments["target_kind"] == "section"
    assert facade.calls == []
    tool_text = "".join(str(m.get("content") or "") for m in model.messages[1])
    assert "FULL_REGEN_NOT_AVAILABLE" in tool_text


@pytest.mark.asyncio
async def test_unclassified_reply_during_task_choice_asks_to_pick(engine) -> None:
    from mo_api.agents.model_protocol import UNCLASSIFIED_REPLY_TEXT

    class _FindFacade(_Facade):
        async def invoke(self, action, arguments, *, mutation_id=None):
            if action == "task_manage.find_tasks":
                return AgentToolResult[dict](
                    ok=True,
                    data={"candidates": [
                        {"task_id": "a" * 32, "title": "YOLO 对比"},
                        {"task_id": "b" * 32, "title": "YOLO 对比"},
                    ]},
                )
            return await super().invoke(action, arguments, mutation_id=mutation_id)

    find = _call("task_manage.find_tasks", {"query": "YOLO 对比"}, "c1")
    model = _Model(
        "report-critic",
        # still unparsable after the one format-repair retry
        [find, *[AgentModelTurn(content=UNCLASSIFIED_REPLY_TEXT, response_kind="clarification")] * 2],
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(conversation.id, content="审阅 YOLO 对比的报告", idempotency_key="m1")
        outcome = await _runtime(session, model, _FindFacade()).run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
    assert outcome.status is TurnStatus.COMPLETED
    final = [m for m in messages if m.role is MessageRole.ASSISTANT][-1].content
    assert "候选卡" in final and "2 个" in final
    assert UNCLASSIFIED_REPLY_TEXT not in final


def _before_user(messages: list[dict]) -> str:
    user_at = next(index for index, message in enumerate(messages) if message["role"] == "user")
    return messages[user_at - 1]["content"]


@pytest.mark.asyncio
async def test_chat_reuses_frozen_lens_block_after_settings_change(engine) -> None:
    from mo_api.models.notebook import NotebookSettingsPatch
    from mo_api.services.notebook_service import NotebookService

    class _SwitchFacade(_Facade):
        def __init__(self, notebook_id: str) -> None:
            super().__init__()
            self.notebook_id = notebook_id

        async def invoke(self, action, arguments, *, mutation_id=None):
            with Session(engine) as session:
                NotebookService(session).patch_settings(
                    self.notebook_id,
                    NotebookSettingsPatch(lens="engineering", expected_revision=1),
                )
            return AgentToolResult[dict](ok=True, data={"items": []})

    find = _call("task_manage.find_tasks", {"query": "队列"}, "c1")
    answer = AgentModelTurn(content="先看容量上限。", response_kind="navigation")
    model = _Model("notebook-qa", [find, answer])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="lens")
        NotebookService(session).patch_settings(
            conversation.id, NotebookSettingsPatch(lens="implementation", expected_revision=0)
        )
        accepted = repo.accept_user_message(
            conversation.id,
            content="解释 push 的返回值",
            idempotency_key="m1",
            preferred_skill_id="notebook-qa",
        )
        outcome = await _runtime(session, model, _SwitchFacade(conversation.id)).run(accepted.turn.id)
        stored_blocks = repo.get_turn(accepted.turn.id).continuation["model_context"]["blocks"]
    assert outcome.status is TurnStatus.COMPLETED
    assert len(model.messages) == 2
    first = _before_user(model.messages[0])
    second = _before_user(model.messages[1])
    assert first == second == stored_blocks[-1]
    assert "调用顺序与分支边界" in first
    assert "本轮明确要求的内容、讲法和长度优先于关注视角" in first
    assert "模块分工和设计取舍" not in first
    assert "调用顺序与分支边界" not in model.messages[0][0]["content"]

    restart = _Model("notebook-qa", [AgentModelTurn(content="仍按原视角。", response_kind="navigation")])
    with Session(engine) as session:
        outcome = await _runtime(session, restart, _Facade()).run(accepted.turn.id)
    assert outcome.status is TurnStatus.COMPLETED
    assert _before_user(restart.messages[0]) == first


@pytest.mark.asyncio
async def test_illegal_snapshot_stops_before_any_model_call(engine) -> None:
    class _CountingModel(_Model):
        def __init__(self) -> None:
            super().__init__("notebook-qa", [])
            self.calls = 0

        async def select_skill(self, messages, skills):
            self.calls += 1
            return await super().select_skill(messages, skills)

        async def complete(self, messages, tools, *, need_reasoning, long_context, tool_choice="auto"):
            self.calls += 1
            return await super().complete(messages, tools, need_reasoning=need_reasoning, long_context=long_context)

    model = _CountingModel()
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="bad")
        accepted = repo.accept_user_message(conversation.id, content="看一下", idempotency_key="m1")
        repo.update_turn_continuation(
            accepted.turn.id, {"preference_snapshot": {"schema_version": 2, "lens": "balanced"}}
        )
        before = repo.get_turn(accepted.turn.id).continuation["preference_snapshot"]
        outcome = await _runtime(session, model, _Facade()).run(accepted.turn.id)
        after = repo.get_turn(accepted.turn.id).continuation["preference_snapshot"]
    assert outcome.status is TurnStatus.FAILED
    assert outcome.error_code == "PREFERENCE_SNAPSHOT_UNSUPPORTED"
    assert model.calls == 0
    assert after == before


@pytest.mark.asyncio
async def test_unsupported_snapshot_blocks_approved_tool_before_invoke(engine):
    from mo_api.agents.runtime import AgentTurnRuntime
    from mo_api.models.model import ModelAssistantTurn
    from mo_api.tests.unit.test_agent_runtime import _ScriptedModel, _accepted, _registry

    calls: list[str] = []
    model = _ScriptedModel([
        ModelAssistantTurn(tool_calls=[ModelToolCall(
            id="fake-call", name="task_manage.get_task", arguments={"task_id": "offline-task"},
        )]),
    ])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted = _accepted(repo)
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(risk="high", counter=calls),
            model=model,
            evidence_loader=lambda task_id: {},
        )
        assert (await runtime.run(accepted.turn.id)).status is TurnStatus.WAITING_USER
        approval = repo.list_pending_approvals(conversation.id)[0]
        raw = {"schema_version": 2, "lens": "balanced"}
        repo.update_turn_continuation(accepted.turn.id, {"preference_snapshot": raw})
        decided, _won = repo.decide_approval_once(
            approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="approve-once",
        )
        before = (model.select_calls, model.complete_calls)
        events_before = len(repo.list_events_since(conversation.id, 0))
        outcome = await runtime.resume(approval.id)
        again = await runtime.resume(approval.id)
        saved = repo.get_turn(accepted.turn.id)
        from mo_api.storage.agent_tables import AgentApprovalTable

        stored_approval = repo.get_approval(approval.id)
        approval_row = session.get(AgentApprovalTable, approval.id)
        stored_call = repo.get_tool_call(approval.tool_call_id)
        conversation_row = repo.get_conversation(conversation.id)
        events = repo.list_events_since(conversation.id, 0)
        failed_events = [event for event in events if event.event_type.value == "turn.failed"]
        messages, _cursor = repo.page_messages(conversation.id, limit=20)
        tool_messages = [
            message for message in messages
            if message.role is MessageRole.TOOL and message.tool_call_id == stored_call.id
        ]
        restarted = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=_registry(risk="high", counter=calls),
            model=model,
            evidence_loader=lambda task_id: {},
        )
        await restarted.resume(approval.id)
        failed_after_restart = [
            event for event in repo.list_events_since(conversation.id, 0)
            if event.event_type.value == "turn.failed"
        ]
    assert outcome.status is TurnStatus.FAILED
    assert outcome.error_code == "PREFERENCE_SNAPSHOT_UNSUPPORTED"
    assert calls == [], calls
    assert again.status is TurnStatus.FAILED
    assert again.error_code == outcome.error_code
    assert (model.select_calls, model.complete_calls) == before
    assert saved.continuation["preference_snapshot"] == raw
    assert stored_call.status.value == "failed"
    assert stored_call.error_code == "PREFERENCE_SNAPSHOT_UNSUPPORTED"
    assert stored_approval.status.value == "approved"
    assert approval_row is not None
    assert approval_row.decision_idempotency_key == "approve-once"
    assert approval_row.status == "approved"
    assert conversation_row.active_turn_id is None
    assert conversation_row.status.value == "failed"
    assert len(failed_events) == 1
    assert len(events) == events_before + 1
    assert tool_messages == []
    assert len(failed_after_restart) == 1
    assert calls == []
    print(
        "PREFERENCE_SNAPSHOT_UNSUPPORTED tool-call delta 0 "
        "model select/complete delta 0 approval still approved "
        "no second failure event on repeat resume or restart"
    )


def _waiting_high_risk(repo, model, calls):
    from mo_api.agents.runtime import AgentTurnRuntime
    from mo_api.tests.unit.test_agent_runtime import _accepted, _registry

    conversation, accepted = _accepted(repo)
    runtime = AgentTurnRuntime(
        repository=repo,
        skills=build_skill_catalog(),
        registry=_registry(risk="high", counter=calls),
        model=model,
        evidence_loader=lambda task_id: {},
    )
    return conversation, accepted, runtime


@pytest.mark.asyncio
async def test_legal_approval_executes_the_tool_once(engine):
    from mo_api.models.model import ModelAssistantTurn
    from mo_api.tests.unit.test_agent_runtime import _ScriptedModel, _accepted, _registry

    calls: list[str] = []
    model = _ScriptedModel([
        ModelAssistantTurn(tool_calls=[ModelToolCall(
            id="legal-call", name="task_manage.get_task", arguments={"task_id": "offline-task"},
        )]),
        AgentModelTurn(content="已读取。", response_kind="navigation"),
    ])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted, runtime = _waiting_high_risk(repo, model, calls)
        assert (await runtime.run(accepted.turn.id)).status is TurnStatus.WAITING_USER
        approval = repo.list_pending_approvals(conversation.id)[0]
        repo.decide_approval_once(
            approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="approve-legal",
        )
        await runtime.resume(approval.id)
        await runtime.resume(approval.id)
    assert calls == ["offline-task"]
    print("one execution for a legal approval")


@pytest.mark.asyncio
async def test_comment_free_rejection_does_not_call_the_model(engine):
    from mo_api.models.model import ModelAssistantTurn
    from mo_api.tests.unit.test_agent_runtime import _ScriptedModel, _accepted, _registry

    calls: list[str] = []
    model = _ScriptedModel([
        ModelAssistantTurn(tool_calls=[ModelToolCall(
            id="reject-call", name="task_manage.get_task", arguments={"task_id": "offline-task"},
        )]),
    ])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted, runtime = _waiting_high_risk(repo, model, calls)
        assert (await runtime.run(accepted.turn.id)).status is TurnStatus.WAITING_USER
        approval = repo.list_pending_approvals(conversation.id)[0]
        repo.decide_approval_once(
            approval.id, decision=ApprovalDecision.REJECT, idempotency_key="reject-plain",
        )
        before = (model.select_calls, model.complete_calls)
        await runtime.resume(approval.id)
        assert (model.select_calls, model.complete_calls) == before
    assert calls == []
    print("no model call for a comment-free rejection")


@pytest.mark.asyncio
async def test_unknown_running_call_is_not_rewritten(engine):
    from mo_api.models.model import ModelAssistantTurn
    from mo_api.storage.agent_tables import AgentToolCallTable
    from mo_api.tests.unit.test_agent_runtime import _ScriptedModel, _accepted, _registry

    calls: list[str] = []
    model = _ScriptedModel([
        ModelAssistantTurn(tool_calls=[ModelToolCall(
            id="running-call", name="task_manage.get_task", arguments={"task_id": "offline-task"},
        )]),
    ])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation, accepted, runtime = _waiting_high_risk(repo, model, calls)
        assert (await runtime.run(accepted.turn.id)).status is TurnStatus.WAITING_USER
        approval = repo.list_pending_approvals(conversation.id)[0]
        repo.update_turn_continuation(
            accepted.turn.id, {"preference_snapshot": {"schema_version": 2, "lens": "balanced"}},
        )
        repo.decide_approval_once(
            approval.id, decision=ApprovalDecision.APPROVE, idempotency_key="approve-running",
        )
        row = session.get(AgentToolCallTable, approval.tool_call_id)
        assert row is not None
        row.status = "running"
        session.add(row)
        session.commit()
        await runtime.resume(approval.id)
        stored = repo.get_tool_call(approval.tool_call_id)
        turn = repo.get_turn(accepted.turn.id)
    assert stored.status.value == "running"
    assert turn.status is TurnStatus.WAITING_USER
    assert calls == []
    print("no rewrite of an unknown in-flight call")


class _NotebookSources:
    def ref_to_evidence(self, conversation_id: str) -> dict[str, str]:
        return {"S1.1": "nbchunk:s1-1"}

    def enabled_task_ids(self, conversation_id: str) -> list[str]:
        return []


@pytest.mark.asyncio
async def test_reproduction_success_without_run_log_is_not_shown(engine) -> None:
    from mo_api.agents.policy import AgentResearchClaim
    from mo_api.agents.runtime import AgentTurnRuntime
    from mo_api.models.enums import ClaimLabel

    model = _Model("evidence-qa", [AgentModelTurn(
        content="已经复现成功 [S1.1]。",
        response_kind="research",
        claims=[AgentResearchClaim(
            task_id="",
            label=ClaimLabel.FACT,
            text="已经复现成功",
            evidence_ids=["S1.1"],
            claims_reproduction_success=True,
        )],
    )])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(
            conversation.id, content="检查结果", idempotency_key="m-runlog",
        )
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=build_agent_tool_registry(_Facade()),
            model=model,
            evidence_loader=lambda task_id: {},
            notebook=_NotebookSources(),
        )
        outcome = await runtime.run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
    assistant = [item.content for item in messages if item.role is MessageRole.ASSISTANT]
    assert assistant == [], assistant
    assert outcome.status is TurnStatus.FAILED
    assert outcome.error_code == "RUN_LOG_REQUIRED"
    print("final run log refused sentence_persisted=False")


@pytest.mark.asyncio
async def test_pending_gap_without_reproduction_flag_is_shown(engine) -> None:
    from mo_api.agents.policy import AgentResearchClaim
    from mo_api.agents.runtime import AgentTurnRuntime
    from mo_api.models.enums import ClaimLabel

    model = _Model("evidence-qa", [AgentModelTurn(
        content="这里资料不足 [S1.1]，还不能下结论。",
        response_kind="research",
        claims=[AgentResearchClaim(
            task_id="",
            label=ClaimLabel.PENDING,
            text="资料不足",
            evidence_ids=["S1.1"],
            claims_reproduction_success=False,
        )],
    )])
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="x")
        accepted = repo.accept_user_message(
            conversation.id, content="检查缺口", idempotency_key="m-gap",
        )
        runtime = AgentTurnRuntime(
            repository=repo,
            skills=build_skill_catalog(),
            registry=build_agent_tool_registry(_Facade()),
            model=model,
            evidence_loader=lambda task_id: {},
            notebook=_NotebookSources(),
        )
        outcome = await runtime.run(accepted.turn.id)
        messages, _ = repo.page_messages(conversation.id, limit=20)
    assert outcome.status is TurnStatus.COMPLETED
    assert any("资料不足" in (item.content or "") for item in messages)
    print("pending gap without reproduction flag is shown")
