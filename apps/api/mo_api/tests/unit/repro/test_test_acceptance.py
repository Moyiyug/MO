"""Framework summaries must prove actual passing tests, with intact execution evidence."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

from mo_api.kernel.tools.schema import ToolContext
from mo_api.repro import tools as T
from mo_api.repro.contracts import VerificationTarget
from mo_api.repro.flow import Flow
from mo_api.repro.service import ReproRun
from mo_api.repro.verification import digest, evaluate_target, target_checks

pytestmark = pytest.mark.pure_unit


def target(framework="pytest", **changes):
    return VerificationTarget.model_validate({
        "kind": "test_suite", "description": "验证仓库测试", "source_ref": "test_example.py",
        "source_files": ["test_example.py"], "argv": [sys.executable, "-B", "-m", framework],
        "test_framework": framework, **changes,
    })


@pytest.mark.parametrize("framework", ["pytest", "unittest"])
def test_framework_contract_accepts_no_regex_or_metrics(framework):
    result = target(framework)
    assert result.test_framework == framework
    assert not result.stdout_regex and not result.metrics


@pytest.mark.parametrize("changes", [
    {"kind": "readme_example"}, {"expected_exit_code": 3},
    {"argv": ["echo", "-m", "pytest"]}, {"argv": ["python", "-c", "print('1 passed')"]},
    {"argv": ["python", "-m", "unittest"]}, {"argv": ["python", "demo.py", "-m", "pytest"]},
    {"argv": None, "cmd": "python -m pytest"}, {"test_framework": "unknown"},
])
def test_framework_contract_rejects_unbound_acceptance(changes):
    with pytest.raises(ValueError):
        target(**changes)


def test_legacy_assertions_keep_existing_contract():
    legacy = target(test_framework=None, argv=["custom-test"], expected_exit_code=3, stdout_regex="expected")
    assert legacy.test_framework is None and legacy.expected_exit_code == 3
    with pytest.raises(ValueError):
        target(test_framework=None)


@pytest.fixture
def source_run(tmp_path):
    source = tmp_path / "test_example.py"
    source.write_text("def test_example():\n    assert True\n", encoding="utf-8")
    return SimpleNamespace(workspace=tmp_path, target_source_hashes={source.name: digest(source)})


@pytest.mark.parametrize("stdout,passed", [
    ("================= 2 passed in 0.03s =================\n", True),
    ("2 passed, 1 skipped, 1 xfailed in 0.03s\n", True),
    ("\x1b[32m1 passed\x1b[0m in 0.01s\n", True),
    ("1 passed, 1 failed in 0.01s\n", False),
    ("1 passed, 1 error in 0.01s\n", False),
    ("1 passed, 1 xpassed in 0.01s\n", False),
    ("2 skipped in 0.01s\n", False),
    ("0 passed in 0.01s\n", False),
    ("no tests ran in 0.01s\n", False),
    ("sample: 20 passed in 0.01s\n", False),
    ("20 passed\n", False),
    ("20 passed in 0.01s\n1 failed in 0.03s\n", False),
    ("20 passed in 0.01s\nno tests ran in 0.03s\n", False),
])
def test_pytest_checks_last_framework_summary(source_run, stdout, passed):
    fixed = target()
    source_run.verification_target = fixed.model_dump()
    checks = target_checks(source_run, fixed, stdout, [])
    assert checks == {"target:sources": True, "target:test_framework": passed}


@pytest.mark.parametrize("summary,passed", [
    ("Ran 2 tests in 0.001s\n\nOK\n", True),
    ("Ran 1 test in 0.001s\n\nOK\n", True),
    ("Ran 2 tests in 0.001s\n\nOK (skipped=1)\n", True),
    ("Ran 2 tests in 0.001s\n\nOK (skipped=2)\n", False),
    ("Ran 0 tests in 0.000s\n\nOK\n", False),
    ("Ran 2 tests in 0.001s\n\nFAILED (failures=1)\n", False),
    ("Ran 2 tests in 0.001s\n\nFAILED (unexpected successes=1)\n", False),
    ("Ran 2 tests in 0.001s\n\nOK (unexpected successes=1)\n", False),
    ("Ran 2 tests in 0.001s\n\nOK (expected failures=2)\n", False),
    ("Ran 2 tests in 0.001s\n\nOK (expected failures=1)\n", True),
    ("Ran 1 test in 0.001s\n\nOK\nRan 0 tests in 0.001s\n\nOK\n", False),
    ("Ran 1 test in 0.001s\n\nOK\nRan 1 test in 0.001s\n\nFAILED (errors=1)\n", False),
    ("Ran 1 test in 0.001s\n\nOK\nRan 2 tests in 0.001s\n", False),
    ("OK\n", False),
])
def test_unittest_checks_final_runner_summary_on_stderr(source_run, summary, passed):
    fixed = target("unittest")
    source_run.verification_target = fixed.model_dump()
    checks = target_checks(source_run, fixed, "Ran 2 tests in 0.001s\n\nOK\n", [], stderr=summary)
    assert checks["target:test_framework"] is passed


def test_unittest_can_accept_complete_stdout_summary(source_run):
    fixed = target("unittest")
    source_run.verification_target = fixed.model_dump()
    assert target_checks(source_run, fixed, "Ran 1 test in 0.001s\n\nOK\n", [], stderr="")["target:test_framework"]


@pytest.mark.parametrize("code,stderr_at_limit,verified", [(0, False, True), (1, False, False), (0, True, False)])
def test_execution_retains_stderr_and_requires_exit_and_complete_summary(tmp_path, monkeypatch, source_run,
                                                                       code, stderr_at_limit, verified):
    monkeypatch.setattr(ReproRun, "_db", lambda self, fn: None)
    monkeypatch.setattr(ReproRun, "add_artifact", lambda *args: None)
    fixed = target("unittest")
    run = ReproRun("framework-run", "project", "test", "local:fixture", None, "", tmp_path)
    run.flow = Flow(stage="smoke")
    run.verification_target = fixed.model_dump()
    run.target_source_hashes = source_run.target_source_hashes
    context = ToolContext("session", "call", str(tmp_path), {"repro_run": run})
    stderr = "Ran 2 tests in 0.001s\n\nOK\n"

    async def execute(ctx, args, **kwargs):
        return {"outcome": "ok" if code == 0 else "failed", "exit_code": code,
                "stdout": "", "stderr": stderr, "stderr_at_limit": stderr_at_limit}

    monkeypatch.setattr("mo_api.kernel.tools.builtin.bash.argv_handler", execute)
    result = asyncio.run(T._run_and_verify(context, T.RunVerifyArgs(argv=fixed.argv)))
    assert result["verified"] is verified
    assert evaluate_target(run)["target_verified"] is verified
    assert (tmp_path / result["logs"]["stderr"]["path"]).read_text(encoding="utf-8") == stderr


async def test_runner_forwards_stderr_capture_limit(tmp_path, monkeypatch):
    from mo_api.kernel.sandbox import runner
    from mo_api.kernel.sandbox.policy import SessionSandboxState
    from mo_api.kernel.sandbox.seam import SandboxProvider
    from mo_api.kernel.tools.builtin.bash import _payload

    async def captured(*args):
        return b"", b"sample\n", 0

    monkeypatch.setattr(runner, "_use_threads", lambda os_name: True)
    monkeypatch.setattr(runner, "_run_in_thread", captured)
    result = await runner.run_confined([sys.executable], SessionSandboxState(
        "danger-full-access", str(tmp_path)).resolve("session"), SandboxProvider([]), max_output=7)
    assert _payload(result).get("stderr_at_limit") is True
    assert not _payload(result).get("stdout_at_limit", False)


def test_framework_evidence_can_support_partial_verification():
    from mo_api.repro.flow import Evidence

    flow = Flow()
    flow.record(Evidence("smoke", "python -m pytest", 0, True,
                         target_checks={"target:test_framework": True}))
    assert flow.judge("partially_reproduced")[0] == "partially_reproduced"
