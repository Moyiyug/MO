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


_RENDER_COPY = {
    "en": {
        "report_title": "Research Report",
        "pending": "Pending",
        "pending_lower": "pending",
        "pending_support": "Pending supporting evidence",
        "confidence": "Confidence:",
        "recommendations": "Recommendations:",
        "evidence": "evidence",
        "claims": "Claims:",
        "research_question": "Research question:",
        "objectives": "Objectives:",
        "scope": "Scope:",
        "constraints": "Constraints:",
        "unknowns": "Unknowns:",
        "method_families": "Method families:",
        "entities": "Entities:",
        "relationships": "Relationships:",
        "field_gaps": "Field gaps:",
        "contribution": "Contribution",
        "empirical_support": "Empirical support",
        "maturity": "Maturity",
        "reproducibility": "Reproducibility",
        "transferability": "Transferability",
        "limitations": "Limitations:",
        "pending_method": "Pending method assessment",
        "contradictions": "Contradictions:",
        "versus": "vs",
        "none_recorded": "None recorded",
        "coverage_gaps": "Coverage gaps:",
        "required": "required",
        "hypotheses": "Hypotheses:",
        "falsification": "Falsification",
        "baselines": "Baselines:",
        "metrics": "Metrics:",
        "falsification_criteria": "Falsification criteria:",
        "expected_outputs": "Expected outputs:",
        "execution_risks": "Execution risks:",
        "decision_scope": "Decision scope:",
        "alternatives": "Alternatives:",
        "tradeoffs_pending": "tradeoffs pending",
        "decision_triggers": "Decision triggers:",
        "required_next_checks": "Required next checks:",
        "unresolved_questions": "Unresolved questions:",
        "evidence_references": "Evidence references:",
        "pending_claim": "Pending claim",
    },
    "zh": {
        "report_title": "研究报告",
        "pending": "待补充",
        "pending_lower": "待补充",
        "pending_support": "待补充支持证据",
        "confidence": "置信度：",
        "recommendations": "建议：",
        "evidence": "证据",
        "claims": "论断：",
        "research_question": "研究问题：",
        "objectives": "研究目标：",
        "scope": "范围：",
        "constraints": "约束：",
        "unknowns": "待确认问题：",
        "method_families": "方法类别：",
        "entities": "研究对象：",
        "relationships": "关系：",
        "field_gaps": "领域缺口：",
        "contribution": "概念贡献",
        "empirical_support": "经验支持",
        "maturity": "实现成熟度",
        "reproducibility": "可复现性",
        "transferability": "可迁移性",
        "limitations": "局限：",
        "pending_method": "待补充方法评估",
        "contradictions": "矛盾：",
        "versus": "对比",
        "none_recorded": "暂无记录",
        "coverage_gaps": "证据覆盖缺口：",
        "required": "需要补充",
        "hypotheses": "研究假设：",
        "falsification": "证伪条件",
        "baselines": "基线：",
        "metrics": "指标：",
        "falsification_criteria": "证伪标准：",
        "expected_outputs": "预期输出：",
        "execution_risks": "执行风险：",
        "decision_scope": "决策范围：",
        "alternatives": "备选方案：",
        "tradeoffs_pending": "取舍待补充",
        "decision_triggers": "决策触发条件：",
        "required_next_checks": "下一步必查项：",
        "unresolved_questions": "未解决问题：",
        "evidence_references": "证据引用：",
        "pending_claim": "待确认论断",
    },
}


_CLAIM_LABELS = {
    "en": {
        ClaimLabel.FACT: "fact",
        ClaimLabel.INFERENCE: "inference",
        ClaimLabel.RECOMMENDATION: "recommendation",
        ClaimLabel.PENDING: "pending",
    },
    "zh": {
        ClaimLabel.FACT: "事实 (fact)",
        ClaimLabel.INFERENCE: "推断 (inference)",
        ClaimLabel.RECOMMENDATION: "建议 (recommendation)",
        ClaimLabel.PENDING: "待确认 (pending)",
    },
}


_ENTITY_LABELS = {
    "zh": {
        "repository": "代码仓库",
        "paper": "论文",
        "web": "网页资料",
        "approach": "方法路线",
    }
}


def _md(value: object) -> str:
    return html.escape(str(value), quote=False).replace("\x00", "")


def _bullets(values, *, pending: str) -> str:
    cleaned = [_md(value) for value in values if value not in (None, "")]
    return "\n".join(f"- {value}" for value in cleaned) if cleaned else f"- {pending}"


def _claim_lines(
    artifact: ResearchArtifact,
    *,
    language: str,
    copy: dict[str, str],
) -> list[str]:
    labels = _CLAIM_LABELS.get(language, _CLAIM_LABELS["en"])
    if language == "zh":
        return [
            f"- **{labels[claim.label]}**：{_md(claim.claim)} "
            f"（{copy['evidence']}：{', '.join(_md(item) for item in claim.evidence_ids) or copy['pending_lower']}）"
            for claim in artifact.claims
        ]
    return [
        f"- **{labels[claim.label]}**: {_md(claim.claim)} "
        f"({copy['evidence']}: {', '.join(_md(item) for item in claim.evidence_ids) or copy['pending_lower']})"
        for claim in artifact.claims
    ]


def _render_conclusion(
    payload: DecisionMemoPayload, *, language: str, copy: dict[str, str]
) -> str:
    lines = [
        f"**{copy['confidence']}** {_md(payload.confidence_statement)}",
        "",
        f"**{copy['recommendations']}**",
    ]
    if language == "zh":
        lines.extend(
            f"- {_md(item.scenario)}：{_md(item.recommendation)}。{_md(item.rationale)}"
            f"（{copy['evidence']}：{', '.join(_md(eid) for eid in item.evidence_ids)}）"
            for item in payload.recommendations
        )
    else:
        lines.extend(
            f"- {_md(item.scenario)}: {_md(item.recommendation)}. {_md(item.rationale)} "
            f"({copy['evidence']}: {', '.join(_md(eid) for eid in item.evidence_ids)})"
            for item in payload.recommendations
        )
    if not payload.recommendations:
        lines.append(f"- {copy['pending_support']}")
    return "\n".join(lines)


def _render_brief(payload: ResearchBriefPayload, *, copy: dict[str, str]) -> str:
    return "\n\n".join(
        [
            f"**{copy['research_question']}** {_md(payload.research_question)}",
            f"**{copy['objectives']}**\n" + _bullets(payload.objectives, pending=copy["pending"]),
            f"**{copy['scope']}**\n" + _bullets(payload.scope, pending=copy["pending"]),
            f"**{copy['constraints']}**\n" + _bullets(payload.constraints, pending=copy["pending"]),
            f"**{copy['unknowns']}**\n" + _bullets(payload.unknowns, pending=copy["pending"]),
        ]
    )


def _render_landscape(
    payload: ResearchLandscapePayload, *, language: str, copy: dict[str, str]
) -> str:
    families = [f"{item.name}: {item.description}" for item in payload.method_families]
    entity_labels = _ENTITY_LABELS.get(language, {})
    entities = [
        f"{entity_labels.get(item.entity_type.value, item.entity_type.value)}: {item.name}"
        for item in payload.entities
    ]
    relationships = [
        f"{item.source_id} "
        f"{'实现' if language == 'zh' and item.relationship == 'implements' else item.relationship} "
        f"{item.target_id}"
        for item in payload.relationships
    ]
    return "\n\n".join(
        [
            f"**{copy['method_families']}**\n" + _bullets(families, pending=copy["pending"]),
            f"**{copy['entities']}**\n" + _bullets(entities, pending=copy["pending"]),
            f"**{copy['relationships']}**\n" + _bullets(relationships, pending=copy["pending"]),
            f"**{copy['field_gaps']}**\n" + _bullets(payload.field_gaps, pending=copy["pending"]),
        ]
    )


def _render_methods(payload: MethodAssessmentPayload, *, copy: dict[str, str]) -> str:
    lines: list[str] = []
    for item in payload.methods:
        lines.extend(
            [
                f"### {_md(item.name)}",
                f"- {copy['contribution']}: {_md(item.conceptual_contribution)}",
                f"- {copy['empirical_support']}: {_md(item.empirical_support)}",
                f"- {copy['maturity']}: {_md(item.implementation_maturity)}",
                f"- {copy['reproducibility']}: {_md(item.reproducibility)}",
                f"- {copy['transferability']}: {_md(item.transferability)}",
                f"- {copy['limitations']} {', '.join(_md(value) for value in item.limitations) or copy['pending']}",
            ]
        )
        for comparison in item.comparison_evidence:
            lines.append(
                f"- {_md(comparison.criterion)}: {_md(comparison.assessment)} "
                f"({copy['evidence']}: {', '.join(_md(eid) for eid in comparison.evidence_ids)})"
            )
    return "\n".join(lines) if lines else f"- {copy['pending_method']}"


def _render_gaps(payload: EvidenceMapPayload, *, copy: dict[str, str]) -> str:
    lines = [f"**{copy['contradictions']}**"]
    lines.extend(
        f"- {_md(item.topic)}: {_md(item.left.summary)} "
        f"[{', '.join(_md(eid) for eid in item.left.evidence_ids)}] "
        f"{copy['versus']} {_md(item.right.summary)} "
        f"[{', '.join(_md(eid) for eid in item.right.evidence_ids)}]"
        for item in payload.contradictions
    )
    if not payload.contradictions:
        lines.append(f"- {copy['none_recorded']}")
    lines.append(f"\n**{copy['coverage_gaps']}**")
    lines.extend(
        f"- {_md(item.topic)}: {_md(item.reason)}; {copy['required']}: "
        f"{', '.join(_md(value) for value in item.required_evidence)}"
        for item in payload.coverage_gaps
    )
    if not payload.coverage_gaps:
        lines.append(f"- {copy['none_recorded']}")
    return "\n".join(lines)


def _render_experiment(payload: ExperimentPlanPayload, *, copy: dict[str, str]) -> str:
    lines = [f"**{copy['hypotheses']}**"]
    for hypothesis in payload.hypotheses:
        lines.append(f"- {_md(hypothesis.statement)} — {_md(hypothesis.rationale)}")
        lines.append(
            f"  - {copy['falsification']}: "
            + "; ".join(_md(item) for item in hypothesis.falsification_criteria)
        )
    lines.extend(
        [
            f"\n**{copy['baselines']}**\n" + _bullets(payload.baselines, pending=copy["pending"]),
            f"\n**{copy['metrics']}**\n" + _bullets(payload.metrics, pending=copy["pending"]),
            f"\n**{copy['falsification_criteria']}**\n" + _bullets(payload.falsification_criteria, pending=copy["pending"]),
            f"\n**{copy['expected_outputs']}**\n" + _bullets(payload.expected_outputs, pending=copy["pending"]),
            f"\n**{copy['execution_risks']}**\n" + _bullets(payload.execution_risks, pending=copy["pending"]),
        ]
    )
    return "\n".join(lines)


def _render_decision(
    payload: DecisionMemoPayload, *, language: str, copy: dict[str, str]
) -> str:
    alternatives = [
        f"{item.name}: {', '.join(item.tradeoffs) or copy['tradeoffs_pending']}"
        for item in payload.alternatives
    ]
    triggers = [
        (
            f"若 {item.condition}，则 {item.action}"
            if language == "zh"
            else f"If {item.condition}, then {item.action}"
        )
        for item in payload.decision_triggers
    ]
    return "\n\n".join(
        [
            f"**{copy['decision_scope']}** {_md(payload.decision_scope)}",
            f"**{copy['alternatives']}**\n" + _bullets(alternatives, pending=copy["pending"]),
            f"**{copy['decision_triggers']}**\n" + _bullets(triggers, pending=copy["pending"]),
            f"**{copy['required_next_checks']}**\n" + _bullets(payload.required_next_checks, pending=copy["pending"]),
        ]
    )


def _render_references(
    artifacts: dict[ArtifactType, ResearchArtifact], *, copy: dict[str, str]
) -> str:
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
            f"**{copy['limitations']}**\n" + _bullets(decision.limitations, pending=copy["pending"]),
            f"**{copy['unresolved_questions']}**\n" + _bullets(evidence_map.unresolved_questions, pending=copy["pending"]),
            f"**{copy['evidence_references']}**\n" + _bullets(evidence_ids, pending=copy["pending"]),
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
        language = output_language if output_language in _TITLES else "en"
        titles = _TITLES[language]
        copy = _RENDER_COPY[language]
        sections: list[ReportSectionV3] = []
        for key, owner in SECTION_ARTIFACT_OWNER.items():
            artifact = artifacts[owner]
            payload = artifact.payload
            if key == "conclusion":
                markdown = _render_conclusion(payload, language=language, copy=copy)
            elif key == "problem_framing":
                markdown = _render_brief(payload, copy=copy)
            elif key == "research_landscape":
                markdown = _render_landscape(payload, language=language, copy=copy)
            elif key == "method_comparison":
                markdown = _render_methods(payload, copy=copy)
            elif key == "gaps_and_contradictions":
                markdown = _render_gaps(payload, copy=copy)
            elif key == "experiment_plan":
                markdown = _render_experiment(payload, copy=copy)
            elif key == "decision_path":
                markdown = _render_decision(payload, language=language, copy=copy)
            else:
                markdown = _render_references(artifacts, copy=copy)
            claims = list(artifact.claims)
            claim_lines = _claim_lines(artifact, language=language, copy=copy)
            if claim_lines:
                markdown += f"\n\n**{copy['claims']}**\n" + "\n".join(claim_lines)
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
        rendered_markdown = f"# {copy['report_title']}\n\n" + "\n\n".join(
            f"## {section.title}\n\n{section.markdown}" for section in sections
        )
        warnings = [
            warning
            for artifact in artifacts.values()
            for warning in artifact.provenance.warnings
        ]
        warning_separator = "：" if language == "zh" else ": "
        warnings.extend(
            f"{copy['pending_claim']}{warning_separator}{claim.id}"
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
                renderer_version="deterministic-v2",
                source_fingerprint=source_fingerprint(fingerprint_payload),
            ),
            created_at=datetime.now(timezone.utc),
            reader_ready=False,
        )
