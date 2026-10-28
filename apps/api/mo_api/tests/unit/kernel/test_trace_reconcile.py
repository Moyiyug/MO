import importlib
from types import SimpleNamespace as NS

from mo_api.kernel.hooks import HookBus
from mo_api.kernel.session.reconcile import reconcile, reconcile_conversation
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.session.trace import trace
from mo_api.kernel.subscribers import SessionLogger
from mo_api.services.notebook_callgraph import runtime_layer

LOOP_EVENTS = [
    {"type": "session/start", "payload": {}},
    {"type": "tool/before", "payload": {"tool": "read", "call_id": "c1", "arguments": {"path": "src/app.py"}}},
    {"type": "tool/after", "payload": {"message": {"role": "tool", "tool_call_id": "c1", "content": "1: x"}}},
    {"type": "tool/before", "payload": {"tool": "grep", "call_id": "c2",
                                       "arguments": {"pattern": "def main", "glob": "*.py", "symbol": "main"}}},
    {"type": "tool/after", "payload": {"message": {"role": "tool", "tool_call_id": "c2",
                                                   "content": '{"error": {"code": "NO_MATCH"}}'}}},
    {"type": "tool/before", "payload": {"tool": "bash", "call_id": "c3",
                                       "arguments": {"command": "python tools/run.py --x"}}},
]

BUSINESS = [
    {"type": "session/start", "payload": {"turn_id": "T1"}},
    {"type": "tool/before", "payload": {"turn_id": "T1", "tool": "task_manage.get_task@1",
                                       "arguments": {"task_id": "t", "idempotency_key": "k"}}},
    {"type": "tool/after", "payload": {"turn_id": "T1", "tool": "task_manage.get_task@1", "ok": True, "ms": 3}},
]


def test_trace_loop_shape_files_symbols_and_open_calls():
    steps = trace(LOOP_EVENTS)
    assert [(s.step, s.tool, s.ok) for s in steps] == [(1, "read", True), (2, "grep", False), (3, "bash", None)]
    assert steps[0].files == ["src/app.py"] and steps[1].error_code == "NO_MATCH"
    assert steps[1].symbols == ["main"] and steps[2].files == ["tools/run.py"]


def test_trace_business_shape_hides_idempotency_key():
    (step,) = trace(BUSINESS)
    assert step.tool == "task_manage.get_task@1" and step.ok and step.ms == 3 and "idempotency" not in step.args


def test_runtime_layer_snapshot():
    graph = runtime_layer(LOOP_EVENTS + BUSINESS)
    assert graph["origin"] == "runtime" and graph["version"] == 2
    p1, p2 = graph["paths"]
    assert [n["title"] for n in p1["nodes"]] == ["read", "grep", "bash"]
    assert [n["kind"] for n in p1["nodes"]] == ["entry", "step", "output"]
    assert [n["runtime"]["status"] for n in p1["nodes"]] == ["ok", "NO_MATCH", "pending"]
    assert p1["edges"] == [{"from": "r1", "to": "r2", "kind": "call", "label": None},
                           {"from": "r2", "to": "r3", "kind": "call", "label": None}]
    assert p1["files"] == ["src/app.py", "tools/run.py"] and p1["stats"]["failed"] == 1
    assert p2["turn_id"] == "T1" and p2["nodes"][0]["layer"] == "runtime"
    assert runtime_layer([]) is None


def _call(name, status, code=None):
    return NS(tool_name=name, tool_version="1", status=status, error_code=code)


def test_reconcile_detects_missing_extra_and_refusals():
    ok = reconcile("s", [("T1", [_call("task_manage.get_task", "completed"),
                                 _call("x.y", "failed", "REPEATED_TOOL_CALL")])], BUSINESS)
    assert ok.consistent and ok.turns[0].refused_before_invoke == ["x.y@1:REPEATED_TOOL_CALL"]
    bad = reconcile("s", [("T1", [_call("task_manage.get_task", "completed"),
                                  _call("task_manage.list_tasks", "completed")])], BUSINESS)
    assert not bad.consistent and bad.turns[0].missing_in_jsonl == ["task_manage.list_tasks@1"]
    extra = reconcile("s", [("T1", [])], BUSINESS)
    assert extra.turns[0].extra_in_jsonl == ["task_manage.get_task@1:ok"]
    nostart = reconcile("s", [("T1", [])], BUSINESS[1:])
    assert nostart.no_session_start == ["T1"]


async def test_reconcile_real_kernel_turn(monkeypatch, engine, tmp_path):
    from sqlmodel import Session

    from mo_api.agents.model_protocol import AgentModelTurn
    from mo_api.agents.runtime import AgentTurnRuntime
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.models.model import ModelAssistantTurn, ModelToolCall
    from mo_api.storage.agent_repository import AgentRepository

    legacy = importlib.import_module("mo_api.tests.unit.test_agent_runtime")
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    model = legacy._ScriptedModel([
        ModelAssistantTurn(tool_calls=[ModelToolCall(id="p1", name="task_manage.get_task",
                                                     arguments={"task_id": "task-1"})]),
        AgentModelTurn(content="Task task-1 is in planning.", response_kind="action_receipt")])
    store = SessionStore(tmp_path, fsync=False)
    bus = HookBus()
    bus.on("*", SessionLogger(store))
    with Session(engine) as session:
        repo = AgentRepository(session)
        conv, acc = legacy._accepted(repo)
        rt = AgentTurnRuntime(repository=repo, skills=build_skill_catalog(), registry=legacy._registry(),
                              model=model, evidence_loader=lambda t: {})
        rt.hooks = bus
        await rt.run(acc.turn.id)
        report = reconcile_conversation(repo, store, conv.id)
    assert report.consistent, report.to_dict()
    assert len(report.turns) == 1
    assert runtime_layer(store.read(conv.id))["paths"][0]["nodes"][0]["title"] == "task_manage.get_task@1"


def test_callgraph_endpoint(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from mo_api.main import create_app

    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    monkeypatch.setenv("MO_KERNEL_SESSION_DIR", str(tmp_path))
    store = SessionStore(tmp_path, fsync=False)
    for i, ev in enumerate(BUSINESS):
        store.append("conv1", ev["type"], ev["payload"], float(i))
    client = TestClient(create_app())
    assert client.get("/kernel/sessions/conv1/callgraph").json()["paths"][0]["turn_id"] == "T1"
    assert client.get("/kernel/sessions/nope/callgraph").status_code == 404
    assert client.get("/kernel/sessions/a%20b/callgraph").status_code == 400
