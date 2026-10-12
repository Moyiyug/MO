"""Resume contract for the execute graph, with stub nodes and an in-memory saver."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START
from langgraph.types import Command

from mo_api.workflows import execute_graph as eg

_ORDER = [
    "repo_ingest",
    "code_understanding",
    "paper_research",
    "reproducibility",
    "sandbox_runner",
    "comparison_builder",
    "report_writer",
]


def _make(name: str, visited: list[str]):
    async def _node(state):
        del state
        visited.append(name)
        return {}

    return _node


@pytest.fixture
def stub_graph(monkeypatch):
    visited: list[str] = []
    for name in _ORDER:
        monkeypatch.setattr(eg, name, _make(name, visited))
    return eg.build_execute_graph(InMemorySaver()), visited


def _config(thread: str) -> dict:
    return {"configurable": {"thread_id": thread}}


def _initial_state() -> dict:
    return {"task_id": "t-contract", "goal": "g", "repo_urls": [], "paper_urls": []}


async def test_full_run_visits_nodes_in_order(stub_graph) -> None:
    graph, visited = stub_graph
    await graph.ainvoke(_initial_state(), _config("full"))
    assert visited == _ORDER


@pytest.mark.parametrize("paused_after", _ORDER[:-1])
async def test_patch_preserving_route_resumes_to_next_node(stub_graph, paused_after) -> None:
    graph, visited = stub_graph
    config = _config(f"pause-{paused_after}")
    await graph.ainvoke(_initial_state(), config, interrupt_after=[paused_after])
    snapshot = await graph.aget_state(config)
    expected_next = _ORDER[_ORDER.index(paused_after) + 1]
    assert tuple(snapshot.next) == (expected_next,)

    pending = [str(node) for node in snapshot.next]
    await graph.aupdate_state(config, Command(update={"disabled_node_ids": []}, goto=pending))
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER[_ORDER.index(paused_after) + 1 :]


async def test_plain_update_after_command_routed_node_loses_route(stub_graph) -> None:
    """Documents the LangGraph trap fixed in execution_service; do not 'fix' this test."""
    graph, _ = stub_graph
    config = _config("hazard")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["repo_ingest"])
    await graph.aupdate_state(config, {"disabled_node_ids": []})
    snapshot = await graph.aget_state(config)
    assert tuple(snapshot.next) == ()


async def test_update_as_start_reruns_everything(stub_graph) -> None:
    graph, visited = stub_graph
    config = _config("restart")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["paper_research"])
    await graph.aupdate_state(config, {"goal": "g2"}, as_node=START)
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER


async def test_repo_ingest_self_loop_survives_patch(monkeypatch) -> None:
    visited: list[str] = []
    for name in _ORDER[1:]:
        monkeypatch.setattr(eg, name, _make(name, visited))
    calls = {"n": 0}

    async def _ingest(state):
        del state
        visited.append("repo_ingest")
        calls["n"] += 1
        if calls["n"] == 1:
            return Command(update={}, goto="repo_ingest")
        return {}

    monkeypatch.setattr(eg, "repo_ingest", _ingest)
    graph = eg.build_execute_graph(InMemorySaver())
    config = _config("loop")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["repo_ingest"])
    snapshot = await graph.aget_state(config)
    assert tuple(snapshot.next) == ("repo_ingest",)
    await graph.aupdate_state(
        config, Command(update={"disabled_node_ids": []}, goto=[str(n) for n in snapshot.next])
    )
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER
