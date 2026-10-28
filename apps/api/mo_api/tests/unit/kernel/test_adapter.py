from mo_api.agents.runtime import AgentTurnRuntime
from mo_api.kernel.adapter import KernelModelClient, KernelTurnRuntime, tools_hash
from mo_api.kernel.hooks import HookBus


def _make():
    return AgentTurnRuntime(repository=object(), skills=object(), registry=object(),
                            model=object(), evidence_loader=lambda t: {})


def test_flag_off_builds_legacy(monkeypatch):
    monkeypatch.delenv("MO_AGENT_KERNEL", raising=False)
    assert type(_make()) is AgentTurnRuntime


def test_flag_on_builds_kernel_runtime(monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    rt = _make()
    assert type(rt) is KernelTurnRuntime and isinstance(rt, AgentTurnRuntime)
    assert rt.legacy_model is rt.model


class _T:
    def __init__(self, name):
        self.name, self.version = name, "1"


class _Inner:
    async def complete(self, messages, tools, **kw):
        class R:
            content, tool_calls, reasoning_content = "ok", [], None
        return R()


async def test_model_client_flags_drift_but_not_skill_switch(monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    rt = _make()
    rt.hooks = HookBus()
    seen = []
    rt.hooks.on("request/start", lambda e: seen.append(e.payload["tool_drift"]))
    client = KernelModelClient(_Inner(), rt)
    a = [_T("a.x"), _T("agent.switch_skill")]
    await client.complete([], a)
    await client.complete([], a)
    await client.complete([], [_T("b.y")])  # switch_skill gone: sanctioned re-freeze
    await client.complete([], [_T("b.y"), _T("c.z")])  # drift
    assert seen == [False, False, False, True]
    assert tools_hash(a) == tools_hash(list(a))


async def test_kernel_path_audits_business_tools_and_profile(monkeypatch, engine):
    import importlib

    from sqlmodel import Session

    from mo_api.agents.model_protocol import AgentModelTurn
    from mo_api.agents.skills.catalog import build_skill_catalog
    from mo_api.models.model import ModelAssistantTurn, ModelToolCall
    from mo_api.storage.agent_repository import AgentRepository

    legacy = importlib.import_module("mo_api.tests.unit.test_agent_runtime")
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    model = legacy._ScriptedModel([
        ModelAssistantTurn(tool_calls=[ModelToolCall(id="p1", name="task_manage.get_task",
                                                     arguments={"task_id": "task-1"})]),
        AgentModelTurn(content="Task task-1 is in planning.", response_kind="action_receipt")])
    bus, events = HookBus(), []
    bus.on("*", lambda e: events.append(e))
    with Session(engine) as session:
        repo = AgentRepository(session)
        conv, acc = legacy._accepted(repo)
        rt = AgentTurnRuntime(repository=repo, skills=build_skill_catalog(), registry=legacy._registry(),
                              model=model, evidence_loader=lambda t: {})
        rt.hooks = bus
        await rt.run(acc.turn.id)
    types = [e.type for e in events]
    assert types[0] == "session/start" and types[-1] == "session/end"
    before = next(e for e in events if e.type == "tool/before")
    after = next(e for e in events if e.type == "tool/after")
    assert before.payload["tool"] == "task_manage.get_task@1" and after.payload["ok"] is True
    assert rt.registry is rt.legacy_registry  # restored after the turn
