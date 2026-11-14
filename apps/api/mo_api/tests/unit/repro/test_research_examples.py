"""Approved study recipes run real, bounded synthetic comparisons offline."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys

import pytest

from mo_api.repro.contracts import VerificationTarget


def test_partial_or_conflicting_conditions_never_compile_to_a_command():
    from mo_api.repro.research_examples import StudySpec, prepare, review

    draft = StudySpec(domain="bandit", title="研究窗口", question="怎样更快适应变化？",
                      method="adaptive_window", baseline="cumulative_epsilon",
                      settings={"rounds": 30, "change_point": 30, "script": "unreviewed.py"})
    assessment = review(draft)
    assert any("变化点" in reason for reason in assessment["blockers"])
    assert any("未经审查" in reason for reason in assessment["blockers"])
    assert not assessment["protocol_hash"]
    with pytest.raises(ValueError):
        prepare(draft)


@pytest.mark.parametrize("case", ["bandit", "coverage"])
def test_actual_study_evidence_supports_a_checked_result(tmp_path, case):
    from mo_api.repro.research_examples import EXAMPLES, StudySpec, describe_preparation, prepare, read_result

    spec = StudySpec.model_validate(EXAMPLES[case])
    prepared = prepare(spec)
    target = VerificationTarget.model_validate(prepared["target"])
    assert prepared["preparation"] == describe_preparation(spec)
    assert set(prepared["generated_files"]) == {"variant.py"}
    for name in target.source_files:
        if name in prepared["generated_files"]:
            data = prepared["generated_files"][name].encode("utf-8")
        else:
            data = (prepared["source_dir"] / name).read_bytes()
        output = tmp_path / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        assert hashlib.sha256(data).hexdigest() == prepared["preparation"]["source_hashes"][name]

    completed = subprocess.run([sys.executable, *target.argv[1:]], cwd=tmp_path,
                               capture_output=True, text=True, encoding="utf-8", check=True, timeout=25)
    assert re.search(target.stdout_regex, completed.stdout, re.M)
    result = read_result(completed.stdout, spec, expected=prepared["review"])
    assert result is not None
    assert result["comparison"]["delta"] == pytest.approx(result["methods"][1]["mean"] - result["methods"][0]["mean"])
    assert len(result["methods"][0]["values"]) == result["repeats"] > 1
    assert [method["id"] for method in result["methods"]] == [spec.baseline, spec.method]
    assert result["samples"][-1]["values"][spec.method] == pytest.approx(result["methods"][1]["mean"])

    payload = json.loads(completed.stdout.removeprefix("MO_RESEARCH_RESULT "))
    payload["methods"][0]["mean"] += 1234
    altered = "MO_RESEARCH_RESULT " + json.dumps(payload)
    assert read_result(altered, spec) is None
    assert read_result(completed.stdout + completed.stdout, spec) is None

    (tmp_path / "variant.py").write_text('raise RuntimeError("candidate loaded before verification")\n', encoding="utf-8")
    tampered = subprocess.run([sys.executable, *target.argv[1:]], cwd=tmp_path,
                              capture_output=True, text=True, encoding="utf-8", timeout=25)
    assert tampered.returncode != 0
    assert "generated variant source changed" in tampered.stderr
    assert "candidate loaded before verification" not in tampered.stderr


def test_method_edit_keeps_fair_evaluation_fixed_but_rebinds_execution():
    from mo_api.repro.research_examples import EXAMPLES, StudySpec, describe_preparation, review

    preset = EXAMPLES["bandit"]
    draft = StudySpec.model_validate(preset)
    variant = StudySpec.model_validate({**preset, "method": "adaptive_window", "settings": {
        **preset["settings"], "short_window": 18, "drift_threshold": 0.22,
    }})
    original, changed = review(draft), review(variant)
    assert not changed["blockers"]
    assert changed["protocol_hash"] == original["protocol_hash"]
    assert changed["spec_hash"] != original["spec_hash"]
    assert changed["evaluation_seeds"] == original["evaluation_seeds"]
    preparation = describe_preparation(variant)
    assert "--- baseline (cumulative_epsilon)" in preparation["diff"]
    assert "+++ variant.py (adaptive_window)" in preparation["diff"]
    assert '"short_window": 18' in preparation["generated_files"]["variant.py"]
    assert "evaluator.py" in preparation["files"]
    assert preparation["evaluator_hash"] == describe_preparation(draft)["evaluator_hash"]

    evaluation = variant.model_copy(update={"purpose": "evaluation"})
    held = review(evaluation)
    assert held["protocol_hash"] != changed["protocol_hash"]
    assert set(held["evaluation_seeds"]).isdisjoint(changed["evaluation_seeds"])


def test_bootstrap_candidate_can_change_without_redefining_the_protocol():
    from mo_api.repro.research_examples import EXAMPLES, StudySpec, prepare

    preset = EXAMPLES["coverage"]
    initial = prepare(StudySpec.model_validate(preset))
    revised = prepare(StudySpec.model_validate({**preset, "settings": {**preset["settings"], "bootstrap_resamples": 299}}))
    assert initial["review"]["protocol_hash"] == revised["review"]["protocol_hash"]
    assert initial["review"]["spec_hash"] != revised["review"]["spec_hash"]
    assert initial["preparation"]["source_hashes"]["variant.py"] != revised["preparation"]["source_hashes"]["variant.py"]
    assert "range(299)" in revised["generated_files"]["variant.py"]
