from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from mo_api.kernel import workspace_root
from mo_api.kernel.sandbox import win_acl_repair, windows


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    configured = tmp_path / "configured"
    configured.mkdir()
    profile = tmp_path / "profile"
    fallback = workspace_root.default_windows_root({"LOCALAPPDATA": str(profile)})
    monkeypatch.setenv("MO_KERNEL_WORKSPACE_ROOT", str(configured))
    monkeypatch.setenv("MO_SECRETS_DIR", str(tmp_path / "settings"))
    monkeypatch.setenv("LOCALAPPDATA", str(profile))
    monkeypatch.setattr(workspace_root, "_is_windows", lambda: True)
    monkeypatch.setattr(workspace_root, "_cache", {})
    monkeypatch.setattr(workspace_root, "_auto_repair_attempts", set(), raising=False)
    monkeypatch.setattr(win_acl_repair, "current_user_sid", lambda: "S-1-5-21-1-2-3-1001")
    monkeypatch.setattr(windows, "root_labelable", lambda path: (path == str(fallback), "probe"))
    return configured, fallback


def test_persisted_consent_only_repairs_on_startup_and_preserves_fallback(workspace, monkeypatch):
    root, fallback = workspace
    attempted = []

    def repair(path, **options):
        attempted.append((path, options))
        return win_acl_repair.RepairResult(False, path)

    monkeypatch.setattr(win_acl_repair, "repair", repair)
    assert not workspace_root.auto_repair_enabled()
    workspace_root.initialize_auto_repair()
    assert not attempted
    assert workspace_root.set_auto_repair(True, str(root))
    assert workspace_root.auto_repair_enabled()
    assert workspace_root.resolve().effective == str(fallback)
    assert not attempted
    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(lambda _: workspace_root.initialize_auto_repair(), range(4)))
    workspace_root.reset_cache()
    workspace_root.initialize_auto_repair()
    assert len(attempted) == 1 and attempted[0][0] == str(root)
    assert attempted[0][1]["sid"] == "S-1-5-21-1-2-3-1001"
    assert workspace_root.resolve().effective == str(fallback)


def test_success_rechecks_configured_root_after_repair(workspace, monkeypatch):
    root, fallback = workspace
    state = {"writable": False}

    def labelable(path):
        return (path == str(fallback) or state["writable"], "probe")

    def repair(path, **options):
        state["writable"] = True
        workspace_root.reset_cache()
        return win_acl_repair.RepairResult(True, path)

    monkeypatch.setattr(windows, "root_labelable", labelable)
    monkeypatch.setattr(win_acl_repair, "repair", repair)
    assert workspace_root.set_auto_repair(True, str(root))
    assert workspace_root.resolve().fallback
    workspace_root.initialize_auto_repair()
    assert workspace_root.resolve().effective == str(root)
    assert not workspace_root.resolve().fallback


def test_consent_rejects_different_root_principal_and_replaced_directory(workspace, monkeypatch):
    root, fallback = workspace
    attempted = []
    monkeypatch.setattr(win_acl_repair, "repair", lambda *args, **kwargs: attempted.append(args))
    with pytest.raises(workspace_root.AutoRepairError):
        workspace_root.set_auto_repair(True, str(fallback))
    assert workspace_root.set_auto_repair(True, str(root))
    different = root.with_name("other")
    different.mkdir()
    with monkeypatch.context() as changed:
        changed.setenv("MO_KERNEL_WORKSPACE_ROOT", str(different))
        assert not workspace_root.auto_repair_enabled()
        workspace_root.initialize_auto_repair()
    with monkeypatch.context() as changed:
        changed.setattr(win_acl_repair, "current_user_sid", lambda: "S-1-5-21-1-2-3-1002")
        assert not workspace_root.auto_repair_enabled()
        workspace_root.initialize_auto_repair()
    root.rename(root.with_name("original"))
    root.mkdir()
    assert not workspace_root.auto_repair_enabled()
    workspace_root.initialize_auto_repair()
    assert not attempted
    assert workspace_root.set_auto_repair(False, str(root)) is False


def test_already_usable_root_and_corrupt_consent_do_not_trigger_acl_edit(workspace, monkeypatch, tmp_path):
    root, _ = workspace
    attempted = []
    monkeypatch.setattr(win_acl_repair, "repair", lambda *args, **kwargs: attempted.append(args))
    monkeypatch.setattr(windows, "root_labelable", lambda path: (True, "ok"))
    assert workspace_root.set_auto_repair(True, str(root))
    workspace_root.initialize_auto_repair()
    assert not attempted
    consent = next((tmp_path / "settings").glob("*.json"))
    consent.write_text("{not json", encoding="utf-8")
    assert not workspace_root.auto_repair_enabled()
    workspace_root.initialize_auto_repair()
    assert not attempted


def test_non_windows_and_reparse_consent_are_rejected(workspace, monkeypatch):
    root, _ = workspace
    with monkeypatch.context() as changed:
        changed.setattr(workspace_root, "_is_windows", lambda: False)
        assert not workspace_root.auto_repair_enabled()
        with pytest.raises(workspace_root.AutoRepairError):
            workspace_root.set_auto_repair(True, str(root))
    monkeypatch.setattr(win_acl_repair, "reparse_on_path", lambda path: str(root.parent))
    with pytest.raises(workspace_root.AutoRepairError):
        workspace_root.set_auto_repair(True, str(root))


def test_repair_consent_stays_outside_workspace_and_can_be_revoked(workspace, monkeypatch):
    root, fallback = workspace
    attempted = []
    monkeypatch.setattr(win_acl_repair, "repair", lambda *args, **kwargs: attempted.append(args))
    for workspace_path in (root, fallback):
        with monkeypatch.context() as changed:
            changed.setenv("MO_SECRETS_DIR", str(workspace_path / "settings"))
            with pytest.raises(workspace_root.AutoRepairError):
                workspace_root.set_auto_repair(True, str(root))
            assert not (workspace_path / "settings").exists()
    assert workspace_root.set_auto_repair(True, str(root))
    assert workspace_root.set_auto_repair(False, str(root)) is False
    assert not workspace_root.auto_repair_enabled()
    workspace_root.initialize_auto_repair()
    assert not attempted


def test_substitution_during_acl_backup_cannot_reach_grant(workspace, tmp_path):
    root, _ = workspace
    identity = win_acl_repair.repair_target_identity(str(root))
    commands = []

    def run(argv, **options):
        commands.append(argv[2])
        if argv[2] == "/save":
            root.rename(root.with_name("original"))
            root.mkdir()
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    result = win_acl_repair.repair(
        str(root), run=run, env={"LOCALAPPDATA": str(tmp_path)}, sid="S-1-5-21-1-2-3-1001",
        expected_identity=identity,
    )
    assert not result.ok
    assert commands == ["/save"]
