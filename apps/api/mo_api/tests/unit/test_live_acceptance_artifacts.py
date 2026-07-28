from __future__ import annotations

import json

import pytest

from mo_api.tests.live_acceptance_artifacts import write_live_acceptance_artifacts


def test_live_acceptance_artifacts_write_only_expected_sanitized_files(tmp_path):
    paths = write_live_acceptance_artifacts(
        tmp_path / "live-deepseek",
        call_summary={
            "route_profile_call_counts": [
                {
                    "route": "report_outline",
                    "profile_id": "deepseek-reasoning",
                    "call_count": 1,
                }
            ],
            "total_calls": 1,
        },
        snapshot_summary={
            "snapshot_versions": [1, 2],
            "quality": {
                "evaluator_version": "deterministic-v1",
                "deterministic_gate_passed": True,
            },
        },
        report_before="# 中文初稿\n\n正文。\n",
        report_after="# 中文定向修订稿\n\n正文更详细。\n",
        acceptance_note="Live acceptance completed without recording provider payloads.",
    )

    assert {path.name for path in paths.values()} == {
        "call-summary.json",
        "snapshot-quality-summary.json",
        "report-before.md",
        "report-after.md",
        "acceptance-note.txt",
    }
    assert json.loads(paths["call_summary"].read_text(encoding="utf-8")) == {
        "route_profile_call_counts": [
            {
                "call_count": 1,
                "profile_id": "deepseek-reasoning",
                "route": "report_outline",
            }
        ],
        "total_calls": 1,
    }
    assert paths["report_after"].read_text(encoding="utf-8") == "# 中文定向修订稿\n\n正文更详细。\n"


def test_live_acceptance_artifacts_reject_unapproved_summary_fields(tmp_path):
    with pytest.raises(ValueError, match="unsupported"):
        write_live_acceptance_artifacts(
            tmp_path / "live-deepseek",
            call_summary={"prompt": "must not persist", "total_calls": 1},
            snapshot_summary={"error": {"class": "ModelCallError", "stage": "editor"}},
            report_before="",
            report_after="",
            acceptance_note="Stopped after the first failure.",
        )
