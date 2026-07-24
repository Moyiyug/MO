"""Deterministic validation for reader-ready report narrative stages."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Mapping, Sequence

from ..models.enums import ClaimLabel, OutputLanguage, SourceType
from ..models.evidence import EvidenceItem, ReportClaim
from ..models.reader_report import (
    GroundingReview,
    NarrativeSectionDraft,
    PedagogyReview,
    ReaderReportOutline,
    ReviewSeverity,
    SectionEvidencePacket,
)
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    CanonicalSectionKey,
    ReportConclusionStatus,
    ReportSnapshot,
)
from ..models.research_artifact import (
    ArtifactType,
    DecisionMemoPayload,
    EvidenceMapPayload,
    ResearchArtifact,
)
from .artifact_validation import ValidationIssue
from .reader_report_evidence import SectionEvidencePacketBuilder


PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD = 1
PEDAGOGY_REPEATED_REGENERATION_THRESHOLD = 2

_TOKEN_RE = re.compile(r"[a-z][a-z0-9_-]*|[\u4e00-\u9fff]+", re.IGNORECASE)
_NUMBER_RE = re.compile(
    r"(?<![\w.])"
    r"(?:v\d+(?:\.\d+){1,}|"
    r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:e[-+]?\d+)?)"
    r"(?![\w.])",
    re.IGNORECASE,
)
_UUID_RE = re.compile(
    r"(?<![0-9a-f])"
    r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
    r"|[0-9a-f]{32})"
    r"(?![0-9a-f])",
    re.IGNORECASE,
)
_INTERNAL_ASSIGNMENT_RE = re.compile(
    r"[\"']?\b(?:task_id|artifact_id|evidence_ids?|claim_id|source_fingerprint|"
    r"model_profile_id|supersedes_id|idempotency_key|schema_version)\b[\"']?"
    r"\s*[:=]\s*[\"']?[A-Za-z0-9_./:-]+",
    re.IGNORECASE,
)
_RUNTIME_VERB_RE = re.compile(
    r"\b(?:ran|executed|measured|observed|achieved|passed|failed|conducted|completed)\b"
    r"|(?:运行|执行|测量|观察|实现|通过|失败|开展|完成)",
    re.IGNORECASE,
)
_SELF_RUNTIME_RE = re.compile(
    r"\b(?:we|our|locally|local|this task|this study|mo)\b"
    r"|(?:我们|本任务|本研究|本地)",
    re.IGNORECASE,
)
_SOURCE_ATTRIBUTION_RE = re.compile(
    r"\b(?:paper|repository|repo|study|authors?|source|documentation|readme)\b"
    r"|(?:论文|仓库|研究|作者|来源|文档)",
    re.IGNORECASE,
)
_PROPOSED_RE = re.compile(
    r"\b(?:will|would|should|could|may|might|plan(?:ned)?|propos(?:e|ed))\b"
    r"|(?:计划|拟议|将|应当|可以|可能)",
    re.IGNORECASE,
)
_COMPLETED_EXPERIMENT_RE = re.compile(
    r"\b(?:was|were|has been|have been)?\s*(?:completed|conducted)\b"
    r"|\bresults?\s+(?:showed|demonstrated|confirmed)\b"
    r"|(?:实验|试验)(?:已经|已)?(?:完成|执行|开展)"
    r"|结果(?:显示|表明|证实)",
    re.IGNORECASE,
)
_FACTUAL_ASSERTION_RE = re.compile(
    r"\b(?:is|are|was|were|has|have|supports?|outperforms?|documents?|"
    r"reports?|shows?|demonstrates?|confirms?|requires?|improves?|reduces?)\b"
    r"|(?:是|支持|优于|记录|报告|显示|表明|证实|需要|提升|降低)",
    re.IGNORECASE,
)
_SAFE_TEACHING_RE = re.compile(
    r"^(?:consider|compare|imagine|suppose|use|ask|check|examine|"
    r"for example|例如|假设|考虑|比较|请|使用|检查)\b",
    re.IGNORECASE,
)
_SAFE_STRUCTURE_RE = re.compile(
    r"^(?:this section|this chapter|本节|本章)\b",
    re.IGNORECASE,
)
_SAFE_BOUNDARY_RE = re.compile(
    r"\b(?:limited to|remains uncertain|is insufficient|unknown|"
    r"must not|do not|is not a completed run)\b"
    r"|(?:仅限于|仍不确定|证据不足|未知|不得|不要|并非已完成运行)",
    re.IGNORECASE,
)
_STOP_TOKENS = {
    "a",
    "an",
    "and",
    "are",
    "be",
    "behave",
    "does",
    "for",
    "how",
    "is",
    "of",
    "scope",
    "should",
    "the",
    "to",
}
_GENERIC_CONDITIONS = {"", "default", "general", "all", "all cases", "any case"}


def _tokens(value: str) -> set[str]:
    return {
        token.lower()
        for token in _TOKEN_RE.findall(value)
        if token.lower() not in _STOP_TOKENS
    }


def _issue(
    code: str,
    message: str,
    *,
    blocking: bool = True,
    field: str | None = None,
    claim_id: str | None = None,
    evidence_id: str | None = None,
    section_key: CanonicalSectionKey | None = None,
    regeneration_target: CanonicalSectionKey | None = None,
) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message=message,
        blocking=blocking,
        field=field,
        claim_id=claim_id,
        evidence_id=evidence_id,
        section_key=section_key,
        regeneration_target=regeneration_target,
    )


def _packet_map(
    packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
    | Sequence[SectionEvidencePacket],
) -> dict[CanonicalSectionKey, SectionEvidencePacket]:
    if isinstance(packets, Mapping):
        return dict(packets)
    return {packet.section_key: packet for packet in packets}


def _draft_map(
    drafts: Sequence[NarrativeSectionDraft],
) -> dict[CanonicalSectionKey, NarrativeSectionDraft]:
    return {draft.section_key: draft for draft in drafts}


def _draft_text_fields(
    draft: NarrativeSectionDraft,
) -> list[tuple[str, str]]:
    fields = [
        ("title", draft.title),
        ("lead", draft.lead),
        *(
            (f"paragraphs.{paragraph.anchor}", paragraph.text)
            for paragraph in draft.paragraphs
        ),
        *(
            (f"teaching_examples.{index}", value)
            for index, value in enumerate(draft.teaching_examples)
        ),
        *(
            (f"misconception_corrections.{index}", value)
            for index, value in enumerate(draft.misconception_corrections)
        ),
        *(
            (f"project_implications.{index}", value)
            for index, value in enumerate(draft.project_implications)
        ),
        *(
            (f"limitations.{index}", value)
            for index, value in enumerate(draft.limitations)
        ),
        *(
            (f"follow_up_questions.{index}", value)
            for index, value in enumerate(draft.follow_up_questions)
        ),
    ]
    return [(field, value) for field, value in fields if value]


def _sentences(value: str) -> list[str]:
    return [
        item.strip()
        for item in re.split(r"(?<=[.!?。！？])(?:\s+|(?=[^\s]))", value)
        if item.strip()
    ]


def _normalized_phrase(value: str) -> str:
    return " ".join(token.casefold() for token in _TOKEN_RE.findall(value))


def _is_explicit_safe_narrative(field: str, sentence: str) -> bool:
    stripped = sentence.strip()
    carries_claim_signal = bool(
        _NUMBER_RE.search(stripped)
        or _RUNTIME_VERB_RE.search(stripped)
        or _FACTUAL_ASSERTION_RE.search(stripped)
    )
    if (
        field == "lead"
        and _SAFE_STRUCTURE_RE.search(stripped)
        and not carries_claim_signal
    ):
        return True
    if stripped.endswith(("?", "？")):
        return True
    if _SAFE_TEACHING_RE.search(stripped) and not carries_claim_signal:
        return True
    return bool(
        (
            field.startswith("limitations.")
            or field.startswith("misconception_corrections.")
        )
        and _SAFE_BOUNDARY_RE.search(stripped)
    )


def _requires_claim_anchor(field: str, sentence: str) -> bool:
    if _is_explicit_safe_narrative(field, sentence):
        return False
    return bool(
        _NUMBER_RE.search(sentence)
        or _RUNTIME_VERB_RE.search(sentence)
        or _FACTUAL_ASSERTION_RE.search(sentence)
    )


def _claim_index(
    artifacts: Mapping[ArtifactType, ResearchArtifact],
) -> dict[str, ReportClaim]:
    claims = [
        claim
        for artifact in artifacts.values()
        for claim in artifact.claims
    ]
    counts = Counter(claim.id for claim in claims)
    return {
        claim.id: claim
        for claim in claims
        if counts[claim.id] == 1
    }


def _anchor_signature(section_key: str, anchor) -> tuple:
    return (
        section_key,
        anchor.paragraph_anchor,
        anchor.sentence_index,
        anchor.claim_id,
        tuple(sorted(anchor.evidence_ids)),
        anchor.label.value,
        anchor.relationship.value,
        anchor.requires_user_review,
    )


class ReaderReportValidator:
    def validate(
        self,
        *,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
        | Sequence[SectionEvidencePacket],
        drafts: Sequence[NarrativeSectionDraft],
        reviews: Sequence[GroundingReview | PedagogyReview],
        edited_drafts: Sequence[NarrativeSectionDraft],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
        output_language: OutputLanguage,
        snapshot: ReportSnapshot | None = None,
    ) -> list[ValidationIssue]:
        language = OutputLanguage(output_language)
        packet_by_section = _packet_map(packets)
        claims = _claim_index(artifacts)
        evidence_by_id = {item.id: item for item in evidence_items}
        task_ids = {artifact.task_id for artifact in artifacts.values()}
        task_id = next(iter(task_ids), None)

        issues: list[ValidationIssue] = []
        issues.extend(
            self._validate_packet_integrity(
                outline=outline,
                packets=packets,
                artifacts=artifacts,
                task_id=task_id,
            )
        )
        issues.extend(
            self._validate_research_object(outline, packet_by_section)
        )
        issues.extend(
            self._validate_narrative_completeness(drafts, edited_drafts)
        )
        invalid_anchor_signatures: set[tuple] = set()
        for stage_name, stage_drafts in (
            ("drafts", drafts),
            ("edited_drafts", edited_drafts),
        ):
            stage_issues, stage_invalid = self._validate_claim_anchors(
                stage_name=stage_name,
                drafts=stage_drafts,
                packets=packet_by_section,
                claims=claims,
                evidence_by_id=evidence_by_id,
                task_id=task_id,
                artifact_task_ids=task_ids,
            )
            issues.extend(stage_issues)
            invalid_anchor_signatures.update(stage_invalid)
        issues.extend(
            self._validate_editor_integrity(
                drafts,
                edited_drafts,
                invalid_anchor_signatures,
            )
        )
        issues.extend(
            self._validate_report_owned_prose(
                edited_drafts,
                packet_by_section,
                evidence_by_id,
                task_id=task_id,
                output_language=language,
            )
        )
        grounding_reviews = [
            review for review in reviews if isinstance(review, GroundingReview)
        ]
        issues.extend(self._validate_grounding_reviews(grounding_reviews))
        for review in reviews:
            if isinstance(review, PedagogyReview):
                issues.extend(self.validate_pedagogy(review, edited_drafts))

        if (
            outline.language != language.value
            or (
                snapshot is not None
                and snapshot.output_language != language
            )
        ):
            issues.append(
                _issue(
                    "REPORT_LANGUAGE_MISMATCH",
                    "Outline or snapshot language does not match the requested output language.",
                    field="output_language",
                )
            )

        conclusion_anchor_invalid = any(
            signature[0] == "conclusion"
            for signature in invalid_anchor_signatures
        )
        if not conclusion_anchor_invalid:
            derived_status = self.derive_conclusion_status(
                edited_drafts=edited_drafts,
                artifacts=artifacts,
                evidence_items=evidence_items,
            )
            declared_statuses = {outline.expected_conclusion_status}
            if snapshot is not None and snapshot.conclusion_status is not None:
                declared_statuses.add(snapshot.conclusion_status)
            if declared_statuses != {derived_status}:
                issues.append(
                    _issue(
                        "CONCLUSION_STATUS_MISMATCH",
                        "The declared conclusion status does not match the evidence-controlled status.",
                        field="conclusion_status",
                    )
                )
        return self._deduplicate(issues)

    def validate_pedagogy(
        self,
        review: PedagogyReview,
        drafts: Sequence[NarrativeSectionDraft],
    ) -> list[ValidationIssue]:
        del drafts  # The review carries machine-readable section/paragraph locations.
        counts = Counter(
            (item.section_key, item.issue_code)
            for item in review.issues
        )
        issues: list[ValidationIssue] = []
        for item in review.issues:
            targeted = (
                item.severity is ReviewSeverity.CRITICAL
                and PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD <= 1
            ) or (
                counts[(item.section_key, item.issue_code)]
                >= PEDAGOGY_REPEATED_REGENERATION_THRESHOLD
            )
            field = (
                f"{item.section_key}.targeted_regeneration"
                if targeted
                else (
                    f"{item.section_key}.{item.paragraph_anchor}"
                    if item.paragraph_anchor
                    else str(item.section_key)
                )
            )
            issues.append(
                _issue(
                    item.issue_code,
                    item.message,
                    blocking=False,
                    field=field,
                    section_key=item.section_key,
                    regeneration_target=(
                        item.section_key if targeted else None
                    ),
                )
            )
        return self._deduplicate(issues)

    @staticmethod
    def _validate_packet_integrity(
        *,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
        | Sequence[SectionEvidencePacket],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        task_id: str | None,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        values = list(packets.values()) if isinstance(packets, Mapping) else list(packets)
        section_keys = [packet.section_key for packet in values]
        if (
            len(values) != len(CANONICAL_SECTION_KEYS)
            or set(section_keys) != set(CANONICAL_SECTION_KEYS)
        ):
            issues.append(
                _issue(
                    "NARRATIVE_GENERATION_INCOMPLETE",
                    "Evidence packets must contain each canonical section exactly once.",
                    field="packets",
                )
            )
        if isinstance(packets, Mapping) and any(
            key != packet.section_key for key, packet in packets.items()
        ):
            issues.append(
                _issue(
                    "NARRATIVE_GENERATION_INCOMPLETE",
                    "Evidence packet mapping keys must equal packet section keys.",
                    field="packets.mapping",
                )
            )

        chapter_by_section = {
            chapter.section_key: chapter for chapter in outline.chapter_plans
        }
        for packet in values:
            field = f"packets.{packet.section_key}"
            chapter = chapter_by_section.get(packet.section_key)
            if chapter is None or task_id is None or packet.task_id != task_id:
                issues.append(
                    _issue(
                        "NARRATIVE_GENERATION_INCOMPLETE",
                        "Evidence packet task or chapter context is invalid.",
                        field=field,
                        section_key=packet.section_key,
                    )
                )
                continue
            expected_provenance = {
                (
                    artifact.artifact_type,
                    artifact.id,
                    artifact.version,
                    artifact.provenance.source_fingerprint,
                )
                for artifact in artifacts.values()
                if artifact.artifact_type in chapter.allowed_artifact_types
            }
            actual_provenance = {
                (
                    item.artifact_type,
                    item.artifact_id,
                    item.version,
                    item.source_fingerprint,
                )
                for item in packet.artifact_provenance
            }
            expected_fingerprint = SectionEvidencePacketBuilder._fingerprint(
                task_id=packet.task_id,
                chapter_plan=chapter,
                research_question=packet.research_question,
                scope=packet.scope,
                evidence=packet.evidence,
                support=packet.support_relationships,
                contradiction=packet.contradiction_relationships,
                gaps=packet.gap_relationships,
                numeric=packet.allowed_numeric_observations,
                forbidden=packet.forbidden_claims,
                provenance=packet.artifact_provenance,
            )
            if (
                actual_provenance != expected_provenance
                or packet.fingerprint != expected_fingerprint
            ):
                issues.append(
                    _issue(
                        "NARRATIVE_GENERATION_INCOMPLETE",
                        "Evidence packet provenance or fingerprint is stale.",
                        field=field,
                        section_key=packet.section_key,
                    )
                )
        return issues

    @staticmethod
    def _validate_research_object(
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
    ) -> list[ValidationIssue]:
        packet_questions = {
            packet.research_question.strip()
            for packet in packets.values()
            if packet.research_question.strip()
        }
        if not packet_questions:
            return [
                _issue(
                    "RESEARCH_OBJECT_MISMATCH",
                    "Narrative packets do not provide a research object.",
                    field="outline.central_question",
                )
            ]
        central_question = outline.central_question.strip()
        exact_question = any(
            central_question.casefold() == question.casefold()
            for question in packet_questions
        )
        primary_objects = {
            packet.scope[0].strip()
            for packet in packets.values()
            if packet.scope and packet.scope[0].strip()
        }
        object_mentioned = any(
            re.search(
                rf"(?<![\w-]){re.escape(research_object)}(?![\w-])",
                central_question,
                re.IGNORECASE,
            )
            for research_object in primary_objects
        )
        supported = exact_question or object_mentioned
        if supported:
            return []
        return [
            _issue(
                "RESEARCH_OBJECT_MISMATCH",
                "The outline research object does not match the section evidence packets.",
                field="outline.central_question",
            )
        ]

    @staticmethod
    def _validate_narrative_completeness(
        drafts: Sequence[NarrativeSectionDraft],
        edited_drafts: Sequence[NarrativeSectionDraft],
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        expected = set(CANONICAL_SECTION_KEYS)
        for stage_name, values in (
            ("drafts", drafts),
            ("edited_drafts", edited_drafts),
        ):
            keys = [draft.section_key for draft in values]
            missing = expected - set(keys)
            if missing:
                issues.append(
                    _issue(
                        "NARRATIVE_SECTION_MISSING",
                        "One or more canonical narrative sections are missing.",
                        field=stage_name,
                    )
                )
            if len(keys) != len(set(keys)) or any(
                not draft.lead.strip()
                or not draft.paragraphs
                or any(not paragraph.text.strip() for paragraph in draft.paragraphs)
                for draft in values
            ):
                issues.append(
                    _issue(
                        "NARRATIVE_GENERATION_INCOMPLETE",
                        "Narrative generation produced duplicate or empty section content.",
                        field=stage_name,
                    )
                )
        return issues

    @staticmethod
    def _validate_claim_anchors(
        *,
        stage_name: str,
        drafts: Sequence[NarrativeSectionDraft],
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        claims: Mapping[str, ReportClaim],
        evidence_by_id: Mapping[str, EvidenceItem],
        task_id: str | None,
        artifact_task_ids: set[str],
    ) -> tuple[list[ValidationIssue], set[tuple]]:
        issues: list[ValidationIssue] = []
        invalid_signatures: set[tuple] = set()
        task_context_valid = (
            task_id is not None
            and len(artifact_task_ids) == 1
        )
        for draft in drafts:
            packet = packets.get(draft.section_key)
            paragraph_by_anchor = {
                paragraph.anchor: paragraph
                for paragraph in draft.paragraphs
            }
            packet_evidence_ids = (
                {item.evidence_id for item in packet.evidence}
                if packet is not None
                else set()
            )
            packet_evidence_by_id = (
                {item.evidence_id: item for item in packet.evidence}
                if packet is not None
                else {}
            )
            relationships = packet.relationships if packet is not None else []
            for anchor in draft.claim_anchors:
                signature = _anchor_signature(draft.section_key, anchor)
                claim = claims.get(anchor.claim_id)
                linked_items = [
                    evidence_by_id.get(evidence_id)
                    for evidence_id in anchor.evidence_ids
                ]
                packet_projection_matches = all(
                    (projected := packet_evidence_by_id.get(evidence_id)) is not None
                    and (source := evidence_by_id.get(evidence_id)) is not None
                    and projected.source_type is source.source_type
                    and projected.source_uri == source.source_uri
                    and projected.locator == source.locator
                    and projected.quote_or_summary == source.quote_or_summary
                    for evidence_id in anchor.evidence_ids
                )
                relationship_matches = any(
                    relationship.claim_id == anchor.claim_id
                    and relationship.relationship is anchor.relationship
                    and set(relationship.evidence_ids) == set(anchor.evidence_ids)
                    for relationship in relationships
                )
                pending_relationship_matches = (
                    anchor.relationship.value == "gap"
                    and (
                        any(
                            relationship.relationship.value == "gap"
                            and relationship.claim_id == anchor.claim_id
                            for relationship in relationships
                        )
                        or any(
                            forbidden.claim_id == anchor.claim_id
                            for forbidden in (
                                packet.forbidden_claims if packet is not None else []
                            )
                        )
                    )
                )
                paragraph = paragraph_by_anchor.get(anchor.paragraph_anchor)
                sentence_count = (
                    len(_sentences(paragraph.text))
                    if paragraph is not None
                    else 0
                )
                valid = (
                    task_context_valid
                    and packet is not None
                    and packet.task_id == task_id
                    and claim is not None
                    and anchor.label is claim.label
                    and anchor.requires_user_review is claim.requires_user_review
                    and set(anchor.evidence_ids) == set(claim.evidence_ids)
                    and all(item is not None for item in linked_items)
                    and all(item.task_id == task_id for item in linked_items if item)
                    and set(anchor.evidence_ids) <= packet_evidence_ids
                    and packet_projection_matches
                    and anchor.sentence_index < sentence_count
                    and (
                        (
                            anchor.label is ClaimLabel.PENDING
                            and pending_relationship_matches
                        )
                        or (
                            anchor.label is not ClaimLabel.PENDING
                            and relationship_matches
                        )
                    )
                )
                if valid:
                    continue
                invalid_signatures.add(signature)
                issues.append(
                    _issue(
                        "NARRATIVE_CLAIM_ANCHOR_INVALID",
                        "A narrative claim anchor does not exactly match current claim, evidence, relationship, and task context.",
                        field=f"{stage_name}.{draft.section_key}.{anchor.paragraph_anchor}",
                        claim_id=anchor.claim_id,
                    )
                )
        return issues, invalid_signatures

    @staticmethod
    def _validate_editor_integrity(
        drafts: Sequence[NarrativeSectionDraft],
        edited_drafts: Sequence[NarrativeSectionDraft],
        invalid_anchor_signatures: set[tuple],
    ) -> list[ValidationIssue]:
        before = {
            _anchor_signature(draft.section_key, anchor)
            for draft in drafts
            for anchor in draft.claim_anchors
        }
        after = {
            _anchor_signature(draft.section_key, anchor)
            for draft in edited_drafts
            for anchor in draft.claim_anchors
        }
        changed = before ^ after
        if not changed or changed & invalid_anchor_signatures:
            return []
        return [
            _issue(
                "EDITOR_UNAPPROVED_CLAIM",
                "The editor changed the approved claim-anchor set.",
                field="edited_drafts.claim_anchors",
            )
        ]

    def _validate_report_owned_prose(
        self,
        drafts: Sequence[NarrativeSectionDraft],
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        evidence_by_id: Mapping[str, EvidenceItem],
        *,
        task_id: str | None,
        output_language: OutputLanguage,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for draft in drafts:
            packet = packets.get(draft.section_key)
            for field, text in _draft_text_fields(draft):
                location = f"{draft.section_key}.{field}"
                if self._contains_unapproved_number(
                    text,
                    packet=packet,
                    evidence_by_id=evidence_by_id,
                    task_id=task_id,
                ):
                    issues.append(
                        _issue(
                            "NUMERIC_SOURCE_CONTEXT_MISSING",
                            "Narrative numeric content lacks an exact packet value, unit, and source context.",
                            field=location,
                            section_key=draft.section_key,
                        )
                    )
                if _UUID_RE.search(text) or _INTERNAL_ASSIGNMENT_RE.search(text):
                    issues.append(
                        _issue(
                            "INTERNAL_ID_LEAKED",
                            "Reader-owned prose exposes an internal identifier or field name.",
                            field=location,
                            section_key=draft.section_key,
                        )
                    )
                if self._language_mismatch(text, output_language.value):
                    issues.append(
                        _issue(
                            "REPORT_LANGUAGE_MISMATCH",
                            "Reader-owned prose drifts away from the requested report language.",
                            field=location,
                            section_key=draft.section_key,
                        )
                    )
                paragraph_anchor = (
                    field.removeprefix("paragraphs.")
                    if field.startswith("paragraphs.")
                    else None
                )
                for sentence_index, sentence in enumerate(_sentences(text)):
                    sentence_anchors = [
                        anchor
                        for anchor in draft.claim_anchors
                        if paragraph_anchor is not None
                        and anchor.paragraph_anchor == paragraph_anchor
                        and anchor.sentence_index == sentence_index
                    ]
                    sentence_field = f"{location}.sentence.{sentence_index}"
                    if (
                        _requires_claim_anchor(field, sentence)
                        and not sentence_anchors
                    ):
                        issues.append(
                            _issue(
                                "NARRATIVE_CLAIM_ANCHOR_INVALID",
                                "A factual reader-owned sentence lacks an exact claim anchor.",
                                field=sentence_field,
                                section_key=draft.section_key,
                            )
                        )

                    linked_evidence = [
                        evidence_by_id.get(evidence_id)
                        for anchor in sentence_anchors
                        for evidence_id in anchor.evidence_ids
                    ]
                    has_current_run_log = bool(task_id) and any(
                        item is not None
                        and item.task_id == task_id
                        and item.source_type is SourceType.RUN_LOG
                        for item in linked_evidence
                    )
                    has_runtime_verb = bool(_RUNTIME_VERB_RE.search(sentence))
                    proposed = bool(_PROPOSED_RE.search(sentence))
                    self_runtime = bool(_SELF_RUNTIME_RE.search(sentence))
                    source_attributed = (
                        bool(_SOURCE_ATTRIBUTION_RE.search(sentence))
                        and not self_runtime
                    )
                    if (
                        draft.section_key == "experiment_plan"
                        and _COMPLETED_EXPERIMENT_RE.search(sentence)
                        and not source_attributed
                        and not has_current_run_log
                    ):
                        issues.append(
                            _issue(
                                "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED",
                                "A proposed experiment is presented as completed without same-sentence run-log evidence.",
                                field=sentence_field,
                                section_key=draft.section_key,
                            )
                        )
                    elif (
                        has_runtime_verb
                        and not proposed
                        and not source_attributed
                        and not has_current_run_log
                    ):
                        issues.append(
                            _issue(
                                "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME",
                                "A runtime statement lacks same-sentence current-task run-log evidence.",
                                field=sentence_field,
                                section_key=draft.section_key,
                            )
                        )
        return issues

    @staticmethod
    def _contains_unapproved_number(
        text: str,
        *,
        packet: SectionEvidencePacket | None,
        evidence_by_id: Mapping[str, EvidenceItem],
        task_id: str | None,
    ) -> bool:
        observations = (
            packet.allowed_numeric_observations if packet is not None else []
        )
        packet_evidence = (
            {item.evidence_id: item for item in packet.evidence}
            if packet is not None
            else {}
        )
        uuid_spans = [match.span() for match in _UUID_RE.finditer(text)]
        for match in _NUMBER_RE.finditer(text):
            if any(
                start <= match.start() and match.end() <= end
                for start, end in uuid_spans
            ):
                continue
            value = match.group(0).lstrip("+").casefold()
            approved = False
            for observation in observations:
                expected = observation.value.lstrip("+").casefold()
                if value != expected:
                    continue
                sources_are_current = bool(observation.evidence_ids) and all(
                    (source := evidence_by_id.get(evidence_id)) is not None
                    and source.task_id == task_id
                    and (
                        projected := packet_evidence.get(evidence_id)
                    ) is not None
                    and projected.source_type is source.source_type
                    and projected.source_uri == source.source_uri
                    and projected.locator == source.locator
                    and projected.quote_or_summary == source.quote_or_summary
                    for evidence_id in observation.evidence_ids
                )
                unit_window = text[
                    max(0, match.start() - len(observation.unit) - 2) :
                    min(len(text), match.end() + len(observation.unit) + 2)
                ]
                unit_pattern = (
                    rf"(?<!\w){re.escape(observation.unit)}(?!\w)"
                    if observation.unit.replace("_", "").isalnum()
                    else re.escape(observation.unit)
                )
                unit_present = bool(
                    re.search(unit_pattern, unit_window, re.IGNORECASE)
                )
                normalized_text = _normalized_phrase(text)
                context_present = (
                    _normalized_phrase(observation.context) in normalized_text
                )
                sample_present = (
                    observation.sample_or_version is None
                    or _normalized_phrase(observation.sample_or_version)
                    in normalized_text
                )
                approved = (
                    sources_are_current
                    and unit_present
                    and context_present
                    and sample_present
                )
                if approved:
                    break
            if not approved:
                return True
        return False

    @staticmethod
    def _language_mismatch(text: str, output_language: str) -> bool:
        cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
        english_words = len(re.findall(r"\b[a-z]{2,}\b", text, re.IGNORECASE))
        if output_language == "zh":
            return english_words >= 8 and cjk_count < 4
        return cjk_count >= 4

    @staticmethod
    def _validate_grounding_reviews(
        reviews: Sequence[GroundingReview],
    ) -> list[ValidationIssue]:
        resolved = {
            fingerprint
            for review in reviews
            if review.review_stage == "post_edit"
            for fingerprint in review.resolved_issue_fingerprints
        }
        post_edit_open = {
            ReaderReportValidator._grounding_fingerprint(item)
            for review in reviews
            if review.review_stage == "post_edit"
            for item in review.issues
            if item.severity is ReviewSeverity.CRITICAL
        }
        issues: list[ValidationIssue] = []
        for review in reviews:
            if review.review_stage != "pre_edit":
                continue
            for item in review.issues:
                if item.severity is not ReviewSeverity.CRITICAL:
                    continue
                fingerprint = ReaderReportValidator._grounding_fingerprint(item)
                if fingerprint in resolved and fingerprint not in post_edit_open:
                    continue
                issues.append(
                    _issue(
                        "GROUNDING_CRITICAL_UNRESOLVED",
                        "A critical grounding issue lacks explicit post-edit resolution proof.",
                        field=(
                            f"{item.section_key}.{item.paragraph_anchor}"
                            if item.paragraph_anchor
                            else str(item.section_key)
                        ),
                        claim_id=item.claim_id,
                        section_key=item.section_key,
                    )
                )
        return issues

    @staticmethod
    def _grounding_fingerprint(item) -> str:
        if item.issue_fingerprint:
            return item.issue_fingerprint
        payload = "|".join(
            [
                item.issue_code,
                item.section_key,
                item.paragraph_anchor or "",
                item.claim_id or "",
                item.message,
                ",".join(sorted(item.evidence_ids)),
            ]
        )
        return f"sha256:{hashlib.sha256(payload.encode('utf-8')).hexdigest()}"

    @staticmethod
    def derive_conclusion_status(
        *,
        edited_drafts: Sequence[NarrativeSectionDraft],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
    ) -> ReportConclusionStatus:
        evidence_by_id = {item.id: item for item in evidence_items}
        claims = _claim_index(artifacts)
        task_ids = {artifact.task_id for artifact in artifacts.values()}
        current_task_id = next(iter(task_ids), None) if len(task_ids) == 1 else None
        conclusion = _draft_map(edited_drafts).get("conclusion")
        decision_artifact = artifacts.get(ArtifactType.DECISION_MEMO)
        evidence_map_artifact = artifacts.get(ArtifactType.EVIDENCE_MAP)
        decision = (
            decision_artifact.payload
            if decision_artifact is not None
            and isinstance(decision_artifact.payload, DecisionMemoPayload)
            else None
        )
        evidence_map = (
            evidence_map_artifact.payload
            if evidence_map_artifact is not None
            and isinstance(evidence_map_artifact.payload, EvidenceMapPayload)
            else None
        )

        conclusion_claim_ids = (
            {anchor.claim_id for anchor in conclusion.claim_anchors}
            if conclusion is not None
            else set()
        )
        controlling_gap = bool(
            evidence_map is not None
            and any(
                gap.controls_decision
                and gap.required_evidence
                and bool(set(gap.affected_claim_ids) & conclusion_claim_ids)
                for gap in evidence_map.coverage_gaps
            )
        )

        non_pending = (
            [
                anchor
                for anchor in conclusion.claim_anchors
                if anchor.label is not ClaimLabel.PENDING
            ]
            if conclusion is not None
            else []
        )
        supported = bool(non_pending) and all(
            anchor.relationship.value == "support"
            and (claim := claims.get(anchor.claim_id)) is not None
            and claim.label is anchor.label
            and bool(anchor.evidence_ids)
            and set(anchor.evidence_ids) == set(claim.evidence_ids)
            and all(
                (item := evidence_by_id.get(evidence_id)) is not None
                and item.task_id == current_task_id
                for evidence_id in anchor.evidence_ids
            )
            for anchor in non_pending
        )
        if supported and not controlling_gap:
            return ReportConclusionStatus.SUPPORTED

        recommendations_are_conditional = bool(
            decision is not None
            and decision.recommendations
            and all(
                recommendation.scenario.strip().casefold()
                not in _GENERIC_CONDITIONS
                and recommendation.evidence_ids
                and all(
                    (item := evidence_by_id.get(evidence_id)) is not None
                    and item.task_id == current_task_id
                    for evidence_id in recommendation.evidence_ids
                )
                for recommendation in decision.recommendations
            )
        )
        if recommendations_are_conditional and not controlling_gap:
            return ReportConclusionStatus.CONDITIONAL
        return ReportConclusionStatus.INSUFFICIENT

    @staticmethod
    def _deduplicate(
        issues: Sequence[ValidationIssue],
    ) -> list[ValidationIssue]:
        result: list[ValidationIssue] = []
        seen: set[tuple] = set()
        for issue in issues:
            key = (
                issue.code,
                issue.field,
                issue.claim_id,
                issue.evidence_id,
                issue.section_key,
                issue.regeneration_target,
            )
            if key in seen:
                continue
            seen.add(key)
            result.append(issue)
        return result
