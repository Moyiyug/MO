"""Bounded local output for explicitly enabled live-model acceptance tests."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Mapping


_FILENAMES = {
    "call_summary": "call-summary.json",
    "snapshot_summary": "snapshot-quality-summary.json",
    "report_before": "report-before.md",
    "report_after": "report-after.md",
    "acceptance_note": "acceptance-note.txt",
}

_TASK_FLOW_FILENAMES = {
    "summary": "summary.json",
    "pre_edit": "pre-edit-draft.md",
    "final_report": "final-report.md",
    "acceptance_note": "acceptance-note.txt",
}

_TASK_FLOW_NODES = {
    "repo_ingest",
    "code_understanding",
    "paper_research",
    "reproducibility",
    "sandbox_runner",
    "comparison_builder",
    "report_writer",
}

_TASK_FLOW_REPORT_ROUTES = {
    "report_outline",
    "report_section",
    "report_grounding",
    "report_pedagogy",
    "report_editor",
}

_TASK_FLOW_SECTIONS = {
    "conclusion",
    "problem_framing",
    "research_landscape",
    "method_comparison",
    "gaps_and_contradictions",
    "experiment_plan",
    "decision_path",
    "limitations_and_references",
}

_WINDOWS_ABSOLUTE_PATH = re.compile(
    r"(?i)(?<![A-Za-z0-9])(?:[A-Z]:[\\/])(?:[^\s<>:\"|?*]+[\\/]?)+"
)
_POSIX_ABSOLUTE_PATH = re.compile(r"(?<![\w:/])/(?:[^/\s]+/)+[^/\s]+")
_CREDENTIAL_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|token|secret|password)\s*[:=]\s*\S+"
)
_AUTHORIZATION_BEARER = re.compile(
    r"(?i)\bauthorization\s*:\s*bearer\s+\S+"
)
_TOKEN_LITERAL = re.compile(
    r"\b(?:ghp_[A-Za-z0-9]+|github_pat_[A-Za-z0-9_]+|sk-[A-Za-z0-9_-]{12,})\b"
)
_SECRET_ENV_NAMES = (
    "DEEPSEEK_API_KEY",
    "GITHUB_TOKEN",
    "QWEN_API_KEY",
    "KIMI_API_KEY",
    "OPENAI_API_KEY",
)

_FAILURE_CODES = {
    "MODEL_CONFIG",
    "MODEL_CALL",
    "MODEL_TIMEOUT",
    "MODEL_RATE_LIMIT",
    "MODEL_CONNECTION",
    "MODEL_REQUEST",
    "MODEL_PROVIDER",
    "MODEL_OUTPUT_LIMIT",
    "MODEL_EMPTY_RESPONSE",
    "JSON_SYNTAX",
    "JSON_DUPLICATE_KEYS",
    "SCHEMA_VALIDATION",
    "DETERMINISTIC_QUALITY_GATE",
    "OUTLINE_FINALIZATION",
    "STAGE_CONTRACT",
    "NARRATIVE_ANNOTATION_MISMATCH",
    "NARRATIVE_SENTENCE_UNANCHORED",
    "NARRATIVE_ANCHOR_LOCATION_MISSING",
    "NARRATIVE_ANCHOR_LOCATION_ABSENT",
    "UNKNOWN_SAFE",
}

_MODEL_FAILURE_CODES = {
    "timeout": "MODEL_TIMEOUT",
    "rate_limit": "MODEL_RATE_LIMIT",
    "connection": "MODEL_CONNECTION",
    "request": "MODEL_REQUEST",
    "provider": "MODEL_PROVIDER",
    "output_limit": "MODEL_OUTPUT_LIMIT",
    "empty_response": "MODEL_EMPTY_RESPONSE",
    "unknown": "MODEL_CALL",
}

_NARRATIVE_BINDING_FAILURE_CODES = {
    "narrative sentence annotations do not match draft prose": (
        "NARRATIVE_ANNOTATION_MISMATCH"
    ),
    "every narrative sentence requires an evidence anchor": (
        "NARRATIVE_SENTENCE_UNANCHORED"
    ),
    "narrative claim anchor lacks a typed location": (
        "NARRATIVE_ANCHOR_LOCATION_MISSING"
    ),
    "narrative claim anchor location is absent": (
        "NARRATIVE_ANCHOR_LOCATION_ABSENT"
    ),
}

_OUTLINE_FINALIZATION_CODES = {
    "CANONICAL_SECTION_ORDER_INVALID",
    "LEARNING_OBJECTIVE_DUPLICATE",
    "LEARNING_OBJECTIVE_UNCOVERED",
    "CHAPTER_PURPOSE_QUESTION_DUPLICATE",
    "CHAPTER_REQUIRED_IDEA_MISSING",
    "OUTLINE_LANGUAGE_MISMATCH",
    "RESEARCH_OBJECT_CONTEXT_INSUFFICIENT",
    "RESEARCH_OBJECT_MISMATCH",
    "REQUIRED_CLAIM_CONTEXT_MISSING",
    "REQUIRED_CLAIM_MISSING",
    "EVIDENCE_TOPIC_UNSUPPORTED",
}

_OUTLINE_SCHEMA_LOCATION_FIELDS = {
    "title",
    "audience_level",
    "learning_objectives",
    "prerequisite_concepts",
    "core_terms",
    "central_question",
    "argument_thesis",
    "chapter_plans",
    "common_misconceptions",
    "expected_conclusion_status",
    "evidence_gap_summary",
    "language",
    "section_key",
    "purpose",
    "questions",
    "concepts",
    "allowed_artifact_types",
    "required_claim_ids",
    "required_evidence_topics",
    "planned_examples",
    "previous_connection",
    "next_connection",
    "forbidden_overclaims",
    "required_ideas",
}

_OUTLINE_SCHEMA_ERROR_TYPES = {
    "missing",
    "literal_error",
    "enum",
    "list_type",
    "string_type",
    "model_type",
    "value_error",
    "canonical_chapter_plan_order",
}

_REPORT_SCHEMA_LOCATION_FIELDS = _OUTLINE_SCHEMA_LOCATION_FIELDS | {
    "lead",
    "paragraphs",
    "teaching_examples",
    "misconception_corrections",
    "project_implications",
    "claim_anchors",
    "limitations",
    "follow_up_questions",
    "sentence_bindings",
    "sentence_annotations",
    "anchors",
    "anchor",
    "text",
    "location",
    "kind",
    "field",
    "paragraph_anchor",
    "item_index",
    "sentence_index",
    "sentence_content_hash",
    "section_draft_fingerprint",
    "claim_id",
    "evidence_ids",
    "label",
    "relationship",
    "requires_user_review",
    "review_kind",
    "review_stage",
    "draft_fingerprint",
    "reviewed_sentence_hashes",
    "issues",
    "binding_assessments",
    "resolved_issue_fingerprints",
    "warnings",
    "issue_code",
    "severity",
    "revision_instruction",
    "message",
    "issue_fingerprint",
    "sentence_hash",
    "status",
    "rationale",
    "summary",
    "edited_section_drafts",
    "change_summary",
}

_REPORT_SCHEMA_ERROR_TYPES = _OUTLINE_SCHEMA_ERROR_TYPES | {
    "too_short",
    "bool_type",
    "int_type",
    "greater_than_equal",
    "string_too_short",
    "string_too_long",
    "string_pattern_mismatch",
}


def classify_live_failure(exc: Exception) -> str:
    """Collapse a live failure to an allowlisted, non-sensitive diagnostic code."""

    name = type(exc).__name__
    message = str(exc).casefold()
    failure_kind = getattr(exc, "kind", None) or getattr(
        exc, "model_failure_kind", None
    )
    failure_kind_value = getattr(failure_kind, "value", failure_kind)
    if isinstance(failure_kind_value, str):
        failure_code = _MODEL_FAILURE_CODES.get(failure_kind_value)
        if failure_code is not None:
            return failure_code
    narrative_binding_code = _NARRATIVE_BINDING_FAILURE_CODES.get(message)
    if narrative_binding_code is not None:
        return narrative_binding_code
    if name == "ModelConfigError":
        return "MODEL_CONFIG"
    if name == "ModelCallError":
        return "MODEL_CALL"
    if "modelgateway" in message or "model gateway" in message or "model call" in message:
        return "MODEL_CALL"
    if "duplicate json" in message:
        return "JSON_DUPLICATE_KEYS"
    if "deterministic validation is blocked" in message:
        return "DETERMINISTIC_QUALITY_GATE"
    if "syntax" in message or "valid json" in message or "json repair" in message:
        return "JSON_SYNTAX"
    if "schema" in message or "validation" in message:
        return "SCHEMA_VALIDATION"
    if "outline" in message and "final" in message:
        return "OUTLINE_FINALIZATION"
    if name in {
        "ReaderReportStageError",
        "ReaderReportPipelineError",
        "_LiveLogicalCallBudgetExceeded",
    }:
        return "STAGE_CONTRACT"
    return "UNKNOWN_SAFE"


def _write_text(path: Path, content: str) -> None:
    temporary = path.with_suffix(f"{path.suffix}.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _write_json(path: Path, value: Mapping[str, object]) -> None:
    _write_text(
        path,
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
    )


def _require_exact_keys(value: Mapping[str, object], expected: set[str], name: str) -> None:
    actual = set(value)
    if actual != expected:
        raise ValueError(f"unsupported {name} fields")


def _validated_call_summary(value: Mapping[str, object]) -> dict[str, object]:
    _require_exact_keys(
        value,
        {
            "route_profile_call_counts",
            "total_calls",
            "http_max_retries",
            "counts_are_logical_calls",
            "logical_call_budget",
            "phase_call_deltas",
            "phase_route_deltas",
        },
        "call summary",
    )
    records = value["route_profile_call_counts"]
    total_calls = value["total_calls"]
    retries = value["http_max_retries"]
    logical = value["counts_are_logical_calls"]
    budget = value["logical_call_budget"]
    phase_calls = value["phase_call_deltas"]
    phase_routes = value["phase_route_deltas"]
    if (
        not isinstance(records, list)
        or not isinstance(total_calls, int)
        or total_calls < 0
        or not isinstance(retries, int)
        or retries < 0
        or not isinstance(logical, bool)
        or not isinstance(budget, int)
        or budget < 1
        or not isinstance(phase_calls, Mapping)
        or not isinstance(phase_routes, Mapping)
    ):
        raise ValueError("unsupported call summary values")
    sanitized_records: list[dict[str, object]] = []
    for record in records:
        if not isinstance(record, Mapping):
            raise ValueError("unsupported call-count record")
        _require_exact_keys(
            record,
            {"route", "profile_id", "call_count"},
            "call-count record",
        )
        route = record["route"]
        profile_id = record["profile_id"]
        call_count = record["call_count"]
        if (
            not isinstance(route, str)
            or not isinstance(profile_id, str)
            or not isinstance(call_count, int)
            or call_count < 0
        ):
            raise ValueError("unsupported call-count record values")
        sanitized_records.append(
            {"route": route, "profile_id": profile_id, "call_count": call_count}
        )
    if sum(record["call_count"] for record in sanitized_records) != total_calls:
        raise ValueError("call-count total does not match records")
    sanitized_phase_calls = _validated_delta_map(phase_calls, "phase call delta")
    sanitized_phase_routes = _validated_nested_delta_map(
        phase_routes, "phase route delta"
    )
    if sum(sanitized_phase_calls.values()) != total_calls:
        raise ValueError("phase call deltas do not match total")
    return {
        "route_profile_call_counts": sanitized_records,
        "total_calls": total_calls,
        "http_max_retries": retries,
        "counts_are_logical_calls": logical,
        "logical_call_budget": budget,
        "phase_call_deltas": sanitized_phase_calls,
        "phase_route_deltas": sanitized_phase_routes,
    }


def _validated_delta_map(
    value: Mapping[str, object],
    name: str,
) -> dict[str, int]:
    result: dict[str, int] = {}
    for key, count in value.items():
        if not isinstance(key, str) or not isinstance(count, int) or count < 0:
            raise ValueError(f"unsupported {name} values")
        result[key] = count
    return result


def _validated_nested_delta_map(
    value: Mapping[str, object],
    name: str,
) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for key, nested in value.items():
        if not isinstance(key, str) or not isinstance(nested, Mapping):
            raise ValueError(f"unsupported {name} values")
        result[key] = _validated_delta_map(nested, name)
    return result


def _validated_outline_finalization_attempts(
    value: object,
) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise ValueError("unsupported outline finalization attempts")
    attempts: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, Mapping):
            raise ValueError("unsupported outline finalization attempt")
        _require_exact_keys(
            item,
            {"attempt", "blocking_issue_codes"},
            "outline finalization attempt",
        )
        attempt = item["attempt"]
        codes = item["blocking_issue_codes"]
        if (
            not isinstance(attempt, int)
            or attempt < 1
            or not isinstance(codes, list)
            or not all(code in _OUTLINE_FINALIZATION_CODES for code in codes)
            or codes != sorted(set(codes))
        ):
            raise ValueError("unsupported outline finalization attempt values")
        attempts.append({"attempt": attempt, "blocking_issue_codes": codes})
    if [item["attempt"] for item in attempts] != sorted(
        item["attempt"] for item in attempts
    ):
        raise ValueError("outline finalization attempts must be sorted")
    return attempts


def _validated_schema_validation_errors(
    value: object,
) -> list[dict[str, object]]:
    if not isinstance(value, list) or not value or len(value) > 64:
        raise ValueError("unsupported schema validation errors")
    result: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, Mapping):
            raise ValueError("unsupported schema validation error")
        _require_exact_keys(
            item,
            {"location", "type"},
            "schema validation error",
        )
        location = item["location"]
        error_type = item["type"]
        if (
            not isinstance(location, list)
            or len(location) > 8
            or not isinstance(error_type, str)
            or error_type not in _REPORT_SCHEMA_ERROR_TYPES
        ):
            raise ValueError("unsupported schema validation error values")
        safe_location: list[str | int] = []
        for segment in location:
            if (
                isinstance(segment, int)
                and not isinstance(segment, bool)
                and 0 <= segment <= 255
            ):
                safe_location.append(segment)
            elif (
                isinstance(segment, str)
                and segment in _REPORT_SCHEMA_LOCATION_FIELDS
            ):
                safe_location.append(segment)
            else:
                raise ValueError("unsupported schema validation error location")
        result.append({"location": safe_location, "type": error_type})
    return result


def _validated_snapshot_summary(value: Mapping[str, object]) -> dict[str, object]:
    if "error" in value:
        allowed_fields = {"error"}
        if "outline_finalization_attempts" in value:
            allowed_fields.add("outline_finalization_attempts")
        if "schema_validation_errors" in value:
            allowed_fields.add("schema_validation_errors")
        _require_exact_keys(
            value,
            allowed_fields,
            "error summary",
        )
        error = value["error"]
        if not isinstance(error, Mapping):
            raise ValueError("unsupported error summary")
        _require_exact_keys(error, {"code", "stage"}, "error summary")
        if error["code"] not in _FAILURE_CODES:
            raise ValueError("unsupported error summary code")
        if not all(isinstance(error[item], str) and error[item] for item in error):
            raise ValueError("unsupported error summary values")
        result: dict[str, object] = {
            "error": {"code": error["code"], "stage": error["stage"]}
        }
        if "outline_finalization_attempts" in value:
            result["outline_finalization_attempts"] = (
                _validated_outline_finalization_attempts(
                    value["outline_finalization_attempts"]
                )
            )
        if "schema_validation_errors" in value:
            if error["code"] != "SCHEMA_VALIDATION":
                raise ValueError(
                    "schema validation errors require a schema failure"
                )
            result["schema_validation_errors"] = (
                _validated_schema_validation_errors(
                    value["schema_validation_errors"]
                )
            )
        return result

    _require_exact_keys(
        value,
        {"snapshot_versions", "quality", "phase_stage_deltas"},
        "snapshot summary",
    )
    versions = value["snapshot_versions"]
    quality = value["quality"]
    stage_deltas = value["phase_stage_deltas"]
    if (
        not isinstance(versions, list)
        or not all(isinstance(version, int) and version >= 1 for version in versions)
        or not isinstance(quality, Mapping)
        or not isinstance(stage_deltas, Mapping)
    ):
        raise ValueError("unsupported snapshot summary values")
    _require_exact_keys(
        quality,
        {"evaluator_version", "deterministic_gate_passed"},
        "quality summary",
    )
    if (
        not isinstance(quality["evaluator_version"], str)
        or not isinstance(quality["deterministic_gate_passed"], bool)
    ):
        raise ValueError("unsupported quality summary values")
    return {
        "snapshot_versions": versions,
        "quality": {
            "evaluator_version": quality["evaluator_version"],
            "deterministic_gate_passed": quality["deterministic_gate_passed"],
        },
        "phase_stage_deltas": _validated_nested_delta_map(
            stage_deltas, "phase stage delta"
        ),
    }


def _sanitize_task_flow_text(value: str) -> str:
    text = value.replace("\x00", "")
    text = _AUTHORIZATION_BEARER.sub("authorization: <redacted>", text)
    text = _CREDENTIAL_ASSIGNMENT.sub(
        lambda match: f"{match.group(1)}=<redacted>",
        text,
    )
    text = _TOKEN_LITERAL.sub("<redacted>", text)
    for env_name in _SECRET_ENV_NAMES:
        secret = os.getenv(env_name, "").strip()
        if len(secret) >= 8:
            text = text.replace(secret, "<redacted>")
    text = _WINDOWS_ABSOLUTE_PATH.sub("<absolute-path>", text)
    return _POSIX_ABSOLUTE_PATH.sub("<absolute-path>", text)


def _validated_task_flow_summary(
    value: Mapping[str, object],
) -> dict[str, object]:
    expected = {
        "schema_version",
        "task_status",
        "research_direction",
        "selected_repository_count",
        "github_search_calls",
        "github_query_count",
        "github_result_count",
        "repository_ingest_calls",
        "ingested_file_count",
        "ingested_code_repository_count",
        "ingested_content_bytes",
        "completed_nodes",
        "evidence_count",
        "artifact_count",
        "model_logical_call_count",
        "model_provider_call_counts",
        "report_route_call_counts",
        "editor_changed_section_count",
        "editor_changed_section_keys",
        "post_edit_grounding_completed",
        "evidence_index_item_count",
        "evidence_index_version_pinned",
        "quality_evaluator",
        "deterministic_gate_passed",
        "report_version",
        "reader_ready",
        "output_language",
    }
    _require_exact_keys(value, expected, "task-flow summary")

    exact_strings = {
        "task_status": "REPORT_DRAFT",
        "research_direction": "builtin_rag_framework_comparison",
        "quality_evaluator": "deterministic-v1",
        "output_language": "zh",
    }
    for field, expected_value in exact_strings.items():
        if value[field] != expected_value:
            raise ValueError("unsupported task-flow summary values")

    integer_fields = expected - {
        *exact_strings,
        "completed_nodes",
        "model_provider_call_counts",
        "report_route_call_counts",
        "editor_changed_section_keys",
        "post_edit_grounding_completed",
        "evidence_index_version_pinned",
        "deterministic_gate_passed",
        "reader_ready",
    }
    for field in integer_fields:
        item = value[field]
        if isinstance(item, bool) or not isinstance(item, int) or item < 0:
            raise ValueError("unsupported task-flow summary values")
    if value["schema_version"] != 1 or value["report_version"] < 1:
        raise ValueError("unsupported task-flow summary values")

    for field in (
        "post_edit_grounding_completed",
        "evidence_index_version_pinned",
        "deterministic_gate_passed",
        "reader_ready",
    ):
        if not isinstance(value[field], bool):
            raise ValueError("unsupported task-flow summary values")

    nodes = value["completed_nodes"]
    changed = value["editor_changed_section_keys"]
    providers = value["model_provider_call_counts"]
    routes = value["report_route_call_counts"]
    if (
        not isinstance(nodes, list)
        or nodes != sorted(_TASK_FLOW_NODES)
        or not isinstance(changed, list)
        or changed != sorted(set(changed))
        or not set(changed) <= _TASK_FLOW_SECTIONS
        or value["editor_changed_section_count"] != len(changed)
        or not changed
        or not isinstance(providers, Mapping)
        or set(providers) != {"deepseek"}
        or not isinstance(routes, Mapping)
        or set(routes) != _TASK_FLOW_REPORT_ROUTES
    ):
        raise ValueError("unsupported task-flow summary values")
    safe_providers = _validated_delta_map(
        providers, "task-flow provider count"
    )
    safe_routes = _validated_delta_map(routes, "task-flow report route count")
    if (
        sum(safe_providers.values()) != value["model_logical_call_count"]
        or any(count < 1 for count in safe_routes.values())
    ):
        raise ValueError("unsupported task-flow summary values")

    result = dict(value)
    result["completed_nodes"] = list(nodes)
    result["editor_changed_section_keys"] = list(changed)
    result["model_provider_call_counts"] = safe_providers
    result["report_route_call_counts"] = safe_routes
    return result


def write_live_acceptance_artifacts(
    output_dir: Path,
    *,
    call_summary: Mapping[str, object],
    snapshot_summary: Mapping[str, object],
    report_before: str,
    report_after: str,
    acceptance_note: str,
) -> dict[str, Path]:
    """Write only designated local acceptance files; callers supply no raw I/O."""

    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {key: output_dir / filename for key, filename in _FILENAMES.items()}
    _write_json(paths["call_summary"], _validated_call_summary(call_summary))
    _write_json(paths["snapshot_summary"], _validated_snapshot_summary(snapshot_summary))
    _write_text(paths["report_before"], report_before)
    _write_text(paths["report_after"], report_after)
    _write_text(paths["acceptance_note"], acceptance_note.rstrip() + "\n")
    return paths


def write_task_flow_acceptance_artifacts(
    output_dir: Path,
    *,
    summary: Mapping[str, object],
    pre_edit_report: str,
    final_report: str,
    acceptance_note: str,
) -> dict[str, Path]:
    """Write a strictly allowlisted, redacted MO full-flow acceptance record."""

    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        key: output_dir / filename
        for key, filename in _TASK_FLOW_FILENAMES.items()
    }
    _write_json(paths["summary"], _validated_task_flow_summary(summary))
    _write_text(paths["pre_edit"], _sanitize_task_flow_text(pre_edit_report))
    _write_text(paths["final_report"], _sanitize_task_flow_text(final_report))
    _write_text(
        paths["acceptance_note"],
        _sanitize_task_flow_text(acceptance_note).rstrip() + "\n",
    )
    return paths
