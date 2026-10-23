"""Notebook HTTP API: create/list/rename, sources (text/url/upload/task), notes, export."""

from __future__ import annotations

import pytest

from mo_api.services import notebook_ingest


@pytest.mark.asyncio
async def test_notebook_lifecycle(client, created_task_id, monkeypatch) -> None:
    created = await client.post("/api/conversations", json={"title": "未命名笔记本"})
    notebook_id = created.json()["id"]

    text = await client.post(
        f"/api/notebooks/{notebook_id}/sources",
        json={"kind": "text", "title": "粘贴", "text": "RAG 框架需要可复现的评测。"},
    )
    assert text.status_code == 201 and text.json()["ref"] == "S1"

    task = await client.post(f"/api/notebooks/{notebook_id}/sources", json={"kind": "task", "task_id": created_task_id})
    assert task.status_code == 201 and task.json()["kind"] == "task"
    assert task.json()["title"].startswith("对比两个 RAG 框架")

    blocked = await client.post(
        f"/api/notebooks/{notebook_id}/sources", json={"kind": "url", "url": "http://127.0.0.1:8000/health"}
    )
    assert blocked.status_code == 422 and blocked.json()["error"] == "URL_BLOCKED"

    async def fake_fetch(url: str):
        return notebook_ingest.ParsedSource(title="网页", text="网页正文" * 30, mime_type="text/html", final_url=url)

    monkeypatch.setattr("mo_api.routers.notebooks.fetch_url", fake_fetch)
    page = await client.post(
        f"/api/notebooks/{notebook_id}/sources", json={"kind": "url", "url": "https://example.com/a"}
    )
    assert page.status_code == 201 and page.json()["kind"] == "url"

    upload = await client.post(
        f"/api/notebooks/{notebook_id}/sources/upload",
        files={"file": ("a.md", "# 标题\n正文内容".encode(), "text/markdown")},
    )
    assert upload.status_code == 201 and upload.json()["ref"] == "S4"
    bad = await client.post(
        f"/api/notebooks/{notebook_id}/sources/upload", files={"file": ("a.exe", b"MZ", "application/octet-stream")}
    )
    assert bad.status_code == 422

    toggled = await client.patch(f"/api/notebooks/{notebook_id}/sources/{text.json()['id']}", json={"enabled": False})
    assert toggled.json()["enabled"] is False
    detail = await client.get(f"/api/notebooks/{notebook_id}/sources/{page.json()['id']}")
    assert detail.json()["chunks"][0]["ref"] == "S3.1"

    note = await client.post(f"/api/notebooks/{notebook_id}/notes", json={"content": "我的笔记\n第二行"})
    assert note.status_code == 201 and note.json()["title"] == "我的笔记"
    blank = await client.post(f"/api/notebooks/{notebook_id}/notes", json={"title": "新笔记", "origin": "manual"})
    assert blank.status_code in (200, 201), blank.text
    assert (await client.post(f"/api/notebooks/{notebook_id}/notes", json={"origin": "manual"})).status_code == 422
    await client.delete(f"/api/notebooks/{notebook_id}/notes/{blank.json()['id']}")
    as_source = await client.post(f"/api/notebooks/{notebook_id}/notes/{note.json()['id']}/to-source")
    assert as_source.json()["kind"] == "note"

    renamed = await client.patch(f"/api/notebooks/{notebook_id}", json={"title": "RAG 笔记本"})
    assert renamed.status_code == 204
    listing = await client.get("/api/notebooks")
    item = listing.json()["items"][0]
    assert item["title"] == "RAG 笔记本"
    assert item["source_count"] == 5 and item["note_count"] == 1
    assert item["task_titles"]

    options = await client.get("/api/notebooks/task-options", params={"q": "RAG"})
    assert options.json()[0]["task_id"] == created_task_id

    exported = await client.post(f"/api/notebooks/{notebook_id}/notes/export", params={"format": "docx"})
    assert exported.status_code == 200 and exported.content[:2] == b"PK"

    removed = await client.delete(f"/api/notebooks/{notebook_id}/sources/{text.json()['id']}")
    assert removed.status_code == 204
    archived = await client.delete(f"/api/conversations/{notebook_id}")
    assert archived.status_code == 204
    assert (await client.get("/api/notebooks")).json()["items"] == []


@pytest.mark.asyncio
async def test_notebook_settings_guide_repo_and_studio_endpoints(client, monkeypatch) -> None:
    from mo_api.services import notebook_repo, notebook_studio

    created = await client.post("/api/conversations", json={"title": "学习"})
    notebook_id = created.json()["id"]

    settings = await client.put(
        f"/api/notebooks/{notebook_id}/settings",
        json={"goal": "搞懂插入流程", "level": "beginner", "focus": "", "chat_mode": "tutor", "response_length": "default"},
    )
    assert settings.status_code == 200
    assert (await client.get(f"/api/notebooks/{notebook_id}/settings")).json()["chat_mode"] == "tutor"
    bad = await client.put(f"/api/notebooks/{notebook_id}/settings", json={"level": "god"})
    assert bad.status_code == 422

    empty_guide = (await client.get(f"/api/notebooks/{notebook_id}/guide")).json()
    assert empty_guide["source_count"] == 0 and empty_guide["has_repo"] is False

    no_sources = await client.post(f"/api/notebooks/{notebook_id}/studio", json={"kind": "study_guide"})
    assert no_sources.status_code == 422 and no_sources.json()["error"] == "NO_SOURCES"

    async def fake_github(url: str):
        return notebook_repo.RepoMaterial(
            title="fresh 代码仓库",
            url="https://github.com/demo/fresh",
            task_id=None,
            chunks=[
                notebook_repo.RepoChunk("仓库：demo/fresh", {"section": "overview", "pin": True}),
                notebook_repo.RepoChunk("源码 fresh/core.py 第 1-2 行\n```python\ndef run():\n    return 1\n```",
                                        {"section": "code", "path": "fresh/core.py", "start_line": 1, "end_line": 2}),
            ],
            meta={"origin": "github", "repo_name": "fresh", "summary": "fresh repo"},
        )

    monkeypatch.setattr(notebook_repo, "fetch_github", fake_github)
    invalid = await client.post(f"/api/notebooks/{notebook_id}/sources", json={"kind": "repo", "url": "https://example.com/x"})
    assert invalid.status_code == 422 and invalid.json()["error"] == "REPO_URL_INVALID"
    repo = await client.post(f"/api/notebooks/{notebook_id}/sources", json={"kind": "repo", "url": "demo/fresh"})
    assert repo.status_code == 201 and repo.json()["kind"] == "repo" and repo.json()["origin"] == "github"
    source_id = repo.json()["id"]

    tree = (await client.get(f"/api/notebooks/{notebook_id}/sources/{source_id}/tree")).json()
    keys = [node["key"] for node in tree["nodes"]]
    assert "file:fresh/core.py" in keys
    updated = await client.put(
        f"/api/notebooks/{notebook_id}/sources/{source_id}/tree", json={"disabled_nodes": ["file:fresh/core.py"]}
    )
    assert {n["key"]: n["enabled"] for n in updated.json()["nodes"]}["file:fresh/core.py"] is False
    file_view = await client.get(f"/api/notebooks/{notebook_id}/sources/{source_id}/file", params={"path": "fresh/core.py"})
    assert file_view.status_code == 200 and "def run" in file_view.json()["text"]
    missing = await client.get(f"/api/notebooks/{notebook_id}/sources/{source_id}/file", params={"path": "nope.py"})
    assert missing.status_code == 404

    guide = (await client.get(f"/api/notebooks/{notebook_id}/guide")).json()
    assert guide["has_repo"] and guide["questions"]
    assert (await client.get("/api/notebooks/repo-options")).status_code == 200

    launched: list[str] = []
    monkeypatch.setattr(notebook_studio, "launch", lambda note_id: launched.append(note_id))
    started = await client.post(f"/api/notebooks/{notebook_id}/studio", json={"kind": "principles", "focus": "run"})
    assert started.status_code == 202 and started.json()["status"] == "generating" and launched == [started.json()["id"]]
    assert started.json()["meta"]["preference_snapshot"] == {"schema_version": 1, "lens": "engineering"}
    assert started.json()["meta"]["settings"]["lens"] == "engineering"
    assert started.json()["meta"]["focus"] == "run"
    notes = (await client.get(f"/api/notebooks/{notebook_id}/notes")).json()
    assert notes[0]["kind"] == "principles" and notes[0]["meta"]["stage"] == "collecting"
    progress = await client.patch(
        f"/api/notebooks/{notebook_id}/notes/{notes[0]['id']}", json={"progress": {"answers": {"q1": "a"}}}
    )
    assert progress.json()["meta"]["progress"]["answers"] == {"q1": "a"}
    single = await client.post(f"/api/notebooks/{notebook_id}/notes/{notes[0]['id']}/export?format=md")
    assert single.status_code == 200


@pytest.mark.asyncio
async def test_guided_http_projects_the_session_lens(client, monkeypatch) -> None:
    from mo_api.services import notebook_guided

    notebook_id = (await client.post("/api/conversations", json={"title": "引导"})).json()["id"]
    text = await client.post(
        f"/api/notebooks/{notebook_id}/sources",
        json={"kind": "text", "title": "笔记", "text": "插入先写层，再连边，查询读取已经写入的层。"},
    )
    assert text.status_code == 201
    launched: list[str] = []
    monkeypatch.setattr(notebook_guided, "launch", lambda session_id: launched.append(session_id))

    started = await client.post(
        f"/api/notebooks/{notebook_id}/guided/start", json={"goal": "读懂插入", "level": "mainline"}
    )
    assert started.status_code == 202 and launched
    session_body = started.json()["session"]
    assert session_body["preference_snapshot"] == {"schema_version": 1, "lens": "engineering"}
    assert launched == [session_body["id"]]
    current = await client.get(f"/api/notebooks/{notebook_id}/guided")
    assert current.json()["session"]["preference_snapshot"]["lens"] == "engineering"

    patched = await client.patch(
        f"/api/notebooks/{notebook_id}/settings",
        json={"lens": "implementation", "expected_revision": 1},
    )
    assert patched.status_code == 200
    unchanged = await client.get(f"/api/notebooks/{notebook_id}/guided")
    assert unchanged.json()["session"]["id"] == session_body["id"]
    assert unchanged.json()["session"]["preference_snapshot"]["lens"] == "engineering"


@pytest.mark.asyncio
async def test_concept_mastery_is_shared_per_notebook_concept(client) -> None:
    notebook_id = (await client.post("/api/conversations", json={"title": "掌握度"})).json()["id"]
    other_id = (await client.post("/api/conversations", json={"title": "另一个"})).json()["id"]
    url = f"/api/notebooks/{notebook_id}/mastery"

    first = await client.put(url, json={"term": "`addPoint()`", "status": "review", "note_id": "n1"})
    assert first.status_code == 200
    assert first.json()["concept_key"] == "addpoint" and first.json()["attempts"] == 1
    # Same concept written differently (as quiz / guided learning would) updates the same row.
    second = await client.put(url, json={"term": " AddPoint ", "status": "mastered", "source": "quiz"})
    body = second.json()
    assert body["concept_key"] == "addpoint" and body["status"] == "mastered"
    assert (body["attempts"], body["mastered_count"], body["review_count"]) == (2, 1, 1)
    assert body["last_source"] == "quiz"
    await client.put(url, json={"term": "`M_` / `maxM0_`", "status": "review"})

    listed = (await client.get(url)).json()
    assert {row["concept_key"] for row in listed} == {"addpoint", "m_ / maxm0_"}
    assert (await client.get(f"/api/notebooks/{other_id}/mastery")).json() == []

    bad = await client.put(url, json={"term": "x", "status": "maybe"})
    assert bad.status_code == 422
    assert (await client.put("/api/notebooks/missing/mastery", json={"term": "x", "status": "review"})).status_code == 404

    reset = await client.post(f"{url}/reset", json={"terms": ["addPoint"]})
    assert reset.json() == {"reset": 1}
    assert [row["concept_key"] for row in (await client.get(url)).json()] == ["m_ / maxm0_"]
    assert (await client.post(f"{url}/reset", json={})).json() == {"reset": 1}
