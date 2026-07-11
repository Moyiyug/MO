"""Pure projection of typed ResearchArtifacts into immutable Report V3 snapshots."""

from __future__ import annotations

import html
import uuid
from datetime import datetime, timezone

from ..models.enums import ClaimLabel
from ..models.report_v3 import (
    ArtifactReference,
    ReportSectionV3,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
)
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ExperimentPlanPayload,
    MethodAssessmentPayload,
    ResearchArtifact,
    ResearchBriefPayload,
    ResearchLandscapePayload,
)
from .report_context import source_fingerprint


SECTION_ARTIFACT_OWNER = {
    "conclusion": ArtifactType.DECISION_MEMO,
    "problem_framing": ArtifactType.RESEARCH_BRIEF,
    "research_landscape": ArtifactType.RESEARCH_LANDSCAPE,
    "method_comparison": ArtifactType.METHOD_ASSESSMENT,
    "gaps_and_contradictions": ArtifactType.EVIDENCE_MAP,
    "experiment_plan": ArtifactType.EXPERIMENT_PLAN,
    "decision_path": ArtifactType.DECISION_MEMO,
    "limitations_and_references": ArtifactType.EVIDENCE_MAP,
}


_TITLES = {
    "en": {
        "conclusion": "Conclusion",
        "problem_framing": "Problem Framing",
        "research_landscape": "Research Landscape",
        "method_comparison": "Method Comparison",
        "gaps_and_contradictions": "Gaps and Contradictions",
        "experiment_plan": "Experiment Plan",
        "decision_path": "Decision Path",
        "limitations_and_references": "Limitations and References",
    },
    "zh": {
        "conclusion": "结论",
        "problem_framing": "问题界定",
        "research_landscape": "研究全景",
        "method_comparison": "方法比较",
        "gaps_and_contradictions": "缺口与矛盾",
        "experiment_plan": "实验计划",
        "decision_path": "决策路径",
        "limitations_and_references": "局限与证据引用",
    },
}


def _md(value: object) -> str:
    return html.escape(str(value), quote=False).replace("\x00", "")


def _bullets(values) -> str:
    cleaned = [_md(value) for value in values if value not in (None, "")]
    return "\n".join(f"- {value}" for value in cleaned) if cleaned else "- Pending"


def _claim_lines(artifact: ResearchArtifact) -> list[str]:
    return [
        f"- **{claim.label.value}**: {_md(claim.claim)} "
        f"(evidence: {', '.join(_md(item) for item in claim.evidence_ids) or 'pending'})"
        for claim in artifact.claims
    ]


def _render_conclusion(payload: DecisionMemoPayload) -> str:
    lines = [f"**Confidence:** {_md(payload.confidence_statement)}", "", "**Recommendations:**"]
    lines.extend(
        f"- {_md(item.scenario)}: {_md(item.recommendation)}. {_md(item.rationale)} "
        f"(evidence: {', '.join(_md(eid) for eid in item.evidence_ids)})"
        for item in payload.recommendations
    )
    if not payload.recommendations:
        lines.append("- Pending supporting evidence")
    return "\n".join(lines)


def _render_brief(payload: ResearchBriefPayload) -> str:
    return "\n\n".join(
        [
            f"**Research question:** {_md(payload.research_question)}",
            "**Objectives:**\n" + _bullets(payload.objectives),
            "**Scope:**\n" + _bullets(payload.scope),
            "**Constraints:**\n" + _bullets(payload.constraints),
            "**Unknowns:**\n" + _bullets(payload.unknowns),
        ]
    )


def _render_landscape(payload: ResearchLandscapePayload) -> str:
    families = [f"{item.name}: {item.description}" for item in payload.method_families]
    entities = [f"{item.entity_type.value}: {item.name}" for item in payload.entities]
    relationships = [f"{item.source_id} {item.relationship} {item.target_id}" for item in payload.relationships]
    return "\n\n".join(
        [
            "**Method families:**\n" + _bullets(families),
            "**Entities:**\n" + _bullets(entities),
            "**Relationships:**\n" + _bullets(relationships),
            "**Field gaps:**\n" + _bullets(payload.field_gaps),
        ]
    )


def _render_methods(payload: MethodAssessmentPayload) -> str:
    lines: list[str] = []
    for item in payload.methods:
        lines.extend(
            [
                f"### {_md(item.name)}",
                f"- Contribution: {_md(item.conceptual_contribution)}",
                f"- Empirical support: {_md(item.empirical_support)}",
                f"- Maturity: {_md(item.implementation_maturity)}",
                f"- Reproducibility: {_md(item.reproducibility)}",
                f"- Transferability: {_md(item.transferability)}",
                f"- Limitations: {', '.join(_md(value) for value in item.limitations) or 'Pending'}",
            ]
        )
        for comparison in item.comparison_evidence:
            lines.append(
                f"- {_md(comparison.criterion)}: {_md(comparison.assessment)} "
                f"(evidence: {', '.join(_md(eid) for eid in comparison.evidence_ids)})"
            )
    return "\n".join(lines) if lines else "- Pending method assessment"


def _render_gaps(payload: EvidenceMapPayload) -> str:
    lines = ["**Contradictions:**"]
    lines.extend(
        f"- {_md(item.topic)}: {_md(item.left.summary)} "
        f"[{', '.join(_md(eid) for eid in item.left.evidence_ids)}] "
        f"vs {_md(item.right.summary)} "
        f"[{', '.join(_md(eid) for eid in item.right.evidence_ids)}]"
        for item in payload.contradictions
    )
    if not payload.contradictions:
        lines.append("- None recorded")
    lines.append("\n**Coverage gaps:**")
    lines.extend(
        f"- {_md(item.topic)}: {_md(item.reason)}; required: "
        f"{', '.join(_md(value) for value in item.required_evidence)}"
        for item in payload.coverage_gaps
    )
    if not payload.coverage_gaps:
        lines.append("- None recorded")
    return "\n".join(lines)


def _render_experiment(payload: ExperimentPlanPayload) -> str:
    lines = ["**Hypotheses:**"]
    for hypothesis in payload.hypotheses:
        lines.append(f"- {_md(hypothesis.statement)} — {_md(hypothesis.rationale)}")
        lines.append(
            "  - Falsification: "
            + "; ".join(_md(item) for item in hypothesis.falsification_criteria)
        )
    lines.extend(
        [
            "\n**Baselines:**\n" + _bullets(payload.baselines),
            "\n**Metrics:**\n" + _bullets(payload.metrics),
            "\n**Falsification criteria:**\n" + _bullets(payload.falsification_criteria),
            "\n**Expected outputs:**\n" + _bullets(payload.expected_outputs),
            "\n**Execution risks:**\n" + _bullets(payload.execution_risks),
        ]
    )
    return "\n".join(lines)


def _render_decision(payload: DecisionMemoPayload) -> str:
    alternatives = [
        f"{item.name}: {', '.join(item.tradeoffs) or 'tradeoffs pending'}"
        for item in payload.alternatives
    ]
    triggers = [f"If {item.condition}, then {item.action}" for item in payload.decision_triggers]
    return "\n\n".join(
        [
            f"**Decision scope:** {_md(payload.decision_scope)}",
            "**Alternatives:**\n" + _bullets(alternatives),
            "**Decision triggers:**\n" + _bullets(triggers),
            "**Required next checks:**\n" + _bullets(payload.required_next_checks),
        ]
    )


def _render_references(artifacts: dict[ArtifactType, ResearchArtifact]) -> str:
    evidence_map = artifacts[ArtifactType.EVIDENCE_MAP].payload
    decision = artifacts[ArtifactType.DECISION_MEMO].payload
    assert isinstance(evidence_map, EvidenceMapPayload)
    assert isinstance(decision, DecisionMemoPayload)
    evidence_ids = list(
        dict.fromkeys(
            evidence_id
            for artifact in artifacts.values()
            for evidence_id in (
                *artifact.evidence_ids,
                *(eid for claim in artifact.claims for eid in claim.evidence_ids),
            )
        )
    )
    return "\n\n".join(
        [
            "**Limitations:**\n" + _bullets(decision.limitations),
            "**Unresolved questions:**\n" + _bullets(evidence_map.unresolved_questions),
            "**Evidence references:**\n" + _bullets(evidence_ids),
        ]
    )


class ReportNarrativeRenderer:
    def render(
        self,
        *,
        task_id: str,
        template: str,
        artifacts: dict[ArtifactType, ResearchArtifact],
        output_language: str,
    ) -> ReportSnapshot:
        missing = set(ArtifactType) - artifacts.keys()
        if missing:
            raise ValueError(f"missing artifacts: {sorted(item.value for item in missing)}")
        titles = _TITLES.get(output_language, _TITLES["en"])
        sections: list[ReportSectionV3] = []
        for key, owner in SECTION_ARTIFACT_OWNER.items():
            artifact = artifacts[owner]
            payload = artifact.payload
            if key == "conclusion":
                markdown = _render_conclusion(payload)
            elif key == "problem_framing":
                markdown = _render_brief(payload)
            elif key == "research_landscape":
                markdown = _render_landscape(payload)
            elif key == "method_comparison":
                markdown = _render_methods(payload)
            elif key == "gaps_and_contradictions":
                markdown = _render_gaps(payload)
            elif key == "experiment_plan":
                markdown = _render_experiment(payload)
            elif key == "decision_path":
                markdown = _render_decision(payload)
            else:
                markdown = _render_references(artifacts)
            claims = list(artifact.claims)
            claim_lines = _claim_lines(artifact)
            if claim_lines:
                markdown += "\n\n**Claims:**\n" + "\n".join(claim_lines)
            section_evidence = list(
                dict.fromkeys(
                    [*artifact.evidence_ids, *(eid for claim in claims for eid in claim.evidence_ids)]
                )
            )
            sections.append(
                ReportSectionV3(
                    key=key,
                    title=titles[key],
                    markdown=markdown,
                    primary_artifact_type=owner,
                    claims=claims,
                    evidence_ids=section_evidence,
                )
            )
        rendered_markdown = "# Research Report\n\n" + "\n\n".join(
            f"## {section.title}\n\n{section.markdown}" for section in sections
        )
        warnings = [
            warning
            for artifact in artifacts.values()
            for warning in artifact.provenance.warnings
        ]
        warnings.extend(
            f"Pending claim: {claim.id}"
            for artifact in artifacts.values()
            for claim in artifact.claims
            if claim.label is ClaimLabel.PENDING
        )
        fingerprint_payload = {
            "task_id": task_id,
            "template": template,
            "output_language": output_language,
            "artifacts": {
                kind.value: artifact.model_dump(mode="json")
                for kind, artifact in sorted(artifacts.items(), key=lambda item: item[0].value)
            },
        }
        return ReportSnapshot(
            id=uuid.uuid4().hex,
            task_id=task_id,
            version=1,
            report_template=template,
            artifact_references=[
                ArtifactReference(
                    artifact_type=kind, artifact_id=artifact.id, version=artifact.version,
                )
                for kind, artifact in artifacts.items()
            ],
            sections=sections,
            markdown=rendered_markdown,
            pending_warnings=warnings,
            status=ReportSnapshotStatus.DRAFT,
            provenance=ReportSnapshotProvenance(
                renderer_name="report_v3_renderer",
                renderer_version="deterministic-v1",
                source_fingerprint=source_fingerprint(fingerprint_payload),
            ),
            created_at=datetime.now(timezone.utc),
        )
