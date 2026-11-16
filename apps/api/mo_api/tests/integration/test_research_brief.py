import pytest


@pytest.mark.asyncio
async def test_research_brief_edit_refresh_and_export(client):
    created = await client.post("/api/proposals", json={"mode": "discussion", "seed": "研究问题"})
    cid = created.json()["conversation_id"]
    url = f"/api/proposals/{cid}/brief"
    original = await client.get(url)
    assert original.status_code == 200
    assert original.json()["version"] == 0
    refreshed = (await client.post(f"{url}/refresh")).json()
    assert refreshed["version"] == 1
    assert "研究问题" in refreshed["markdown"]
    edited = await client.patch(url, json={
        "base_version": 1, "sections": {"conclusion": "用户的判断 [查看运行](/repro/abc123)"},
    })
    assert edited.status_code == 200
    assert edited.json()["version"] == 2
    assert (await client.patch(url, json={
        "base_version": 1, "sections": {"conclusion": "旧版本"},
    })).status_code == 409
    await client.patch(f"/api/proposals/{cid}/research", json={
        "base_version": 0, "values": {"open_questions": "补做对照"},
    })
    updated = (await client.post(f"{url}/refresh")).json()
    assert updated["version"] == 3
    assert "用户的判断" in updated["markdown"]
    assert "[查看运行](/repro/abc123)" in updated["markdown"]
    assert "补做对照" in updated["markdown"]
    assert (await client.post(f"{url}/refresh")).json() == updated
    reset = (await client.patch(url, json={
        "base_version": 3, "sections": {"conclusion": None},
    })).json()
    section = next(item for item in reset["sections"] if item["key"] == "conclusion")
    assert not section["edited"]
    assert section["content"] == section["generated_content"]
