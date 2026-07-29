from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import pytest
from pydantic import BaseModel, Field, model_validator

from mo_api.models.enums import ClaimLabel, SourceType
from mo_api.models.report_v3 import QualityDimension, ReportConclusionStatus
from mo_api.services.artifact_validation import ValidationIssue
from mo_api.services.research_quality import QualityGateBlocked, ReportQualityGate

from .test_artifact_validation import _artifacts, _context


FIXTURE_ROOT = Path(__file__).parents[1] / "fixtures" / "research_quality"
CASE_PATHS = sorted(FIXTURE_ROOT.glob("reader-ready-*.json"))


class FixtureEvidence(BaseModel):
    id: str
    source_type: SourceType


class FixtureClaim(BaseModel):
    id: str
    label: ClaimLabel
    evidence_ids: list[str]


class FixtureRelationship(BaseModel):
    claim_id: str
    evidence_ids: list[str]
    relationship: Literal["support", "contradiction", "gap"]


class ReaderReadyRegressionCase(BaseModel):
    case_id: str
    scenario: str
    output_language: Literal["zh", "en"]
    narrative_language: Literal["zh", "en"]
    conclusion_status: ReportConclusionStatus
    evidence: list[FixtureEvidence]
    claims: list[FixtureClaim]
    relationships: list[FixtureRelationship]
    mutations: list[
        Literal[
            "reproduction_without_run_log",
            "no_feasible_baseline",
            "model_fact",
        ]
    ] = Field(default_factory=list)
    validation_issues: list[ValidationIssue] = Field(default_factory=list)
    expected_blocking_issue_codes: list[str] = Field(default_factory=list)
    expected_non_blocking_issue_codes: list[str] = Field(default_factory=list)
    expected_dimension_issue_codes: dict[QualityDimension, list[str]] = Field(
        default_factory=dict
    )
    confirmable: bool

    @model_validator(mode="after")
    def _relationships_resolve(self) -> "ReaderReadyRegressionCase":
        claim_ids = {claim.id for claim in self.claims}
        evidence_ids = {item.id for item in self.evidence}
        for relationship in self.relationships:
            if relationship.claim_id not in claim_ids:
                raise ValueError("relationship claim_id must resolve")
            if not set(relationship.evidence_ids) <= evidence_ids:
                raise ValueError("relationship evidence_ids must resolve")
        return self


def _load_case(path: Path) -> ReaderReadyRegressionCase:
    return ReaderReadyRegressionCase.model_validate(
        json.loads(path.read_text(encoding="utf-8"))
    )


def test_reader_ready_regression_matrix_names_all_twelve_scenarios() -> None:
    cases = [_load_case(path) for path in CASE_PATHS]

    assert len(cases) == 12
    assert {case.scenario for case in cases} == {
        "sufficient_multi_source_evidence",
        "static_repository_analysis_only",
        "conflicting_sources",
        "research_question_repository_mismatch",
        "missing_paper_version",
        "reproduction_claim_without_run_log",
        "no_feasible_baseline",
        "unsupported_model_generated_fact",
        "repetitive_artifact_dump_prose",
        "chinese_task_with_english_drift",
        "shallow_teaching_explanation",
        "strong_article_with_honest_insufficient",
    }


@pytest.mark.parametrize("case_path", CASE_PATHS, ids=lambda path: path.stem)
def test_reader_ready_regression_case_uses_schema_relations_and_stable_codes(
    case_path: Path,
) -> None:
    case = _load_case(case_path)
    artifacts = _artifacts()
    evidence_items = _context().evidence_items

    if "reproduction_without_run_log" in case.mutations:
        source_claim = artifacts[next(iter(artifacts))].claims
        source_claim.append(
            artifacts[next(key for key, value in artifacts.items() if value.claims)]
            .claims[0]
            .model_copy(
                update={
                    "id": "fixture-reproduction",
                    "claim": "The selected method is reproducible",
                    "label": ClaimLabel.FACT,
                    "evidence_ids": ["e1"],
                }
            )
        )
    if "no_feasible_baseline" in case.mutations:
        experiment = next(
            artifact
            for artifact in artifacts.values()
            if artifact.artifact_type.value == "experiment_plan"
        )
        experiment.payload.baselines = []
    if "model_fact" in case.mutations:
        model_evidence = evidence_items[0].model_copy(
            update={
                "id": "fixture-model-inference",
                "source_type": SourceType.MODEL_INFERENCE,
            }
        )
        evidence_items.append(model_evidence)
        evidence_map = next(
            artifact
            for artifact in artifacts.values()
            if artifact.artifact_type.value == "evidence_map"
        )
        evidence_map.claims.append(
            evidence_map.claims[0].model_copy(
                update={
                    "id": "fixture-model-fact",
                    "claim": "The model output establishes this as fact",
                    "label": ClaimLabel.FACT,
                    "evidence_ids": [model_evidence.id],
                }
            )
        )

    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id=f"snapshot-{case.case_id}",
        artifacts=artifacts,
        evidence_items=evidence_items,
        output_language=case.output_language,
        reader_validation_issues=case.validation_issues,
    )

    assert set(result.blocking_issue_codes) == set(
        case.expected_blocking_issue_codes
    )
    assert {
        issue.code for issue in result.non_blocking_issues
    } == set(case.expected_non_blocking_issue_codes)
    for dimension, expected_codes in case.expected_dimension_issue_codes.items():
        assert set(
            next(
                item for item in result.dimensions if item.dimension == dimension
            ).issue_codes
        ) == set(expected_codes)

    if case.confirmable:
        ReportQualityGate.ensure_confirmable(result)
    else:
        with pytest.raises(QualityGateBlocked):
            ReportQualityGate.ensure_confirmable(result)

    if case.conclusion_status is ReportConclusionStatus.INSUFFICIENT:
        assert any(
            relation.relationship == "gap"
            and not relation.evidence_ids
            and next(
                claim
                for claim in case.claims
                if claim.id == relation.claim_id
            ).label is ClaimLabel.PENDING
            for relation in case.relationships
        )
