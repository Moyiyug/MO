"""HTTP contract for global and notebook lens preferences."""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from mo_api.main import app


async def _notebook(client) -> str:
    created = await client.post("/api/conversations", json={"title": "偏好"})
    assert created.status_code == 201
    return created.json()["id"]


def _counts(engine) -> tuple[int, int]:
    with engine.connect() as connection:
        settings = connection.execute(text("SELECT COUNT(*) FROM notebook_settings")).scalar_one()
        preferences = connection.execute(text("SELECT COUNT(*) FROM learning_preferences")).scalar_one()
    return int(settings), int(preferences)


def _public(response) -> None:
    text_body = response.text
    assert "Traceback" not in text_body
    assert "site-packages" not in text_body
    assert "sqlite" not in text_body.lower()
    assert "D:\\" not in text_body
    assert ".env" not in text_body


@pytest.mark.asyncio
async def test_get_learning_preferences_writes_nothing(client, engine) -> None:
    notebook_id = await _notebook(client)
    before = _counts(engine)
    global_body = await client.get("/api/settings/learning-preferences")
    notebook_body = await client.get(f"/api/notebooks/{notebook_id}/settings")
    assert global_body.status_code == 200
    assert global_body.json() == {"lens": "engineering", "level": "intermediate", "response_length": "default", "chat_mode": "default", "revision": 0}
    assert notebook_body.status_code == 200
    body = notebook_body.json()
    assert body["lens"] == "engineering"
    assert body["revision"] == 1
    assert body["level"] == "intermediate"
    assert _counts(engine) == before == (1, 0)


@pytest.mark.asyncio
async def test_patch_and_legacy_put_http_contract(client, engine) -> None:
    notebook_id = await _notebook(client)
    missing = await client.patch(
        "/api/notebooks/missing-notebook/settings",
        json={"lens": "balanced", "expected_revision": 0},
    )
    assert missing.status_code == 404
    assert missing.json()["error"] == "NOT_FOUND"
    _public(missing)

    empty = await client.patch(f"/api/notebooks/{notebook_id}/settings", json={"expected_revision": 0})
    unknown = await client.patch(
        f"/api/notebooks/{notebook_id}/settings",
        json={"nickname": "x", "expected_revision": 0},
    )
    null_lens = await client.patch(
        f"/api/notebooks/{notebook_id}/settings",
        json={"lens": None, "expected_revision": 0},
    )
    illegal = await client.patch(
        "/api/settings/learning-preferences",
        json={"lens": "expert", "expected_revision": 0},
    )
    for response in (empty, unknown, null_lens, illegal):
        assert response.status_code == 422
        assert response.json()["error"] == "validation_error"
        _public(response)

    patched = await client.patch(
        f"/api/notebooks/{notebook_id}/settings",
        json={"goal": "搞懂队列", "expected_revision": 1},
    )
    assert patched.status_code == 200
    assert patched.json()["goal"] == "搞懂队列"
    assert patched.json()["lens"] == "engineering"
    assert patched.json()["revision"] == 2

    stale = await client.patch(
        f"/api/notebooks/{notebook_id}/settings",
        json={"lens": "implementation", "expected_revision": 0},
    )
    assert stale.status_code == 409
    assert stale.json() == {
        "error": "SETTINGS_CONFLICT",
        "detail": "设置已在其他页面修改，请载入最新设置后重试。",
    }
    _public(stale)
    assert (await client.get(f"/api/notebooks/{notebook_id}/settings")).json()["lens"] == "engineering"

    put_lens = await client.put(
        f"/api/notebooks/{notebook_id}/settings",
        json={"goal": "搞懂队列", "lens": "engineering"},
    )
    assert put_lens.status_code == 422
    kept = await client.put(
        f"/api/notebooks/{notebook_id}/settings",
        json={"goal": "新目标", "level": "beginner", "focus": "", "chat_mode": "tutor", "response_length": "default"},
    )
    assert kept.status_code == 200
    assert kept.json()["lens"] == "engineering"
    assert kept.json()["goal"] == "新目标"
    assert kept.json()["chat_mode"] == "tutor"

    explicit = await client.put(
        f"/api/notebooks/{notebook_id}/settings",
        json={"goal": "新目标", "lens": "implementation", "expected_revision": kept.json()["revision"]},
    )
    assert explicit.status_code == 200
    assert explicit.json()["lens"] == "implementation"
    assert explicit.json()["chat_mode"] == "default"

    archived = await client.delete(f"/api/conversations/{notebook_id}")
    assert archived.status_code == 204
    denied = await client.patch(
        f"/api/notebooks/{notebook_id}/settings",
        json={"lens": "engineering", "expected_revision": explicit.json()["revision"]},
    )
    assert denied.status_code == 409
    assert denied.json()["error"] == "NOTEBOOK_ARCHIVED"
    _public(denied)
    readable = await client.get(f"/api/notebooks/{notebook_id}/settings")
    assert readable.status_code == 200
    assert readable.json()["lens"] == "implementation"
    assert readable.json()["revision"] == explicit.json()["revision"]


@pytest.mark.asyncio
async def test_global_patch_is_local_and_does_not_touch_notebooks(client, engine) -> None:
    notebook_id = await _notebook(client)
    remote = ASGITransport(app=app, client=("8.8.8.8", 9))
    async with AsyncClient(transport=remote, base_url="http://test") as outsider:
        forbidden = await outsider.patch(
            "/api/settings/learning-preferences",
            json={"lens": "implementation", "expected_revision": 0},
        )
    assert forbidden.status_code == 403
    _public(forbidden)

    origin = await client.patch(
        "/api/settings/learning-preferences",
        json={"lens": "implementation", "expected_revision": 0},
        headers={"origin": "http://evil.example"},
    )
    assert origin.status_code == 403

    plain = await client.patch(
        "/api/settings/learning-preferences",
        content=b'{"lens":"implementation","expected_revision":0}',
        headers={"content-type": "text/plain"},
    )
    assert plain.status_code == 415

    saved = await client.patch(
        "/api/settings/learning-preferences",
        json={"lens": "implementation", "expected_revision": 0},
    )
    assert saved.status_code == 200
    assert saved.json() == {"lens": "implementation", "level": "intermediate", "response_length": "default", "chat_mode": "default", "revision": 1}
    notebook = await client.get(f"/api/notebooks/{notebook_id}/settings")
    assert notebook.json()["lens"] == "engineering"
    assert notebook.json()["revision"] == 1
    assert _counts(engine) == (1, 1)
