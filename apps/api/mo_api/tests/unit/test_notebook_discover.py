"""Discover-sources dialog: paper wrapper, run persistence, in-notebook marks, batch add."""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient
from sqlmodel import Session

from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services import notebook_discover as nd
from mo_api.services.notebook_service import NotebookService
from mo_api.storage.agent_repository import AgentRepository


class FakeGateway:
    def __init__(self):
        self.calls = []

    async def complete_recipe(self, recipe_id, messages, **kw):
        self.calls.append(recipe_id)
        if recipe_id == "discovery.paper_queries":
            return json.dumps({"queries": ["hierarchical navigable small world graphs", "approximate nearest neighbor benchmark"]})
        if recipe_id == "discovery.paper_rerank":
            papers = json.loads(messages[-1]["content"])["papers"]
            items = []
            for p in papers:
                ok = "cooking" not in p["title"].lower()
                items.append({"id": p["id"], "score": 0.9 if ok else 0.1, "role": "original", "reason": "提出了 HNSW"})
            return json.dumps({"items": items})
        return "{}"


class FakeSource:
    def __init__(self, name, records):
        self.name, self.records = name, records

    async def search(self, query, limit=10):
        return list(self.records)


class FakeRegistry:
    def __init__(self, sources):
        self._s = sources
        self.status = {s.name: "ok" for s in sources}

    def available(self):
        return self._s

    def mark(self, name, status):
        self.status[name] = status


HNSW = PaperRecord(ids=PaperIds(arxiv_id="1603.09320"), title="Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs",
                   abstract="We present a graph-based approximate nearest neighbor search.", year=2016, cited_by_count=1500)
HNSW_OA = PaperRecord(ids=PaperIds(doi="10.1109/TPAMI.2018.2889473", openalex_id="W1"), title="Efficient and Robust Approximate Nearest Neighbor Search Using Hierarchical Navigable Small World Graphs",
                      year=2018, cited_by_count=1700)
NOISE = PaperRecord(ids=PaperIds(doi="10.1/cook"), title="Cooking with graphs", year=2020)


def test_discover_papers_merges_reranks_and_drops_irrelevant() -> None:
    gw = FakeGateway()
    reg = FakeRegistry([FakeSource("arxiv", [HNSW, NOISE]), FakeSource("openalex", [HNSW_OA])])
    items, note = asyncio.run(nd.discover_papers("学习 HNSW 向量检索", [], gateway=gw, registry=reg))
    assert note is None
    assert gw.calls == ["discovery.paper_queries", "discovery.paper_rerank"]
    assert len(items) == 1  # duplicates merged, cooking paper dropped by rerank
    it = items[0]
    assert it["key"] == "arxiv:1603.09320" and it["add_ref"] == "arxiv:1603.09320"
    assert it["reason"] == "提出了 HNSW" and it["fulltext"]


def test_discover_run_marks_existing_and_never_touches_chat(engine, monkeypatch) -> None:
    async def fake_repos(goal, existing, *, gateway, adapter=None, limit=6):
        return [{"kind": "repo", "key": "https://github.com/nmslib/hnswlib", "title": "nmslib/hnswlib",
                 "url": "https://github.com/nmslib/hnswlib", "add_ref": "https://github.com/nmslib/hnswlib", "score": 0.9}], None

    monkeypatch.setattr(nd, "discover_repos", fake_repos)
    reg = FakeRegistry([FakeSource("arxiv", [HNSW])])
    with Session(engine, expire_on_commit=False) as session:
        nb = AgentRepository(session).create_conversation(title=None)
        svc = nd.DiscoverService(session)
        row = svc.start(nb.id, "学习 HNSW", ["repo", "paper"])
        asyncio.run(svc.run(row.id, gateway=FakeGateway(), registry=reg))
        out = nd.public(svc.get(nb.id))
        assert out["status"] == "done" and out["repos"][0]["in_notebook"] is False
        assert out["papers"][0]["title"].startswith("Efficient")
        page = AgentRepository(session).page_messages(nb.id, limit=10)
        assert page[0] == []  # results stay out of the chat prefix


def test_batch_add_reports_each_item(engine, monkeypatch) -> None:
    from mo_api.main import app
    from mo_api.services.notebook_ingest import SourceIngestError

    async def fake_paper(self, notebook_id, ref, **kw):
        raise SourceIngestError("PAPER_FETCH_FAILED", "抓取失败")

    monkeypatch.setattr(NotebookService, "add_paper", fake_paper)
    with Session(engine) as session:
        nb = AgentRepository(session).create_conversation(title=None)
    client = TestClient(app)
    res = client.post(f"/api/notebooks/{nb.id}/sources/batch", json={"items": [{"kind": "paper", "ref": "arxiv:1"}, {"kind": "x", "ref": "y"}]})
    assert res.status_code == 200
    body = res.json()
    assert body["added"] == 0 and [r["error"] for r in body["results"]] == ["PAPER_FETCH_FAILED", "KIND_INVALID"]
    assert client.get(f"/api/notebooks/{nb.id}/discover/latest").json() is None


def test_public_recomputes_in_notebook_from_current_sources(engine, monkeypatch) -> None:
    from types import SimpleNamespace

    with Session(engine, expire_on_commit=False) as session:
        nb = AgentRepository(session).create_conversation(title=None)
        svc = nd.DiscoverService(session)
        row = svc.start(nb.id, "学习 HNSW", ["repo"])
        svc._save(row.id, status="done", repos=[{"kind": "repo", "key": "https://github.com/nmslib/hnswlib", "in_notebook": False}],
                  papers=[{"kind": "paper", "key": "arxiv:1603.09320", "in_notebook": True}])
        monkeypatch.setattr(NotebookService, "list_sources", lambda self, _id: [
            SimpleNamespace(kind="repo", url="https://github.com/nmslib/hnswlib/", paper=None)])
        out = nd.public(svc.get(nb.id), session)
        assert out["repos"][0]["in_notebook"] is True  # added after the run
        assert out["papers"][0]["in_notebook"] is False  # deleted after the run
