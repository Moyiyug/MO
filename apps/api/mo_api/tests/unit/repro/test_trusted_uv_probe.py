import functools
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from mo_api.repro import probe


@pytest.fixture
def uv_installations(tmp_path, monkeypatch):
    if os.name != "nt":
        pytest.skip("requires real Windows directory junctions")
    from _winapi import CreateJunction

    uv_root = tmp_path / "host uv"
    uv_root.mkdir()
    installations = {}

    def install(root, version):
        path = root / f"cpython-{version}-windows-x86_64-none" / "python.exe"
        path.parent.mkdir(parents=True)
        path.write_bytes(version.encode("ascii"))
        installations[path] = version
        return path

    def junction(root, name, target):
        home = root / f"cpython-{name}-windows-x86_64-none"
        try:
            CreateJunction(str(target.parent), str(home))
        except PermissionError:
            pytest.skip("this Windows process cannot create junctions")
        return home / "python.exe"

    py311 = install(uv_root, "3.11.15")
    py312 = install(uv_root, "3.12.13")
    py313 = install(tmp_path / "other", "3.13.7")
    aliases = [junction(uv_root, "3.11", py311), junction(uv_root, "3.12", py312)]
    wrong_version = junction(uv_root, "3.10", py311)
    escaping = junction(uv_root, "3.13", py313)
    other_alias = junction(tmp_path, "3.11", py311)
    discovered = {"uv": "uv.exe", "python": str(other_alias), "python3.13": str(escaping)}
    attempts = []

    def run(argv, timeout=8):
        attempts.append(argv)
        if argv[0] == "uv.exe":
            assert argv == ["uv.exe", "--offline", "--no-config", "python", "dir"]
            return str(uv_root)
        executable = Path(argv[0]).resolve()
        if executable in installations:
            assert argv[1:4] == ["-I", "-S", "-c"]
            return json.dumps({"path": str(executable), "base_path": str(executable),
                               "version": installations[executable], "implementation": "CPython"})
        return None

    monkeypatch.setattr(probe, "_run", run)
    return discovered.get, aliases, [wrong_version, escaping, other_alias], attempts


def test_host_probe_lists_only_verified_uv_version_junctions(uv_installations):
    which, aliases, ignored, attempts = uv_installations
    facts = probe.probe(None, ["python"], which=which)
    assert list(facts).index("trusted_uv_aliases") < list(facts).index("python")
    offered = facts["trusted_uv_aliases"]
    assert [row["path"] for row in offered] == list(map(str, aliases))
    assert {row["path"] for row in facts["python"]}.issuperset(map(str, ignored))
    for row, alias in zip(offered, aliases, strict=True):
        canonical, digest = probe.python_binary_identity(alias)
        assert row["version"] in {"3.11.15", "3.12.13"}
        assert row["canonical_path"] == str(canonical) and row["sha256"] == digest
        assert row["venv_argv"] == ["uv", "--offline", "--no-config", "venv", "--no-python-downloads",
                                   "--python", str(alias), ".venv"]
    assert sum(argv[0] == "uv.exe" for argv in attempts) == 1


async def test_env_probe_recommends_exact_offline_argv_without_granting_approval(tmp_path, monkeypatch, uv_installations):
    from mo_api.kernel.permissions.tiers import PermissionTable
    from mo_api.kernel.tools.schema import ToolContext
    from mo_api.repro import tools
    from mo_api.repro.lifecycle import ReviewPermissionTable

    which, aliases, _, _ = uv_installations
    monkeypatch.setattr(probe, "probe", functools.partial(probe.probe, which=which))
    recorded = []
    run = SimpleNamespace(mode="reproduce", flow=SimpleNamespace(stage="setup"),
                          verification_target=None, on_probe=recorded.append)
    ctx = ToolContext("session", "call", str(tmp_path), {"repro_run": run})
    result = await tools._env_probe(ctx, tools.ProbeArgs(checks=["python"]))
    instruction = result["uv_alias_instruction"]
    assert "绝对路径" in instruction and "单独审批" in instruction and "uv python list" in instruction
    assert "uv_alias_instruction" not in recorded[0]
    assert result["trusted_uv_aliases"] == recorded[0]["trusted_uv_aliases"]
    argv = result["trusted_uv_aliases"][0]["venv_argv"]
    assert argv[-2] == str(aliases[0])
    gate = ReviewPermissionTable(run, PermissionTable())
    assert gate.decide("run_and_verify", "exec", {"argv": argv, "cwd": ".", "timeout_s": 35})[0] == "ask"
    assert not gate.used


def test_public_run_does_not_expose_model_only_uv_invocation():
    from mo_api.repro.public_view import public_run_summary

    env = {"python": [{"version": "3.12.13"}], "trusted_uv_aliases": [{"venv_argv": ["uv", "venv"]}]}
    public = public_run_summary({"env": env, "preflight": env})

    assert public["env"] == {"python": env["python"]}
    assert public["preflight"] == {"python": env["python"]}
    assert "trusted_uv_aliases" in env
