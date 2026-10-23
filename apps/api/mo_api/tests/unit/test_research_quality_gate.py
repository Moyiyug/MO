from __future__ import annotations

import pytest

from mo_api.models.report_v3 import QualityDimension
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.artifact_validation import ValidationIssue
from mo_api.services.research_quality import QualityGateBlocked, ReportQualityGate

from .test_artifact_validation import _artifacts, _context


def test_quality_returns_exactly_six_deterministic_dimensions():
    gate = ReportQualityGate("deterministic-v1")
    first = gate.evaluate(task_id="t1", snapshot_id="s1", artifacts=_artifacts(), evidence_items=_context().evidence_items)
    second = gate.evaluate(task_id="t1", snapshot_id="s1", artifacts=_artifacts(), evidence_items=_context().evidence_items)
    assert {item.dimension for item in first.dimensions} == set(QualityDimension)
    assert first.dimensions == second.dimensions
    assert first.evaluator_version == "deterministic-v1"


def test_quality_gate_localizes_synthesized_reasons_for_chinese_reports():
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=_artifacts(),
        evidence_items=_context().evidence_items,
        output_language="zh",
    )

    reasons = [reason for dimension in result.dimensions for reason in dimension.reasons]
    assert "3/4 项问题界定字段已填写" in reasons
    assert any("论断/证据关联" in reason for reason in reasons)
    assert any("来源类型" in reason for reason in reasons)
    assert any("证据质量" in reason and "溯源覆盖" in reason for reason in reasons)
    assert not any("framing fields" in reason for reason in reasons)


def test_total_score_cannot_hide_falsification_blocker():
    artifacts = _artifacts()
    artifacts[ArtifactType.EXPERIMENT_PLAN].payload.falsification_criteria = []
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1", snapshot_id="s1", artifacts=artifacts, evidence_items=_context().evidence_items,
    )
    assert result.aggregate_score > 0
    assert result.is_blocked
    assert "FALSIFICATION_CRITERIA_REQUIRED" in result.blocking_issue_codes
    with pytest.raises(QualityGateBlocked):
        ReportQualityGate.ensure_confirmable(result)


def test_dimension_scores_are_bounded_and_reasons_are_explainable():
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1", snapshot_id="s1", artifacts=_artifacts(), evidence_items=_context().evidence_items,
    )
    assert all(0 <= item.score <= 100 for item in result.dimensions)
    assert all(item.reasons for item in result.dimensions)
    assert result.score_for(QualityDimension.QUESTION_COVERAGE) > 0


def test_model_enhancement_fallback_is_a_non_blocking_quality_issue():
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].provenance.warnings.append(
        "model enhancement failed: request unsuccessful"
    )

    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=artifacts,
        evidence_items=_context().evidence_items,
    )

    assert not result.is_blocked
    assert "MODEL_ENHANCEMENT_FAILED" in {
        issue.code for issue in result.non_blocking_issues
    }


def test_unknown_claim_link_blocks_and_reduces_claim_support_score():
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    evidence_map.claim_evidence_links[0].claim_id = "missing-claim"

    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=artifacts,
        evidence_items=_context().evidence_items,
    )

    assert "CLAIM_REFERENCE_MISSING" in result.blocking_issue_codes
    dimension = next(
        item
        for item in result.dimensions
        if item.dimension is QualityDimension.CLAIM_EVIDENCE_SUPPORT
    )
    assert "CLAIM_REFERENCE_MISSING" in dimension.issue_codes
    assert dimension.score < 100


def test_reader_validation_issues_are_consumed_without_adding_a_quality_dimension():
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=_artifacts(),
        evidence_items=_context().evidence_items,
        reader_validation_issues=[
            ValidationIssue(
                code="NARRATIVE_SECTION_MISSING",
                message="A reader-report section is missing.",
            )
        ],
    )

    assert result.blocking_issue_codes == ["NARRATIVE_SECTION_MISSING"]
    assert len(result.dimensions) == 6
    assert {item.dimension for item in result.dimensions} == set(QualityDimension)


def test_pedagogy_regeneration_target_survives_quality_gate_round_trip():
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=_artifacts(),
        evidence_items=_context().evidence_items,
        reader_validation_issues=[
            ValidationIssue(
                code="CORE_TERM_UNEXPLAINED",
                message="Define the term.",
                blocking=False,
                section_key="problem_framing",
                regeneration_target="problem_framing",
            )
        ],
    )

    issue = next(
        item
        for item in result.non_blocking_issues
        if item.code == "CORE_TERM_UNEXPLAINED"
    )
    assert getattr(issue, "section_key", None) == "problem_framing"
    assert getattr(issue, "regeneration_target", None) == "problem_framing"
    assert len(result.dimensions) == 6


def test_claim_support_score_counts_distinct_field_and_section_failures():
    one_issue = ValidationIssue(
        code="NARRATIVE_CLAIM_ANCHOR_INVALID",
        message="Invalid anchor.",
        claim_id="source-e1",
        field="conclusion.title.sentence.0",
        section_key="conclusion",
    )
    second_location = one_issue.model_copy(
        update={
            "field": "method_comparison.lead.sentence.0",
            "section_key": "method_comparison",
        }
    )
    gate = ReportQualityGate("deterministic-v1")
    once = gate.evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=_artifacts(),
        evidence_items=_context().evidence_items,
        reader_validation_issues=[one_issue],
    )
    twice = gate.evaluate(
        task_id="t1",
        snapshot_id="s1",
        artifacts=_artifacts(),
        evidence_items=_context().evidence_items,
        reader_validation_issues=[one_issue, second_location],
    )

    assert twice.score_for(
        QualityDimension.CLAIM_EVIDENCE_SUPPORT
    ) < once.score_for(QualityDimension.CLAIM_EVIDENCE_SUPPORT)


def test_paper_only_cross_source_accepts_paper_diversity():
    """paper_only evidence is a single SourceType.PAPER; diversity + relationships clear the soft issue."""
    from datetime import datetime, timezone

    from mo_api.models.enums import SourceType
    from mo_api.models.evidence import EvidenceItem

    papers = [
        EvidenceItem(
            id=f"e{i}",
            task_id="t1",
            source_type=SourceType.PAPER,
            source_uri=f"arxiv:{i}",
            quote_or_summary=f"paper {i}",
            created_at=datetime.now(timezone.utc),
            paper_scoped=True,
            paper_title=f"Paper {i}",
        )
        for i in range(3)
    ]
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1", snapshot_id="s1", artifacts=_artifacts(), evidence_items=papers,
    )
    dim = next(d for d in result.dimensions if d.dimension is QualityDimension.CROSS_SOURCE_SYNTHESIS)
    assert "CROSS_SOURCE_SYNTHESIS_LIMITED" not in dim.issue_codes
    assert dim.score >= 50


def test_paper_only_cross_source_limited_with_single_paper():
    from datetime import datetime, timezone

    from mo_api.models.enums import SourceType
    from mo_api.models.evidence import EvidenceItem

    papers = [
        EvidenceItem(
            id="e0", task_id="t1", source_type=SourceType.PAPER, source_uri="arxiv:0",
            quote_or_summary="only one", created_at=datetime.now(timezone.utc),
        )
    ]
    # Strip landscape relationships so paper_only path cannot clear via relationships alone.
    artifacts = _artifacts()
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.relationships.clear()
    result = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1", snapshot_id="s1", artifacts=artifacts, evidence_items=papers,
    )
    dim = next(d for d in result.dimensions if d.dimension is QualityDimension.CROSS_SOURCE_SYNTHESIS)
    assert "CROSS_SOURCE_SYNTHESIS_LIMITED" in dim.issue_codes
