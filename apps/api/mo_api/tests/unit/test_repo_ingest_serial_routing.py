"""Production execute graph must keep repo ingest ahead of code understanding."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command, interrupt

import mo_api.workflows.execute_graph as execute_graph
from mo_api.workflows.execute_graph import EXECUTE_EDGES
from mo_api.workflows.nodes.repo_ingest import build_worker_ingest_kwargs


def test_ingest_does_not_keep_a_fixed_edge_into_code_understanding() -> None:
    assert ("repo_ingest", "code_understanding") not in EXECUTE_EDGES
    assert any(target == "repo_ingest" for _source, target in EXECUTE_EDGES)


def test_worker_deadline_uses_the_smaller_clone_budget(monkeypatch, tmp_path) -> None:
    fake = SimpleNamespace(
        chroma_index_dir=str(tmp_path),
        repo_ingest_max_bytes=1000,
        repo_ingest_include_patterns="",
        repo_ingest_exclude_patterns="",
        repo_ingest_worker_timeout_seconds=600,
        repo_ingest_approved_clone_seconds=90,
    )
    monkeypatch.setattr(
        "mo_api.workflows.nodes.repo_ingest.get_settings",
        lambda: fake,
    )
    before = time.monotonic()
    kwargs = build_worker_ingest_kwargs("task-budget")
    remaining = kwargs["deadline"] - before
    assert 80 < remaining < 95


def _later(_state):
    return {}


def _install(monkeypatch, ingest, code):
    async def later(state):
        return _later(state)

    monkeypatch.setattr(execute_graph, "repo_ingest", ingest)
    monkeypatch.setattr(execute_graph, "code_understanding", code)
    for name in (
        "paper_research",
        "reproducibility",
        "sandbox_runner",
        "comparison_builder",
        "report_writer",
    ):
        monkeypatch.setattr(execute_graph, name, later)
    return execute_graph.build_execute_graph(MemorySaver())


async def _run(graph, state, thread_id="serial"):
    config = {"configurable": {"thread_id": thread_id}}
    await graph.ainvoke(state, config)
    await graph.aget_state(config)
    return await graph.aget_state(config)


@pytest.mark.asyncio
async def test_two_expansion_loops_run_code_understanding_once(monkeypatch):
    calls: list[str] = []

    async def ingest(state):
        seen = len(state.get("ingested_repos") or [])
        calls.append(f"ingest-{seen}")
        evidence = [{"id": "e1"}]
        if seen < 4:
            return Command(
                update={
                    "ingested_repos": ["repo"] * (seen + 1),
                    "evidence_items": evidence,
                },
                goto="repo_ingest",
            )
        return {
            "ingested_repos": ["repo"] * (seen + 1),
            "evidence_items": evidence + [{"id": "e2"}],
        }

    async def code(state):
        calls.append(f"code-{len(state.get('ingested_repos') or [])}")
        return {
            "code_insights": [{"id": "c1"}],
            "evidence_items": list(state.get("evidence_items") or []),
        }

    graph = _install(monkeypatch, ingest, code)
    snapshot = await _run(graph, {"task_id": "t", "phase": 0, "evidence_items": []})
    assert calls == [
        "ingest-0",
        "ingest-1",
        "ingest-2",
        "ingest-3",
        "ingest-4",
        "code-5",
    ]
    assert [item["id"] for item in snapshot.values["evidence_items"]] == ["e1", "e2"]


@pytest.mark.asyncio
async def test_card_failure_loop_does_not_start_code_understanding_early(monkeypatch):
    calls: list[str] = []

    async def ingest(state):
        calls.append("ingest")
        seen = calls.count("ingest")
        evidence = [{"id": "e1"}]
        if seen < 3:
            return Command(
                update={"evidence_items": evidence},
                goto="repo_ingest",
            )
        return {"evidence_items": evidence}

    async def code(state):
        calls.append("code")
        return {"evidence_items": list(state.get("evidence_items") or [])}

    graph = _install(monkeypatch, ingest, code)
    snapshot = await _run(graph, {"task_id": "t", "evidence_items": []}, "card")
    assert calls == ["ingest", "ingest", "ingest", "code"]
    assert snapshot.values["evidence_items"] == [{"id": "e1"}]


@pytest.mark.asyncio
async def test_plain_completion_and_skip_still_reach_code_understanding(monkeypatch):
    calls: list[str] = []

    async def ingest(state):
        calls.append("ingest")
        if state.get("disabled"):
            return {}
        return {"evidence_items": [{"id": "e1"}]}

    async def code(state):
        calls.append("code")
        return {}

    graph = _install(monkeypatch, ingest, code)
    await _run(graph, {"task_id": "plain", "evidence_items": []}, "plain")
    await _run(graph, {"task_id": "skip", "disabled": True, "evidence_items": []}, "skip")
    assert calls == ["ingest", "code", "ingest", "code"]


@pytest.mark.asyncio
async def test_interrupt_does_not_run_code_understanding_until_resume(monkeypatch):
    calls: list[str] = []

    async def ingest(state):
        calls.append("ingest")
        if calls.count("ingest") == 1:
            interrupt({"reason": "INDEX_EXPANSION_APPROVAL_REQUIRED"})
        return {"evidence_items": [{"id": "e1"}]}

    async def code(state):
        calls.append("code")
        return {"evidence_items": list(state.get("evidence_items") or [])}

    graph = _install(monkeypatch, ingest, code)
    config = {"configurable": {"thread_id": "interrupt"}}
    await graph.ainvoke({"task_id": "t", "evidence_items": []}, config)
    paused = await graph.aget_state(config)
    assert calls == ["ingest"]
    assert paused.next == ("repo_ingest",)
    await graph.ainvoke(Command(resume={"approved": True}), config)
    done = await graph.aget_state(config)
    assert calls == ["ingest", "ingest", "code"]
    assert [item["id"] for item in done.values["evidence_items"]] == ["e1"]
