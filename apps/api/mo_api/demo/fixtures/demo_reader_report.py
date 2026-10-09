"""Demo 阅读版报告的固定大纲与章节草稿（不调用模型，只为走通确认流程）。"""

from __future__ import annotations

from ...models.enums import ClaimLabel
from ...models.reader_report import (
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSectionDraft,
    NarrativeSupportRelationship,
    ReaderReportChapterPlan,
    ReaderReportOutline,
)
from ...models.report_v3 import CANONICAL_SECTION_KEYS, ReportConclusionStatus
from ...models.research_artifact import ArtifactType

DEMO_SECTION_TITLES = {
    "conclusion": "结论",
    "problem_framing": "问题界定",
    "research_landscape": "研究全景",
    "method_comparison": "方法比较",
    "gaps_and_contradictions": "缺口与矛盾",
    "experiment_plan": "实验计划",
    "decision_path": "决策路径",
    "limitations_and_references": "局限与证据引用",
}


def build_demo_outline() -> ReaderReportOutline:
    return ReaderReportOutline(
        title="Demo：两条实现路线的选择",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["理解证据如何约束结论"],
        prerequisite_concepts=["科研证据"],
        core_terms=["机制", "权衡"],
        central_question="哪条路线更适合当前研究？",
        argument_thesis="结论必须随证据强度调整。",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose="解释本章作用",
                questions=["本章回答什么？"],
                concepts=["关键概念"],
                allowed_artifact_types=list(ArtifactType),
                required_claim_ids=[],
                required_evidence_topics=["核心依据"],
                planned_examples=["教学示例"],
                forbidden_overclaims=["不要夸大结论"],
                required_ideas=["概念、机制与影响"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=["仓库热度等于研究质量"],
        expected_conclusion_status=ReportConclusionStatus.CONDITIONAL,
        evidence_gap_summary=["补充同条件对照实验"],
        language="zh",
    )


def build_demo_drafts(
    claim_id: str, evidence_ids: list[str]
) -> dict[str, NarrativeSectionDraft]:
    drafts: dict[str, NarrativeSectionDraft] = {}
    for index, key in enumerate(CANONICAL_SECTION_KEYS, start=1):
        anchor = f"demo-p-{index}"
        drafts[key] = NarrativeSectionDraft(
            section_key=key,
            title=DEMO_SECTION_TITLES[key],
            lead="本章给出简短导语（Demo 固定文本）。",
            paragraphs=[
                NarrativeParagraph(
                    anchor=anchor,
                    text=(
                        f"第{index}章先界定概念，再解释机制，比较两条路线的性能与成本，"
                        "保留不确定性，并说明对项目选择的影响。"
                    ),
                )
            ],
            claim_anchors=[
                NarrativeClaimAnchor(
                    paragraph_anchor=anchor,
                    claim_id=claim_id,
                    evidence_ids=list(evidence_ids),
                    label=ClaimLabel.INFERENCE,
                    relationship=NarrativeSupportRelationship.SUPPORT,
                )
            ],
        )
    return drafts
