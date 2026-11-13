"""SSE 与执行 API 集成测试（PRD F-010）。"""

from __future__ import annotations

from mo_api.tests.step_approval_helpers import approval_binding

import asyncio
from datetime import datetime, timezone

import pytest
from sqlmodel import Session

from mo_api.models.enums import NodeStatus
from mo_api.models.events import NodeEvent
from mo_api.routers.events import _event_stream
from mo_api.services.event_bus import EventBus
from mo_api.storage.repositories import EventRepository


async def _approve_plan_flow(client, task_id: str) -> None:
    await client.post(f"/api/tasks/{task_id}/plan")
    await client.post(
        f"/api/tasks/{task_id}/clarifications",
        json={"answers": [{"question_id": "comparison_focus", "answer": "可复现性"}]},
    )
    resp = await client.post(f"/api/tasks/{task_id}/approve-plan", json={})
    assert resp.status_code == 200
    assert resp.json()["status"] == "PLAN_APPROVED"


def _latest_waiting_step(task_id: str, engine) -> str | None:
    with Session(engine) as session:
        events = EventRepository(session).list_since(task_id, 0)
    latest: dict[str, NodeStatus] = {}
    for event in events:
        latest[event.node] = event.status
    for node, status in latest.items():
        if status is NodeStatus.WAITING_USER:
            return node
    return None


async def _wait_for_waiting_step(task_id: str, engine) -> str | None:
    for _ in range(30):
        step_id = _latest_waiting_step(task_id, engine)
        if step_id is not None:
            return step_id
        await asyncio.sleep(0.1)
    return None


async def _approve_all_waiting_steps(client, task_id: str, engine) -> None:
    for _ in range(10):
        step_id = await _wait_for_waiting_step(task_id, engine)
        if step_id is None:
            break
        resp = await client.post(
            f"/api/tasks/{task_id}/steps/{step_id}/approve",
            json={"approved": True, **approval_binding(engine, task_id)},
        )
        assert resp.status_code == 200
        assert resp.json()["status"] == "resume_pending"
        await asyncio.sleep(0.2)


async def test_execute_and_sse_event_sequence(client, created_task_id, engine) -> None:
    await _approve_plan_flow(client, created_task_id)

    exec_resp = await client.post(f"/api/tasks/{created_task_id}/execute")
    assert exec_resp.status_code == 200
    assert exec_resp.json()["status"] == "EXECUTING"

    await _approve_all_waiting_steps(client, created_task_id, engine)
    await asyncio.sleep(0.5)

    with Session(engine) as session:
        events = EventRepository(session).list_since(created_task_id, 0)
        assert len(events) >= 3
        seqs = [e.seq for e in events]
        assert seqs == sorted(seqs)
        assert seqs == list(range(1, len(seqs) + 1))
        statuses = {e.status for e in events}
        assert NodeStatus.PENDING in statuses
        assert NodeStatus.RUNNING in statuses
        assert NodeStatus.COMPLETED in statuses

        task = EventRepository(session)
        replay = task.list_since(created_task_id, events[1].seq)
        assert all(e.seq > events[1].seq for e in replay)

    task_resp = await client.get(f"/api/tasks/{created_task_id}")
    assert task_resp.json()["status"] == "REPORT_DRAFT"


async def test_execute_idempotent(client, created_task_id) -> None:
    await _approve_plan_flow(client, created_task_id)
    first = await client.post(f"/api/tasks/{created_task_id}/execute")
    second = await client.post(f"/api/tasks/{created_task_id}/execute")
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["status"] == "EXECUTING"


async def test_sse_replay_via_bus(client, created_task_id, engine) -> None:
    await _approve_plan_flow(client, created_task_id)
    await client.post(f"/api/tasks/{created_task_id}/execute")

    await asyncio.sleep(0.3)
    bus = EventBus()
    history = bus.list_since(created_task_id, 0)
    assert history
    assert history[0].seq == 1


async def test_step_reject_fails_task(client, engine) -> None:
    reject_payload = {
        "goal": "对比两个 RAG 框架的可复现性",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "permissions": {"allow_repo_clone": False},
    }
    create = await client.post("/api/tasks", json=reject_payload)
    task_id = create.json()["task_id"]
    await _approve_plan_flow(client, task_id)
    await client.post(f"/api/tasks/{task_id}/execute")

    step_id = await _wait_for_waiting_step(task_id, engine)
    assert step_id is not None

    reject = await client.post(
        f"/api/tasks/{task_id}/steps/{step_id}/approve",
        json={"approved": False},
    )
    assert reject.status_code == 200
    assert reject.json()["status"] == "failed"
    await asyncio.sleep(0.3)

    task = await client.get(f"/api/tasks/{task_id}")
    assert task.json()["status"] == "FAILED"


async def test_events_endpoint_replay_matches_db(client, created_task_id, engine) -> None:
    """SSE 端点通过 EventBus 重放与 DB 一致（流式解析在 ASGITransport 下不稳定，重放逻辑由 bus 覆盖）。"""
    await _approve_plan_flow(client, created_task_id)
    await client.post(f"/api/tasks/{created_task_id}/execute")
    await asyncio.sleep(0.3)

    # 后台执行仍可能在写事件：等事件数稳定后再比较，避免 DB/bus 两次读取之间的竞态。
    bus = EventBus()
    for _ in range(50):
        with Session(engine) as session:
            db_events = EventRepository(session).list_since(created_task_id, 0)
        replay = bus.list_since(created_task_id, 0)
        if len(replay) == len(db_events):
            break
        await asyncio.sleep(0.1)
    assert len(replay) == len(db_events)
    assert replay[0].seq == db_events[0].seq
    assert replay[-1].status == db_events[-1].status


async def test_event_stream_replays_history_as_node_events(engine) -> None:
    task_id = "stream-history"
    with Session(engine) as session:
        saved = EventRepository(session).append(
            NodeEvent(
                task_id=task_id,
                seq=0,
                node="step_a",
                status=NodeStatus.PENDING,
                evidence_ids=["ev-1"],
                created_at=datetime.now(timezone.utc),
            )
        )

    stream = _event_stream(task_id, 0, EventBus())
    try:
        item = await anext(stream)
    finally:
        await stream.aclose()

    assert item["event"] == "node"
    assert f'"seq":{saved.seq}' in item["data"]
    assert '"evidence_ids":["ev-1"]' in item["data"]


async def test_step_approve_accepts_plan_step_id(client, engine) -> None:
    """The plan shows ``step_<x>`` ids; the approve route must accept them too."""
    payload = {
        "goal": "对比两个 RAG 框架的可复现性",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "permissions": {"allow_repo_clone": False},
    }
    create = await client.post("/api/tasks", json=payload)
    task_id = create.json()["task_id"]
    await _approve_plan_flow(client, task_id)
    await client.post(f"/api/tasks/{task_id}/execute")

    node_id = await _wait_for_waiting_step(task_id, engine)
    assert node_id is not None
    plan = (await client.get(f"/api/tasks/{task_id}/plan")).json()
    plan_step_ids = [
        step["id"] for step in plan["proposed_steps"] if step["node_id"] == node_id
    ]
    assert plan_step_ids and plan_step_ids[0] != node_id

    reject = await client.post(
        f"/api/tasks/{task_id}/steps/{plan_step_ids[0]}/approve",
        json={"approved": False},
    )
    assert reject.status_code == 200, reject.text
    assert reject.json()["status"] == "failed"


async def test_historical_missing_scope_reject_replan_requires_explicit_start_and_fresh_approval(client, engine):
    from mo_api.storage.repositories import PendingInterruptRepository
    from mo_api.storage.tables import PendingInterruptTable
    created = await client.post("/api/tasks", json={"goal": "review exact repository access", "repo_urls": ["https://github.com/owner/repo-a"], "permissions": {"allow_repo_clone": False}})
    task_id = created.json()["task_id"]
    url = f"/api/tasks/{task_id}"
    await _approve_plan_flow(client, task_id)
    assert (await client.post(f"{url}/execute")).status_code == 200
    node = await _wait_for_waiting_step(task_id, engine)
    with Session(engine) as session:
        old = PendingInterruptRepository(session).get_active(task_id)
        row = session.get(PendingInterruptTable, old.id)
        row.approval_scope = None
        session.add(row)
        session.commit()
    assert (await client.get(url)).json()["blocking"]["approval_scope"] is None
    assert (await client.post(f"{url}/steps/{node}/approve", json={"approved": True})).status_code == 409
    assert (await client.post(f"{url}/steps/{node}/approve", json={"approved": False, "interrupt_id": old.id})).status_code == 200
    assert (await client.get(url)).json()["status"] == "FAILED"
    assert (await client.post(f"{url}/execute")).status_code == 409
    assert (await client.post(f"{url}/replan", json={"reason": "review a fresh complete object"})).status_code == 200
    await client.post(f"{url}/clarifications", json={"answers": [{"question_id": "comparison_focus", "answer": "可复现性"}]})
    approved = await client.post(f"{url}/approve-plan", json={})
    assert approved.status_code == 200, approved.text
    detail = (await client.get(url)).json()
    assert detail["status"] == "PLAN_APPROVED"
    context = detail["execution_context"]
    assert context and context["interrupt_id"] != old.id
    # No execution follows plan approval. A separate context-bound start does it.
    assert (await client.post(f"{url}/execute", json={**context, "idempotency_key": "scope-replan-execute"})).status_code == 200
    fresh = None
    for _ in range(100):
        block = (await client.get(url)).json()["blocking"]
        if block and block["kind"] == "step_approval":
            fresh = block
            break
        await asyncio.sleep(0.05)
    assert fresh and fresh["interrupt_id"] != old.id
    assert fresh["approval_scope"]["action"] == "repo_clone"
    assert (await client.post(f"{url}/steps/{node}/approve", json={"approved": True, "interrupt_id": old.id, "approval_fingerprint": fresh["approval_scope"]["fingerprint"]})).status_code == 409
    assert (await client.post(f"{url}/steps/{node}/approve", json={"approved": True, "interrupt_id": fresh["interrupt_id"], "approval_fingerprint": fresh["approval_scope"]["fingerprint"]})).status_code == 200
