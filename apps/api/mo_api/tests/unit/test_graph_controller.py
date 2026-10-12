"""GraphController is the only writer of checkpoint state outside the graph."""

from __future__ import annotations

from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from mo_api.workflows import execute_graph as eg
from mo_api.workflows.graph_controller import GraphController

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


def _config(thread: str) -> dict:
    return {"configurable": {"thread_id": thread}}


def _initial_state() -> dict:
    return {"task_id": "t-controller", "goal": "g", "repo_urls": [], "paper_urls": []}


@pytest.fixture
def stub_graph(monkeypatch):
    visited: list[str] = []
    for name in _ORDER:
        monkeypatch.setattr(eg, name, _make(name, visited))
    return eg.build_execute_graph(InMemorySaver()), visited


async def test_patch_preserving_route_resumes_pending_node(stub_graph) -> None:
    graph, visited = stub_graph
    config = _config("controller-pending")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["repo_ingest"])
    controller = GraphController(graph, config)
    await controller.patch_preserving_route({"disabled_node_ids": []})
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER[1:]


async def test_patch_preserving_route_on_finished_graph_keeps_next_empty(
    stub_graph,
) -> None:
    graph, _visited = stub_graph
    config = _config("controller-done")
    await graph.ainvoke(_initial_state(), config)
    controller = GraphController(graph, config)
    await controller.patch_preserving_route({"disabled_node_ids": ["sandbox_runner"]})
    snapshot = await controller.snapshot()
    assert tuple(snapshot.next) == ()
    assert snapshot.values["disabled_node_ids"] == ["sandbox_runner"]


async def test_restart_from_start_reruns_every_node(stub_graph) -> None:
    graph, visited = stub_graph
    config = _config("controller-restart")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["paper_research"])
    visited.clear()
    await GraphController(graph, config).restart_from_start({"goal": "g2"})
    await graph.ainvoke(None, config)
    assert visited == _ORDER


async def test_reenter_report_node_schedules_report_writer(stub_graph) -> None:
    graph, _visited = stub_graph
    config = _config("controller-report")
    await graph.ainvoke(_initial_state(), config)
    controller = GraphController(graph, config)
    assert tuple((await controller.snapshot()).next) == ()
    await controller.reenter_report_node()
    assert tuple((await controller.snapshot()).next) == ("report_writer",)


def test_aupdate_state_only_in_controller() -> None:
    package = Path(__file__).resolve().parents[2]
    offenders = []
    for path in package.rglob("*.py"):
        rel = path.relative_to(package).as_posix()
        if rel.startswith("tests/") or rel == "workflows/graph_controller.py":
            continue
        text = path.read_text(encoding="utf-8")
        if "aupdate_state(" in text or "update_state(" in text:
            offenders.append(rel)
    assert offenders == []


def test_execute_graph_mermaid_shows_command_destinations() -> None:
    graph = eg.build_execute_graph(InMemorySaver())
    diagram = graph.get_graph().draw_mermaid()
    assert "repo_ingest -.-> code_understanding;" in diagram
    assert "report_writer --> __end__;" in diagram
