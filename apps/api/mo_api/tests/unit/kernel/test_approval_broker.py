import asyncio

import pytest

from mo_api.kernel.hooks import HookBus
from mo_api.kernel.permissions.approvals import ApprovalRequest, ApprovalService
from mo_api.kernel.permissions.broker import ApprovalBroker


def _svc(broker):
    svc = ApprovalService(HookBus())
    svc.add_answerer(broker.answer)
    return svc


async def _wait_pending(broker):
    for _ in range(100):
        if broker.list():
            return broker.list()
        await asyncio.sleep(0.01)
    raise AssertionError("no pending")


@pytest.mark.parametrize("outcome", ["allowed-once", "rejected"])
def test_client_answer_reaches_gate(outcome):
    async def go():
        broker = ApprovalBroker()
        req = ApprovalRequest("s1", "bash", call_id="c1", reason="net", kind="network",
                              detail={"network": ["x.com"], "command": "curl x.com"})
        task = asyncio.create_task(_svc(broker).request(req))
        items = await _wait_pending(broker)
        assert items[0]["detail"]["network"] == ["x.com"] and items[0]["kind"] == "network"
        assert broker.list("other") == []
        assert broker.resolve(items[0]["id"], outcome)
        assert await task == outcome
        assert broker.list() == [] and not broker.resolve(items[0]["id"], outcome)
    asyncio.run(go())


def test_timeout_fails_closed_and_bad_outcome_rejected():
    async def go():
        broker = ApprovalBroker(timeout=0.05)
        assert await _svc(broker).request(ApprovalRequest("s", "bash")) == "unavailable"
        with pytest.raises(ValueError):
            broker.resolve("x", "allow-always")
    asyncio.run(go())


def test_cancel_wins():
    async def go():
        broker = ApprovalBroker()
        cancel = asyncio.Event()
        task = asyncio.create_task(_svc(broker).request(ApprovalRequest("s", "bash"), cancel=cancel))
        await _wait_pending(broker)
        cancel.set()
        assert await task == "cancelled"
        await asyncio.sleep(0)
        assert broker.list() == []
    asyncio.run(go())


async def test_cancelled_loop_releases_command_approval_without_running_tool():
    from pydantic import BaseModel

    from mo_api.kernel.loop import AgentLoop
    from mo_api.kernel.messages import ProviderReply, ToolCall
    from mo_api.kernel.permissions.gate import PermissionGate
    from mo_api.kernel.permissions.tiers import PermissionTable, Rule
    from mo_api.kernel.provider import ScriptedProvider
    from mo_api.kernel.session.model import AgentSession
    from mo_api.kernel.tools.registry import ToolSet
    from mo_api.kernel.tools.schema import ToolSpec

    class CommandArgs(BaseModel):
        pass

    async def tool(_ctx, _args):
        pytest.fail("a cancelled approval executed its tool")

    broker = ApprovalBroker()
    approvals = _svc(broker)
    outcomes = []
    approvals.hooks.on("approval/decided", lambda event: outcomes.append(event.payload["outcome"]))
    gate = PermissionGate(approvals, PermissionTable(rules=(Rule("command", "ask"),)))
    session = AgentSession(system_prompt="test", toolset=ToolSet.of([ToolSpec("command", "test", CommandArgs, tool, "exec")]))
    provider = ScriptedProvider([ProviderReply(None, tool_calls=(ToolCall("call", "command", {}),))])
    loop = AgentLoop(provider, session, gate=gate)
    task = asyncio.create_task(loop.run("request test command"))
    await _wait_pending(broker)
    loop.control.token.cancel("user")
    result = await asyncio.wait_for(task, 1)
    assert result.stop == "cancelled" and broker.list() == [] and outcomes == ["cancelled"]
