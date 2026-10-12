from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from mo_api.models.enums import ClaimLabel
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.reader_report import (
    NumericObservationContext,
    ReaderReportChapterPlan,
)
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.models.research_artifact import (
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    Contradiction,
    CoverageGap,
    EvidenceMapPayload,
    EvidenceSide,
    ResearchArtifact,
    ResearchBriefPayload,
    SourceStrengthSummary,
)
from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder


NOW = datetime(2026, 7, 23, tzinfo=timezone.utc)
FIXTURE_PATH = (
    Path(__file__).parents[1]
    / "fixtures"
    / "research_quality"
    / "reader_report_packets.json"
)


def _fixture_evidence() -> list[EvidenceItem]:
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return [
        EvidenceItem.model_validate(item | {"created_at": NOW})
        for item in payload["evidence"]
    ]


def _provenance(fingerprint: str) -> ArtifactProvenance:
    return ArtifactProvenance(
        builder_name="fixture",
        builder_version="1",
        authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
        source_fingerprint=fingerprint,
        generation_reason="test",
    )


def _artifacts() -> dict[ArtifactType, ResearchArtifact]:
    return {
        ArtifactType.RESEARCH_BRIEF: ResearchArtifact(
            id="brief-a",
            task_id="task-a",
            artifact_type=ArtifactType.RESEARCH_BRIEF,
            version=2,
            payload=ResearchBriefPayload(
                research_question="How does repo-a architecture perform?",
                objectives=[], scope=["repo-a"], assumptions=[], constraints=[],
                inclusion_criteria=[], exclusion_criteria=[], success_criteria=[], unknowns=[],
            ),
            claims=[
                ReportClaim(
                    id="claim-supported",
                    claim="The architecture mechanism is documented.",
                    label=ClaimLabel.FACT,
                    evidence_ids=["e-paper", "e-repo"],
                ),
                ReportClaim(
                    id="claim-cross-task",
                    claim="This must not use another task's evidence.",
                    label=ClaimLabel.FACT,
                    evidence_ids=["e-other-task"],
                ),
                ReportClaim(
                    id="claim-unresolved",
                    claim="This must not use missing evidence.",
                    label=ClaimLabel.FACT,
                    evidence_ids=["missing-evidence"],
                ),
            ],
            provenance=_provenance("sha256:brief"),
            created_at=NOW,
        ),
        ArtifactType.EVIDENCE_MAP: ResearchArtifact(
            id="map-a",
            task_id="task-a",
            artifact_type=ArtifactType.EVIDENCE_MAP,
            version=1,
            payload=EvidenceMapPayload(
                claim_evidence_links=[],
                contradictions=[
                    Contradiction(
                        topic="architecture trade-off",
                        left=EvidenceSide(summary="paper support", evidence_ids=["e-paper"]),
                        right=EvidenceSide(summary="repo caveat", evidence_ids=["e-repo"]),
                    )
                ],
                coverage_gaps=[
                    CoverageGap(
                        topic="runtime cost",
                        reason="No run log is available.",
                        required_evidence=["run log"],
                    )
                ],
                source_strength_summary=SourceStrengthSummary(strong=1, medium=1, weak=0),
                unresolved_questions=[],
            ),
            provenance=_provenance("sha256:map"),
            created_at=NOW,
        ),
    }


def _chapter(*, topics: list[str] | None = None) -> ReaderReportChapterPlan:
    return ReaderReportChapterPlan(
        section_key=CANONICAL_SECTION_KEYS[0],
        purpose="Teach architecture evidence.",
        questions=[],
        concepts=["architecture"],
        allowed_artifact_types=[ArtifactType.RESEARCH_BRIEF, ArtifactType.EVIDENCE_MAP],
        required_claim_ids=["claim-supported", "claim-cross-task", "claim-unresolved"],
        required_evidence_topics=topics or ["architecture"],
        planned_examples=[],
        forbidden_overclaims=[],
        required_ideas=[],
    )


def test_builds_scoped_packet_with_short_refs_relationships_and_forbidden_claims() -> None:
    evidence = _fixture_evidence()
    builder = SectionEvidencePacketBuilder()

    packet = builder.build(
        task_id="task-a",
        chapter_plan=_chapter(),
        research_question="Question",
        scope=["repo-a"],
        artifacts=_artifacts(),
        evidence_items=[evidence[1], evidence[0], evidence[1], evidence[3]],
    )

    assert [item.reader_ref for item in packet.evidence] == ["E01", "E02"]
    assert packet.evidence[0].evidence_id == evidence[0].id
    assert "42%" not in packet.allowed_numeric_observations
    assert packet.forbidden_claims
    assert {item.claim_id for item in packet.support_relationships} == {"claim-supported"}
    assert packet.support_relationships[0].claim_label is ClaimLabel.FACT
    assert packet.support_relationships[0].claim_requires_user_review is False
    assert [item.topic for item in packet.contradiction_relationships] == ["architecture trade-off"]
    assert packet.gap_relationships == []
    assert all(item.evidence_id != "e-other-task" for item in packet.evidence)


def test_selects_a_single_topic_evidence_item_without_cross_item_term_merging() -> None:
    evidence = _fixture_evidence()
    chapter = _chapter(topics=["scaling behavior"])
    chapter.required_claim_ids = []

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=chapter,
        research_question="Question",
        scope=["repo-a"],
        artifacts=_artifacts(),
        evidence_items=[evidence[0], evidence[1], evidence[2]],
    )

    assert [item.evidence_id for item in packet.evidence] == ["e-topic-only"]


def test_packet_fingerprint_is_stable_across_input_order() -> None:
    evidence = _fixture_evidence()
    builder = SectionEvidencePacketBuilder()
    kwargs = {
        "task_id": "task-a",
        "chapter_plan": _chapter(),
        "research_question": "Question",
        "scope": ["repo-a"],
        "artifacts": _artifacts(),
    }

    first = builder.build(**kwargs, evidence_items=[evidence[0], evidence[1], evidence[3]])
    second = builder.build(**kwargs, evidence_items=[evidence[3], evidence[1], evidence[0], evidence[1]])

    assert first.fingerprint == second.fingerprint


def test_retains_numeric_observations_only_with_explicit_unit_and_context() -> None:
    evidence = EvidenceItem.model_validate({
        "id": "e-measurement",
        "task_id": "task-a",
        "source_type": "paper",
        "source_uri": "paper://measurements",
        "quote_or_summary": "The method reached 42% on the validation benchmark.",
        "strength": "strong",
        "created_at": NOW,
    })
    chapter = _chapter(topics=["validation benchmark"])
    chapter.required_claim_ids = []

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=chapter,
        research_question="Question",
        scope=["repo-a"],
        artifacts=_artifacts(),
        evidence_items=[evidence],
    )

    assert packet.allowed_numeric_observations[0].value == "42"
    assert packet.allowed_numeric_observations[0].unit == "%"
    assert isinstance(
        packet.allowed_numeric_observations[0].context,
        NumericObservationContext,
    )
    assert {
        "validation",
        "benchmark",
    } <= set(packet.allowed_numeric_observations[0].context.condition_terms)
    assert packet.allowed_numeric_observations[0].evidence_ids == ["e-measurement"]


def test_builder_and_validator_share_scientific_year_semver_thousands_grammar() -> None:
    evidence = EvidenceItem.model_validate({
        "id": "e-rich-measurement",
        "task_id": "task-a",
        "source_type": "paper",
        "source_uri": "paper://measurements",
        "quote_or_summary": (
            "Version v1.2.3 published in 2024 measured 1.2e-3 s "
            "across 1,000 samples on benchmark Alpha."
        ),
        "strength": "strong",
        "created_at": NOW,
    })
    chapter = _chapter(topics=["benchmark Alpha"])
    chapter.required_claim_ids = []

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=chapter,
        research_question="Question",
        scope=["repo-a"],
        artifacts=_artifacts(),
        evidence_items=[evidence],
    )

    observations = {
        (item.value, item.unit): item
        for item in packet.allowed_numeric_observations
    }
    assert {
        ("v1.2.3", "version"),
        ("2024", "year"),
        ("1.2e-3", "s"),
        ("1,000", "samples"),
    } <= observations.keys()
    assert all(
        isinstance(item.context, NumericObservationContext)
        for item in observations.values()
    )


def test_forbids_a_numeric_claim_without_a_reliable_unit() -> None:
    evidence = EvidenceItem.model_validate({
        "id": "e-bare-number",
        "task_id": "task-a",
        "source_type": "paper",
        "source_uri": "paper://measurements",
        "quote_or_summary": "The method reached 42 on the validation benchmark.",
        "strength": "strong",
        "created_at": NOW,
    })
    chapter = _chapter(topics=["validation benchmark"])
    chapter.required_claim_ids = []

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=chapter,
        research_question="Question",
        scope=["repo-a"],
        artifacts=_artifacts(),
        evidence_items=[evidence],
    )

    assert packet.allowed_numeric_observations == []
    assert any(item.topic == "42" for item in packet.forbidden_claims)


def test_omits_a_contradiction_when_the_opposite_side_has_unresolved_evidence() -> None:
    evidence = _fixture_evidence()
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        artifacts[ArtifactType.RESEARCH_BRIEF].claims[0]
    ]
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    evidence_map.contradictions[0].right.evidence_ids = ["missing-opposite-side"]

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=_chapter(),
        research_question="Question",
        scope=["repo-a"],
        artifacts=artifacts,
        evidence_items=[evidence[0], evidence[1]],
    )

    assert packet.contradiction_relationships == []
    warnings = [item for item in packet.forbidden_claims if item.topic == "architecture trade-off"]
    assert [item.reason for item in warnings] == [
        "contradiction relationship evidence is unusable for this chapter"
    ]
    assert warnings[0].evidence_ids == []
    assert "missing-opposite-side" not in json.dumps(packet.model_dump(mode="json"))


def test_omits_a_contradiction_when_the_opposite_side_belongs_to_another_task() -> None:
    evidence = _fixture_evidence()
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].claims = [
        artifacts[ArtifactType.RESEARCH_BRIEF].claims[0]
    ]
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    evidence_map.contradictions[0].right.evidence_ids = ["e-other-task"]

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=_chapter(),
        research_question="Question",
        scope=["repo-a"],
        artifacts=artifacts,
        evidence_items=[evidence[0], evidence[1], evidence[3]],
    )

    assert packet.contradiction_relationships == []
    assert "e-other-task" not in json.dumps(packet.model_dump(mode="json"))


def test_includes_only_chapter_relevant_coverage_gaps() -> None:
    evidence = _fixture_evidence()
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    evidence_map.coverage_gaps.append(CoverageGap(
        topic="architecture mechanism",
        reason="The mechanism still needs a direct source.",
        required_evidence=["design document"],
        controls_decision=True,
        affected_claim_ids=["claim-supported"],
    ))

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=_chapter(),
        research_question="Question",
        scope=["repo-a"],
        artifacts=artifacts,
        evidence_items=[evidence[0], evidence[1]],
    )

    assert [item.topic for item in packet.gap_relationships] == ["architecture mechanism"]
    assert packet.gap_relationships[0].controls_decision is True
    assert packet.gap_relationships[0].affected_claim_ids == ["claim-supported"]


def test_unknown_gap_claim_is_forbidden_instead_of_projected() -> None:
    evidence = _fixture_evidence()
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="architecture mechanism",
            reason="A controlling source is absent.",
            required_evidence=["design document"],
            controls_decision=True,
            affected_claim_ids=["missing-claim"],
        )
    )

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=_chapter(),
        research_question="Question",
        scope=["repo-a"],
        artifacts=artifacts,
        evidence_items=[evidence[0], evidence[1]],
    )

    assert packet.gap_relationships == []
    assert any(
        item.claim_id == "missing-claim"
        and "unknown affected claim" in item.reason
        for item in packet.forbidden_claims
    )


def test_gap_claim_existence_uses_all_current_task_artifacts() -> None:
    evidence = _fixture_evidence()
    artifacts = _artifacts()
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="architecture mechanism",
            reason="A controlling source is absent.",
            required_evidence=["design document"],
            controls_decision=True,
            affected_claim_ids=["claim-supported"],
        )
    )
    chapter = _chapter()
    chapter.allowed_artifact_types = [ArtifactType.EVIDENCE_MAP]

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=chapter,
        research_question="Question",
        scope=["repo-a"],
        artifacts=artifacts,
        evidence_items=[evidence[0], evidence[1]],
    )

    assert packet.gap_relationships[0].affected_claim_ids == [
        "claim-supported"
    ]


def test_packet_projects_current_task_controlling_gap_for_non_chapter_claim() -> None:
    evidence = _fixture_evidence()
    artifacts = _artifacts()
    artifacts[ArtifactType.RESEARCH_BRIEF].claims.append(
        ReportClaim(
            id="source-run1",
            claim="The current-task run completed.",
            label=ClaimLabel.FACT,
            evidence_ids=["e-repo"],
        )
    )
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    evidence_map.coverage_gaps.append(
        CoverageGap(
            topic="architecture mechanism",
            reason="The current-task run still has an unresolved constraint.",
            required_evidence=["additional run log"],
            controls_decision=True,
            affected_claim_ids=["source-run1"],
        )
    )
    chapter = _chapter()
    chapter.allowed_artifact_types = [ArtifactType.EVIDENCE_MAP]

    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a",
        chapter_plan=chapter,
        research_question="Question",
        scope=["repo-a"],
        artifacts=artifacts,
        evidence_items=[evidence[0], evidence[1]],
    )

    assert packet.gap_relationships[0].controls_decision is True
    assert packet.gap_relationships[0].affected_claim_ids == ["source-run1"]


def _thick_artifacts() -> dict[ArtifactType, ResearchArtifact]:
    artifacts = _artifacts()
    brief = artifacts[ArtifactType.RESEARCH_BRIEF]
    brief.claims.extend([
        ReportClaim(id="claim-extra-paper", claim="Paper reports the mechanism.", label=ClaimLabel.FACT,
                    evidence_ids=["e-paper"]),
        ReportClaim(id="claim-extra-pending", claim="Not yet checked.", label=ClaimLabel.PENDING,
                    evidence_ids=["e-repo"]),
    ])
    return artifacts


def test_supplemental_claims_thicken_a_chapter_with_required_claims() -> None:
    evidence = _fixture_evidence()
    chapter = _chapter()
    chapter.required_claim_ids = ["claim-supported"]
    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a", chapter_plan=chapter, research_question="Q", scope=["repo-a"],
        artifacts=_thick_artifacts(), evidence_items=[evidence[0], evidence[1], evidence[3]],
    )
    ids = [item.claim_id for item in packet.support_relationships]
    assert ids[0] == "claim-supported"
    assert "claim-extra-paper" in ids
    assert "claim-extra-pending" not in ids and "claim-cross-task" not in ids
    assert chapter.required_claim_ids == ["claim-supported"]


def test_packet_claim_cap_of_one_keeps_the_old_shape(monkeypatch) -> None:
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_packet_max_claims", 1)
    evidence = _fixture_evidence()
    chapter = _chapter()
    chapter.required_claim_ids = ["claim-supported"]
    packet = SectionEvidencePacketBuilder().build(
        task_id="task-a", chapter_plan=chapter, research_question="Q", scope=["repo-a"],
        artifacts=_thick_artifacts(), evidence_items=[evidence[0], evidence[1], evidence[3]],
    )
    assert [item.claim_id for item in packet.support_relationships] == ["claim-supported"]


def _web(item_id: str, text: str, uri: str) -> EvidenceItem:
    base = _fixture_evidence()[0]
    from mo_api.models.enums import SourceType

    return base.model_copy(update={"id": item_id, "quote_or_summary": text, "source_uri": uri,
                                   "source_type": SourceType.WEB})


def test_method_comparison_gets_numeric_external_evidence_for_each_method() -> None:
    items = {
        "w1": _web("w1", "hnswlib recall 0.98 at 1.2 ms", "https://x/1"),
        "w2": _web("w2", "annoy uses 20 trees and 3.1 GB", "https://x/2"),
        "w3": _web("w3", "no numbers about annoy here", "https://x/3"),
        "w4": _web("w4", "faiss 10 ms", "https://x/4"),
    }
    selected: set[str] = set()
    SectionEvidencePacketBuilder._add_numeric_comparison_evidence(
        ["https://github.com/nmslib/hnswlib", "https://github.com/spotify/annoy"], items, selected,
    )
    assert selected == {"w1", "w2"}
