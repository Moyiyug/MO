import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mo_api.repro.environment import inspect_workspace_environment
from mo_api.repro.sources import SourceError, SourceStore


@pytest.fixture
def inspected_venv(tmp_path):
    workspace = tmp_path / "实验 working tree"
    venv = workspace / ".venv"
    launcher = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    launcher.parent.mkdir(parents=True)
    launcher.write_bytes(b"not a runnable executable")
    launcher.chmod(0o755)
    host = tmp_path / "uv" / "cpython-3.11.15"
    host.mkdir(parents=True)
    executable = host / ("python.exe" if os.name == "nt" else "python3.11")
    executable.write_bytes(b"known interpreter")
    executable.chmod(0o755)
    record = {"path": str(executable), "canonical_path": str(executable), "version": "3.11.15",
              "sha256": hashlib.sha256(b"known interpreter").hexdigest()}
    store = SourceStore(tmp_path / "source-store")

    def inspect(home: Path, *, version="3.11.15", include_system="false", records=None, uv=False):
        version_field = f"uv = 0.11.26\nversion_info = {version}" if uv else f"version = {version}"
        (venv / "pyvenv.cfg").write_text(
            f"home = {home}\n{version_field}\ninclude-system-site-packages = {include_system}\n",
            encoding="utf-8",
        )
        return inspect_workspace_environment(store, workspace, ">=3.11,<3.12",
                                             host_python=[record] if records is None else records)

    return inspect, executable, record


def _alias(path, target):
    if os.name == "nt":
        from _winapi import CreateJunction

        try:
            CreateJunction(str(target), str(path))
        except PermissionError:
            pytest.skip("This Windows process cannot create junctions")
    else:
        path.symlink_to(target, target_is_directory=True)


def test_static_inspection_binds_previously_probed_interpreter_without_launching_it(inspected_venv):
    inspect, binary, record = inspected_venv
    result = inspect(binary.parent)
    assert result["python"]["version"] == record["version"]
    assert result["workspace_venv"]["base_python"] == {
        "executable": str(binary), "version": record["version"], "sha256": record["sha256"],
        "probed_path": str(binary), "configured_home": str(binary.parent),
    }
    binary.write_bytes(b"changed after probe")
    with pytest.raises(SourceError, match="解释器"):
        inspect(binary.parent)


def test_real_directory_alias_has_to_match_probed_path_and_binary(inspected_venv):
    inspect, binary, record = inspected_venv
    alias = binary.parent.with_name("cpython-3.11")
    _alias(alias, binary.parent)
    recorded = {**record, "path": str(alias / binary.name)}
    result = inspect(alias, records=[recorded])["workspace_venv"]["base_python"]
    assert result["executable"] == str(binary)
    assert result["sha256"] == record["sha256"]
    with pytest.raises(SourceError):
        inspect(alias)  # An unrelated path cannot gain trust by resolving to the same file.
    replacement = alias.with_name("replacement")
    replacement.mkdir()
    (replacement / binary.name).write_bytes(binary.read_bytes())
    if os.name == "nt":
        alias.rmdir()
    else:
        alias.unlink()
    _alias(alias, replacement)
    with pytest.raises(SourceError):
        inspect(alias, records=[recorded])


def test_install_retry_rechecks_unchanged_launcher_with_retargeted_uv_alias(inspected_venv):
    from mo_api.repro.recovery import check_install, install_scope

    inspect, binary, record = inspected_venv
    alias = binary.parent.with_name("cpython-3.11")
    _alias(alias, binary.parent)
    recorded = {**record, "path": str(alias / binary.name)}
    reviewed = inspect(alias, records=[recorded])
    launcher = Path(reviewed["python"]["executable"])
    workspace = launcher.parents[2]
    config = workspace / ".venv" / "pyvenv.cfg"
    original_files = launcher.read_bytes(), config.read_bytes()
    run = SimpleNamespace(workspace=workspace, plan={"hash": "p1", "environment": reviewed}, session=None,
                          preflight={"python": [recorded]}, recovery_attempts=[],
                          recovery_state={"decision": "retry_approved_index"})
    arguments = {"argv": ["uv", "pip", "install", "demo==2"]}
    original = install_scope(run, arguments)
    assert original["reviewable_inputs"]
    run.recovery_attempts.append({**original, "status": "failed", "category": "network"})
    assert check_install(run, install_scope(run, arguments)) is None

    replacement = alias.with_name("replacement")
    replacement.mkdir()
    (replacement / binary.name).write_bytes(binary.read_bytes())
    if os.name == "nt":
        alias.rmdir()
    else:
        alias.unlink()
    _alias(alias, replacement)

    assert (launcher.read_bytes(), config.read_bytes()) == original_files
    changed = install_scope(run, arguments)
    assert check_install(run, changed).code == "INSTALL_PLAN_CHANGED"
    assert not changed["reviewable_inputs"]


def test_old_probe_requires_fresh_host_probe_and_unsafe_venv_config_is_refused(inspected_venv):
    inspect, binary, record = inspected_venv
    with pytest.raises(SourceError) as missing_identity:
        inspect(binary.parent, records=[{"path": str(binary), "version": record["version"]}])
    assert missing_identity.value.code == "HOST_PYTHON_REPROBE_REQUIRED"
    for kwargs in ({"version": "3.11.14"}, {"include_system": "true"}):
        with pytest.raises(SourceError):
            inspect(binary.parent, **kwargs)
    with pytest.raises(SourceError):
        inspect(Path("//host/share/python"))


def test_uv_minor_version_is_completed_only_by_trusted_binary(inspected_venv):
    inspect, binary, record = inspected_venv
    assert inspect(binary.parent, version="3.11", uv=True)["python"]["version"] == record["version"]
    with pytest.raises(SourceError):
        inspect(binary.parent, version="3.11")
    with pytest.raises(SourceError):
        inspect(binary.parent, version="3.12", uv=True)


def test_host_plan_pins_launcher_and_underlying_binary(tmp_path):
    from mo_api.repro.service import ReproService

    launcher = tmp_path / 'launcher'
    base = tmp_path / 'base'
    launcher.write_bytes(b'launcher')
    base.write_bytes(b'base')
    pinned = {'executable': str(launcher), 'canonical_path': str(launcher),
              'sha256': hashlib.sha256(b'launcher').hexdigest(),
              'base': {'path': str(base), 'canonical_path': str(base), 'sha256': hashlib.sha256(b'base').hexdigest()}}
    assert ReproService._approved_host_python_intact(pinned)
    base.write_bytes(b'changed')
    assert not ReproService._approved_host_python_intact(pinned)
