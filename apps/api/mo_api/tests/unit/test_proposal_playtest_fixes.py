"""Unit coverage for playtest fixes: vet gate, round bumps, scan reliability."""

from __future__ import annotations

import pytest
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from mo_api.services.proposal_service import ProposalError, ProposalService
from mo_api.storage.agent_tables import ConversationTable


@pytest.fixture()
def service():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        s.add(ConversationTable(id="c1", title="t", kind="chat", status="active"))
        s.commit()
        svc = ProposalService(s)
        row = svc.create("c1", seed="RAG", depth="fast")
        yield svc, row.conversation_id


def test_vet_gate_requires_medium_critique_resolution(service):
    svc, cid = service
    svc.record_intake(cid, motivation="想对比 RAG")
    svc.advance(cid)
    svc.record_scan(cid, [{"kind": "paper", "title": "A", "url": "https://arxiv.org/abs/1", "reliability": "reliable"}])
    svc.add_landscape_items(cid, [{"family": "A", "title": "族", "refs": ["P1"]}])
    svc.advance(cid)
    svc.draft_contract(cid, {"research_question": "Q?"})
    svc.advance(cid)
    svc.propose_directions(cid, [{"title": "D甲", "research_question": "Q1"}, {"title": "D乙"}])
    svc.critique_direction(cid, "D1", kind="feasibility", text="难做", severity="medium")
    svc.choose_direction(cid, "D1")
    gate = svc.gate(svc.require(cid))
    assert gate["ok"] is False
    assert "质询未处理" in (gate["reason"] or "")
    svc.resolve_critique(cid, "D1-c1", "assumption")
    gate = svc.gate(svc.require(cid))
    assert gate["ok"] is True


def test_stage_work_bumps_rounds(service):
    svc, cid = service
    svc.record_intake(cid, motivation="动机")
    svc.advance(cid)
    before = svc.require(cid).state["rounds"]["landscape"]
    svc.record_scan(cid, [{"kind": "paper", "title": "A", "url": "https://arxiv.org/abs/1"}])
    after = svc.require(cid).state["rounds"]["landscape"]
    assert after == before + 1
    assert svc.require(cid).round_count >= 1


def test_unreliable_scan_marked_in_summary(service):
    svc, cid = service
    svc.record_intake(cid, motivation="动机")
    svc.advance(cid)
    added = svc.record_scan(cid, [{
        "kind": "paper", "title": "Bad DOI", "url": "https://doi.org/10.0/bad",
        "summary": "可疑", "reliability": "unreliable",
    }])
    assert added[0]["reliability"] == "unreliable"
    assert "链接存疑" in added[0]["summary"]


def test_force_advance_dumps_open_critiques(service):
    svc, cid = service
    svc.record_intake(cid, motivation="动机")
    svc.advance(cid)
    svc.record_scan(cid, [{"kind": "paper", "title": "A", "url": "https://arxiv.org/abs/1"}])
    svc.add_landscape_items(cid, [{"family": "A", "title": "族", "refs": ["P1"]}])
    svc.advance(cid)
    svc.draft_contract(cid, {"research_question": "Q?"})
    svc.advance(cid)
    svc.propose_directions(cid, [{"title": "D甲"}, {"title": "D乙"}])
    svc.critique_direction(cid, "D1", kind="feasibility", text="难", severity="high")
    svc.choose_direction(cid, "D1")
    with pytest.raises(ProposalError) as ei:
        svc.advance(cid)
    assert ei.value.code == "GATE_NOT_MET"
    out = svc.advance(cid, force=True)
    assert out["stage"] == "contract"
    unknowns = svc.require(cid).state["contract"]["unknowns"]
    assert any("强制推进" in u for u in unknowns)


def test_teach_and_analogy_from_gap(service):
    svc, cid = service
    svc.record_intake(cid, motivation="动机")
    gap = svc.flag_background_gap(cid, "注意力", "用户问什么是 attention")
    teach = svc.teach_concept(cid, gap_id=gap["id"])
    assert teach["topic"] == "注意力"
    assert "reply_shape" in teach
    analogy = svc.give_analogy(cid, topic="注意力", domain="图书馆")
    assert "图书馆" in analogy["reply_shape"]


def test_guided_offer_requires_user_resolve(service):
    svc, cid = service
    svc.record_intake(cid, motivation="动机")
    offer = svc.propose_guided_learning(cid, topic="Transformer", reason="基础缺口")
    assert offer["status"] == "pending"
    assert "确认" in (offer.get("prompt_zh") or "") or "引导学习" in (offer.get("prompt_zh") or "")
    row = svc.require(cid)
    assert row.state["guided_offer"]["status"] == "pending"
    declined = svc.resolve_guided_offer(cid, "decline")
    assert declined["status"] == "declined"
    assert declined["guided"] is False
    assert svc.require(cid).state["guided_offer"]["status"] == "declined"
    # Propose again then accept flips guided settings
    svc.propose_guided_learning(cid, topic="自注意力")
    accepted = svc.resolve_guided_offer(cid, "accept")
    assert accepted["status"] == "accepted"
    assert accepted["guided"] is True
    from mo_api.services.notebook_service import NotebookService
    settings = NotebookService(svc.session).get_settings(cid)
    assert settings.guided is True
    assert "自注意力" in settings.goal


def test_learn_tools_listed_every_stage():
    from mo_api.services.proposal_service import STAGE_TOOLS, _LEARN_TOOLS
    for stage, tools in STAGE_TOOLS.items():
        for name in _LEARN_TOOLS:
            assert name in tools, stage


def test_notebook_list_excludes_proposals(service):
    svc, cid = service
    from mo_api.services.notebook_service import NotebookService
    page = NotebookService(svc.session).list_notebooks(limit=200)
    assert all(getattr(i, "kind", None) != "proposal" for i in page.items)
    assert all(i.id != cid for i in page.items)
