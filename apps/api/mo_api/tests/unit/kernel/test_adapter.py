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
