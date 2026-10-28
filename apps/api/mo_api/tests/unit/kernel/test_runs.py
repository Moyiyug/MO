import asyncio

import pytest

from mo_api.kernel.messages import ProviderReply, ToolCall
from mo_api.kernel.permissions.broker import get_broker
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.runs import RunError, RunService
from mo_api.kernel.session.store import SessionStore
from mo_api.kernel.subagents import ui_events


@pytest.fixture
def root(tmp_path, monkeypatch):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "a.py").write_text("x = 1\n")
    monkeypatch.setenv("MO_KERNEL_WORKSPACE_ROOT", str(tmp_path))
    return tmp_path


def test_workspace_must_stay_inside_root(root):
    svc = RunService()
    assert svc.list_workspaces() == ["repo"]
    for bad, code in (("../", "WORKSPACE_OUTSIDE_ROOT"), ("nope", "WORKSPACE_NOT_FOUND")):
        with pytest.raises(RunError) as e:
            asyncio.run(svc.start(bad, "q", provider=ScriptedProvider([])))
        assert e.value.code == code


def test_run_write_asks_ui_and_subagent_logged(root, tmp_path):
    async def scenario():
        provider = ScriptedProvider([
            ProviderReply(None, tool_calls=(ToolCall("c1", "agent.task", {"label": "probe", "prompt": "look"}),)),
            ProviderReply(content="child answer"),
            ProviderReply(None, tool_calls=(ToolCall("c2", "write", {"path": "notes.md", "content": "hi"}),)),
            ProviderReply(content="done"),
        ])
        store = SessionStore(tmp_path / "s", fsync=False)
        run = await RunService().start("repo", "investigate", provider=provider, store=store)
        for _ in range(200):
            pending = get_broker().list(run.session_id)
            if pending:
                break
            await asyncio.sleep(0.01)
        assert pending and pending[0]["tool"] == "write"
        assert get_broker().resolve(pending[0]["id"], "rejected")
        await asyncio.wait_for(run.task, 5)
        return run, store

    run, store = asyncio.run(scenario())
    assert run.status == "done" and run.text == "done"
    assert not (root / "repo" / "notes.md").exists()
    kinds = [e["kind"] for e in ui_events(store.read(run.session_id))]
    assert kinds[0] == "start" and kinds[-1] == "end"
