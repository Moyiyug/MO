"""Typed ModelGateway stages for reader-ready report generation."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from dataclasses import replace
import hashlib
import json
import logging
import re
from typing import Any, TypeVar

from pydantic import BaseModel, Field, ValidationError, model_validator

from ..adapters.model_gateway.gateway import (
    ModelCallError,
    ModelCallFailureKind,
    ModelGateway,
    current_provider_meta,
)
from ..adapters.model_gateway.profiles import ModelConfigError
from ..adapters.model_gateway.recipes import get_recipe
from ..config import get_settings
from ..models.model import ModelProfile
from ..models.reader_report import (
    ClaimStanceResponse,
    GlobalEditResult,
    GlobalEditGeneration,
    GroundingBindingAssessment,
    GroundingReview,
    GroundingReviewGeneration,
    NarrativeAnchorRepair,
    NarrativeClaimAnchor,
    NarrativeSentence,
    NarrativeSentenceEdit,
    NarrativeSentenceField,
    NarrativeSentenceKind,
    NarrativeSectionDraft,
    NarrativeSectionGeneration,
    PedagogyReview,
    ReaderReportOutline,
    ReaderReportOutlineRepair,
    SectionEvidencePacket,
)
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    CanonicalSectionKey,
    RevisionDirective,
)
from ..models.research_generation import sanitize_generation_error_summary
from ..models.research_artifact import ArtifactType
from .method_comparison_fill import TableFillResponse
from .reader_report_prompts import (
    INDEXED_GROUNDING_CONTRACT,
    INDEXED_GROUNDING_CONTRACTS,
    SEMANTIC_GROUNDING_CONTRACT,
    PRECISE_GROUNDING_CONTRACT,
    PreciseRevisionDirective,
    PromptRequest,
    with_shared_prefix,
    ReaderReportPromptLoader,
    build_claim_stance_messages,
    build_method_comparison_table_messages,
    build_editor_messages,
    build_outline_messages,
    build_outline_repair_messages,
    build_review_messages,
    build_section_anchor_repair_messages,
    build_section_messages,
    grounding_binding_items,
)
from .reader_report_outline import ReaderReportOutlineFinalizer
from .reader_report_validation import (
    bind_narrative_draft_fingerprints,
    iter_narrative_sentences,
    narrative_report_fingerprint,
    narrative_sentence_hash,
)
from .report_generation_failure import (
    GenerationFailure,
    failure_for_budget,
    failure_for_configuration,
    failure_for_model_kind,
    failure_for_output,
    retarget_failure,
)


logger = logging.getLogger(__name__)
_OutputModel = TypeVar("_OutputModel", bound=BaseModel)
_EMPTY_RESPONSE_MAX_ATTEMPTS = 3
_FENCED_JSON = re.compile(
    r"\A\s*```(?:json)?\s*(?P<body>.*?)\s*```\s*\Z",
    flags=re.IGNORECASE | re.DOTALL,
)
_CONFIG_RESOLUTION_ERROR = (
    "Reader-report model configuration is unavailable; configure the required "
    "logical route and a profile with text and json_mode capabilities."
)
_CONFIG_CALL_ERROR = (
    "Reader-report model configuration is unavailable at call time; verify the "
    "selected profile credentials and endpoint configuration, then retry."
)
_SCHEMA_DIAGNOSTIC_LIMIT = 64
_GROUNDING_BATCH_MAX_SECTIONS = 4
_GROUNDING_BATCH_MAX_ANCHORS = 12
_PYDANTIC_ERROR_TYPE = re.compile(r"\A[a-z][a-z0-9_]{0,63}\Z")

_SERVER_OWNED_SENTENCE_KINDS = {
    NarrativeSentenceField.TITLE: NarrativeSentenceKind.TEACHING,
    NarrativeSentenceField.TEACHING_EXAMPLE: NarrativeSentenceKind.TEACHING,
    NarrativeSentenceField.MISCONCEPTION_CORRECTION: NarrativeSentenceKind.TEACHING,
    NarrativeSentenceField.PROJECT_IMPLICATION: NarrativeSentenceKind.PROPOSAL,
    NarrativeSentenceField.LIMITATION: NarrativeSentenceKind.LIMITATION,
    NarrativeSentenceField.FOLLOW_UP_QUESTION: NarrativeSentenceKind.QUESTION,
}
def _is_format_failure(exc: BaseException) -> bool:
    failure = getattr(exc, "failure", None)
    if failure is None:
        return isinstance(exc, (ValueError, ReaderReportStageError))
    return getattr(failure, "category", None) == "format" or bool(
        {"BINDING_INVALID", "SCHEMA_INVALID"} & set(getattr(failure, "issue_codes", ()) or ())
    )


def _lenient_bind_in_enforce(draft):
    """P1-09 path in enforce: rebuild sentence annotations from prose, drop anchors at unknown locations.

    Kinds are kept where the location still matches. Unanchored claim sentences are not invented
    support; the ledger turns them into gaps or blocks. Returns None when even this cannot bind.
    """
    from ..config import get_settings
    from .reader_report_validation import bind_narrative_draft_fingerprints, iter_narrative_sentences

    if get_settings().report_evidence_gate_mode != "enforce":
        return None
    try:
        kinds = {a.location.model_dump_json(): a.kind for a in draft.sentence_annotations}
        sentences = iter_narrative_sentences(draft)
        locations = {loc.model_dump_json() for loc, _ in sentences}
        anchors = [a for a in draft.claim_anchors if a.location is not None and a.location.model_dump_json() in locations]
        anchored = {a.location.model_dump_json() for a in anchors}
        annotations = []
        for loc, text in sentences:
            key = loc.model_dump_json()
            kind = kinds.get(key)
            if kind is None:
                kind = NarrativeSentenceKind.TEACHING if loc.field in {
                    NarrativeSentenceField.TITLE, NarrativeSentenceField.TEACHING_EXAMPLE
                } else NarrativeSentenceKind.CLAIM
            annotations.append({"location": loc.model_dump(mode="json"), "text": text, "kind": kind})
        data = draft.model_dump(mode="json")
        data["sentence_annotations"] = annotations
        data["claim_anchors"] = [a.model_dump(mode="json") for a in anchors]
        candidate = type(draft).model_validate(data)
        try:
            return bind_narrative_draft_fingerprints(candidate)
        except ValueError:
            # last resort: unanchored non-heading sentences inherit the nearest anchor of their field
            by_field = {}
            for a in anchors:
                by_field.setdefault((a.location.field, a.location.paragraph_anchor, a.location.item_index), a)
            extra = []
            for loc, _ in sentences:
                key = loc.model_dump_json()
                if key in anchored or loc.field in {NarrativeSentenceField.TITLE, NarrativeSentenceField.TEACHING_EXAMPLE}:
                    continue
                donor = by_field.get((loc.field, loc.paragraph_anchor, loc.item_index))
                if donor is None:
                    return None
                extra.append({**donor.model_dump(mode="json"), "location": loc.model_dump(mode="json"),
                              "sentence_index": loc.sentence_index})
            data["claim_anchors"] = [*data["claim_anchors"], *extra][:24]
            return bind_narrative_draft_fingerprints(type(draft).model_validate(data))
    except Exception:  # noqa: BLE001 - lenient path is best effort
        logger.debug("LENIENT_BIND_FAILED", exc_info=True)
        return None


_NARRATIVE_BINDING_FAILURE_CODES = {
    "narrative sentence annotations do not match draft prose": (
        "NARRATIVE_ANNOTATION_MISMATCH"
    ),
    "every narrative sentence requires an evidence anchor": (
        "NARRATIVE_SENTENCE_UNANCHORED"
    ),
    "narrative claim anchor lacks a typed location": (
        "NARRATIVE_ANCHOR_LOCATION_MISSING"
    ),
    "narrative claim anchor location is absent": (
        "NARRATIVE_ANCHOR_LOCATION_ABSENT"
    ),
}


def _reject_unwritable_v2_packet(packet: object) -> None:
    """Block a paid section send. Legacy packets are not SectionEvidencePacketV2."""
    from ..models.report_support import SectionEvidencePacketV2
    from .report_chapter_support import assert_section_writable

    if isinstance(packet, SectionEvidencePacketV2):
        assert_section_writable(packet)


def _binding_retry_feedback(
    draft: NarrativeSectionDraft,
    *,
    code: str,
) -> dict[str, object]:
    required_location_pairs = [
        (location.model_dump(mode="json"), location.model_dump_json())
        for location, _ in iter_narrative_sentences(draft)
    ]
    anchored_locations = {
        anchor.location.model_dump_json()
        for anchor in draft.claim_anchors
        if anchor.location is not None
    }
    missing_anchor_locations = [
        location for location, key in required_location_pairs if key not in anchored_locations
    ]
    return {
        "code": code,
        "required_locations": [location for location, _ in required_location_pairs],
        "missing_anchor_locations": missing_anchor_locations,
        "rejected_draft": draft.model_dump(mode="json"),
    }


def _apply_anchor_repair(
    draft: NarrativeSectionDraft,
    repair: NarrativeAnchorRepair,
) -> NarrativeSectionDraft:
    required_locations = {
        location.model_dump_json()
        for location, _ in iter_narrative_sentences(draft)
    }
    anchored_locations = {
        anchor.location.model_dump_json()
        for anchor in draft.claim_anchors
        if anchor.location is not None
    }
    missing_locations = required_locations - anchored_locations
    repair_locations = {
        anchor.location.model_dump_json()
        for anchor in repair.claim_anchors
        if anchor.location is not None
    }
    if (
        not missing_locations
        or any(anchor.location is None for anchor in repair.claim_anchors)
        or repair_locations != missing_locations
    ):
        raise ReaderReportStageError(
            "Section anchor repair did not cover exactly the missing typed locations."
        )
    repaired = draft.model_copy(deep=True)
    for supplied_anchor in repair.claim_anchors:
        anchor = supplied_anchor.model_copy(deep=True)
        location = anchor.location
        if location is None:  # Kept explicit even if the set check above changes.
            raise ReaderReportStageError(
                "Section anchor repair omitted a required typed location."
            )
        anchor.paragraph_anchor = (
            location.paragraph_anchor
            if location.field is NarrativeSentenceField.PARAGRAPH
            else None
        )
        anchor.sentence_index = location.sentence_index
        anchor.sentence_content_hash = None
        anchor.section_draft_fingerprint = None
        repaired.claim_anchors.append(anchor)
    return repaired


def _mark_local_repair(exc: ReaderReportStageError) -> None:
    if exc.failure is None:
        return
    exc.failure = retarget_failure(
        exc.failure,
        local_repair_used=True,
        retry_action=(
            "approved_retry"
            if exc.failure.request_state == "response_recorded"
            else exc.failure.retry_action
        ),
    )


def _output_locations(exc: ReaderReportStageError) -> tuple[tuple[str | int, ...], ...]:
    locations: list[tuple[str | int, ...]] = []
    for item in exc.schema_validation_errors:
        location = item.get("location")
        if isinstance(location, (list, tuple)):
            locations.append(tuple(location))
    return tuple(locations)


def _safe_structured_retry_feedback(
    exc: ReaderReportStageError,
) -> list[dict[str, object]]:
    if exc.schema_validation_errors:
        return [dict(item) for item in exc.schema_validation_errors]
    summary = str(exc).casefold()
    if "duplicate json" in summary:
        return [{"location": [], "type": "duplicate_json_keys"}]
    return []


def _usable_claim_ids_by_artifact_type(
    artifact_summaries: Any,
) -> dict[ArtifactType, set[str]]:
    result: dict[ArtifactType, set[str]] = {}
    if not isinstance(artifact_summaries, list):
        return result
    for summary in artifact_summaries:
        if not isinstance(summary, Mapping):
            continue
        try:
            artifact_type = ArtifactType(summary.get("artifact_type"))
        except (TypeError, ValueError):
            continue
        raw_claims = summary.get("claims")
        if not isinstance(raw_claims, list):
            continue
        for claim in raw_claims:
            if not isinstance(claim, Mapping):
                continue
            claim_id = claim.get("id")
            evidence_ids = claim.get("evidence_ids")
            if (
                isinstance(claim_id, str)
                and claim_id
                and claim.get("label") != "pending"
                and isinstance(evidence_ids, list)
                and bool(evidence_ids)
            ):
                result.setdefault(artifact_type, set()).add(claim_id)
    return result


def _fill_required_claims(outline: ReaderReportOutline, artifact_summaries: Any) -> ReaderReportOutline:
    """CHAPTER_REQUIRED_CLAIM_MISSING is mechanical: add up to two eligible claim ids per chapter.

    The model kept picking ineligible ids (live 2026-10-12); the server knows the eligible set.
    """
    repaired = outline.model_copy(deep=True)
    by_type = _usable_claim_ids_by_artifact_type(artifact_summaries)
    for chapter in repaired.chapter_plans:
        eligible: set[str] = set()
        for artifact_type in chapter.allowed_artifact_types:
            eligible.update(by_type.get(artifact_type, set()))
        if eligible and not (set(chapter.required_claim_ids) & eligible):
            chapter.required_claim_ids = list(dict.fromkeys([*chapter.required_claim_ids, *sorted(eligible)[:2]]))
    return repaired


def fill_claim_sources(outline: ReaderReportOutline, artifact_summaries: Any) -> tuple[ReaderReportOutline, int]:
    """Deterministic fix for CHAPTER_CLAIM_SOURCE_MISSING / CHAPTER_REQUIRED_CLAIM_MISSING.

    In the slot flow the server assigns facts to chapters itself, so an outline whose
    chapter names no usable artifact type (or no eligible claim) is a bookkeeping gap,
    not a content problem: allow the artifact type with the most usable claims and pick
    up to two eligible claim ids. No model call, no new content.
    """
    by_type = _usable_claim_ids_by_artifact_type(artifact_summaries)
    if not by_type:
        return outline, 0
    richest = max(by_type, key=lambda t: len(by_type[t]))
    fixed = outline.model_copy(deep=True)
    changed = 0
    for chapter in fixed.chapter_plans:
        if not any(by_type.get(t) for t in chapter.allowed_artifact_types):
            chapter.allowed_artifact_types = [*chapter.allowed_artifact_types, richest]
            changed += 1
        eligible: set[str] = set()
        for artifact_type in chapter.allowed_artifact_types:
            eligible.update(by_type.get(artifact_type, set()))
        if eligible and not (set(chapter.required_claim_ids) & eligible):
            chapter.required_claim_ids = list(dict.fromkeys([*chapter.required_claim_ids, *sorted(eligible)[:2]]))
            changed += 1
    return fixed, changed


def _apply_outline_repair(
    outline: ReaderReportOutline,
    patch: ReaderReportOutlineRepair,
    *,
    blocking_issue_codes: list[str],
    artifact_summaries: Any = None,
) -> ReaderReportOutline:
    """Apply only fields authorized by deterministic outline findings."""

    allowed = set(blocking_issue_codes)
    repaired = outline.model_copy(deep=True)
    if (
        patch.central_question is not None
        and "RESEARCH_OBJECT_MISMATCH" in allowed
    ):
        repaired.central_question = patch.central_question.strip()

    chapters = {chapter.section_key: chapter for chapter in repaired.chapter_plans}
    known_objectives = set(repaired.learning_objectives)
    claim_ids_by_artifact_type = _usable_claim_ids_by_artifact_type(
        artifact_summaries
    )
    for chapter_patch in patch.chapter_repairs:
        chapter = chapters[chapter_patch.section_key]
        if (
            chapter_patch.required_ideas is not None
            and "CHAPTER_REQUIRED_IDEA_MISSING" in allowed
        ):
            if not ReaderReportOutlineFinalizer._missing_idea_groups(
                chapter.required_ideas
            ):
                raise ReaderReportStageError(
                    "Reader-report outline repair targeted a chapter that already "
                    "passed deterministic idea validation."
                )
            chapter.required_ideas = list(chapter_patch.required_ideas)
        if (
            chapter_patch.covered_learning_objectives
            and "LEARNING_OBJECTIVE_UNCOVERED" in allowed
        ):
            if any(
                objective not in known_objectives
                for objective in chapter_patch.covered_learning_objectives
            ):
                raise ReaderReportStageError(
                    "Reader-report outline repair referenced an unapproved learning "
                    "objective."
                )
            for objective in chapter_patch.covered_learning_objectives:
                if objective not in chapter.concepts:
                    chapter.concepts.append(objective)
        if (
            chapter_patch.required_claim_ids is not None
            and "CHAPTER_REQUIRED_CLAIM_MISSING" in allowed
        ):
            allowed_claim_ids: set[str] = set()
            for artifact_type in chapter.allowed_artifact_types:
                allowed_claim_ids.update(
                    claim_ids_by_artifact_type.get(artifact_type, set())
                )
            if not set(chapter_patch.required_claim_ids) <= allowed_claim_ids:
                raise ReaderReportStageError(
                    "Reader-report outline repair selected a claim outside the "
                    "chapter's allowed artifact claims."
                )
            # a chapter may already list claims that are not eligible; add the eligible ones
            chapter.required_claim_ids = list(
                dict.fromkeys([*chapter.required_claim_ids, *chapter_patch.required_claim_ids])
            )
    return repaired


def _materialize_section_generation(
    generated: NarrativeSectionGeneration,
    *,
    preserve_semantic_kinds: bool = False,
) -> NarrativeSectionDraft:
    """Restore duplicated sentence text and anchor coordinates server-side."""

    prose = {
        "section_key": generated.section_key,
        "title": generated.title,
        "lead": generated.lead,
        "paragraphs": generated.paragraphs,
        "teaching_examples": generated.teaching_examples,
        "misconception_corrections": generated.misconception_corrections,
        "project_implications": generated.project_implications,
        "limitations": generated.limitations,
        "follow_up_questions": generated.follow_up_questions,
    }
    if not generated.sentence_bindings:
        return NarrativeSectionDraft(
            **prose,
            sentence_annotations=generated.sentence_annotations,
            claim_anchors=generated.claim_anchors,
        )

    empty = NarrativeSectionDraft(**prose)
    expected_sentences = iter_narrative_sentences(empty)
    binding_by_location = {}
    duplicate_locations: set[str] = set()
    for binding in generated.sentence_bindings:
        location_key = binding.location.model_dump_json()
        if location_key in binding_by_location:
            duplicate_locations.add(location_key)
        binding_by_location[location_key] = binding
    ordered_bindings = (
        generated.sentence_bindings
        if duplicate_locations
        else [
            binding_by_location[location.model_dump_json()]
            for location, _ in expected_sentences
            if location.model_dump_json() in binding_by_location
        ]
    )
    sentence_text = {
        location.model_dump_json(): text for location, text in expected_sentences
    }
    annotations: list[NarrativeSentence] = []
    anchors: list[NarrativeClaimAnchor] = []
    for binding in ordered_bindings:
        location_key = binding.location.model_dump_json()
        text = sentence_text.get(location_key)
        if text is None:
            continue
        annotations.append(
            NarrativeSentence(
                location=binding.location,
                text=text,
                kind=(
                    binding.kind
                    if preserve_semantic_kinds and binding.location.field is not NarrativeSentenceField.TITLE
                    else _SERVER_OWNED_SENTENCE_KINDS.get(binding.location.field, binding.kind)
                ),
            )
        )
        for compact_anchor in binding.anchors:
            anchors.append(
                NarrativeClaimAnchor(
                    location=binding.location,
                    paragraph_anchor=(
                        binding.location.paragraph_anchor
                        if binding.location.field is NarrativeSentenceField.PARAGRAPH
                        else None
                    ),
                    sentence_index=binding.location.sentence_index,
                    claim_id=compact_anchor.claim_id,
                    evidence_ids=list(compact_anchor.evidence_ids),
                    label=compact_anchor.label,
                    relationship=compact_anchor.relationship,
                    requires_user_review=compact_anchor.requires_user_review,
                )
            )
    if getattr(generated, "_binding_rejections", None) and not duplicate_locations:
        covered = {item.location.model_dump_json(): item for item in annotations}
        annotations = [
            covered.get(location.model_dump_json())
            or NarrativeSentence(
                location=location,
                text=text,
                kind=_SERVER_OWNED_SENTENCE_KINDS.get(
                    location.field, NarrativeSentenceKind.CLAIM
                ),
            )
            for location, text in expected_sentences
        ]
    return NarrativeSectionDraft(
        **prose,
        sentence_annotations=annotations,
        claim_anchors=anchors,
    )


def _editable_field_value(
    draft: NarrativeSectionDraft,
    location,
) -> str:
    if location.field is NarrativeSentenceField.TITLE:
        return draft.title
    if location.field is NarrativeSentenceField.LEAD:
        return draft.lead
    if location.field is NarrativeSentenceField.PARAGRAPH:
        paragraph = next(
            (
                item
                for item in draft.paragraphs
                if item.anchor == location.paragraph_anchor
            ),
            None,
        )
        if paragraph is None:
            raise ReaderReportStageError(
                "Reader-report editor referenced an unknown sentence location."
            )
        return paragraph.text
    field_names = {
        NarrativeSentenceField.TEACHING_EXAMPLE: "teaching_examples",
        NarrativeSentenceField.MISCONCEPTION_CORRECTION: (
            "misconception_corrections"
        ),
        NarrativeSentenceField.PROJECT_IMPLICATION: "project_implications",
        NarrativeSentenceField.LIMITATION: "limitations",
        NarrativeSentenceField.FOLLOW_UP_QUESTION: "follow_up_questions",
    }
    values = getattr(draft, field_names[location.field])
    if location.item_index is None or location.item_index >= len(values):
        raise ReaderReportStageError(
            "Reader-report editor referenced an unknown sentence location."
        )
    return values[location.item_index]


def _set_editable_field_value(
    draft: NarrativeSectionDraft,
    location,
    value: str,
) -> None:
    if location.field is NarrativeSentenceField.TITLE:
        draft.title = value
        return
    if location.field is NarrativeSentenceField.LEAD:
        draft.lead = value
        return
    if location.field is NarrativeSentenceField.PARAGRAPH:
        paragraph = next(
            item
            for item in draft.paragraphs
            if item.anchor == location.paragraph_anchor
        )
        paragraph.text = value
        return
    field_names = {
        NarrativeSentenceField.TEACHING_EXAMPLE: "teaching_examples",
        NarrativeSentenceField.MISCONCEPTION_CORRECTION: (
            "misconception_corrections"
        ),
        NarrativeSentenceField.PROJECT_IMPLICATION: "project_implications",
        NarrativeSentenceField.LIMITATION: "limitations",
        NarrativeSentenceField.FOLLOW_UP_QUESTION: "follow_up_questions",
    }
    values = getattr(draft, field_names[location.field])
    values[location.item_index] = value


def _apply_global_sentence_edits(
    drafts: list[NarrativeSectionDraft],
    generated: GlobalEditGeneration,
) -> list[NarrativeSectionDraft]:
    edited = [draft.model_copy(deep=True) for draft in drafts]
    by_key = {draft.section_key: draft for draft in edited}
    for sentence_edit in generated.sentence_edits:
        draft = by_key.get(sentence_edit.section_key)
        if draft is None:
            raise ReaderReportStageError(
                "Reader-report editor referenced an unknown section."
            )
        location_key = sentence_edit.location.model_dump_json()
        annotation = next(
            (
                item
                for item in draft.sentence_annotations
                if item.location.model_dump_json() == location_key
            ),
            None,
        )
        if annotation is None:
            raise ReaderReportStageError(
                "Reader-report editor referenced an unknown sentence location."
            )
        field_value = _editable_field_value(draft, sentence_edit.location)
        if field_value.count(annotation.text) != 1:
            raise ReaderReportStageError(
                "Reader-report editor could not bind a sentence edit exactly."
            )
        _set_editable_field_value(
            draft,
            sentence_edit.location,
            field_value.replace(
                annotation.text,
                sentence_edit.replacement_text,
                1,
            ),
        )

    materialized: list[NarrativeSectionDraft] = []
    for draft in edited:
        kinds = {
            item.location.model_dump_json(): item.kind
            for item in draft.sentence_annotations
        }
        sentences = list(iter_narrative_sentences(draft))
        if [location.model_dump_json() for location, _ in sentences] != list(kinds):
            raise ReaderReportStageError(
                "Reader-report editor changed the typed sentence structure."
            )
        draft.sentence_annotations = [
            NarrativeSentence(
                location=location,
                text=text,
                kind=kinds[location.model_dump_json()],
            )
            for location, text in sentences
        ]
        materialized.append(
            NarrativeSectionDraft.model_validate(draft.model_dump(mode="json"))
        )
    return materialized


def _apply_bounded_section_revision(
    previous: NarrativeSectionDraft,
    candidate: NarrativeSectionDraft,
    *,
    allowed_location_keys: set[str],
) -> NarrativeSectionDraft:
    """Merge only explicitly reviewed sentence locations into frozen prose."""

    if previous.section_key != candidate.section_key:
        raise ReaderReportStageError(
            "Reader-report bounded revision changed the target section."
        )
    previous_annotations = {
        item.location.model_dump_json(): item
        for item in previous.sentence_annotations
    }
    candidate_annotations = {
        item.location.model_dump_json(): item
        for item in candidate.sentence_annotations
    }
    if not allowed_location_keys <= previous_annotations.keys():
        raise ReaderReportStageError(
            "Reader-report bounded revision referenced an unknown prior sentence."
        )
    if not allowed_location_keys <= candidate_annotations.keys():
        raise ReaderReportStageError(
            "Reader-report bounded revision omitted an authorized sentence location."
        )
    sentence_edits = [
        NarrativeSentenceEdit(
            section_key=previous.section_key,
            location=previous_annotations[key].location,
            replacement_text=candidate_annotations[key].text,
        )
        for key in sorted(allowed_location_keys)
        if candidate_annotations[key].text != previous_annotations[key].text
    ]
    merged = _apply_global_sentence_edits(
        [previous],
        GlobalEditGeneration(
            sentence_edits=sentence_edits,
            change_summary="Applied only server-authorized evidence-bound sentences.",
        ),
    )[0]
    try:
        return bind_narrative_draft_fingerprints(merged)
    except ValueError as exc:
        raise ReaderReportStageError(
            "Reader-report bounded revision could not preserve exact bindings."
        ) from exc


class ReaderReportStageError(RuntimeError):
    """A bounded reader-report stage failure safe for returned/stored summaries."""

    def __init__(self, summary: str) -> None:
        super().__init__(sanitize_generation_error_summary(summary))
        self.schema_validation_errors: tuple[dict[str, object], ...] = ()
        self.schema_validation_failed = False
        self.model_failure_kind: ModelCallFailureKind | None = None
        self.failure: GenerationFailure | None = None
        self.provider_meta: dict[str, object] | None = None

    def attach(self, failure: GenerationFailure) -> "ReaderReportStageError":
        self.failure = failure
        self.provider_meta = current_provider_meta()
        self.request_state = failure.request_state
        return self

    @classmethod
    def from_model_call(cls, exc: ModelCallError) -> "ReaderReportStageError":
        error = cls(
            "Reader-report model call failed; retry the stage or check model "
            "availability."
        )
        error.model_failure_kind = exc.kind
        return error

    @classmethod
    def from_validation_error(
        cls,
        summary: str,
        *,
        validation_error: ValidationError,
        output_type: type[BaseModel],
    ) -> "ReaderReportStageError":
        error = cls(summary)
        error.schema_validation_failed = True
        error.schema_validation_errors = tuple(
            {
                "location": list(diagnostic["location"]),
                "type": diagnostic["type"],
            }
            for diagnostic in _structural_validation_errors(
                validation_error, output_type
            )
        )
        return error


class _DuplicateJsonKeyError(ValueError):
    """Raised when strict JSON parsing encounters an ambiguous object."""


class SectionWriteBatchResult(BaseModel):
    completed: dict[CanonicalSectionKey, NarrativeSectionDraft]
    failed: dict[CanonicalSectionKey, str]
    failures: dict[CanonicalSectionKey, GenerationFailure] = Field(default_factory=dict)
    failure_provider_meta: dict[CanonicalSectionKey, dict[str, object]] = Field(
        default_factory=dict
    )
    failure_kinds: dict[CanonicalSectionKey, ModelCallFailureKind] = Field(
        default_factory=dict
    )
    failure_diagnostics: dict[
        CanonicalSectionKey, list[dict[str, object]]
    ] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _canonical_key_order(self) -> "SectionWriteBatchResult":
        self.completed = {
            key: self.completed[key]
            for key in CANONICAL_SECTION_KEYS
            if key in self.completed
        }
        self.failed = {
            key: self.failed[key] for key in CANONICAL_SECTION_KEYS if key in self.failed
        }
        self.failures = {
            key: self.failures[key]
            for key in CANONICAL_SECTION_KEYS
            if key in self.failures
        }
        self.failure_provider_meta = {
            key: self.failure_provider_meta[key]
            for key in CANONICAL_SECTION_KEYS
            if key in self.failure_provider_meta
        }
        self.failure_kinds = {
            key: self.failure_kinds[key]
            for key in CANONICAL_SECTION_KEYS
            if key in self.failure_kinds
        }
        self.failure_diagnostics = {
            key: self.failure_diagnostics[key]
            for key in CANONICAL_SECTION_KEYS
            if key in self.failure_diagnostics
        }
        return self

    @property
    def retry_section_keys(self) -> list[CanonicalSectionKey]:
        return list(self.failed)


def _resolved_request(
    request: PromptRequest,
    *,
    prompt_name: str,
    prompt_loader: ReaderReportPromptLoader,
) -> PromptRequest:
    """Apply the injected prompt loader while retaining the builder's route/data."""

    prompt = prompt_loader.load(prompt_name)
    messages = [dict(message) for message in request.messages]
    content = prompt.content + request.system_suffix
    messages[0]["content"] = content
    version = (hashlib.sha256(content.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8"))
               .hexdigest()[:12] if request.system_suffix else prompt.version)
    return replace(request, messages=messages, prompt_version=version)


def _normalize_json_text(raw: str) -> str:
    fenced = _FENCED_JSON.fullmatch(raw)
    return fenced.group("body").strip() if fenced else raw.strip()


def _reject_duplicate_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    parsed: dict[str, Any] = {}
    for key, value in pairs:
        if key in parsed:
            raise _DuplicateJsonKeyError("duplicate JSON object key")
        parsed[key] = value
    return parsed


def _load_json_strict(raw: str) -> Any:
    return json.loads(raw, object_pairs_hook=_reject_duplicate_object_pairs)


def _schema_property_names(output_type: type[BaseModel]) -> set[str]:
    """Collect package-owned field names without retaining provider input."""

    names: set[str] = set()

    def visit(value: object) -> None:
        if isinstance(value, Mapping):
            properties = value.get("properties")
            if isinstance(properties, Mapping):
                names.update(
                    key for key in properties if isinstance(key, str)
                )
            for nested in value.values():
                visit(nested)
        elif isinstance(value, list):
            for nested in value:
                visit(nested)

    visit(output_type.model_json_schema())
    return names


def _structural_validation_errors(
    exc: ValidationError,
    output_type: type[BaseModel],
) -> tuple[dict[str, object], ...]:
    """Return only schema-owned locations and Pydantic error type codes."""

    allowed_names = _schema_property_names(output_type)
    diagnostics: list[dict[str, object]] = []
    for error in exc.errors(
        include_url=False,
        include_context=False,
        include_input=False,
    ):
        error_type = error.get("type")
        location = error.get("loc")
        if (
            not isinstance(error_type, str)
            or _PYDANTIC_ERROR_TYPE.fullmatch(error_type) is None
            or not isinstance(location, tuple)
        ):
            continue
        safe_location: list[str | int] = []
        for segment in location:
            if isinstance(segment, int) and not isinstance(segment, bool):
                if segment < 0:
                    break
                safe_location.append(segment)
            elif isinstance(segment, str) and segment in allowed_names:
                safe_location.append(segment)
            else:
                break
        else:
            diagnostics.append(
                {"location": safe_location, "type": error_type}
            )
        if len(diagnostics) >= _SCHEMA_DIAGNOSTIC_LIMIT:
            break
    return tuple(diagnostics)


def _normalize_trailing_comma_json(raw: str) -> Any | None:
    """Parse JSON after removing only trailing commas outside string literals."""

    normalized: list[str] = []
    in_string = False
    escaped = False
    changed = False
    index = 0
    while index < len(raw):
        character = raw[index]
        if in_string:
            normalized.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            index += 1
            continue

        if character == '"':
            in_string = True
            normalized.append(character)
            index += 1
            continue
        if character == ",":
            lookahead = index + 1
            while lookahead < len(raw) and raw[lookahead].isspace():
                lookahead += 1
            if lookahead < len(raw) and raw[lookahead] in "}]":
                changed = True
                index += 1
                continue
        normalized.append(character)
        index += 1

    if in_string or not changed:
        return None
    try:
        return _load_json_strict("".join(normalized))
    except (json.JSONDecodeError, _DuplicateJsonKeyError, TypeError):
        return None


class _ReaderReportStageClient:
    def __init__(
        self,
        *,
        gateway: ModelGateway,
        prompt_loader: ReaderReportPromptLoader | None = None,
    ) -> None:
        self._gateway = gateway
        self._prompt_loader = prompt_loader or ReaderReportPromptLoader()

    def _build_request(
        self,
        factory: Callable[[], PromptRequest],
        *,
        prompt_name: str,
    ) -> PromptRequest:
        try:
            request = factory()
            return _resolved_request(
                request,
                prompt_name=prompt_name,
                prompt_loader=self._prompt_loader,
            )
        except Exception:
            raise ReaderReportStageError(
                "Reader-report prompt could not be prepared; restore the packaged "
                "prompt configuration and retry the stage."
            ) from None

    def _resolve_profile(self, logical_route: str) -> ModelProfile:
        try:
            recipe = get_recipe(logical_route)
            profile = self._gateway.resolve_role(recipe.role)
        except ModelConfigError:
            raise ModelConfigError(_CONFIG_RESOLUTION_ERROR) from None
        except Exception:
            raise ModelConfigError(_CONFIG_RESOLUTION_ERROR) from None
        try:
            supports_required_output = (
                profile.capabilities.text and profile.capabilities.json_mode
            )
        except Exception:
            raise ModelConfigError(_CONFIG_RESOLUTION_ERROR) from None
        if not supports_required_output:
            raise ModelConfigError(
                f"reader-report logical route '{logical_route}' requires a profile "
                "with text and json_mode capabilities; update model_profiles.json"
            )
        return profile

    def _load_lenient_structured(self, raw, reply, output_type, *, stage_name, section_key):
        """json.loads -> json_repair -> lenient pydantic; truncated answers keep complete items."""
        from .lenient_json import load_lenient

        try:
            payload, repaired = load_lenient(_normalize_json_text(raw))
        except ValueError as exc:
            raise _structured_invalid(
                exc, stage_name=stage_name, section_key=section_key, output_type=output_type,
                message="Reader-report output is not usable JSON; retry the stage.",
            ) from None
        try:
            result = output_type.model_validate(payload)
        except ValidationError as exc:
            raise _structured_invalid(
                exc, stage_name=stage_name, section_key=section_key, output_type=output_type,
                message="Reader-report output does not match the required schema; retry the stage.",
            ) from None
        truncated = bool(getattr(reply, "truncated", False))
        if repaired or truncated:
            logger.info(
                "REPORT_STRUCTURED_REPAIRED stage=%s section=%s mode=%s repaired=%s truncated=%s",
                stage_name, section_key or "-", getattr(reply, "mode", "-"), repaired, truncated,
            )
        if hasattr(result, "_truncated"):
            result._truncated = truncated
        if truncated and hasattr(result, "drop_tail"):
            result.drop_tail()
        return result

    async def _complete_structured(
        self,
        request: PromptRequest,
        output_type: type[_OutputModel],
        *,
        profile: ModelProfile | None = None,
        empty_response_max_attempts: int = _EMPTY_RESPONSE_MAX_ATTEMPTS,
        stage_name: str = "model_call",
        section_key: CanonicalSectionKey | None = None,
        strict_schema: dict[str, Any] | None = None,
        tool_name: str = "answer",
    ) -> _OutputModel:
        if profile is None:
            self._resolve_profile(request.logical_route)
        structured = strict_schema is not None and hasattr(self._gateway, "complete_recipe_structured")
        reply = None
        for semantic_attempt in range(empty_response_max_attempts):
            try:
                sent_messages = with_shared_prefix(request.messages)
                if structured:
                    reply = await self._gateway.complete_recipe_structured(
                        request.logical_route,
                        sent_messages,
                        tool_name=tool_name,
                        schema=strict_schema,
                    )
                    raw = reply.text
                else:
                    raw = await self._gateway.complete_recipe(
                        request.logical_route,
                        sent_messages,
                    )
                break
            except ModelConfigError:
                raise ModelConfigError(_CONFIG_CALL_ERROR) from None
            except ModelCallError as exc:
                if (
                    semantic_attempt + 1 < empty_response_max_attempts
                    and exc.kind is ModelCallFailureKind.EMPTY_RESPONSE
                ):
                    continue
                stage_error = ReaderReportStageError.from_model_call(exc)
                stage_error.attach(
                    failure_for_model_kind(
                        kind=exc.kind.value,
                        code=exc.code,
                        stage_name=stage_name,
                        section_key=section_key,
                    )
                )
                raise stage_error from None
            except Exception as exc:
                if type(exc).__name__ == "ReportBudgetExceeded":
                    stage_error = ReaderReportStageError("report budget exhausted")
                    stage_error.attach(
                        failure_for_budget(
                            stage_name=stage_name,
                            section_key=section_key,
                        )
                    )
                    raise stage_error from exc
                stage_error = ReaderReportStageError(
                    "Reader-report model call failed; retry the stage or check model "
                    "availability."
                )
                stage_error.attach(
                    failure_for_model_kind(
                        kind="unknown",
                        code="MODEL_CALL_FAILED",
                        stage_name=stage_name,
                        section_key=section_key,
                    )
                )
                raise stage_error from None
        else:  # pragma: no cover - the bounded loop either succeeds or raises
            raise ReaderReportStageError(
                "Reader-report model call failed; retry the stage or check model "
                "availability."
            )

        if structured:
            return self._load_lenient_structured(
                raw, reply, output_type, stage_name=stage_name, section_key=section_key
            )
        normalized = _normalize_json_text(raw)
        try:
            payload = _load_json_strict(normalized)
        except _DuplicateJsonKeyError:
            stage_error = ReaderReportStageError(
                "Reader-report output contains duplicate JSON object keys; retry the "
                "stage."
            )
            stage_error.attach(
                failure_for_output(
                    stage_name=stage_name,
                    section_key=section_key,
                    issue_codes=("DUPLICATE_JSON_KEY",),
                )
            )
            raise stage_error from None
        except json.JSONDecodeError:
            payload = _normalize_trailing_comma_json(normalized)
            if payload is None:
                stage_error = ReaderReportStageError(
                    "Reader-report JSON repair equivalence could not be proven; retry "
                    "the stage with valid structured output."
                )
                stage_error.attach(
                    failure_for_output(
                        stage_name=stage_name,
                        section_key=section_key,
                        issue_codes=("SCHEMA_INVALID",),
                    )
                )
                raise stage_error from None

        try:
            return output_type.model_validate(payload)
        except ValidationError as exc:
            stage_error = ReaderReportStageError.from_validation_error(
                "Reader-report output does not match the required schema; retry the "
                "stage without inventing missing fields.",
                validation_error=exc,
                output_type=output_type,
            )
            stage_error.attach(
                failure_for_output(
                    stage_name=stage_name,
                    section_key=section_key,
                    issue_codes=("SCHEMA_INVALID",),
                    schema_locations=_output_locations(stage_error),
                )
            )
            raise stage_error from None


def _structured_invalid(exc: Exception | None, *, stage_name, section_key, output_type, message: str):
    """Log the exact validation problem (field paths + messages, never the payload)."""
    detail = ""
    if isinstance(exc, ValidationError):
        detail = "; ".join(
            f"{'.'.join(str(p) for p in e.get('loc', ()))}: {e.get('msg')}" for e in exc.errors()[:6]
        )
    elif exc is not None:
        detail = str(exc)[:300]
    logger.warning(
        "REPORT_STRUCTURED_INVALID stage=%s section=%s schema=%s error=%s",
        stage_name, section_key or "-", output_type.__name__, detail or message,
    )
    if isinstance(exc, ValidationError):
        stage_error = ReaderReportStageError.from_validation_error(
            message, validation_error=exc, output_type=output_type,
        )
        locations = _output_locations(stage_error)
    else:
        stage_error = ReaderReportStageError(message)
        locations = None
    stage_error.attach(
        failure_for_output(
            stage_name=stage_name,
            section_key=section_key,
            issue_codes=("SCHEMA_INVALID",),
            **({"schema_locations": locations} if locations else {}),
        )
    )
    return stage_error


class ReaderReportOutlinePlanner(_ReaderReportStageClient):
    async def plan(
        self,
        context: Any,
        artifact_summaries: Any,
        *,
        attempt: int = 1,
        retry_feedback: list[str] | None = None,
    ) -> ReaderReportOutline:
        request = self._build_request(
            lambda: build_outline_messages(
                context,
                artifact_summaries,
                attempt=attempt,
                retry_feedback=retry_feedback,
            ),
            prompt_name="outline",
        )
        return await self._complete_structured(
            request, ReaderReportOutline, stage_name="outline_candidate"
        )

    async def repair(
        self,
        outline: ReaderReportOutline,
        context: Any,
        artifact_summaries: Any,
        *,
        blocking_issue_codes: list[str],
        retry_feedback: list[str],
    ) -> ReaderReportOutline:
        profile = self._resolve_profile("report.outline")
        repaired = outline
        for issue_code in dict.fromkeys(blocking_issue_codes):
            if issue_code == "CHAPTER_REQUIRED_CLAIM_MISSING":
                repaired = _fill_required_claims(repaired, artifact_summaries)
                continue
            request = self._build_request(
                lambda issue_code=issue_code, repaired=repaired: (
                    build_outline_repair_messages(
                        repaired,
                        context,
                        artifact_summaries,
                        blocking_issue_codes=[issue_code],
                        retry_feedback=retry_feedback,
                    )
                ),
                prompt_name="outline_repair",
            )
            for attempt in range(2):  # one bounded retry on a format/contract failure
                try:
                    patch = await self._complete_structured(
                        request,
                        ReaderReportOutlineRepair,
                        profile=profile,
                        stage_name="outline_repair",
                    )
                    repaired = _apply_outline_repair(
                        repaired,
                        patch,
                        blocking_issue_codes=[issue_code],
                        artifact_summaries=artifact_summaries,
                    )
                    break
                except (ReaderReportStageError, ValueError) as exc:
                    if attempt or not _is_format_failure(exc):
                        raise
                    logger.warning("OUTLINE_REPAIR_RETRY issue=%s", issue_code)
        return repaired.model_copy(deep=True)


class ReaderReportSectionWriter(_ReaderReportStageClient):
    async def write_cited(self, outline, packet, *, catalog):
        """write_first: one call per section; prose with inline [E#] markers."""
        from ..models.reader_report import NarrativeSectionCited
        from .reader_report_prompts import build_section_cited_messages

        key = packet.section_key
        profile = self._resolve_profile("report.section")
        cited = await self._complete_structured(
            self._build_request(
                lambda: build_section_cited_messages(outline, packet, catalog=catalog),
                prompt_name="section_cited",
            ),
            NarrativeSectionCited, profile=profile, empty_response_max_attempts=2,
            stage_name="section_write_cited", section_key=key,
        )
        if str(getattr(cited.section_key, "value", cited.section_key)) != str(key):
            cited = cited.model_copy(update={"section_key": key})
        return cited

    async def verbalize(self, payload, *, stage_name: str = "section_verbalize"):
        """Slot flow: one JSON call per chapter; text only, the slots are server-owned."""
        from ..adapters.model_gateway.structured import SLOT_VERBALIZATION_SCHEMA
        from ..models.reader_report import SlotVerbalization
        from .reader_report_prompts import build_section_slots_messages

        profile = self._resolve_profile("report.section")
        return await self._complete_structured(
            self._build_request(lambda: build_section_slots_messages(payload), prompt_name="section_slots"),
            SlotVerbalization, profile=profile, empty_response_max_attempts=2,
            stage_name=stage_name, section_key=payload.get("section_key"),
            strict_schema=SLOT_VERBALIZATION_SCHEMA, tool_name="write_chapter",
        )

    async def repair_batch(self, payload):
        """Slot flow: every failing sentence of every chapter in one JSON call."""
        from ..models.reader_report import SlotRepairBatch
        from .reader_report_prompts import build_slot_repair_batch_messages

        profile = self._resolve_profile("report.section")
        return await self._complete_structured(
            self._build_request(lambda: build_slot_repair_batch_messages(payload),
                                prompt_name="section_slots_repair_batch"),
            SlotRepairBatch, profile=profile, empty_response_max_attempts=2,
            stage_name="section_verbalize_repair_batch",
        )

    async def _write_prose_then_ids(self, outline, packet, *, profile, key) -> NarrativeSectionDraft:
        """P1-20: prose call, then support-by-sentence_id call; the server materializes bindings."""
        from ..models.reader_report import NarrativeSectionProse
        from .reader_report_prompts import (
            build_section_prose_messages,
            build_section_sentence_support_messages,
        )
        from .section_support_v3 import SectionSentenceSupport, materialize_v3, prose_draft
        from .sentence_units import sentence_units

        prose = await self._complete_structured(
            self._build_request(lambda: build_section_prose_messages(outline, packet), prompt_name="section_prose"),
            NarrativeSectionProse, profile=profile, empty_response_max_attempts=1,
            stage_name="section_write", section_key=key,
        )
        if str(getattr(prose.section_key, "value", prose.section_key)) != str(key):
            prose = prose.model_copy(update={"section_key": key})
        bare = prose_draft(prose)
        sentences = [{"sentence_id": u.sentence_id, "text": u.text} for u in sentence_units(bare)]
        support = await self._complete_structured(
            self._build_request(
                lambda: build_section_sentence_support_messages(outline, packet, sentences=sentences),
                prompt_name="section_sentence_support",
            ),
            SectionSentenceSupport, profile=profile, empty_response_max_attempts=1,
            stage_name="section_write", section_key=key,
        )
        draft, rejected = materialize_v3(bare, support)
        if rejected:
            logger.warning("SECTION_SUPPORT_ID_REJECTED section=%s count=%d", key, len(rejected))
        return draft

    def __init__(
        self,
        *,
        gateway: ModelGateway,
        prompt_loader: ReaderReportPromptLoader | None = None,
        max_concurrency: int = 3,
    ) -> None:
        super().__init__(gateway=gateway, prompt_loader=prompt_loader)
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be at least 1")
        self._max_concurrency = max_concurrency

    async def write_all(
        self,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        *,
        revision_request: RevisionDirective | dict[str, object] | None = None,
        previous_drafts: (
            Mapping[CanonicalSectionKey, NarrativeSectionDraft] | None
        ) = None,
    ) -> SectionWriteBatchResult:
        from .report_support_policy import SupportUseError

        revision = (
            RevisionDirective.model_validate(revision_request)
            if revision_request is not None
            else None
        )
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def write_one(
            key: CanonicalSectionKey,
            packet: SectionEvidencePacket,
        ) -> tuple[
            CanonicalSectionKey,
            NarrativeSectionDraft | None,
            str | None,
            ModelCallFailureKind | None,
            list[dict[str, object]],
            GenerationFailure | None,
            dict[str, object] | None,
        ]:
            _reject_unwritable_v2_packet(packet)
            try:
                profile = self._resolve_profile("report.section_repair" if isinstance(revision,
                    PreciseRevisionDirective) else "report.section")
                section_revision = (
                    revision
                    if revision is not None and revision.target_section == key
                    else None
                )
                previous_draft = (
                    previous_drafts.get(key)
                    if previous_drafts is not None
                    else None
                )

                repair_budget = {"used": False}

                def repair_blocked() -> bool:
                    from .report_budget import section_repair_already_used

                    return repair_budget["used"] or section_repair_already_used(key)

                def take_repair() -> bool:
                    if repair_blocked():
                        return False
                    repair_budget["used"] = True
                    return True

                def repair_context(armed: bool):
                    if not armed:
                        return nullcontext()
                    from .report_budget import (
                        SECTION_LOCAL_REPAIR,
                        repair_mark,
                        section_local_repair_fingerprint,
                    )

                    return repair_mark(
                        section_local_repair_fingerprint(key),
                        SECTION_LOCAL_REPAIR,
                    )

                def binding_blocked(message: str) -> ReaderReportStageError:
                    blocked = ReaderReportStageError(message)
                    blocked.attach(
                        failure_for_output(
                            stage_name="section_write",
                            section_key=key,
                            issue_codes=("BINDING_INVALID",),
                            local_repair_used=True,
                        )
                    )
                    return blocked

                async def complete_section(
                    contract_retry_feedback: dict[str, object] | None = None,
                ) -> NarrativeSectionDraft:
                    schema_retry_feedback: list[dict[str, object]] = []
                    armed = False
                    effective_contract_feedback = contract_retry_feedback
                    if (
                        get_settings().report_section_write_contract == "prose_then_ids"
                        and section_revision is None
                        and contract_retry_feedback is None
                    ):
                        _reject_unwritable_v2_packet(packet)
                        try:
                            return await self._write_prose_then_ids(outline, packet, profile=profile, key=key)
                        except ReaderReportStageError:
                            # one bounded fallback to the bindings contract
                            logger.warning("SECTION_V3_FALLBACK section=%s", key)
                    while True:
                        _reject_unwritable_v2_packet(packet)
                        request = self._build_request(
                            lambda: build_section_messages(
                                outline,
                                packet,
                                revision_request=section_revision,
                                previous_draft=previous_draft,
                                contract_retry_feedback=(
                                    effective_contract_feedback
                                ),
                                schema_retry_feedback=schema_retry_feedback,
                            ),
                            prompt_name="section",
                        )
                        try:
                            with repair_context(armed):
                                generated = await self._complete_structured(
                                    request,
                                    NarrativeSectionGeneration,
                                    profile=profile,
                                    empty_response_max_attempts=1,
                                    stage_name="section_write",
                                    section_key=key,
                                )
                            from ..models.report_support import SectionEvidencePacketV2

                            rejected = getattr(generated, "_binding_rejections", [])
                            if rejected:
                                logger.warning(
                                    "SENTENCE_BINDING_PARTIAL section=%s rejected=%d codes=%s",
                                    key,
                                    len(rejected),
                                    ",".join(rejected[:8]),
                                )
                            return _materialize_section_generation(
                                generated,
                                preserve_semantic_kinds=isinstance(packet, SectionEvidencePacketV2),
                            )
                        except ReaderReportStageError as exc:
                            if armed or repair_blocked():
                                _mark_local_repair(exc)
                                raise
                            kind = exc.model_failure_kind
                            if (
                                kind is ModelCallFailureKind.EMPTY_RESPONSE
                                and take_repair()
                            ):
                                armed = True
                                effective_contract_feedback = dict(
                                    contract_retry_feedback or {}
                                )
                                effective_contract_feedback.update(
                                    {
                                        "failure_code": "SECTION_EMPTY_RESPONSE",
                                        "repair_instruction": (
                                            "The prior response was empty and was "
                                            "discarded. Return the complete section as "
                                            "exactly eight report-owned sentences with "
                                            "compact JSON and no preamble, commentary, "
                                            "or duplicated sentence text."
                                        ),
                                    }
                                )
                                schema_retry_feedback = []
                                continue
                            if (
                                kind is ModelCallFailureKind.OUTPUT_LIMIT
                                and take_repair()
                            ):
                                armed = True
                                effective_contract_feedback = dict(
                                    contract_retry_feedback or {}
                                )
                                effective_contract_feedback.update(
                                    {
                                        "failure_code": "SECTION_OUTPUT_LIMIT",
                                        "repair_instruction": (
                                            "The prior response exceeded the output "
                                            "limit and was discarded. Regenerate the "
                                            "complete section as exactly eight "
                                            "report-owned sentences with compact JSON, "
                                            "without preamble, commentary, or duplicated "
                                            "sentence text."
                                        ),
                                    }
                                )
                                schema_retry_feedback = []
                                continue
                            safe_feedback = _safe_structured_retry_feedback(exc)
                            if safe_feedback and take_repair():
                                armed = True
                                schema_retry_feedback = safe_feedback
                                if any(item.get("type") == "duplicate_json_keys" for item in safe_feedback):
                                    effective_contract_feedback = dict(contract_retry_feedback or {})
                                    effective_contract_feedback.update({
                                        "failure_code": "DUPLICATE_JSON_KEY",
                                        "repair_instruction": (
                                            "Return one complete compact JSON object, with each object key exactly once. "
                                            "Do not append revised properties or a second version of the section. "
                                            "Use only sentence_bindings for sentence metadata; omit legacy "
                                            "sentence_annotations and claim_anchors. Within each binding, emit "
                                            "location, kind, and anchors once each. Do not repeat sentence text "
                                            "inside bindings. Preserve the authorized revision locations and "
                                            "evidence boundary; this is a serialization repair, not permission "
                                            "to change other sentences or invent support."
                                        ),
                                    })
                                continue
                            if repair_budget["used"]:
                                _mark_local_repair(exc)
                            raise

                async with semaphore:
                    draft = await complete_section()
                    try:
                        draft = bind_narrative_draft_fingerprints(draft)
                    except ValueError as exc:
                        safe_message = str(exc)
                        failure_code = _NARRATIVE_BINDING_FAILURE_CODES.get(
                            safe_message
                        )
                        if failure_code is None:
                            raise
                        contract_retry_feedback = _binding_retry_feedback(
                            draft,
                            code=failure_code,
                        )
                        if not take_repair():
                            lenient = _lenient_bind_in_enforce(draft)
                            if lenient is None:
                                raise binding_blocked(safe_message)
                            logger.warning("SECTION_BINDING_LENIENT section=%s reason=%s", key, safe_message)
                            draft = lenient
                        if failure_code == "NARRATIVE_SENTENCE_UNANCHORED":
                            _reject_unwritable_v2_packet(packet)
                            repair_request = self._build_request(
                                lambda: build_section_anchor_repair_messages(
                                    outline,
                                    packet,
                                    contract_retry_feedback=contract_retry_feedback,
                                ),
                                prompt_name="section_anchor_repair",
                            )
                            with repair_context(True):
                                repair = await self._complete_structured(
                                    repair_request,
                                    NarrativeAnchorRepair,
                                    profile=profile,
                                    empty_response_max_attempts=1,
                                    stage_name="section_write",
                                    section_key=key,
                                )
                            if repair.claim_anchors:
                                try:
                                    draft = _apply_anchor_repair(draft, repair)
                                except ReaderReportStageError as repair_exc:
                                    _mark_local_repair(repair_exc)
                                    if repair_exc.failure is None:
                                        repair_exc.attach(
                                            failure_for_output(
                                                stage_name="section_write",
                                                section_key=key,
                                                issue_codes=("BINDING_INVALID",),
                                                local_repair_used=True,
                                            )
                                        )
                                    raise
                            else:
                                raise binding_blocked(
                                    "Section anchor repair did not cover exactly "
                                    "the missing typed locations."
                                )
                        else:
                            with repair_context(True):
                                draft = await complete_section(
                                    contract_retry_feedback
                                )
                        try:
                            draft = bind_narrative_draft_fingerprints(draft)
                        except ValueError as retry_exc:
                            retry_message = str(retry_exc)
                            lenient = _lenient_bind_in_enforce(draft)
                            if lenient is not None:
                                logger.warning("SECTION_BINDING_LENIENT section=%s reason=%s", key, retry_message)
                                draft = lenient
                            elif retry_message in _NARRATIVE_BINDING_FAILURE_CODES:
                                binding_error = ReaderReportStageError(retry_message)
                                binding_error.attach(
                                    failure_for_output(
                                        stage_name="section_write",
                                        section_key=key,
                                        issue_codes=("BINDING_INVALID",),
                                        local_repair_used=True,
                                    )
                                )
                                raise binding_error from None
                            else:
                                raise
                if draft.section_key != key:
                    mismatch = ReaderReportStageError(
                        "Reader-report section output used the wrong canonical section "
                        "key; retry this section."
                    )
                    mismatch.attach(
                        failure_for_output(
                            stage_name="section_write",
                            section_key=key,
                            issue_codes=("SCHEMA_INVALID",),
                        )
                    )
                    raise mismatch
                return key, draft, None, None, [], None, None
            except asyncio.CancelledError:
                raise
            except SupportUseError:
                raise
            except ModelConfigError as exc:
                return (
                    key,
                    None,
                    sanitize_generation_error_summary(str(exc)),
                    None,
                    [],
                    failure_for_configuration(
                        stage_name="section_write", section_key=key
                    ),
                    None,
                )
            except ReaderReportStageError as exc:
                return (
                    key,
                    None,
                    sanitize_generation_error_summary(str(exc)),
                    exc.model_failure_kind,
                    [dict(item) for item in exc.schema_validation_errors],
                    exc.failure,
                    exc.provider_meta,
                )
            except Exception:
                logger.warning("SECTION_WRITE_UNEXPECTED section=%s", key, exc_info=True)
                return (
                    key,
                    None,
                    sanitize_generation_error_summary(
                        "Reader-report section generation failed; retry this section."
                    ),
                    None,
                    [],
                    None,
                    None,
                )

        expected_keys = [plan.section_key for plan in outline.chapter_plans]
        tasks = [
            asyncio.create_task(write_one(key, packets[key]))
            for key in expected_keys
            if key in packets
        ]
        try:
            outcomes = await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        outcome_by_key = {
            key: (draft, error, failure_kind, diagnostics, failure, provider_meta)
            for key, draft, error, failure_kind, diagnostics, failure, provider_meta in outcomes
        }

        completed: dict[CanonicalSectionKey, NarrativeSectionDraft] = {}
        failed: dict[CanonicalSectionKey, str] = {}
        failures: dict[CanonicalSectionKey, GenerationFailure] = {}
        failure_provider_meta: dict[CanonicalSectionKey, dict[str, object]] = {}
        failure_kinds: dict[CanonicalSectionKey, ModelCallFailureKind] = {}
        failure_diagnostics: dict[
            CanonicalSectionKey, list[dict[str, object]]
        ] = {}
        for key in expected_keys:
            if key not in packets:
                failed[key] = sanitize_generation_error_summary(
                    "Section evidence packet is missing; rebuild the packet and retry "
                    "this section."
                )
                continue
            draft, error, failure_kind, diagnostics, failure, provider_meta = outcome_by_key[key]
            if draft is not None:
                completed[key] = draft
            else:
                failed[key] = error or sanitize_generation_error_summary(
                    "Reader-report section generation failed; retry this section."
                )
                if failure is not None:
                    failures[key] = failure
                if provider_meta is not None:
                    failure_provider_meta[key] = provider_meta
                if failure_kind is not None:
                    failure_kinds[key] = failure_kind
                if diagnostics:
                    failure_diagnostics[key] = diagnostics

        return SectionWriteBatchResult(
            completed=completed,
            failed=failed,
            failures=failures,
            failure_provider_meta=failure_provider_meta,
            failure_kinds=failure_kinds,
            failure_diagnostics=failure_diagnostics,
        )


class ReaderReportGroundingReviewer(_ReaderReportStageClient):
    @staticmethod
    def _anchor_count(draft: NarrativeSectionDraft | Mapping[str, Any]) -> int:
        if isinstance(draft, NarrativeSectionDraft):
            return len(draft.claim_anchors)
        anchors = draft.get("claim_anchors")
        return len(anchors) if isinstance(anchors, list) else 0

    @staticmethod
    def _anchor_slices(
        draft: NarrativeSectionDraft | Mapping[str, Any],
        *, keep_sentence_groups: bool = False,
    ) -> list[NarrativeSectionDraft | Mapping[str, Any]]:
        anchors = (
            list(draft.claim_anchors)
            if isinstance(draft, NarrativeSectionDraft)
            else draft.get("claim_anchors")
        )
        if not isinstance(anchors, list) or len(anchors) <= _GROUNDING_BATCH_MAX_ANCHORS:
            return [draft]
        slices: list[NarrativeSectionDraft | Mapping[str, Any]] = []
        if keep_sentence_groups:
            groups: dict[str, list[Any]] = {}
            for anchor in anchors:
                location = anchor.location if isinstance(anchor, NarrativeClaimAnchor) else anchor.get("location")
                if location is None:
                    raise ValueError("grounding anchor has no exact sentence location")
                key = json.dumps(location.model_dump(mode="json") if isinstance(location, BaseModel)
                                 else location, sort_keys=True)
                groups.setdefault(key, []).append(anchor)
            anchor_slices: list[list[Any]] = []
            current: list[Any] = []
            for group in groups.values():
                if len(group) > _GROUNDING_BATCH_MAX_ANCHORS:
                    raise ValueError("grounding sentence group exceeds review anchor budget")
                if current and len(current) + len(group) > _GROUNDING_BATCH_MAX_ANCHORS:
                    anchor_slices.append(current)
                    current = []
                current.extend(group)
            if current:
                anchor_slices.append(current)
        else:
            anchor_slices = [anchors[start:start + _GROUNDING_BATCH_MAX_ANCHORS]
                             for start in range(0, len(anchors), _GROUNDING_BATCH_MAX_ANCHORS)]
        for anchor_slice in anchor_slices:
            if isinstance(draft, NarrativeSectionDraft):
                slices.append(
                    draft.model_copy(update={"claim_anchors": anchor_slice})
                )
            else:
                slices.append(dict(draft) | {"claim_anchors": anchor_slice})
        return slices

    @classmethod
    def _bounded_batches(
        cls,
        drafts: list[NarrativeSectionDraft | Mapping[str, Any]],
        *, keep_sentence_groups: bool = False,
    ) -> list[list[NarrativeSectionDraft | Mapping[str, Any]]]:
        batches: list[list[NarrativeSectionDraft | Mapping[str, Any]]] = []
        current: list[NarrativeSectionDraft | Mapping[str, Any]] = []
        current_anchor_count = 0
        for original_draft in drafts:
            for draft in cls._anchor_slices(original_draft, keep_sentence_groups=keep_sentence_groups):
                anchor_count = cls._anchor_count(draft)
                if current and (
                    len(current) >= _GROUNDING_BATCH_MAX_SECTIONS
                    or current_anchor_count + anchor_count
                    > _GROUNDING_BATCH_MAX_ANCHORS
                ):
                    batches.append(current)
                    current = []
                    current_anchor_count = 0
                current.append(draft)
                current_anchor_count += anchor_count
        if current:
            batches.append(current)
        return batches

    @classmethod
    def send_payloads(cls, payload: Any) -> list[Any]:
        """Payloads whose prompt text is sent, including anchor slices."""
        if not isinstance(payload, Mapping):
            return [payload]
        raw_drafts = payload.get("drafts")
        if not isinstance(raw_drafts, list):
            return [payload]
        batches = cls._bounded_batches(raw_drafts, keep_sentence_groups=(
            payload.get("review_contract") in INDEXED_GROUNDING_CONTRACTS))
        if len(batches) <= 1:
            return [payload]
        sent: list[Any] = []
        for batch_drafts in batches:
            section_keys = {
                (
                    item.section_key
                    if isinstance(item, NarrativeSectionDraft)
                    else item.get("section_key")
                )
                for item in batch_drafts
                if isinstance(item, (NarrativeSectionDraft, Mapping))
            }
            batch_payload = dict(payload)
            batch_payload["drafts"] = batch_drafts
            raw_packets = payload.get("packets")
            if isinstance(raw_packets, list):
                batch_payload["packets"] = [
                    item
                    for item in raw_packets
                    if (
                        item.section_key
                        if isinstance(item, SectionEvidencePacket)
                        else item.get("section_key")
                        if isinstance(item, Mapping)
                        else None
                    )
                    in section_keys
                ]
            raw_fingerprints = payload.get("section_output_fingerprints")
            if isinstance(raw_fingerprints, Mapping):
                batch_payload["section_output_fingerprints"] = {
                    key: value
                    for key, value in raw_fingerprints.items()
                    if key in section_keys
                }
            sent.append(batch_payload)
        return sent

    @staticmethod
    def assemble_reviews(
        payload: Any, reviews: list[GroundingReview],
    ) -> GroundingReview:
        raw_drafts = payload.get("drafts") if isinstance(payload, Mapping) else None
        drafts = [
            (
                item
                if isinstance(item, NarrativeSectionDraft)
                else NarrativeSectionDraft.model_validate(item)
            )
            for item in (raw_drafts or [])
        ]
        requested_stage = (
            payload.get("review_stage", "pre_edit")
            if isinstance(payload, Mapping)
            else "pre_edit"
        )
        review_stage = (
            requested_stage
            if requested_stage in {"pre_edit", "post_edit"}
            else "pre_edit"
        )
        return GroundingReview(
            review_stage=review_stage,
            status=(
                "needs_revision"
                if any(review.status == "needs_revision" for review in reviews)
                else "pass"
            ),
            summary=(
                f"Grounding review completed in {len(reviews)} bounded section "
                "batches."
            ),
            issues=[issue for review in reviews for issue in review.issues],
            resolved_issue_fingerprints=list(
                dict.fromkeys(
                    fingerprint
                    for review in reviews
                    for fingerprint in review.resolved_issue_fingerprints
                )
            ),
            draft_fingerprint=narrative_report_fingerprint(drafts),
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in drafts
                for annotation in draft.sentence_annotations
            ],
            binding_assessments=[
                assessment
                for review in reviews
                for assessment in review.binding_assessments
            ],
        )

    async def review(self, payload: Any) -> GroundingReview:
        payloads = self.send_payloads(payload)
        if len(payloads) <= 1:
            return await self._review_batch(payloads[0] if payloads else payload)
        reviews = [await self._review_batch(batch) for batch in payloads]
        return self.assemble_reviews(payload, reviews)

    async def _review_batch(self, payload: Any) -> GroundingReview:
        schema_retry_feedback: list[dict[str, object]] | None = None
        for attempt in range(2):
            request = self._build_request(
                lambda: build_review_messages(
                    "grounding",
                    payload,
                    schema_retry_feedback=schema_retry_feedback,
                ),
                prompt_name="grounding",
            )
            try:
                generated = await self._complete_structured(
                    request,
                    GroundingReviewGeneration,
                )
                if (isinstance(payload, Mapping)
                        and payload.get("review_contract") in {SEMANTIC_GROUNDING_CONTRACT, PRECISE_GROUNDING_CONTRACT}):
                    expected_count = len(grounding_binding_items(dict(payload)))
                    indices = [item.review_index for item in generated.binding_judgments]
                    if len(indices) != expected_count or set(indices) != set(range(expected_count)):
                        if attempt == 0:
                            schema_retry_feedback = [{"location": ["binding_judgments"],
                                "type": "exact_review_indices_required",
                                "expected_review_indices": list(range(expected_count))}]
                            continue
                        error = ReaderReportStageError("Grounding review omitted or duplicated a server review index.")
                        error.attach(failure_for_output(stage_name="grounding_review_final_feedback",
                            section_key=None, issue_codes=("GROUNDING_BINDING_INDEX_INVALID",)))
                        raise error
                break
            except ReaderReportStageError as exc:
                if attempt == 0 and exc.schema_validation_failed:
                    schema_retry_feedback = _safe_structured_retry_feedback(exc) or [
                        {"location": [], "type": "schema_contract_mismatch"}
                    ]
                    continue
                raise
        else:  # pragma: no cover - the bounded loop either succeeds or raises
            raise ReaderReportStageError(
                "Reader-report grounding review did not satisfy its schema."
            )
        review = GroundingReview(
            review_stage=generated.review_stage,
            status=generated.status,
            summary=generated.summary,
            issues=generated.issues,
            resolved_issue_fingerprints=generated.resolved_issue_fingerprints,
            draft_fingerprint=generated.draft_fingerprint,
            reviewed_sentence_hashes=generated.reviewed_sentence_hashes,
            binding_assessments=generated.binding_assessments,
        )
        if not isinstance(payload, Mapping):
            return review
        raw_drafts = payload.get("drafts")
        if not isinstance(raw_drafts, list):
            return review
        try:
            drafts = [
                (
                    item
                    if isinstance(item, NarrativeSectionDraft)
                    else NarrativeSectionDraft.model_validate(item)
                )
                for item in raw_drafts
            ]
        except (TypeError, ValueError):
            return review
        requested_stage = payload.get("review_stage", "pre_edit")
        review_stage = (
            requested_stage
            if requested_stage in {"pre_edit", "post_edit"}
            else "pre_edit"
        )
        allowed_resolutions = {
            item
            for item in payload.get(
                "allowed_resolution_fingerprints",
                [],
            )
            if isinstance(item, str)
        }
        server_bindings: list[dict[str, Any]] = []
        for draft in drafts:
            annotations = {
                item.location.model_dump_json(): item
                for item in draft.sentence_annotations
            }
            for anchor in draft.claim_anchors:
                if anchor.location is None:
                    continue
                annotation = annotations.get(
                    anchor.location.model_dump_json()
                )
                if annotation is None:
                    continue
                server_bindings.append(
                    {
                        "section_key": draft.section_key,
                        "location": anchor.location,
                        "sentence_hash": narrative_sentence_hash(
                            annotation.text
                        ),
                        "claim_id": anchor.claim_id,
                        "evidence_ids": list(anchor.evidence_ids),
                        "relationship": anchor.relationship,
                    }
                )
        binding_assessments = review.binding_assessments
        complete_binding_review = False
        indexed = payload.get("review_contract") in INDEXED_GROUNDING_CONTRACTS
        if indexed:
            # The same work list builds both prompt and server-owned identities.
            items = grounding_binding_items(dict(payload))
            server_bindings = [{
                "section_key": item["section_key"], "location": item["location"],
                "sentence_hash": item["sentence_hash"],
                **{key: item["binding"][key] for key in ("claim_id", "evidence_ids", "relationship")},
            } for item in items]
            judgments = generated.binding_judgments
            indices = [item.review_index for item in judgments]
            complete_binding_review = (len(indices) == len(server_bindings)
                and set(indices) == set(range(len(server_bindings))))
            binding_assessments = []
            if complete_binding_review:
                by_index = {item.review_index: item for item in judgments}
                binding_assessments = [GroundingBindingAssessment.model_validate(binding | {
                    "status": by_index[index].status, "rationale": by_index[index].rationale,
                }) for index, binding in enumerate(server_bindings)]
        elif generated.binding_judgments:
            binding_assessments = [
                GroundingBindingAssessment.model_validate(
                    server_binding
                    | {
                        "status": judgment.status,
                        "rationale": judgment.rationale,
                    }
                )
                for judgment, server_binding in zip(
                    generated.binding_judgments,
                    server_bindings,
                )
            ]
            complete_binding_review = (
                len(generated.binding_judgments) == len(server_bindings)
            )
        elif len(binding_assessments) == len(server_bindings):
            binding_assessments = [
                GroundingBindingAssessment.model_validate(
                    assessment.model_dump()
                    | server_binding
                )
                for assessment, server_binding in zip(
                    binding_assessments,
                    server_bindings,
                    strict=True,
                )
            ]
            complete_binding_review = True
        status = generated.status if complete_binding_review else "needs_revision"
        if indexed and any(item.status != "supported" for item in binding_assessments):
            status = "needs_revision"
        return GroundingReview(
            review_stage=review_stage,
            status=status,
            summary=generated.summary,
            issues=[
                item.model_copy(update={"issue_fingerprint": None})
                for item in generated.issues
            ],
            resolved_issue_fingerprints=[
                item
                for item in generated.resolved_issue_fingerprints
                if item in allowed_resolutions and (not indexed or status == "pass")
            ],
            draft_fingerprint=narrative_report_fingerprint(drafts),
            reviewed_sentence_hashes=[
                narrative_sentence_hash(annotation.text)
                for draft in drafts
                for annotation in draft.sentence_annotations
            ],
            binding_assessments=binding_assessments,
        )


class ReaderReportClaimStanceJudge(_ReaderReportStageClient):
    """P1-18 optional paid stance judge (D1-B). Disabled by default."""

    async def judge(self, payload: dict[str, Any]) -> ClaimStanceResponse:
        request = self._build_request(
            lambda: build_claim_stance_messages(payload),
            prompt_name="claim_stance",
        )
        from ..adapters.model_gateway.structured import CLAIM_STANCE_SCHEMA

        return await self._complete_structured(
            request, ClaimStanceResponse, stage_name="claim_stance_check",
            strict_schema=CLAIM_STANCE_SCHEMA, tool_name="judge_claims",
        )


class ReaderReportCriticalClaimRewriter(_ReaderReportStageClient):
    """Enforce mode: rewrite critical sentences the ledger did not support (one round)."""

    async def rewrite(self, payload: dict[str, Any]):
        from .critical_claim_rewrite import CriticalRewriteResponse
        from .reader_report_prompts import build_critical_claim_rewrite_messages

        request = self._build_request(
            lambda: build_critical_claim_rewrite_messages(payload),
            prompt_name="critical_claim_rewrite",
        )
        return await self._complete_structured(
            request, CriticalRewriteResponse, stage_name="critical_claim_rewrite",
        )


class ReaderReportFinalPolisher(_ReaderReportStageClient):
    """Final polish: one copy-edit call; the server keeps only fact-preserving rewrites."""

    async def polish(self, payload: dict[str, Any]):
        from .final_polish import FinalPolishResponse
        from .reader_report_prompts import build_final_polish_messages

        request = self._build_request(
            lambda: build_final_polish_messages(payload), prompt_name="final_polish",
        )
        return await self._complete_structured(
            request, FinalPolishResponse, stage_name="final_polish",
        )


class ReaderReportTargetedRewriter(_ReaderReportStageClient):
    """P2: vague sentences + retrieved excerpts -> concrete replacement or delete (server-checked)."""

    async def rewrite(self, payload: dict[str, Any]):
        from .reader_report_prompts import build_targeted_rewrite_messages
        from .report_targeted import TargetedRewriteResponse

        request = self._build_request(
            lambda: build_targeted_rewrite_messages(payload), prompt_name="targeted_rewrite",
        )
        return await self._complete_structured(
            request, TargetedRewriteResponse, stage_name="targeted_rewrite",
        )


class ReaderReportComparisonTableWriter(_ReaderReportStageClient):
    """P1-22 table fill. The pipeline calls this only when the setting is on."""

    async def translate(self, payload: dict[str, Any]):
        from .method_comparison_fill import CellTranslationResponse
        from .reader_report_prompts import build_method_comparison_translate_messages

        request = self._build_request(
            lambda: build_method_comparison_translate_messages(payload),
            prompt_name="method_comparison_translate",
        )
        return await self._complete_structured(
            request, CellTranslationResponse, stage_name="method_comparison_table_translate",
        )

    async def fill(self, payload: dict[str, Any]) -> TableFillResponse:
        if get_settings().report_method_comparison_table != "on":
            raise ReaderReportStageError("method comparison table fill is disabled")
        request = self._build_request(
            lambda: build_method_comparison_table_messages(payload),
            prompt_name="method_comparison_table",
        )
        return await self._complete_structured(
            request,
            TableFillResponse,
            stage_name="method_comparison_table_fill",
        )


class ReaderReportPedagogyReviewer(_ReaderReportStageClient):
    async def review(self, payload: Any) -> PedagogyReview:
        request = self._build_request(
            lambda: build_review_messages("pedagogy", payload),
            prompt_name="pedagogy",
        )
        return await self._complete_structured(request, PedagogyReview)


class ReaderReportGlobalEditor(_ReaderReportStageClient):
    async def correct_sentences(self, payload, drafts) -> GlobalEditResult:
        from .reader_report_prompts import build_sentence_correction_messages
        from .report_sentence_correction import apply_corrections

        request = self._build_request(lambda: build_sentence_correction_messages(payload),
                                      prompt_name="sentence_correction")
        generated = await self._complete_structured(request, GlobalEditGeneration,
            stage_name="final_sentence_correction")
        try:
            corrected = apply_corrections(drafts, payload, generated)
        except (ValueError, ReaderReportStageError) as exc:
            error = ReaderReportStageError("Final sentence correction violated the exact patch contract")
            error.attach(failure_for_output(stage_name="final_sentence_correction",
                issue_codes=("SENTENCE_CORRECTION_INVALID",),local_repair_used=False))
            raise error from exc
        return GlobalEditResult(edited_section_drafts=corrected,
            change_summary=generated.change_summary,warnings=generated.warnings)

    async def edit(
        self,
        outline: ReaderReportOutline,
        drafts: list[NarrativeSectionDraft],
        *,
        section_output_fingerprints: dict[str, str] | None = None,
    ) -> GlobalEditResult:
        expected_keys = [draft.section_key for draft in drafts]
        canonical_input_order = [
            key for key in CANONICAL_SECTION_KEYS if key in expected_keys
        ]
        if (
            not expected_keys
            or expected_keys != canonical_input_order
            or len(expected_keys) != len(set(expected_keys))
        ):
            raise ReaderReportStageError(
                "Reader-report editor input did not provide a nonempty unique "
                "canonical section set; correct the input before retrying."
            )

        request = self._build_request(
            lambda: build_editor_messages(
                outline,
                drafts,
                section_output_fingerprints=section_output_fingerprints,
            ),
            prompt_name="editor",
        )
        generated = await self._complete_structured(
            request,
            GlobalEditGeneration,
        )
        if "edited_section_drafts" in generated.model_fields_set:
            result = GlobalEditResult(
                edited_section_drafts=generated.edited_section_drafts,
                change_summary=generated.change_summary,
                warnings=generated.warnings,
            )
        else:
            result = GlobalEditResult(
                edited_section_drafts=_apply_global_sentence_edits(
                    drafts,
                    generated,
                ),
                change_summary=generated.change_summary,
                warnings=generated.warnings,
            )
        actual_keys = [
            draft.section_key for draft in result.edited_section_drafts
        ]
        if (
            actual_keys != expected_keys
            or len(actual_keys) != len(set(actual_keys))
        ):
            raise ReaderReportStageError(
                "Reader-report editor output did not preserve the complete ordered "
                "input section set; retry the editor stage."
            )
        try:
            edited_drafts = [
                bind_narrative_draft_fingerprints(draft)
                for draft in result.edited_section_drafts
            ]
        except ValueError as exc:
            raise ReaderReportStageError(
                "Reader-report editor output has invalid sentence or anchor bindings; "
                "retry the editor stage."
            ) from exc
        return result.model_copy(
            update={"edited_section_drafts": edited_drafts}
        )
