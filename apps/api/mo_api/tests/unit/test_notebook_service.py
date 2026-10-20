"""Notebook service: sources, context, notes, listing, task options."""

from __future__ import annotations

from sqlmodel import Session

from mo_api.services.notebook_service import NotebookService, score_task, task_title
from mo_api.storage.agent_repository import AgentRepository
from mo_api.storage.tables import TaskTable


def test_text_source_context_search_and_toggle(engine) -> None:
    with Session(engine) as session:
        conversation = AgentRepository(session).create_conversation(title=None)
        service = NotebookService(session)
        source = service.add_text(conversation.id, title="HNSW 笔记", text="HNSW 的 M 参数控制出度。\n" * 3)
        assert source.ref == "S1"
        assert source.chunk_count >= 1
        context = service.build_context(conversation.id, "M 参数")
        assert "[S1.1]" in context and "HNSW 笔记" in context
        refs = service.ref_to_evidence(conversation.id)
        assert refs["S1.1"].startswith("nbchunk:")
        hits = service.search(conversation.id, "出度")
        assert hits and hits[0]["ref"] == "S1.1"
        service.update_source(conversation.id, source.id, enabled=False, title=None)
        assert service.build_context(conversation.id, "M") is None
        # autotitle from first source
        assert AgentRepository(session).get_conversation(conversation.id).title == "HNSW 笔记"
        second = service.add_text(conversation.id, title=None, text="第二个来源")
        assert second.ref == "S2"
        service.delete_source(conversation.id, source.id)
        assert [item.ref for item in service.list_sources(conversation.id)] == ["S2"]
        third = service.add_text(conversation.id, title="c", text="third")
        assert third.ref == "S3"  # ordinals are never reused


def test_task_source_list_and_options(engine) -> None:
    with Session(engine) as session:
        session.add(TaskTable(id="t-hnsw", goal="调研 hnswlib 与 faiss 的 ANN 索引取舍。补充说明", status="PLANNING",
                              repo_urls=["https://github.com/nmslib/hnswlib"]))
        session.add(TaskTable(id="t-yolo", goal="对比 YOLOv5 与 YOLOv8 的训练流程", status="PLANNING"))
        session.commit()
        conversation = AgentRepository(session).create_conversation(title="研究")
        service = NotebookService(session)
        options = service.task_options("那个关于 hnswlib 的报告")
        assert [item.task_id for item in options] == ["t-hnsw"]
        assert options[0].title == "调研 hnswlib 与 faiss 的 ANN 索引取舍"
        source = service.add_task(conversation.id, "t-hnsw")
        again = service.add_task(conversation.id, "t-hnsw")
        assert source.id == again.id
        assert service.enabled_task_ids(conversation.id) == ["t-hnsw"]
        context = service.build_context(conversation.id, "hnswlib")
        assert "task_id=t-hnsw" in context
        page = service.list_notebooks()
        assert page.items[0].source_count == 1
        assert page.items[0].task_titles == ["调研 hnswlib 与 faiss 的 ANN 索引取舍"]


def test_notes_from_message_and_to_source(engine) -> None:
    from mo_api.models.agent import MessageRole

    with Session(engine) as session:
        repo = AgentRepository(session)
        conversation = repo.create_conversation(title="n")
        message = repo.append_message(
            conversation.id, role=MessageRole.ASSISTANT, content="## 结论\nHNSW 适合低延迟 [S1.1]", evidence_ids=["nbchunk:x"]
        )
        service = NotebookService(session)
        note = service.create_note(conversation.id, title=None, content=None, source_message_id=message.id, origin="manual")
        assert note.origin == "message"
        assert note.title == "结论"
        assert note.evidence_ids == ["nbchunk:x"]
        updated = service.update_note(conversation.id, note.id, title="改名", content=None)
        assert updated.title == "改名"
        source = service.note_to_source(conversation.id, note.id)
        assert source.kind == "note"
        assert service.list_notebooks().items[0].note_count == 1
        service.delete_note(conversation.id, note.id)
        assert service.list_notes(conversation.id) == []


def test_task_title_and_score() -> None:
    assert task_title("对比 ultralytics 与 YOLOv5 的内部机制。并给出建议") == "对比 ultralytics 与 YOLOv5 的内部机制"
    assert score_task("yolo", "对比 YOLOv5 训练", []) > 0
    assert score_task("hnswlib", "对比 YOLOv5 训练", []) == 0
