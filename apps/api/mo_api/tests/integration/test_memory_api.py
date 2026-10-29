"""Settings → 记忆 API: create / dedupe / search / edit / delete / restore / audit / settings."""

from __future__ import annotations

import pytest

from mo_api.memory import service as ms


@pytest.fixture
def mem(engine, tmp_path, monkeypatch):
    svc = ms.MemoryService(engine, tmp_path / "memory_settings.json")
    monkeypatch.setattr(ms, "_SERVICE", svc)
    return svc


async def test_memory_crud_flow(client, mem):
    r = await client.post("/api/memory", json={"content": "用户偏好先给结论再展开", "kind": "preference"})
    assert r.status_code == 200 and r.json()["op"] == "add"
    mid = r.json()["item"]["id"]
    assert (await client.post("/api/memory", json={"content": "用户偏好先给结论，再展开"})).json()["op"] == "noop"
    bad = await client.post("/api/memory", json={"content": "我的 token: abcdefghijkl"})
    assert bad.status_code == 422 and bad.json()["error"] == "SECRET"
    found = (await client.get("/api/memory", params={"q": "结论"})).json()
    assert [i["id"] for i in found["items"]] == [mid] and found["settings"]["retrieval"] is True
    assert (await client.patch(f"/api/memory/{mid}", json={"content": "先给结论"})).json()["content"] == "先给结论"
    assert (await client.delete(f"/api/memory/{mid}")).json()["ok"] is True
    assert (await client.get("/api/memory")).json()["items"] == []
    rr = await client.post(f"/api/memory/{mid}/restore", json={})
    assert rr.json().get("status") == "active", rr.text
    acts = [a["action"] for a in (await client.get(f"/api/memory/{mid}/audit")).json()["items"]]
    assert acts == ["create", "update", "delete", "restore"]
    assert (await client.delete("/api/memory/nope")).status_code == 404


async def test_memory_settings(client, mem):
    assert (await client.put("/api/memory/settings/current", json={"retrieval": False})).json() == \
        {"retrieval": False, "auto_extract": True, "confirm_user_scope": True}
    assert (await client.get("/api/memory/settings/current")).json()["retrieval"] is False


async def test_proposal_confirm_reject_revert_endpoints(client, mem):
    p = mem.propose("用户只用 CPU 跑实验", source_ref="conversation:c1").item
    assert (await client.get("/api/memory")).json()["items"] == []
    r = await client.post(f"/api/memory/{p['id']}/confirm", json={})
    assert r.status_code == 200 and r.json()["op"] == "add" and r.json()["item"]["status"] == "active"
    assert (await client.post(f"/api/memory/{p['id']}/confirm", json={})).status_code == 404
    q = mem.propose("回答先给结论", source_ref="conversation:c1").item
    rj = await client.post(f"/api/memory/{q['id']}/reject", json={})
    assert rj.json().get("status") == "rejected", rj.text
    rv = await client.post(f"/api/memory/{p['id']}/revert", json={})
    assert rv.json()["ok"] is True and (await client.get("/api/memory")).json()["items"] == []
