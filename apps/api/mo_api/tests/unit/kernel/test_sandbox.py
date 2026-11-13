import asyncio
import os
import shutil
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest

from mo_api.kernel.sandbox.bwrap import BwrapBackend
from mo_api.kernel.sandbox.classify import classify
from mo_api.kernel.sandbox.policy import SandboxPolicy, SessionSandboxState, wider
from mo_api.kernel.sandbox.runner import run_confined
from mo_api.kernel.sandbox.seam import ConfinedArgv, RunnerFailureRule, SandboxProvider, SandboxUnavailable
from mo_api.kernel.sandbox.seatbelt import _quote, profile_for


class _Off:
    name = "off"

    def available(self):
        return False


class _Boom:
    name = "boom"

    def available(self):
        raise RuntimeError("probe crashed")


def test_no_backend_fails_closed(tmp_path):
    provider = SandboxProvider([_Off(), _Boom()])
    assert not provider.available
    with pytest.raises(SandboxUnavailable):
        provider.confine(["true"], SandboxPolicy("read-only", str(tmp_path)))


async def test_runner_reports_unavailable_instead_of_running(tmp_path):
    res = await run_confined(["touch", str(tmp_path / "x")], SandboxPolicy("workspace-write", str(tmp_path)),
                             SandboxProvider([_Off()]))
    assert res.outcome == "unavailable" and not (tmp_path / "x").exists()


def test_danger_full_access_is_not_confinable(tmp_path):
    with pytest.raises(ValueError):
        SandboxProvider([_Off()]).confine(["true"], SandboxPolicy("danger-full-access", str(tmp_path)))


def test_classify_runner_failure_before_denial():
    c = ConfinedArgv(["x"], "full", ("read-only file system",),
                     (RunnerFailureRule(("bwrap: ",), informational_lines=("bwrap: note",)),))
    assert classify(0, "", c) == ("ok", None)
    assert classify(1, "bwrap: note\nfoo: Read-only file system", c)[0] == "denied"
    assert classify(1, "bwrap: setting up uid map: Permission denied", c)[0] == "runner_failure"
    assert classify(2, "boom", c) == ("failed", None)
    assert classify(1, "Read-only file system", None) == ("failed", None)


def test_exit_code_gate_on_runner_rule():
    c = ConfinedArgv(["x"], "full", (), (RunnerFailureRule(("docker: ",), allowed_exit_codes=(125,)),))
    assert classify(1, "docker: something", c)[0] == "failed"
    assert classify(125, "docker: something", c)[0] == "runner_failure"


def test_mode_order_and_session_override(tmp_path):
    assert wider("danger-full-access", "workspace-write")
    state = SessionSandboxState("read-only", str(tmp_path))
    assert state.resolve("s").mode == "read-only"
    assert state.resolve("s", override="workspace-write").mode == "workspace-write"
    assert state.mode == "read-only"  # override is one-shot


def test_seatbelt_profile_grants_only_roots(tmp_path):
    prof = profile_for(SandboxPolicy("workspace-write", str(tmp_path)))
    assert "(deny file-write*)" in prof and _quote(os.path.realpath(tmp_path)) in prof
    assert "subpath" not in profile_for(SandboxPolicy("read-only", str(tmp_path)))


bwrap_ok = shutil.which("bwrap") is not None and BwrapBackend().available()


@pytest.mark.skipif(not bwrap_ok, reason="bwrap not usable here")
async def test_bwrap_workspace_write_and_denial(tmp_path, monkeypatch):
    provider = SandboxProvider([BwrapBackend()])
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session_id = uuid4().hex
    policy = SandboxPolicy("workspace-write", str(ws), session_id=session_id)
    ok = await run_confined(["bash", "-c", "echo hi > a.txt && cat a.txt"],
                            policy, provider)
    assert ok.outcome == "ok" and ok.stdout.strip() == "hi" and ok.enforcement == "full"
    # /tmp is a private per-session dir, so writes there never reach the host /tmp
    sandbox_path = f"/tmp/mo-sbx-probe-{session_id}.txt"
    priv = await run_confined(
        ["bash", "-c", 'echo x > "$1" && cat "$1"', "bash", sandbox_path],
        policy,
        provider,
    )
    assert priv.outcome == "ok" and priv.stdout.strip() == "x", priv
    assert not Path(sandbox_path).exists()
    denied = await run_confined(["bash", "-c", "echo x > /usr/mo-sbx-probe.txt"],
                                policy, provider)
    assert denied.outcome == "denied"
    ro = await run_confined(["bash", "-c", "echo x > b.txt"], SandboxPolicy("read-only", str(ws)), provider)
    assert ro.outcome == "denied" and not (ws / "b.txt").exists()


@pytest.mark.skipif(not bwrap_ok, reason="bwrap not usable here")
async def test_timeout_kills_process(tmp_path):
    res = await run_confined(["bash", "-c", "sleep 30"], SandboxPolicy("read-only", str(tmp_path)),
                             SandboxProvider([BwrapBackend()]), timeout_s=0.5)
    assert res.outcome == "timeout"
