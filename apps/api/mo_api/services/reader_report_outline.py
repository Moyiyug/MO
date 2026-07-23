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
_NON_SUBSTANTIVE_SECTIONS = {"conclusion", "limitations_and_references"}
_STOP_TOKENS = {
    "a", "an", "and", "are", "at", "be", "by", "can", "does", "for", "from", "how",
    "in", "is", "it", "of", "on", "or", "should", "the", "to", "what", "with",
    "explain", "compare", "evaluate", "identify", "understand", "teach", "study", "report",
    "reader", "chapter", "section", "question", "work",
}
_IDEA_GROUPS = {
    "mechanism": {
        "mechanism", "process", "causal", "architecture", "how", "机制", "原理", "流程",
    },
    "distinction": {
        "tradeoff", "trade", "comparison", "contrast", "distinction", "difference", "versus",
        "vs", "取舍", "对比", "区别",
    },
    "uncertainty": {
        "uncertainty", "unknown", "risk", "assumption", "caveat", "limitation", "pending",
        "gap", "不确定", "局限", "风险", "假设", "缺口",
    },
}


class OutlineFinalizationResult(BaseModel):
    outline: ReaderReportOutline
    score: float = Field(ge=0, le=100)
    blocking_issue_codes: list[str] = Field(default_factory=list)
    retry_feedback: list[str] = Field(default_factory=list)
    retry_required: bool


def _tokens(value: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN_RE.findall(value)
        if token.lower() not in _STOP_TOKENS and (len(token) > 1 or "\u4e00" <= token <= "\u9fff")
    }


def _compact(value: str) -> str:
    return "".join(_TOKEN_RE.findall(value.lower()))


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

        coverage_text = " ".join(
            part
            for chapter in chapters
            for part in (
                [chapter.purpose, *chapter.questions, *chapter.concepts, *chapter.required_ideas]
            )
        )
        coverage_terms = _tokens(coverage_text)
        if any(
            not (_tokens(objective) & coverage_terms)
            for objective in outline.learning_objectives
        ):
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

        supported_topics = self._supported_topic_terms(context, artifact_values)
        if any(
            not self._topic_supported(topic, supported_topics)
            and not self._topic_is_marked_gap(topic, outline.evidence_gap_summary)
            for chapter in chapters
            for topic in chapter.required_evidence_topics
        ):
            codes.append("EVIDENCE_TOPIC_UNSUPPORTED")

        codes = sorted(set(codes))
        return OutlineFinalizationResult(
            outline=outline,
            score=max(0.0, 100.0 - 10.0 * len(codes)),
            blocking_issue_codes=codes,
            retry_feedback=[self._feedback(code) for code in codes],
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

    @staticmethod
    def _has_required_ideas(required_ideas: list[str]) -> bool:
        terms = _tokens(" ".join(required_ideas))
        return all(terms & group for group in _IDEA_GROUPS.values())

    @staticmethod
    def _supported_topic_terms(
        context: ReportContext, artifacts: Iterable[ResearchArtifact]
    ) -> set[str]:
        evidence_by_id = {
            item.id: item
            for item in context.evidence_items
            if item.task_id == context.task.task_id
        }
        source_text = [
            " ".join(
                [
                    item.quote_or_summary,
                    item.source_uri,
                    item.locator or "",
                    item.source_type.value,
                    item.material_type.value if item.material_type else "",
                ]
            )
            for item in evidence_by_id.values()
        ]
        supported_terms = _tokens(" ".join(source_text))
        for artifact in artifacts:
            for claim in artifact.claims:
                if (
                    claim.label is not ClaimLabel.PENDING
                    and claim.evidence_ids
                    and set(claim.evidence_ids) <= evidence_by_id.keys()
                ):
                    supported_terms.update(_tokens(claim.claim))
        return supported_terms

    @staticmethod
    def _topic_supported(topic: str, supported_terms: set[str]) -> bool:
        topic_terms = _tokens(topic)
        return bool(topic_terms) and topic_terms <= supported_terms

    @staticmethod
    def _topic_is_marked_gap(topic: str, gaps: list[str]) -> bool:
        topic_terms = _tokens(topic)
        return bool(topic_terms) and any(topic_terms <= _tokens(gap) for gap in gaps)

    @staticmethod
    def _object_issue(outline: ReaderReportOutline, context: ReportContext) -> str | None:
        object_identifiers: set[str] = set()
        for card in context.repo_cards:
            object_identifiers.add(_compact(card.repo_name))
            object_identifiers.add(_compact(urlparse(card.repo_url).path.rsplit("/", 1)[-1]))
        for url in [*context.task.repo_urls, *context.task.paper_urls]:
            object_identifiers.add(_compact(urlparse(url).path.rsplit("/", 1)[-1].removesuffix(".pdf")))
        object_identifiers = {item for item in object_identifiers if len(item) >= 3}
        if not object_identifiers:
            return "RESEARCH_OBJECT_CONTEXT_INSUFFICIENT"
        question = _compact(outline.central_question)
        if any(identifier in question for identifier in object_identifiers):
            return None
        return "RESEARCH_OBJECT_MISMATCH"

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
            "EVIDENCE_TOPIC_UNSUPPORTED": "Support each factual topic with current artifacts or evidence, or mark it as an evidence gap.",
        }[code]
