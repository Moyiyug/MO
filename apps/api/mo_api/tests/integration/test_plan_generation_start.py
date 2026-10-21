"""Agent-created tasks get their plan generated; plan generation state is truthful.

Regression: task_manage.create_task left the task in PLANNING with nothing running; the
Agent then read "plan not found" and said "计划还在生成中", and the plan page polled the
404 forever.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import pytest
from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from mo_api.models.task import TaskCreateRequest
from mo_api.services.agent_research_facade import AgentDomainServiceFacade
from mo_api.services.plan_generation import PlanGenerationRegistry, get_plan_generation_registry
from mo_api.services.plan_service import PlanService
from mo_api.services.task_service import TaskService
from mo_api.storage.repositories import PlanRepository, TaskRepository


class _CountingGraph:
    """Delegates to the real plan graph; counts fresh runs and can hold them open."""

    def __init__(self, graph: Any, *, delay: float = 0.0, fail: bool = False) -> None:
        self.graph = graph
        self.delay = delay
        self.fail = fail
        self.runs = 0
        self.release = threading.Event()
        self.release.set()

    def invoke(self, state: Any, config: Any) -> Any:
        if isinstance(state, dict):
            self.runs += 1
            if self.delay:
                time.sleep(self.delay)
            self.release.wait(10)
            if self.fail:
                raise RuntimeError("model gateway unavailable")
        return self.graph.invoke(state, config)

    def get_state(self, config: Any) -> Any:
        return self.graph.get_state(config)


def _facade(engine, graph) -> tuple[AgentDomainServiceFacade, Session]:
    session = Session(engine)
    return (
        AgentDomainServiceFacade(
            session=session,
            execution_service=None,
            plan_service=PlanService(session, graph=graph),
        ),
        session,
    )


def _create_args() -> dict[str, Any]:
    return {
        "goal": "研究机器学习领域的优秀开源仓库",
        "repo_urls": ["https://github.com/owner/repo-a"],
        "idempotency_key": "ignored",
    }


def _plan_count(engine, task_id: str) -> int:
    with Session(engine) as session:
        return PlanRepository(session).count_by_task(task_id)


def _status(engine, task_id: str) -> TaskStatus:
    with Session(engine) as session:
        task = TaskRepository(session).get(task_id)
        assert task is not None
        return task.status


async def test_agent_create_task_starts_plan_generation(engine, plan_graph) -> None:
    graph = _CountingGraph(plan_graph)
    facade, session = _facade(engine, graph)
    try:
        result = await facade.invoke(
            "task_manage.create_task", _create_args(), mutation_id="mut-create-1"
        )
    finally:
        session.close()
    assert result.ok
    task_id = result.data["task_id"]
    generation = result.data["plan_generation"]
    assert generation["state"] in {"running", "ready"}
    assert generation["started_by_this_call"] is True

    assert get_plan_generation_registry().wait_all(20)
    assert graph.runs == 1
    assert _plan_count(engine, task_id) == 1
    assert _status(engine, task_id) in {
        TaskStatus.WAITING_USER_CLARIFICATION,
        TaskStatus.WAITING_USER_APPROVAL,
    }


async def test_replayed_create_task_does_not_generate_twice(engine, plan_graph) -> None:
    graph = _CountingGraph(plan_graph)
    facade, session = _facade(engine, graph)
    try:
        first = await facade.invoke("task_manage.create_task", _create_args(), mutation_id="mut-x")
        assert get_plan_generation_registry().wait_all(20)
        second = await facade.invoke("task_manage.create_task", _create_args(), mutation_id="mut-x")
    finally:
        session.close()
    assert first.data["task_id"] == second.data["task_id"]
    assert second.data["plan_generation"]["started_by_this_call"] is False
    assert second.data["plan_generation"]["state"] == "ready"
    assert graph.runs == 1
    assert _plan_count(engine, first.data["task_id"]) == 1


async def test_post_plan_joins_the_agent_run_instead_of_running_again(
    client, engine, plan_graph, monkeypatch
) -> None:
    graph = _CountingGraph(plan_graph)
    graph.release.clear()  # hold the Agent's run open
    monkeypatch.setattr("mo_api.routers.plans.get_plan_graph", lambda: graph)
    facade, session = _facade(engine, graph)
    try:
        created = await facade.invoke("task_manage.create_task", _create_args(), mutation_id="mut-j")
    finally:
        session.close()
    task_id = created.data["task_id"]

    status = await client.get(f"/api/tasks/{task_id}/plan-generation")
    assert status.status_code == 200
    assert status.json()["state"] == "running"
    assert status.json()["origin"] == "agent"

    # the form flow's POST /plan arriving while the Agent's run is in flight
    threading.Timer(0.3, graph.release.set).start()
    resp = await client.post(f"/api/tasks/{task_id}/plan")
    assert resp.status_code == 200
    assert resp.json()["task_id"] == task_id
    assert get_plan_generation_registry().wait_all(20)
    assert graph.runs == 1
    assert _plan_count(engine, task_id) == 1


async def test_get_plan_reports_running_instead_of_a_bare_not_found(engine, plan_graph) -> None:
    graph = _CountingGraph(plan_graph)
    graph.release.clear()
    facade, session = _facade(engine, graph)
    try:
        created = await facade.invoke("task_manage.create_task", _create_args(), mutation_id="mut-r")
        task_id = created.data["task_id"]
        read = await facade.invoke("plan_manage.get_plan", {"task_id": task_id})
    finally:
        graph.release.set()
        session.close()
    assert read.ok
    assert read.data["plan"] is None
    assert read.data["plan_generation"]["state"] == "running"
    assert read.data["plan_generation"]["started_by_this_call"] is False
    assert "running" in read.data["summary"]
    assert get_plan_generation_registry().wait_all(20)
    assert graph.runs == 1


async def test_get_plan_starts_a_stuck_planning_task_once(engine, plan_graph) -> None:
    """Tasks created before the fix (PLANNING, no plan, nothing running) recover on read."""
    with Session(engine) as session:
        task = TaskService(session).create_task(
            TaskCreateRequest(goal="stuck task", repo_urls=["https://github.com/owner/repo-a"])
        )
    graph = _CountingGraph(plan_graph)
    graph.release.clear()
    facade, session = _facade(engine, graph)
    try:
        first = await facade.invoke("plan_manage.get_plan", {"task_id": task.task_id})
        second = await facade.invoke("plan_manage.get_plan", {"task_id": task.task_id})
    finally:
        graph.release.set()
        session.close()
    assert first.ok and first.data["plan_generation"]["started_by_this_call"] is True
    assert second.ok and second.data["plan_generation"]["started_by_this_call"] is False
    assert get_plan_generation_registry().wait_all(20)
    assert graph.runs == 1
    assert _plan_count(engine, task.task_id) == 1


async def test_get_plan_reports_failed_generation(engine, plan_graph) -> None:
    graph = _CountingGraph(plan_graph, fail=True)
    facade, session = _facade(engine, graph)
    try:
        created = await facade.invoke("task_manage.create_task", _create_args(), mutation_id="mut-f")
        task_id = created.data["task_id"]
        assert get_plan_generation_registry().wait_all(20)
        read = await facade.invoke("plan_manage.get_plan", {"task_id": task_id})
    finally:
        session.close()
    assert not read.ok
    assert read.error is not None
    assert read.error.code == "PLAN_GENERATION_FAILED"
    assert "model gateway unavailable" in read.error.message
    assert read.error.user_message == "计划生成失败。"
    assert graph.runs == 1  # a failed run is not silently retried by a read


async def test_plan_generation_routes(client, created_task_id, plan_graph, monkeypatch) -> None:
    graph = _CountingGraph(plan_graph)
    monkeypatch.setattr("mo_api.routers.plans.get_plan_graph", lambda: graph)

    idle = await client.get(f"/api/tasks/{created_task_id}/plan-generation")
    assert idle.status_code == 200
    assert idle.json()["state"] == "idle"
    assert idle.json()["has_plan"] is False

    graph.release.clear()
    started = await client.post(f"/api/tasks/{created_task_id}/plan-generation")
    assert started.json()["started"] is True
    assert started.json()["state"] == "running"
    again = await client.post(f"/api/tasks/{created_task_id}/plan-generation")
    assert again.json()["started"] is False
    assert again.json()["state"] == "running"
    graph.release.set()
    assert get_plan_generation_registry().wait_all(20)

    ready = await client.get(f"/api/tasks/{created_task_id}/plan-generation")
    assert ready.json()["state"] == "ready"
    assert ready.json()["has_plan"] is True
    assert ready.json()["plan_version"] == 1
    # ensure never regenerates an existing plan
    noop = await client.post(f"/api/tasks/{created_task_id}/plan-generation")
    assert noop.json()["started"] is False
    assert graph.runs == 1
    assert (await client.get(f"/api/tasks/{created_task_id}/plan")).status_code == 200

    missing = await client.get("/api/tasks/does-not-exist/plan-generation")
    assert missing.status_code == 404


async def test_failed_route_run_is_reported(client, created_task_id, plan_graph, monkeypatch) -> None:
    graph = _CountingGraph(plan_graph, fail=True)
    monkeypatch.setattr("mo_api.routers.plans.get_plan_graph", lambda: graph)
    await client.post(f"/api/tasks/{created_task_id}/plan-generation")
    assert get_plan_generation_registry().wait_all(20)
    failed = await client.get(f"/api/tasks/{created_task_id}/plan-generation")
    assert failed.json()["state"] == "failed"
    assert "model gateway unavailable" in failed.json()["error"]
    # retry is allowed after a failure
    graph.fail = False
    retried = await client.post(f"/api/tasks/{created_task_id}/plan-generation")
    assert retried.json()["started"] is True
    assert get_plan_generation_registry().wait_all(20)
    assert (await client.get(f"/api/tasks/{created_task_id}/plan-generation")).json()["state"] == "ready"


def test_registry_runs_concurrent_callers_once() -> None:
    registry = PlanGenerationRegistry()
    calls: list[int] = []
    gate = threading.Event()

    def _work() -> str:
        calls.append(1)
        gate.wait(5)
        return "plan"

    results: list[str] = []
    threads = [
        threading.Thread(target=lambda: results.append(registry.run_or_join("t", _work)))
        for _ in range(4)
    ]
    for thread in threads:
        thread.start()
    time.sleep(0.2)
    gate.set()
    for thread in threads:
        thread.join(5)
    assert calls == [1]
    assert results == ["plan"] * 4
    assert registry.snapshot("t")["state"] == "succeeded"


def test_registry_joiner_sees_the_owner_error() -> None:
    registry = PlanGenerationRegistry()
    gate = threading.Event()

    def _boom() -> str:
        gate.wait(5)
        raise ValueError("boom")

    _, started = registry.start_in_background("t", _boom, origin="agent")
    assert started
    threading.Timer(0.2, gate.set).start()
    with pytest.raises(ValueError, match="boom"):
        registry.run_or_join("t", lambda: "never", join_timeout=5)
    assert registry.snapshot("t")["state"] == "failed"
    assert registry.snapshot("t")["error"] == "boom"
