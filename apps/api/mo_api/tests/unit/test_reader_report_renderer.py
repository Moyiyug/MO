from __future__ import annotations

from copy import deepcopy

from mo_api.models.enums import ClaimLabel
from mo_api.models.evidence import ReportClaim
from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    ConflictExplanation,
    MeasurementConditions,
    MethodComparisonTable,
    ScenarioRecommendation,
    comparability,
)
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
    artifacts=None,
    outline: ReaderReportOutline | None = None,
    drafts: dict[str, NarrativeSectionDraft] | None = None,
    conclusion_status: ReportConclusionStatus = ReportConclusionStatus.CONDITIONAL,
    task_id: str = "task-reader",
    comparison_table: MethodComparisonTable | None = None,
    reader_refs: dict[str, str] | None = None,
):
    return ReaderReadyReportRenderer().render(
        task_id=task_id,
        template="method_selection",
        artifacts=artifacts or _artifacts_with_internal_ids(),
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
        comparison_table=comparison_table,
        reader_refs=reader_refs,
    )


def _comparison_table() -> MethodComparisonTable:
    def metric(dataset: str) -> ComparisonCell:
        return ComparisonCell(
            column="metric_accuracy",
            value="85%",
            status="filled",
            source="model",
            evidence_ids=["e1"],
            conditions=MeasurementConditions(
                metric="top-1",
                unit="%",
                dataset=dataset,
                measured_by="original_authors",
            ),
        )

    table = MethodComparisonTable(
        rows=[
            ComparisonRow(method_id="a", name="方法A", cells=[metric("imagenet")]),
            ComparisonRow(method_id="b", name="方法B", cells=[metric("cifar10")]),
        ],
        conflicts=[
            ConflictExplanation(
                topic="精度差异",
                method_ids=["a", "b"],
                left_evidence_ids=["e-left"],
                right_evidence_ids=["e-right"],
                condition_difference="数据集不同",
            )
        ],
        scenarios=[
            ScenarioRecommendation(
                scenario="小样本",
                method_ids=["a"],
                basis_columns=["metric_accuracy"],
                rationale="先验证再扩大",
                evidence_ids=["e-scene"],
            )
        ],
    )
    table.comparability = comparability(table)
    return table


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
    assert "结论状态" not in rendered.markdown  # the header badge shows it; body only for warnings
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
    assert "&lt;img src\\=x onerror\\=alert" in rendered.markdown


def test_known_internal_ids_are_redacted_if_a_reviewed_draft_repeats_them():
    drafts = _drafts()
    drafts["conclusion"].paragraphs[0].text += (
        f" 不应展示{_ENTITY_ID}或{_EVIDENCE_UUID}。"
    )

    rendered = _render(drafts=drafts)

    assert _ENTITY_ID not in rendered.markdown
    assert "entity\\-internal\\-42" not in rendered.markdown
    assert _EVIDENCE_UUID not in rendered.markdown
    assert "内部标识已隐藏" in rendered.markdown


def test_natural_language_concept_used_as_a_short_entity_id_is_not_redacted():
    artifacts = _artifacts_with_internal_ids()
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.entities[0].id = "transformer"
    drafts = _drafts(language="en")
    drafts["research_landscape"].paragraphs[0].text += (
        " A transformer explains the attention mechanism."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )

    assert "transformer explains the attention mechanism" in rendered.markdown
    assert "internal identifier hidden explains" not in rendered.markdown


def test_compound_research_concepts_in_id_fields_are_not_redacted():
    concepts = (
        "method-selection",
        "source-code",
        "paper-review",
        "experiment-design",
        "method-reproducibilitystudy",
    )
    artifacts = _artifacts_with_internal_ids()
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.method_families[0].id = concepts[0]
    landscape.entities[0].id = concepts[1]
    landscape.relationships[0].source_id = concepts[2]
    experiment = artifacts[ArtifactType.EXPERIMENT_PLAN].payload
    experiment.hypotheses[0].id = concepts[3]
    landscape.relationships[0].target_id = concepts[4]
    drafts = _drafts(language="en")
    drafts["research_landscape"].paragraphs[0].text += (
        " The method-selection review compares source-code quality with "
        "paper-review evidence before experiment-design and "
        "method-reproducibilitystudy."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )
    visible_markdown = rendered.markdown.replace("\\", "")

    for concept in concepts:
        assert concept in visible_markdown
    assert "internal identifier hidden" not in visible_markdown


def test_camelcase_technical_concepts_in_id_fields_are_not_redacted():
    concepts = (
        "VisionTransformerXL",
        "ResearchArtifactAPI",
        "MethodSelectionAPI",
    )
    artifacts = _artifacts_with_internal_ids()
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.method_families[0].id = concepts[0]
    landscape.entities[0].id = concepts[1]
    landscape.relationships[0].source_id = concepts[2]
    drafts = _drafts(language="en")
    drafts["research_landscape"].paragraphs[0].text += (
        " VisionTransformerXL is compared through ResearchArtifactAPI "
        "before MethodSelectionAPI records the decision."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )
    visible_markdown = rendered.markdown.replace("\\", "")

    for concept in concepts:
        assert concept in visible_markdown
    assert "internal identifier hidden" not in visible_markdown


def test_unknown_sha256_and_bare_64_hex_are_redacted_next_to_chinese_text():
    equals_digest = "A1" * 32
    colon_digest = "C3" * 32
    bare_digest = "B2" * 32
    drafts = _drafts()
    drafts["conclusion"].paragraphs[0].text += (
        f" 未知哈希紧贴中文SHA256={equals_digest}仍需隐藏，"
        f"小写形式sha256:{colon_digest}同样隐藏，"
        f"裸摘要{bare_digest}也需隐藏，短值deadbeef应保留。"
    )

    rendered = _render(drafts=drafts)

    assert equals_digest not in rendered.markdown
    assert colon_digest not in rendered.markdown
    assert bare_digest not in rendered.markdown
    assert rendered.markdown.count("内部标识已隐藏") >= 3
    assert "deadbeef应保留" in rendered.markdown


def test_internal_prefix_with_high_entropy_suffix_is_redacted():
    random_internal_id = "artifact-AbCdEfGhIjKlMnOp"
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].id = random_internal_id
    drafts = _drafts()
    drafts["problem_framing"].paragraphs[0].text += (
        f" {random_internal_id}是内部标识。"
    )

    rendered = _render(artifacts=artifacts, drafts=drafts)

    assert random_internal_id not in rendered.markdown
    assert "artifact\\-AbCdEfGhIjKlMnOp" not in rendered.markdown
    assert "内部标识已隐藏是内部标识" in rendered.markdown


def test_reserved_identifier_namespaces_hide_long_lowercase_suffixes():
    artifact_id = "artifact-qzmtxpkvbnrjhgfw"
    entity_id = "entity-qzmtxpkvbnrjhgfw"
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].id = artifact_id
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.entities[0].id = entity_id
    drafts = _drafts(language="en")
    drafts["research_landscape"].paragraphs[0].text += (
        f" {artifact_id} and {entity_id} are reserved internal identifiers."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )
    visible_markdown = rendered.markdown.replace("\\", "")

    assert artifact_id not in visible_markdown
    assert entity_id not in visible_markdown
    assert visible_markdown.count("internal identifier hidden") >= 2


def test_reserved_namespace_with_short_natural_suffix_is_preserved():
    concepts = ("artifact-concept", "entity-model")
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].id = concepts[0]
    landscape = artifacts[ArtifactType.RESEARCH_LANDSCAPE].payload
    landscape.entities[0].id = concepts[1]
    drafts = _drafts(language="en")
    drafts["research_landscape"].paragraphs[0].text += (
        " The artifact-concept connects each entity-model to its explanation."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )
    visible_markdown = rendered.markdown.replace("\\", "")

    for concept in concepts:
        assert concept in visible_markdown
    assert "internal identifier hidden" not in visible_markdown


def test_lowercase_alphanumeric_opaque_known_identifier_is_redacted():
    random_known_id = "k9m2q7v4x8p1z6t3"
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].id = random_known_id
    drafts = _drafts(language="en")
    drafts["problem_framing"].paragraphs[0].text += (
        f" {random_known_id} is an internal random identifier."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )

    assert random_known_id not in rendered.markdown
    assert "internal identifier hidden is an internal random identifier" in rendered.markdown


def test_unprefixed_alternating_case_concept_is_preserved():
    concept = "AbCdEfGhIjKlMnOpQrSt"
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].id = concept
    drafts = _drafts(language="en")
    drafts["problem_framing"].paragraphs[0].text += (
        f" {concept} is a technical concept."
    )

    rendered = _render(
        artifacts=artifacts,
        outline=_outline(language="en"),
        drafts=drafts,
    )
    visible_markdown = rendered.markdown.replace("\\", "")

    assert concept in visible_markdown
    assert "internal identifier hidden is a technical concept" not in visible_markdown


def test_internal_id_redaction_is_case_insensitive_and_covers_unknown_uuids():
    unknown_upper_uuid = "A11B22C3-D44E-55F6-A778-90ABCDEF1234"
    drafts = _drafts()
    drafts["conclusion"].paragraphs[0].text += (
        f" 不应展示 {_EVIDENCE_UUID.upper()} 或 {unknown_upper_uuid}。"
    )

    rendered = _render(drafts=drafts)

    assert _EVIDENCE_UUID.upper() not in rendered.markdown
    assert unknown_upper_uuid not in rendered.markdown
    assert rendered.markdown.count("内部标识已隐藏") >= 2


def test_strong_hash_fingerprint_is_redacted_but_plain_concepts_are_preserved():
    fingerprint = "sha256:ABCDEF0123456789ABCDEF0123456789"
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].provenance.source_fingerprint = fingerprint
    drafts = _drafts()
    drafts["problem_framing"].paragraphs[0].text += (
        f" transformer 是保留概念，{fingerprint.upper()} 是内部指纹。"
    )

    rendered = _render(artifacts=artifacts, drafts=drafts)

    assert "transformer 是保留概念" in rendered.markdown
    assert fingerprint.upper() not in rendered.markdown
    assert "内部标识已隐藏 是内部指纹" in rendered.markdown


def test_long_hex_identifier_is_redacted_even_when_it_contains_only_letters():
    long_hex_id = "abcdefabcdefabcdef"
    artifacts = _artifacts_with_internal_ids()
    artifacts[ArtifactType.RESEARCH_BRIEF].id = long_hex_id
    drafts = _drafts()
    drafts["problem_framing"].paragraphs[0].text += (
        f" {long_hex_id.upper()} 是内部产物标识。"
    )

    rendered = _render(artifacts=artifacts, drafts=drafts)

    assert long_hex_id.upper() not in rendered.markdown
    assert "内部标识已隐藏 是内部产物标识" in rendered.markdown


def test_reader_visible_warning_fields_use_plain_text_sanitization_and_redaction():
    artifacts = _artifacts_with_internal_ids()
    unsafe_warning = (
        f"警告\n<script>alert(1)</script>\t{_EVIDENCE_UUID.upper()}\x00"
    )
    artifacts[ArtifactType.DECISION_MEMO].provenance.warnings = [unsafe_warning]
    outline = _outline()
    outline.expected_conclusion_status = ReportConclusionStatus.INSUFFICIENT
    outline.evidence_gap_summary = [unsafe_warning]

    rendered = _render(
        artifacts=artifacts,
        outline=outline,
        conclusion_status=ReportConclusionStatus.INSUFFICIENT,
    )

    visible_warnings = [
        *rendered.pending_warnings,
        *rendered.dependency_warnings,
        *rendered.sections[0].warnings,
    ]
    assert len(visible_warnings) == 3
    for warning in visible_warnings:
        assert "\n" not in warning
        assert "\t" not in warning
        assert "\x00" not in warning
        assert "<script>" not in warning
        assert "&lt;script&gt;" in warning
        assert _EVIDENCE_UUID.upper() not in warning
        assert "内部标识已隐藏" in warning


def test_reader_visible_claim_text_uses_plain_text_sanitization_and_redaction():
    artifacts = _artifacts_with_internal_ids()
    unsafe_claim = f"结论\n<script>\t{_EVIDENCE_UUID.upper()}\x00"
    artifacts[ArtifactType.DECISION_MEMO].claims = [
        ReportClaim(
            id="claim-internal-77",
            claim=unsafe_claim,
            label=ClaimLabel.INFERENCE,
            evidence_ids=[_EVIDENCE_UUID],
        )
    ]

    rendered = _render(artifacts=artifacts)
    claim_text = rendered.sections[0].claims[0].claim

    assert "\n" not in claim_text
    assert "\t" not in claim_text
    assert "\x00" not in claim_text
    assert "<script>" not in claim_text
    assert "&lt;script&gt;" in claim_text
    assert _EVIDENCE_UUID.upper() not in claim_text
    assert "内部标识已隐藏" in claim_text


def test_markdown_block_syntax_is_collapsed_and_escaped_without_hiding_sections():
    drafts = _drafts()
    drafts["conclusion"].title = "结论\n~~~python"
    drafts["conclusion"].lead = "导语\n```python\n未闭合代码围栏"
    drafts["conclusion"].paragraphs[0].text = (
        "    缩进代码\n---\n===\n> 引用\n1. 列表\n# 伪标题\t结束"
    )

    rendered = _render(drafts=drafts)

    conclusion = rendered.sections[0]
    assert "\n" not in conclusion.title
    assert "~~~python" not in rendered.markdown
    assert "```python" not in rendered.markdown
    assert "\n---\n" not in rendered.markdown
    assert "\n===\n" not in rendered.markdown
    assert "\n> 引用" not in rendered.markdown
    assert "\n1. 列表" not in rendered.markdown
    assert "\n# 伪标题" not in rendered.markdown
    assert "\\~\\~\\~python" in rendered.markdown
    assert "\\`\\`\\`python" in rendered.markdown
    assert "\\-\\-\\-" in rendered.markdown
    assert "\\=\\=\\=" in rendered.markdown
    assert "&gt; 引用" in rendered.markdown
    assert "1\\. 列表" in rendered.markdown
    assert "\\# 伪标题" in rendered.markdown
    assert "## 2. 问题界定" in rendered.markdown
    assert (
        "[查看 1 条依据](/tasks/task-reader/evidence?section=conclusion)"
        in rendered.markdown
    )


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
    assert "Conclusion status" not in rendered.markdown  # header badge only
    assert "章节导航" not in rendered.markdown
    assert "结论状态" not in rendered.markdown


def test_method_comparison_table_precedes_prose_and_is_saved():
    table = _comparison_table()
    without = _render()
    rendered = _render(
        comparison_table=table,
        reader_refs={"e1": "E1", "e-left": "E2", "e-right": "E3", "e-scene": "E4"},
    )

    for key in CANONICAL_SECTION_KEYS:
        if key == "method_comparison":
            continue
        baseline = next(section for section in without.sections if section.key == key)
        current = next(section for section in rendered.sections if section.key == key)
        assert current.markdown == baseline.markdown
        assert current.comparison_table is None

    section = next(item for item in rendered.sections if item.key == "method_comparison")
    baseline_section = next(item for item in without.sections if item.key == "method_comparison")
    assert "| 方法 | 核心思路 |" not in baseline_section.markdown
    assert baseline_section.comparison_table is None
    header_at = section.markdown.index("| 方法 | 核心思路 |")
    prose_at = section.markdown.index("第4章先界定概念")
    lead_at = section.markdown.index("本章提供面向读者的导语")
    assert lead_at < header_at < prose_at
    assert "[E1]" in section.markdown
    assert "\\[E1\\]" not in section.markdown
    assert "⚠ 不可直接比较" in section.markdown
    assert "**可比性说明**" in section.markdown
    assert "**来源之间的分歧**" in section.markdown
    assert "#### 按场景的建议" in section.markdown
    assert section.comparison_table is not None
    assert section.comparison_table.model_dump() == table.model_dump()
    for evidence_id in ("e1", "e-left", "e-right", "e-scene"):
        assert evidence_id in section.evidence_ids
    assert "| 方法 | 核心思路 |" in rendered.markdown
    assert _EVIDENCE_UUID not in section.markdown
    assert _ENTITY_ID not in section.markdown
