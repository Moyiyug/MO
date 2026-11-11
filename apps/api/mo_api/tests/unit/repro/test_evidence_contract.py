"""Fail-closed report and comparison regressions; no network or model calls."""
import asyncio
import hashlib

import pytest

from mo_api.kernel.tools.schema import ToolContext
from mo_api.repro.flow import Evidence, Flow
from mo_api.repro.service import ReproRun
from mo_api.repro import tools as T


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setattr(ReproRun, "_db", lambda self, fn: None)
    monkeypatch.setattr(ReproRun, "add_artifact", lambda *args: None)
    run = ReproRun("evidence-run", "project", "test", "local:fixture", None, "", tmp_path)
    run.flow = Flow(stage="experiment")
    return ToolContext("session", "call", str(tmp_path), {"repro_run": run})


def test_exit_zero_is_not_a_reproduction_result():
    flow = Flow()
    flow.record(Evidence("experiment", "echo no experiment", 0, True, {"exit_code": True}))
    assert flow.judge("reproduced")[0] == "not_reproduced"


def test_metric_without_fixed_target_is_only_partial():
    flow = Flow()
    flow.record(Evidence("experiment", "train", 0, True, {"metric:accuracy": True}, {"accuracy": 0.9}))
    verdict, reason = flow.judge("reproduced")
    assert verdict == "partially_reproduced"
    assert reason


def test_compare_rejects_hand_entered_measurement(context):
    result = asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "unmeasured_score", "paper": 0.9, "ours": 0.9}])))
    assert result["rows"][0]["ours"] is None
    assert result["rows"][0]["within_tol"] is None
    assert result["compared"] == 0
    assert result["comparable"] is False


def test_downgraded_report_does_not_repeat_false_success(context):
    result = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="成功复现，所有指标已达标。")))
    run = context.services["repro_run"]
    assert result["verdict"] == "not_reproduced"
    assert "成功复现，所有指标已达标" not in run.summary
    assert "成功复现，所有指标已达标" not in run.report_md


def configure_target(context, *, regex=None, metrics=None):
    run = context.services["repro_run"]
    source = run.workspace / "train.py"
    source.write_text("# reviewed source\n", encoding="utf-8")
    readme = run.workspace / "README.md"
    readme.write_text("# reviewed example\npython train.py\n", encoding="utf-8")
    run.verification_target = {"kind": "test_suite" if regex else "readme_example", "description": "fixed target",
        "cmd": "train", "source_ref": "README.md:2", "source_files": ["README.md", "train.py"],
        "stdout_regex": regex, "metrics": metrics or []}
    run.target_source_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (source, readme)}
    return run


def execute(context, monkeypatch, stdout, *, command="train", code=0):
    async def process(ctx, args):
        return {"outcome": "ok" if code == 0 else "failed", "exit_code": code, "stdout": stdout, "stderr": ""}
    monkeypatch.setattr(T, "bash_handler", process)
    return asyncio.run(T._run_and_verify(context, T.RunVerifyArgs(cmd=command)))


def test_target_extracts_observation_and_ignores_fabricated_ours(context, monkeypatch):
    configure_target(context, metrics=[{"name": "accuracy", "value": 0.9, "tolerance": 0.02}])
    result = execute(context, monkeypatch, "accuracy=0.91\n")
    assert result.get("observations"), "target must produce a traceable observation"
    observation = result["observations"][0]
    comparison = asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "accuracy", "ours": 1.0, "paper": 1.0}])))
    row = comparison["rows"][0]
    assert row["ours"] == 0.91 and row["paper"] == 0.9
    assert row["observation_id"] == observation["id"] and observation["line"] == 1
    assert observation["unit"] == "number"


def test_percent_does_not_silently_compare_with_fraction(context, monkeypatch):
    run = configure_target(context, metrics=[{"name": "accuracy", "value": 0.9, "tolerance": 0.02}])
    result = execute(context, monkeypatch, "accuracy=90%\n")
    assert result["verified"] is False
    judged = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="done")))
    assert judged["verdict"] != "reproduced"


def test_wrong_metric_qualifier_cannot_satisfy_target(context, monkeypatch):
    configure_target(context, metrics=[{"name": "accuracy", "value": 0.9}])
    result = execute(context, monkeypatch, "train accuracy=0.9\n")
    assert result["verified"] is False
    assert result["observations"] == []


def test_raw_readme_values_follow_reviewed_stdout_lines(context, monkeypatch):
    configure_target(context, metrics=[{"name": "gradient", "value": 138.8338, "stdout_line": 2},
                                       {"name": "result", "value": 24.7041, "stdout_line": 1}])
    result = execute(context, monkeypatch, "24.7041\n138.8338\n")
    assert result["verified"]
    assert {o["metric"]: o["line"] for o in result["observations"]} == {"gradient": 2, "result": 1}


def test_report_projects_all_target_metrics_after_model_uses_wrong_setting(context, monkeypatch):
    run = configure_target(context, metrics=[{"name": "result", "value": 24.7041, "stdout_line": 1},
                                              {"name": "gradient", "value": 138.8338, "stdout_line": 2},
                                              {"name": "weight", "value": 645.5773, "stdout_line": 3}])
    result = execute(context, monkeypatch, "24.7041\n138.8338\n645.5773\n")
    compare = asyncio.run(T._compare(context, T.CompareArgs(rows=[
        {"metric": "gradient", "setting": "descriptive README example", "paper": 100, "ours": 100},
    ])))
    assert compare["compared"] == 0
    report = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="done")))
    assert report["verdict"] == "reproduced"
    assert run.comparison["comparable"] and run.comparison["compared"] == 3
    assert [(row["paper"], row["ours"], row["source_ref"], row["observation_id"], row["evidence"]["line"])
            for row in run.comparison["rows"]] == [
        (observation["value"], observation["value"], "README.md:2", observation["id"], observation["line"])
        for observation in result["observations"]
    ]


def test_report_retains_scale_warning_when_later_tool_omits_it(context, monkeypatch):
    run = configure_target(context, metrics=[{"name": "accuracy", "value": 0.9}])
    execute(context, monkeypatch, "accuracy=0.9\n")
    asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "accuracy"}], scale_note="one epoch")))
    asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "accuracy"}])))
    report = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="done")))
    assert report["verdict"] == "partially_reproduced"
    assert run.comparison["scale_note"] == "one epoch" and run.comparison["compared"] == 0


def test_report_drops_comparison_values_when_source_changes(context, monkeypatch):
    run = configure_target(context, metrics=[{"name": "accuracy", "value": 0.9}])
    execute(context, monkeypatch, "accuracy=0.9\n")
    assert asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "accuracy"}])))["compared"] == 1
    (run.workspace / "train.py").write_text("# changed\n", encoding="utf-8")
    report = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="done")))
    assert report["verdict"] != "reproduced"
    assert run.comparison["rows"][0]["ours"] is None and run.comparison["rows"][0]["observation_id"] is None


def test_missing_source_reference_cannot_bind_target(context, monkeypatch):
    run = configure_target(context, regex=r"^2 passed$")
    run.verification_target["source_ref"] = "README.md:100"
    assert not execute(context, monkeypatch, "2 passed\n")["verified"]


def test_unrelated_command_and_wrong_setting_cannot_supply_comparison(context, monkeypatch):
    run = configure_target(context, metrics=[{"name": "accuracy", "value": 0.9}])
    run.verification_target["setting"] = "validation"
    execute(context, monkeypatch, "accuracy=0.9\n", command="other")
    comparison = asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "accuracy", "setting": "train"}])))
    assert comparison["compared"] == 0 and comparison["rows"][0]["source_ref"] is None
    comparison = asyncio.run(T._compare(context, T.CompareArgs(rows=[{"metric": "accuracy"}])))
    assert comparison["compared"] == 0 and comparison["rows"][0]["ours"] is None


def test_target_can_explicitly_expect_nonzero(context, monkeypatch):
    run = configure_target(context, regex=r"^assertion handled$")
    run.verification_target["expected_exit_code"] = 3
    assert execute(context, monkeypatch, "assertion handled\n", code=3)["verified"] is True
    judged = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="all paper metrics verified")))
    assert judged["verdict"] == "reproduced" and "all paper metrics" not in run.summary


def test_fixed_assertion_can_verify_a_test_suite(context, monkeypatch):
    configure_target(context, regex=r"^2 passed$")
    execute(context, monkeypatch, "2 passed\n")
    judged = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="2 tests passed")))
    assert judged["verdict"] == "reproduced"
    assert judged.get("verification", {}).get("target_verified") is True


def test_reviewed_target_is_verified_when_executed_at_smoke_stage(context, monkeypatch):
    run = configure_target(context, regex=r"^2 passed$")
    run.flow.stage = "smoke"
    assert execute(context, monkeypatch, "2 passed\n")["verified"]
    judged = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="done")))
    assert judged["verdict"] == "reproduced"


def test_snapshot_change_invalidates_matching_command(context, monkeypatch):
    run = configure_target(context, regex=r"^2 passed$")
    run.approved_source_intact = lambda: False
    assert not execute(context, monkeypatch, "2 passed\n")["verified"]


@pytest.mark.parametrize("change", ["log", "source", "later_failure"])
def test_changed_or_failed_evidence_cannot_keep_success(context, monkeypatch, change):
    run = configure_target(context, regex=r"^2 passed$")
    result = execute(context, monkeypatch, "2 passed\n")
    if change == "log":
        assert result.get("logs"), "execution must retain its log"
        (run.workspace / result["logs"]["stdout"]["path"]).write_text("tampered\n", encoding="utf-8")
    elif change == "source":
        (run.workspace / "train.py").write_text("# changed\n", encoding="utf-8")
    else:
        execute(context, monkeypatch, "failed", code=1)
    judged = asyncio.run(T._repro_report(context, T.ReportArgs(verdict="reproduced", summary="done")))
    assert judged["verdict"] != "reproduced"
