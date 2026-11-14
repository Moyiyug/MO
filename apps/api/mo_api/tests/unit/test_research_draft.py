from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlmodel import Session, select

from mo_api.models.research_draft import ResearchPatch, ResearchUndo
from mo_api.services.proposal_service import ProposalError, ProposalService
from mo_api.storage.agent_tables import ConversationMessageTable, ConversationTable, ProposalEventTable


@pytest.fixture
def project(engine):
    with Session(engine) as session:
        session.add(ConversationTable(id="research", title="研究", status="idle"))
        session.add(ConversationMessageTable(
            id="message", conversation_id="research", role="user", seq=1,
            content="我想先研究环境突变，用平均奖励，暂时只跑合成数据。",
        ))
        session.commit()
        ProposalService(session).create("research", seed="研究非平稳性", mode="discussion")
    return "research"


def test_discussion_starts_with_research_question_and_keeps_legacy_mode(engine, project):
    with Session(engine) as session:
        service = ProposalService(session)
        row = service.require(project)
        view = service.view(row)
        assert view["mode"] == "discussion"
        assert view["research"]["fields"]["question"]["value"] == "研究非平稳性"
        assert "研究摘要版本 v0" in service.compact_state(row)
        session.add(ConversationTable(id="old", status="idle"))
        session.commit()
        old = service.create("old", seed="已有五阶段开题")
        assert service.view(old)["mode"] == "guided"
        assert service.research_draft("old")["fields"]["question"]["value"] == "已有五阶段开题"
        assert "research" not in old.state
        service.record_intake("old", motivation="研究索引")
        assert service.advance("old")["stage"] == "landscape"


def test_stale_assistant_only_merges_untouched_fields(engine, project):
    with Session(engine) as mentor, Session(engine) as user:
        assistant = ProposalService(mentor)
        base = assistant.research_draft(project)["version"]
        ProposalService(user).patch_research(project, ResearchPatch(base_version=base, values={"metric": "动态遗憾"}))
        updated = assistant.patch_research(
            project, ResearchPatch(base_version=base, values={"metric": "平均奖励", "context": "环境突变"}),
            actor="assistant", source_id="message",
        )
        assert updated["fields"]["metric"]["value"] == "动态遗憾"
        assert updated["fields"]["context"]["value"] == "环境突变"
        assert updated["conflicts"] == ["metric"]
        assert updated["suggestions"][0]["value"] == "平均奖励"
        assert updated["changes"][-1]["fields"] == {"context": {"before": "", "after": "环境突变"}}


def test_user_can_resolve_a_conflict_without_losing_their_input(engine, project):
    with Session(engine) as session:
        service = ProposalService(session)
        service.patch_research(project, ResearchPatch(base_version=0, values={"metric": "平均奖励"}),
                               actor="assistant", source_id="message")
        edit = {"metric": "动态遗憾", "constraints": "只用合成数据"}
        conflict = service.patch_research(project, ResearchPatch(base_version=0, values=edit))
        assert conflict["fields"]["metric"]["value"] == "平均奖励"
        assert conflict["fields"]["constraints"]["value"] == "只用合成数据"
        assert conflict["conflicts"] == ["metric"]
        applied = service.patch_research(project, ResearchPatch(base_version=conflict["version"], values=edit))
        assert applied["fields"]["metric"]["value"] == "动态遗憾"
        assert applied["conflicts"] == []


def test_inferred_and_pinned_values_remain_suggestions_and_source_is_trusted(engine, project):
    with Session(engine) as session:
        service = ProposalService(session)
        draft = service.patch_research(project, ResearchPatch(base_version=0, pins={"context": True}))
        patch = ResearchPatch(base_version=draft["version"], values={"context": "环境突变", "hypothesis": "短窗口表现更好"})
        with pytest.raises(ProposalError):
            service.patch_research(project, patch, actor="assistant", source_id="invented")
        updated = service.patch_research(project, patch, actor="assistant", source_id="message")
        assert updated["fields"]["hypothesis"]["value"] == ""
        assert updated["fields"]["context"]["pinned"] is True
        assert {item["field"] for item in updated["suggestions"]} == {"context", "hypothesis"}
        replay = service.patch_research(project, patch, actor="assistant", source_id="message")
        assert replay == updated


def test_undo_only_reverts_fields_with_the_original_revision(engine, project):
    with Session(engine) as session:
        service = ProposalService(session)
        synced = service.patch_research(project, ResearchPatch(
            base_version=0, values={"context": "环境突变", "metric": "平均奖励"},
        ), actor="assistant", source_id="message")
        edited = service.patch_research(project, ResearchPatch(base_version=synced["version"], values={"metric": "动态遗憾"}))
        undone = service.undo_research(project, ResearchUndo(
            base_version=edited["version"], change_id=synced["changes"][-1]["id"],
        ))
        assert undone["fields"]["context"]["value"] == ""
        assert undone["fields"]["metric"]["value"] == "动态遗憾"
        assert undone["conflicts"] == ["metric"]
        events = session.exec(select(ProposalEventTable).where(ProposalEventTable.conversation_id == project)).all()
        assert [event.kind for event in events].count("research_change") == 2
        assert [event.kind for event in events].count("research_undo") == 1


def test_legacy_write_does_not_replace_concurrent_research(engine, project):
    with Session(engine) as first, Session(engine) as second:
        legacy = ProposalService(first)
        held_row = legacy.require(project)
        ProposalService(second).patch_research(project, ResearchPatch(base_version=0, values={"metric": "动态遗憾"}))
        assert held_row.state["research"]["version"] == 0
        legacy.flag_background_gap(project, "动态遗憾", "新方法的主指标")
        view = legacy.view(legacy.require(project))
        assert view["research"]["fields"]["metric"]["value"] == "动态遗憾"
        assert view["gaps"][0]["concept"] == "动态遗憾"


def test_two_sessions_can_merge_after_reading_the_same_revision(engine, project, monkeypatch):
    from mo_api.services import proposal_service

    started = Barrier(2, timeout=5)
    edit = proposal_service.patch_draft

    def overlap(draft, *args, **kwargs):
        if draft["version"] == 0:
            started.wait()
        return edit(draft, *args, **kwargs)

    monkeypatch.setattr(proposal_service, "patch_draft", overlap)

    def save(values):
        with Session(engine) as session:
            return ProposalService(session).patch_research(project, ResearchPatch(base_version=0, values=values))

    with ThreadPoolExecutor(max_workers=2) as writers:
        first = writers.submit(save, {"metric": "动态遗憾"})
        second = writers.submit(save, {"context": "环境突变"})
        assert {first.result()["version"], second.result()["version"]} == {1, 2}
    with Session(engine) as session:
        draft = ProposalService(session).research_draft(project)
        assert draft["fields"]["metric"]["value"] == "动态遗憾"
        assert draft["fields"]["context"]["value"] == "环境突变"
