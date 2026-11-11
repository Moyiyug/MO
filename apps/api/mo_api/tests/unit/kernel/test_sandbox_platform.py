import shutil
import sys

import pytest

from mo_api.kernel.sandbox import platform as P
from mo_api.kernel.sandbox.classify import classify
from mo_api.kernel.sandbox.landlock import NOTICE, RUNNER_RULES, LandlockBackend, handled_access
from mo_api.kernel.sandbox.policy import SandboxPolicy
from mo_api.kernel.sandbox.runner import run_confined
from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
from mo_api.kernel.sandbox.windows import RUNNER_RULES as WIN_RULES


@pytest.mark.parametrize("plat,want", [("linux", "linux"), ("darwin", "darwin"), ("win32", "windows"),
                                       ("cygwin", "windows"), ("freebsd13", "other")])
def test_os_detection(plat, want):
    assert P.current_os(plat) == want


@pytest.mark.parametrize("raw,key", [
    ("c:/Users/Kyle/Proj/", "c:\\users\\kyle\\proj"),
    ("C:\\Users\\KYLE\\proj", "c:\\users\\kyle\\proj"),
    ("\\\\?\\C:\\Users\\kyle\\proj", "c:\\users\\kyle\\proj"),
    ("\\\\?\\UNC\\srv\\share\\x", "\\\\srv\\share\\x"),
    ("//srv/share/x/../y", "\\\\srv\\share\\y"),
    ("C:\\", "c:\\"),
])
def test_windows_path_normalization(raw, key):
    assert P.normalize_path(raw, "windows") == key


def test_windows_containment_is_case_insensitive_and_prefix_safe():
    assert P.is_within("C:\\WS\\sub\\f.txt", "c:/ws", "windows")
    assert not P.is_within("C:\\ws2\\f", "C:\\ws", "windows")
    assert not P.is_within("D:\\ws\\f", "C:\\ws", "windows")
    assert P.is_within("\\\\srv\\Share\\a", "\\\\SRV\\share", "windows")


def test_posix_containment_is_case_sensitive():
    assert P.is_within("/ws/a", "/ws", "linux") and not P.is_within("/WS/a", "/ws", "linux")
    assert not P.is_within("/ws2/a", "/ws", "linux")


def test_long_path_and_unc():
    long = "C:\\" + "a\\" * 130
    assert P.long_path(long, "windows").startswith("\\\\?\\C:\\")
    assert P.long_path("\\\\srv\\s\\" + "b\\" * 130, "windows").startswith("\\\\?\\UNC\\srv")
    assert P.long_path("C:\\short", "windows") == "C:\\short"
    assert P.long_path("/" + "a/" * 200, "linux").startswith("/a")
    assert P.is_unc("\\\\srv\\s") and P.is_unc("\\\\?\\UNC\\srv\\s") and not P.is_unc("\\\\?\\C:\\x")


@pytest.fixture
def no_host_shell_fallback(monkeypatch):
    """A simulated PATH must not discover PowerShell from the host's install folders."""
    monkeypatch.setattr(P.os.path, "isfile", lambda _: False)
    monkeypatch.setattr(P.os.path, "exists", lambda _: False)


def test_shell_selection_per_os(no_host_shell_fallback):
    found = {"pwsh": "C:\\pwsh.exe", "powershell": "C:\\ps.exe", "bash": "/bin/bash", "sh": "/bin/sh"}
    w = P.select_shell("windows", which=found.get)
    assert w.kind == "pwsh"
    argv = P.shell_argv(w, "Get-ChildItem")
    assert argv[0] == "C:\\pwsh.exe" and "-NoProfile" in argv and argv[-1].endswith(P.PS_EXIT_SUFFIX)
    assert "Get-ChildItem" in argv[-1] and "UTF8" in argv[-1]
    assert P.select_shell("windows", which={"powershell": "ps"}.get).kind == "powershell"
    assert P.select_shell("windows", which={"bash": "/bin/bash"}.get) is None  # Git Bash not default
    assert P.shell_argv(P.select_shell("linux", which=found.get), "ls") == ["/bin/bash", "-lc", "ls"]
    assert P.select_shell("darwin", which={"sh": "/bin/sh"}.get).kind == "sh"


def test_decode_utf8_gbk_and_crlf():
    assert P.decode_output("中文\r\nok".encode("utf-8"), "windows") == "中文\nok"
    assert P.decode_output("拒绝访问。\r\n".encode("gbk"), "windows", fallback="gbk") == "拒绝访问。\n"
    assert "\ufffd" in P.decode_output(b"\xff\xfe\xfa", "linux", fallback="ascii")


def test_child_env_scrubs_secrets_and_sets_temp():
    env = {"PATH": "/bin", "DEEPSEEK_API_KEY": "x", "HOME": "/h", "GITHUB_TOKEN": "t", "Path": "C:\\w"}
    posix = P.child_env(env, "linux", tmp="/tmp/s")
    assert posix["PATH"] == "/bin" and "DEEPSEEK_API_KEY" not in posix and posix["TMPDIR"] == "/tmp/s"
    win = P.child_env({"Path": "C:\\w", "SystemRoot": "C:\\Windows", "OPENAI_API_KEY": "k"}, "windows", tmp="C:\\t")
    assert win["Path"] == "C:\\w" and win["SystemRoot"] and "OPENAI_API_KEY" not in win
    assert win["TEMP"] == win["TMP"] == "C:\\t" and win["PYTHONIOENCODING"] == "utf-8"


def test_landlock_access_bits_by_abi():
    assert handled_access(1) & (1 << 13) == 0 and handled_access(2) & (1 << 13)
    assert handled_access(3) & (1 << 14) and not handled_access(2) & (1 << 14)


def test_landlock_partial_notice_is_not_runner_failure():
    # dsh post-mortem 0004: notice + child exit 1 (e.g. grep no match) is the child's result
    c = ConfinedArgv(["x"], "partial", ("permission denied",), RUNNER_RULES)
    assert classify(1, NOTICE + "\n", c) == ("failed", None)
    assert classify(125, "mo-landlock: restrict_self failed errno=1", c)[0] == "runner_failure"
    assert classify(1, "mo-landlock: something", c)[0] == "failed"  # status-gated
    w = ConfinedArgv(["x"], "partial", ("access is denied",), WIN_RULES)
    assert classify(1, "mo-lowbox: x", w)[0] == "failed" and classify(125, "mo-lowbox: x", w)[0] == "runner_failure"
    assert classify(1, "Access is denied.", w)[0] == "denied"


def test_capability_report_shape():
    cap = P.capability_report().to_dict()
    assert cap["os"] == P.current_os()
    assert set(cap) >= {"backend", "available", "enforcement", "shell", "landlock_abi", "notes",
                        "effective_default_mode"}
    if not cap["available"]:
        assert cap["effective_default_mode"] == "read-only"


ll = LandlockBackend()


@pytest.mark.skipif(not sys.platform.startswith("linux") or not ll.available(), reason="needs Linux Landlock")
async def test_landlock_backend_real(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    outside = tmp_path / "out"
    outside.mkdir()
    prov = SandboxProvider([ll])
    ok = await run_confined(["bash", "-c", "echo hi > a && cat a"], SandboxPolicy("workspace-write", str(ws), session_id="ll"), prov)
    assert ok.outcome == "ok" and ok.stdout.strip() == "hi" and ok.backend == "landlock"
    den = await run_confined(["bash", "-c", f"echo x > {outside}/b"], SandboxPolicy("workspace-write", str(ws), session_id="ll"), prov)
    assert den.outcome == "denied" and not (outside / "b").exists()
    ro = await run_confined(["bash", "-c", "echo y > /dev/null && echo x > c"], SandboxPolicy("read-only", str(ws)), prov)
    assert ro.outcome == "denied" and not (ws / "c").exists()
    child = await run_confined(["bash", "-c", "exit 1"], SandboxPolicy("read-only", str(ws)), prov)
    assert child.outcome == "failed"


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("sandbox-exec"), reason="macOS only")
async def test_seatbelt_real(tmp_path):  # pragma: no cover - macOS
    from mo_api.kernel.sandbox.seatbelt import SeatbeltBackend
    res = await run_confined(["bash", "-c", "echo x > /usr/local/mo-probe"], SandboxPolicy("workspace-write", str(tmp_path)),
                             SandboxProvider([SeatbeltBackend()]))
    assert res.outcome == "denied"


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="Windows only")
async def test_windows_restricted_real(tmp_path):  # pragma: no cover - Windows
    from mo_api.kernel.sandbox.windows import WindowsRestrictedBackend
    ws, outside = tmp_path / "ws", tmp_path / "outside"
    ws.mkdir()
    outside.mkdir()  # a place this user can normally write, but outside the workspace
    target = outside / "mo-probe.txt"
    res = await run_confined([sys.executable, "-c", f"open(r'{target}', 'w').write('x')"],
                             SandboxPolicy("workspace-write", str(ws)), SandboxProvider([WindowsRestrictedBackend()]))
    assert res.outcome == "denied" and res.enforcement == "partial" and not target.exists()


def test_capability_endpoint_only_when_kernel_on(monkeypatch):
    from fastapi.testclient import TestClient

    from mo_api.main import create_app

    monkeypatch.setenv("MO_AGENT_KERNEL", "off")
    assert TestClient(create_app()).get("/kernel/sandbox").status_code == 404
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    body = TestClient(create_app()).get("/kernel/sandbox").json()
    assert body["os"] == P.current_os() and "enforcement" in body


def test_win_launch_job_struct_layout():
    import ctypes

    from mo_api.kernel.sandbox import win_launch as WL

    if ctypes.sizeof(ctypes.c_void_p) == 8:  # x64 layout (same on every 64-bit host)
        assert ctypes.sizeof(WL.JOBOBJECT_BASIC_LIMIT_INFORMATION) == 64
        assert ctypes.sizeof(WL.IO_COUNTERS) == 48
        assert ctypes.sizeof(WL.JOBOBJECT_EXTENDED_LIMIT_INFORMATION) == 144
        assert ctypes.sizeof(WL.STARTUPINFOW) == 104


def test_windows_backend_launches_by_script_path_and_classifies(tmp_path):
    from mo_api.kernel.sandbox.windows import LAUNCHER, WindowsRestrictedBackend

    c = WindowsRestrictedBackend().confine(["cmd", "/c", "echo"], SandboxPolicy("read-only", str(tmp_path)))
    assert c.argv[1:3] == ["-I", LAUNCHER] and LAUNCHER.endswith("win_launch.py") and c.denial_in_stdout
    assert "-m" not in c.argv[:3]
    # Python's blocked write lands on stdout with an empty stderr.
    assert classify(1, "", c, "BLOCKED 13 Permission denied")[0] == "denied"
    assert classify(1, "", c, "PermissionError: [Errno 13] Permission denied: 'x'")[0] == "denied"
    assert classify(1, "[WinError 5] 拒绝访问。", c)[0] == "denied"
    assert classify(1, "", c, "nothing here") == ("failed", None)
    # Launcher could not even start/import → runner failure, not the command's failure.
    assert classify(1, "ModuleNotFoundError: No module named 'mo_api'", c)[0] == "runner_failure"
    assert classify(2, f"python: can't open file '{LAUNCHER}': [Errno 2]", c)[0] == "runner_failure"
    assert classify(125, "mo-lowbox: OpenProcessToken 6", c)[0] == "runner_failure"
    # Backends that did not opt in never read stdout for denials.
    plain = ConfinedArgv(["x"], "full", ("permission denied",))
    assert classify(1, "", plain, "Permission denied") == ("failed", None)


def test_windows_backend_unavailable_when_self_probe_fails(monkeypatch):
    from mo_api.kernel.sandbox import windows as WB

    monkeypatch.setattr(WB.sys, "platform", "win32")
    monkeypatch.setattr(WB.shutil, "which", lambda exe: "C:\\Windows\\System32\\icacls.exe")
    monkeypatch.setattr(WB, "_probe", (False, "mo-lowbox: OpenProcessToken 6"))
    assert WB.WindowsRestrictedBackend().available() is False
    monkeypatch.setattr(WB, "_probe", (True, "exit 0"))
    assert WB.WindowsRestrictedBackend().available() is True


def _fake_icacls(calls, fail=()):
    import types

    def run(argv, capture_output=True):
        calls.append(list(argv))
        if "/save" in argv and "/save" not in fail:
            with open(argv[argv.index("/save") + 1], "w") as fh:
                fh.write("acl")
        rc = 1 if any(f in argv for f in fail) else 0
        return types.SimpleNamespace(returncode=rc, stdout=b"", stderr=b"")
    return run


def test_win_launch_validate_rejects_before_label():
    from mo_api.kernel.sandbox import win_launch as WL

    assert WL._validate("workspace-write", []) == "empty argv"
    assert WL._validate("workspace-write", ["  "]) == "empty argv"
    assert WL._validate("bogus", ["x"]).startswith("unknown mode")
    assert WL._validate("workspace-write", ["cmd"]) is None
    # ordering: main() validates before any label/token work
    import inspect
    src = inspect.getsource(WL.main)
    assert src.index("_validate(") < src.index("_bind()") < src.index("_snapshot_labels(") < src.index("_label(roots")


def test_win_launch_restore_labels_paths(monkeypatch):
    from mo_api.kernel.sandbox import win_launch as WL

    sets: list = []
    runs: list = []
    monkeypatch.setattr(WL, "_set_label_sddl", lambda p, s: sets.append((p, s)) or True)
    monkeypatch.setattr(WL.subprocess, "run", lambda a, **k: runs.append(a))
    # originally unlabelled -> empty SACL (label removed), no icacls
    assert WL._restore_labels({"C:/ws": ""}) == [] and sets[-1][1] == "" and not runs
    # unknown original -> also remove
    assert WL._restore_labels({"C:/ws": None}) == [] and sets[-1][1] == ""
    # originally labelled -> exact SDDL restored
    assert WL._restore_labels({"C:/ws": "S:(ML;OICI;NW;;;ME)"}) == [] and sets[-1][1] == "S:(ML;OICI;NW;;;ME)"


def test_win_launch_restore_labels_fallback(monkeypatch):
    import types

    from mo_api.kernel.sandbox import win_launch as WL

    runs: list = []
    monkeypatch.setattr(WL, "_set_label_sddl", lambda p, s: False)
    monkeypatch.setattr(WL.subprocess, "run",
                        lambda a, **k: runs.append(a) or types.SimpleNamespace(returncode=0))
    assert WL._restore_labels({"C:/ws": "S:(ML;OICI;NW;;;HI)"}) == []
    assert runs[-1][2:] == ["/setintegritylevel", "(OI)(CI)high"]
    runs.clear()
    # unlabelled originally and API failed: never "fix" it with a medium label; report instead
    assert WL._restore_labels({"C:/ws": ""}) == ["C:/ws"] and not runs


def test_win_launch_sddl_to_icacls():
    from mo_api.kernel.sandbox import win_launch as WL

    assert WL._sddl_to_icacls("S:(ML;OICI;NW;;;LW)") == "(OI)(CI)low"
    assert WL._sddl_to_icacls("S:(ML;;NW;;;ME)") == "medium"
    assert WL._sddl_to_icacls("") == "medium"


def test_windows_runner_rule_only_matches_the_launcher_itself():
    """A child's own `can't open file` / uv exit 2 is a command failure with visible stderr,
    not SANDBOX_RUNNER_FAILED (which hid stderr and bypassed the repro repeat guard)."""
    w = ConfinedArgv(["x"], "partial", ("access is denied",), WIN_RULES)
    child = "C:\\py\\python.exe: can't open file 'C:\\ws\\train.py': [Errno 2] No such file or directory"
    assert classify(2, child, w)[0] == "failed"
    assert classify(2, "error: No interpreter found for Python 3.11 in managed installations", w)[0] == "failed"
    launcher = ("C:\\py\\python.exe: can't open file 'C:\\mo\\kernel\\sandbox\\win_launch.py': "
                "[Errno 2] No such file or directory")
    assert classify(2, launcher, w)[0] == "runner_failure"


def test_windows_shell_skips_windowsapps_alias(monkeypatch, no_host_shell_fallback):
    paths = {"pwsh": "C:\\Users\\k\\AppData\\Local\\Microsoft\\WindowsApps\\pwsh.exe",
             "powershell": "C:\\Windows\\System32\\WindowsPowerShell\\v1.0\\powershell.exe"}
    spec = P.select_shell("windows", which=paths.get)
    assert spec.kind == "powershell" and "WindowsApps" not in spec.argv_prefix[0]
    assert P.is_app_alias(paths["pwsh"]) and not P.is_app_alias(paths["powershell"])


def test_windows_self_probe_runs_real_shell_writing_a_file(monkeypatch):
    import os
    import types

    from mo_api.kernel.sandbox import windows as Wn

    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return types.SimpleNamespace(returncode=1, stderr=b"mo-lowbox: CreateProcessAsUser 1920")

    monkeypatch.setattr(Wn, "_probe", None)
    ok, why = Wn.self_probe(run=fake_run, shell=("pwsh.exe", "-Command", "PRE;"))
    assert not ok and "1920" in why
    assert seen["argv"][3] == "workspace-write" and "Set-Content" in seen["argv"][-1]

    def good(argv, **kw):
        open(os.path.join(kw["cwd"], "probe.txt"), "w").close()
        return types.SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(Wn, "_probe", None)
    assert Wn.self_probe(run=good, shell=None)[0]
    monkeypatch.setattr(Wn, "_probe", None)


def test_runner_works_on_selector_loop_via_threads(tmp_path, monkeypatch):
    """Windows uvicorn --reload runs a SelectorEventLoop: create_subprocess_exec raises
    NotImplementedError there. The thread path must work on any loop, with timeout + kill."""
    import asyncio
    import time

    from mo_api.kernel.control import CancelToken
    from mo_api.kernel.sandbox import runner as R

    monkeypatch.setenv("MO_SUBPROCESS_THREADS", "1")
    pol = SandboxPolicy("danger-full-access", str(tmp_path))
    prov = SandboxProvider([])

    async def boom(*a, **k):
        raise NotImplementedError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", boom)  # as on the Windows selector loop

    async def scenario():
        ok = await run_confined([sys.executable, "-c", "import sys;print('hi');print('err',file=sys.stderr);sys.exit(3)"], pol, prov)
        assert (ok.exit_code, ok.stdout.strip(), ok.stderr.strip(), ok.outcome) == (3, "hi", "err", "failed")
        t = time.monotonic()
        to = await run_confined([sys.executable, "-c", "import time;time.sleep(30)"], pol, prov, timeout_s=1)
        assert to.outcome == "timeout" and time.monotonic() - t < 10
        tok = CancelToken()
        task = asyncio.ensure_future(run_confined([sys.executable, "-c", "import time;time.sleep(30)"], pol, prov, token=tok))
        await asyncio.sleep(0.5)
        tok.cancel("user")
        with pytest.raises(BaseException):
            await task
        assert time.monotonic() - t < 15
        missing = await run_confined([str(tmp_path / "missing-program")], pol, prov)
        assert missing.outcome == "runner_failure" and "process not started" in missing.stderr

    loop = asyncio.SelectorEventLoop()
    try:
        loop.run_until_complete(scenario())
    finally:
        loop.close()


def test_tool_caches_default_into_workspace_and_caller_env_wins(tmp_path):
    from mo_api.kernel.sandbox.runner import _tool_caches

    w = _tool_caches("C:\\ws", "windows")
    assert w["UV_CACHE_DIR"] == "C:\\ws\\.cache\\uv" and w["TEMP"] == "C:\\ws\\.cache\\tmp"
    lx = _tool_caches(str(tmp_path), "linux")
    assert lx["UV_CACHE_DIR"] == str(tmp_path / ".cache" / "uv") and "TEMP" not in lx


async def test_run_confined_passes_uv_cache(tmp_path):
    res = await run_confined([sys.executable, "-c", "import os;print(os.environ['UV_CACHE_DIR'])"], SandboxPolicy("danger-full-access", str(tmp_path)),
                             SandboxProvider([]))
    assert res.stdout.strip() == str(tmp_path / ".cache" / "uv")


def test_uv_python_mirror_host_allowed():
    from mo_api.kernel.permissions.network import host_allowed

    assert host_allowed("releases.astral.sh") and host_allowed("release-assets.githubusercontent.com")


def test_probe_reports_real_shell_kind(monkeypatch):
    from mo_api.repro import probe as pr

    monkeypatch.setattr(P, "select_shell", lambda os_name: P.ShellSpec("powershell", ("powershell.exe", "-Command", "")))
    assert pr._shell_kind(True) == "powershell"


@pytest.mark.parametrize("cmd,want", [
    ("uv venv .venv && uv pip install torch", "uv venv .venv; if ($?) { uv pip install torch }"),
    ("a && b || c", "a && b || c"),
    ("echo 'x && y'", "echo 'x && y'"),
    ("if (1) { a && b }", "if (1) { a && b }"),
    ("python t.py 2>&1", "python t.py 2>&1"),
])
def test_ps51_chain(cmd, want):
    assert P.ps51_chain(cmd) == want


def test_shell_argv_rewrites_only_for_windows_powershell_51():
    ps = P.ShellSpec("powershell", ("powershell.exe", "-Command", "PRE;"))
    pw = P.ShellSpec("pwsh", ("pwsh.exe", "-Command", "PRE;"))
    assert P.shell_argv(ps, "a && b")[-1] == "PRE;" + P.PS_COMMAND_PREFIX + "a; if ($?) { b }" + P.PS_EXIT_SUFFIX
    assert P.shell_argv(pw, "a && b")[-1] == "PRE;" + P.PS_COMMAND_PREFIX + "a && b" + P.PS_EXIT_SUFFIX


# ---- version-aware PowerShell profile (5.1 vs 7.x)

def _spec(kind, ver):
    return P.ShellSpec(kind, ("x.exe", "-Command", P.ps_prelude(kind, ver)), ver)


def test_select_shell_probes_version_once_and_builds_matching_prelude(no_host_shell_fallback):
    calls = []
    probe = lambda path, kind: calls.append(path) or ("5.1.22621.4391" if kind == "powershell" else "7.4.6")
    ps = P.select_shell("windows", which={"powershell": "ps.exe"}.get, probe=probe)
    assert ps.version.startswith("5.1") and ps.ps_major_minor == (5, 1)
    assert "Out-File:Encoding']='utf8'" in ps.argv_prefix[-1] and "$PSStyle" not in ps.argv_prefix[-1]
    pw = P.select_shell("windows", which={"pwsh": "pwsh.exe"}.get, probe=probe)
    assert pw.ps_major_minor == (7, 4)
    assert "PlainText" in pw.argv_prefix[-1] and "PSNativeCommandUseErrorActionPreference=$false" in pw.argv_prefix[-1]
    assert "Out-File:Encoding" not in pw.argv_prefix[-1]  # 7 already writes UTF-8 (no BOM)
    assert calls == ["ps.exe", "pwsh.exe"]


def test_ps_version_cached_and_defaults_off_windows():
    P._PS_VERSIONS.clear()
    assert P.ps_version("nope.exe", "powershell") == "5.1"
    assert P.ps_version("nope7.exe", "pwsh") == "7.0"
    P._PS_VERSIONS["nope.exe"] = "5.1.1"
    assert P.ps_version("nope.exe", "powershell") == "5.1.1"
    P._PS_VERSIONS.clear()


def test_prelude_pwsh70_has_no_psstyle_but_both_force_utf8_console_and_continue():
    for kind, ver in (("pwsh", "7.0.3"), ("powershell", "5.1")):
        pre = P.ps_prelude(kind, ver)
        assert "UTF8Encoding]::new($false)" in pre and "$ErrorActionPreference='Continue'" in pre
        assert pre.endswith("$global:LASTEXITCODE=$null;")
    assert "$PSStyle" not in P.ps_prelude("pwsh", "7.1")


def test_exit_suffix_observes_error_records_before_using_native_status():
    # Real process semantics are exercised in test_command_execution_windows.py.
    s = P.PS_EXIT_SUFFIX
    assert "System.Management.Automation.ErrorRecord" in s
    assert s.index("if ($script:__mo_failed)") < s.index("exit [int]$script:__mo_native")


@pytest.mark.parametrize("ver", ["5.1", "7.4"])
@pytest.mark.parametrize("cmd,want", [
    ("ls -la", "Get-ChildItem -Force"),
    ("ls -l", "Get-ChildItem"),
    ("ls -a runs", "Get-ChildItem -Force runs"),
    ("ls -R", "Get-ChildItem -Recurse"),
    ("cd x; ls -la", "cd x; Get-ChildItem -Force"),
    ("Get-ChildItem -Force", "Get-ChildItem -Force"),
    ("echo ls -la", "echo ls -la"),
])
def test_ls_rewrite_both_versions(ver, cmd, want):
    kind = "powershell" if ver == "5.1" else "pwsh"
    out, notes = P.ps_rewrite(_spec(kind, ver), cmd)
    assert out == want and bool(notes) == (out != cmd)


def test_curl_alias_only_rewritten_on_51_and_chain_only_on_51():
    out, notes = P.ps_rewrite(_spec("powershell", "5.1"), "curl -sI https://x && echo ok")
    assert out == "curl.exe -sI https://x; if ($?) { echo ok }" and len(notes) == 2
    out, notes = P.ps_rewrite(_spec("pwsh", "7.4"), "curl -sI https://x && echo ok")
    assert out == "curl -sI https://x && echo ok" and notes == []
    assert P.ps_rewrite(_spec("powershell", "5.1"), "curl.exe -s x")[0] == "curl.exe -s x"


def test_cmd_fallback_when_no_powershell(no_host_shell_fallback):
    s = P.select_shell("windows", which={"cmd": "C:\\Windows\\System32\\cmd.exe"}.get)
    assert s.kind == "cmd" and P.shell_argv(s, "dir") == ["C:\\Windows\\System32\\cmd.exe", "/d", "/s", "/c", "dir"]
