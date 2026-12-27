"""Automatic test targets: real CPU processes, approved plans, and durable evidence."""

import asyncio
import hashlib
import platform
import sys
from pathlib import Path

import pytest
from sqlmodel import Session

from mo_api.kernel.messages import ProviderReply, ToolCall
from mo_api.kernel.provider import ScriptedProvider
from mo_api.kernel.sandbox.seam import ConfinedArgv, SandboxProvider
from mo_api.kernel.session.store import SessionStore
from mo_api.repro import persistence, service
from mo_api.repro.verification import evaluate_target
from mo_api.storage.repro_memory_tables import ReproCheckpointTable


def _reply(call_id, tool, arguments):
    return ProviderReply(None, tool_calls=(ToolCall(call_id, tool, arguments),))


@pytest.mark.asyncio
@pytest.mark.parametrize("framework,skipped", [("unittest", False), ("pytest", False), ("unittest", True)],
                         ids=["unittest-passes", "pytest-passes", "all-skipped-is-not-verified"])
async def test_automatic_test_target_runs_only_after_approval_and_keeps_evidence(
    tmp_path, engine, monkeypatch, framework, skipped,
):
    root = tmp_path / "workspaces"
    root.mkdir()
    original = tmp_path / "statistics-example"
    original.mkdir()
    (original / "README.md").write_text("# Tiny CPU statistics checks\n", encoding="utf-8")
    (original / "estimator.py").write_text(
        "import math\nimport statistics\n\n"
        "def root_mean_square(values):\n"
        "    return math.sqrt(statistics.mean(value * value for value in values))\n",
        encoding="utf-8",
    )
    if framework == "unittest":
        decorator = '    @unittest.skip("reviewed all-skipped fixture")\n' if skipped else ""
        code = (
            "import unittest\nfrom estimator import root_mean_square\n\n"
            "class TestEstimate(unittest.TestCase):\n" + decorator +
            "    def test_known_magnitude(self):\n"
            "        self.assertAlmostEqual(root_mean_square([3, -3, 3, -3]), 3.0)\n"
        )
    else:
        code = (
            "from estimator import root_mean_square\n\n"
            "def test_known_magnitude():\n"
            "    assert root_mean_square([3, -3, 3, -3]) == 3.0\n"
        )
    (original / "test_estimator.py").write_text(code, encoding="utf-8")
    originals = {path.name: path.read_bytes() for path in original.iterdir()}

    executable = Path(sys.executable)
    canonical = executable.resolve()
    facts = {
        "os": {"system": "windows" if sys.platform == "win32" else "linux"}, "gpu": [],
        "python": [{"path": str(executable), "canonical_path": str(canonical),
                    "version": platform.python_version(),
                    "sha256": hashlib.sha256(canonical.read_bytes()).hexdigest()}],
    }
    monkeypatch.setattr("mo_api.repro.probe.probe", lambda *_args, **_kwargs: facts)
    monkeypatch.setattr(service, "workspace_root", lambda: root)
    monkeypatch.setattr("mo_api.storage.db.get_engine", lambda: engine)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    executed = []
    approved_args = ["-m", framework, "test_estimator.py"]
    if framework == "pytest":
        approved_args.extend(["-q", "--color=no", "-o", "addopts="])

    class ReviewedPythonBackend:
        name = "test-reviewed-generalized-target"

        @staticmethod
        def available():
            return True

        @staticmethod
        def confine(argv, policy):
            assert Path(argv[0]).resolve() == canonical
            assert argv[1:] in [approved_args, ["-I", "-S", "--version"]]
            assert Path(policy.execution_cwd).resolve() == run.workspace.resolve()
            # The real execution lease and imported bytes must exist before dispatch.
            with Session(engine) as session:
                checkpoint = session.get(ReproCheckpointTable, run.id)
                assert checkpoint.owner == run.lease_owner and checkpoint.owner
                assert checkpoint.checkpoint == "tools_started"
            for name, content in originals.items():
                assert (run.workspace / name).read_bytes() == content
            executed.append(list(argv))
            return ConfinedArgv(list(argv), "partial", ())

    monkeypatch.setattr("mo_api.kernel.permissions.setup.default_provider",
                        lambda: SandboxProvider([ReviewedPythonBackend()]))
    current = service.ReproService()
    preview = current.sources().preview(original)
    source = current.sources().import_source(preview["preview_id"], preview["manifest_hash"])
    run = await current.create_planned(source["source_id"], propose_minimum=True)
    plan = run.plan
    target = plan["target"]
    assert plan["minimum_validation"]["status"] == "proposed" and not plan["blockers"]
    assert target["kind"] == "test_suite" and target["test_framework"] == framework
    assert set(target["source_files"]) == {"test_estimator.py", "estimator.py"}
    assert target["argv"] == [str(executable), *approved_args]
    assert plan["authorization"]["approval_mode"] == "reviewed_plan"
    assert plan["authorization"]["approved_command"]["argv"] == target["argv"]
    assert plan["source_manifest_hash"] == source["manifest_hash"]
    assert not run.workspace.exists() and not executed
    binding = plan["version"], plan["hash"]
    with pytest.raises(service.ReproError):
        await current.execute(run.id, *binding)

    provider = ScriptedProvider([
        _reply("probe", "repro_stage", {"stage": "probe"}),
        _reply("setup", "repro_stage", {"stage": "setup"}),
        _reply("smoke", "repro_stage", {"stage": "smoke"}),
        _reply("tests", "run_and_verify", {"argv": target["argv"], "cwd": target["cwd"], "timeout_s": 15}),
        _reply("report", "repro_report", {"verdict": "reproduced", "summary": "The selected tests passed."}),
        ProviderReply("Finished."),
    ])
    approved = current.approve(run.id, *binding)
    assert approved.status == "approved" and run.task is None
    assert not run.workspace.exists() and not executed and not provider.requests
    await current.execute(run.id, *binding, provider=provider, store=SessionStore(tmp_path / "sessions"))
    await asyncio.wait_for(run.task, 30)

    assert run.status == "done", (run.error, run.timeline)
    assert executed == [[str(executable), "-I", "-S", "--version"], target["argv"]]
    expected_verified = not skipped
    assert evaluate_target(run)["target_verified"] is expected_verified
    assert run.verification["target_verified"] is expected_verified
    assert run.verdict == ("reproduced" if expected_verified else "not_reproduced")
    step = next(item for item in run.steps if item.get("argv") == target["argv"])
    assert step["exit_code"] == 0
    assert step["verified"] is expected_verified
    assert step["target_checks"]["target:test_framework"] is expected_verified
    assert step["target_checks"]["target:sources"]
    assert all(value for key, value in step["target_checks"].items() if key != "target:test_framework")
    stream = "stdout" if framework == "pytest" else "stderr"
    log = step["logs"][stream]
    content = (run.workspace / log["path"]).read_bytes()
    assert hashlib.sha256(content).hexdigest() == log["sha256"]
    assert (b"1 passed" if framework == "pytest" else b"Ran 1 test") in content
    if skipped:
        assert b"OK (skipped=1)" in content

    request_count = len(provider.requests)
    history = service.ReproService().get(run.id).to_dict(full=True)
    assert history["readonly"] and history["status"] == "done"
    assert history["verification"] == run.verification
    assert history["plan"] == plan and history["verdict"] == run.verdict
    saved_step = next(item for item in history["steps"] if item["id"] == step["id"])
    assert saved_step["logs"] == step["logs"] and saved_step["verified"] is expected_verified
    assert history["report_version"] == 1 and history["report_md"]
    assert len(provider.requests) == request_count and len(executed) == 2
    assert {path.name: path.read_bytes() for path in original.iterdir()} == originals
    assert not persistence.heartbeat(run.id, run.lease_owner, "tools_started")
