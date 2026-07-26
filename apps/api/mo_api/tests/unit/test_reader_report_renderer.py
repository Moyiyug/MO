from __future__ import annotations

from copy import deepcopy

from mo_api.models.enums import ClaimLabel
from mo_api.models.reader_report import (
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSectionDraft,
    NarrativeSupportRelationship,
    ReaderReportChapterPlan,
    ReaderReportOutline,
)
from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    ReportConclusionStatus,
    ReportSnapshotProvenance,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.reader_report_renderer import ReaderReadyReportRenderer

from .test_artifact_validation import _artifacts


_ARTIFACT_UUID = "92c2f93a-69f8-4f87-840f-5e6f6fd185ea"
_EVIDENCE_UUID = "8870638f-09bd-44f6-9f6c-f3e77ed2f092"
_ENTITY_ID = "entity-internal-42"

_ZH_TITLES = {
    "conclusion": "结论",
    "problem_framing": "问题界定",
    "research_landscape": "研究全景",
    "method_comparison": "方法比较",
    "gaps_and_contradictions": "缺口与矛盾",
    "experiment_plan": "实验计划",
    "decision_path": "决策路径",
    "limitations_and_references": "局限与证据引用",
}


def _outline(*, language: str = "zh") -> ReaderReportOutline:
    chinese = language == "zh"
    return ReaderReportOutline(
        title="面向读者的研究报告" if chinese else "Reader-ready research report",
        audience_level="undergraduate_and_graduate",
        learning_objectives=["理解证据如何约束结论"] if chinese else ["Understand evidence-bounded conclusions"],
        prerequisite_concepts=["科研证据"] if chinese else ["Research evidence"],
        core_terms=["机制", "权衡"] if chinese else ["mechanism", "trade-off"],
        central_question="哪条路线更适合当前研究？" if chinese else "Which path fits this research?",
        argument_thesis="结论必须随证据强度调整。" if chinese else "Conclusions must track evidence strength.",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose="解释本章作用" if chinese else "Explain this chapter",
                questions=["本章回答什么？"] if chinese else ["What does this chapter answer?"],
                concepts=["关键概念"] if chinese else ["Core concept"],
                allowed_artifact_types=list(ArtifactType),
                required_claim_ids=[],
                required_evidence_topics=["核心依据"] if chinese else ["Core evidence"],
                planned_examples=["教学示例"] if chinese else ["Teaching example"],
                forbidden_overclaims=["不要夸大结论"] if chinese else ["Do not overclaim"],
                required_ideas=["概念、机制与影响"] if chinese else ["Concepts, mechanism, and implications"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=["仓库热度等于研究质量"] if chinese else ["Popularity equals research quality"],
        expected_conclusion_status=ReportConclusionStatus.CONDITIONAL,
        evidence_gap_summary=["补充同条件对照实验"] if chinese else ["Add a controlled comparison"],
        language=language,
    )


def _drafts(*, language: str = "zh") -> dict[str, NarrativeSectionDraft]:
    chinese = language == "zh"
    drafts: dict[str, NarrativeSectionDraft] = {}
    for index, key in enumerate(CANONICAL_SECTION_KEYS, start=1):
        title = _ZH_TITLES[key] if chinese else key.replace("_", " ").title()
        paragraph_text = (
            f"第{index}章先界定概念，再解释机制，区分相邻路线，说明性能与成本的权衡，"
            "保留证据不足带来的不确定性，并给出对项目选择的影响。"
            if chinese
            else (
                f"Chapter {index} defines the concept, explains the mechanism, distinguishes "
                "nearby approaches, weighs performance against cost, preserves uncertainty, "
                "and states the project implication."
            )
        )
        drafts[key] = NarrativeSectionDraft(
            section_key=key,
            title=title,
            lead="本章提供面向读者的导语。" if chinese else "This chapter gives the reader a concise lead.",
            paragraphs=[NarrativeParagraph(anchor=f"internal-p-{index}", text=paragraph_text)],
            teaching_examples=["用受控变量比较两条路线。"] if chinese else ["Compare two paths under controlled variables."],
            misconception_corrections=["不能把相关性当作因果。"] if chinese else ["Correlation is not causation."],
            project_implications=["先完成小规模验证再扩大投入。"] if chinese else ["Validate at small scale before expanding investment."],
            limitations=["现有样本仍然有限。"] if chinese else ["The current sample remains limited."],
            follow_up_questions=["不同数据规模下结论是否稳定？"] if chinese else ["Is the conclusion stable at other data scales?"],
            claim_anchors=[
                NarrativeClaimAnchor(
                    paragraph_anchor=f"internal-p-{index}",
                    claim_id=_ENTITY_ID,
                    evidence_ids=[_EVIDENCE_UUID],
                    label=ClaimLabel.INFERENCE,
                    relationship=NarrativeSupportRelationship.SUPPORT,
                )
            ],
        )
    return drafts


def _artifacts_with_internal_ids():
    artifacts = _artifacts()
    for index, artifact in enumerate(artifacts.values()):
        artifact.id = f"{_ARTIFACT_UUID}-{index}"
        artifact.task_id = "task-reader"
        artifact.evidence_ids = [_EVIDENCE_UUID]
        artifact.claims = []
    return artifacts


def _render(
    *,
    outline: ReaderReportOutline | None = None,
    drafts: dict[str, NarrativeSectionDraft] | None = None,
    conclusion_status: ReportConclusionStatus = ReportConclusionStatus.CONDITIONAL,
):
    return ReaderReadyReportRenderer().render(
        task_id="task-reader",
        template="method_selection",
        artifacts=_artifacts_with_internal_ids(),
        outline=outline or _outline(),
        drafts=drafts or _drafts(),
        conclusion_status=conclusion_status,
        section_evidence_counts={key: index for index, key in enumerate(CANONICAL_SECTION_KEYS, start=1)},
        generation_provenance=ReportSnapshotProvenance(
            renderer_name="reader-workflow",
            renderer_version="reader-v1",
            source_fingerprint="sha256:reader-source",
            generation_reason="workflow",
            model_profile_id="report-profile",
        ),
    )


def test_reader_renderer_renders_all_structured_draft_content_in_canonical_order():
    rendered = _render()

    assert [section.key for section in rendered.sections] == list(CANONICAL_SECTION_KEYS)
    assert rendered.reader_ready is True
    assert rendered.output_language.value == "zh"
    assert rendered.provenance.renderer_name == "reader-ready-report"
    assert rendered.provenance.renderer_version == "1.0"
    assert rendered.narrative_workflow_version == "reader-v1"
    assert rendered.markdown.startswith("# 面向读者的研究报告")
    assert "## 章节导航" in rendered.markdown
    assert "结论状态：有条件成立" in rendered.markdown
    assert "Chapter navigation" not in rendered.markdown
    assert "Conclusion status" not in rendered.markdown

    for index, key in enumerate(CANONICAL_SECTION_KEYS, start=1):
        section = rendered.sections[index - 1]
        assert section.title == _ZH_TITLES[key]
        assert "概念" in section.markdown
        assert "机制" in section.markdown
        assert "区分" in section.markdown
        assert "权衡" in section.markdown
        assert "不确定性" in section.markdown
        assert "对项目选择的影响" in section.markdown
        assert "用受控变量比较两条路线" in section.markdown
        assert "不能把相关性当作因果" in section.markdown
        assert "先完成小规模验证再扩大投入" in section.markdown
        assert "现有样本仍然有限" in section.markdown
        assert "不同数据规模下结论是否稳定" in section.markdown
        assert (
            f"[查看 {index} 条依据](/tasks/task-reader/evidence?section={key})"
            in section.markdown
        )

    assert "reportVersion=" not in rendered.markdown
    assert _EVIDENCE_UUID not in rendered.markdown
    assert _ARTIFACT_UUID not in rendered.markdown
    assert _ENTITY_ID not in rendered.markdown
    assert "internal-p-" not in rendered.markdown


def test_insufficient_report_is_safe_and_states_next_evidence_needs():
    outline = _outline()
    outline.expected_conclusion_status = ReportConclusionStatus.INSUFFICIENT
    outline.evidence_gap_summary = [
        "补充跨数据集复现实验",
        "<script>alert(1)</script> [危险链接](javascript:alert(1))",
    ]
    drafts = _drafts()
    drafts["conclusion"].title = "<img src=x onerror=alert(1)>"

    rendered = _render(
        outline=outline,
        drafts=drafts,
        conclusion_status=ReportConclusionStatus.INSUFFICIENT,
    )

    assert "结论状态：无法下结论" in rendered.markdown
    assert "下一步证据需求" in rendered.markdown
    assert "补充跨数据集复现实验" in rendered.markdown
    assert "<script" not in rendered.markdown
    assert "<img" not in rendered.markdown
    assert "](javascript:" not in rendered.markdown
    assert "&lt;script&gt;" in rendered.markdown
    assert "&lt;img src=x onerror=alert" in rendered.markdown


def test_known_internal_ids_are_redacted_if_a_reviewed_draft_repeats_them():
    drafts = _drafts()
    drafts["conclusion"].paragraphs[0].text += (
        f" 不应展示 {_ENTITY_ID} 或 {_EVIDENCE_UUID}。"
    )

    rendered = _render(drafts=drafts)

    assert _ENTITY_ID not in rendered.markdown
    assert _EVIDENCE_UUID not in rendered.markdown
    assert "内部标识已隐藏" in rendered.markdown


def test_reading_time_is_deterministic_and_rendering_does_not_mutate_inputs():
    artifacts = _artifacts_with_internal_ids()
    outline = _outline()
    drafts = _drafts()
    before_artifacts = {key: value.model_dump(mode="json") for key, value in artifacts.items()}
    before_outline = outline.model_dump(mode="json")
    before_drafts = deepcopy(drafts)
    renderer = ReaderReadyReportRenderer()
    kwargs = {
        "task_id": "task-reader",
        "template": "method_selection",
        "artifacts": artifacts,
        "outline": outline,
        "drafts": drafts,
        "conclusion_status": ReportConclusionStatus.CONDITIONAL,
        "section_evidence_counts": {key: 1 for key in CANONICAL_SECTION_KEYS},
        "generation_provenance": ReportSnapshotProvenance(
            renderer_name="reader-workflow",
            renderer_version="reader-v1",
            source_fingerprint="sha256:reader-source",
        ),
    }

    first = renderer.render(**kwargs)
    second = renderer.render(**kwargs)

    assert first.reading_time_minutes == second.reading_time_minutes
    assert first.reading_time_minutes is not None
    assert before_artifacts == {key: value.model_dump(mode="json") for key, value in artifacts.items()}
    assert before_outline == outline.model_dump(mode="json")
    assert before_drafts == drafts


def test_reader_renderer_follows_english_outline_without_chinese_report_copy():
    rendered = _render(outline=_outline(language="en"), drafts=_drafts(language="en"))

    assert rendered.output_language.value == "en"
    assert "## Chapter navigation" in rendered.markdown
    assert "Conclusion status: Conditional" in rendered.markdown
    assert "章节导航" not in rendered.markdown
    assert "结论状态" not in rendered.markdown
