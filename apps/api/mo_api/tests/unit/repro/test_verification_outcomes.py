"""Regression cases observed on Windows; isolate process outcomes from verification policy."""
import asyncio
import sys

import pytest

from mo_api.kernel.tools.schema import ToolContext, ToolError
from mo_api.kernel.control import CancelToken
from mo_api.kernel.sandbox.policy import SessionSandboxState
from mo_api.kernel.sandbox.seam import SandboxProvider
from mo_api.repro import tools as T
from mo_api.repro.flow import Flow
from mo_api.repro.service import ReproRun


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setattr(ReproRun, "_db", lambda self, fn: None)
    run = ReproRun("test-run", "project", "test", "local:fixture", None, "", tmp_path)
    run.flow = Flow(stage="smoke")
    return ToolContext("session", "call", str(tmp_path), {"repro_run": run})


@pytest.mark.parametrize("outcome,code,expect,passed", [
    ("ok", 0, {"metrics": ["accuracy"]}, True),
    ("failed", 3, {"exit_code": None, "metrics": ["accuracy"]}, False),
    ("failed", 3, {"exit_code": 3}, True),
    ("timeout", 124, {"exit_code": 124, "metrics": ["accuracy"]}, False),
    ("cancelled", 130, {"exit_code": 130, "metrics": ["accuracy"]}, False),
    ("denied", 0, {"metrics": ["accuracy"]}, False),
    ("runner_failure", 0, {"metrics": ["accuracy"]}, False),
    ("unavailable", 0, {"metrics": ["accuracy"]}, False),
    ("ok", 0, {"exit_code": None}, False),
])
def test_outcome_must_qualify_before_checks(context, monkeypatch, outcome, code, expect, passed):
    async def execute(ctx, args):
        return {"outcome": outcome, "exit_code": code, "stdout": "accuracy=0.9\n", "stderr": ""}
    monkeypatch.setattr(T, "bash_handler", execute)
    result = asyncio.run(T._run_and_verify(context, T.RunVerifyArgs(cmd="example", expect=expect)))
    assert result["verified"] is passed
    assert context.services["repro_run"].flow.evidence[-1].verified is passed


def test_metric_does_not_match_a_different_split():
    assert T._metrics("val_accuracy=0.88\ntrain_accuracy=0.99", ["accuracy"]) == {}


def test_metrics_support_scientific_numbers_without_substring_matches():
    assert T._metrics("g.data=24.7041\nloss=1.2e+03\naccuracy=.9\n", ["g.data", "loss", "accuracy"]) == {
        "g.data": 24.7041, "loss": 1200.0, "accuracy": 0.9}


def test_regex_error_is_rejected_before_execution(context, monkeypatch):
    calls = []
    async def execute(ctx, args):
        calls.append(args)
        return {"outcome": "ok", "exit_code": 0, "stdout": "ok", "stderr": ""}
    monkeypatch.setattr(T, "bash_handler", execute)
    with pytest.raises(ToolError) as caught:
        asyncio.run(T._run_and_verify(context, T.RunVerifyArgs(cmd="unused", expect={"regex": "["})))
    assert caught.value.code == "BAD_REGEX"
    assert not calls
    assert not any(s["status"] == "running" for s in context.services["repro_run"].steps)


async def test_run_and_verify_writes_live_prefix_and_finalizes_after_cancel(context):
    run = context.services["repro_run"]
    token = CancelToken()
    context.services.update(sandbox_state=SessionSandboxState("danger-full-access", context.workspace),
                            sandbox_provider=SandboxProvider([]), cancel_token=token)
    task = asyncio.create_task(T._run_and_verify(context, T.RunVerifyArgs(
        argv=[sys.executable, "-c", "import time;print('live prefix',flush=True);time.sleep(30)"])))
    try:
        async with asyncio.timeout(10):
            while not run.steps or not run.steps[0].get("logs"):
                await asyncio.sleep(0.02)
            pending = run.steps[0]["logs"]["stdout"]
            log = run.workspace / pending["path"]
            while b"live prefix" not in log.read_bytes():
                await asyncio.sleep(0.02)
        assert pending["sha256"] is None
    finally:
        token.cancel()
        result = await task
    assert result["outcome"] == "cancelled" and result["verified"] is False
    assert result["logs"]["stdout"]["sha256"]
    assert "live prefix" in log.read_text(encoding="utf-8")
