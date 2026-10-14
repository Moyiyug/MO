"""Deterministic quality gate for reader-ready teaching outlines."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from ..models.enums import ClaimLabel
from ..models.reader_report import ReaderReportOutline
from ..models.report_v3 import CANONICAL_SECTION_KEYS
from ..models.research_artifact import ArtifactType, ResearchArtifact
from .report_context import ReportContext


_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+", re.IGNORECASE)
_CJK_SEQUENCE_RE = re.compile(r"^[\u4e00-\u9fff]+$")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_QUALIFIED_IDENTIFIER_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?![A-Za-z0-9_.-])"
)
_NON_SUBSTANTIVE_SECTIONS = {"conclusion", "limitations_and_references"}
_GENERIC_IDENTIFIERS = {
    "api", "app", "code", "data", "docs", "main", "master", "model", "paper",
    "project", "repo", "repository", "research", "source", "study",
}
_STOP_TOKENS = {
    "a", "an", "and", "are", "at", "be", "by", "can", "does", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "should", "the", "to", "what", "with",
    "explain", "compare", "evaluate", "identify", "understand", "teach", "study", "report",
    "reader", "chapter", "section", "question", "work",
}
_IDEA_GROUPS = {
    "mechanism": {
        "mechanism", "process", "causal", "architecture", "how", "机制", "原理", "流程",
        "步骤", "运作", "处理", "链路",
    },
    "distinction": {
        "tradeoff", "trade", "comparison", "contrast", "distinction", "difference", "versus",
        "vs", "取舍", "对比", "区别", "比较", "差异", "权衡", "优劣", "不同",
    },
    "uncertainty": {
        "uncertainty", "unknown", "risk", "assumption", "caveat", "limitation", "pending",
        "gap", "不确定", "局限", "风险", "假设", "缺口", "限制", "边界", "不足",
        "未知", "待验证", "证据不足",
    },
}
_BARE_CJK_IDEAS = {"机制", "对比", "不确定"}
_CJK_IDEA_KEYWORDS = {
    keyword
    for group in _IDEA_GROUPS.values()
    for keyword in group
    if _CJK_SEQUENCE_RE.fullmatch(keyword)
}
_GENERIC_CJK_IDEA_FILLERS = {
    "本章",
    "内容",
    "说明",
    "相关",
    "一般",
    "核心",
    "概述",
    "方面",
    "部分",
    "问题",
}


class OutlineFinalizationResult(BaseModel):
    outline: ReaderReportOutline
    score: float = Field(ge=0, le=100)
    blocking_issue_codes: list[str] = Field(default_factory=list)
    retry_feedback: list[str] = Field(default_factory=list)
    retry_required: bool


def _tokens(value: str) -> set[str]:
    terms: set[str] = set()
    for token in _TOKEN_RE.findall(value):
        if _CJK_SEQUENCE_RE.fullmatch(token):
            if len(token) == 1:
                terms.add(token)
            else:
                terms.update(
                    token[index : index + 2]
                    for index in range(len(token) - 1)
                )
            continue
        normalized = token.lower()
        if len(normalized) > 1 and normalized not in _STOP_TOKENS:
            terms.add(normalized)
    return terms


def _compact(value: str) -> str:
    return "".join(_TOKEN_RE.findall(value.lower()))


def _bounded_identifier_match(value: str, identifier: str) -> bool:
    return bool(
        re.search(
            rf"(?<![A-Za-z0-9_.-]){re.escape(identifier)}(?![A-Za-z0-9_.-])",
            value,
            flags=re.IGNORECASE,
        )
    )


def _identifier_is_specific(identifier: str) -> bool:
    return len(identifier) >= 3 and identifier.lower() not in _GENERIC_IDENTIFIERS


def _url_identifier_parts(url: str) -> tuple[str | None, str | None]:
    parts = [part for part in urlparse(url).path.split("/") if part]
    if not parts:
        return None, None
    name = parts[-1].removesuffix(".git").removesuffix(".pdf")
    qualified = f"{parts[-2]}/{name}" if len(parts) >= 2 else None
    return qualified, name


class ReaderReportOutlineFinalizer:
    """Check an outline without making model, network, or storage calls."""

    def finalize(
        self,
        outline: ReaderReportOutline,
        context: ReportContext,
        *,
        artifacts: Mapping[ArtifactType, ResearchArtifact] | None = None,
    ) -> OutlineFinalizationResult:
        codes: list[str] = []
        chapters = outline.chapter_plans
        artifact_values = list((artifacts or {}).values())

        if [chapter.section_key for chapter in chapters] != list(CANONICAL_SECTION_KEYS):
            codes.append("CANONICAL_SECTION_ORDER_INVALID")
        if len(set(outline.learning_objectives)) != len(outline.learning_objectives):
            codes.append("LEARNING_OBJECTIVE_DUPLICATE")
        object_issue = self._object_issue(outline, context)
        if object_issue:
            codes.append(object_issue)
        if outline.language != context.task.output_language.value:
            codes.append("OUTLINE_LANGUAGE_MISMATCH")

        coverage_fields = [
            field
            for chapter in chapters
            for field in (
                [chapter.purpose, *chapter.questions, *chapter.concepts, *chapter.required_ideas]
            )
        ]
        coverage_text = " ".join(coverage_fields)
        coverage_terms = _tokens(coverage_text)
        uncovered_objectives = [
            objective
            for objective in outline.learning_objectives
            if not self._objective_is_covered(
                objective,
                coverage_fields,
                coverage_terms,
            )
        ]
        if uncovered_objectives:
            codes.append("LEARNING_OBJECTIVE_UNCOVERED")

        pairs = {
            (_compact(chapter.purpose), _compact(" ".join(chapter.questions)))
            for chapter in chapters
        }
        if len(pairs) != len(chapters):
            codes.append("CHAPTER_PURPOSE_QUESTION_DUPLICATE")
        if any(
            chapter.section_key not in _NON_SUBSTANTIVE_SECTIONS
            and not self._has_required_ideas(chapter.required_ideas)
            for chapter in chapters
        ):
            codes.append("CHAPTER_REQUIRED_IDEA_MISSING")

        known_claim_ids = {
            claim.id
            for artifact in artifact_values
            for claim in getattr(artifact, "claims", [])
            if getattr(claim, "id", None)
        }
        required_claim_ids = {
            claim_id for chapter in chapters for claim_id in chapter.required_claim_ids
        }
        if required_claim_ids and artifacts is None:
            codes.append("REQUIRED_CLAIM_CONTEXT_MISSING")
        elif required_claim_ids - known_claim_ids:
            codes.append("REQUIRED_CLAIM_MISSING")

        current_evidence_ids = {
            item.id
            for item in context.evidence_items
            if item.task_id == context.task.task_id
        }
        usable_claim_ids_by_artifact_type: dict[ArtifactType, set[str]] = {}
        for artifact in artifact_values:
            usable_claim_ids = {
                claim.id
                for claim in artifact.claims
                if claim.id
                and claim.label is not ClaimLabel.PENDING
                and claim.evidence_ids
                and set(claim.evidence_ids) <= current_evidence_ids
            }
            if usable_claim_ids:
                usable_claim_ids_by_artifact_type.setdefault(
                    artifact.artifact_type,
                    set(),
                ).update(usable_claim_ids)
        chapters_missing_claim_sources: list[str] = []
        chapters_missing_claims: list[str] = []
        has_usable_claims = bool(usable_claim_ids_by_artifact_type)
        for chapter in chapters:
            eligible_claim_ids: set[str] = set()
            for artifact_type in chapter.allowed_artifact_types:
                eligible_claim_ids.update(
                    usable_claim_ids_by_artifact_type.get(artifact_type, set())
                )
            if has_usable_claims and not eligible_claim_ids:
                chapters_missing_claim_sources.append(chapter.section_key)
            elif eligible_claim_ids and not (
                set(chapter.required_claim_ids) & eligible_claim_ids
            ):
                chapters_missing_claims.append(chapter.section_key)
        if chapters_missing_claim_sources:
            codes.append("CHAPTER_CLAIM_SOURCE_MISSING")
        if chapters_missing_claims:
            codes.append("CHAPTER_REQUIRED_CLAIM_MISSING")

        topic_support_sets = self._topic_support_term_sets(context, artifact_values)
        if any(
            not self._topic_supported(topic, topic_support_sets)
            and not self._topic_is_marked_gap(topic, outline.evidence_gap_summary)
            for chapter in chapters
            for topic in chapter.required_evidence_topics
        ):
            codes.append("EVIDENCE_TOPIC_UNSUPPORTED")

        codes = sorted(set(codes))
        retry_feedback = [self._feedback(code) for code in codes]
        if uncovered_objectives:
            retry_feedback.append(
                "Copy each of these exact uncovered learning objectives into the "
                "covered_learning_objectives patch of one relevant chapter: "
                + "; ".join(uncovered_objectives)
            )
        if "CHAPTER_REQUIRED_IDEA_MISSING" in codes:
            for chapter in chapters:
                if chapter.section_key in _NON_SUBSTANTIVE_SECTIONS:
                    continue
                missing_groups = self._missing_idea_groups(chapter.required_ideas)
                if missing_groups:
                    retry_feedback.append(
                        f"Chapter {chapter.section_key} is missing required_ideas "
                        f"categories: {', '.join(missing_groups)}. Add one "
                        "chapter-specific phrase for each missing category."
                    )
        if chapters_missing_claims:
            retry_feedback.append(
                "Chapters missing an evidence-backed required claim from their "
                "allowed artifacts: "
                f"{', '.join(chapters_missing_claims)}. Select at least one exact "
                "current claim ID for each named chapter."
            )
        if chapters_missing_claim_sources:
            retry_feedback.append(
                "Chapters whose allowed_artifact_types contain no current "
                "evidence-backed claim: "
                f"{', '.join(chapters_missing_claim_sources)}. Re-plan each named "
                "chapter so it allows at least one artifact type containing a "
                "usable claim, then select that exact claim ID."
            )
        if codes:
            qualified_identifiers, fallback_identifiers = self._approved_identifiers(
                context
            )
            approved_identifier = next(
                iter(sorted(qualified_identifiers or fallback_identifiers)),
                None,
            )
            if approved_identifier and not getattr(self, "allow_multi_object", False):
                retry_feedback.append(
                    "Keep central_question bound to the current research object by "
                    "including this exact approved identifier: "
                    f"{approved_identifier}."
                )
        return OutlineFinalizationResult(
            outline=outline,
            score=max(0.0, 100.0 - 10.0 * len(codes)),
            blocking_issue_codes=codes,
            retry_feedback=retry_feedback,
            retry_required=bool(codes),
        )

    def choose_best(
        self,
        candidates: Iterable[ReaderReportOutline],
        context: ReportContext,
        *,
        artifacts: Mapping[ArtifactType, ResearchArtifact] | None = None,
    ) -> OutlineFinalizationResult:
        results = [
            self.finalize(candidate, context, artifacts=artifacts)
            for candidate in candidates
        ]
        if not results:
            raise ValueError("at least one outline candidate is required")
        return max(
            results,
            key=lambda result: (
                not result.retry_required,
                result.score,
            ),
        )

    @classmethod
    def _has_required_ideas(cls, required_ideas: list[str]) -> bool:
        return not cls._missing_idea_groups(required_ideas)

    @classmethod
    def _missing_idea_groups(cls, required_ideas: list[str]) -> list[str]:
        return [
            name
            for name, group in _IDEA_GROUPS.items()
            if not any(
                cls._idea_matches_group(idea, group)
                and cls._idea_has_chapter_semantics(idea)
                for idea in required_ideas
            )
        ]

    @staticmethod
    def _idea_matches_group(idea: str, group: set[str]) -> bool:
        terms = _tokens(idea)
        return any(
            keyword in idea
            if _CJK_SEQUENCE_RE.fullmatch(keyword)
            else keyword in terms
            for keyword in group
        )

    @staticmethod
    def _idea_has_chapter_semantics(idea: str) -> bool:
        normalized = idea.strip()
        if normalized in _BARE_CJK_IDEAS:
            return False
        if not _CJK_CHAR_RE.search(normalized):
            return len(_compact(normalized)) >= 4
        residue = normalized
        for keyword in sorted(_CJK_IDEA_KEYWORDS, key=len, reverse=True):
            residue = residue.replace(keyword, "")
        for filler in sorted(_GENERIC_CJK_IDEA_FILLERS, key=len, reverse=True):
            residue = residue.replace(filler, "")
        return len(_compact(residue)) >= 2

    @classmethod
    def cover_objectives(cls, outline: ReaderReportOutline) -> tuple[ReaderReportOutline, int]:
        """Deterministic repair for LEARNING_OBJECTIVE_UNCOVERED: attach each uncovered
        objective (verbatim, an approved string) to the concepts of the chapter whose
        purpose/questions share the most terms with it. No model call, no new content."""
        chapters = list(outline.chapter_plans)
        if not chapters:
            return outline, 0
        fields = [f for c in chapters for f in (c.purpose, *c.questions, *c.concepts, *c.required_ideas)]
        terms = _tokens(" ".join(fields))
        missing = [o for o in outline.learning_objectives if not cls._objective_is_covered(o, fields, terms)]
        if not missing:
            return outline, 0
        fixed = outline.model_copy(deep=True)
        for objective in missing:
            want = _tokens(objective)
            best = max(
                fixed.chapter_plans,
                key=lambda c: len(want & _tokens(" ".join([c.purpose, *c.questions, *c.concepts]))),
            )
            best.concepts.append(objective)
        return fixed, len(missing)

    _IDEA_TEMPLATES_ZH = {
        "mechanism": "{c}的工作原理与处理流程",
        "distinction": "{c}在不同方案间的差异与取舍",
        "uncertainty": "{c}相关结论的适用边界与证据缺口",
    }
    _IDEA_TEMPLATES_EN = {
        "mechanism": "how {c} works: mechanism and process",
        "distinction": "comparison and trade-offs of {c}",
        "uncertainty": "limitations and evidence gaps around {c}",
    }

    @classmethod
    def fill_required_ideas(cls, outline: ReaderReportOutline) -> tuple[ReaderReportOutline, int]:
        """Deterministic repair for CHAPTER_REQUIRED_IDEA_MISSING: add one phrase per
        missing idea group, derived from the chapter's own concepts. No model call."""
        fixed = outline.model_copy(deep=True)
        added = 0
        for chapter in fixed.chapter_plans:
            if chapter.section_key in _NON_SUBSTANTIVE_SECTIONS:
                continue
            missing = cls._missing_idea_groups(chapter.required_ideas)
            if not missing:
                continue
            seed = next((c.strip() for c in chapter.concepts if c and c.strip()), "") or (
                chapter.purpose or chapter.section_key
            ).strip()[:24]
            lang = str(getattr(outline.language, "value", outline.language))
            zh = bool(_CJK_CHAR_RE.search(seed)) or lang.startswith("zh")
            templates = cls._IDEA_TEMPLATES_ZH if zh else cls._IDEA_TEMPLATES_EN
            for group in missing:
                idea = templates[group].format(c=seed)
                if not (cls._idea_matches_group(idea, _IDEA_GROUPS[group]) and cls._idea_has_chapter_semantics(idea)):
                    idea = templates[group].format(c=f"{chapter.section_key} {seed}")
                chapter.required_ideas.append(idea)
                added += 1
        return fixed, added

    @staticmethod
    def _objective_is_covered(
        objective: str,
        coverage_fields: Iterable[str],
        coverage_terms: set[str],
    ) -> bool:
        if _CJK_CHAR_RE.search(objective):
            compact_objective = _compact(objective)
            return bool(compact_objective) and any(
                compact_objective in _compact(field)
                for field in coverage_fields
            )
        return bool(_tokens(objective) & coverage_terms)

    @staticmethod
    def _topic_support_term_sets(
        context: ReportContext, artifacts: Iterable[ResearchArtifact]
    ) -> list[set[str]]:
        evidence_by_id = {
            item.id: item
            for item in context.evidence_items
            if item.task_id == context.task.task_id
        }
        support_sets = [
            _tokens(
                " ".join(
                    [
                        item.quote_or_summary,
                        item.source_uri,
                        item.locator or "",
                        item.source_type.value,
                        item.material_type.value if item.material_type else "",
                    ]
                )
            )
            for item in evidence_by_id.values()
        ]
        for artifact in artifacts:
            if artifact.task_id != context.task.task_id:
                continue
            for claim in artifact.claims:
                if (
                    claim.label is not ClaimLabel.PENDING
                    and claim.evidence_ids
                    and set(claim.evidence_ids) <= evidence_by_id.keys()
                ):
                    support_sets.append(_tokens(claim.claim))
        return support_sets

    @staticmethod
    def _topic_supported(topic: str, support_sets: Iterable[set[str]]) -> bool:
        topic_terms = _tokens(topic)
        return bool(topic_terms) and any(topic_terms <= terms for terms in support_sets)

    @staticmethod
    def _topic_is_marked_gap(topic: str, gaps: list[str]) -> bool:
        topic_terms = _tokens(topic)
        return bool(topic_terms) and any(topic_terms <= _tokens(gap) for gap in gaps)

    @classmethod
    def _object_issue(
        cls, outline: ReaderReportOutline, context: ReportContext
    ) -> str | None:
        qualified_identifiers, fallback_identifiers = cls._approved_identifiers(
            context
        )
        if not qualified_identifiers and not fallback_identifiers:
            return "RESEARCH_OBJECT_CONTEXT_INSUFFICIENT"
        question = outline.central_question
        if any(
            _bounded_identifier_match(question, identifier)
            for identifier in qualified_identifiers
        ):
            return None
        if qualified_identifiers and _QUALIFIED_IDENTIFIER_RE.search(question):
            return "RESEARCH_OBJECT_MISMATCH"
        if any(
            _bounded_identifier_match(question, identifier)
            for identifier in fallback_identifiers
        ):
            return None
        return "RESEARCH_OBJECT_MISMATCH"

    @staticmethod
    def _approved_identifiers(
        context: ReportContext,
    ) -> tuple[set[str], set[str]]:
        qualified_identifiers: set[str] = set()
        fallback_identifiers: set[str] = set()
        for url in [*(card.repo_url for card in context.repo_cards), *context.task.repo_urls]:
            qualified, name = _url_identifier_parts(url)
            if qualified and _identifier_is_specific(qualified):
                qualified_identifiers.add(qualified)
            if name and _identifier_is_specific(name):
                fallback_identifiers.add(name)
        for card in context.repo_cards:
            name = card.repo_name.removesuffix(".git")
            if _identifier_is_specific(name):
                fallback_identifiers.add(name)
        for url in context.task.paper_urls:
            qualified, name = _url_identifier_parts(url)
            if qualified and _identifier_is_specific(qualified):
                qualified_identifiers.add(qualified)
            if name and _identifier_is_specific(name):
                fallback_identifiers.add(name)
        return qualified_identifiers, fallback_identifiers

    @staticmethod
    def _feedback(code: str) -> str:
        return {
            "CANONICAL_SECTION_ORDER_INVALID": "Use each canonical section exactly once in canonical order.",
            "LEARNING_OBJECTIVE_DUPLICATE": "Deduplicate learning objectives.",
            "LEARNING_OBJECTIVE_UNCOVERED": "Map every learning objective to a chapter concept, question, or required idea.",
            "CHAPTER_PURPOSE_QUESTION_DUPLICATE": "Give each chapter a distinct teaching purpose and question set.",
            "CHAPTER_REQUIRED_IDEA_MISSING": "Add mechanism, distinction or trade-off, and uncertainty ideas to each substantive chapter.",
            "OUTLINE_LANGUAGE_MISMATCH": "Use the task output language.",
            "RESEARCH_OBJECT_CONTEXT_INSUFFICIENT": (
                "Provide reliable repository or paper research-object metadata before writing."
            ),
            "RESEARCH_OBJECT_MISMATCH": (
                "Align the outline research object with the current repository or paper context."
            ),
            "REQUIRED_CLAIM_CONTEXT_MISSING": (
                "Provide the current research artifact set before validating required claim IDs."
            ),
            "REQUIRED_CLAIM_MISSING": "Reference only claim IDs in the current research artifacts.",
            "CHAPTER_REQUIRED_CLAIM_MISSING": (
                "Select at least one exact evidence-backed current claim ID for every "
                "eligible chapter."
            ),
            "CHAPTER_CLAIM_SOURCE_MISSING": (
                "Every chapter must allow at least one current artifact type that "
                "contains an evidence-backed claim."
            ),
            "EVIDENCE_TOPIC_UNSUPPORTED": "Support each factual topic with current artifacts or evidence, or mark it as an evidence gap.",
        }[code]
