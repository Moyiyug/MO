"""补论文证据: a failed or empty web scout still reads the task's own papers."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.models.task import TaskCreateRequest
from mo_api.services.agent_research_facade import AgentDomainServiceFacade
from mo_api.services.papers import deep_read as deep_mod
from mo_api.services.papers import run as run_mod
from mo_api.services.papers.deep_read import DeepReadResult
from mo_api.services.task_service import TaskService


def _patch(monkeypatch, scout, seen):
    monkeypatch.setattr(run_mod, "run_paper_scout", scout)
    import mo_api.adapters.model_gateway.gateway as gw

    monkeypatch.setattr(gw, "get_model_gateway", lambda: None)

    async def fake_deep(**kw):
        seen.update(kw)
        return DeepReadResult(status="ok", papers=["Malkov2016"], evidence_ids=["e1"], answer="5.6 hours")

    monkeypatch.setattr(deep_mod, "deep_read_gap", fake_deep)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["raises", "skipped"])
async def test_task_papers_read_when_scout_fails(engine, monkeypatch, mode) -> None:
    async def scout(**kw):
        if mode == "raises":
            raise RuntimeError("search provider 429")
        return SimpleNamespace(status="skipped", skip_reason="没有找到足够相关的论文", cards=[], picks=[])

    seen: dict = {}
    _patch(monkeypatch, scout, seen)
    with Session(engine) as session:
        task = TaskService(session).create_task(TaskCreateRequest(
            goal="hnswlib", repo_urls=["https://github.com/nmslib/hnswlib"],
            paper_urls=["https://arxiv.org/abs/1603.09320"],
        ))
        result = await AgentDomainServiceFacade(session=session, execution_service=None).invoke(
            "research_read.scout_papers", {"task_id": task.task_id, "gap_query": "M 与召回"},
        )
    assert result.ok, result.error
    assert seen["task_paper_urls"] == ("https://arxiv.org/abs/1603.09320",)
    assert result.data["deep_read"]["status"] == "ok"
    assert result.data["status"] == "task_papers_read"


@pytest.mark.asyncio
async def test_scout_failure_without_task_papers_still_fails(engine, monkeypatch) -> None:
    async def scout(**kw):
        raise RuntimeError("boom")

    _patch(monkeypatch, scout, {})
    with Session(engine) as session:
        task = TaskService(session).create_task(TaskCreateRequest(goal="x", repo_urls=[]))
        result = await AgentDomainServiceFacade(session=session, execution_service=None).invoke(
            "research_read.scout_papers", {"task_id": task.task_id, "gap_query": "q"},
        )
    assert not result.ok
