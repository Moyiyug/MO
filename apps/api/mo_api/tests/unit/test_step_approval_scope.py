"""Reviewable approval objects are durable, exact and fail closed (R-004)."""
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from mo_api.models.execution_control import InterruptStatus
from mo_api.services.execution_service import ExecutionConflictError, ExecutionService
from mo_api.services.event_bus import EventBus
from mo_api.services.task_blocking import public_task_blocking
from mo_api.storage.repositories import PendingInterruptRepository
from mo_api.storage.tables import TaskTable


def snapshot(command="python --version", checkpoint="one"):
    return SimpleNamespace(
        tasks=(SimpleNamespace(interrupts=(SimpleNamespace(value={
            "action": "smoke_test", "node": "sandbox_runner", "requires_approval": True,
            "targets": [{"repo_url": "https://github.com/o/r", "command": command}],
        }),)),),
        config={"configurable": {"checkpoint_id": checkpoint}},
        next=("sandbox_runner",), values={},
    )


@pytest.fixture
def service(engine, monkeypatch):
    monkeypatch.setattr("mo_api.services.execution_service.get_engine", lambda: engine)
    monkeypatch.setattr("mo_api.services.event_bus.get_engine", lambda: engine)
    with Session(engine) as session:
        session.add(TaskTable(id="scope-task", goal="test", status="EXECUTING"))
        session.commit()
    executor = ExecutionService(EventBus())
    monkeypatch.setattr(executor, "_schedule_run", lambda *a, **kw: True)
    return executor


def read(engine):
    with Session(engine) as session:
        return public_task_blocking(session, "scope-task", TaskStatus.EXECUTING)


def test_scope_survives_refresh_without_reconstructing_cards(engine, service):
    command = "python -m pytest " + "test_case " * 120
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot(command))
    first = read(engine).model_dump(mode="json")
    assert first["approval_scope"]["targets"][0]["command"] == command
    assert first["approval_scope"]["action"] == "smoke_test"
    assert first["approval_scope"]["consequences"]
    assert first["interrupt_id"]
    assert read(engine).model_dump(mode="json") == first


@pytest.mark.parametrize("command", ["python --token=top-secret", "python C:\\Users\\private\\run.py", "python /home/private/run.py", "python --password top-secret", "python --key sk-123456789012345678901234", r"python \\fileserver\private-share\check.py", r'python "\\fileserver\private share\check.py"', r"python \\?\C:\private\check.py", r"python \\.\pipe\private", r"python \private\check.py", r"python --config=\private\config.json"])
def test_sensitive_object_is_unavailable_not_truncated(engine, service, command):
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot(command))
    block = read(engine).model_dump(mode="json")
    assert block["approval_scope"] is None
    assert block["approval_unavailable_reason"]
    assert command not in str(block)


@pytest.mark.parametrize("command", ["python ./demo.py", "python ../example/main.py", r"python .\demo.py", r"python ..\example\main.py"])
def test_relative_repository_commands_remain_reviewable(command):
    from mo_api.models.step_approval import capture_step_scope
    scope = capture_step_scope({"action": "smoke_test", "targets": [{"repo_url": "https://github.com/o/r/tree/main", "command": command}]})
    assert scope is not None
    assert scope.targets[0].command == command


@pytest.mark.parametrize("command", ["python //fileserver/private-share/check.py", "python //./pipe/private"])
def test_forward_slash_windows_network_paths_are_unavailable(command):
    from mo_api.models.step_approval import capture_step_scope
    assert capture_step_scope(snapshot(command).tasks[0].interrupts[0].value) is None


@pytest.mark.parametrize("stored", [[], {"version": 99}, {"version": 1, "action": "arbitrary_raw_payload"}])
def test_malformed_stored_objects_are_unavailable_without_get_repair(engine, service, stored):
    from mo_api.storage.tables import PendingInterruptTable
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot())
    with Session(engine) as session:
        pending = PendingInterruptRepository(session).get_active("scope-task")
        row = session.get(PendingInterruptTable, pending.id)
        row.approval_scope = stored
        session.add(row)
        session.commit()
    assert read(engine).approval_scope is None
    assert read(engine).approval_unavailable_reason
    with Session(engine) as session:
        assert session.get(PendingInterruptTable, pending.id).approval_scope == stored


async def test_legacy_and_stale_approval_cannot_decide_current_scope(engine, service):
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot())
    first = read(engine)
    with pytest.raises(ExecutionConflictError):
        await service.approve_step("scope-task", "sandbox_runner", True)
    for interrupt_id, fingerprint in [("old", first.approval_scope.fingerprint), (first.interrupt_id, "changed")]:
        with pytest.raises(ExecutionConflictError):
            await service.approve_step("scope-task", "sandbox_runner", True, interrupt_id=interrupt_id, approval_fingerprint=fingerprint)
    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active("scope-task").status is InterruptStatus.WAITING_USER
    await service.approve_step("scope-task", "sandbox_runner", True, interrupt_id=first.interrupt_id, approval_fingerprint=first.approval_scope.fingerprint)
    with Session(engine) as session:
        assert PendingInterruptRepository(session).get_active("scope-task").status is InterruptStatus.RESUME_PENDING


async def test_changed_resumed_object_stops_before_side_effects(monkeypatch):
    from mo_api.workflows.step_approval import request_step_approval
    payload = snapshot().tasks[0].interrupts[0].value
    calls = []
    def fake_interrupt(value):
        calls.append(value)
        return {"approved": True, "approval_fingerprint": "old-object"}
    monkeypatch.setattr("mo_api.workflows.step_approval.interrupt", fake_interrupt)
    with pytest.raises(ValueError, match="审批对象已改变"):
        request_step_approval(payload)
    assert len(calls) == 1


async def test_sensitive_scope_cannot_be_approved_but_can_be_rejected(engine, service, monkeypatch):
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot("python --token=private"))
    block = read(engine)
    with pytest.raises(ExecutionConflictError):
        await service.approve_step("scope-task", "sandbox_runner", True, interrupt_id=block.interrupt_id, approval_fingerprint="fake")
    async def publish(*args, **kwargs):
        pass
    monkeypatch.setattr(service, "_publish_node", publish)
    await service.approve_step("scope-task", "sandbox_runner", False, interrupt_id=block.interrupt_id)
    with Session(engine) as session:
        assert session.get(TaskTable, "scope-task").status == "FAILED"
        recovery = PendingInterruptRepository(session).get_active("scope-task")
        assert recovery.kind.value == "replan"
        assert recovery.status is InterruptStatus.WAITING_USER


async def test_stale_identity_does_not_approve_later_interrupt_on_same_node(engine, service):
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot())
    old = read(engine)
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        pending = repo.get_active("scope-task")
        repo.mark_resume_pending(pending.id)
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot("python -m pytest", "two"))
    current = read(engine)
    assert old.interrupt_id != current.interrupt_id
    with pytest.raises(ExecutionConflictError):
        await service.approve_step("scope-task", "sandbox_runner", True, interrupt_id=old.interrupt_id, approval_fingerprint=old.approval_scope.fingerprint)
    assert read(engine) == current


def test_approval_scope_migration_preserves_historical_rows(tmp_path):
    from alembic import command
    from sqlalchemy import inspect
    from sqlmodel import create_engine
    from mo_api.storage.migrations import alembic_config
    engine = create_engine(f"sqlite:///{(tmp_path / 'upgrade.db').as_posix()}")
    config = alembic_config(engine)
    command.upgrade(config, "0021_repro_requests")
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO pending_interrupts (id,task_id,node,kind,status,reason,required_action,risk,idempotency_key,created_at) VALUES ('old','task','sandbox_runner','step_approval','waiting_user','review','approve','high','old-key','2026-01-01')")
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT approval_scope FROM pending_interrupts WHERE id='old'").scalar() is None
    command.downgrade(config, "0021_repro_requests")
    assert "approval_scope" not in {c["name"] for c in inspect(engine).get_columns("pending_interrupts")}
    command.upgrade(config, "head")
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT count(*) FROM pending_interrupts WHERE id='old'").scalar() == 1
    engine.dispose()


async def test_real_sandbox_node_rechecks_mutable_commands_before_running(engine, tmp_path, monkeypatch):
    import importlib
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.graph import END, START, StateGraph
    from langgraph.types import Command
    from mo_api.models.sandbox import SandboxRunResult
    from mo_api.tests.step_approval_helpers import approved_resume
    node = importlib.import_module("mo_api.workflows.nodes.sandbox_runner")
    commands = ["python --version"]
    ran = []
    async def run(command, cwd):
        ran.append(command)
        return SandboxRunResult(command=command, cwd=str(cwd), exit_code=0)
    async def no_event(*args, **kwargs):
        pass
    async def no_skip(*args, **kwargs):
        return False
    ctx = SimpleNamespace(
        evidence_service=SimpleNamespace(list_by_task=lambda _: [], add=lambda _: "evidence"),
        sandbox_runner=SimpleNamespace(resolve_workdir=lambda *args: tmp_path, run=run),
    )
    monkeypatch.setattr(node, "get_settings", lambda: SimpleNamespace(sandbox_enabled=True))
    monkeypatch.setattr(node, "get_context", lambda _: ctx)
    monkeypatch.setattr(node, "maybe_skip_node", no_skip)
    monkeypatch.setattr(node, "publish_node_event", no_event)
    monkeypatch.setattr(node.db, "get_engine", lambda: engine)
    monkeypatch.setattr(node.RepoCardRepository, "list_by_task", lambda *args: [SimpleNamespace(repo_url="https://github.com/o/r", test_commands=list(commands))])
    from mo_api.workflows.state import MOState
    builder = StateGraph(MOState)
    builder.add_node("sandbox_runner", node.sandbox_runner)
    builder.add_edge(START, "sandbox_runner")
    builder.add_edge("sandbox_runner", END)
    graph = builder.compile(checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "sandbox-binding"}}
    await graph.ainvoke({"task_id": "task", "permissions": {"allow_smoke_test": True}}, config)
    old_decision = await approved_resume(graph, config)
    commands[:] = ["python -m pytest"]
    with pytest.raises(ValueError, match="审批对象已改变"):
        await graph.ainvoke(old_decision, config)
    assert ran == []
    # The approved replan restarts the graph through the existing controller;
    # it must clear the old node's cached resume value even on the same thread.
    from mo_api.workflows.graph_controller import GraphController
    await GraphController(graph, config).restart_from_start({})
    await graph.ainvoke(None, config)
    await graph.ainvoke(await approved_resume(graph, config), config)
    assert ran == ["python -m pytest"]


async def test_drift_failure_leaves_a_usable_durable_replan_boundary(engine, service):
    from mo_api.workflows.step_approval import request_step_approval
    from unittest.mock import patch
    service._persist_step_interrupt("scope-task", "sandbox_runner", snapshot())
    with Session(engine) as session:
        repo = PendingInterruptRepository(session)
        repo.mark_resume_pending(repo.get_active("scope-task").id)
    class Graph:
        async def aget_state(self, config):
            state = snapshot()
            state.values = {"task_id": "scope-task"}
            return state
        async def astream(self, *args, **kwargs):
            with patch("mo_api.workflows.step_approval.interrupt", return_value={"approved": True, "approval_fingerprint": "old"}):
                request_step_approval(snapshot().tasks[0].interrupts[0].value)
            yield {}
    await service._stream_graph("scope-task", Graph(), None, {})
    with Session(engine) as session:
        assert session.get(TaskTable, "scope-task").status == "FAILED"
        pending = PendingInterruptRepository(session).get_active("scope-task")
        assert pending.kind.value == "replan"
        assert pending.status is InterruptStatus.WAITING_USER
        block = public_task_blocking(session, "scope-task", TaskStatus.FAILED)
        assert "未执行新操作" in block.reason
        assert "重新规划" in block.required_action


async def test_legacy_agent_approval_points_to_workflow_without_autofilling_identity(engine):
    from mo_api.services.agent_research_facade import AgentDomainServiceFacade
    class Executor:
        async def approve_step(self, *args, **kwargs):
            pytest.fail("the legacy agent card has no reviewable scope")
    with Session(engine) as session:
        result = await AgentDomainServiceFacade(session=session, execution_service=Executor()).invoke(
            "execution_manage.resolve_step_approval", {"task_id": "task", "step_id": "sandbox_runner", "approved": True})
    assert not result.ok
    assert result.error.code == "STEP_APPROVAL_SCOPE_REQUIRED"
    assert "工作流" in result.error.resolution
