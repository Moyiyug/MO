from __future__ import annotations

import json

import pytest

from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelCallFailureKind
from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.services.reader_report_llm import ReaderReportStageError
from mo_api.services.reader_report_pipeline import ReaderReportPipelineError
from mo_api.tests.live_acceptance_artifacts import (
    classify_live_failure,
    write_live_acceptance_artifacts,
    write_task_flow_acceptance_artifacts,
)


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
            "http_max_retries": 2,
            "counts_are_logical_calls": True,
            "logical_call_budget": 24,
            "phase_call_deltas": {"full": 1, "targeted": 0, "idempotent_reuse": 0},
            "phase_route_deltas": {"full": {"report_outline": 1}, "targeted": {}, "idempotent_reuse": {}},
        },
        snapshot_summary={
            "snapshot_versions": [1, 2],
            "quality": {
                "evaluator_version": "deterministic-v1",
                "deterministic_gate_passed": True,
            },
            "phase_stage_deltas": {"full": {"outline_candidate": 1}, "targeted": {}, "idempotent_reuse": {}},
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
        "http_max_retries": 2,
        "counts_are_logical_calls": True,
        "logical_call_budget": 24,
        "phase_call_deltas": {"full": 1, "idempotent_reuse": 0, "targeted": 0},
        "phase_route_deltas": {"full": {"report_outline": 1}, "idempotent_reuse": {}, "targeted": {}},
    }
    assert paths["report_after"].read_text(encoding="utf-8") == "# 中文定向修订稿\n\n正文更详细。\n"


def test_live_acceptance_artifacts_reject_unapproved_summary_fields(tmp_path):
    with pytest.raises(ValueError, match="unsupported"):
        write_live_acceptance_artifacts(
            tmp_path / "live-deepseek",
            call_summary={"prompt": "must not persist", "total_calls": 1},
            snapshot_summary={"error": {"code": "MODEL_CALL", "stage": "editor"}},
            report_before="",
            report_after="",
            acceptance_note="Stopped after the first failure.",
        )


def _task_flow_summary() -> dict[str, object]:
    return {
        "schema_version": 1,
        "task_status": "REPORT_DRAFT",
        "research_direction": "builtin_rag_framework_comparison",
        "selected_repository_count": 2,
        "github_search_calls": 2,
        "github_query_count": 6,
        "github_result_count": 8,
        "repository_ingest_calls": 2,
        "ingested_file_count": 20,
        "ingested_code_repository_count": 2,
        "ingested_content_bytes": 12000,
        "completed_nodes": sorted(
            [
                "repo_ingest",
                "code_understanding",
                "paper_research",
                "reproducibility",
                "sandbox_runner",
                "comparison_builder",
                "report_writer",
            ]
        ),
        "evidence_count": 12,
        "artifact_count": 6,
        "model_logical_call_count": 30,
        "model_provider_call_counts": {"deepseek": 30},
        "report_route_call_counts": {
            "report_outline": 1,
            "report_section": 8,
            "report_grounding": 2,
            "report_pedagogy": 1,
            "report_editor": 1,
        },
        "editor_changed_section_count": 1,
        "editor_changed_section_keys": ["conclusion"],
        "post_edit_grounding_completed": True,
        "evidence_index_item_count": 8,
        "evidence_index_version_pinned": True,
        "quality_evaluator": "deterministic-v1",
        "deterministic_gate_passed": True,
        "report_version": 1,
        "reader_ready": True,
        "output_language": "zh",
    }


def test_task_flow_artifacts_are_allowlisted_and_redact_sensitive_text(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("DEEPSEEK_API_KEY", "secret-live-key-123")
    paths = write_task_flow_acceptance_artifacts(
        tmp_path / "live-task",
        summary=_task_flow_summary(),
        pre_edit_report=(
            "# 初稿\napi_key=visible C:\\Users\\Admin\\project\\file.py "
            "secret-live-key-123"
        ),
        final_report="# 终稿\nAuthorization: Bearer dangerous-token /srv/mo/report.txt",
        acceptance_note="Completed at D:\\MyProject\\MO.",
    )

    assert {path.name for path in paths.values()} == {
        "summary.json",
        "pre-edit-draft.md",
        "final-report.md",
        "acceptance-note.txt",
    }
    combined = "\n".join(
        path.read_text(encoding="utf-8") for path in paths.values()
    )
    assert "secret-live-key-123" not in combined
    assert "dangerous-token" not in combined
    assert "C:\\Users\\Admin" not in combined
    assert "/srv/mo/report.txt" not in combined
    assert json.loads(paths["summary"].read_text(encoding="utf-8")) == (
        _task_flow_summary()
    )


def test_task_flow_artifacts_reject_profile_ids_and_extra_fields(tmp_path) -> None:
    summary = _task_flow_summary()
    summary["model_profile_id"] = "must-not-persist"

    with pytest.raises(ValueError, match="task-flow summary"):
        write_task_flow_acceptance_artifacts(
            tmp_path / "live-task",
            summary=summary,
            pre_edit_report="",
            final_report="",
            acceptance_note="stopped",
        )


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (ModelConfigError("api_key=top-secret"), "MODEL_CONFIG"),
        (ModelCallError("provider response top-secret"), "MODEL_CALL"),
        (
            ModelCallError(
                "provider response top-secret",
                kind=ModelCallFailureKind.TIMEOUT,
            ),
            "MODEL_TIMEOUT",
        ),
        (
            ReaderReportStageError.from_model_call(
                ModelCallError(
                    "provider response top-secret",
                    kind=ModelCallFailureKind.RATE_LIMIT,
                )
            ),
            "MODEL_RATE_LIMIT",
        ),
        (
            ModelCallError(
                "provider response top-secret",
                kind=ModelCallFailureKind.OUTPUT_LIMIT,
            ),
            "MODEL_OUTPUT_LIMIT",
        ),
        (
            ModelCallError(
                "provider response top-secret",
                kind=ModelCallFailureKind.EMPTY_RESPONSE,
            ),
            "MODEL_EMPTY_RESPONSE",
        ),
        (ReaderReportStageError("Reader-report model call failed; retry"), "MODEL_CALL"),
        (ReaderReportPipelineError("Reader-report ModelGateway call failed"), "MODEL_CALL"),
        (RuntimeError("Reader-report model call failed; api_key=top-secret"), "MODEL_CALL"),
        (RuntimeError("duplicate JSON object key"), "JSON_DUPLICATE_KEYS"),
        (RuntimeError("valid JSON after one syntax-only repair"), "JSON_SYNTAX"),
        (RuntimeError("required schema validation failed"), "SCHEMA_VALIDATION"),
        (
            RuntimeError("Reader-ready deterministic validation is blocked"),
            "DETERMINISTIC_QUALITY_GATE",
        ),
        (RuntimeError("outline finalization requires review"), "OUTLINE_FINALIZATION"),
        (
            ReaderReportStageError(
                "narrative sentence annotations do not match draft prose"
            ),
            "NARRATIVE_ANNOTATION_MISMATCH",
        ),
        (
            ReaderReportStageError(
                "every narrative sentence requires an evidence anchor"
            ),
            "NARRATIVE_SENTENCE_UNANCHORED",
        ),
        (
            ReaderReportStageError("narrative claim anchor lacks a typed location"),
            "NARRATIVE_ANCHOR_LOCATION_MISSING",
        ),
        (
            ReaderReportStageError("narrative claim anchor location is absent"),
            "NARRATIVE_ANCHOR_LOCATION_ABSENT",
        ),
        (RuntimeError("api_key=top-secret provider response"), "UNKNOWN_SAFE"),
    ],
)
def test_live_failure_classification_is_allowlisted_and_never_echoes_message(exc, expected):
    code = classify_live_failure(exc)

    assert code == expected
    assert "secret" not in code.lower()
    assert "provider" not in code.lower()


def test_live_failure_artifact_has_only_allowlisted_code_not_exception_text(tmp_path):
    secret = "top-secret-provider-response"
    code = classify_live_failure(RuntimeError(secret))
    paths = write_live_acceptance_artifacts(
        tmp_path / "live-deepseek",
        call_summary={
            "route_profile_call_counts": [],
            "total_calls": 0,
            "http_max_retries": 0,
            "counts_are_logical_calls": True,
            "logical_call_budget": 24,
            "phase_call_deltas": {},
            "phase_route_deltas": {},
        },
        snapshot_summary={"error": {"code": code, "stage": "outline_candidate"}},
        report_before="",
        report_after="",
        acceptance_note="Stopped after first failure.",
    )

    assert secret not in paths["snapshot_summary"].read_text(encoding="utf-8")


def test_live_schema_failure_artifact_allows_only_structural_diagnostics(tmp_path):
    secret = "provider response api_key=top-secret https://private.example/model"
    paths = write_live_acceptance_artifacts(
        tmp_path / "live-deepseek",
        call_summary={
            "route_profile_call_counts": [],
            "total_calls": 0,
            "http_max_retries": 0,
            "counts_are_logical_calls": True,
            "logical_call_budget": 24,
            "phase_call_deltas": {},
            "phase_route_deltas": {},
        },
        snapshot_summary={
            "error": {
                "code": "SCHEMA_VALIDATION",
                "stage": "outline_candidate",
            },
            "schema_validation_errors": [
                {
                    "location": [
                        "chapter_plans",
                        0,
                        "required_ideas",
                    ],
                    "type": "missing",
                },
                {
                    "location": [
                        "chapter_plans",
                        1,
                        "allowed_artifact_types",
                        0,
                    ],
                    "type": "enum",
                },
                {
                    "location": [],
                    "type": "canonical_chapter_plan_order",
                },
            ],
        },
        report_before="",
        report_after="",
        acceptance_note="Stopped after first failure.",
    )

    summary_text = paths["snapshot_summary"].read_text(encoding="utf-8")
    assert json.loads(summary_text)["schema_validation_errors"] == [
        {
            "location": ["chapter_plans", 0, "required_ideas"],
            "type": "missing",
        },
        {
            "location": ["chapter_plans", 1, "allowed_artifact_types", 0],
            "type": "enum",
        },
        {
            "location": [],
            "type": "canonical_chapter_plan_order",
        },
    ]
    assert secret not in summary_text


def test_live_section_schema_failure_allows_only_structural_diagnostics(tmp_path):
    paths = write_live_acceptance_artifacts(
        tmp_path / "live-deepseek",
        call_summary={
            "route_profile_call_counts": [],
            "total_calls": 0,
            "http_max_retries": 0,
            "counts_are_logical_calls": True,
            "logical_call_budget": 24,
            "phase_call_deltas": {},
            "phase_route_deltas": {},
        },
        snapshot_summary={
            "error": {"code": "SCHEMA_VALIDATION", "stage": "section_write"},
            "schema_validation_errors": [
                {
                    "location": ["sentence_bindings", 0, "anchors"],
                    "type": "too_short",
                }
            ],
        },
        report_before="",
        report_after="",
        acceptance_note="Stopped after first failure.",
    )

    summary = json.loads(paths["snapshot_summary"].read_text(encoding="utf-8"))
    assert summary["schema_validation_errors"] == [
        {
            "location": ["sentence_bindings", 0, "anchors"],
            "type": "too_short",
        }
    ]


@pytest.mark.parametrize(
    "diagnostic",
    [
        {
            "location": ["chapter_plans", 0, "required_ideas"],
            "type": "missing",
            "input": "provider response",
        },
        {
            "location": ["provider response api_key=top-secret"],
            "type": "missing",
        },
        {
            "location": ["chapter_plans"],
            "type": "provider_error",
        },
    ],
)
def test_live_schema_failure_artifact_rejects_non_allowlisted_diagnostics(
    tmp_path,
    diagnostic,
):
    with pytest.raises(ValueError, match="schema validation"):
        write_live_acceptance_artifacts(
            tmp_path / "live-deepseek",
            call_summary={
                "route_profile_call_counts": [],
                "total_calls": 0,
                "http_max_retries": 0,
                "counts_are_logical_calls": True,
                "logical_call_budget": 24,
                "phase_call_deltas": {},
                "phase_route_deltas": {},
            },
            snapshot_summary={
                "error": {
                    "code": "SCHEMA_VALIDATION",
                    "stage": "outline_candidate",
                },
                "schema_validation_errors": [diagnostic],
            },
            report_before="",
            report_after="",
            acceptance_note="Stopped after first failure.",
        )


def test_live_failure_artifact_allows_only_sorted_outline_finalization_codes(tmp_path):
    secret = "candidate text api_key=top-secret"
    paths = write_live_acceptance_artifacts(
        tmp_path / "live-deepseek",
        call_summary={
            "route_profile_call_counts": [],
            "total_calls": 0,
            "http_max_retries": 0,
            "counts_are_logical_calls": True,
            "logical_call_budget": 24,
            "phase_call_deltas": {},
            "phase_route_deltas": {},
        },
        snapshot_summary={
            "error": {"code": "OUTLINE_FINALIZATION", "stage": "outline_candidate"},
            "outline_finalization_attempts": [
                {
                    "attempt": 1,
                    "blocking_issue_codes": [
                        "OUTLINE_LANGUAGE_MISMATCH",
                        "REQUIRED_CLAIM_MISSING",
                    ],
                }
            ],
        },
        report_before="",
        report_after="",
        acceptance_note="Stopped after first failure.",
    )

    summary = json.loads(paths["snapshot_summary"].read_text(encoding="utf-8"))
    assert summary["outline_finalization_attempts"] == [
        {
            "attempt": 1,
            "blocking_issue_codes": [
                "OUTLINE_LANGUAGE_MISMATCH",
                "REQUIRED_CLAIM_MISSING",
            ],
        }
    ]
    assert secret not in paths["snapshot_summary"].read_text(encoding="utf-8")

    with pytest.raises(ValueError, match="outline finalization"):
        write_live_acceptance_artifacts(
            tmp_path / "invalid-live-deepseek",
            call_summary={
                "route_profile_call_counts": [],
                "total_calls": 0,
                "http_max_retries": 0,
                "counts_are_logical_calls": True,
                "logical_call_budget": 24,
                "phase_call_deltas": {},
                "phase_route_deltas": {},
            },
            snapshot_summary={
                "error": {"code": "OUTLINE_FINALIZATION", "stage": "outline_candidate"},
                "outline_finalization_attempts": [
                    {"attempt": 1, "blocking_issue_codes": [secret]}
                ],
            },
            report_before="",
            report_after="",
            acceptance_note="Stopped after first failure.",
        )
