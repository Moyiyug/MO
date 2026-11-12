from __future__ import annotations

import pytest
from sqlmodel import Session

from mo_api.agents.model_protocol import AgentModelTurn
from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.agents.skills.catalog import build_skill_catalog
from mo_api.agents.tools.domain_tools import build_agent_tool_registry
from mo_api.models.agent import MessageRole, ToolCallStatus, TurnStatus
from mo_api.models.experiment_design import ExperimentDesign
from mo_api.services.agent_research_facade import AgentDomainServiceFacade
from mo_api.services.notebook_ingest import parse_upload
from mo_api.services.notebook_service import NotebookService
from mo_api.services.proposal_service import ProposalService
from mo_api.storage.agent_repository import AgentRepository


_PLAN = "建议按这个已确认的实验方案执行并记录实验结果。"


class _Model:
    def __init__(self, replies):
        self.replies = iter(replies)

    async def complete(self, messages, tools, **options):
        return next(self.replies)


def _reply(*calls):
    return AgentModelTurn(content=_PLAN, response_kind="clarification", tool_calls=list(calls))


def _draft(candidate=None, *, call_id="draft", **fields):
    return {
        "id": call_id,
        "name": "proposal.draft_contract",
        "arguments": {"experiment_design_required": True, "experiment_design": candidate, **fields},
    }


def _ask_frontier():
    return {
        "id": "questions",
        "name": "proposal.ask_frontier",
        "arguments": {"questions": [{"question": "比较多大的底库？", "recommended_answer": "2200 条"}]},
    }


async def _run_turn(session, notebook, cid, replies):
    repo = AgentRepository(session)
    turn = repo.accept_user_message(cid, content="请设计一个最小检索实验", idempotency_key="turn").turn
    runtime = AgentTurnRuntime(
        repository=repo,
        skills=build_skill_catalog(),
        registry=build_agent_tool_registry(AgentDomainServiceFacade(session=session, execution_service=None)),
        model=_Model(replies),
        evidence_loader=lambda _task: {},
        notebook=notebook,
    )
    outcome = await runtime.run(turn.id)
    assert outcome.status == TurnStatus.COMPLETED
    history, _ = repo.page_messages(cid, limit=20)
    replies = [message.content for message in history if message.role == MessageRole.ASSISTANT]
    return replies, repo.list_tool_calls_for_turn(turn.id)


@pytest.fixture
def proposal(engine, monkeypatch, tmp_path):
    monkeypatch.setenv("MO_PAPER_TREE", "0")
    monkeypatch.setenv("MO_AGENT_KERNEL", "off")
    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path / "sessions"))
    with Session(engine) as session:
        cid = AgentRepository(session).create_conversation().id
        service = ProposalService(session)
        row = service.create(cid)
        row.stage = "converge"
        session.add(row)
        session.commit()
        yield session, NotebookService(session), service, cid


@pytest.mark.asyncio
@pytest.mark.parametrize("kernel_mode", ["off", "on"])
async def test_blocked_draft_publishes_capacity_issue_instead_of_plan(proposal, monkeypatch, kernel_mode):
    monkeypatch.setenv("MO_AGENT_KERNEL", kernel_mode)
    session, notebook, service, cid = proposal
    candidate = {"objective": "比较检索方法", "total_samples": 2460, "held_out_samples": 310,
                 "disjoint_query_base": True, "planned_base_sizes": [2200, 1000]}

    replies, calls = await _run_turn(session, notebook, cid, [_reply(_draft(candidate)), _reply()])

    assert calls[0].status == ToolCallStatus.COMPLETED
    assert service.view(service.require(cid))["experiment_review"]["status"] == "blocked"
    assert len(replies) == 1
    assert _PLAN not in replies[0]
    assert "总量 2460 留出 310 后，底库最多 2150 条" in replies[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("candidate, error_code", [
    (None, None),
    ({"objective": "检索实验", "held_out_samples": "310"}, "EXPERIMENT_DESIGN_INVALID"),
    ("malformed", "INVALID_TOOL_ARGUMENTS"),
])
async def test_unaccepted_current_draft_cannot_borrow_older_review(proposal, candidate, error_code):
    session, notebook, service, cid = proposal
    old = ExperimentDesign(objective="比较检索方法", varied_factors=["索引"], claimed_single_factor=True)
    service.draft_contract(cid, {}, experiment_design=old)

    replies, calls = await _run_turn(session, notebook, cid, [_reply(_draft(candidate)), _reply()])

    assert calls[0].error_code == error_code
    assert len(replies) == 1
    assert _PLAN not in replies[0]
    assert "请" in replies[0] and "条件" in replies[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("goal, blocked", [("same_corpus_accuracy", True), ("corpus_coverage", False)])
async def test_scope_review_distinguishes_same_corpus_from_coverage(proposal, goal, blocked):
    session, notebook, service, cid = proposal
    candidate_source = notebook.add_parsed(cid, parse_upload("candidate.csv", b"id,x\n1,2\n"), kind="file")
    truth_source = notebook.add_parsed(cid, parse_upload("truth.csv", b"id,x\n2,3\n"), kind="file")
    candidate_ref = f"{candidate_source.ref}.1"
    truth_ref = f"{truth_source.ref}.1"
    candidate = {"objective": "比较检索结果", "evaluation_goal": goal,
                 "candidate_scope": candidate_ref, "truth_scope": truth_ref,
                 "evidence_refs": {"candidate_scope": [candidate_ref], "truth_scope": [truth_ref]}}

    replies, calls = await _run_turn(session, notebook, cid, [_reply(_draft(candidate)), _reply()])

    assert calls[0].status == ToolCallStatus.COMPLETED
    assert len(replies) == 1
    if blocked:
        assert _PLAN not in replies[0]
        assert "同库准确性需要基于同一底库计算真值" in replies[0]
    else:
        assert replies == [_PLAN]


@pytest.mark.asyncio
async def test_scope_question_keeps_the_conditional_capacity_answer(proposal):
    session, notebook, service, cid = proposal
    candidate = {"objective": "比较检索结果", "total_samples": 90, "held_out_samples": 10,
                 "disjoint_query_base": True, "planned_base_sizes": [40, 80],
                 "evaluation_goal": "same_corpus_accuracy", "candidate_scope": "子集甲", "truth_scope": "子集甲"}

    replies, _ = await _run_turn(session, notebook, cid, [_reply(_draft(candidate)), _reply()])

    assert service.view(service.require(cid))["experiment_review"]["status"] == "needs_information"
    assert "若草稿中的划分成立" in replies[0]
    assert "90 − 10 = 80" in replies[0]
    assert "同库" in replies[0] and _PLAN not in replies[0]


@pytest.mark.asyncio
async def test_provisional_discussion_without_an_attempt_is_preserved(proposal):
    session, notebook, service, cid = proposal
    prior = ExperimentDesign(objective="比较检索方法", total_samples=100, held_out_samples=10,
                             disjoint_query_base=True, planned_base_sizes=[95])
    service.draft_contract(cid, {}, experiment_design=prior)
    explanation = "如果目的是覆盖损失，可以把完整库的真值保留下来。"

    replies, calls = await _run_turn(session, notebook, cid, [
        AgentModelTurn(content=explanation, response_kind="clarification"),
    ])

    assert not calls
    assert replies == [explanation]


@pytest.mark.asyncio
@pytest.mark.parametrize("order", ["after", "before_in_batch"])
async def test_unreviewed_draft_cannot_create_a_default_question_card(proposal, order):
    session, notebook, service, cid = proposal
    if order == "after":
        replies = [_reply(_draft()), _reply(_ask_frontier()), _reply()]
    else:
        replies = [_reply(_ask_frontier(), _draft()), _reply()]

    _, calls = await _run_turn(session, notebook, cid, replies)

    ask = next(call for call in calls if call.tool_name == "proposal.ask_frontier")
    assert ask.status == ToolCallStatus.FAILED
    assert service.require(cid).state["frontier"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_draft", [False, True])
async def test_default_question_card_with_no_unresolved_experiment_is_preserved(proposal, valid_draft):
    session, notebook, service, cid = proposal
    replies = [_reply(_ask_frontier()), _reply()]
    if valid_draft:
        candidate = {"objective": "对照检索方法", "claimed_single_factor": True, "varied_factors": ["索引"]}
        replies.insert(0, _reply(_draft(candidate)))

    _, calls = await _run_turn(session, notebook, cid, replies)

    assert calls[-1].tool_name == "proposal.ask_frontier"
    assert calls[-1].status == ToolCallStatus.COMPLETED
    frontier = service.require(cid).state["frontier"]
    assert frontier["questions"][0]["recommended_answer"] == "2200 条"
    assert service.record_answers(cid, [{"id": frontier["questions"][0]["id"], "answer": "不知道"}])["answered"][0]["source"] == "default"
