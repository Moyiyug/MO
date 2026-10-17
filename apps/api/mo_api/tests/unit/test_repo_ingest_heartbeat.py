from __future__ import annotations

import asyncio

import pytest

from mo_api.workflows.nodes import repo_ingest as node


class _Bus:
    def __init__(self) -> None:
        self.events: list = []

    async def publish(self, event):
        self.events.append(event)
        return event


class _Ctx:
    def __init__(self) -> None:
        self.task_id = "t-hb"
        self.event_bus = _Bus()


@pytest.mark.asyncio
async def test_long_stage_emits_heartbeat_with_repo_stage_and_elapsed(monkeypatch):
    ctx = _Ctx()
    monkeypatch.setattr(node, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(node, "get_context", lambda _task_id: ctx)

    async def slow_impl(state):
        node._mark_progress("t-hb", 1, 2, "https://github.com/ultralytics/ultralytics", "克隆并读取仓库")
        await asyncio.sleep(0.3)
        return {"ok": True}

    monkeypatch.setattr(node, "_repo_ingest_impl", slow_impl)
    result = await node.repo_ingest({"task_id": "t-hb"})
    assert result == {"ok": True}
    lines = [line for event in ctx.event_bus.events for line in event.logs]
    assert len(lines) >= 2
    assert "第 1/2 个仓库 ultralytics" in lines[0]
    assert "克隆并读取仓库" in lines[0]
    assert "累计" in lines[0] and "几分钟" in lines[0]
    # heartbeat stops with the node and clears its state
    count = len(ctx.event_bus.events)
    await asyncio.sleep(0.15)
    assert len(ctx.event_bus.events) == count
    assert "t-hb" not in node._PROGRESS


@pytest.mark.asyncio
async def test_no_heartbeat_before_a_repo_starts(monkeypatch):
    ctx = _Ctx()
    monkeypatch.setattr(node, "HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(node, "get_context", lambda _task_id: ctx)

    async def waiting_impl(state):
        await asyncio.sleep(0.2)
        return {}

    monkeypatch.setattr(node, "_repo_ingest_impl", waiting_impl)
    await node.repo_ingest({"task_id": "t-hb"})
    assert ctx.event_bus.events == []
