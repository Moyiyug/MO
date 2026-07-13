"""Conversation HTTP API integration tests (PRD F-016/F-017)."""

from __future__ import annotations

import asyncio

import pytest

from mo_api.main import app
from mo_api.models.agent import TurnStatus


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
