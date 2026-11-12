from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn, _extract_final_envelope
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.registry import AgentToolRegistry
from mo_api.models.notebook import NotebookSettings, StudioRequest
from mo_api.services.notebook_service import NotebookService
from mo_api.services.notebook_studio import StudioService
from mo_api.services.proposal_service import ProposalService
from mo_api.storage.agent_repository import AgentRepository
from mo_api.storage.repro_memory_tables import ReproCheckpointTable, ReproProjectTable, ReproRunTable


_TAIL = "先回答用户这次的问题"


class _Model:
    def __init__(self, *replies, skill_id="notebook-qa"):
        self.replies = iter(replies)
        self.requests = []
        self.options = []
        self.skill_id = skill_id

    async def select_skill(self, messages, skills):
        return self.skill_id, "1"

    async def complete(self, messages, tools, **options):
        self.requests.append(messages)
        self.options.append(options)
        return next(self.replies)


def _runtime(repo, service, model):
    return AgentTurnRuntime(
        repository=repo,
        skills=build_skill_catalog(),
        registry=AgentToolRegistry(),
        model=model,
        evidence_loader=lambda _task: {},
        notebook=service,
    )


def _record_target(session, notebook_id, run_id, description, *, verified):
    project_id = f"project-{run_id}"
    session.add(ReproProjectTable(id=project_id, notebook_id=notebook_id, title="实验", repo_url=""))
    session.add(ReproRunTable(id=run_id, project_id=project_id, status="done"))
    session.add(ReproCheckpointTable(
        run_id=run_id,
        snapshot={
            "verification": {"target_verified": verified, "step_id": "step-1", "description": description},
            "steps": [{
                "id": "step-1",
                "verified": verified,
                "logs": {"stdout": {"path": ".mo/evidence/step-1.stdout.txt", "sha256": "a" * 64}},
            }],
        },
    ))
    session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("kernel_mode", ("off", "on"))
async def test_experiment_rules_follow_frozen_tail_and_keep_citation_gate(engine, tmp_path, monkeypatch, kernel_mode):
    monkeypatch.setenv("MO_AGENT_KERNEL", kernel_mode)
    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("MO_PAPER_TREE", "0")
    long_text = "必须保留的估计条件。" * 50
    model = _Model(
        AgentModelTurn(
            content=f"{long_text}\n已验证结果是 7 毫秒。[S1.1] 不存在的结果是 1 毫秒。[S9.9]",
            response_kind="research",
            length_exception="necessary_conditions",
            claims=[
                {"label": "fact", "text": "已验证结果是 7 毫秒", "evidence_ids": ["S1.1"]},
                {"label": "fact", "text": "不存在的结果是 1 毫秒", "evidence_ids": ["S9.9"]},
            ],
        ),
        AgentModelTurn(content="继续检查计时范围。", response_kind="navigation"),
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation()
        notebook = NotebookService(session)
        notebook.add_text(conversation.id, title="实验日志", text="实测时间 7 毫秒，含查询，不含建索引。")
        notebook.update_settings(conversation.id, NotebookSettings(response_length="shorter"))
        _record_target(session, conversation.id, "run-1", "固定查询上的计时", verified=True)
        _record_target(session, conversation.id, "run-2", "未完成的实验", verified=False)
        _record_target(session, "other-notebook", "run-3", "别人的实验", verified=True)
        first = repo.accept_user_message(conversation.id, content="解释实验结果", idempotency_key="first")
        runtime = _runtime(repo, notebook, model)
        assert (type(runtime).__name__ == "KernelTurnRuntime") is (kernel_mode == "on")
        await runtime.run(first.turn.id)
        notebook.update_settings(conversation.id, NotebookSettings(response_length="longer"))
        second = repo.accept_user_message(conversation.id, content="请展开讲计时条件", idempotency_key="second")
        await _runtime(repo, notebook, model).run(second.turn.id)
        history, _ = repo.page_messages(conversation.id, limit=20)
        first_frozen = repo.get_turn(first.turn.id).continuation["model_context"]["blocks"]
        second_frozen = repo.get_turn(second.turn.id).continuation["model_context"]["blocks"]

    assert model.requests[1][: len(model.requests[0])] == model.requests[0]
    first_tail = [block for block in first_frozen if _TAIL in block]
    assert len(first_tail) == 1 and "150–400" in first_tail[0]
    assert "先核对来源明确给出的量和条件" in first_tail[0]
    assert "逐项代入分子和各自的分母" in first_tail[0]
    assert "结论和缺项说明必须与代入结果一致" in first_tail[0]
    assert "来源已给出点估计或足以算出点估计时，把点估计与区间一起写出" in first_tail[0]
    assert "区分被估计的固定参数与未来批次的样本统计量" in first_tail[0]
    assert "后者在抽样前仍会随样本变化" in first_tail[0]
    assert "一次独立测量不能验证区间覆盖率" in first_tail[0]
    assert "未要求下一步时，回答到含义和适用范围为止，不建议追加数据或实验" in first_tail[0]
    assert "只应用与本题相关的规则" in first_tail[0]
    assert "写一般结论前检查成立条件和边界" in first_tail[0]
    assert "要求单段时不用标题或列表" in first_tail[0]
    assert "固定查询上的计时" in first_tail[0] and "step-1" in first_tail[0]
    assert "未完成的实验" not in first_tail[0] and "别人的实验" not in first_tail[0]
    assert sum(_TAIL in block for block in second_frozen) == 1
    assert any("展开必要的解释" in block for block in second_frozen)
    assert "150–400" not in "\n".join(second_frozen)
    first_reply = history[1]
    assert long_text in first_reply.content
    assert first_reply.meta["answer_length"]["reason"] == "necessary_conditions"
    assert first_reply.meta["claims"][0]["label"] == "fact"
    assert first_reply.meta["claims"][1]["label"] == "pending"
    assert set(first_reply.meta["citations"]) == {"S1.1"}


@pytest.mark.asyncio
@pytest.mark.parametrize("kernel_mode", ("off", "on"))
@pytest.mark.parametrize("thinking", ("auto", "off"))
@pytest.mark.parametrize("skill_id", ("notebook-qa", "evidence-qa"))
async def test_source_based_calculation_uses_reasoning_without_overriding_off(
    engine, tmp_path, monkeypatch, kernel_mode, thinking, skill_id,
):
    monkeypatch.setenv("MO_AGENT_KERNEL", kernel_mode)
    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("MO_PAPER_TREE", "0")
    model = _Model(
        AgentModelTurn(content="已准备好读取材料。", response_kind="navigation"),
        AgentModelTurn(content="先按记录的分子和分母计算。", response_kind="clarification"),
        skill_id=skill_id,
    )
    with Session(engine) as session:
        repo = AgentRepository(session)
        notebook = NotebookService(session)
        cid = repo.create_conversation().id
        notebook.add_text(cid, title="实验记录", text="有效样本 60 个，其中 42 个命中。")
        notebook.update_settings(cid, NotebookSettings(thinking=thinking))
        first = repo.accept_user_message(cid, content="你好，请简单说说你能帮我做什么。", idempotency_key="first")
        await _runtime(repo, notebook, model).run(first.turn.id)
        followup = repo.accept_user_message(cid, content="根据来源计算命中率，并写出分子和分母。", idempotency_key="second")
        await _runtime(repo, notebook, model).run(followup.turn.id)

    assert model.options[0]["need_reasoning"] is False
    assert model.options[1]["need_reasoning"] is (thinking == "auto")
    assert model.options[1]["thinking_level"] == ("high" if thinking == "auto" else "off")


@pytest.mark.asyncio
@pytest.mark.parametrize("kernel_mode", ("off", "on"))
async def test_proposal_request_gets_minimum_experiment_guidance_without_bypassing_stages(
    engine, tmp_path, monkeypatch, kernel_mode,
):
    monkeypatch.setenv("MO_AGENT_KERNEL", kernel_mode)
    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("MO_PAPER_TREE", "0")
    model = _Model(AgentModelTurn(content="先确认对照条件。", response_kind="clarification"))
    with Session(engine) as session:
        repo = AgentRepository(session)
        notebook = NotebookService(session)
        conversation = repo.create_conversation()
        ProposalService(session).create(conversation.id)
        turn = repo.accept_user_message(conversation.id, content="给一个最小实验方案", idempotency_key="first").turn
        await _runtime(repo, notebook, model).run(turn.id)
        assert repo.get_turn(turn.id).skill_id == "proposal-mentor"

    prompt = "\n".join(str(message["content"]) for message in model.requests[0])
    assert prompt.count(_TAIL) == 1
    assert "优先给一个方案" in prompt and "实质取舍" in prompt
    assert "遵循当前开题阶段" in prompt
    assert "experiment_design_required=true" in prompt and "当前阶段允许 proposal.draft_contract" in prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ("study_guide", "principles"))
async def test_studio_explicit_intent_only_changes_task_tail(engine, kind):
    messages = []

    async def complete(prompt):
        messages.append(prompt)
        return "## 观察\n" + "当前已测量的结果只适用于材料给定的环境。" * 16 + "[S1.1][S9.9]"

    with Session(engine) as session:
        notebook_id = AgentRepository(session).create_conversation().id
        notebook = NotebookService(session)
        notebook.add_text(notebook_id, title="材料", text="对照实验包含 A 组和 B 组。")
        studio = StudioService(session)
        normal = studio.start(notebook_id, kind, "了解实验脚本的仓库结构")
        request = StudioRequest(kind=kind, focus="核对实验条件", intent="experiment")
        experiment = studio.start(notebook_id, request.kind, request.focus, intent=request.intent)
        await studio.run(normal.id, complete)
        await studio.run(experiment.id, complete)
        notes = {note.id: note for note in notebook.list_notes(notebook_id)}

    assert notes[experiment.id].status == "ready"
    assert "[S1.1]" in notes[experiment.id].content and "[S9.9]" not in notes[experiment.id].content
    default_head, default_tail = messages[0][1]["content"].split("\n\n任务：", 1)
    experiment_head, experiment_tail = messages[1][1]["content"].split("\n\n任务：", 1)
    assert messages[0][0] == messages[1][0] and default_head == experiment_head
    assert _TAIL not in default_tail and experiment_tail.count(_TAIL) == 1
    for term in ("目标", "条件", "结果", "验证"):
        assert term in experiment_tail


def test_studio_uses_structured_design_unless_user_selects_repository(engine):
    with Session(engine) as session:
        notebook_id = AgentRepository(session).create_conversation().id
        NotebookService(session).add_text(notebook_id, title="材料", text="比较 A 组和 B 组。")
        project = ProposalService(session).create(notebook_id)
        project.state = {
            **project.state,
            "experiment_design": {"schema_version": 1, "objective": "比较 A 组和 B 组"},
        }
        session.add(project)
        session.commit()
        studio = StudioService(session)
        automatic = studio.start(notebook_id, "study_guide", None)
        repository = studio.start(notebook_id, "study_guide", None, intent="repository")
        faq = studio.start(notebook_id, "faq", None)

    assert automatic.meta["experiment_material"] is True
    assert repository.meta["experiment_material"] is False
    assert faq.meta["experiment_material"] is False


def test_short_answer_length_exception_survives_reply_envelope():
    reply = _extract_final_envelope(
        '{"content":"正文","response_kind":"navigation","claims":[],"length_exception":"formulas"}'
    )
    assert reply.length_exception == "formulas"
