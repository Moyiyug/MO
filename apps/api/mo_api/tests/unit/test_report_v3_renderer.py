from __future__ import annotations

from mo_api.models.enums import ClaimLabel
from mo_api.models.evidence import ReportClaim
from mo_api.models.report_v3 import ReportSnapshot
from mo_api.models.research_artifact import (
    ArtifactType,
    Contradiction,
    CoverageGap,
    EvidenceSide,
)
from mo_api.services.report_v3_compatibility import ReportV3CompatibilityMapper
from mo_api.services.report_v3_renderer import (
    SECTION_ARTIFACT_OWNER,
    ReportNarrativeRenderer,
)
from mo_api.services.research_quality import ReportQualityGate

from .test_artifact_validation import _artifacts, _context


def _rendered():
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        ReportClaim(id="c1", claim="A documented setup exists", label=ClaimLabel.FACT, evidence_ids=["e1"])
    ]
    return artifacts, ReportNarrativeRenderer().render(
        task_id="t1", template="method_selection", artifacts=artifacts, output_language="en"
    )


def test_renderer_does_not_mutate_artifacts():
    artifacts = _artifacts()
    before = {kind: item.model_dump(mode="json") for kind, item in artifacts.items()}
    rendered = ReportNarrativeRenderer().render(
        task_id="t1", template="method_selection", artifacts=artifacts, output_language="zh"
    )
    assert len(rendered.sections) == 8
    assert before == {kind: item.model_dump(mode="json") for kind, item in artifacts.items()}


def test_renderer_uses_canonical_order_owners_and_artifact_references():
    artifacts, rendered = _rendered()
    assert [section.key for section in rendered.sections] == list(SECTION_ARTIFACT_OWNER)
    assert all(section.primary_artifact_type is SECTION_ARTIFACT_OWNER[section.key] for section in rendered.sections)
    assert {ref.artifact_type for ref in rendered.artifact_references} == set(ArtifactType)
    assert {ref.artifact_id for ref in rendered.artifact_references} == {item.id for item in artifacts.values()}
    assert rendered.reader_ready is False


def test_renderer_escapes_html_and_renders_evidence_gaps_and_falsification():
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].payload.research_question = "<script>alert(1)</script>"
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    evidence_map.contradictions = [
        Contradiction(
            topic="speed", left=EvidenceSide(summary="fast", evidence_ids=["e1<script>"]),
            right=EvidenceSide(summary="slow", evidence_ids=["e1"]),
        )
    ]
    evidence_map.coverage_gaps = [CoverageGap(topic="cost", reason="missing", required_evidence=["run log"])]
    rendered = ReportNarrativeRenderer().render(
        task_id="t1", template="method_selection", artifacts=artifacts, output_language="en"
    )
    assert "<script>" not in rendered.markdown
    assert "&lt;script&gt;" in rendered.markdown
    assert "speed" in rendered.markdown and "cost" in rendered.markdown
    assert "falsification" in rendered.markdown.lower()
    assert "e1" in rendered.markdown


def test_renderer_localizes_report_owned_copy_for_chinese_tasks():
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        ReportClaim(
            id="c1",
            claim="Repository setup is documented",
            label=ClaimLabel.FACT,
            evidence_ids=["e1"],
        )
    ]

    rendered = ReportNarrativeRenderer().render(
        task_id="t1",
        template="method_selection",
        artifacts=artifacts,
        output_language="zh",
    )

    assert rendered.markdown.startswith("# 研究报告")
    assert "**置信度：**" in rendered.markdown
    assert "**建议：**" in rendered.markdown
    assert "**研究问题：**" in rendered.markdown
    assert "**论断：**" in rendered.markdown
    assert "**事实 (fact)**" in rendered.markdown
    assert "（证据：e1）" in rendered.markdown
    assert "**Confidence:**" not in rendered.markdown
    assert "**Recommendations:**" not in rendered.markdown
    assert "**Research question:**" not in rendered.markdown
    assert "**Claims:**" not in rendered.markdown
    assert "Repository setup is documented" in rendered.markdown


def test_legacy_projection_keeps_claim_labels_and_v3_identity():
    artifacts, snapshot = _rendered()
    evaluation = ReportQualityGate("deterministic-v1").evaluate(
        task_id="t1", snapshot_id=snapshot.id, artifacts=artifacts,
        evidence_items=_context().evidence_items, snapshot=snapshot,
    )
    report = ReportV3CompatibilityMapper().to_legacy(snapshot, evaluation)
    assert report.id == snapshot.id
    assert report.report_version == "v3"
    assert report.source_snapshot_version == snapshot.version
    assert report.quality_evaluation_id == evaluation.id
    assert {claim.label for section in report.sections for claim in section.claims} == {ClaimLabel.FACT}
    assert "e1" in {evidence_id for section in report.sections for evidence_id in section.evidence_ids}


def test_old_deterministic_snapshot_still_loads_as_compatibility_output():
    _, rendered = _rendered()
    legacy_payload = rendered.model_dump(mode="json")
    for field in (
        "conclusion_status",
        "reading_time_minutes",
        "narrative_workflow_version",
        "reader_ready",
        "output_language",
    ):
        legacy_payload.pop(field)

    restored = ReportSnapshot.model_validate(legacy_payload)

    assert restored.reader_ready is False
    assert restored.conclusion_status is None
    assert restored.reading_time_minutes is None
