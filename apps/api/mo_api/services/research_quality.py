"""Six-dimensional deterministic Report V3 quality gate (PRD F-020)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from ..models.enums import EvidenceStrength
from ..models.evidence import EvidenceItem
from ..models.report_v3 import (
    QualityDimension,
    QualityDimensionResult,
    QualityIssue,
    ReportConclusionStatus,
    ReportQualityEvaluation,
    ReportSnapshot,
)
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ExperimentPlanPayload,
    ResearchArtifact,
    ResearchBriefPayload,
    ResearchLandscapePayload,
)
from .artifact_validation import ClaimEvidenceValidator, ValidationIssue


class QualityGateBlocked(RuntimeError):
    def __init__(self, evaluation: ReportQualityEvaluation) -> None:
        super().__init__("report quality gate is blocked")
        self.evaluation = evaluation


_ZH_ISSUE_MESSAGES = {
    "REQUIRED_ARTIFACT_MISSING": "缺少必需的研究产物",
    "CLAIM_REFERENCE_MISSING": "引用的论断不存在",
    "CLAIM_EVIDENCE_REQUIRED": "非待确认论断必须关联证据",
    "MODEL_INFERENCE_LABELED_FACT": "模型推断不能标记为事实",
    "REPRODUCTION_RUN_LOG_REQUIRED": "复现事实必须有关联运行日志",
    "REPRODUCTION_NOT_RUN": "本任务未实际复现，相关论断按“未复现”处理",
    "EVIDENCE_REFERENCE_MISSING": "引用的证据不存在",
    "EVIDENCE_TASK_MISMATCH": "引用的证据属于其他任务",
    "FALSIFICATION_CRITERIA_REQUIRED": "实验及每条假设都必须包含证伪标准",
    "EXPERIMENT_FIELD_REQUIRED": "实验计划缺少必需字段",
    "DECISION_FIELD_REQUIRED": "决策备忘缺少必需字段",
    "SNAPSHOT_ARTIFACT_REFERENCE_INVALID": "报告快照引用的研究产物无效",
    "RESEARCH_OBJECT_MISMATCH": "报告研究对象与当前研究上下文不一致",
    "NARRATIVE_SECTION_MISSING": "缺少必需的叙事章节",
    "NARRATIVE_CLAIM_ANCHOR_INVALID": "叙事论断锚点与当前论断或证据不一致",
    "NUMERIC_SOURCE_CONTEXT_MISSING": "数值缺少明确的来源上下文",
    "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME": "静态证据被误述为运行结果",
    "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED": "拟议实验被误述为已完成",
    "CONCLUSION_STATUS_MISMATCH": "结论状态与证据约束不一致",
    "INTERNAL_ID_LEAKED": "报告正文泄露内部标识或字段",
    "REPORT_LANGUAGE_MISMATCH": "报告正文与请求语言不一致",
    "GROUNDING_CRITICAL_UNRESOLVED": "关键事实落地问题在编辑后仍未解决",
    "NARRATIVE_GENERATION_INCOMPLETE": "叙事生成结果不完整",
    "EDITOR_UNAPPROVED_CLAIM": "编辑阶段改变了已批准的论断锚点",
}


def _quality_issue(issue: ValidationIssue, *, language: str) -> QualityIssue:
    return QualityIssue(
        code=issue.code,
        message=(
            _ZH_ISSUE_MESSAGES.get(issue.code, issue.message)
            if language == "zh"
            else issue.message
        ),
        blocking=issue.blocking,
        artifact_type=issue.artifact_type,
        claim_id=issue.claim_id,
        evidence_id=issue.evidence_id,
        section_key=issue.section_key,
        regeneration_target=issue.regeneration_target,
    )


class ReportQualityGate:
    def __init__(self, evaluator_version: str) -> None:
        self.evaluator_version = evaluator_version
        self.validator = ClaimEvidenceValidator()

    def evaluate(
        self,
        *,
        task_id: str,
        snapshot_id: str,
        artifacts: dict[ArtifactType, ResearchArtifact],
        evidence_items: list[EvidenceItem],
        snapshot: ReportSnapshot | None = None,
        output_language: str = "en",
        reader_validation_issues: list[ValidationIssue] | None = None,
    ) -> ReportQualityEvaluation:
        language = "zh" if output_language == "zh" else "en"
        validation_issues = self.validator.validate(
            task_id=task_id,
            artifacts=artifacts,
            evidence_items=evidence_items,
            snapshot=snapshot,
        )
        validation_issues.extend(reader_validation_issues or [])
        blocking = [
            _quality_issue(issue, language=language)
            for issue in validation_issues
            if issue.blocking
        ]
        non_blocking = [
            _quality_issue(issue, language=language)
            for issue in validation_issues
            if not issue.blocking
        ]
        if (
            snapshot is not None
            and snapshot.conclusion_status is ReportConclusionStatus.INSUFFICIENT
        ):
            non_blocking.append(
                QualityIssue(
                    code="READING_LENGTH_HINT",
                    message=(
                        "字数只作为阅读时间提示，不阻断证据不足的诚实结论"
                        if language == "zh"
                        else "Word count is a reading hint and does not block an honest insufficient conclusion"
                    ),
                    blocking=False,
                )
            )
        non_blocking.extend(
            QualityIssue(
                code="MODEL_ENHANCEMENT_FAILED",
                message=(
                    "模型增强失败；已保留确定性构建结果"
                    if language == "zh"
                    else "Model enhancement failed; deterministic artifact retained"
                ),
                blocking=False,
                artifact_type=artifact_type,
            )
            for artifact_type, artifact in artifacts.items()
            if any(
                warning.startswith(
                    ("model enhancement failed:", "模型增强失败:", "模型增强失败：")
                )
                for warning in artifact.provenance.warnings
            )
        )
        dimensions = [
            self._question_coverage(artifacts, language),
            self._claim_evidence_support(
                artifacts, evidence_items, validation_issues, language
            ),
            self._cross_source_synthesis(artifacts, evidence_items, language),
            self._uncertainty_handling(artifacts, language),
            self._actionability(artifacts, language),
            self._source_quality(artifacts, evidence_items, language),
        ]
        aggregate = sum(item.score for item in dimensions) / len(dimensions)
        return ReportQualityEvaluation(
            id=uuid.uuid4().hex,
            snapshot_id=snapshot_id,
            task_id=task_id,
            evaluator_version=self.evaluator_version,
            deterministic_gate_passed=not blocking,
            dimensions=dimensions,
            aggregate_score=round(aggregate, 2),
            blocking_issues=blocking,
            non_blocking_issues=non_blocking,
            created_at=datetime.now(timezone.utc),
        )

    @staticmethod
    def ensure_confirmable(evaluation: ReportQualityEvaluation) -> None:
        if evaluation.is_blocked:
            raise QualityGateBlocked(evaluation)

    @staticmethod
    def _question_coverage(artifacts, language: str) -> QualityDimensionResult:
        artifact = artifacts.get(ArtifactType.RESEARCH_BRIEF)
        payload = artifact.payload if artifact else None
        fields = (
            [payload.research_question, payload.objectives, payload.scope, payload.success_criteria]
            if isinstance(payload, ResearchBriefPayload) else []
        )
        score = 25.0 * sum(bool(value) for value in fields)
        return QualityDimensionResult(
            dimension=QualityDimension.QUESTION_COVERAGE,
            score=score,
            reasons=[
                (
                    f"{sum(bool(value) for value in fields)}/4 项问题界定字段已填写"
                    if language == "zh"
                    else f"{sum(bool(value) for value in fields)}/4 framing fields are populated"
                )
            ],
            issue_codes=[] if score == 100 else ["QUESTION_COVERAGE_INCOMPLETE"],
        )

    @staticmethod
    def _claim_evidence_support(
        artifacts, evidence_items, issues, language: str
    ) -> QualityDimensionResult:
        claims = [claim for artifact in artifacts.values() for claim in artifact.claims]
        links = 0
        for artifact in artifacts.values():
            payload = artifact.payload
            if isinstance(payload, EvidenceMapPayload):
                links += len(payload.claim_evidence_links)
        invalid_codes = {
            "CLAIM_EVIDENCE_REQUIRED", "EVIDENCE_REFERENCE_MISSING",
            "EVIDENCE_TASK_MISMATCH", "MODEL_INFERENCE_LABELED_FACT",
            "CLAIM_REFERENCE_MISSING", "NARRATIVE_CLAIM_ANCHOR_INVALID",
            "NUMERIC_SOURCE_CONTEXT_MISSING",
            "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME",
            "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED",
            "CONCLUSION_STATUS_MISMATCH",
            "GROUNDING_CRITICAL_UNRESOLVED",
            "EDITOR_UNAPPROVED_CLAIM",
        }
        invalid = len(
            {
                (
                    issue.code,
                    issue.field,
                    issue.claim_id,
                    issue.evidence_id,
                    issue.section_key,
                    issue.regeneration_target,
                )
                for issue in issues
                if issue.code in invalid_codes
            }
        )
        total = len(claims) + links
        score = 100.0 if total == 0 and invalid == 0 else max(0.0, 100.0 * (total - invalid) / max(total, 1))
        return QualityDimensionResult(
            dimension=QualityDimension.CLAIM_EVIDENCE_SUPPORT,
            score=round(score, 2),
            reasons=[
                (
                    f"已检查全部研究产物的论断/证据关联共 {total} 项（{len(claims)} 条论断、{links} 条证据关联）；{invalid} 项无效"
                    if language == "zh"
                    else f"{len(claims)} claims and {links} evidence links checked across all artifacts; {invalid} invalid"
                )
            ],
            issue_codes=sorted({issue.code for issue in issues if issue.code in invalid_codes}),
        )

    @staticmethod
    def _cross_source_synthesis(
        artifacts, evidence_items, language: str
    ) -> QualityDimensionResult:
        from ..models.enums import SourceType

        source_types = {item.source_type for item in evidence_items}
        landscape = artifacts.get(ArtifactType.RESEARCH_LANDSCAPE)
        payload = landscape.payload if landscape else None
        relationships = len(payload.relationships) if isinstance(payload, ResearchLandscapePayload) else 0
        # paper_only tasks often have a single PAPER source_type; treat paper diversity +
        # landscape relationships as synthesis (threshold historically ~0.40 gap / soft score).
        paper_only_like = bool(evidence_items) and source_types <= {SourceType.PAPER}
        if paper_only_like:
            n = len(evidence_items)
            venues = {
                str(getattr(item, "paper_title", None) or getattr(item, "source_uri", None) or item.id)
                for item in evidence_items
            }
            diversity = max(n, len(venues))
            score = min(50.0, diversity * 12.5) + (25.0 if relationships else 0.0) + (25.0 if diversity >= 3 else 0.0)
            ok = diversity >= 3 or (diversity >= 2 and relationships > 0)
            reason = (
                f"仅论文模式：{n} 篇论文、{len(venues)} 个来源、{relationships} 条全景关系"
                if language == "zh"
                else f"paper_only: {n} papers, {len(venues)} venues, {relationships} landscape relationships"
            )
            return QualityDimensionResult(
                dimension=QualityDimension.CROSS_SOURCE_SYNTHESIS,
                score=score,
                reasons=[reason],
                issue_codes=[] if ok else ["CROSS_SOURCE_SYNTHESIS_LIMITED"],
            )
        score = min(75.0, len(source_types) * 25.0) + (25.0 if relationships else 0.0)
        return QualityDimensionResult(
            dimension=QualityDimension.CROSS_SOURCE_SYNTHESIS,
            score=score,
            reasons=[
                (
                    f"覆盖 {len(source_types)} 类来源类型和 {relationships} 条研究全景关系"
                    if language == "zh"
                    else f"{len(source_types)} source types and {relationships} landscape relationships"
                )
            ],
            issue_codes=[] if len(source_types) >= 2 else ["CROSS_SOURCE_SYNTHESIS_LIMITED"],
        )

    @staticmethod
    def _uncertainty_handling(artifacts, language: str) -> QualityDimensionResult:
        evidence_map = artifacts.get(ArtifactType.EVIDENCE_MAP)
        decision = artifacts.get(ArtifactType.DECISION_MEMO)
        map_payload = evidence_map.payload if evidence_map else None
        decision_payload = decision.payload if decision else None
        signals = 0
        if isinstance(map_payload, EvidenceMapPayload):
            signals += bool(map_payload.contradictions)
            signals += bool(map_payload.coverage_gaps)
            signals += bool(map_payload.unresolved_questions)
        if isinstance(decision_payload, DecisionMemoPayload):
            signals += bool(decision_payload.limitations)
        score = min(100.0, signals * 25.0)
        return QualityDimensionResult(
            dimension=QualityDimension.UNCERTAINTY_CONTRADICTION_HANDLING,
            score=score,
            reasons=[
                (
                    f"{signals}/4 项不确定性信号已显式记录"
                    if language == "zh"
                    else f"{signals}/4 uncertainty signals are explicit"
                )
            ],
            issue_codes=[] if signals >= 2 else ["UNCERTAINTY_HANDLING_LIMITED"],
        )

    @staticmethod
    def _actionability(artifacts, language: str) -> QualityDimensionResult:
        experiment = artifacts.get(ArtifactType.EXPERIMENT_PLAN)
        decision = artifacts.get(ArtifactType.DECISION_MEMO)
        exp = experiment.payload if experiment else None
        memo = decision.payload if decision else None
        fields = []
        if isinstance(exp, ExperimentPlanPayload):
            fields.extend([exp.hypotheses, exp.baselines, exp.datasets, exp.metrics, exp.falsification_criteria, exp.expected_outputs])
        if isinstance(memo, DecisionMemoPayload):
            fields.extend([memo.recommendations, memo.decision_triggers, memo.required_next_checks])
        score = 100.0 * sum(bool(value) for value in fields) / max(len(fields), 1)
        return QualityDimensionResult(
            dimension=QualityDimension.EXPERIMENT_ACTIONABILITY,
            score=round(score, 2),
            reasons=[
                (
                    f"{sum(bool(value) for value in fields)}/{len(fields)} 项行动字段已填写"
                    if language == "zh"
                    else f"{sum(bool(value) for value in fields)}/{len(fields)} action fields are populated"
                )
            ],
            issue_codes=[] if score == 100 else ["ACTIONABILITY_INCOMPLETE"],
        )

    @staticmethod
    def _source_quality(artifacts, evidence_items, language: str) -> QualityDimensionResult:
        weights = {
            EvidenceStrength.STRONG: 100.0,
            EvidenceStrength.MEDIUM: 70.0,
            EvidenceStrength.WEAK: 35.0,
            EvidenceStrength.MISSING: 0.0,
        }
        evidence_score = (
            sum(weights[item.strength] for item in evidence_items) / len(evidence_items)
            if evidence_items else 0.0
        )
        provenance_score = (
            100.0 * sum(bool(item.provenance.source_fingerprint) for item in artifacts.values()) / len(artifacts)
            if artifacts else 0.0
        )
        score = (evidence_score + provenance_score) / 2
        return QualityDimensionResult(
            dimension=QualityDimension.SOURCE_QUALITY_PROVENANCE,
            score=round(score, 2),
            reasons=[
                (
                    f"证据质量 {evidence_score:.1f}；溯源覆盖 {provenance_score:.1f}"
                    if language == "zh"
                    else f"Evidence quality {evidence_score:.1f}; provenance coverage {provenance_score:.1f}"
                )
            ],
            issue_codes=[] if score >= 70 else ["SOURCE_QUALITY_LIMITED"],
        )
