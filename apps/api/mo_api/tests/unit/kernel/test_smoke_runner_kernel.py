"""Task smoke-test commands run through the kernel sandbox + UI approvals when the kernel is on."""

import sys

import pytest

from mo_api.adapters.sandbox import runner as legacy
from mo_api.kernel.permissions import broker as broker_mod


class _Settings:
    sandbox_workdir_base = ""
    sandbox_whitelist_entries = ["python3", "curl"]
    sandbox_timeout_seconds = 30


@pytest.fixture
def run(tmp_path, monkeypatch):
    s = _Settings()
    s.sandbox_workdir_base = str(tmp_path)
    r = legacy.SandboxRunner(s)  # type: ignore[arg-type]
    wd = r.resolve_workdir("t1", "https://github.com/a/repo")
    return r, wd


@pytest.mark.asyncio
async def test_unlisted_host_needs_approval_and_rejection_blocks(run, monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    asked = []

    async def answer(req):
        asked.append(req)
        return "rejected"

    monkeypatch.setattr(broker_mod.get_broker(), "answer", answer)
    r, wd = run
    res = await r.run("curl https://evil.example.com/x", wd)
    assert asked and asked[0].kind == "network"
    assert res.guard_rejected and "rejected" in (res.guard_reason or "")


@pytest.mark.asyncio
async def test_kernel_runs_confined_or_fails_closed(run, monkeypatch):
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    from mo_api.kernel.sandbox.seam import default_provider

    # Exercise the real interpreter, not Windows' non-runnable python3 Store alias.
    which = legacy.shutil.which
    monkeypatch.setattr(legacy.shutil, "which", lambda name: sys.executable if name == "python3" else which(name))

    r, wd = run
    res = await r.run("python3 --version", wd)
    if default_provider().available:
        assert res.exit_code == 0 and not res.guard_rejected
    else:
        assert res.guard_rejected and "fail closed" in (res.guard_reason or "")
