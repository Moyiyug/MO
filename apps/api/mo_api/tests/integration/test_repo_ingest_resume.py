"""Restart proof uses a SQLite checkpointer and a new ExecutionService."""

from __future__ import annotations

import sqlite3

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from mo_api.services.event_bus import EventBus
from mo_api.services.execution_service import ExecutionService, _whitelist_interrupt
from mo_api.workflows.execute_graph import build_execute_graph


class _AsyncSqliteSaver(SqliteSaver):
    """Async surface over the sync SQLite saver. No extra package."""

    async def aget_tuple(self, config):
        return self.get_tuple(config)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        for item in self.list(config, filter=filter, before=before, limit=limit):
            yield item

    async def aput(self, config, checkpoint, metadata, new_versions):
        return self.put(config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id):
        return self.put_writes(config, writes, task_id)

    async def adelete_thread(self, thread_id):
        return self.delete_thread(thread_id)


def _saver(path):
    conn = sqlite3.connect(str(path), check_same_thread=False)
    saver = _AsyncSqliteSaver(conn)
    saver.setup()
    return conn, saver


def test_whitelist_interrupt_keeps_cache_reason_only():
    class _Item:
        value = {
            "reason": "EMBEDDING_MODEL_CACHE_MISSING",
            "required_action": "停止并由部署者预置本地模型缓存",
            "path": r"C:\secret\.env",
        }

    class _Task:
        interrupts = (_Item(),)

    class _Snapshot:
        tasks = (_Task(),)

    fields = _whitelist_interrupt(_Snapshot(), "repo_ingest")
    assert fields["reason"] == "EMBEDDING_MODEL_CACHE_MISSING"
    assert "secret" not in fields["required_action"]
    assert "\\" not in fields["reason"]


@pytest.mark.asyncio
async def test_sqlite_checkpoint_is_visible_to_a_new_execution_service(
    tmp_path, engine, monkeypatch
):
    """A new service can see the paused repo_ingest checkpoint. MemorySaver cannot."""
    from mo_api.models.task import TaskCreateRequest
    from mo_api.services.task_service import TaskService
    from sqlmodel import Session

    conn, saver = _saver(tmp_path / "exec.db")
    graph = build_execute_graph(saver)
    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _async_graph(graph),
    )
    with Session(engine) as session:
        task = TaskService(session).create_task(
            TaskCreateRequest.model_validate(
                {
                    "goal": "resume",
                    "repo_urls": ["https://github.com/o/r"],
                    "permissions": {"allow_repo_clone": False},
                }
            )
        )
        from mo_api.models.enums import TaskStatus
        from mo_api.storage.repositories import TaskRepository

        TaskRepository(session).update_status(task.task_id, TaskStatus.PLAN_APPROVED)

    first = ExecutionService(EventBus())
    await first.start(task.task_id)
    await _wait_interrupt(first, task.task_id)
    running = first._background_tasks.get(task.task_id)
    if running is not None:
        await running
    conn.close()

    conn2, saver2 = _saver(tmp_path / "exec.db")
    graph2 = build_execute_graph(saver2)
    monkeypatch.setattr(
        "mo_api.services.execution_service.ensure_execute_graph",
        _async_graph(graph2),
    )
    second = ExecutionService(EventBus())
    snapshot = await graph2.aget_state(
        {"configurable": {"thread_id": f"exec:{task.task_id}"}}
    )
    assert snapshot.next == ("repo_ingest",)
    assert second._owner_id != first._owner_id
    conn2.close()


def _async_graph(graph):
    async def _ensure():
        return graph

    return _ensure


async def _wait_interrupt(executor: ExecutionService, task_id: str) -> None:
    import asyncio

    for _ in range(50):
        if executor._pending_interrupt.get(task_id):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("interrupt was not persisted")
