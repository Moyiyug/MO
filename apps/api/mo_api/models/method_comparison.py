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


class ComparisonCell(BaseModel):
    column: ColumnKey
    value: str = Field(default="", max_length=200)
    status: CellStatus
    source: CellSource
    evidence_ids: list[str] = Field(default_factory=list)
    conditions: MeasurementConditions | None = None
    note: str | None = Field(default=None, max_length=200)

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
