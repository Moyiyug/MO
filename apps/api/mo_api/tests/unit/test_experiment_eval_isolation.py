"""Evaluation launch must validate writable storage before touching it."""

import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    import dotenv
    from mo_api import config
    from mo_api.kernel import workspace_root
    from mo_api.services import api_key_store
    from mo_api.tests.evals import serve_experiment_eval

    production = tmp_path / "production"
    production.mkdir()
    settings = SimpleNamespace(
        database_url=f"sqlite:///{(production / 'user.db').as_posix()}",
        runtime_dir=str(production), checkpoint_db_path=str(production / "checkpoint.db"),
        execute_checkpoint_db_path=str(production / "execution.db"), chroma_index_dir=str(production / "chroma"),
        paper_index_dir=str(production / "papers"), sandbox_workdir_base=str(production / "repos"),
        db_backup_dir=str(production / "backups"), model_profiles_path=str(production / "profiles.json"),
    )

    def get_settings():
        return settings

    get_settings.cache_clear = lambda: None
    monkeypatch.setattr(serve_experiment_eval, "ROOT", tmp_path)
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setattr(config, "get_settings", get_settings)
    monkeypatch.setattr(api_key_store, "get_api_key_store", lambda: SimpleNamespace(apply_all=lambda: None))
    monkeypatch.setattr(api_key_store, "reset_api_key_store", lambda: None)
    monkeypatch.setattr(workspace_root, "_cache", {})
    monkeypatch.setattr(workspace_root, "_is_windows", lambda: False)
    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setitem(sys.modules, "keyring", None)
    return serve_experiment_eval, production


@pytest.mark.parametrize("path", [
    "after/test.db", "after/checkpoints.db-wal", "after/execute-checkpoints.db-shm",
    "after/indexes/papers/index.sqlite3", "after/isolated-server.json", "after/install-faults.jsonl",
    "after/runtime/cache.sqlite3", "after/sessions/session.jsonl", "after/secrets/providers.json",
    "after/workspaces/run/.mo/log.jsonl", "after/repos/run/output.txt", "after/backups/backup.db",
    "shared-budget.sqlite3", "shared-budget.sqlite3-journal",
])
def test_launcher_rejects_writable_paths_hardlinked_to_production(tmp_path, launcher, path):
    app, production = launcher
    out = tmp_path / "output" / "after"
    alias = out.parent / path
    alias.parent.mkdir(parents=True)
    original = production / "user.db"
    original.write_bytes(b"production data")
    try:
        os.link(original, alias)
    except OSError as exc:
        pytest.skip(f"hardlinks unavailable: {exc.errno}")

    with pytest.raises(ValueError, match="evaluation storage"):
        app._configure(tmp_path, out)
    assert original.read_bytes() == b"production data"


def test_launcher_rejects_existing_reparse_storage_directory(tmp_path, launcher, monkeypatch):
    app, _ = launcher
    out = tmp_path / "output" / "after"
    linked = out / "runtime"
    linked.mkdir(parents=True)
    original_lstat = Path.lstat

    def lstat(path):
        if path == linked:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return original_lstat(path)

    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ValueError, match="evaluation storage"):
        app._configure(tmp_path, out)


def test_unlabelable_windows_output_does_not_probe_user_workspace(tmp_path, launcher, monkeypatch):
    from mo_api.kernel import workspace_root
    from mo_api.kernel.sandbox import windows

    app, production = launcher
    out = tmp_path / "output" / "after"
    fallback = production / "user-workspaces"
    checked = []

    def labelable(path):
        checked.append(Path(path))
        return Path(path) == fallback, "fixture label result"

    monkeypatch.setattr(workspace_root, "_is_windows", lambda: True)
    monkeypatch.setattr(workspace_root, "default_windows_root", lambda env=None: fallback)
    monkeypatch.setattr(windows, "root_labelable", labelable)
    with pytest.raises(ValueError, match="evaluation workspace unavailable"):
        app._configure(tmp_path, out)
    assert checked == [out / "workspaces"]
    assert not fallback.exists()


def test_launcher_rejects_path_traversal_before_creating_output(tmp_path, launcher):
    app, _ = launcher
    out = tmp_path / "output" / ".." / "outside" / "after"
    with pytest.raises(ValueError, match="ignored project output"):
        app._configure(tmp_path, out)
    assert not (tmp_path / "outside").exists()


def test_launcher_rejects_shared_ledger_at_configured_production_database(tmp_path, launcher):
    from mo_api.config import get_settings

    app, _ = launcher
    out = tmp_path / "output" / "batch" / "after"
    ledger = out.parent / "shared-budget.sqlite3"
    get_settings().database_url = f"sqlite+pysqlite:///{ledger.as_posix()}"
    with pytest.raises(ValueError, match="production storage must be independent"):
        app._configure(tmp_path, out)
    assert not out.parent.exists()


def test_launcher_isolates_normal_storage_and_repro_credentials(tmp_path, launcher, monkeypatch):
    from mo_api.repro.credentials import CredentialStore

    app, production = launcher
    out = tmp_path / "output" / "after"
    index = out / "indexes" / "papers" / "index.sqlite3"
    index.parent.mkdir(parents=True)
    index.write_bytes(b"prior isolated data")

    def keyring_access(*args):
        pytest.fail("evaluation used the production OS credential store")

    monkeypatch.setitem(sys.modules, "keyring", SimpleNamespace(
        get_keyring=keyring_access, get_password=keyring_access, set_password=keyring_access,
    ))
    app._configure(tmp_path, out)

    store = CredentialStore()
    assert store.backend == "memory"
    assert store.get("preexisting") is None
    assert store.get(store.put("evaluation", "temporary credential")) == "temporary credential"
    assert CredentialStore().get("evaluation") is None
    assert os.environ["DB_BACKUP_DIR"] == str(out / "backups")
    assert os.environ["SANDBOX_WORKDIR_BASE"] == str(out / "repos")
    assert os.environ["MO_SECRETS_DIR"] == str(out / "secrets")
    assert os.environ["MODEL_PROFILES_PATH"] == str(production / "profiles.json")
    assert index.read_bytes() == b"prior isolated data"


def test_workspace_override_probes_only_dedicated_stage(tmp_path, launcher, monkeypatch):
    from mo_api.kernel import workspace_root
    from mo_api.kernel.sandbox import windows

    app, _ = launcher
    out = tmp_path / "output" / "batch" / "after"
    profile = tmp_path / "profile" / "MO"
    workspace = profile / "validation" / "batch" / "after"
    checked = []

    def labelable(path):
        checked.append(Path(path))
        return True, ""

    monkeypatch.setattr(workspace_root, "_is_windows", lambda: True)
    monkeypatch.setattr(workspace_root, "default_windows_root", lambda env=None: profile / "kernel-workspaces")
    monkeypatch.setattr(windows, "root_labelable", labelable)

    assert app._configure(tmp_path, out, workspace=workspace) == workspace
    assert workspace.is_dir()
    assert checked == [workspace]
    assert os.environ["MO_KERNEL_WORKSPACE_ROOT"] == str(workspace)
    assert not (out / "workspaces").exists()
    assert not (profile / "kernel-workspaces").exists()


@pytest.mark.parametrize("relative", ["outside/batch/after", "validation/batch/before", "validation/after",
                                     "validation/batch/../../outside/after"])
def test_workspace_override_rejects_paths_outside_matching_stage(tmp_path, launcher, monkeypatch, relative):
    from mo_api.kernel import workspace_root

    app, _ = launcher
    out = tmp_path / "output" / "batch" / "after"
    profile = tmp_path / "profile" / "MO"
    monkeypatch.setattr(workspace_root, "_is_windows", lambda: True)
    monkeypatch.setattr(workspace_root, "default_windows_root", lambda env=None: profile / "kernel-workspaces")
    with pytest.raises(ValueError, match="dedicated Windows evaluation directory"):
        app._configure(tmp_path, out, workspace=profile / relative)
    assert not out.exists()
    assert not profile.exists()


def test_workspace_override_rejects_reparse_ancestor(tmp_path, launcher, monkeypatch):
    from mo_api.kernel import workspace_root

    app, _ = launcher
    out = tmp_path / "output" / "batch" / "after"
    profile = tmp_path / "profile" / "MO"
    reparse = profile / "validation" / "batch"
    reparse.mkdir(parents=True)
    original_lstat = Path.lstat

    def lstat(path):
        if path == reparse:
            return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return original_lstat(path)

    monkeypatch.setattr(workspace_root, "_is_windows", lambda: True)
    monkeypatch.setattr(workspace_root, "default_windows_root", lambda env=None: profile / "kernel-workspaces")
    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ValueError, match="evaluation storage"):
        app._configure(tmp_path, out, workspace=reparse / "after")
    assert not out.exists()


def test_workspace_override_rejects_overlap_with_production_root(tmp_path, launcher, monkeypatch):
    from mo_api.kernel import workspace_root

    app, _ = launcher
    out = tmp_path / "output" / "batch" / "after"
    profile = tmp_path / "profile" / "MO"
    workspace = profile / "validation" / "batch" / "after"
    monkeypatch.setattr(workspace_root, "_is_windows", lambda: True)
    monkeypatch.setattr(workspace_root, "default_windows_root", lambda env=None: profile / "kernel-workspaces")
    monkeypatch.setenv("MO_KERNEL_WORKSPACE_ROOT", str(workspace.parent))
    with pytest.raises(ValueError, match="production storage must be independent"):
        app._configure(tmp_path, out, workspace=workspace)
    assert not out.exists()
    assert not workspace.exists()
