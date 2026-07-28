"""Bounded local output for explicitly enabled live-model acceptance tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Mapping


_FILENAMES = {
    "call_summary": "call-summary.json",
    "snapshot_summary": "snapshot-quality-summary.json",
    "report_before": "report-before.md",
    "report_after": "report-after.md",
    "acceptance_note": "acceptance-note.txt",
}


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
        {"route_profile_call_counts", "total_calls"},
        "call summary",
    )
    records = value["route_profile_call_counts"]
    total_calls = value["total_calls"]
    if not isinstance(records, list) or not isinstance(total_calls, int) or total_calls < 0:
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
    return {"route_profile_call_counts": sanitized_records, "total_calls": total_calls}


def _validated_snapshot_summary(value: Mapping[str, object]) -> dict[str, object]:
    if set(value) == {"error"}:
        error = value["error"]
        if not isinstance(error, Mapping):
            raise ValueError("unsupported error summary")
        _require_exact_keys(error, {"class", "stage"}, "error summary")
        if not all(isinstance(error[item], str) and error[item] for item in error):
            raise ValueError("unsupported error summary values")
        return {"error": {"class": error["class"], "stage": error["stage"]}}

    _require_exact_keys(value, {"snapshot_versions", "quality"}, "snapshot summary")
    versions = value["snapshot_versions"]
    quality = value["quality"]
    if (
        not isinstance(versions, list)
        or not all(isinstance(version, int) and version >= 1 for version in versions)
        or not isinstance(quality, Mapping)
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
    }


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
