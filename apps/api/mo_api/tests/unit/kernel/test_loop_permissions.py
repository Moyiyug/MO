import json
import shutil

import pytest

from mo_api.kernel.hooks import HookBus
from mo_api.kernel.loop import AgentLoop
from mo_api.kernel.messages import ProviderReply, ToolCall
from mo_api.kernel.permissions.setup import configure_session
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.sandbox.bwrap import BwrapBackend
from mo_api.kernel.sandbox.seam import SandboxProvider
from mo_api.kernel.session.model import AgentSession
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.subscribers import SessionLogger
from mo_api.kernel.tools.builtin.bash import BASH_TOOL
from mo_api.kernel.tools.registry import ToolSet


class _Off:
    name = "off"

    def available(self):
        return False


async def test_no_backend_forces_read_only_and_fails_closed(tmp_path):
    hooks = HookBus()
    session = AgentSession(system_prompt="sys", toolset=ToolSet.of([BASH_TOOL]), workspace=str(tmp_path))
    gate = await configure_session(session, hooks, provider=SandboxProvider([_Off()]))
    assert session.services["sandbox_state"].mode == "read-only"
    provider = ScriptedProvider([ProviderReply(None, (ToolCall("c1", "bash", {"command": "touch x"}),)),
                                 ProviderReply("ok")])
    await AgentLoop(provider, session, hooks=hooks, gate=gate).run("go")
    assert "SANDBOX_UNAVAILABLE" in session.messages[2].content and not (tmp_path / "x").exists()


async def test_deny_rule_never_reaches_tool(tmp_path):
    hooks = HookBus()
    session = AgentSession(system_prompt="sys", toolset=ToolSet.of([BASH_TOOL]), workspace=str(tmp_path))
    gate = await configure_session(session, hooks, provider=SandboxProvider([_Off()]))
    provider = ScriptedProvider([ProviderReply(None, (ToolCall("c1", "bash", {"command": "rm -rf / --x"}),)),
                                 ProviderReply("ok")])
    await AgentLoop(provider, session, hooks=hooks, gate=gate).run("go")
    assert "PERMISSION_DENIED" in session.messages[2].content


@pytest.mark.skipif(shutil.which("bwrap") is None or not BwrapBackend().available(), reason="no bwrap")
async def test_escalation_audit_lands_in_jsonl(tmp_path):
    hooks = HookBus()
    ws = tmp_path / "ws"
    ws.mkdir()
    session = AgentSession(system_prompt="sys", toolset=ToolSet.of([BASH_TOOL]), workspace=str(ws))
    store = SessionStore(tmp_path / "sessions")
    hooks.on("*", SessionLogger(store))
    gate = await configure_session(session, hooks, preset="read-only",
                                   provider=SandboxProvider([BwrapBackend()]))

    async def yes(req):
        return "allowed-once"

    session.services["approvals"].add_answerer(yes)
    provider = ScriptedProvider([ProviderReply(None, (ToolCall("c1", "bash", {"command": "echo hi > f.txt"}),)),
                                 ProviderReply("ok")])
    await AgentLoop(provider, session, hooks=hooks, gate=gate).run("go")
    assert (ws / "f.txt").read_text().strip() == "hi"
    assert json.loads(session.messages[2].content)["escalated_from"] == "read-only"
    lines = [json.loads(l) for p in (tmp_path / "sessions").rglob("*.jsonl") for l in p.read_text().splitlines()]
    types = [l.get("type") for l in lines]
    assert "approval/asked" in types and "approval/decided" in types and "sandbox/configured" in types
