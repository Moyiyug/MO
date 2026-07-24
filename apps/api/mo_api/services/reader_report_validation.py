"""Deterministic validation for reader-ready report narrative stages."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence

from ..models.enums import ClaimLabel, SourceType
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


PEDAGOGY_CRITICAL_REGENERATION_THRESHOLD = 1
PEDAGOGY_REPEATED_REGENERATION_THRESHOLD = 2

_TOKEN_RE = re.compile(r"[a-z][a-z0-9_-]*|[\u4e00-\u9fff]+", re.IGNORECASE)
_NUMBER_RE = re.compile(r"(?<![\w.-])[-+]?\d+(?:\.\d+)?(?![\w.-])")
_UUID_RE = re.compile(
    r"(?<![0-9a-f])"
    r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
    r"|[0-9a-f]{32})"
    r"(?![0-9a-f])",
    re.IGNORECASE,
)
_INTERNAL_FIELD_RE = re.compile(
    r"\b(?:task_id|artifact_id|evidence_ids?|claim_id|source_fingerprint|"
    r"model_profile_id|supersedes_id|idempotency_key|schema_version)\b",
    re.IGNORECASE,
)
_STATIC_RUNTIME_RE = re.compile(
    r"\b(?:we\s+)?(?:ran|executed|measured|observed|achieved|passed|failed)\b"
    r"|(?:我们|本研究)(?:运行|执行|测量|观察|实现|通过|失败)",
    re.IGNORECASE,
)
_COMPLETED_EXPERIMENT_RE = re.compile(
    r"\b(?:was|were|has been|have been)?\s*(?:completed|conducted)\b"
    r"|\bresults?\s+(?:showed|demonstrated|confirmed)\b"
    r"|(?:实验|试验)(?:已经|已)?(?:完成|执行|开展)"
    r"|结果(?:显示|表明|证实)",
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
) -> ValidationIssue:
    return ValidationIssue(
        code=code,
        message=message,
        blocking=blocking,
        field=field,
        claim_id=claim_id,
        evidence_id=evidence_id,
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
        *((f"teaching_examples.{index}", value) for index, value in enumerate(draft.teaching_examples)),
        *(
            (f"misconception_corrections.{index}", value)
            for index, value in enumerate(draft.misconception_corrections)
        ),
        *(
            (f"project_implications.{index}", value)
            for index, value in enumerate(draft.project_implications)
        ),
        *((f"limitations.{index}", value) for index, value in enumerate(draft.limitations)),
        *(
            (f"follow_up_questions.{index}", value)
            for index, value in enumerate(draft.follow_up_questions)
        ),
    ]
    return [(field, value) for field, value in fields if value]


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
        output_language: str,
        snapshot: ReportSnapshot | None = None,
    ) -> list[ValidationIssue]:
        packet_by_section = _packet_map(packets)
        draft_by_section = _draft_map(drafts)
        edited_by_section = _draft_map(edited_drafts)
        claims = _claim_index(artifacts)
        evidence_by_id = {item.id: item for item in evidence_items}
        task_ids = {artifact.task_id for artifact in artifacts.values()}
        task_id = next(iter(task_ids), None)

        issues: list[ValidationIssue] = []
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
                output_language=output_language,
            )
        )
        grounding_reviews = [
            review for review in reviews if isinstance(review, GroundingReview)
        ]
        for review in grounding_reviews:
            issues.extend(
                self._validate_grounding_review(
                    review,
                    draft_by_section,
                    edited_by_section,
                )
            )
        for review in reviews:
            if isinstance(review, PedagogyReview):
                issues.extend(self.validate_pedagogy(review, edited_drafts))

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
                )
            )
        return self._deduplicate(issues, include_field=True)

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
                valid = (
                    task_context_valid
                    and packet is not None
                    and packet.task_id == task_id
                    and claim is not None
                    and anchor.label is claim.label
                    and set(anchor.evidence_ids) == set(claim.evidence_ids)
                    and all(item is not None for item in linked_items)
                    and all(item.task_id == task_id for item in linked_items if item)
                    and set(anchor.evidence_ids) <= packet_evidence_ids
                    and packet_projection_matches
                    and (
                        anchor.label is ClaimLabel.PENDING
                        or relationship_matches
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
        output_language: str,
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for draft in drafts:
            packet = packets.get(draft.section_key)
            observations = (
                packet.allowed_numeric_observations if packet is not None else []
            )
            for field, text in _draft_text_fields(draft):
                location = f"{draft.section_key}.{field}"
                if self._contains_unapproved_number(text, observations):
                    issues.append(
                        _issue(
                            "NUMERIC_SOURCE_CONTEXT_MISSING",
                            "Narrative numeric content lacks an exact packet value, unit, and source context.",
                            field=location,
                        )
                    )
                if _UUID_RE.search(text) or _INTERNAL_FIELD_RE.search(text):
                    issues.append(
                        _issue(
                            "INTERNAL_ID_LEAKED",
                            "Reader-owned prose exposes an internal identifier or field name.",
                            field=location,
                        )
                    )
                if self._language_mismatch(text, output_language):
                    issues.append(
                        _issue(
                            "REPORT_LANGUAGE_MISMATCH",
                            "Reader-owned prose drifts away from the requested report language.",
                            field=location,
                        )
                    )

            paragraphs_by_anchor = {
                paragraph.anchor: paragraph.text for paragraph in draft.paragraphs
            }
            anchors_by_paragraph = {
                paragraph_anchor: [
                    anchor
                    for anchor in draft.claim_anchors
                    if anchor.paragraph_anchor == paragraph_anchor
                ]
                for paragraph_anchor in paragraphs_by_anchor
            }
            for paragraph_anchor, text in paragraphs_by_anchor.items():
                anchors = anchors_by_paragraph[paragraph_anchor]
                linked_evidence = [
                    evidence_by_id.get(evidence_id)
                    for anchor in anchors
                    for evidence_id in anchor.evidence_ids
                ]
                has_run_log = any(
                    item is not None and item.source_type is SourceType.RUN_LOG
                    for item in linked_evidence
                )
                has_only_static_evidence = bool(linked_evidence) and all(
                    item is not None and item.source_type is not SourceType.RUN_LOG
                    for item in linked_evidence
                )
                if (
                    draft.section_key != "experiment_plan"
                    and has_only_static_evidence
                    and _STATIC_RUNTIME_RE.search(text)
                ):
                    issues.append(
                        _issue(
                            "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME",
                            "Static evidence is presented with completed runtime verbs.",
                            field=f"{draft.section_key}.{paragraph_anchor}",
                        )
                    )
                if (
                    draft.section_key == "experiment_plan"
                    and not has_run_log
                    and _COMPLETED_EXPERIMENT_RE.search(text)
                ):
                    issues.append(
                        _issue(
                            "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED",
                            "A proposed experiment is presented as completed without run-log evidence.",
                            field=f"{draft.section_key}.{paragraph_anchor}",
                        )
                    )
        return issues

    @staticmethod
    def _contains_unapproved_number(text: str, observations) -> bool:
        for match in _NUMBER_RE.finditer(text):
            value = match.group(0).lstrip("+")
            approved = False
            for observation in observations:
                expected = observation.value.lstrip("+")
                if value != expected:
                    continue
                remainder = text[match.end() :]
                unit_present = bool(
                    re.match(rf"\s*{re.escape(observation.unit)}", remainder)
                )
                context_terms = _tokens(
                    " ".join(
                        part
                        for part in (
                            observation.context,
                            observation.sample_or_version,
                        )
                        if part
                    )
                )
                approved = unit_present and bool(
                    context_terms & _tokens(text)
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
    def _validate_grounding_review(
        review: GroundingReview,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        edited_drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
    ) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        for item in review.issues:
            if item.severity is not ReviewSeverity.CRITICAL:
                continue
            before = drafts.get(item.section_key)
            after = edited_drafts.get(item.section_key)
            if before is None or after is None:
                unresolved = True
            elif item.paragraph_anchor:
                before_text = next(
                    (
                        paragraph.text
                        for paragraph in before.paragraphs
                        if paragraph.anchor == item.paragraph_anchor
                    ),
                    None,
                )
                after_text = next(
                    (
                        paragraph.text
                        for paragraph in after.paragraphs
                        if paragraph.anchor == item.paragraph_anchor
                    ),
                    None,
                )
                unresolved = (
                    before_text is None
                    or after_text is None
                    or before_text == after_text
                )
            else:
                unresolved = before == after
            if unresolved:
                issues.append(
                    _issue(
                        "GROUNDING_CRITICAL_UNRESOLVED",
                        "A critical grounding review issue remains unresolved after editing.",
                        field=(
                            f"{item.section_key}.{item.paragraph_anchor}"
                            if item.paragraph_anchor
                            else str(item.section_key)
                        ),
                        claim_id=item.claim_id,
                    )
                )
        return issues

    @staticmethod
    def derive_conclusion_status(
        *,
        edited_drafts: Sequence[NarrativeSectionDraft],
        artifacts: Mapping[ArtifactType, ResearchArtifact],
        evidence_items: Sequence[EvidenceItem],
    ) -> ReportConclusionStatus:
        evidence_by_id = {item.id: item for item in evidence_items}
        claims = _claim_index(artifacts)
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

        decision_text = ""
        if decision is not None:
            decision_text = " ".join(
                [
                    decision.decision_scope,
                    *(
                        f"{item.scenario} {item.recommendation} {item.rationale}"
                        for item in decision.recommendations
                    ),
                ]
            )
        if conclusion is not None:
            decision_text = " ".join(
                [decision_text, *(value for _, value in _draft_text_fields(conclusion))]
            )
        decision_terms = _tokens(decision_text)
        controlling_gap = bool(
            evidence_map is not None
            and any(
                gap.required_evidence
                and (
                    not decision_terms
                    or bool(_tokens(f"{gap.topic} {gap.reason}") & decision_terms)
                )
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
                evidence_id in evidence_by_id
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
                    evidence_id in evidence_by_id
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
        *,
        include_field: bool = False,
    ) -> list[ValidationIssue]:
        result: list[ValidationIssue] = []
        seen: set[tuple] = set()
        for issue in issues:
            key = (
                issue.code,
                issue.field if include_field else None,
                issue.claim_id,
                issue.evidence_id,
            )
            if key in seen:
                continue
            seen.add(key)
            result.append(issue)
        return result
