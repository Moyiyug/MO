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


def test_shell_selection_per_os():
    found = {"pwsh": "C:\\pwsh.exe", "powershell": "C:\\ps.exe", "bash": "/bin/bash", "sh": "/bin/sh"}
    w = P.select_shell("windows", which=found.get)
    assert w.kind == "pwsh"
    argv = P.shell_argv(w, "Get-ChildItem")
    assert argv[0] == "C:\\pwsh.exe" and "-NoProfile" in argv and argv[-1].endswith("Get-ChildItem")
    assert "UTF8" in argv[-1]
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
    res = await run_confined(["cmd", "/c", "echo x > C:\\Windows\\mo-probe.txt"],
                             SandboxPolicy("workspace-write", str(tmp_path)), SandboxProvider([WindowsRestrictedBackend()]))
    assert res.outcome == "denied" and res.enforcement == "partial"


def test_capability_endpoint_only_when_kernel_on(monkeypatch):
    from fastapi.testclient import TestClient

    from mo_api.main import create_app

    monkeypatch.setenv("MO_AGENT_KERNEL", "off")
    assert TestClient(create_app()).get("/kernel/sandbox").status_code == 404
    monkeypatch.setenv("MO_AGENT_KERNEL", "on")
    body = TestClient(create_app()).get("/kernel/sandbox").json()
    assert body["os"] == P.current_os() and "enforcement" in body
