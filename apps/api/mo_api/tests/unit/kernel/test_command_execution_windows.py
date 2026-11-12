"""Real process regressions: shell status, cwd separation, and timeout evidence."""

import asyncio
import os
import sys

import pytest
from pydantic import ValidationError

from mo_api.kernel.control import CancelToken
from mo_api.kernel.sandbox import platform as P, runner as R
from mo_api.kernel.sandbox.policy import SandboxPolicy, SessionSandboxState
from mo_api.kernel.sandbox.seam import SandboxProvider
from mo_api.kernel.tools.builtin import bash as B
from mo_api.kernel.tools.schema import ToolContext, ToolError


@pytest.mark.skipif(sys.platform != "win32", reason="requires actual Windows PowerShell")
@pytest.mark.parametrize("script,code", [
    ("{python}; Write-Error 'probe failure'", 1),
    ("Get-Content -LiteralPath 'missing-mo-probe'; Write-Output 'done'", 1),
    ("{python}; Write-Error 'probe failure'; Write-Output 'done'", 1),
    ("& '{exe}' -c \"import warnings; warnings.warn('warning'); print('ok')\" 2>&1", 0),
    ("& '{exe}' -c \"import sys; sys.exit(3)\"", 3),
    ("exit 3", 3),
    ("try {{ Get-Content missing-mo-probe -ErrorAction Stop }} catch {{ 'recovered' }}", 0),
    ("Get-Content missing-mo-probe -ErrorAction SilentlyContinue; 'recovered'", 0),
])
async def test_powershell_status_tracks_emitted_errors(tmp_path, script, code):
    # Force the actual 5.1 binary even on developer machines with pwsh 7 on PATH.
    exe = sys.executable.replace("'", "''")
    shell_path = os.path.join(os.environ["SYSTEMROOT"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    spec = P.ShellSpec("powershell", (shell_path, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                                    P.ps_prelude("powershell", "5.1")), "5.1")
    command = script.format(exe=exe, python=f"& '{exe}' -c \"print('native ok')\"")
    res = await R.run_confined(P.shell_argv(spec, command), SandboxPolicy("danger-full-access", str(tmp_path)),
                               SandboxProvider([]))
    assert res.exit_code == code, (res.stdout, res.stderr)
    if "probe failure" in command:
        assert "probe failure" in res.stderr
    if "warnings.warn" in command:
        assert "warning" in res.stderr + res.stdout


@pytest.mark.parametrize("threads", [True, False])
def test_timeout_retains_both_streams(tmp_path, monkeypatch, threads):
    monkeypatch.setattr(R, "_use_threads", lambda _: threads)
    loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    try:
        res = loop.run_until_complete(R.run_confined(
            [sys.executable, "-c", "import sys,time;print('started',flush=True);print('warning-before-timeout',file=sys.stderr,flush=True);time.sleep(30)"],
            SandboxPolicy("danger-full-access", str(tmp_path)), SandboxProvider([]), timeout_s=1))
    finally:
        loop.close()
    assert res.exit_code == 124 and res.outcome == "timeout"
    assert "started" in res.stdout
    assert "warning-before-timeout" in res.stderr and "timed out" in res.stderr


@pytest.mark.parametrize("threads", [True, False])
def test_cancel_retains_both_streams(tmp_path, monkeypatch, threads):
    monkeypatch.setattr(R, "_use_threads", lambda _: threads)

    async def execute():
        token = CancelToken()
        result = asyncio.create_task(R.run_confined(
            [sys.executable, "-c", "import sys,time;from pathlib import Path;print('started',flush=True);"
                                   "print('warning-before-cancel',file=sys.stderr,flush=True);"
                                   "Path('ready').touch();time.sleep(30)"],
            SandboxPolicy("danger-full-access", str(tmp_path)), SandboxProvider([]), timeout_s=10, token=token,
            retain_cancelled_output=True))
        async with asyncio.timeout(5):
            while not (tmp_path / "ready").exists():
                await asyncio.sleep(0.02)
        token.cancel()
        return await result

    loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    try:
        res = loop.run_until_complete(execute())
    finally:
        loop.close()
    assert res.outcome == "cancelled"
    assert "started" in res.stdout and "warning-before-cancel" in res.stderr


def _ctx(root):
    return ToolContext("session", "call", workspace=str(root), services={
        "sandbox_state": SessionSandboxState("danger-full-access", str(root)),
        "sandbox_provider": SandboxProvider([]),
    })


@pytest.mark.parametrize("cwd", ["../escape", "/absolute", "C:/absolute", "C:relative", "\\\\server\\share"])
def test_shell_cwd_requires_workspace_relative_path(cwd):
    with pytest.raises(ValidationError):
        B.BashArgs(command="echo probe", cwd=cwd)


async def test_shell_cwd_is_passed_separately_without_changing_confinement(tmp_path, monkeypatch):
    cwd = tmp_path / "实验 空格's"
    cwd.mkdir()
    seen = {}

    async def fake(argv, policy, provider, **kwargs):
        seen.update(argv=argv, policy=policy, kwargs=kwargs)
        return R.ExecResult(0, "ok", "", "ok", None, None, None, policy.mode)

    monkeypatch.setattr(B, "run_confined", fake)
    await B.bash_handler(_ctx(tmp_path), B.BashArgs(command="echo probe", cwd=cwd.name))
    assert seen["policy"].workspace_root == str(tmp_path.resolve())
    assert seen["kwargs"]["cwd"] == str(cwd.resolve())
    assert cwd.name not in " ".join(seen["argv"])


async def test_argv_executes_in_apostrophe_unicode_cwd_and_redacts_one_call_secret(tmp_path):
    cwd = tmp_path / "实验 空格's"
    cwd.mkdir()
    ctx = _ctx(tmp_path)
    ctx.services["exec_env_once"] = (ctx.call_id, {"MO_PROBE_SECRET": "one-call-secret"})
    result = await B.argv_handler(ctx, [sys.executable, "-c",
        "import os;print(os.getcwd());print(os.environ['MO_PROBE_SECRET'])"], cwd=cwd.name)
    assert result["exit_code"] == 0
    assert str(cwd) in result["stdout"] and "***" in result["stdout"]
    assert "one-call-secret" not in str(result)
    assert "exec_env_once" not in ctx.services


async def test_actual_shell_uses_apostrophe_unicode_cwd(tmp_path):
    cwd = tmp_path / "实验 空格's"
    cwd.mkdir()
    command = "(Get-Location).Path" if sys.platform == "win32" else "pwd"
    result = await B.bash_handler(_ctx(tmp_path), B.BashArgs(command=command, cwd=cwd.name))
    assert result["exit_code"] == 0 and str(cwd) in result["stdout"]


@pytest.mark.skipif(sys.platform != "win32", reason="requires actual Windows PowerShell")
@pytest.mark.parametrize(("command", "stream", "expected", "exit_code"), [
    ("Write-Output 'plain text'", "stdout", "plain text", 0),
    ("Get-ChildItem | Select-Object Name", "stdout", "sample-file.txt", 0),
    ("[Console]::Error.WriteLine('probe stderr')", "stderr", "probe stderr", 0),
    ("Write-Output 'before exit'; exit 3", "stdout", "before exit", 3),
])
async def test_windows_shell_distinguishes_plain_objects_stderr_and_nonzero_exit(tmp_path, command, stream,
                                                                               expected, exit_code):
    (tmp_path / "sample-file.txt").write_text("sample", encoding="utf-8")
    result = await B.bash_handler(_ctx(tmp_path), B.BashArgs(command=command))
    assert result["exit_code"] == exit_code
    assert expected in result[stream]


@pytest.mark.parametrize("threads", [True, False])
def test_output_bound_does_not_block_large_streams(tmp_path, monkeypatch, threads):
    monkeypatch.setattr(R, "_use_threads", lambda _: threads)
    loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(R.run_confined(
            [sys.executable, "-c", "import sys;sys.stdout.write('a'*500000);sys.stderr.write('b'*500000)"],
            SandboxPolicy("danger-full-access", str(tmp_path)), SandboxProvider([]), max_output=2048, timeout_s=5))
    finally:
        loop.close()
    assert result.exit_code == 0 and result.stdout == "a" * 2048 and result.stderr == "b" * 2048


async def test_cwd_junction_or_symlink_escape_rejected_before_spawn(tmp_path, monkeypatch):
    outside = tmp_path.parent
    monkeypatch.setattr(B, "run_confined", lambda *a, **k: pytest.fail("must reject before spawn"))
    # Resolve boundary is tested without requiring Windows symlink privileges.
    original = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda p, **k: str(outside) if str(p).endswith("linked") else original(p, **k))
    with pytest.raises(ToolError, match="workspace"):
        await B.argv_handler(_ctx(tmp_path), [sys.executable, "-c", "pass"], cwd="linked")
