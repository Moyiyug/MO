"""Structured method-comparison table (P1-21). Pure models + server rules."""

from __future__ import annotations

import hashlib
import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ColumnKey = Literal[
    "core_idea",
    "metric_accuracy",
    "metric_speed",
    "metric_memory",
    "data_requirements",
    "code_availability",
    "maintenance_activity",
    "reproducibility",
]
COLUMN_ORDER: tuple[ColumnKey, ...] = (
    "core_idea",
    "metric_accuracy",
    "metric_speed",
    "metric_memory",
    "data_requirements",
    "code_availability",
    "maintenance_activity",
    "reproducibility",
)
METRIC_COLUMNS: frozenset[str] = frozenset({"metric_accuracy", "metric_speed", "metric_memory"})
SERVER_COLUMNS: frozenset[str] = frozenset({"code_availability", "maintenance_activity", "reproducibility"})
HARDWARE_SENSITIVE: frozenset[str] = frozenset({"metric_speed", "metric_memory"})
CellStatus = Literal["filled", "not_reported", "gap"]
MeasuredBy = Literal["original_authors", "third_party", "mo_static_analysis", "unknown"]
CellSource = Literal["model", "server"]


class MeasurementConditions(BaseModel):
    metric: str | None = None
    unit: str | None = None
    dataset: str | None = None
    hardware: str | None = None
    measured_by: MeasuredBy = "unknown"
    setting: str | None = None
    model: str | None = None  # model / variant the value was measured on, e.g. YOLOv5x


class ComparisonCell(BaseModel):
    column: ColumnKey
    value: str = Field(default="", max_length=200)
    status: CellStatus
    source: CellSource
    evidence_ids: list[str] = Field(default_factory=list)
    conditions: MeasurementConditions | None = None
    note: str | None = Field(default=None, max_length=200)
    # True when the value comes from a paper (a properly attributed own paper), not from the repo.
    paper_scoped: bool = False
    paper_title: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _filled_needs_evidence(self) -> "ComparisonCell":
        if self.status == "filled" and not self.value.strip():
            raise ValueError("filled cell needs a value")
        if self.status == "filled" and self.source == "model" and not self.evidence_ids:
            raise ValueError("model-filled cell needs evidence")
        if self.status == "filled" and self.column in METRIC_COLUMNS and self.conditions is None:
            raise ValueError("metric cell needs measurement conditions")
        return self


class ComparisonRow(BaseModel):
    method_id: str
    name: str
    repo_url: str | None = None
    cells: list[ComparisonCell]

    def cell(self, column: str) -> ComparisonCell | None:
        return next((c for c in self.cells if c.column == column), None)


class ComparabilityNote(BaseModel):
    column: ColumnKey
    groups: list[list[str]]  # method_ids measured under identical conditions
    comparable: bool
    reason: str


class ScenarioRecommendation(BaseModel):
    scenario: str = Field(min_length=1, max_length=160)
    method_ids: list[str] = Field(min_length=1)
    basis_columns: list[ColumnKey] = Field(min_length=1)
    rationale: str = Field(min_length=1, max_length=300)
    evidence_ids: list[str] = Field(min_length=1)
    caveat: str | None = Field(default=None, max_length=200)


class ConflictExplanation(BaseModel):
    topic: str = Field(min_length=1, max_length=160)
    method_ids: list[str] = Field(default_factory=list)
    left_evidence_ids: list[str] = Field(min_length=1)
    right_evidence_ids: list[str] = Field(min_length=1)
    condition_difference: str = Field(min_length=1, max_length=300)


class MethodComparisonTable(BaseModel):
    schema_version: Literal["method-comparison-v1"] = "method-comparison-v1"
    columns: list[ColumnKey] = Field(default_factory=lambda: list(COLUMN_ORDER))
    rows: list[ComparisonRow] = Field(default_factory=list)
    comparability: list[ComparabilityNote] = Field(default_factory=list)
    scenarios: list[ScenarioRecommendation] = Field(default_factory=list)
    conflicts: list[ConflictExplanation] = Field(default_factory=list)


# ---- 提交 1b 从这里开始 ----
def _norm(value: str | None) -> str:
    return re.sub(r"[\s_\-]+", " ", (value or "").strip().lower())


def condition_key(column: str, cond: MeasurementConditions) -> tuple[str, ...] | None:
    """None = cannot be compared with anything (missing conditions or unknown measurer)."""
    if cond.measured_by == "unknown" or not cond.metric or not cond.unit or not cond.dataset:
        return None
    key = (_norm(cond.metric), _norm(cond.unit), _norm(cond.dataset), _norm(cond.setting))
    if column in HARDWARE_SENSITIVE:
        if not cond.hardware:
            return None
        key = (*key, _norm(cond.hardware))
    return key


def comparability(table: MethodComparisonTable) -> list[ComparabilityNote]:
    notes: list[ComparabilityNote] = []
    for column in table.columns:
        if column not in METRIC_COLUMNS:
            continue
        groups: dict[tuple[str, ...], list[str]] = {}
        singles: list[str] = []
        filled = 0
        for row in table.rows:
            cell = row.cell(column)
            if cell is None or cell.status != "filled" or cell.conditions is None:
                continue
            filled += 1
            key = condition_key(column, cell.conditions)
            if key is None:
                singles.append(row.method_id)
            else:
                groups.setdefault(key, []).append(row.method_id)
        if filled < 2:
            continue
        multi = [ids for ids in groups.values() if len(ids) >= 2]
        all_groups = [*groups.values(), *([m] for m in singles)]
        comparable = len(groups) == 1 and not singles
        if comparable:
            reason = "same metric, unit, dataset, setting" + (
                " and hardware" if column in HARDWARE_SENSITIVE else ""
            )
        elif multi:
            reason = "only methods inside the same group are directly comparable"
        else:
            reason = "no two methods share metric, unit, dataset, setting, hardware and a known measurer"
        notes.append(ComparabilityNote(column=column, groups=all_groups, comparable=comparable, reason=reason))
    return notes


def comparable_pair(table: MethodComparisonTable, column: str, left: str, right: str) -> bool:
    for note in table.comparability:
        if note.column == column:
            return any(left in g and right in g for g in note.groups)
    return False


def reproduction_difficulty(overall_score: float | None) -> str:
    """MO static score -> reader label (D-M8, pending owner confirmation)."""
    if overall_score is None:
        return "未评估"
    if overall_score >= 0.7:
        return "较易"
    if overall_score >= 0.4:
        return "中等"
    return "较难"


def cell_claim_key(row: ComparisonRow, cell: ComparisonCell) -> str:
    digest = hashlib.sha1(f"{row.method_id}|{cell.column}|{cell.value}".encode()).hexdigest()[:16]
    return f"method_comparison:cell:{digest}"
