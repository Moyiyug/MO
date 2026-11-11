"""A requested subdirectory must survive each sandbox wrapper."""

import os

import pytest

from mo_api.kernel.sandbox import runner
from mo_api.kernel.sandbox.bwrap import BwrapBackend
from mo_api.kernel.sandbox.docker import DockerBackend
from mo_api.kernel.sandbox.policy import SandboxPolicy
from mo_api.kernel.sandbox.seam import SandboxProvider


@pytest.mark.parametrize("backend_type,flag", [(BwrapBackend, "--chdir"), (DockerBackend, "-w")])
@pytest.mark.parametrize("nested", [False, True])
async def test_wrapper_preserves_requested_cwd_and_workspace_grant(tmp_path, monkeypatch, backend_type, flag, nested):
    root = tmp_path / "workspace"
    sub = root / "nested project"
    sub.mkdir(parents=True)
    expected = os.path.realpath(sub if nested else root)
    backend = backend_type(binary="test-wrapper")
    monkeypatch.setattr(backend, "available", lambda: True)
    monkeypatch.setattr(runner, "_use_threads", lambda _: True)
    captured = {}

    async def capture(argv, cwd, env, group, timeout_s, token, max_output, output_sink):
        captured.update(argv=argv, cwd=cwd)
        return b"ok", b"", 0

    monkeypatch.setattr(runner, "_run_in_thread", capture)
    policy = SandboxPolicy("workspace-write", str(root))
    result = await runner.run_confined(["python", "example.py"], policy, SandboxProvider([backend]),
                                       cwd=str(sub) if nested else None)
    assert result.outcome == "ok"
    argv = captured["argv"]
    assert captured["cwd"] == expected
    assert argv[argv.index(flag) + 1] == expected
    # Moving execution must not narrow or widen the permission root.
    if backend_type is BwrapBackend:
        assert ["--bind", os.path.realpath(root), os.path.realpath(root)] == argv[argv.index(os.path.realpath(root)) - 1:argv.index(os.path.realpath(root)) + 2]
    else:
        assert f"{os.path.realpath(root)}:{os.path.realpath(root)}:rw" in argv
    assert policy.workspace_root == str(root)


@pytest.mark.parametrize("backend_type", [BwrapBackend, DockerBackend])
async def test_escaped_cwd_is_rejected_before_wrapper(tmp_path, monkeypatch, backend_type):
    root = tmp_path / "workspace"
    root.mkdir()
    backend = backend_type(binary="test-wrapper")
    monkeypatch.setattr(backend, "available", lambda: True)
    with pytest.raises(ValueError, match="cwd must resolve inside"):
        await runner.run_confined(["python", "example.py"], SandboxPolicy("workspace-write", str(root)),
                                  SandboxProvider([backend]), cwd=str(tmp_path))
