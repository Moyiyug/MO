"""Windows retest 2 (2026-10-29): configured root under D:\\MyProject\\MO\\runtime could not be
labelled Low (icacls exit 5 拒绝访问) — mocked on Linux."""
import os
import types

from mo_api.kernel import workspace_root as WR
from mo_api.kernel.sandbox import win_launch as WL
from mo_api.kernel.sandbox import windows as Wn

DENIED = "D:\\x: 拒绝访问。".encode("cp936")


def _fresh():
    WR._cache.clear()


def test_unconfigured_windows_defaults_to_localappdata():
    _fresh()
    info = WR.resolve(windows=True, labelable=lambda p: (True, "ok"), env={"LOCALAPPDATA": "C:\\Users\\a\\AppData\\Local"})
    assert info.effective.replace("/", "\\").endswith("MO\\kernel-workspaces") and not info.fallback


def test_unlabelable_configured_root_falls_back_and_says_so(tmp_path):
    _fresh()
    bad, good = str(tmp_path / "repo" / "runtime"), str(tmp_path / "lad")
    lab = lambda p: (False, "icacls exit 5: 拒绝访问。") if "repo" in p else (True, "ok")
    info = WR.resolve(windows=True, labelable=lab, env={"MO_KERNEL_WORKSPACE_ROOT": bad, "LOCALAPPDATA": good})
    assert info.fallback and info.effective.startswith(good) and "拒绝访问" in info.note
    assert info.configured == bad


def test_both_unlabelable_keeps_configured_and_reports():
    _fresh()
    info = WR.resolve(windows=True, labelable=lambda p: (False, "icacls exit 5"),
                      env={"MO_KERNEL_WORKSPACE_ROOT": "/d/ws", "LOCALAPPDATA": "/c/lad"})
    assert not info.fallback and info.effective.endswith("ws") and "不可用" in info.note


def test_labelable_configured_root_is_used():
    _fresh()
    info = WR.resolve(windows=True, labelable=lambda p: (True, "ok"), env={"MO_KERNEL_WORKSPACE_ROOT": "/d/ws"})
    assert info.effective.endswith("ws") and info.note is None


def test_posix_unchanged():
    _fresh()
    assert WR.resolve(windows=False, env={}).effective is None
    assert WR.resolve(windows=False, env={"MO_KERNEL_WORKSPACE_ROOT": "/tmp/x"}).effective == os.path.realpath("/tmp/x")


def test_root_labelable_probes_inside_root_and_decodes_cp936(tmp_path):
    Wn._labelable.clear()
    seen = []

    def run(argv, **kw):
        seen.append(argv)
        return types.SimpleNamespace(returncode=5, stderr=DENIED, stdout="已成功处理 0 个文件".encode("cp936"))

    ok, why = Wn.root_labelable(str(tmp_path / "root"), run=run)
    assert not ok and "拒绝访问" in why and "exit 5" in why
    assert seen[0][1].startswith(str(tmp_path / "root")) and seen[0][2] == "/setintegritylevel"
    assert os.listdir(tmp_path / "root") == []  # probe dir removed
    Wn._labelable.clear()


def test_launcher_label_error_includes_icacls_output():
    def run(argv, **kw):
        return types.SimpleNamespace(returncode=5, stderr=DENIED, stdout=b"")

    root, detail = WL._label(["D:\\ws\\repro-1"], "low", run=run)
    assert root == "D:\\ws\\repro-1" and "icacls exit 5" in detail and "拒绝访问" in detail and "\n" not in detail


def test_self_probe_runs_in_effective_root(tmp_path, monkeypatch):
    seen = {}

    def run(argv, **kw):
        seen["cwd"] = kw["cwd"]
        open(os.path.join(kw["cwd"], "probe.txt"), "w").close()
        return types.SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(Wn, "_probe", None)
    assert Wn.self_probe(run=run, shell=None, root=str(tmp_path))[0]
    assert os.path.dirname(seen["cwd"]) == str(tmp_path) and not os.path.exists(seen["cwd"])
    monkeypatch.setattr(Wn, "_probe", None)


def test_kill_and_drain_are_bounded_on_windows(monkeypatch):
    import subprocess

    from mo_api.kernel.sandbox import runner as R

    calls = []

    def fake_run(argv, **kw):
        calls.append((argv[0], kw.get("timeout")))
        raise subprocess.TimeoutExpired(argv, kw.get("timeout"))

    class P:
        pid = 42
        killed = False

        def __init__(self):
            self.stdout = types.SimpleNamespace(close=lambda: calls.append("close"))
            self.stderr = types.SimpleNamespace(close=lambda: calls.append("close"))

        def kill(self):
            P.killed = True

        def communicate(self, timeout=None):
            calls.append(("communicate", timeout))
            raise subprocess.TimeoutExpired("x", timeout)

    monkeypatch.setattr(R, "current_os", lambda: "windows")
    monkeypatch.setattr(subprocess, "run", fake_run)
    p = P()
    R._kill(p)
    R._drain(p)
    assert calls[0] == ("taskkill", R.KILL_WAIT_S) and P.killed
    assert ("communicate", R.KILL_WAIT_S) in calls and calls.count("close") == 2
