from types import SimpleNamespace

import pytest

from mo_api.kernel.sandbox import win_acl_repair as w


def _runner(fail=()):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        name = argv[0]
        if name == "whoami":
            return SimpleNamespace(returncode=0, stdout=b'"pc\\\\me","S-1-5-21-1-2-3-1001"', stderr=b"")
        sub = argv[2] if len(argv) > 2 else ""
        code = 5 if sub in fail else 0
        return SimpleNamespace(returncode=code, stdout=b"", stderr=b"denied" if code else b"")
    return run, calls


def test_success_backs_up_grants_and_verifies(tmp_path):
    run, calls = _runner()
    root = str(tmp_path / "ws")
    r = w.repair(root, run=run, labelable=lambda p: (True, "ok"), check_reparse=lambda p: False,
                 env={"LOCALAPPDATA": str(tmp_path / "la")})
    assert r.ok and not r.rolled_back and r.backup
    subs = [c[2] for c in calls if c[0] == "icacls"]
    assert subs == ["/save", "/grant"]
    grant = [c for c in calls if c[0] == "icacls" and c[2] == "/grant"][0]
    assert grant[3] == "*S-1-5-21-1-2-3-1001:(OI)(CI)F"


def test_verify_failure_rolls_back(tmp_path):
    run, calls = _runner()
    r = w.repair(str(tmp_path / "ws"), run=run, labelable=lambda p: (False, "icacls exit 5"),
                 check_reparse=lambda p: False, env={"LOCALAPPDATA": str(tmp_path)})
    assert not r.ok and r.rolled_back
    assert [c[2] for c in calls if c[0] == "icacls"] == ["/save", "/grant", "/restore"]


def test_backup_failure_changes_nothing(tmp_path):
    run, calls = _runner(fail=("/save",))
    r = w.repair(str(tmp_path / "ws"), run=run, labelable=lambda p: (True, "ok"),
                 check_reparse=lambda p: False, env={"LOCALAPPDATA": str(tmp_path)})
    assert not r.ok and "未做任何修改" in r.message
    assert [c[2] for c in calls if c[0] == "icacls"] == ["/save"]


def test_grant_failure_no_rollback_needed(tmp_path):
    run, calls = _runner(fail=("/grant",))
    r = w.repair(str(tmp_path / "ws"), run=run, labelable=lambda p: (True, "ok"),
                 check_reparse=lambda p: False, env={"LOCALAPPDATA": str(tmp_path)})
    assert not r.ok and not r.rolled_back and "/restore" not in [c[2] for c in calls if c[0] == "icacls"]


def test_refuses_reparse_points_and_relative(tmp_path):
    run, calls = _runner()
    root = str(tmp_path / "ws")
    r = w.repair(root, run=run, check_reparse=lambda p: p == str(tmp_path))
    assert not r.ok and "重解析点" in r.message and calls == []
    assert not w.repair("rel/path", run=run).ok


def test_route_requires_confirm_and_exact_path(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from mo_api.kernel import workspace_root
    from mo_api.repro import routes

    info = workspace_root.RootInfo("/cfg/root", "/la/ws", True, "note")
    monkeypatch.setattr(workspace_root, "resolve", lambda **k: info)
    app = FastAPI()
    app.include_router(routes.router)
    c = TestClient(app)
    assert c.post("/repro/workspace-root/repair", json={"path": "/other"}).json()["error"] == "PATH_MISMATCH"
    assert c.post("/repro/workspace-root/repair", json={"path": "/cfg/root"}).json()["error"] == "CONFIRM_REQUIRED"
    plan = c.post("/repro/workspace-root/repair", json={"path": "/cfg/root", "dry_run": True}).json()["plan"]
    assert any("/grant" in p for p in plan)
    called = []
    monkeypatch.setattr(routes.sys if hasattr(routes, "sys") else __import__("sys"), "platform", "win32")
    monkeypatch.setattr(w, "repair", lambda root: called.append(root) or w.RepairResult(True, root))
    out = c.post("/repro/workspace-root/repair", json={"path": "/cfg/root", "confirm": True}).json()
    assert out["ok"] and called


def test_route_not_needed_without_fallback(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from mo_api.kernel import workspace_root
    from mo_api.repro import routes

    monkeypatch.setattr(workspace_root, "resolve", lambda **k: workspace_root.RootInfo("/a", "/a", False, None))
    app = FastAPI()
    app.include_router(routes.router)
    assert TestClient(app).post("/repro/workspace-root/repair", json={"confirm": True}).status_code == 409


def test_auto_repair_route_records_explicit_consent_without_editing_permissions(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from mo_api.kernel import workspace_root
    from mo_api.repro import routes

    settings = {"enabled": False}
    monkeypatch.setattr(workspace_root, "resolve", lambda: workspace_root.RootInfo("/cfg/root", "/cfg/root", False, None))
    monkeypatch.setattr(workspace_root, "set_auto_repair",
                        lambda enabled, path: settings.update(enabled=enabled, path=path))
    monkeypatch.setattr(workspace_root, "auto_repair_enabled", lambda: settings["enabled"])
    monkeypatch.setattr(w, "repair", lambda *_: pytest.fail("Saving consent must not repair the directory"))
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        url = "/repro/workspace-root/repair"
        assert client.post(url, json={"path": "/cfg/root", "auto_repair": True}).status_code == 400
        assert client.post(url, json={"path": "/cfg/root", "auto_repair": "true", "confirm": True}).status_code == 400
        assert settings == {"enabled": False}
        for enabled in (True, False):
            result = client.post(url, json={"path": "/cfg/root", "confirm": True, "auto_repair": enabled})
            assert result.status_code == 200
            assert result.json()["workspace_root"]["auto_repair"] is enabled
            assert settings == {"enabled": enabled, "path": "/cfg/root"}
