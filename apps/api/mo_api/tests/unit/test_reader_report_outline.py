from __future__ import annotations

from datetime import datetime, timezone
from mo_api.models.enums import ClaimLabel, EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.reader_report import ReaderReportChapterPlan, ReaderReportOutline
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, ReportConclusionStatus
from mo_api.models.research_artifact import (
    ArtifactProvenance,
    ArtifactType,
    AuthoringSource,
    ResearchArtifact,
    ResearchBriefPayload,
)
from mo_api.models.repo import RepoCard
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.reader_report_outline import ReaderReportOutlineFinalizer
from mo_api.services.report_context import ReportContext


NOW = datetime.now(timezone.utc)


def _context(*, evidence_items: list[EvidenceItem] | None = None) -> ReportContext:
    return ReportContext(
        task=TaskResponse(
            task_id="task-1",
            goal="Study repo-a architecture and trade-offs",
            status=TaskStatus.REPORT_DRAFT,
            repo_urls=["https://github.com/example/repo-a"],
            paper_urls=[],
            output_language=OutputLanguage.EN,
            permissions=TaskPermissions(),
            created_at=NOW,
            updated_at=NOW,
        ),
        repo_cards=[
            RepoCard(
                id="repo-card-a",
                task_id="task-1",
                repo_url="https://github.com/example/repo-a",
                repo_name="repo-a",
                summary="repo-a architecture",
            )
        ],
        evidence_items=evidence_items or [],
    )


def _chinese_context(
    *,
    evidence_items: list[EvidenceItem] | None = None,
) -> ReportContext:
    context = _context(evidence_items=evidence_items)
    return context.model_copy(
        update={
            "task": context.task.model_copy(
                update={
                    "goal": "研究 repo-a 的检索机制、方法对比与证据不确定性",
                    "output_language": OutputLanguage.ZH,
                }
            )
        }
    )


def _outline() -> ReaderReportOutline:
    return ReaderReportOutline(
        title="Teaching repo-a architecture",
        audience_level="undergraduate_and_graduate",
        learning_objectives=[
            "explain the repo-a mechanism",
            "compare repo-a trade-offs",
        ],
        prerequisite_concepts=["architecture"],
        core_terms=["mechanism", "trade-off", "uncertainty"],
        central_question="How does repo-a work and what trade-offs remain?",
        argument_thesis="The repo-a evidence supports a bounded architectural explanation.",
        chapter_plans=[
            ReaderReportChapterPlan(
                section_key=key,
                purpose=f"Teach the repo-a {key} mechanism",
                questions=[f"How does repo-a handle {key} trade-offs?"],
                concepts=["repo-a mechanism", "trade-off", "uncertainty"],
                allowed_artifact_types=[],
                required_claim_ids=[],
                required_evidence_topics=[],
                planned_examples=[],
                forbidden_overclaims=[],
                required_ideas=["mechanism", "trade-off", "uncertainty"],
            )
            for key in CANONICAL_SECTION_KEYS
        ],
        common_misconceptions=[],
        expected_conclusion_status=ReportConclusionStatus.CONDITIONAL,
        evidence_gap_summary=[],
        language="en",
    )


def _chinese_outline() -> ReaderReportOutline:
    outline = _outline()
    outline.title = "repo-a 检索机制教学报告"
    outline.learning_objectives = ["理解检索增强生成机制"]
    outline.prerequisite_concepts = ["向量检索"]
    outline.core_terms = ["检索机制", "方法对比", "证据不确定性"]
    outline.central_question = "repo-a 的检索机制如何工作，方法差异与局限是什么？"
    outline.argument_thesis = "现有证据支持对 repo-a 进行有边界的机制解释。"
    outline.language = "zh"
    for index, chapter in enumerate(outline.chapter_plans):
        chapter.purpose = f"第 {index + 1} 章解释 repo-a 检索增强生成的核心机制"
        chapter.questions = [f"第 {index + 1} 章如何比较方法差异与证据局限？"]
        chapter.concepts = [
            "理解检索增强生成机制，并说明核心工作流程",
            "方法对比",
            "证据不确定性",
        ]
        chapter.required_ideas = [
            "解释核心检索机制与处理流程",
            "对比两种方法的差异与取舍",
            "说明证据不足带来的不确定性",
        ]
    return outline


def _artifacts_with_claim(
    claim_id: str,
    *,
    claim: str = "Supported",
    evidence_ids: list[str] | None = None,
) -> dict[ArtifactType, ResearchArtifact]:
    evidence_ids = evidence_ids or []
    return {
        ArtifactType.RESEARCH_BRIEF: ResearchArtifact(
            id="brief-1",
            task_id="task-1",
            artifact_type=ArtifactType.RESEARCH_BRIEF,
            version=1,
            payload=ResearchBriefPayload(
                research_question="How does repo-a work?",
                objectives=[], scope=[], assumptions=[], constraints=[],
                inclusion_criteria=[], exclusion_criteria=[], success_criteria=[], unknowns=[],
            ),
            claims=[
                ReportClaim(
                    id=claim_id,
                    claim=claim,
                    label=ClaimLabel.FACT if evidence_ids else ClaimLabel.PENDING,
                    evidence_ids=evidence_ids,
                )
            ],
            provenance=ArtifactProvenance(
                builder_name="test", builder_version="1",
                authoring_source=AuthoringSource.DETERMINISTIC_BUILDER,
                source_fingerprint="sha256:test", generation_reason="test",
            ),
            created_at=NOW,
        )
    }


def test_finalizes_a_complete_teaching_outline() -> None:
    result = ReaderReportOutlineFinalizer().finalize(_outline(), _context())

    assert result.outline.language == "en"
    assert result.retry_required is False
    assert result.blocking_issue_codes == []


def test_duplicate_learning_objective_requires_retry() -> None:
    outline = _outline()
    outline.learning_objectives.append(outline.learning_objectives[0])

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "LEARNING_OBJECTIVE_DUPLICATE" in result.blocking_issue_codes


def test_uncovered_learning_objective_requires_retry() -> None:
    outline = _outline()
    outline.learning_objectives.append("evaluate cryptographic security")

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "LEARNING_OBJECTIVE_UNCOVERED" in result.blocking_issue_codes


def test_research_object_mismatch_is_blocking() -> None:
    outline = ReaderReportOutline.model_validate(
        _outline().model_dump(mode="json") | {
            "title": "Teaching repo-b architecture",
            "learning_objectives": ["explain the repo-b mechanism", "compare repo-b trade-offs"],
            "central_question": "How does repo-b work and what trade-offs remain?",
            "argument_thesis": "The repo-b evidence supports a bounded explanation.",
            "chapter_plans": [
                item.model_dump(mode="json") | {
                    "purpose": item.purpose.replace("repo-a", "repo-b"),
                    "questions": [question.replace("repo-a", "repo-b") for question in item.questions],
                    "concepts": [concept.replace("repo-a", "repo-b") for concept in item.concepts],
                }
                for item in _outline().chapter_plans
            ],
        }
    )

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "RESEARCH_OBJECT_MISMATCH" in result.blocking_issue_codes


def test_central_question_targeting_a_different_object_is_blocking() -> None:
    outline = _outline().model_copy(
        update={"central_question": "How does repo-b work and what trade-offs remain?"}
    )

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "RESEARCH_OBJECT_MISMATCH" in result.blocking_issue_codes


def test_weak_research_object_context_requires_retry_instead_of_guessing() -> None:
    context = _context().model_copy(
        update={"repo_cards": [], "task": _context().task.model_copy(update={"repo_urls": []})}
    )

    result = ReaderReportOutlineFinalizer().finalize(_outline(), context)

    assert "RESEARCH_OBJECT_CONTEXT_INSUFFICIENT" in result.blocking_issue_codes


def test_shallow_chapter_requires_required_ideas() -> None:
    outline = _outline()
    outline.chapter_plans[2].required_ideas = ["overview"]

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "CHAPTER_REQUIRED_IDEA_MISSING" in result.blocking_issue_codes


def test_required_idea_retry_feedback_names_chapter_and_missing_categories() -> None:
    outline = _outline()
    target = outline.chapter_plans[2]
    target.required_ideas = ["Explain the chapter-specific processing mechanism"]

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    detailed_feedback = [
        item for item in result.retry_feedback if target.section_key in item
    ]
    assert len(detailed_feedback) == 1
    assert "distinction" in detailed_feedback[0]
    assert "uncertainty" in detailed_feedback[0]
    assert "mechanism" not in detailed_feedback[0]
    assert all(
        chapter.section_key not in detailed_feedback[0]
        for chapter in outline.chapter_plans
        if chapter.section_key != target.section_key
    )


def test_any_outline_retry_feedback_locks_exact_approved_research_object() -> None:
    outline = _outline()
    outline.chapter_plans[2].required_ideas = ["overview"]

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert any(
        "example/repo-a" in item and "central_question" in item
        for item in result.retry_feedback
    )


def test_chinese_required_idea_keywords_match_inside_longer_phrases() -> None:
    result = ReaderReportOutlineFinalizer().finalize(
        _chinese_outline(),
        _chinese_context(),
    )

    assert "CHAPTER_REQUIRED_IDEA_MISSING" not in result.blocking_issue_codes


def test_common_chinese_research_synonyms_satisfy_required_idea_categories() -> None:
    outline = _chinese_outline()
    for chapter in outline.chapter_plans:
        if chapter.section_key in {"conclusion", "limitations_and_references"}:
            continue
        chapter.required_ideas = [
            "解释系统的处理步骤与信息传递方式",
            "比较方案差异与各自适用条件",
            "说明证据限制与仍待验证的问题",
        ]

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _chinese_context(),
    )

    assert "CHAPTER_REQUIRED_IDEA_MISSING" not in result.blocking_issue_codes


def test_verbatim_chinese_objective_with_suffix_is_covered() -> None:
    result = ReaderReportOutlineFinalizer().finalize(
        _chinese_outline(),
        _chinese_context(),
    )

    assert "LEARNING_OBJECTIVE_UNCOVERED" not in result.blocking_issue_codes


def test_unrelated_chinese_objective_with_shared_bigram_is_uncovered() -> None:
    outline = _chinese_outline()
    outline.learning_objectives = ["理解图像分类机制"]

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _chinese_context(),
    )

    assert "LEARNING_OBJECTIVE_UNCOVERED" in result.blocking_issue_codes


def test_uncovered_objective_feedback_names_exact_missing_objective() -> None:
    outline = _chinese_outline()
    outline.learning_objectives.append("解释未验证图像分类的证据边界")

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _chinese_context(),
    )

    assert "LEARNING_OBJECTIVE_UNCOVERED" in result.blocking_issue_codes
    assert any(
        "解释未验证图像分类的证据边界" in feedback
        for feedback in result.retry_feedback
    )


def test_reordered_chinese_objective_terms_are_uncovered() -> None:
    outline = _chinese_outline()
    outline.learning_objectives = ["理解生成增强检索机制"]

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _chinese_context(),
    )

    assert "LEARNING_OBJECTIVE_UNCOVERED" in result.blocking_issue_codes


def test_bare_generic_chinese_required_ideas_are_not_substantive() -> None:
    outline = _chinese_outline()
    outline.chapter_plans[2].required_ideas = ["机制", "对比", "不确定"]

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _chinese_context(),
    )

    assert "CHAPTER_REQUIRED_IDEA_MISSING" in result.blocking_issue_codes


def test_category_coverage_cannot_be_split_from_substantive_idea() -> None:
    adversarial_ideas = (
        ["机制", "对比", "不确定", "本章内容"],
        ["核心机制", "对比", "不确定", "相关说明"],
        ["机制", "方法对比", "不确定", "本章内容"],
        ["机制", "对比", "证据不确定性", "本章内容"],
        ["机制对比不确定", "一般内容说明"],
    )
    for required_ideas in adversarial_ideas:
        outline = _chinese_outline()
        outline.chapter_plans[2].required_ideas = required_ideas

        result = ReaderReportOutlineFinalizer().finalize(
            outline,
            _chinese_context(),
        )

        assert "CHAPTER_REQUIRED_IDEA_MISSING" in result.blocking_issue_codes


def test_wrong_language_requires_retry() -> None:
    outline = _outline().model_copy(update={"language": "zh"})

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "OUTLINE_LANGUAGE_MISMATCH" in result.blocking_issue_codes


def test_required_claim_id_without_artifact_set_requires_retry() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_claim_ids = ["missing-claim"]

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "REQUIRED_CLAIM_CONTEXT_MISSING" in result.blocking_issue_codes


def test_unknown_required_claim_id_is_rejected_against_explicit_artifact_set() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_claim_ids = ["missing-claim"]

    result = ReaderReportOutlineFinalizer().finalize(
        outline, _context(), artifacts=_artifacts_with_claim("claim-1")
    )

    assert "REQUIRED_CLAIM_MISSING" in result.blocking_issue_codes


def test_evidence_backed_claims_require_each_eligible_chapter_to_select_one() -> None:
    outline = _outline()
    for chapter in outline.chapter_plans:
        chapter.allowed_artifact_types = [ArtifactType.RESEARCH_BRIEF]
    evidence = EvidenceItem(
        id="e1",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/docs",
        quote_or_summary="The implementation exposes a bounded mechanism.",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _context(evidence_items=[evidence]),
        artifacts=_artifacts_with_claim("claim-1", evidence_ids=["e1"]),
    )

    assert "CHAPTER_REQUIRED_CLAIM_MISSING" in result.blocking_issue_codes
    assert any(
        "conclusion" in item and "claim" in item.casefold()
        for item in result.retry_feedback
    )


def test_no_usable_evidence_backed_claim_keeps_empty_chapter_selection_legal() -> None:
    outline = _outline()
    for chapter in outline.chapter_plans:
        chapter.allowed_artifact_types = [ArtifactType.RESEARCH_BRIEF]

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _context(),
        artifacts=_artifacts_with_claim("pending-claim"),
    )

    assert "CHAPTER_REQUIRED_CLAIM_MISSING" not in result.blocking_issue_codes
    assert "CHAPTER_CLAIM_SOURCE_MISSING" not in result.blocking_issue_codes


def test_eligible_chapter_must_allow_an_artifact_with_a_usable_claim() -> None:
    outline = _outline()
    for chapter in outline.chapter_plans:
        chapter.allowed_artifact_types = [ArtifactType.DECISION_MEMO]
    evidence = EvidenceItem(
        id="e1",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/docs",
        quote_or_summary="The implementation exposes a bounded mechanism.",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _context(evidence_items=[evidence]),
        artifacts=_artifacts_with_claim("claim-1", evidence_ids=["e1"]),
    )

    assert "CHAPTER_CLAIM_SOURCE_MISSING" in result.blocking_issue_codes
    assert "CHAPTER_REQUIRED_CLAIM_MISSING" not in result.blocking_issue_codes
    assert any(
        "decision_path" in item and "artifact" in item.casefold()
        for item in result.retry_feedback
    )


def test_each_eligible_chapter_can_select_the_same_evidence_backed_claim() -> None:
    outline = _outline()
    for chapter in outline.chapter_plans:
        chapter.allowed_artifact_types = [ArtifactType.RESEARCH_BRIEF]
        chapter.required_claim_ids = ["claim-1"]
    evidence = EvidenceItem(
        id="e1",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/docs",
        quote_or_summary="The implementation exposes a bounded mechanism.",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _context(evidence_items=[evidence]),
        artifacts=_artifacts_with_claim("claim-1", evidence_ids=["e1"]),
    )

    assert "CHAPTER_REQUIRED_CLAIM_MISSING" not in result.blocking_issue_codes


def test_supported_evidence_topic_can_be_used_and_an_unmarked_topic_cannot() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_evidence_topics = ["architecture", "unsupported topic"]

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "EVIDENCE_TOPIC_UNSUPPORTED" in result.blocking_issue_codes


def test_topic_present_only_in_task_or_repo_metadata_is_not_evidence() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_evidence_topics = ["architecture"]

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "EVIDENCE_TOPIC_UNSUPPORTED" in result.blocking_issue_codes


def test_evidence_linked_non_pending_claim_can_support_a_factual_topic() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_evidence_topics = ["bounded conclusion"]
    evidence = EvidenceItem(
        id="e1",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/docs",
        quote_or_summary="The source describes the observed implementation.",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _context(evidence_items=[evidence]),
        artifacts=_artifacts_with_claim(
            "claim-1", claim="bounded conclusion", evidence_ids=["e1"]
        ),
    )

    assert "EVIDENCE_TOPIC_UNSUPPORTED" not in result.blocking_issue_codes


def test_topic_cannot_combine_terms_from_separate_evidence_items() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_evidence_topics = ["model accuracy"]
    evidence_items = [
        EvidenceItem(
            id="e-model",
            task_id="task-1",
            source_type=SourceType.REPO_FILE,
            source_uri="repo://repo-a/model",
            quote_or_summary="model",
            strength=EvidenceStrength.STRONG,
            created_at=NOW,
        ),
        EvidenceItem(
            id="e-accuracy",
            task_id="task-1",
            source_type=SourceType.REPO_FILE,
            source_uri="repo://repo-a/metrics",
            quote_or_summary="accuracy",
            strength=EvidenceStrength.STRONG,
            created_at=NOW,
        ),
    ]

    result = ReaderReportOutlineFinalizer().finalize(
        outline, _context(evidence_items=evidence_items)
    )

    assert "EVIDENCE_TOPIC_UNSUPPORTED" in result.blocking_issue_codes


def test_single_evidence_item_can_cover_every_required_topic_term() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_evidence_topics = ["model accuracy"]
    evidence = EvidenceItem(
        id="e-model-accuracy",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/metrics",
        quote_or_summary="model accuracy",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )

    result = ReaderReportOutlineFinalizer().finalize(
        outline, _context(evidence_items=[evidence])
    )

    assert "EVIDENCE_TOPIC_UNSUPPORTED" not in result.blocking_issue_codes


def test_single_character_english_or_numeric_topic_is_not_a_token() -> None:
    for topic in ("x", "1"):
        outline = _outline()
        outline.chapter_plans[1].required_evidence_topics = [topic]
        evidence = EvidenceItem(
            id=f"e-single-{topic}",
            task_id="task-1",
            source_type=SourceType.REPO_FILE,
            source_uri=f"repo://repo-a/{topic}",
            quote_or_summary=topic,
            strength=EvidenceStrength.STRONG,
            created_at=NOW,
        )

        result = ReaderReportOutlineFinalizer().finalize(
            outline,
            _context(evidence_items=[evidence]),
        )

        assert "EVIDENCE_TOPIC_UNSUPPORTED" in result.blocking_issue_codes


def test_contiguous_chinese_evidence_phrase_supports_topic() -> None:
    outline = _chinese_outline()
    outline.chapter_plans[1].required_evidence_topics = ["文档检索"]
    evidence = EvidenceItem(
        id="e-chinese-retrieval",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/retrieval",
        quote_or_summary="系统通过向量索引完成文档检索并生成答案。",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )

    result = ReaderReportOutlineFinalizer().finalize(
        outline,
        _chinese_context(evidence_items=[evidence]),
    )

    assert "EVIDENCE_TOPIC_UNSUPPORTED" not in result.blocking_issue_codes


def test_reordered_or_unrelated_chinese_topic_remains_unsupported() -> None:
    evidence = EvidenceItem(
        id="e-chinese-vector-index",
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="repo://repo-a/retrieval",
        quote_or_summary="系统使用向量索引完成文档检索。",
        strength=EvidenceStrength.STRONG,
        created_at=NOW,
    )
    for unsupported_topic in ("索引向量", "图像分类"):
        outline = _chinese_outline()
        outline.chapter_plans[1].required_evidence_topics = [unsupported_topic]

        result = ReaderReportOutlineFinalizer().finalize(
            outline,
            _chinese_context(evidence_items=[evidence]),
        )

        assert "EVIDENCE_TOPIC_UNSUPPORTED" in result.blocking_issue_codes


def test_object_prefix_or_suffix_is_not_a_current_repository_match() -> None:
    outline = _outline().model_copy(
        update={"central_question": "How does repo-a-fork work?"}
    )

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "RESEARCH_OBJECT_MISMATCH" in result.blocking_issue_codes


def test_exact_bounded_repository_identifier_matches_central_question() -> None:
    outline = _outline().model_copy(
        update={"central_question": "How does example/repo-a, the baseline, work?"}
    )

    result = ReaderReportOutlineFinalizer().finalize(outline, _context())

    assert "RESEARCH_OBJECT_MISMATCH" not in result.blocking_issue_codes


def test_choose_best_prefers_concise_complete_outline_to_long_invalid_outline() -> None:
    concise_and_valid = _outline()
    long_but_invalid = _outline()
    long_but_invalid.chapter_plans[1].required_claim_ids = ["missing-claim"]
    long_but_invalid.chapter_plans[1].planned_examples = ["extra detail"] * 100

    result = ReaderReportOutlineFinalizer().choose_best(
        [long_but_invalid, concise_and_valid], _context()
    )

    assert result.outline == concise_and_valid
    assert result.retry_required is False


def test_known_required_claim_id_is_resolved_from_current_artifacts() -> None:
    outline = _outline()
    outline.chapter_plans[1].required_claim_ids = ["claim-1"]

    result = ReaderReportOutlineFinalizer().finalize(
        outline, _context(), artifacts=_artifacts_with_claim("claim-1")
    )

    assert "REQUIRED_CLAIM_MISSING" not in result.blocking_issue_codes
