"""Conversation HTTP API integration tests (PRD F-016/F-017)."""

from __future__ import annotations

import asyncio

import pytest
from sqlmodel import Session

from mo_api.main import app
from mo_api.models.agent import AgentToolResult, MessageRole, TurnStatus
from mo_api.storage.agent_repository import AgentRepository


class _CompletingRuntime:
    def __init__(self, repository) -> None:
        self.repository = repository

    async def run(self, turn_id: str):
        self.repository.finish_turn(turn_id, status=TurnStatus.COMPLETED)


@pytest.fixture
def conversation_service_override(engine):
    from mo_api.routers.conversations import get_conversation_service_dependency
    from mo_api.services.conversation_service import ConversationService

    service = ConversationService(
        engine=engine,
        runtime_factory=lambda repo: _CompletingRuntime(repo),
    )
    app.dependency_overrides[get_conversation_service_dependency] = lambda: service
    yield service
    app.dependency_overrides.pop(get_conversation_service_dependency, None)


@pytest.mark.asyncio
async def test_conversation_crud_and_message_idempotency(
    client, conversation_service_override
) -> None:
    created = await client.post("/api/conversations", json={"title": "Research"})
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    assert created.json()["status"] == "idle"

    listing = await client.get("/api/conversations?limit=20")
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()["items"]] == [conversation_id]

    sent = await client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"content": "show my tasks", "idempotency_key": "message-1"},
    )
    retry = await client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"content": "show my tasks", "idempotency_key": "message-1"},
    )
    assert sent.status_code == retry.status_code == 202
    assert sent.json()["turn_id"] == retry.json()["turn_id"]

    for _ in range(50):
        detail = await client.get(f"/api/conversations/{conversation_id}")
        if detail.json()["status"] == "idle":
            break
        await asyncio.sleep(0.01)

    messages = await client.get(
        f"/api/conversations/{conversation_id}/messages?limit=20"
    )
    assert messages.status_code == 200
    assert [message["role"] for message in messages.json()["items"]] == ["user"]

    archived = await client.delete(f"/api/conversations/{conversation_id}")
    assert archived.status_code == 204
    detail = await client.get(f"/api/conversations/{conversation_id}")
    assert detail.json()["status"] == "archived"


@pytest.mark.asyncio
async def test_conversation_api_maps_missing_conflict_and_validation(
    client, conversation_service_override
) -> None:
    missing = await client.get("/api/conversations/missing")
    assert missing.status_code == 404

    created = await client.post("/api/conversations", json={})
    conversation_id = created.json()["id"]
    first = await client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"content": "hello", "idempotency_key": "message-1"},
    )
    assert first.status_code == 202
    conflict = await client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"content": "different", "idempotency_key": "message-1"},
    )
    invalid = await client.post(
        f"/api/conversations/{conversation_id}/messages",
        json={"content": "", "idempotency_key": ""},
    )

    assert conflict.status_code == 409
    assert conflict.json()["error"] == "IDEMPOTENCY_CONFLICT"
    assert invalid.status_code == 422


@pytest.mark.asyncio
async def test_conversation_openapi_has_typed_public_routes(client) -> None:
    schema = (await client.get("/openapi.json")).json()
    paths = schema["paths"]

    assert "/api/conversations" in paths
    assert "/api/conversations/{conversation_id}" in paths
    assert "/api/conversations/{conversation_id}/messages" in paths
    assert "/api/conversations/{conversation_id}/events" in paths
    assert (
        "/api/conversations/{conversation_id}/approvals/{approval_id}" in paths
    )
    for path, methods in paths.items():
        if path.startswith("/api/conversations"):
            for method in methods.values():
                if isinstance(method, dict) and "responses" in method:
                    assert "responses" in method


@pytest.mark.asyncio
async def test_conversation_api_rejects_malformed_cursors(
    client, conversation_service_override
) -> None:
    conversation = await client.post("/api/conversations", json={})
    conversation_id = conversation.json()["id"]

    listing = await client.get("/api/conversations?cursor=not-a-number")
    messages = await client.get(
        f"/api/conversations/{conversation_id}/messages?cursor=not-a-number"
    )

    assert listing.status_code == 422
    assert messages.status_code == 422


@pytest.mark.asyncio
async def test_conversation_reads_expose_only_typed_audit_presentations(
    client, conversation_service_override, engine
) -> None:
    created = await client.post("/api/conversations", json={})
    conversation_id = created.json()["id"]

    with Session(engine) as session:
        repository = AgentRepository(session)
        accepted = repository.accept_user_message(
            conversation_id, content="run research", idempotency_key="message-audit"
        )
        call = repository.record_tool_call(
            turn_id=accepted.turn.id,
            skill_id="task-workflow",
            skill_version="1",
            tool_name="task_manage.create_task",
            tool_version="1",
            arguments={"token": "must-not-leak", "path": "C:/private"},
            idempotency_key="tool-audit",
        )
        repository.complete_tool_call(
            call.id,
            result=AgentToolResult(
                ok=True,
                data={
                    "summary": "Created a planning task with a traceable audit record.",
                    "secret": "must-not-leak",
                    "unknown_detail": "must-not-project",
                },
                task_id="task-1",
                evidence_ids=["evidence-1"],
                next_action="Review the plan before approval.",
            ),
        )
        repository.append_message(
            conversation_id,
            role=MessageRole.TOOL,
            content='{"token":"must-not-leak"}',
            turn_id=accepted.turn.id,
            tool_call_id=call.id,
            task_id="task-1",
            evidence_ids=["evidence-1"],
        )
        repository.finish_turn(accepted.turn.id, status=TurnStatus.COMPLETED)

    response = await client.get(
        f"/api/conversations/{conversation_id}/messages?limit=20"
    )
    assert response.status_code == 200
    tool_message = next(item for item in response.json()["items"] if item["role"] == "tool")
    assert tool_message["tool_presentation"] == {
        "tool_call_id": call.id,
        "skill_id": "task-workflow",
        "skill_version": "1",
        "tool_name": "task_manage.create_task",
        "tool_version": "1",
        "status": "completed",
        "task_id": "task-1",
        "evidence_ids": ["evidence-1"],
        "latency_ms": None,
        "error_code": None,
        "summary": "Created a planning task with a traceable audit record.",
        "next_action": "Review the plan before approval.",
        "choices": [],
    }
    serialized = response.text.lower()
    assert "must-not-leak" not in serialized
    assert "must-not-project" not in serialized
    assert '"arguments"' not in serialized
    assert '"result_summary"' not in serialized


@pytest.mark.asyncio
async def test_tool_read_projection_replaces_unsafe_summary_and_next_action(
    client, conversation_service_override, engine
) -> None:
    created = await client.post("/api/conversations", json={})
    conversation_id = created.json()["id"]

    with Session(engine) as session:
        repository = AgentRepository(session)
        accepted = repository.accept_user_message(
            conversation_id, content="run research", idempotency_key="message-unsafe"
        )
        unsafe_results = [
            (r"Open \\server\share\result.json", r"Open D:\private\result.json"),
            ("https://user:pass@example.org/private", "credential=supersecret"),
            ("file:///etc/passwd", "//server/share/private.txt"),
        ]
        for index, (summary, next_action) in enumerate(unsafe_results, start=1):
            call = repository.record_tool_call(
                turn_id=accepted.turn.id,
                skill_id="task-workflow",
                skill_version="1",
                tool_name="task_manage.create_task",
                tool_version="1",
                arguments={},
                idempotency_key=f"tool-unsafe-{index}",
            )
            repository.complete_tool_call(
                call.id,
                result=AgentToolResult(
                    ok=True,
                    data={"summary": summary},
                    next_action=next_action,
                ),
            )
            repository.append_message(
                conversation_id,
                role=MessageRole.TOOL,
                content="raw result",
                turn_id=accepted.turn.id,
                tool_call_id=call.id,
            )

    response = await client.get(
        f"/api/conversations/{conversation_id}/messages?limit=20"
    )
    assert response.status_code == 200
    presentations = [
        item["tool_presentation"]
        for item in response.json()["items"]
        if item["role"] == "tool"
    ]
    assert len(presentations) == 3
    assert all(
        item["summary"] == "This controlled research action completed."
        for item in presentations
    )
    assert all(item["next_action"] is None for item in presentations)
    serialized = response.text.lower()
    assert "server" not in serialized
    assert "share" not in serialized
    assert "private" not in serialized
    assert "supersecret" not in serialized
    assert "user:pass" not in serialized
    assert "passwd" not in serialized


@pytest.mark.asyncio
async def test_conversation_detail_projects_pending_approval_and_safe_failure(
    client, conversation_service_override, engine
) -> None:
    waiting = await client.post("/api/conversations", json={})
    waiting_id = waiting.json()["id"]
    with Session(engine) as session:
        repository = AgentRepository(session)
        accepted = repository.accept_user_message(
            waiting_id, content="approve action", idempotency_key="message-waiting"
        )
        call = repository.record_tool_call(
            turn_id=accepted.turn.id,
            skill_id="task-workflow",
            skill_version="1",
            tool_name="execution_manage.start_execution",
            tool_version="1",
            arguments={"token": "must-not-leak"},
            idempotency_key="tool-waiting",
        )
        approval, _ = repository.request_approval(
            call.id,
            reason="需要你的确认",
            impact="批准后推进受控执行",
            required_action="批准或拒绝",
            risk="high",
        )

    waiting_detail = (await client.get(f"/api/conversations/{waiting_id}")).json()
    assert waiting_detail["pending_approval"] == {
        "id": approval.id,
        "tool_call_id": call.id,
        "status": "waiting_user",
        "reason": "需要你的确认",
        "impact": "批准后推进受控执行",
        "required_action": "批准或拒绝",
        "risk": "high",
        "action_title": waiting_detail["pending_approval"]["action_title"],
        "details": waiting_detail["pending_approval"]["details"],
    }
    assert isinstance(waiting_detail["pending_approval"]["details"], list)
    assert [item["id"] for item in waiting_detail["pending_approvals"]] == [waiting_detail["pending_approval"]["id"]]

    failed = await client.post("/api/conversations", json={})
    failed_id = failed.json()["id"]
    with Session(engine) as session:
        repository = AgentRepository(session)
        accepted = repository.accept_user_message(
            failed_id, content="recover", idempotency_key="message-failed"
        )
        repository.fail_turn(accepted.turn.id, error_code="AMBIGUOUS_TOOL_EFFECT")

    failed_detail = (await client.get(f"/api/conversations/{failed_id}")).json()
    assert failed_detail["failure"] == {
        "turn_id": accepted.turn.id,
        "error_code": "AMBIGUOUS_TOOL_EFFECT",
        "message": "无法确认上一次工具操作是否已经产生副作用。",
        "resolution": "请刷新会话并核对审计记录；在人工确认前不要直接重试。",
        "retryable": False,
    }


class _CompactingRuntime(_CompletingRuntime):
    calls: list[str] = []

    async def compact_now(self, conversation_id: str):
        self.calls.append(conversation_id)
        return {"ok": True, "compaction": {"cut_message_id": "m", "summary": "## 目标\nA", "manual": True}}


@pytest.mark.asyncio
async def test_manual_compact_and_memory_events(client, engine, tmp_path, monkeypatch) -> None:
    from mo_api.kernel.hooks import HookBus
    from mo_api.kernel.session.store import SessionStore
    from mo_api.kernel.subscribers import SessionLogger
    from mo_api.kernel.hooks import Event
    from mo_api.memory import service as ms
    from mo_api.routers.conversations import get_conversation_service_dependency
    from mo_api.services.conversation_service import ConversationService

    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path / "sess"))
    svc = ms.MemoryService(engine, tmp_path / "mem.json")
    monkeypatch.setattr(ms, "_SERVICE", svc)
    service = ConversationService(engine=engine, runtime_factory=lambda repo: _CompactingRuntime(repo))
    app.dependency_overrides[get_conversation_service_dependency] = lambda: service
    try:
        cid = (await client.post("/api/conversations", json={"title": "c"})).json()["id"]
        r = await client.post(f"/api/conversations/{cid}/compact", json={})
        assert r.status_code == 200 and r.json()["ok"] and _CompactingRuntime.calls == [cid]
        bus = HookBus()
        bus.on("*", SessionLogger(SessionStore(tmp_path / "sess", fsync=False)))
        await bus.emit(Event("compaction/end", {"scope": "business", "ok": True, "cut_message_id": "u9",
                                                "summary": "## 目标\nB", "manual": True}, cid))
        svc.propose("用户只用 CPU", source_ref=f"conversation:{cid}")
        ev = (await client.get(f"/api/conversations/{cid}/memory-events")).json()
        assert ev["compactions"][0]["cut_message_id"] == "u9" and ev["compactions"][0]["manual"] is True
        assert [m["op"] for m in ev["memories"]] == ["propose"]
        assert (await client.get("/api/conversations/nope/memory-events")).status_code == 404
    finally:
        app.dependency_overrides.pop(get_conversation_service_dependency, None)
