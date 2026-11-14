from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, SQLModel, create_engine

from mo_api.memory import conversation, research
from mo_api.memory.service import MemoryError_, MemoryService
from mo_api.storage.agent_tables import (
    AgentTurnTable, ConversationMessageTable, ConversationTable, NotebookConceptMasteryTable, ProposalProjectTable,
)
from mo_api.storage.repro_memory_tables import MemoryAuditTable, MemoryItemTable


@pytest.fixture
def memory(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'research.db'}")
    SQLModel.metadata.create_all(engine, tables=[
        ConversationTable.__table__, ConversationMessageTable.__table__, ProposalProjectTable.__table__,
        AgentTurnTable.__table__, NotebookConceptMasteryTable.__table__, MemoryItemTable.__table__, MemoryAuditTable.__table__,
    ])
    with Session(engine) as session:
        for cid in ("first", "second"):
            session.add(ConversationTable(id=cid, kind="proposal", status="active"))
            session.add(ProposalProjectTable(id=f"p-{cid}", conversation_id=cid, state={"mode": "discussion"}))
        session.commit()
    svc = MemoryService(engine, tmp_path / "settings.json")
    monkeypatch.setattr("mo_api.memory.service._SERVICE", svc)
    return research.ResearchMemory(svc)


def message(memory, cid, text, num=1):
    mid = f"{cid}-m{num}"
    with Session(memory.svc.engine) as session:
        session.add(ConversationMessageTable(
            id=mid, conversation_id=cid, seq=num, role="user", content=text,
            created_at=datetime.now(timezone.utc) - timedelta(milliseconds=1),
        ))
        session.commit()
    return mid


def test_project_preference_edit_and_forget_apply_to_next_request(memory):
    cid = "first"
    mid = message(memory, cid, "在这个项目里我偏好先举例再看公式。")
    first = research.record_research_preference(cid, mid)
    assert first["source_message_id"] == mid
    assert "先举例" in research.research_memory_context(cid, "怎样解释动态遗憾")['text']
    assert "先举例" not in research.research_memory_context("second", "怎样解释动态遗憾")['text']

    current = memory.edit(cid, first["id"], "先给简单结论，再举例。", first["revision"])
    assert "先给简单结论" in research.research_memory_context(cid, "如何继续")['text']
    assert research.record_research_preference(cid, mid) is None
    with pytest.raises(MemoryError_) as conflict:
        memory.forget(cid, current["id"], first["revision"])
    assert conflict.value.code == "MEMORY_CHANGED"
    memory.forget(cid, current["id"], current["revision"])
    assert research.research_memory_context(cid, "如何继续")["items"] == []
    assert research.record_research_preference(cid, mid) is None
    later = message(memory, cid, "在这个项目里我偏好先举例再看公式。", 2)
    assert research.record_research_preference(cid, later)["source_message_id"] == later


def test_learning_records_use_real_user_evidence_and_do_not_claim_mastery(memory):
    mid = message(memory, "first", "我还分不清动态遗憾和累计奖励。")
    item = research.record_learning_signal(
        "first", mid, kind="review", quote="我还分不清动态遗憾和累计奖励", concept="动态遗憾",
    )
    assert item["learning_status"] == "review"
    assert item["source_message_id"] == mid
    assert research.record_learning_signal(
        "second", mid, kind="review", quote="我还分不清动态遗憾和累计奖励", concept="动态遗憾",
    ) is None
    assert research.record_learning_signal(
        "first", mid, kind="self_reported", quote="我掌握了动态遗憾", concept="动态遗憾",
    ) is None
    assert memory.items("first")[0]["learning_status"] == "review"
    memory.svc.save_settings(retrieval=False)
    assert research.research_memory_context("first", "动态遗憾")["items"] == []


def test_used_memory_is_readable_until_edited_and_archive_remains_readable(memory):
    cid = "first"
    first = memory.set_preference(cid, "回答先举例再看公式。")
    used = research.research_memory_context(cid, "如何比较")['items']
    with Session(memory.svc.engine) as session:
        session.add(AgentTurnTable(id="turn", conversation_id=cid, user_message_id="m1", status="completed",
                                   continuation={"model_context": {"research_memory": used}}))
        session.commit()
    assert memory.current_view(cid)["used"][0]["content"] == first["content"]
    memory.edit(cid, first["id"], "直接给结论。", first["revision"])
    assert memory.current_view(cid)["used"][0]["stale"] is True
    assert memory.current_view(cid)["used"][0]["content"] is None
    assert memory.rebuilt_history(cid)
    with Session(memory.svc.engine) as session:
        conv = session.get(ConversationTable, cid)
        conv.status = "archived"
        session.add(conv)
        session.commit()
    assert memory.current_view(cid)["items"][0]["content"] == "直接给结论。"
    with pytest.raises(MemoryError_) as archived:
        memory.set_preference(cid, "先讲公式。")
    assert archived.value.code == "MEMORY_READ_ONLY"


async def test_legacy_extractor_and_compaction_flush_skip_research_source(memory, tmp_path):
    memory.svc.remember("全局用户事实", scope="user")
    assert conversation.frozen_snapshot("first", "你好", svc=memory.svc, base=tmp_path) == ""
    assert conversation.delta_block("first", "", [], svc=memory.svc) == ""

    async def unexpected_call(_):
        raise AssertionError("the generic extractor must not scan an interactive research discussion")

    assert await conversation.extract([{"role": "user", "content": "我决定比较动态遗憾"}], unexpected_call,
                                      conversation_id="first", svc=memory.svc) == []
    assert [item["content"] for item in memory.svc.list()] == ["全局用户事实"]
