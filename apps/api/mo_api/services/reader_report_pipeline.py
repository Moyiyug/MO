"""Durable orchestration for the reader-ready Report V3 narrative projection."""

from __future__ import annotations

import hashlib
import inspect
import json
import re
import logging
import os
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace, dataclass
from datetime import datetime, timezone
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlmodel import Session

from ..config import get_settings
from ..adapters.model_gateway import gateway as model_gateway_module
from ..adapters.model_gateway.gateway import ModelGateway
from ..adapters.model_gateway.recipes import get_recipe
from ..models.enums import OutputLanguage
from ..models.paper import NO_GOOD_PAPERS
from ..models.reader_report import (
    GlobalEditResult,
    GroundingReview,
    NarrativeSectionDraft,
    PedagogyReview,
    ReaderReportOutline,
    SectionEvidencePacket,
)
from ..models.report_generation_stage import (
    ReportGenerationStageResult,
    ReportGenerationStageStatus,
)
from ..models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    CanonicalSectionKey,
    FeedbackCategory,
    GapItem,
    PublicationLevel,
    ReportSnapshot,
    ReportSnapshotProvenance,
    ReportSnapshotStatus,
    RevisionDirective,
)
from ..models.research_artifact import ArtifactType, ResearchArtifact
from ..storage.report_v3_repository import (
    ReportGenerationStageAmbiguous,
    ReportGenerationStageRepository,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
    SnapshotVersionConflict,
)
from .reader_report_evidence import SectionEvidencePacketBuilder
from .reader_report_llm import (
    ReaderReportClaimStanceJudge,
    ReaderReportCriticalClaimRewriter,
    ReaderReportFinalPolisher,
    ReaderReportTargetedRewriter,
    ReaderReportComparisonTableWriter,
    ReaderReportGlobalEditor,
    ReaderReportGroundingReviewer,
    ReaderReportOutlinePlanner,
    ReaderReportPedagogyReviewer,
    ReaderReportSectionWriter,
    ReaderReportStageError,
    _apply_bounded_section_revision,
)
from .reader_report_outline import ReaderReportOutlineFinalizer
from .reader_report_prompts import ReaderReportPromptLoader
from .reader_report_renderer import ReaderReadyReportRenderer
from .reader_report_validation import (
    ReaderReportValidator,
    canonical_grounding_issue_fingerprint,
    narrative_report_fingerprint,
    narrative_sentence_hash,
)
from .artifact_validation import ValidationIssue
from .report_context import (
    ReportContext,
    source_fingerprint,
    stored_artifacts_describe_current_research,
)
from .report_publication import gap_summary_from_ledger, publication_level_for
from .research_quality import ReportQualityGate


def frozen_evidence_manifest(evidence_items) -> dict[str, object] | None:
    rows = [
        {"id": item.id, "quote_or_summary": item.quote_or_summary}
        for item in evidence_items
        if isinstance(getattr(item, "quote_or_summary", None), str)
    ]
    return {"evidence": rows} if rows else None


def attach_cited_evidence(snapshot, packets):
    """Record each chapter's local reader refs (E01…) → evidence id from its packet."""
    from ..models.report_v3 import CitedEvidenceRef

    sections = []
    for section in snapshot.sections:
        packet = packets.get(section.key) if hasattr(packets, "get") else None
        rows = []
        seen = set()
        for item in getattr(packet, "evidence", None) or []:
            ref = getattr(item, "reader_ref", None)
            evidence_id = getattr(item, "evidence_id", None)
            if isinstance(ref, str) and isinstance(evidence_id, str) and ref not in seen:
                seen.add(ref)
                rows.append(CitedEvidenceRef(ref=ref, evidence_id=evidence_id))
        sections.append(section.model_copy(update={"cited_evidence": rows}))
    return snapshot.model_copy(update={"sections": sections})



def _gap_template(task) -> str:
    """Paper-only reports have no repository evidence; their gap threshold is literature_review (0.40)."""
    if getattr(task, "research_mode", "repo") == "paper_only":
        return "literature_review"
    return task.template or "research_landscape"


class ReaderReportPipelineError(RuntimeError):
    """A safe orchestration failure that requires an explicit recovery action."""

    def __init__(
        self,
        message: str = "",
        *args,
        failure_code: str | None = None,
        failure: object | None = None,
    ) -> None:
        from .report_generation_failure import GenerationFailure, exception_failure_code

        super().__init__(message, *args)
        self.failure = failure if isinstance(failure, GenerationFailure) else None
        if self.failure is not None and failure_code is None:
            failure_code = exception_failure_code(self.failure)
        self.failure_code = failure_code
        if self.failure is not None:
            self.request_state = self.failure.request_state
        self.stage_id: str | None = None
        self.stage_input_fingerprint: str | None = None
        self.provider_meta: dict[str, object] | None = None


class ReaderReportPipelineUnavailable(ReaderReportPipelineError):
    """The injected gateway cannot resolve reader-report routes safely."""


@dataclass(frozen=True)
class ReaderReportStageIdentity:
    logical_route: str
    prompt_version: str
    model_profile_id: str
    paid: bool
    profile_config: dict[str, object] | None = None
    recipe_config: dict[str, object] | None = None


_T = TypeVar("_T")
logger = logging.getLogger(__name__)
_PROMPT_ROUTES = {
    "claim_stance_check": ("claim_stance", "report.claim_stance"),
    "final_polish": ("final_polish", "report.section"),
    "targeted_rewrite": ("targeted_rewrite", "report.section"),
    "section_verbalize_repair_batch": ("section_slots_repair_batch", "report.section"),
    "claim_stance_recheck": ("claim_stance", "report.claim_stance"),
    "critical_claim_rewrite": ("critical_claim_rewrite", "report.section_repair"),
    "method_comparison_table_fill": ("method_comparison_table", "report.comparison_table"),
    "method_comparison_table_translate": ("method_comparison_translate", "report.comparison_table"),
    "outline_candidate": ("outline", "report.outline"),
    "outline_repair": ("outline_repair", "report.outline"),
    "section_write": ("section", "report.section"),
    "section_write_cited": ("section_cited", "report.section"),
    "section_verbalize": ("section_slots", "report.section"),
    "section_verbalize_repair": ("section_slots", "report.section"),
    "section_support_regeneration": ("section", "report.section"),
    "section_post_edit_support_regeneration": ("section", "report.section"),
    "section_grounding_regeneration": ("section", "report.section"),
    "section_post_edit_grounding_regeneration": (
        "section",
        "report.section",
    ),
    "section_pedagogy_regeneration": ("section", "report.section"),
    "section_final_validation_regeneration": ("section", "report.section"),
    "section_final_feedback_regeneration": ("section", "report.section"),
    "section_final_precise_regeneration": ("section", "report.section_repair"),
    "final_sentence_correction": ("sentence_correction", "report.section_repair"),
    "grounding_review": ("grounding", "report.grounding"),
    "grounding_review_post_edit": ("grounding", "report.grounding"),
    "grounding_review_final": ("grounding", "report.grounding"),
    "grounding_review_final_repair": ("grounding", "report.grounding"),
    "grounding_review_final_feedback": ("grounding", "report.grounding"),
    "grounding_review_final_precise": ("grounding", "report.grounding_precise"),
    "grounding_review_final_sentences": ("grounding", "report.grounding_precise"),
    "pedagogy_review": ("pedagogy", "report.pedagogy"),
    "constrained_editor": ("editor", "report.editor"),
}
_SUPPORTED_OUTLINE_REPAIR_CODES = {
    "RESEARCH_OBJECT_MISMATCH",
    "CHAPTER_REQUIRED_IDEA_MISSING",
    "CHAPTER_REQUIRED_CLAIM_MISSING",
    "LEARNING_OBJECTIVE_UNCOVERED",
}


def reader_snapshot_identity(mode: str) -> dict[str, str]:
    """V2 workflow identity is independent of schema_version."""
    if mode != "v2":
        return {}
    return {
        "narrative_workflow_version": "reader-support-v2",
        "reader_contract_version": "reader-support-v2",
    }


def _fingerprint(value: object) -> str:
    raw = json.dumps(
        value,
        default=lambda item: (
            item.model_dump(mode="json") if isinstance(item, BaseModel) else str(item)
        ),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def _bounded_revision_feedback(header: str, lines: Sequence[str]) -> str:
    feedback = header.strip()
    for raw_line in lines:
        line = " ".join(raw_line.split()).strip()
        if not line:
            continue
        addition = f"\n- {line}"
        if len(feedback) + len(addition) > 4000:
            break
        feedback += addition
    return feedback


def _grounding_revision_directives(
    review: GroundingReview,
    targets: Sequence[CanonicalSectionKey],
    *,
    semantic_locations: Mapping[CanonicalSectionKey, set[str]] | None = None,
    packets: Mapping[CanonicalSectionKey, object] | None = None,
) -> dict[CanonicalSectionKey, RevisionDirective]:
    directives: dict[CanonicalSectionKey, RevisionDirective] = {}
    for target in targets:
        lines = []
        packet = (packets or {}).get(target)
        uses = sorted({use for entry in getattr(packet, "selected_support_entries", ())
                       for use in entry.allowed_uses})
        if uses and "source_attribution" not in uses:
            lines.append(
                "The packet permits only these support uses: " + ", ".join(uses)
                + ". Do not use source_attributed_claim: assertion -> claim, planned_action -> proposal, "
                "gap_notice -> limitation, scope -> boundary. Explicit attribution can be written with kind=claim "
                "when the selected row allows assertion. A review asking you to name the source does not "
                "change the row's allowed_uses. Keep both the rewritten statement and its binding within "
                "that row's factual boundary."
            )
        for issue in review.issues:
            if issue.section_key != target:
                continue
            context = [f"code={issue.issue_code}"]
            if issue.paragraph_anchor:
                context.append(f"paragraph={issue.paragraph_anchor}")
            if issue.claim_id:
                context.append(f"claim={issue.claim_id}")
            if issue.evidence_ids:
                context.append(f"evidence={','.join(issue.evidence_ids)}")
            lines.append(
                f"{' '.join(context)}; {issue.revision_instruction}"
            )
        for assessment in review.binding_assessments:
            if (
                assessment.section_key != target
                or assessment.status != "unsupported"
            ):
                continue
            location = assessment.location
            context = [
                "code=UNSUPPORTED_BINDING",
                f"field={location.field.value}",
                f"sentence={location.sentence_index}",
                f"claim={assessment.claim_id}",
            ]
            if location.paragraph_anchor:
                context.append(f"paragraph={location.paragraph_anchor}")
            if location.item_index is not None:
                context.append(f"item={location.item_index}")
            if assessment.evidence_ids:
                context.append(
                    f"evidence={','.join(assessment.evidence_ids)}"
                )
            lines.append(
                f"{' '.join(context)}; rewrite only this exact sentence so "
                f"it is source-faithful: {assessment.rationale}"
            )
        for location_key in sorted(
            (semantic_locations or {}).get(target, set())
        ):
            lines.append(
                "code=DETERMINISTIC_SOURCE_CLAUSE_MISMATCH "
                f"location={location_key}; rewrite only this exact factual "
                "sentence so its core subject, predicate, object, relationship, "
                "scope, and strength follow the bound source clause verbatim"
            )
        directives[target] = RevisionDirective(
            target_section=target,
            feedback_category="evidence_boundary",
            feedback=_bounded_revision_feedback(
                "Revise only this section's flagged sentences. Keep the supplied "
                "SectionEvidencePacket authoritative and do not add claims, entities, "
                "numbers, or evidence IDs.",
                lines,
            ),
        )
    return directives


def _without_ledger_adjudicated(issues):
    """Under enforce the evidence ledger adjudicates these codes; no paid v2 repair or block for them."""
    if get_settings().report_evidence_gate_mode != "enforce":
        return issues
    from .evidence_gate import LEDGER_ADJUDICATED_CODES

    return [issue for issue in issues if issue.code not in LEDGER_ADJUDICATED_CODES]


def _ledger_may_adjudicate(exc: BaseException) -> bool:
    """True when a failed grounding regeneration can fall back to the reviewed drafts.

    Only in enforce mode, and only for model-output format failures. Budget, authorization,
    transport, and configuration failures still propagate unchanged.
    """
    if get_settings().report_evidence_gate_mode != "enforce":
        return False
    from .report_budget import ReportBudgetExceeded
    from .smoke_authorization import SmokeAuthorizationError

    current: BaseException | None = exc
    seen: set[int] = set()
    found_format = False
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (ReportBudgetExceeded, SmokeAuthorizationError)):
            return False
        failure = getattr(current, "failure", None)
        if failure is not None:
            if "BUDGET_EXHAUSTED" in getattr(failure, "issue_codes", ()):
                return False
            if getattr(failure, "category", None) != "format":
                return False
            found_format = True
        current = current.__cause__
    return found_format


def _grounding_revision_location_keys(
    review: GroundingReview,
    drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
    targets: Sequence[CanonicalSectionKey],
) -> dict[CanonicalSectionKey, set[str]]:
    result = {target: set() for target in targets}
    for assessment in review.binding_assessments:
        if (
            assessment.status == "unsupported"
            and assessment.section_key in result
        ):
            result[assessment.section_key].add(
                assessment.location.model_dump_json()
            )
    for issue in review.issues:
        if issue.section_key not in result:
            continue
        draft = drafts[issue.section_key]
        matches: set[str] = set()
        if issue.paragraph_anchor:
            matches.update(
                annotation.location.model_dump_json()
                for annotation in draft.sentence_annotations
                if annotation.location.paragraph_anchor == issue.paragraph_anchor
            )
        if issue.claim_id:
            matches.update(
                anchor.location.model_dump_json()
                for anchor in draft.claim_anchors
                if anchor.location is not None
                and anchor.claim_id == issue.claim_id
            )
        result[issue.section_key].update(matches)
    return result


def _merge_grounding_reviews(
    previous: GroundingReview,
    refreshed: GroundingReview,
    *,
    drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
    refreshed_sections: Sequence[CanonicalSectionKey],
) -> GroundingReview:
    refreshed_set = set(refreshed_sections)
    issues = [
        issue for issue in previous.issues if issue.section_key not in refreshed_set
    ] + list(refreshed.issues)
    assessments = [
        item
        for item in previous.binding_assessments
        if item.section_key not in refreshed_set
    ] + list(refreshed.binding_assessments)
    return GroundingReview(
        review_stage="post_edit",
        status=(
            "needs_revision"
            if (
                refreshed.status == "needs_revision"
                or issues
                or any(item.status == "unsupported" for item in assessments)
            )
            else "pass"
        ),
        summary=(
            "Grounding review refreshed only changed sections and reused exact "
            "unchanged-section judgments."
        ),
        issues=issues,
        resolved_issue_fingerprints=list(
            dict.fromkeys(
                [
                    *previous.resolved_issue_fingerprints,
                    *refreshed.resolved_issue_fingerprints,
                ]
            )
        ),
        draft_fingerprint=narrative_report_fingerprint(
            [drafts[key] for key in CANONICAL_SECTION_KEYS]
        ),
        reviewed_sentence_hashes=[
            narrative_sentence_hash(annotation.text)
            for key in CANONICAL_SECTION_KEYS
            for annotation in drafts[key].sentence_annotations
        ],
        binding_assessments=assessments,
    )


def _pedagogy_revision_directives(
    review: PedagogyReview,
    targets: Sequence[CanonicalSectionKey],
) -> dict[CanonicalSectionKey, RevisionDirective]:
    directives: dict[CanonicalSectionKey, RevisionDirective] = {}
    for target in targets:
        lines = [
            f"code={issue.issue_code}; {issue.revision_instruction}"
            for issue in review.issues
            if issue.section_key == target
        ]
        directives[target] = RevisionDirective(
            target_section=target,
            feedback_category="structure",
            feedback=_bounded_revision_feedback(
                "Improve only the teaching structure of this section while preserving "
                "its exact evidence boundary, claims, uncertainty, and limitations.",
                lines,
            ),
        )
    return directives


def _pedagogy_revision_location_keys(review, drafts, targets) -> dict:
    result = {}
    for target in targets:
        anchors = {
            issue.paragraph_anchor
            for issue in review.issues
            if issue.section_key == target and issue.paragraph_anchor
        }
        if not anchors:
            continue
        keys = {
            annotation.location.model_dump_json()
            for annotation in drafts[target].sentence_annotations
            if annotation.location.paragraph_anchor in anchors
        }
        if keys:
            result[target] = keys
    return result


def _unwritable_support_code(exc: BaseException) -> str | None:
    from .report_chapter_support import UNWRITABLE_RECOVERY_CODES

    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for name in ("code", "failure_code"):
            code = getattr(current, name, None)
            if code in UNWRITABLE_RECOVERY_CODES:
                return str(code)
        current = current.__cause__
    return None


def _unwritable_pipeline_error(
    code: str,
    *,
    stage_name: str = "section_write",
    section_key: CanonicalSectionKey | None = None,
) -> ReaderReportPipelineError:
    from .report_chapter_support import UNWRITABLE_PUBLIC_MESSAGE
    from .report_generation_failure import failure_for_unwritable

    error = ReaderReportPipelineError(
        UNWRITABLE_PUBLIC_MESSAGE,
        failure_code=code,
        failure=failure_for_unwritable(
            code, stage_name=stage_name, section_key=section_key
        ),
    )
    error.request_state = "not_sent"
    return error


def _is_retryable_outline_contract_failure(exc: BaseException) -> bool:
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ReaderReportStageError):
            if current.schema_validation_errors:
                return True
            summary = str(current).casefold()
            return any(
                marker in summary
                for marker in (
                    "json repair",
                    "syntax repair",
                    "valid json",
                    "duplicate json",
                )
            )
        current = current.__cause__
    return False


def _recovery_retry_active(engine, task_id: str) -> bool:
    """True when this run executes under an approved report-recovery grant."""
    from .report_budget import lookup_active_grant_id

    grant_id = lookup_active_grant_id(engine, task_id)
    if not grant_id:
        return False
    try:
        with engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT mode FROM report_budget_grants WHERE id = ?", (grant_id,)
            ).first()
    except Exception:  # noqa: BLE001
        return False
    return bool(row) and str(row[0]) == "recovery"


def strict_gap_fallback(claims, verdicts, traces, docs, plan) -> int:
    """Swap every unsupported model sentence for its templates. Returns swaps."""
    from . import slot_report as sr

    placed: set[str] = set()
    by_text = {
        (t.section_key, _norm_text(t.text)): t
        for t in traces
        if t.source in ("llm", "polished")
    }
    swapped = 0
    for claim in claims:
        if verdicts.get(claim.claim_key) == "supported":
            continue
        trace = by_text.get((claim.section_key, _norm_text(claim.text)))
        if trace is None or claim.section_key not in docs:
            continue
        slot_ids = [] if trace.reason == "support" else list(trace.slot_ids)
        if sr.replace_with_templates(docs[claim.section_key], plan, trace.text, slot_ids, placed):
            swapped += 1
            trace.source, trace.reason = "replaced", f"recovery:{verdicts.get(claim.claim_key)}"
    return swapped


def _close_to_slots(plan, section_key: str, trace) -> bool:
    """A verbalized fact sentence that is roughly the size of the slot statements it covers."""
    chapter = plan.chapters.get(section_key)
    if chapter is None or not trace.slot_ids:
        return False
    slots = [s for s in chapter.slots if s.slot_id in set(trace.slot_ids)]
    if not slots or any(s.kind != "fact" for s in slots):
        return False
    budget = sum(len(s.template) for s in slots)
    return len(trace.text) <= 1.5 * budget + 20


def _derived_only(slot_ids) -> bool:
    """Slots the server computes (decision rules S7-r*, conclusion echoes S1-d*/S1-k*)."""
    ids = list(slot_ids or [])
    return bool(ids) and all(re.match(r"^S(7-r|1-d|1-k)", sid) for sid in ids)


def _evidence_quotes(packets) -> dict[str, str]:
    """Quote text keyed by the stored evidence id.

    SectionEvidenceItem uses evidence_id. SectionEvidencePacketV2.evidence is
    tuple[EvidenceItem, ...], and EvidenceItem's key is id.
    """
    from .slot_report import evidence_record_id

    quotes: dict[str, str] = {}
    for key in CANONICAL_SECTION_KEYS:
        for item in getattr(packets[key], "evidence", []) or []:
            quotes[evidence_record_id(item)] = item.quote_or_summary
    return quotes


def _norm_text(text: str) -> str:
    return "".join(str(text or "").split())


def numbers_in_value(value: str) -> bool:
    return any(ch.isdigit() for ch in str(value or ""))


class DefaultReaderReportStages:
    """Configured ModelGateway clients behind a small orchestration protocol."""

    def __init__(self, gateway: ModelGateway | None = None) -> None:
        gateway = gateway or model_gateway_module.get_model_gateway()
        if not hasattr(gateway, "store"):
            raise ReaderReportPipelineUnavailable(
                "Reader-ready model routing is unavailable"
            )
        self._gateway = gateway
        self._prompts = ReaderReportPromptLoader()
        self._outline = ReaderReportOutlinePlanner(gateway=gateway)
        self._sections = ReaderReportSectionWriter(gateway=gateway)
        self._grounding = ReaderReportGroundingReviewer(gateway=gateway)
        self._claim_stance = ReaderReportClaimStanceJudge(gateway=gateway)
        self._critical_rewrite = ReaderReportCriticalClaimRewriter(gateway=gateway)
        self._final_polish = ReaderReportFinalPolisher(gateway=gateway)
        self._targeted = ReaderReportTargetedRewriter(gateway=gateway)
        self._comparison_table = ReaderReportComparisonTableWriter(gateway=gateway)
        self._pedagogy = ReaderReportPedagogyReviewer(gateway=gateway)
        self._editor = ReaderReportGlobalEditor(gateway=gateway)

    def identity(self, stage_name: str) -> ReaderReportStageIdentity:
        if stage_name not in _PROMPT_ROUTES:
            return ReaderReportStageIdentity(
                logical_route="deterministic",
                prompt_version="deterministic-v1",
                model_profile_id="deterministic",
                paid=False,
            )
        prompt_name, recipe_id = _PROMPT_ROUTES[stage_name]
        try:
            recipe = get_recipe(recipe_id)
            profile = self._gateway.resolve_role(recipe.role)
        except Exception:
            raise ReaderReportPipelineError(
                "Reader-ready report model route is not configured"
            ) from None
        # Resolve before ownership is claimed so a configuration error cannot be
        # mistaken for an ambiguous paid call.
        if not profile or not profile.capabilities.text or not profile.capabilities.json_mode:
            raise ReaderReportPipelineError(
                "Reader-ready report model profile lacks required capabilities"
            )
        from .report_stage_identity import semantic_profile_config, semantic_recipe_config

        return ReaderReportStageIdentity(
            logical_route=recipe_id,
            prompt_version=self._prompts.load(prompt_name).version,
            model_profile_id=profile.id,
            paid=True,
            profile_config=semantic_profile_config(profile),
            recipe_config=semantic_recipe_config(recipe),
        )

    async def plan_outline(
        self,
        context,
        artifact_summaries,
        *,
        attempt: int = 1,
        retry_feedback: list[str] | None = None,
    ):
        return await self._outline.plan(
            context,
            artifact_summaries,
            attempt=attempt,
            retry_feedback=retry_feedback,
        )

    async def repair_outline(
        self,
        outline,
        context,
        artifact_summaries,
        *,
        blocking_issue_codes: list[str],
        retry_feedback: list[str],
    ):
        return await self._outline.repair(
            outline,
            context,
            artifact_summaries,
            blocking_issue_codes=blocking_issue_codes,
            retry_feedback=retry_feedback,
        )

    async def write_section(
        self,
        outline,
        packet,
        *,
        revision: RevisionDirective | None = None,
        previous_draft: NarrativeSectionDraft | None = None,
    ):
        result = await self._sections.write_all(
            outline,
            {packet.section_key: packet},
            revision_request=revision,
            previous_drafts=(
                {packet.section_key: previous_draft}
                if previous_draft is not None
                else None
            ),
        )
        draft = result.completed.get(packet.section_key)
        if draft is None:
            failure = ReaderReportStageError(
                result.failed.get(
                    packet.section_key,
                    "Reader-ready required section generation failed",
                )
            )
            failure.model_failure_kind = result.failure_kinds.get(packet.section_key)
            failure.schema_validation_errors = tuple(
                result.failure_diagnostics.get(packet.section_key, [])
            )
            stored = result.failures.get(packet.section_key)
            if stored is not None:
                failure.failure = stored
                failure.request_state = stored.request_state
            failure.provider_meta = result.failure_provider_meta.get(packet.section_key)
            raise failure
        return draft

    def grounding_send_payloads(self, payload):
        return ReaderReportGroundingReviewer.send_payloads(payload)

    async def review_grounding(self, payload):
        return await self._grounding.review(payload)

    async def review_pedagogy(self, payload):
        return await self._pedagogy.review(payload)

    async def judge_claim_stance(self, payload):
        return await self._claim_stance.judge(payload)

    async def repair_slots_batch(self, payload):
        return await self._sections.repair_batch(payload)

    async def polish_report(self, payload):
        return await self._final_polish.polish(payload)

    async def targeted_rewrite(self, payload):
        return await self._targeted.rewrite(payload)

    async def translate_table_cells(self, payload):
        return await self._comparison_table.translate(payload)

    async def rewrite_critical_claims(self, payload):
        return await self._critical_rewrite.rewrite(payload)

    async def fill_method_comparison_table(self, payload):
        return await self._comparison_table.fill(payload)

    async def write_section_cited(self, outline, packet, *, catalog):
        return await self._sections.write_cited(outline, packet, catalog=catalog)

    async def verbalize_section(self, payload, *, stage_name: str = "section_verbalize"):
        return await self._sections.verbalize(payload, stage_name=stage_name)

    async def edit(self, outline, drafts, *, section_output_fingerprints=None):
        return await self._editor.edit(
            outline,
            list(drafts),
            section_output_fingerprints=section_output_fingerprints,
        )

    async def correct_sentences(self, payload, drafts):
        return await self._editor.correct_sentences(payload, drafts)


def _figures_for_snapshot(mechanism):
    """Draw one static figure per phase. No mechanism means no figures."""
    if mechanism is None:
        return []
    from .mechanism.figure_layout import build_figures

    return build_figures(mechanism)



def _reraise_account_failure(exc: BaseException) -> None:
    """An optional stage may fall back on a model hiccup, never on an empty account: every
    later call fails the same way, so the report stops with the real reason instead of
    shipping template text."""
    from ..adapters.model_gateway.gateway import account_error_code

    if account_error_code(exc) is not None:
        raise exc

class ReaderReadyReportPipeline:
    def __init__(
        self,
        session: Session,
        *,
        context,
        artifacts,
        operation_key: str,
        stages=None,
        validator=None,
        outline_finalizer=None,
        packet_builder=None,
        renderer=None,
        quality_gate=None,
        target_section: CanonicalSectionKey | None = None,
        feedback_category: FeedbackCategory | None = None,
        feedback: str | None = None,
        reusable_artifacts: Mapping[ArtifactType, ResearchArtifact] | None = None,
        expected_snapshot_base_version: int | None = None,
        owns_final_commit: bool = True,
        **kwargs,
    ) -> None:
        del kwargs
        self.owns_final_commit = owns_final_commit
        self.session = session
        self.context: ReportContext = context
        self.artifacts: Mapping[ArtifactType, ResearchArtifact] = artifacts
        self.operation_key = operation_key
        self.stages = stages or DefaultReaderReportStages()
        self.validator = validator or ReaderReportValidator()
        self.outline_finalizer = outline_finalizer or ReaderReportOutlineFinalizer()
        self.packet_builder = packet_builder or SectionEvidencePacketBuilder()
        self.renderer = renderer or ReaderReadyReportRenderer()
        self.quality_gate = quality_gate or ReportQualityGate("deterministic-v1")
        if target_section is not None and target_section not in CANONICAL_SECTION_KEYS:
            raise ReaderReportPipelineError(
                "Reader-ready regeneration target section is invalid"
            )
        self.target_section = target_section
        self.feedback_category = feedback_category
        self.feedback = feedback
        self.revision_request = (
            RevisionDirective(
                target_section=target_section,
                feedback_category=feedback_category or "unspecified",
                feedback=feedback or "",
            )
            if target_section is not None
            else None
        )
        self.reusable_artifacts = reusable_artifacts
        self.expected_snapshot_base_version = expected_snapshot_base_version
        self.stage_repo = ReportGenerationStageRepository(session)
        self._stage_output_fingerprints: dict[
            tuple[str, CanonicalSectionKey | None], str
        ] = {}
        self._draft_dependencies: dict[CanonicalSectionKey, str] = {}
        self.call_budget = 128
        self.reader_mode = "legacy"
        self.support_contract = None
        self.support_catalog = None
        self.support_preflight = None
        self.support_outline_issues: tuple[str, ...] = ()
        self.support_binding_issues: list = []
        self.v2_packets: dict[str, object] = {}
        self.support_diff_count = 0
        self._comparison_table = None
        self._method_table_issues: list[str] = []
        self._ledger_decision = None
        self._usage: list[dict[str, object]] = []
        self._paid_call_cap: int | None = None
        self._paid_calls = 0
        self._quick_read: dict[str, object] | None = None
        self._mechanism = None
        self._papers = None

    @property
    def _generation_directive(self) -> RevisionDirective | None:
        return self.revision_request

    def _plan_version_for_mechanism(self) -> int | None:
        """Plan version stored with a mechanism row. Missing stays missing, not zero."""
        return self.context.plan_version

    def _mechanism_for_snapshot(self, task_id: str):
        """Read a saved explanation. One-section regeneration keeps the previous copy."""
        if self.target_section is not None:
            return self._stored_mechanism(task_id)
        if not get_settings().mechanism_explainer:
            return None
        from ..models.mechanism import MechanismExplainer
        from ..storage.mechanism_repository import MechanismRepository
        from .mechanism.align import align_phases

        repos = [
            repo
            for repo in MechanismRepository(self.session).list_for_task(
                task_id, self._plan_version_for_mechanism()
            )
            if repo.status in {"ok", "partial"}
        ][:2]
        if not repos:
            return None
        return MechanismExplainer(
            repos=repos,
            alignments=align_phases(repos),
            generated_at=datetime.now(timezone.utc).isoformat(),
        )

    def _stored_mechanism(self, task_id: str):
        from ..models.mechanism import MechanismExplainer

        latest = ReportSnapshotRepository(self.session).get_latest(task_id)
        if latest is None:
            return None
        if latest.mechanism is not None:
            return latest.mechanism
        raw = (latest.provenance.usage_summary or {}).get("mechanism")
        if not isinstance(raw, dict):
            return None
        return MechanismExplainer.model_validate(raw)

    def _papers_for_snapshot(self, task_id: str):
        """Read the saved scout result. One-section regeneration keeps the previous copy."""
        if self.target_section is not None:
            return self._stored_papers(task_id)
        if not get_settings().paper_scout:
            return None
        from ..storage.paper_repository import PaperRepository

        result = PaperRepository(self.session.get_bind()).latest_result(
            task_id, self._plan_version_for_mechanism()
        )
        if result is None:
            return None
        if result.status == "skipped" and result.skip_reason in ("未开启论文调研", NO_GOOD_PAPERS):
            return None
        return result

    def _stored_papers(self, task_id: str):
        from ..models.paper import PaperScoutResult

        latest = ReportSnapshotRepository(self.session).get_latest(task_id)
        if latest is None:
            return None
        if latest.papers is not None:
            return latest.papers
        raw = (latest.provenance.usage_summary or {}).get("papers")
        if not isinstance(raw, dict):
            return None
        return PaperScoutResult.model_validate(raw)

    @property
    def _plan_version(self) -> int:
        # Legacy M14 fixtures may only retain the already-approved EXECUTING
        # task state. New workflow runs always carry the actual plan version.
        return self.context.plan_version or 0

    @property
    def _artifact_fingerprint(self) -> str:
        return self._fingerprint_artifacts(self.artifacts)

    @staticmethod
    def _fingerprint_artifacts(
        artifacts: Mapping[ArtifactType, ResearchArtifact],
    ) -> str:
        return _fingerprint(
            {
                kind.value: {
                    "id": artifacts[kind].id,
                    "version": artifacts[kind].version,
                    "source_fingerprint": (
                        artifacts[kind].provenance.source_fingerprint
                    ),
                }
                for kind in ArtifactType
            }
        )

    def _stage_artifact_fingerprint(
        self,
        stage_name: str,
        section_key: CanonicalSectionKey | None,
    ) -> str:
        if self.reusable_artifacts is None or self.target_section is None:
            return self._artifact_fingerprint
        if stage_name in {
            "outline_candidate",
            "outline_repair",
            "outline_finalization",
        }:
            return self._fingerprint_artifacts(self.reusable_artifacts)
        if (
            stage_name in {"evidence_packet", "section_write", "section_verbalize", "section_verbalize_repair"}
            and section_key != self.target_section
        ):
            return self._fingerprint_artifacts(self.reusable_artifacts)
        return self._artifact_fingerprint

    def _preconditions(self, task_id: str) -> None:
        if task_id != self.context.task.task_id:
            raise ReaderReportPipelineError("Reader-ready task context does not match")
        if self.context.plan_version is None:
            raise ReaderReportPipelineError(
                "Reader-ready generation requires a versioned approved plan"
            )
        if not self.context.plan_approved:
            raise ReaderReportPipelineError(
                "Reader-ready generation requires approved PlanMode state"
            )
        _ = self._plan_version
        if set(self.artifacts) != set(ArtifactType):
            raise ReaderReportPipelineError(
                "Reader-ready generation requires the complete research artifact set"
            )
        if self.reusable_artifacts is not None and (
            set(self.reusable_artifacts) != set(ArtifactType)
            or any(
                artifact.task_id != task_id
                or artifact.artifact_type is not artifact_type
                for artifact_type, artifact in self.reusable_artifacts.items()
            )
        ):
            raise ReaderReportPipelineError(
                "Reader-ready reusable research objects do not match the current task"
            )
        if any(
            artifact.task_id != task_id
            or artifact.artifact_type is not artifact_type
            for artifact_type, artifact in self.artifacts.items()
        ):
            raise ReaderReportPipelineError(
                "Reader-ready research objects do not match the current task"
            )
        task_repo_urls = {url.rstrip("/").casefold() for url in self.context.task.repo_urls}
        context_repo_urls = {
            card.repo_url.rstrip("/").casefold() for card in self.context.repo_cards
        }
        if task_repo_urls and (
            not context_repo_urls or not context_repo_urls <= task_repo_urls
        ):
            raise ReaderReportPipelineError(
                "Reader-ready research object context conflicts with the approved task"
            )
        expected_source = self.context.source_fingerprint()
        stored_sources = {
            artifact.provenance.source_fingerprint
            for artifact in self.artifacts.values()
        }
        if stored_sources != {expected_source} and not (
            len(stored_sources) == 1
            and stored_artifacts_describe_current_research(self.context, self.artifacts)
            and self.stage_repo.has_completed_chapter(
                task_id=task_id,
                artifact_source_fingerprint=self._artifact_fingerprint,
            )
        ):
            raise ReaderReportPipelineError(
                "Reader-ready research objects are stale for the current context"
            )

    def _new_stage(
        self,
        *,
        stage_name: str,
        section_key: CanonicalSectionKey | None,
        input_fingerprint: str,
        identity: ReaderReportStageIdentity,
        artifact_source_fingerprint: str | None = None,
    ) -> ReportGenerationStageResult:
        now = datetime.now(timezone.utc)
        return ReportGenerationStageResult(
            id=uuid.uuid4().hex,
            operation_key=self.operation_key,
            task_id=self.context.task.task_id,
            plan_version=self._plan_version,
            artifact_source_fingerprint=(
                artifact_source_fingerprint or self._artifact_fingerprint
            ),
            stage_name=stage_name,
            section_key=section_key,
            input_fingerprint=input_fingerprint,
            prompt_version=identity.prompt_version,
            logical_route=identity.logical_route,
            model_profile_id=identity.model_profile_id,
            status=ReportGenerationStageStatus.RUNNING,
            created_at=now,
            updated_at=now,
        )

    def _stage_input_fingerprint(self, *, stage_name: str, section_key, inputs, identity) -> str:
        from .report_generation_failure import stage_cache_key

        contract_fingerprint = (
            None if self.support_contract is None else self.support_contract.fingerprint
        )
        support_ids: tuple[str, ...] = ()
        packet = self.v2_packets.get(section_key) if section_key is not None else None
        if packet is not None:
            support_ids = tuple(
                entry.support_id for entry in packet.selected_support_entries
            )
        directive = None
        if isinstance(inputs, dict):
            directive = inputs.get("generation_directive")
        if stage_name == "section_write" and get_settings().report_section_write_contract != "bindings":
            # P1-20: never reuse a bindings-contract cache entry for the prose-then-ids contract
            inputs = {"section_write_contract": get_settings().report_section_write_contract, "inputs": inputs}
        return stage_cache_key(
            task_id=self.context.task.task_id,
            plan_version=self._plan_version,
            stage_name=stage_name,
            section_key=section_key,
            inputs=inputs,
            logical_route=identity.logical_route,
            prompt_version=identity.prompt_version,
            profile_id=identity.model_profile_id,
            contract_fingerprint=contract_fingerprint,
            support_ids=support_ids,
            directive=directive,
            profile_config=identity.profile_config,
            recipe_config=identity.recipe_config,
            reader_mode=self.reader_mode,
        )

    async def _stage(
        self,
        *,
        stage_name: str,
        section_key: CanonicalSectionKey | None,
        inputs: object,
        call: Callable[[], _T | Awaitable[_T]],
        load: Callable[[dict[str, object]], _T],
        dump: Callable[[_T], dict[str, object]] | None = None,
        legacy_inputs: object | None = None,
    ) -> _T:
        identity = self.stages.identity(stage_name)
        artifact_source_fingerprint = self._stage_artifact_fingerprint(
            stage_name, section_key
        )
        input_fingerprint = self._stage_input_fingerprint(
            stage_name=stage_name,
            section_key=section_key,
            inputs=inputs,
            identity=identity,
        )
        lookup = {
            "task_id": self.context.task.task_id,
            "plan_version": self._plan_version,
            "artifact_source_fingerprint": artifact_source_fingerprint,
            "stage_name": stage_name,
            "section_key": section_key,
            "input_fingerprint": input_fingerprint,
            "prompt_version": identity.prompt_version,
            "logical_route": identity.logical_route,
            "model_profile_id": identity.model_profile_id,
        }
        reusable = self.stage_repo.find_reusable(**lookup)
        if reusable is not None and reusable.structured_output is not None:
            if reusable.output_fingerprint is not None:
                self._stage_output_fingerprints[
                    (stage_name, section_key)
                ] = reusable.output_fingerprint
            return load(reusable.structured_output)
        legacy = self.stage_repo.find_legacy_stage(
            task_id=self.context.task.task_id,
            plan_version=self._plan_version,
            artifact_source_fingerprint=self._artifact_fingerprint,
            stage_name=stage_name,
            section_key=section_key,
            legacy_input_fingerprint=_fingerprint(
                inputs if legacy_inputs is None else legacy_inputs
            ),
            prompt_version=identity.prompt_version,
            logical_route=identity.logical_route,
            model_profile_id=identity.model_profile_id,
        )
        if legacy is not None:
            if (
                legacy.status is ReportGenerationStageStatus.COMPLETED
                and legacy.structured_output is not None
            ):
                if legacy.output_fingerprint is not None:
                    self._stage_output_fingerprints[
                        (stage_name, section_key)
                    ] = legacy.output_fingerprint
                return load(legacy.structured_output)
            raise ReaderReportPipelineError(
                "Reader-ready narrative stage requires review before retry"
            )
        if identity.paid and self._paid_call_cap is not None:
            if self._paid_calls >= self._paid_call_cap:
                logger.warning(
                    "REPORT_CALL_BUDGET_EXHAUSTED task=%s stage=%s cap=%d",
                    self.context.task.task_id, stage_name, self._paid_call_cap,
                )
                raise ReaderReportPipelineError(
                    "Reader-ready write-first call budget is exhausted",
                    failure_code="BUDGET_EXHAUSTED",
                )
            self._paid_calls += 1
        if identity.paid:
            from .report_budget import bind_historical_unknown_charges

            bind_historical_unknown_charges(
                self.session.get_bind(),
                task_id=self.context.task.task_id,
                operation_key=self.operation_key,
            )
        attempt_number = self._next_approved_attempt(lookup, identity)
        stage = self._reclaim_unsent_attempt(lookup, identity, attempt_number)
        if stage is None:
            self._drop_unsent_stage(
                stage_name=stage_name,
                section_key=section_key,
                input_fingerprint=input_fingerprint,
                identity=identity,
            )
            stage = self._new_stage(
                stage_name=stage_name,
                section_key=section_key,
                input_fingerprint=input_fingerprint,
                identity=identity,
                artifact_source_fingerprint=artifact_source_fingerprint,
            )
            stage = stage.model_copy(update={"attempt_number": attempt_number})
            try:
                claimed = self.stage_repo.claim(stage)
                if claimed.id != stage.id:
                    if claimed.structured_output is None:
                        raise ReaderReportPipelineError(
                            "Reader-ready narrative stage requires review"
                        )
                    if claimed.output_fingerprint is not None:
                        self._stage_output_fingerprints[
                            (stage_name, section_key)
                        ] = claimed.output_fingerprint
                    return load(claimed.structured_output)
                self.session.commit()
            except ReportGenerationStageAmbiguous as exc:
                self.session.rollback()
                raise ReaderReportPipelineError(
                    "Reader-ready narrative stage requires review before retry"
                ) from exc
        else:
            self.session.commit()

        reservation_key: str | None = None
        logical_id = self._reservation_stage_key(
            stage_name, section_key, input_fingerprint
        )
        try:
            reservation_key = self._gate_paid_attempt(
                stage_name=stage_name,
                section_key=section_key,
                input_fingerprint=input_fingerprint,
                identity=identity,
                attempt=attempt_number,
            )
            from .report_budget import logical_call

            from ..adapters.model_gateway.gateway import push_usage_sink, reset_usage_sink

            usage_sink: list = []
            usage_token = push_usage_sink(usage_sink)
            try:
                with logical_call(logical_id):
                    value = call()
                    if inspect.isawaitable(value):
                        value = await value
            finally:
                reset_usage_sink(usage_token)
                if identity.paid:
                    self._record_usage(stage_name, section_key, usage_sink)
            if value is None:
                raise ReaderReportPipelineError(
                    "Reader-ready required section output is missing"
                )
            structured = (
                dump(value)
                if dump is not None
                else (
                    value.model_dump(mode="json")
                    if isinstance(value, BaseModel)
                    else dict(value)
                )
            )
            loaded = load(structured)
            completed = self.stage_repo.complete(
                stage.id,
                structured_output=structured,
                output_fingerprint=_fingerprint(structured),
                completed_at=datetime.now(timezone.utc),
            )
            self.session.commit()
            if completed.output_fingerprint is not None:
                self._stage_output_fingerprints[
                    (stage_name, section_key)
                ] = completed.output_fingerprint
            if reservation_key is not None:
                self._record_paid_outcome(
                    reservation_key, "response_recorded", attempt=attempt_number
                )
            return loaded
        except BaseException as exc:
            self.session.rollback()
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            from .report_generation_failure import (
                exception_failure_code,
                failure_data_payload,
            )

            if reservation_key is None and identity.model_profile_id != "deterministic":
                reservation_key = logical_id
            failure = self._classify_paid_failure(
                stage_name=stage_name,
                section_key=section_key,
                reservation_key=reservation_key,
                logical_call_id=logical_id,
                exc=exc,
                attempt=attempt_number,
            )
            provider_meta = self._provider_meta(exc)
            try:
                self.stage_repo.mark_needs_review(
                    stage.id,
                    error_summary="Narrative generation stage requires review",
                    failure_data=failure_data_payload(
                        failure,
                        stage_id=stage.id,
                        provider_meta=provider_meta,
                    ),
                    updated_at=datetime.now(timezone.utc),
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            if any(
                code in {"EMPTY_SUPPORT_PACKET", "REQUIREMENT_UNSATISFIED"}
                for code in failure.issue_codes
            ):
                error = _unwritable_pipeline_error(
                    exception_failure_code(failure),
                    stage_name=stage_name,
                    section_key=section_key,
                )
            else:
                message = (
                    "Reader-ready required section requires review"
                    if isinstance(exc, ReaderReportPipelineError)
                    and exc.failure is None
                    and "required section output is missing" in str(exc)
                    else (
                        "Reader-ready narrative stage requires review"
                        if failure.code == "UNKNOWN_LEGACY"
                        else failure.code
                    )
                )
                error = ReaderReportPipelineError(
                    message,
                    failure=failure,
                    failure_code=exception_failure_code(failure),
                )
            error.stage_id = stage.id
            error.stage_input_fingerprint = input_fingerprint
            error.provider_meta = provider_meta
            error.operation_key = self.operation_key
            error.logical_call_id = logical_id
            raise error from exc

    async def _outline(self) -> ReaderReportOutline:
        outline_artifacts = self.reusable_artifacts or self.artifacts
        artifact_summaries = [
            {
                "artifact_type": kind.value,
                "version": outline_artifacts[kind].version,
                "claims": [
                    claim.model_dump(mode="json")
                    for claim in outline_artifacts[kind].claims
                ],
            }
            for kind in ArtifactType
        ]
        candidates: list[ReaderReportOutline] = []
        feedback: list[str] = []
        candidate_to_repair: ReaderReportOutline | None = None
        repair_issue_codes: list[str] = []
        max_attempts = get_settings().report_outline_max_attempts
        for attempt in range(1, max_attempts + 1):
            self._assert_v2_packets_writable()

            def call_outline(
                *,
                attempt: int = attempt,
                feedback: list[str] = feedback,
            ):
                method = self.stages.plan_outline
                parameters = inspect.signature(method).parameters.values()
                supports_kwargs = any(
                    parameter.kind is inspect.Parameter.VAR_KEYWORD
                    for parameter in parameters
                )
                names = {parameter.name for parameter in parameters}
                if supports_kwargs or {"attempt", "retry_feedback"} & names:
                    kwargs: dict[str, object] = {}
                    if supports_kwargs or "attempt" in names:
                        kwargs["attempt"] = attempt
                    if supports_kwargs or "retry_feedback" in names:
                        kwargs["retry_feedback"] = list(feedback)
                    return method(self.context, artifact_summaries, **kwargs)
                return method(self.context, artifact_summaries)

            repair_method = getattr(self.stages, "repair_outline", None)
            use_targeted_repair = (
                candidate_to_repair is not None
                and callable(repair_method)
                and bool(repair_issue_codes)
                and set(repair_issue_codes) <= _SUPPORTED_OUTLINE_REPAIR_CODES
            )
            try:
                if use_targeted_repair:
                    from .report_budget import (
                        RepeatedIssueBlocked,
                        assert_issue_repair_allowed,
                        repair_mark,
                    )
                    from .report_stage_identity import issue_set_fingerprint

                    repair_candidate = candidate_to_repair
                    repair_fingerprint = issue_set_fingerprint(
                        research_fingerprint=self._artifact_fingerprint,
                        draft_fingerprint=_fingerprint(
                            repair_candidate.model_dump(mode="json")
                        ),
                        strategy="outline-local-repair",
                        issue_codes=tuple(repair_issue_codes),
                    )
                    try:
                        assert_issue_repair_allowed(
                            self.session.get_bind(),
                            operation_key=self.operation_key,
                            issue_fingerprint=repair_fingerprint,
                            repair_strategy="outline-local-repair",
                        )
                    except RepeatedIssueBlocked as exc:
                        raise ReaderReportPipelineError(
                            "same issue set requires operator review",
                            failure_code="OPERATOR_REVIEW",
                        ) from exc
                    with repair_mark(repair_fingerprint, "outline-local-repair"):
                        from .reader_report_prompts import (
                            build_outline_repair_messages,
                            sent_prompt_text,
                        )

                        repaired_outline = repair_candidate
                        for issue_code in dict.fromkeys(repair_issue_codes):
                            prompt_outline = repaired_outline
                            repaired_outline = await self._stage(
                                stage_name="outline_repair",
                                section_key=None,
                                inputs=sent_prompt_text(
                                    build_outline_repair_messages(
                                        prompt_outline,
                                        self.context,
                                        artifact_summaries,
                                        blocking_issue_codes=[issue_code],
                                        retry_feedback=list(feedback),
                                    )
                                ),
                                legacy_inputs={
                                    "outline": prompt_outline.model_dump(mode="json"),
                                    "context": self.context.model_dump(mode="json"),
                                    "artifact_summaries": artifact_summaries,
                                    "attempt": attempt,
                                    "blocking_issue_codes": [issue_code],
                                    "retry_feedback": feedback,
                                },
                                call=lambda prompt_outline=prompt_outline, issue_code=issue_code: (
                                    repair_method(
                                        prompt_outline,
                                        self.context,
                                        artifact_summaries,
                                        blocking_issue_codes=[issue_code],
                                        retry_feedback=list(feedback),
                                    )
                                ),
                                load=ReaderReportOutline.model_validate,
                            )
                        candidate = repaired_outline
                else:
                    from .reader_report_prompts import outline_stage_fingerprint_text

                    candidate = await self._stage(
                        stage_name="outline_candidate",
                        section_key=None,
                        inputs=(
                            outline_stage_fingerprint_text(
                                self.context,
                                artifact_summaries,
                                attempt=attempt,
                                retry_feedback=list(feedback),
                            )
                        ),
                        legacy_inputs={
                            "context": self.context.model_dump(mode="json"),
                            "artifact_summaries": artifact_summaries,
                            "attempt": attempt,
                            "feedback": feedback,
                        },
                        call=call_outline,
                        load=ReaderReportOutline.model_validate,
                    )
            except ReaderReportPipelineError as exc:
                if (
                    attempt >= max_attempts
                    or not _is_retryable_outline_contract_failure(exc)
                ):
                    raise
                contract_feedback = (
                    "Previous outline candidate failed the server-owned JSON/schema "
                    "contract. Return one complete compact JSON object with every "
                    "required field and exact array type; do not add research content."
                )
                if contract_feedback not in feedback:
                    feedback = [*feedback, contract_feedback]
                continue
            cover = getattr(self.outline_finalizer, "cover_objectives", None)
            if callable(cover):
                candidate, _covered = cover(candidate)
            fill_ideas = getattr(self.outline_finalizer, "fill_required_ideas", None)
            if callable(fill_ideas):
                candidate, _ideas = fill_ideas(candidate)
            if get_settings().report_flow == "slot":
                from .reader_report_llm import fill_claim_sources

                candidate, _filled = fill_claim_sources(candidate, artifact_summaries)
            candidates.append(candidate)
            result = await self._stage(
                stage_name="outline_finalization",
                section_key=None,
                inputs={
                    "candidate": candidate.model_dump(mode="json"),
                    "context_fingerprint": self.context.source_fingerprint(),
                    "attempt": attempt,
                    "retry_feedback": feedback,
                },
                call=lambda candidate=candidate: self.outline_finalizer.finalize(
                    candidate, self.context, artifacts=self.artifacts
                ),
                load=lambda value: value,
                dump=lambda value: value.model_dump(mode="json"),
            )
            retry_required = bool(result.get("retry_required"))
            repair_issue_codes = list(result.get("blocking_issue_codes", []))
            feedback = list(result.get("retry_feedback", []))
            if not retry_required:
                return candidate
            candidate_to_repair = candidate
        best = self.outline_finalizer.choose_best(
            candidates, self.context, artifacts=self.artifacts
        )
        if best.retry_required:
            raise ReaderReportPipelineError(
                "Reader-ready outline did not pass deterministic finalization"
            )
        return best.outline

    async def _packets(
        self, outline: ReaderReportOutline,
    ) -> dict[CanonicalSectionKey, SectionEvidencePacket]:
        current_scope = list(
            getattr(
                self.artifacts[ArtifactType.RESEARCH_BRIEF].payload,
                "scope",
                [],
            )
        )
        reusable_scope = (
            list(
                getattr(
                    self.reusable_artifacts[
                        ArtifactType.RESEARCH_BRIEF
                    ].payload,
                    "scope",
                    [],
                )
            )
            if self.reusable_artifacts is not None
            else current_scope
        )
        packets: dict[CanonicalSectionKey, SectionEvidencePacket] = {}
        for chapter in outline.chapter_plans:
            scope = (
                reusable_scope
                if self.reusable_artifacts is not None
                and self.target_section is not None
                and chapter.section_key != self.target_section
                else current_scope
            )
            packet = await self._stage(
                stage_name="evidence_packet",
                section_key=chapter.section_key,
                inputs={
                    "chapter": chapter.model_dump(mode="json"),
                    "outline_question": outline.central_question,
                    "scope": scope,
                    "artifacts": self._stage_artifact_fingerprint(
                        "evidence_packet", chapter.section_key
                    ),
                    "evidence": [item.id for item in self.context.evidence_items],
                },
                call=lambda chapter=chapter, scope=scope: self.packet_builder.build(
                    task_id=self.context.task.task_id,
                    chapter_plan=chapter,
                    research_question=outline.central_question,
                    scope=scope,
                    artifacts=self.artifacts,
                    evidence_items=self.context.evidence_items,
                ),
                load=SectionEvidencePacket.model_validate,
            )
            packets[chapter.section_key] = packet
        return packets

    async def _method_comparison_table(
        self, packets: Mapping[CanonicalSectionKey, SectionEvidencePacket]
    ) -> MethodComparisonTable:
        from ..models.method_comparison import comparability
        from .method_comparison_fill import TableFillResponse, materialize_table, table_fill_payload
        from .method_comparison_prefill import build_prefill
        from .report_budget import ReportBudgetExceeded
        from .smoke_authorization import SmokeAuthorizationError

        plan = self.context.plan
        prefill = build_prefill(
            self.context.repo_cards,
            self.context.reproducibility.scores if self.context.reproducibility else [],
            plan.repo_candidates if plan else [],
        )
        if get_settings().report_method_comparison_table == "off" or not prefill.rows:
            return prefill.model_copy(update={"comparability": comparability(prefill)})
        packet = packets["method_comparison"]
        ref_to_id = {item.reader_ref: item.evidence_id for item in packet.evidence}
        numeric: dict[tuple[str, str], set[str]] = {}
        for obs in packet.allowed_numeric_observations:
            numeric.setdefault((obs.value, obs.unit), set()).update(obs.evidence_ids)
        payload = table_fill_payload(prefill, packet)
        try:
            fill = await self._stage(
                stage_name="method_comparison_table_fill",
                section_key="method_comparison",
                inputs={"payload": payload},
                call=lambda: self.stages.fill_method_comparison_table(payload),
                load=TableFillResponse.model_validate,
            )
        except (ReportBudgetExceeded, SmokeAuthorizationError):
            raise
        except Exception as exc:  # noqa: BLE001 - table fill never blocks the report
            _reraise_account_failure(exc)
            # _stage wraps the original error. Budget and authorization still propagate.
            current: BaseException | None = exc
            seen: set[int] = set()
            while current is not None and id(current) not in seen:
                seen.add(id(current))
                if isinstance(current, (ReportBudgetExceeded, SmokeAuthorizationError)):
                    raise
                failure = getattr(current, "failure", None)
                if "BUDGET_EXHAUSTED" in getattr(failure, "issue_codes", ()) or getattr(current, "code", None) == "BUDGET_EXHAUSTED":
                    raise
                current = current.__cause__
            logger.warning("METHOD_TABLE_FILL_SKIPPED task=%s", self.context.task.task_id)
            self._method_table_issues = ["METHOD_TABLE_FILL_SKIPPED"]
            return prefill.model_copy(update={"comparability": comparability(prefill)})
        table, self._method_table_issues = materialize_table(
            prefill, fill, ref_to_id=ref_to_id, numeric=numeric,
            evidence_text={item.evidence_id: item.quote_or_summary for item in packet.evidence},
            paper_meta={item.evidence_id: item.paper_meta for item in packet.evidence if item.paper_meta},
        )
        from .method_comparison_fill import relative_speed_cells

        table, extracted = relative_speed_cells(table, [(i.evidence_id, i.quote_or_summary) for i in packet.evidence if not i.paper_meta])
        if extracted:
            logger.info("METHOD_TABLE_RELATIVE_SPEED task=%s filled=%d", self.context.task.task_id, extracted)
        return await self._translate_table_cells(table)

    async def _translate_table_cells(self, table):
        """One cheap flash pass for mostly-English text cells; failures keep the original text."""
        from .method_comparison_fill import CellTranslationResponse, apply_translations, english_cells

        targets = english_cells(table)
        if not targets or not callable(getattr(self.stages, "translate_table_cells", None)):
            return table
        payload = {"items": [{"index": i, "text": table.rows[r].cell(c).value} for i, (r, c) in enumerate(targets)]}
        try:
            response = await self._stage(
                stage_name="method_comparison_table_translate",
                section_key="method_comparison",
                inputs={"payload": payload},
                call=lambda: self.stages.translate_table_cells(payload),
                load=CellTranslationResponse.model_validate,
            )
        except Exception as exc:  # noqa: BLE001 - translation never blocks the report
            _reraise_account_failure(exc)
            from .report_budget import ReportBudgetExceeded
            from .smoke_authorization import SmokeAuthorizationError

            if isinstance(exc, (ReportBudgetExceeded, SmokeAuthorizationError)) or "BUDGET_EXHAUSTED" in str(exc):
                raise
            logger.warning("METHOD_TABLE_TRANSLATE_SKIPPED task=%s", self.context.task.task_id)
            return table
        return apply_translations(table, targets, response)

    async def _regenerate_with_ledger_fallback(
        self,
        *,
        only: Sequence[CanonicalSectionKey],
        existing: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        stage_name: str,
        **kwargs,
    ) -> tuple[dict[CanonicalSectionKey, NarrativeSectionDraft], list[CanonicalSectionKey]]:
        """Grounding regeneration one section at a time.

        In enforce mode a section whose bounded revision comes back malformed keeps its
        reviewed draft (the evidence ledger turns its unsupported claims into gaps or blocks);
        the other sections keep their successful revisions. Elsewhere failures propagate.
        """
        drafts = dict(existing)
        skipped: list[CanonicalSectionKey] = []
        for key in only:
            try:
                drafts = await self._write_sections(
                    only=[key], existing=drafts, stage_name=stage_name, **kwargs
                )
            except Exception as exc:  # noqa: BLE001 - see _ledger_may_adjudicate
                _reraise_account_failure(exc)
                if not _ledger_may_adjudicate(exc):
                    raise
                skipped.append(key)
        if skipped:
            logger.warning(
                "GROUNDING_REGENERATION_SKIPPED task=%s stage=%s sections=%s",
                self.context.task.task_id,
                stage_name,
                ",".join(skipped),
            )
        return drafts, skipped

    async def _write_sections(
        self,
        *,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        stage_name: str = "section_write",
        revision: object | None = None,
        revisions: Mapping[CanonicalSectionKey, object] | None = None,
        only: Sequence[CanonicalSectionKey] | None = None,
        existing: Mapping[CanonicalSectionKey, NarrativeSectionDraft] | None = None,
        authorized_revision_locations: Mapping[
            CanonicalSectionKey, set[str]
        ] | None = None,
    ) -> dict[CanonicalSectionKey, NarrativeSectionDraft]:
        drafts = dict(existing or {})
        keys = list(only or CANONICAL_SECTION_KEYS)
        for key in keys:
            self._assert_v2_packets_writable({key: packets[key]})
            section_revision = (
                revisions.get(key, revision) if revisions is not None else revision
            )
            previous_draft = drafts.get(key)
            if (
                previous_draft is not None
                and authorized_revision_locations is not None
                and not authorized_revision_locations.get(key)
            ):
                continue

            async def call_write_section(
                *,
                key: CanonicalSectionKey = key,
                section_revision: object | None = section_revision,
                previous_draft: NarrativeSectionDraft | None = previous_draft,
            ):
                method = self.stages.write_section
                parameters = inspect.signature(method).parameters.values()
                supports_kwargs = any(
                    parameter.kind is inspect.Parameter.VAR_KEYWORD
                    for parameter in parameters
                )
                names = {parameter.name for parameter in parameters}
                kwargs: dict[str, object] = {"revision": section_revision}
                if supports_kwargs or "previous_draft" in names:
                    kwargs["previous_draft"] = previous_draft
                result = method(outline, packets[key], **kwargs)
                if inspect.isawaitable(result):
                    result = await result
                if (
                    previous_draft is not None
                    and previous_draft.sentence_annotations
                    and authorized_revision_locations is not None
                    and authorized_revision_locations.get(key)
                ):
                    candidate = NarrativeSectionDraft.model_validate(result)
                    if self.reader_mode == "v2":
                        from .report_sentence_revision import (
                            apply_v2_production_revision,
                            SectionRevisionRejected,
                        )

                        try:
                            revised = apply_v2_production_revision(
                                previous_draft, candidate, packets[key],
                                self.support_catalog, authorized_revision_locations[key],
                            )
                        except SectionRevisionRejected as exc:
                            from .report_generation_failure import failure_for_output

                            raise ReaderReportPipelineError(exc.code, failure=failure_for_output(
                                stage_name=stage_name, section_key=key,
                                issue_codes=(exc.code,), local_repair_used=True,
                            )) from exc
                        if stage_name in {"section_support_regeneration", "section_post_edit_support_regeneration"}:
                            self._reject_model_sentences({key: revised}, {key: packets[key]})
                        return revised
                    return _apply_bounded_section_revision(
                        previous_draft,
                        candidate,
                        allowed_location_keys=authorized_revision_locations[key],
                    )
                return result

            from .reader_report_prompts import build_section_messages, sent_prompt_text

            draft = await self._stage(
                stage_name=stage_name,
                section_key=key,
                inputs=sent_prompt_text(
                    build_section_messages(
                        outline,
                        packets[key],
                        revision_request=section_revision,
                        previous_draft=previous_draft,
                    )
                ),
                legacy_inputs={
                    "outline": outline.model_dump(mode="json"),
                    "packet": packets[key].model_dump(mode="json"),
                    "revision": section_revision,
                    "previous_draft": (
                        previous_draft.model_dump(mode="json")
                        if previous_draft is not None
                        else None
                    ),
                },
                call=call_write_section,
                load=NarrativeSectionDraft.model_validate,
            )
            if draft.section_key != key:
                raise ReaderReportPipelineError(
                    "Reader-ready required section key does not match"
                )
            drafts[key] = draft
            dependency = self._stage_output_fingerprints.get((stage_name, key))
            if dependency is not None:
                self._draft_dependencies[key] = dependency
        if set(drafts) != set(CANONICAL_SECTION_KEYS):
            raise ReaderReportPipelineError(
                "Reader-ready required section set is incomplete"
            )
        return {key: drafts[key] for key in CANONICAL_SECTION_KEYS}

    async def _review_grounding(
        self,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        *,
        review_stage: str = "pre_edit",
        allowed_resolution_fingerprints: Sequence[str] = (),
        stage_name: str | None = None,
        only: Sequence[CanonicalSectionKey] | None = None,
        previous_review: GroundingReview | None = None,
    ) -> GroundingReview:
        self._recheck_resolved_support()
        review_keys = list(only or CANONICAL_SECTION_KEYS)
        draft_fingerprint = narrative_report_fingerprint(
            [drafts[key] for key in CANONICAL_SECTION_KEYS]
        )
        payload = {
            "review_stage": review_stage,
            "drafts": [
                drafts[key].model_dump(mode="json") for key in review_keys
            ],
            "packets": [
                packets[key].model_dump(mode="json") for key in review_keys
            ],
            "draft_fingerprint": draft_fingerprint,
            "allowed_resolution_fingerprints": list(
                allowed_resolution_fingerprints
            ),
            "generation_directive": self._generation_directive,
        }
        if stage_name == "grounding_review_final_repair" and self.reader_mode == "v2":
            from .reader_report_prompts import INDEXED_GROUNDING_CONTRACT

            payload["review_contract"] = INDEXED_GROUNDING_CONTRACT
        if stage_name == "grounding_review_final_feedback" and self.reader_mode == "v2":
            from .reader_report_prompts import SEMANTIC_GROUNDING_CONTRACT

            payload["review_contract"] = SEMANTIC_GROUNDING_CONTRACT
        if stage_name in {"grounding_review_final_precise", "grounding_review_final_sentences"} and self.reader_mode == "v2":
            from .reader_report_prompts import PRECISE_GROUNDING_CONTRACT

            payload["review_contract"] = PRECISE_GROUNDING_CONTRACT
            payload["source_entities"] = self._frozen_source_entities()
            if stage_name == "grounding_review_final_sentences":
                payload["plan_grounding"] = "frozen-plan-v1"
        if review_stage == "pre_edit":
            payload["section_output_fingerprints"] = {
                key: self._draft_dependencies[key] for key in CANONICAL_SECTION_KEYS
            }
        if previous_review is not None:
            payload["previous_review_fingerprint"] = _fingerprint(
                previous_review.model_dump(mode="json")
            )

        def bind_review(value: object) -> GroundingReview:
            review = GroundingReview.model_validate(value)
            updates: dict[str, object] = {
                "review_stage": review_stage,
                "draft_fingerprint": draft_fingerprint,
            }
            if review_stage == "pre_edit":
                updates["issues"] = [
                    issue.model_copy(
                        update={
                            "issue_fingerprint": (
                                canonical_grounding_issue_fingerprint(
                                    issue,
                                    draft_fingerprint=draft_fingerprint,
                                )
                            )
                        }
                    )
                    for issue in review.issues
                ]
                updates["resolved_issue_fingerprints"] = []
            else:
                allowed = set(allowed_resolution_fingerprints)
                updates["resolved_issue_fingerprints"] = [
                    fingerprint
                    for fingerprint in review.resolved_issue_fingerprints
                    if fingerprint in allowed
                ]
            bound = review.model_copy(update=updates)
            if previous_review is not None and only is not None:
                return _merge_grounding_reviews(
                    previous_review,
                    bound,
                    drafts=drafts,
                    refreshed_sections=review_keys,
                )
            return bound

        from .reader_report_prompts import build_review_messages, sent_prompt_text

        splitter = getattr(self.stages, "grounding_send_payloads", None)
        payloads = list(splitter(payload)) if callable(splitter) else [payload]
        resolved_stage = stage_name or (
            "grounding_review"
            if review_stage == "pre_edit"
            else "grounding_review_post_edit"
        )

        async def call_review(batch_payload: object) -> GroundingReview:
            value = self.stages.review_grounding(batch_payload)
            if inspect.isawaitable(value):
                value = await value
            # One payload keeps the stored stage output bound, matching the
            # pre-split cache. Split batches stay unbound until one assembly bind.
            if len(payloads) == 1:
                return bind_review(value)
            return GroundingReview.model_validate(value)

        async def stage_one(batch_payload: object) -> GroundingReview:
            return await self._stage(
                stage_name=resolved_stage,
                section_key=None,
                inputs=sent_prompt_text(
                    build_review_messages("grounding", batch_payload)
                ),
                legacy_inputs=batch_payload,
                call=lambda batch_payload=batch_payload: call_review(batch_payload),
                load=GroundingReview.model_validate,
            )

        if len(payloads) == 1:
            return await stage_one(payloads[0])
        parts = [await stage_one(batch_payload) for batch_payload in payloads]
        return bind_review(
            ReaderReportGroundingReviewer.assemble_reviews(payload, parts)
        )

    async def _review_pedagogy(
        self,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
    ) -> PedagogyReview:
        payload = {
            "drafts": [
                drafts[key].model_dump(mode="json") for key in CANONICAL_SECTION_KEYS
            ],
            "section_output_fingerprints": {
                key: self._draft_dependencies[key] for key in CANONICAL_SECTION_KEYS
            },
            "generation_directive": self._generation_directive,
        }
        from .reader_report_prompts import build_review_messages, sent_prompt_text

        return await self._stage(
            stage_name="pedagogy_review",
            section_key=None,
            inputs=sent_prompt_text(build_review_messages("pedagogy", payload)),
            legacy_inputs=payload,
            call=lambda: self.stages.review_pedagogy(payload),
            load=PedagogyReview.model_validate,
        )

    async def _judge_claim_stance(
        self,
        *,
        outline: ReaderReportOutline,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        reviews: Sequence[GroundingReview | PedagogyReview],
    ) -> None:
        """P1-18 optional paid stance check (D1-B). Shadow: failures never block."""
        self._claim_stance_links = None
        if get_settings().report_evidence_gate_mode == "legacy":
            return
        if get_settings().report_claim_stance_judge != "llm":
            return
        try:
            from ..models.reader_report import ClaimStanceResponse
            from .claim_stance import apply_stance_judgments, model_payload, stance_pairs
            from .evidence_ledger import apply_grounding_review, extract_claims
            from .reader_report_prompts import build_claim_stance_messages, sent_prompt_text

            claims, links = extract_claims(drafts)
            from .method_comparison_ledger import table_claims

            table_claims_, table_links = table_claims(getattr(self, "_comparison_table", None))
            claims = [*claims, *table_claims_]
            links = [*links, *table_links]
            final_review = next(
                (item for item in reversed(reviews) if isinstance(item, GroundingReview)),
                None,
            )
            links = apply_grounding_review(claims, links, final_review)
            evidence_text = _evidence_quotes(packets)
            pairs = stance_pairs(
                claims, links, evidence_text,
                max_pairs=get_settings().report_claim_stance_max_pairs,
            )
            if not pairs:
                return
            payload = model_payload(pairs)
            response = await self._stage(
                stage_name="claim_stance_check",
                section_key=None,
                inputs=sent_prompt_text(build_claim_stance_messages(payload)),
                call=lambda: self.stages.judge_claim_stance(payload),
                load=ClaimStanceResponse.model_validate,
            )
            identity = self.stages.identity("claim_stance_check")
            judge = f"llm:{identity.model_profile_id}:{identity.prompt_version}"
            self._claim_stance_links = {
                (link.claim_key, link.evidence_id, link.support_claim_id): link
                for link in apply_stance_judgments(links, pairs, response, judge=judge)
                if link.judge == judge
            }
        except Exception:  # shadow: stance check must never block the report
            logger.warning("CLAIM_STANCE_SKIPPED task=%s", self.context.task.task_id, exc_info=True)

    async def _rewrite_critical_claims(self, *, claims, links, verdicts, drafts, packets, reviews):
        """One bounded paid round: rewrite unsupported critical sentences, re-judge only those."""
        from .critical_claim_rewrite import (
            CriticalRewriteResponse,
            apply_rewrites,
            claim_evidence,
            rewrite_payload,
            rewrite_targets,
        )
        from .reader_report_prompts import build_critical_claim_rewrite_messages, sent_prompt_text

        from .critical_claim_rewrite import demote_table
        from ..models.method_comparison import comparability

        demoted: list[str] = []
        table, changes = demote_table(getattr(self, "_comparison_table", None), claims, verdicts)
        if changes:
            self._comparison_table = table.model_copy(update={"comparability": comparability(table)})
            demoted = [f"table:{changes}"]
            logger.warning("CRITICAL_TABLE_DEMOTED task=%s changes=%d", self.context.task.task_id, changes)
        targets = rewrite_targets(claims, verdicts)
        if not targets or not callable(getattr(self.stages, "rewrite_critical_claims", None)):
            return drafts, demoted
        evidence_text = _evidence_quotes(packets)
        evidence = claim_evidence(targets, links, evidence_text)
        payload = rewrite_payload(targets, evidence, verdicts)
        try:
            response = await self._stage(
                stage_name="critical_claim_rewrite",
                section_key=None,
                inputs=sent_prompt_text(build_critical_claim_rewrite_messages(payload)),
                call=lambda: self.stages.rewrite_critical_claims(payload),
                load=CriticalRewriteResponse.model_validate,
            )
        except Exception as exc:  # noqa: BLE001 - see _ledger_may_adjudicate
            _reraise_account_failure(exc)
            if not _ledger_may_adjudicate(exc):
                raise
            logger.warning("CRITICAL_CLAIM_REWRITE_SKIPPED task=%s", self.context.task.task_id)
            return drafts, demoted
        updated, rewritten = apply_rewrites(drafts, targets, response, evidence)
        if rewritten:
            await self._recheck_stance(updated, packets, reviews, set(rewritten))
        # Still unsupported after the single round: drop the sentence (never publish it unsupported).
        from .report_dedupe import drop_sentences

        outline = getattr(self, "_ledger_outline", None)
        still = {}
        if outline is not None:
            claims2, _l, verdicts2, _s = self._compute_ledger(outline=outline, drafts=updated, reviews=reviews)
            for claim in rewrite_targets(claims2, verdicts2):
                still.setdefault(claim.section_key, []).append(claim.text)
        if still:
            updated, dropped = drop_sentences(updated, still)
            if dropped:
                logger.warning("CRITICAL_CLAIM_DROPPED task=%s count=%d", self.context.task.task_id, len(dropped))
                rewritten = [*rewritten, *(t for _k, t in dropped)]
        return updated, [*rewritten, *demoted]

    async def _recheck_stance(self, drafts, packets, reviews, texts):
        """Judge only the rewritten sentences; earlier judgments are kept."""
        if get_settings().report_claim_stance_judge != "llm":
            return
        try:
            from ..models.reader_report import ClaimStanceResponse
            from .claim_stance import apply_stance_judgments, model_payload, stance_pairs
            from .evidence_ledger import apply_grounding_review, extract_claims
            from .reader_report_prompts import build_claim_stance_messages, sent_prompt_text

            claims, links = extract_claims(drafts)
            keys = {claim.claim_key for claim in claims if claim.text in texts}
            claims = [claim for claim in claims if claim.claim_key in keys]
            links = [link for link in links if link.claim_key in keys]
            final_review = next(
                (item for item in reversed(reviews) if isinstance(item, GroundingReview)), None,
            )
            links = apply_grounding_review(claims, links, final_review)
            evidence_text = _evidence_quotes(packets)
            pairs = stance_pairs(claims, links, evidence_text, per_claim=True,
                                 max_pairs=get_settings().report_claim_stance_max_pairs)
            if not pairs:
                return
            payload = model_payload(pairs)
            response = await self._stage(
                stage_name="claim_stance_recheck",
                section_key=None,
                inputs=sent_prompt_text(build_claim_stance_messages(payload)),
                call=lambda: self.stages.judge_claim_stance(payload),
                load=ClaimStanceResponse.model_validate,
            )
            identity = self.stages.identity("claim_stance_recheck")
            judge = f"llm:{identity.model_profile_id}:{identity.prompt_version}"
            merged = dict(self._claim_stance_links or {})
            merged.update({
                (link.claim_key, link.evidence_id, link.support_claim_id): link
                for link in apply_stance_judgments(links, pairs, response, judge=judge)
                if link.judge == judge
            })
            self._claim_stance_links = merged
        except Exception as exc:  # noqa: BLE001 - recheck failures keep the rewritten claims unverified
            _reraise_account_failure(exc)
            logger.warning("CLAIM_STANCE_RECHECK_SKIPPED task=%s", self.context.task.task_id, exc_info=True)

    def _compute_ledger(self, *, outline, drafts, reviews):
        from .evidence_ledger import (
            CRITICAL_SECTIONS,
            apply_grounding_review,
            extract_claims,
            summarize,
        )
        from .method_comparison_ledger import table_claims

        critical_ids = [
            claim_id
            for plan in outline.chapter_plans
            if str(getattr(plan.section_key, "value", plan.section_key)) in CRITICAL_SECTIONS
            for claim_id in plan.required_claim_ids
        ]
        claims, links = extract_claims(drafts, critical_claim_ids=critical_ids)
        table_claims_, table_links = table_claims(getattr(self, "_comparison_table", None))
        claims = [*claims, *table_claims_]
        links = [*links, *table_links]
        final_review = next((item for item in reversed(reviews) if isinstance(item, GroundingReview)), None)
        links = apply_grounding_review(claims, links, final_review)
        judged = getattr(self, "_claim_stance_links", None) or {}
        links = [
            judged.get((link.claim_key, link.evidence_id, link.support_claim_id), link)
            for link in links
        ]
        verdicts, summary = summarize(claims, links)
        return claims, links, verdicts, summary

    def _build_evidence_ledger(
        self,
        *,
        task_id: str,
        snapshot_id: str,
        outline: ReaderReportOutline,
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        reviews: Sequence[GroundingReview | PedagogyReview],
    ) -> tuple[list, list, object, int] | None:
        """Shadow evidence ledger (P1-17). Observation only: never raises."""
        if get_settings().report_evidence_gate_mode == "legacy":
            return None
        try:
            from .evidence_ledger import ledger_rows

            claims, links, verdicts, summary = self._compute_ledger(
                outline=outline, drafts=drafts, reviews=reviews,
            )
            claim_rows, link_rows = ledger_rows(
                snapshot_id=snapshot_id,
                task_id=task_id,
                claims=claims,
                links=links,
                verdicts=verdicts,
            )
            return claim_rows, link_rows, summary, len(claims)
        except Exception:  # observation only; must never block a snapshot
            logger.warning("REPORT_EVIDENCE_LEDGER_SKIPPED task=%s", task_id, exc_info=True)
            return None

    async def _append_snapshot(
        self,
        *,
        task_id: str,
        outline: ReaderReportOutline,
        packets: Mapping[CanonicalSectionKey, SectionEvidencePacket],
        drafts: Mapping[CanonicalSectionKey, NarrativeSectionDraft],
        reviews: Sequence[GroundingReview | PedagogyReview],
        validation_issues: Sequence[ValidationIssue],
    ) -> ReportSnapshot:
        identity = self.stages.identity("append_snapshot")
        inputs = {
            "outline": outline.model_dump(mode="json"),
            "packets": {key: packets[key].fingerprint for key in CANONICAL_SECTION_KEYS},
            "drafts": {
                key: drafts[key].model_dump(mode="json")
                for key in CANONICAL_SECTION_KEYS
            },
            "reviews": [review.model_dump(mode="json") for review in reviews],
            "validation_issues": [
                issue.model_dump(mode="json") for issue in validation_issues
            ],
            "generation_directive": self._generation_directive,
            "expected_snapshot_base_version": (
                self.expected_snapshot_base_version
            ),
        }
        input_fingerprint = self._stage_input_fingerprint(
            stage_name="append_snapshot",
            section_key=None,
            inputs=inputs,
            identity=identity,
        )
        lookup = {
            "task_id": task_id,
            "plan_version": self._plan_version,
            "artifact_source_fingerprint": self._artifact_fingerprint,
            "stage_name": "append_snapshot",
            "section_key": None,
            "input_fingerprint": input_fingerprint,
            "prompt_version": identity.prompt_version,
            "logical_route": identity.logical_route,
            "model_profile_id": identity.model_profile_id,
        }
        reusable = self.stage_repo.find_reusable(**lookup)
        if reusable and reusable.structured_output:
            snapshot = self._completed_snapshot(reusable)
            if snapshot is not None:
                return snapshot
        if self.expected_snapshot_base_version is not None:
            latest_snapshot = ReportSnapshotRepository(
                self.session
            ).get_latest(task_id)
            if (
                latest_snapshot is None
                or latest_snapshot.version
                != self.expected_snapshot_base_version
            ):
                raise SnapshotVersionConflict(task_id)
        stage = self._new_stage(
            stage_name="append_snapshot",
            section_key=None,
            input_fingerprint=input_fingerprint,
            identity=identity,
        )
        try:
            claimed = self.stage_repo.claim(stage)
            if claimed.id != stage.id:
                snapshot = self._completed_snapshot(claimed)
                if snapshot is None:
                    raise ReaderReportPipelineError(
                        "Reader-ready snapshot append requires review"
                    )
                return snapshot
            self.session.commit()
        except ReportGenerationStageAmbiguous as exc:
            self.session.rollback()
            raise ReaderReportPipelineError(
                "Reader-ready snapshot append requires review"
            ) from exc

        conclusion_status = getattr(self, "_conclusion_status_override", None) or self.validator.derive_conclusion_status(
            edited_drafts=list(drafts.values()),
            artifacts=self.artifacts,
            evidence_items=self.context.evidence_items,
        )
        profile_ids = sorted(
            {
                row.model_profile_id
                for row in self.stage_repo.list_for_operation(self.operation_key)
                if row.model_profile_id != "deterministic"
            }
        )
        mechanism = getattr(self, "_mechanism", None)
        papers = self._papers_for_snapshot(task_id)
        self._papers = papers
        usage = self.usage_summary() if self._usage or self._paid_call_cap is not None else None
        if mechanism is not None:
            usage = dict(usage or {})
            usage["mechanism_calls"] = sum(repo.coverage.llm_calls for repo in mechanism.repos)
            # The snapshot table has no mechanism column. Keep a copy in provenance
            # so a later one-section regenerate can restore it without a new table.
            usage["mechanism"] = mechanism.model_dump(mode="json")
        if papers is not None:
            usage = dict(usage or {})
            # The snapshot table has no papers column. Regen reads this copy back.
            usage["papers"] = papers.model_dump(mode="json")
        provenance = ReportSnapshotProvenance(
            renderer_name="reader-ready-pipeline",
            renderer_version="1.0",
            source_fingerprint=_fingerprint(inputs),
            generation_reason="workflow",
            model_profile_id=",".join(profile_ids) if profile_ids else None,
            usage_summary=usage,
            slot_trace=getattr(self, "_slot_trace", None),
        )
        try:
            snapshot = self.renderer.render(
                task_id=task_id,
                template=self.context.task.template or "research_landscape",
                artifacts=self.artifacts,
                outline=outline,
                drafts=drafts,
                conclusion_status=conclusion_status,
                section_evidence_counts={
                    key: len(packets[key].evidence) for key in CANONICAL_SECTION_KEYS
                },
                generation_provenance=provenance,
                comparison_table=self._comparison_table,
                mechanism=mechanism,
                papers=papers,
                hidden_sections=getattr(self, "_hidden_sections", None) or (),
                **({"quick_read": self._quick_read} if self._quick_read else {}),
                reader_refs={
                    item.evidence_id: item.reader_ref
                    for item in packets["method_comparison"].evidence
                },
            )
            if papers is not None:
                snapshot = snapshot.model_copy(update={"papers": papers})
            snapshot = attach_cited_evidence(snapshot, packets)
            if self.target_section is not None and self.expected_snapshot_base_version is not None:
                base = ReportSnapshotRepository(self.session).get_latest(task_id)
                if base is not None and base.version == self.expected_snapshot_base_version:
                    snapshot = splice_untouched_sections(snapshot, base, self.target_section)
            evaluation = self.quality_gate.evaluate(
                task_id=task_id,
                snapshot_id=snapshot.id,
                artifacts=self.artifacts,
                evidence_items=self.context.evidence_items,
                snapshot=snapshot,
                output_language=self.context.task.output_language.value,
                reader_validation_issues=list(validation_issues),
            )
            manifest = self._frozen_support_manifest()
            ledger = self._build_evidence_ledger(
                task_id=task_id,
                snapshot_id=snapshot.id,
                outline=outline,
                drafts=drafts,
                reviews=reviews,
            )
            publication_status = (
                ReportSnapshotStatus.BLOCKED
                if evaluation.is_blocked
                else ReportSnapshotStatus.DRAFT
            )
            publication_level = publication_level_for(
                status=publication_status,
                reader_ready=snapshot.reader_ready,
            )
            gap_summary = gap_summary_from_ledger(
                ledger[2] if ledger else None,
                claims=ledger[3] if ledger else 0,
            )
            decision = getattr(self, "_ledger_decision", None)
            if (
                decision is not None
                and decision.level == "reader_ready_with_gaps"
                and not evaluation.is_blocked
                and gap_summary is not None
            ):
                publication_level = PublicationLevel.READER_READY_WITH_GAPS
                gap_summary = gap_summary.model_copy(update={
                    "gaps": [GapItem.model_validate(gap) for gap in decision.gaps],
                })
            snapshot = snapshot.model_copy(
                update={
                    "status": publication_status,
                    "quality_evaluation_id": evaluation.id,
                    **reader_snapshot_identity(self.reader_mode),
                    **(
                        {"support_manifest": manifest}
                        if manifest is not None
                        else {}
                    ),
                    "publication_level": publication_level,
                    "gap_summary": gap_summary,
                    "mechanism_figures": _figures_for_snapshot(mechanism),
                }
            )
            snapshot = ReportSnapshotRepository(self.session).create_next(
                snapshot,
                expected_base_version=self.expected_snapshot_base_version,
            )
            if ledger is not None:
                try:
                    from ..storage.report_ledger_repository import ReportLedgerRepository

                    repository = ReportLedgerRepository(self.session)
                    repository.add_claims(ledger[0])
                    repository.add_links(ledger[1])
                    summary = ledger[2]
                    logger.info(
                        "REPORT_EVIDENCE_LEDGER task=%s snapshot=%s claims=%d supported=%d "
                        "contradicted=%d insufficient=%d critical_not_supported=%d "
                        "unverified_links=%d level=%s quality_blocked=%s",
                        task_id,
                        snapshot.id,
                        ledger[3],
                        summary.verdicts["supported"],
                        summary.verdicts["contradicted"],
                        summary.verdicts["insufficient"],
                        summary.critical_verdicts["contradicted"]
                        + summary.critical_verdicts["insufficient"],
                        summary.unverified_links,
                        summary.level,
                        evaluation.is_blocked,
                    )
                except Exception:  # observation only; must never block a snapshot
                    logger.warning(
                        "REPORT_EVIDENCE_LEDGER_SKIPPED task=%s", task_id, exc_info=True
                    )
            ReportQualityEvaluationRepository(self.session).add(evaluation)
            self.stage_repo.complete(
                stage.id,
                structured_output={"snapshot_id": snapshot.id},
                output_fingerprint=_fingerprint({"snapshot_id": snapshot.id}),
                completed_at=datetime.now(timezone.utc),
            )
            self.session.flush()
            if self.owns_final_commit:
                from ..storage.tables import ResearchGenerationOperationTable
                from .report_operation_close import close_report_operations

                research = self.session.get(
                    ResearchGenerationOperationTable,
                    self.operation_key,
                )
                if research is None:
                    self.session.commit()
                else:
                    close_report_operations(
                        self.session,
                        operation_key=self.operation_key,
                        status="completed",
                        snapshot_id=snapshot.id,
                        task_id=task_id,
                    )
            return snapshot
        except BaseException as exc:
            self.session.rollback()
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            try:
                self.stage_repo.mark_needs_review(
                    stage.id,
                    error_summary=f"{type(exc).__name__}: {exc}",
                    updated_at=datetime.now(timezone.utc),
                )
                self.session.commit()
            except Exception:
                self.session.rollback()
            if isinstance(exc, SnapshotVersionConflict):
                raise
            raise ReaderReportPipelineError(
                "Reader-ready snapshot stage requires review"
            ) from exc

    def _completed_snapshot(
        self,
        stage: ReportGenerationStageResult,
    ) -> ReportSnapshot | None:
        if (
            stage.status is not ReportGenerationStageStatus.COMPLETED
            or stage.structured_output is None
        ):
            return None
        snapshot_id = stage.structured_output.get("snapshot_id")
        if not isinstance(snapshot_id, str):
            return None
        snapshot = ReportSnapshotRepository(self.session).get_by_id(snapshot_id)
        if snapshot is None:
            return None
        evaluation = ReportQualityEvaluationRepository(
            self.session
        ).get_for_snapshot(snapshot_id)
        if (
            evaluation is None
            or snapshot.quality_evaluation_id != evaluation.id
        ):
            return None
        return snapshot

    def _bound_reader_mode(self) -> str:
        from ..storage.repositories import ReportGenerationOperationRepository
        from .report_reader_mode import reader_contract_mode

        current = reader_contract_mode()
        stored = ReportGenerationOperationRepository(
            self.session
        ).bind_reader_contract_mode(
            task_id=self.context.task.task_id,
            operation_key=self.operation_key,
            owner_id="reader-pipeline",
            mode=current,
        )
        if stored in {"legacy", "shadow", "v2"}:
            mode = stored
        elif stored == "reader-support-v2":
            mode = "v2"
        else:
            mode = "legacy"
        self.reader_mode = mode
        return mode

    def _compile_support_preflight(self):
        from ..models.report_support import ReportPreflightResult
        from .report_chapter_support import compile_chapter_support
        from .report_research_contract import ResearchContractError, freeze_research_contract
        from .report_support_catalog import SupportCatalogError
        from .report_support_compatibility import project_v1_catalog

        try:
            contract = freeze_research_contract(self.context)
            catalog = project_v1_catalog(
                contract,
                self.artifacts,
                list(self.context.evidence_items),
            )
        except (ResearchContractError, SupportCatalogError) as exc:
            self.support_contract = None
            self.support_catalog = None
            result = ReportPreflightResult(
                disposition="invalid",
                issue_codes=tuple(exc.issue_codes),
                chapters=(),
                fingerprint="invalid",
            )
            self.support_preflight = result
            return result
        self.support_contract = contract
        self.support_catalog = catalog
        result = compile_chapter_support(contract, catalog)
        self.support_preflight = result
        return result

    def _apply_v2_support_gate(self, outline) -> None:
        """Outline, packets, and later reviews share resolve_support."""
        if self.reader_mode not in {"shadow", "v2"} or self.support_catalog is None:
            return
        from .report_chapter_support import finalize_support_outline

        self.support_outline_issues = finalize_support_outline(
            outline,
            self.support_contract,
            self.support_preflight,
        )
        blocking_outline = [
            code
            for code in self.support_outline_issues
            if code != "REQUIREMENT_COVERAGE_GAP"
        ]
        if self.reader_mode == "v2" and blocking_outline:
            raise ReaderReportPipelineError(
                blocking_outline[0],
                failure_code=blocking_outline[0],
            )
        self._ensure_v2_packets()

    def _recheck_resolved_support(self) -> None:
        if self.reader_mode not in {"shadow", "v2"} or self.support_catalog is None:
            return
        from .report_support_policy import SupportUseError, resolve_support

        for packet in self.v2_packets.values():
            for entry in packet.selected_support_entries:  # type: ignore[attr-defined]
                use = entry.allowed_uses[0] if entry.allowed_uses else "gap_notice"
                try:
                    resolve_support(self.support_catalog, entry.support_id, use)
                except SupportUseError as exc:
                    if self.reader_mode == "v2":
                        raise ReaderReportPipelineError(exc.code) from exc

    def _assert_v2_packets_writable(self, packets=None) -> None:
        """Same writability predicate immediately before a v2 paid call."""
        if self.reader_mode != "v2":
            return
        from ..models.report_support import SectionEvidencePacketV2
        from .report_chapter_support import assert_section_writable
        from .report_support_policy import SupportUseError

        chosen = self.v2_packets if packets is None else packets
        if not chosen:
            raise ReaderReportPipelineError(
                "V2 packet is missing",
                failure_code="V2_PACKET_MISSING",
            )
        for packet in chosen.values():
            if not isinstance(packet, SectionEvidencePacketV2):
                raise ReaderReportPipelineError(
                    "V2 packet is missing",
                    failure_code="V2_PACKET_MISSING",
                )
            try:
                assert_section_writable(packet)
            except SupportUseError as exc:
                raise _unwritable_pipeline_error(exc.code) from exc

    def _ensure_v2_packets(self) -> None:
        """Build V2 packets before any outline or section model call."""
        if self.reader_mode not in {"shadow", "v2"} or self.support_catalog is None:
            return
        if self.support_preflight is None or self.v2_packets:
            return
        from .report_chapter_support import build_section_packet
        from .report_support_policy import SupportUseError, resolve_support

        packets: dict[str, object] = {}
        for chapter in self.support_preflight.chapters:
            try:
                packet = build_section_packet(
                    self.support_contract,
                    self.support_catalog,
                    chapter,
                    list(self.context.evidence_items),
                )
                for entry in packet.selected_support_entries:
                    use = entry.allowed_uses[0] if entry.allowed_uses else "gap_notice"
                    resolve_support(self.support_catalog, entry.support_id, use)
            except SupportUseError as exc:
                if self.reader_mode == "v2":
                    raise ReaderReportPipelineError(
                        "V2 packet is missing",
                        failure_code="V2_PACKET_MISSING",
                    ) from exc
                continue
            packets[chapter.section_key] = packet
        self.v2_packets = packets
        if self.reader_mode == "v2" and set(self.v2_packets) != set(CANONICAL_SECTION_KEYS):
            raise ReaderReportPipelineError(
                "V2 packet is missing",
                failure_code="V2_PACKET_MISSING",
            )

    def _packets_for_writing(self, packets):
        """V2 section writes use the shared packet, not the owner-type filter."""
        if self.reader_mode != "v2":
            return packets
        missing = [key for key in packets if key not in self.v2_packets]
        if missing or not self.v2_packets:
            raise ReaderReportPipelineError(
                "V2 packet is missing",
                failure_code="V2_PACKET_MISSING",
            )
        return {key: self.v2_packets[key] for key in packets}

    def _packets_with_table_support(self, packets):
        """Inject table summaries without recomputing the packet fingerprint."""
        table = self._comparison_table
        if table is None:
            return packets
        from ..models.reader_report import SectionEvidenceRelationship
        from .method_comparison_fill import table_support_relationships

        method_rels, decision_rels = table_support_relationships(table)
        if not method_rels and not decision_rels:
            return packets
        updated = dict(packets)
        for key, extra in (
            ("method_comparison", method_rels),
            ("decision_path", decision_rels),
        ):
            if not extra or key not in updated:
                continue
            packet = updated[key]
            # V2 writing packets are SectionEvidencePacketV2 and have no support_relationships.
            current = getattr(packet, "support_relationships", None)
            if current is None:
                continue
            updated[key] = packet.model_copy(update={
                "support_relationships": [
                    *packet.support_relationships,
                    *[SectionEvidenceRelationship.model_validate(item) for item in extra],
                ],
            })
        return updated

    def _reject_model_sentences(self, drafts, packets=None) -> None:
        if self.reader_mode != "v2" or self.support_catalog is None:
            return
        packet_map = self.v2_packets if packets is None else packets
        if not packet_map:
            return
        from .report_support_policy import review_model_sentences

        issues = _without_ledger_adjudicated(review_model_sentences(self.support_catalog, packet_map, drafts))
        self.support_binding_issues = issues
        if issues:
            from .report_generation_failure import failure_for_output

            first = issues[0]
            failure = failure_for_output(
                stage_name="sentence_support_validation",
                section_key=first.section_key,
                issue_codes=tuple(dict.fromkeys(issue.code for issue in issues)),
                local_repair_used=True,
            )
            raise ReaderReportPipelineError(first.code, failure=failure)

    async def _repair_model_sentences(self, drafts, packets, *, outline, stage_name):
        """Repair only invalid sentence coordinates, once, through durable stages."""
        if self.reader_mode != "v2" or self.support_catalog is None:
            return drafts
        from .report_support_policy import review_model_sentences, bindings_from_production_draft

        issues = _without_ledger_adjudicated(review_model_sentences(self.support_catalog, packets, drafts))
        if not issues:
            return drafts
        # A fabricated result or a factual claim disguised as structure is a
        # hard safety failure, not a metadata-only use mismatch.
        for issue in issues:
            projected = bindings_from_production_draft(drafts[issue.section_key], packets[issue.section_key])
            structural = projected is not None and any(
                binding.location.model_dump_json() == issue.field and binding.kind == "structural"
                for binding in projected.bindings
            )
            if structural or issue.code in {"PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED", "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME"}:
                self._reject_model_sentences(drafts, packets)
        locations = {}
        details = {}
        for issue in issues:
            if issue.section_key is None or issue.field is None:
                self._reject_model_sentences(drafts, packets)
            locations.setdefault(issue.section_key, set()).add(issue.field)
            details.setdefault(issue.section_key, []).append(f"{issue.code}: {issue.field}")
        for key in details:
            uses = sorted({use for entry in packets[key].selected_support_entries for use in entry.allowed_uses})
            if uses == ["source_attribution"]:
                details[key].insert(0,
                    "This packet permits only source_attribution. For every flagged factual sentence, "
                    "write a narrow observation explicitly attributed to the supplied source and use "
                    "kind=source_attributed_claim. Do not preserve the unsupported claim by merely "
                    "changing its kind: one repository's observation cannot establish a conclusion "
                    "about all repositories or this task's execution. A purely organizational lead "
                    "may be a transition without factual content. The rejected text below is not evidence; "
                    "the bound topics are candidate source boundaries, not support for the old text. "
                    "Choose a matching allowed_anchor_catalog row and copy its complete binding.")
                for annotation in drafts[key].sentence_annotations:
                    location = annotation.location.model_dump_json()
                    if location not in locations[key]:
                        continue
                    tokens = {anchor.claim_id for anchor in drafts[key].claim_anchors
                              if anchor.location == annotation.location}
                    topics = [entry.text for entry in packets[key].selected_support_entries
                              if entry.support_id in tokens or entry.claim_id in tokens]
                    details[key].append(json.dumps({
                        "location": annotation.location.model_dump(mode="json"),
                        "rejected_kind": annotation.kind.value,
                        "rejected_text": annotation.text,
                        "bound_source_topics": topics,
                    }, ensure_ascii=False))
            elif "source_attribution" not in uses:
                details[key].insert(0, "This packet allows only these support uses: " + ", ".join(uses)
                    + ". Do not use source_attributed_claim here. Rewrite the flagged text to exactly one supported statement: "
                    "assertion -> claim, planned_action -> proposal, gap_notice -> limitation, scope -> boundary. "
                    "Select a matching catalog anchor; relabeling an unsupported statement is insufficient.")
        revisions = {
            key: RevisionDirective(
                target_section=key,
                feedback_category="accuracy",
                feedback=_bounded_revision_feedback("Repair only these sentence locations and their kinds/anchors. "
                "Use each catalog row only for its allowed_uses; source_attribution requires "
                "source_attributed_claim with explicit attribution. Rewrite unsupported "
                "proposals or limitations as supported source observations when needed. "
                "Keep all other text and locations unchanged.", list(dict.fromkeys(lines))),
            ) for key, lines in details.items()
        }
        revised = await self._write_sections(
            outline=outline, packets=packets, stage_name=stage_name,
            revisions=revisions, only=list(locations), existing=drafts,
            authorized_revision_locations=locations,
        )
        self._reject_model_sentences(revised, packets)
        return revised

    def _reclaim_unsent_attempt(self, lookup: dict[str, object], identity, attempt_number: int):
        """Open the same unsent attempt again. Unknown and needs_review rows stay."""
        if not identity.paid or identity.model_profile_id == "deterministic":
            return None
        from .report_budget import lookup_reservation_state
        from .report_generation_failure import (
            classify_transport_failure,
            should_automatically_resend,
        )

        stage_key = self._reservation_stage_key(
            str(lookup["stage_name"]),
            lookup["section_key"],
            str(lookup["input_fingerprint"]),
        )
        state = lookup_reservation_state(
            self.session.get_bind(),
            operation_key=self.operation_key,
            stage_key=stage_key,
            attempt=attempt_number,
        )
        if state not in {None, "not_sent"}:
            return None
        failure = classify_transport_failure(
            stage_name=str(lookup["stage_name"]),
            request_state="not_sent",
            attempt=attempt_number,
        )
        if not should_automatically_resend(failure):
            return None
        rows = self.stage_repo.list_content_attempts(
            task_id=lookup["task_id"],
            plan_version=lookup["plan_version"],
            artifact_source_fingerprint=lookup["artifact_source_fingerprint"],
            stage_name=lookup["stage_name"],
            section_key=lookup["section_key"],
            input_fingerprint=lookup["input_fingerprint"],
            prompt_version=lookup["prompt_version"],
            logical_route=lookup["logical_route"],
            model_profile_id=lookup["model_profile_id"],
        )
        match = next(
            (row for row in rows if row.attempt_number == attempt_number),
            None,
        )
        if match is None or match.status is ReportGenerationStageStatus.COMPLETED:
            return None
        if state is None:
            stored = match.failure_data or {}
            # The stage cap can refuse before a reservation exists. Absence
            # alone is not proof: require its persisted pre-send budget failure
            # and independently reject any charged/unknown transport.
            if (stored.get("request_state") != "not_sent"
                or "BUDGET_EXHAUSTED" not in stored.get("issue_codes", ())
                or any(row.get("request_state") != "not_sent" for row in self._logical_ledger(stage_key))):
                return None
        if match.status is ReportGenerationStageStatus.RUNNING:
            return match
        if match.status is not ReportGenerationStageStatus.NEEDS_REVIEW:
            return None
        return self.stage_repo.reopen_unsent(
            match.id, updated_at=datetime.now(timezone.utc)
        )

    def _drop_unsent_stage(self, *, stage_name, section_key, input_fingerprint, identity) -> None:
        """A proven unsent attempt can be called again. An unknown outcome stays blocked."""
        if identity.model_profile_id == "deterministic":
            return
        from sqlmodel import select

        from ..storage.tables import ReportGenerationStageTable
        from .report_budget import lookup_reservation_state
        from .report_generation_failure import (
            classify_transport_failure,
            should_automatically_resend,
        )

        stage_key = self._reservation_stage_key(stage_name, section_key, input_fingerprint)
        state = lookup_reservation_state(
            self.session.get_bind(),
            operation_key=self.operation_key,
            stage_key=stage_key,
            attempt=1,
        )
        if state != "not_sent":
            return
        failure = classify_transport_failure(
            stage_name=stage_name, request_state="not_sent", attempt=1
        )
        if not should_automatically_resend(failure):
            return
        rows = self.session.exec(
            select(ReportGenerationStageTable)
            .where(ReportGenerationStageTable.operation_key == self.operation_key)
            .where(ReportGenerationStageTable.stage_name == stage_name)
            .where(ReportGenerationStageTable.input_fingerprint == input_fingerprint)
        ).all()
        released = False
        for row in rows:
            if row.status in {"needs_review", "failed", "completed"}:
                continue
            self.session.delete(row)
            released = True
        if released:
            self.session.commit()

    def _frozen_support_manifest(self) -> dict[str, object] | None:
        if self.reader_mode == "shadow":
            return {"support_diff_count": int(self.support_diff_count)}
        catalog = self.support_catalog
        preflight = self.support_preflight
        if self.reader_mode != "v2" or catalog is None or preflight is None:
            # 非 v2（slot / write_first）也冻结证据摘录，读者端证据索引才能显示来源，
            # 而不是全部落入 unresolved。
            return frozen_evidence_manifest(self.context.evidence_items)
        return {
            "catalog": catalog.model_dump(mode="json"),
            "preflight": preflight.model_dump(mode="json"),
            "outline_issues": list(self.support_outline_issues),
            "binding_issues": [issue.code for issue in self.support_binding_issues],
            "packets": [
                packet.model_dump(mode="json")  # type: ignore[attr-defined]
                for packet in self.v2_packets.values()
            ],
            "resolved_packets": [
                {
                    "section_key": packet.section_key,  # type: ignore[attr-defined]
                    "fingerprint": packet.fingerprint,  # type: ignore[attr-defined]
                    "support_ids": [
                        entry.support_id
                        for entry in packet.selected_support_entries  # type: ignore[attr-defined]
                    ],
                }
                for packet in self.v2_packets.values()
            ],
        }

    def _support_diff_count(self, v1_packets) -> int:
        """Sanitized id difference. The count does not include evidence text."""

        def ids(packet) -> set[str]:
            found: set[str] = set()
            for item in getattr(packet, "evidence", ()) or ():
                evidence_id = getattr(item, "evidence_id", None) or getattr(item, "id", None)
                if evidence_id:
                    found.add(str(evidence_id))
            return found

        v1_ids: set[str] = set()
        v2_ids: set[str] = set()
        for packet in v1_packets.values():
            v1_ids.update(ids(packet))
        for packet in self.v2_packets.values():
            v2_ids.update(ids(packet))
        return len(v1_ids.symmetric_difference(v2_ids))

    def _reservation_stage_key(
        self,
        stage_name: str,
        section_key: CanonicalSectionKey | None,
        input_fingerprint: str,
    ) -> str:
        return f"{stage_name}:{section_key or ''}:{input_fingerprint}"

    def _next_approved_attempt(self, lookup: dict[str, object], identity) -> int:
        """A new grant may append one attempt. The same grant does not resend."""
        rows = self.stage_repo.list_content_attempts(
            task_id=lookup["task_id"],
            plan_version=lookup["plan_version"],
            artifact_source_fingerprint=lookup["artifact_source_fingerprint"],
            stage_name=lookup["stage_name"],
            section_key=lookup["section_key"],
            input_fingerprint=lookup["input_fingerprint"],
            prompt_version=lookup["prompt_version"],
            logical_route=lookup["logical_route"],
            model_profile_id=lookup["model_profile_id"],
        )
        if not rows:
            return 1
        completed = [
            row
            for row in rows
            if row.status is ReportGenerationStageStatus.COMPLETED
            and row.structured_output is not None
        ]
        if completed:
            return max(row.attempt_number for row in completed)
        latest = max(rows, key=lambda row: row.attempt_number)
        if not identity.paid or identity.model_profile_id == "deterministic":
            return latest.attempt_number
        from .report_budget import lookup_active_grant_id, reservation_grant_id

        active = lookup_active_grant_id(
            self.session.get_bind(), self.context.task.task_id
        )
        owner = reservation_grant_id(
            self.session.get_bind(),
            operation_key=self.operation_key,
            stage_key=self._reservation_stage_key(
                str(lookup["stage_name"]),
                lookup["section_key"],
                str(lookup["input_fingerprint"]),
            ),
            attempt=latest.attempt_number,
        )
        if active and owner and active != owner:
            return latest.attempt_number + 1
        return latest.attempt_number

    def _gate_paid_attempt(
        self,
        *,
        stage_name: str,
        section_key: CanonicalSectionKey | None,
        input_fingerprint: str,
        identity,
        attempt: int = 1,
    ) -> str | None:
        """Reserve a paid attempt and refuse an unknown resend before transport."""
        if identity.model_profile_id == "deterministic":
            return None
        import sqlite3

        from sqlalchemy.exc import IntegrityError

        from .report_budget import lookup_reservation_state, try_reserve
        from .report_generation_failure import (
            classify_transport_failure,
            should_automatically_resend,
        )

        stage_key = self._reservation_stage_key(
            stage_name, section_key, input_fingerprint
        )
        engine = self.session.get_bind()
        existing = lookup_reservation_state(
            engine,
            operation_key=self.operation_key,
            stage_key=stage_key,
            attempt=attempt,
        )
        if existing in {"unknown", "reserved"}:
            failure = classify_transport_failure(
                stage_name=stage_name, request_state="unknown", attempt=attempt
            )
            if not should_automatically_resend(failure):
                raise ReaderReportPipelineError(
                    failure.code,
                    failure=failure,
                    failure_code=failure.code,
                )
        if existing == "not_sent":
            failure = classify_transport_failure(
                stage_name=stage_name, request_state="not_sent", attempt=attempt
            )
            if not should_automatically_resend(failure):
                raise ReaderReportPipelineError(failure.code)
        if existing is None:
            preview = classify_transport_failure(
                stage_name=stage_name, request_state="not_sent", attempt=attempt
            )
            unknown = classify_transport_failure(
                stage_name=stage_name, request_state="unknown", attempt=attempt
            )
            if (
                preview.code == "MODEL_OUTCOME_UNKNOWN"
                or preview.request_state != "not_sent"
                or should_automatically_resend(unknown)
            ):
                raise ReaderReportPipelineError("MODEL_OUTCOME_UNKNOWN")
            try:
                from .report_budget import lookup_active_grant_id

                reserved = try_reserve(
                    engine,
                    operation_key=self.operation_key,
                    stage_key=stage_key,
                    attempt=attempt,
                    maximum=self.call_budget,
                    grant_id=lookup_active_grant_id(
                        engine, self.context.task.task_id
                    ),
                )
            except (IntegrityError, sqlite3.IntegrityError):
                reserved = False
            if not reserved:
                from .report_generation_failure import failure_for_budget

                blocked = failure_for_budget(
                    stage_name=stage_name, section_key=section_key, attempt=attempt
                )
                raise ReaderReportPipelineError(
                    blocked.code,
                    failure=blocked,
                    failure_code=blocked.code,
                )
        return stage_key

    def _record_paid_outcome(self, stage_key: str, state: str, *, attempt: int = 1) -> None:
        from .report_budget import record_reservation_state

        record_reservation_state(
            self.session.get_bind(),
            operation_key=self.operation_key,
            stage_key=stage_key,
            attempt=attempt,
            state=state,
        )

    def _logical_ledger(self, logical_call_id: str) -> list[dict[str, object]]:
        from .report_budget import list_transport_attempts

        return list_transport_attempts(
            self.session.get_bind(),
            operation_key=self.operation_key,
            logical_call_id=logical_call_id,
        )

    def _provider_meta(self, exc: BaseException) -> dict[str, object] | None:
        current: BaseException | None = exc
        seen: set[int] = set()
        found: dict[str, object] | None = None
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            meta = getattr(current, "provider_meta", None)
            if isinstance(meta, dict):
                found = meta
            current = current.__cause__
        return found

    def _classify_paid_failure(
        self,
        *,
        stage_name: str,
        section_key: CanonicalSectionKey | None,
        reservation_key: str | None,
        logical_call_id: str,
        exc: BaseException,
        attempt: int = 1,
    ):
        from .report_generation_failure import resolve_paid_failure

        failure = resolve_paid_failure(
            exc,
            self._logical_ledger(logical_call_id),
            stage_name=stage_name,
            section_key=section_key,
            attempt=attempt,
            logical_call_id=logical_call_id,
        )
        if reservation_key is not None:
            self._record_paid_outcome(
                reservation_key, failure.request_state, attempt=attempt
            )
        return failure

    async def generate(self, task_id: str) -> ReportSnapshot:
        from .report_budget import lookup_active_grant_id, operation_transport_scope

        grant_id = lookup_active_grant_id(self.session.get_bind(), task_id)
        with operation_transport_scope(
            self.session.get_bind(),
            self.operation_key,
            grant_id=grant_id,
            require_grant=True,
        ):
            from .reader_report_prompts import shared_report_prefix

            with shared_report_prefix(self.context):
                return await self._generate_for_operation(task_id)

    async def _repair_final_validation(self, *, outline, drafts, packets, review, issues,
                                       allowed_resolution_fingerprints=()):
        """One bounded repair after the final gate; never publish its result unchecked."""
        targets = set(issue.section_key for issue in issues if issue.blocking and issue.section_key)
        targets.update(issue.section_key for issue in review.issues)
        targets.update(item.section_key for item in review.binding_assessments if item.status != "supported")
        ordered = [key for key in CANONICAL_SECTION_KEYS if key in targets]
        if not ordered:
            return drafts, review
        directives = _grounding_revision_directives(review, ordered, packets=packets)
        prior_unit_failures = set()
        prior_kind_failures = set()
        if getattr(self, "stage_repo", None) is not None:
            for saved in self.stage_repo.list_for_operation(self.operation_key):
                if (saved.stage_name == "section_final_validation_regeneration"
                        and "UNIT_NOT_AUTHORIZED" in (saved.failure_data or {}).get("issue_codes", ())):
                    prior_unit_failures.add(saved.section_key)
                if (saved.stage_name == "section_final_validation_regeneration"
                        and set((saved.failure_data or {}).get("issue_codes", ())) & {
                            "ASSERTION_KIND_MISMATCH", "SOURCE_ATTRIBUTION_REQUIRED", "SUPPORT_USE_NOT_ALLOWED"
                        }):
                    prior_kind_failures.add(saved.section_key)
        for key in ordered:
            lines = [issue.message for issue in issues if issue.blocking and issue.section_key == key]
            feedback = (
                "Final evidence repair: rewrite the flagged chapter conservatively using only its frozen catalog. "
                "Each factual sentence should describe ONE repository or ONE source observation and use one "
                "exact catalog row; never put three repositories into a sentence with only two anchors. "
                "Every numeral, metric and constraint must occur in that sentence's own bound support or evidence. "
                "Do not combine an approved object, time limit and approval rule under object-only anchors. "
                "State model-inference scores explicitly as static model assessments, not measured results. "
                "Preserve uncertainty and negation; do not add explanations, deductions, recommendations or "
                "cross-dimension reasons to source_attributed_claim. Narrow such auxiliary items to an exact "
                "source statement when no proposal/gap row authorizes interpretation. "
                "Use short Chinese clauses, preserving identifiers and metric names. Preserve all existing "
                "typed sentence locations and paragraph anchors; do not invent additional sentences. "
                "All sentences in this chapter are authorized for correction, while other chapters are frozen."
            )
            if key in prior_unit_failures:
                feedback = (
                    "The previous candidate was rejected with UNIT_NOT_AUTHORIZED. Do NOT delete the lead, "
                    "any paragraph, or any existing limitation: these are REQUIRED units. Keep every old "
                    "limitation coordinate and rewrite it as a narrow statement supported by a catalog row "
                    "with the correct kind. A reviewer suggesting omission does not authorize deleting a "
                    "required unit. Do not return limitations=[] when the previous draft has limitations. "
                ) + feedback
            if key in prior_kind_failures:
                uses = sorted({use for entry in packets[key].selected_support_entries for use in entry.allowed_uses})
                feedback = (
                    "The previous candidate failed the support-use gate. Exact allowed uses for this chapter: "
                    + ", ".join(uses) + ". assertion rows MUST use kind=claim even when explicitly describing "
                    "a model's static assessment; attribution in wording does not imply source_attributed_claim. "
                    "Only source_attribution rows permit source_attributed_claim. planned_action -> proposal, "
                    "gap_notice -> limitation, scope -> approved boundary. Preserve the catalog label and "
                    "requires_user_review independently of sentence kind. Do not follow a review instruction "
                    "to change kind when that conflicts with the selected row's allowed_uses. "
                ) + feedback
            directives[key] = directives[key].model_copy(update={
                "feedback": _bounded_revision_feedback(feedback, [*lines, directives[key].feedback])
            })
        revised = await self._write_sections(outline=outline, packets=packets,
            stage_name="section_final_validation_regeneration", revisions=directives,
            only=ordered, existing=drafts, authorized_revision_locations={
                key: {a.location.model_dump_json() for a in drafts[key].sentence_annotations}
                for key in ordered
            })
        self._reject_model_sentences(revised, packets)
        checked = await self._review_grounding(revised, packets, review_stage="post_edit",
            allowed_resolution_fingerprints=allowed_resolution_fingerprints,
            stage_name="grounding_review_final_repair", only=ordered, previous_review=review)
        return revised, checked

    def _frozen_source_entities(self):
        artifact = self.artifacts.get(ArtifactType.RESEARCH_LANDSCAPE)
        if artifact is None:
            return []
        return [{"id": item.id, "name": item.name, "entity_type": item.entity_type,
                 "artifact_id": artifact.id, "artifact_version": artifact.version}
                for item in artifact.payload.entities]

    async def _repair_final_feedback(self, *, outline, drafts, packets, review, issues,
                                     allowed_resolution_fingerprints=(), precise=False):
        """One final correction driven by the latest exact review, with compact coordinates."""
        from .report_final_gate import current_publish_blockers

        current_issues = current_publish_blockers(issues)
        targets = {issue.section_key for issue in current_issues if issue.section_key}
        targets.update(issue.section_key for issue in review.issues)
        targets.update(item.section_key for item in review.binding_assessments if item.status != "supported")
        ordered = [key for key in CANONICAL_SECTION_KEYS if key in targets]
        if not ordered:
            return drafts, review
        directives = {}
        unit_retry_sections = set()
        if precise and getattr(self, "stage_repo", None) is not None:
            unit_retry_sections = {
                saved.section_key for saved in self.stage_repo.list_for_operation(self.operation_key)
                if saved.stage_name == "section_final_precise_regeneration"
                and "UNIT_NOT_AUTHORIZED" in (saved.failure_data or {}).get("issue_codes", ())
            }
        for key in ordered:
            lines = []
            for item in review.binding_assessments:
                if item.section_key != key or item.status == "supported":
                    continue
                loc = item.location
                lines.append(f"field={loc.field.value} paragraph={loc.paragraph_anchor} "
                             f"item={loc.item_index} sentence={loc.sentence_index}: {item.rationale}")
            lines.extend(f"paragraph={issue.paragraph_anchor}: {issue.revision_instruction}"
                         for issue in review.issues if issue.section_key == key)
            lines.extend(f"{issue.field}: {issue.message}" for issue in current_issues if issue.section_key == key)
            uses = sorted({use for entry in packets[key].selected_support_entries for use in entry.allowed_uses})
            header = (
                "Correct the latest final review below. Use exact frozen support text; do not add unsupported "
                "causes, rankings or source attributions. Each factual sentence should cover one source/repository "
                "with its correct catalog row. Stay in Chinese; faithful translation is allowed. Keep every "
                "existing lead, paragraph and limitation coordinate; never delete mandatory units. For a rejected "
                "auxiliary explanation, use a short faithful statement supported by a selected row. Preserve "
                "unflagged sentences. Available uses: " + ", ".join(uses) + ". "
                "assertion -> claim (including attributed model scores); source_attribution -> source_attributed_claim; "
                "planned_action -> proposal; gap_notice -> limitation; scope -> approved boundary. "
                "A gap may repeat its exact bounded limitation; do not invent other missing evidence. "
                "Do not retain an unsupported sentence unchanged."
            )
            directives[key] = RevisionDirective(target_section=key, feedback_category="evidence_boundary",
                feedback=_bounded_revision_feedback(header, list(dict.fromkeys(lines))))
            if precise:
                from .reader_report_prompts import PreciseRevisionDirective

                corrections = [{"location": a.location.model_dump(mode="json"), "text": a.text,
                    "reasons": list(dict.fromkeys(item.rationale for item in review.binding_assessments
                        if item.section_key == key and item.location == a.location and item.status != "supported"))}
                    for a in drafts[key].sentence_annotations]
                if key in unit_retry_sections:
                    from .report_sentence_revision import _OPTIONAL_LIST_FIELDS

                    for item in corrections:
                        item["required"] = item["location"]["field"] not in _OPTIONAL_LIST_FIELDS
                    prefix = (
                        "The previous candidate failed UNIT_NOT_AUTHORIZED by omitting an existing coordinate. "
                        "Do NOT delete or move any correction_items entry with required=true, including existing "
                        "project_implications and misconception_corrections. Retain the same field, item index, "
                        "paragraph anchor and sentence index; rewrite its content and binding faithfully. "
                        "Moving a proposal into a paragraph does not replace its required auxiliary coordinate. "
                        "Only fully authorized teaching_examples or follow_up_questions may be deleted. "
                    )
                    directives[key] = directives[key].model_copy(update={
                        "feedback": _bounded_revision_feedback(prefix, [directives[key].feedback])})
                directives[key] = PreciseRevisionDirective(**directives[key].model_dump(),
                    correction_items=corrections, source_entities=self._frozen_source_entities())
        revised = await self._write_sections(outline=outline, packets=packets,
            stage_name="section_final_precise_regeneration" if precise else "section_final_feedback_regeneration", revisions=directives,
            only=ordered, existing=drafts, authorized_revision_locations={
                key: {item.location.model_dump_json() for item in drafts[key].sentence_annotations}
                for key in ordered})
        self._reject_model_sentences(revised, packets)
        checked = await self._review_grounding(revised, packets, review_stage="post_edit",
            allowed_resolution_fingerprints=allowed_resolution_fingerprints,
            stage_name="grounding_review_final_precise" if precise else "grounding_review_final_feedback",
            only=ordered, previous_review=review)
        return revised, checked

    async def _repair_final_sentences(self, *, drafts, packets, review, issues,
                                      allowed_resolution_fingerprints=()):
        from .report_sentence_correction import correction_payload
        from .reader_report_prompts import build_sentence_correction_messages, sent_prompt_text

        payload = correction_payload(drafts, packets, review, issues, self._frozen_source_entities())
        if not payload["correction_items"]:
            return drafts, review
        result = await self._stage(stage_name="final_sentence_correction",section_key=None,
            inputs=sent_prompt_text(build_sentence_correction_messages(payload)),
            call=lambda: self.stages.correct_sentences(payload,list(drafts.values())),
            load=GlobalEditResult.model_validate)
        revised = {draft.section_key: draft for draft in result.edited_section_drafts}
        if set(revised) != set(drafts):
            raise ReaderReportPipelineError("Final sentence correction changed the section set")
        changed = [key for key in CANONICAL_SECTION_KEYS
                   if revised[key].model_dump(mode="json") != drafts[key].model_dump(mode="json")]
        if not changed:
            raise ReaderReportPipelineError("Final sentence correction made no change")
        self._reject_model_sentences(revised, packets)
        checked = await self._review_grounding(revised, packets, review_stage="post_edit",
            stage_name="grounding_review_final_sentences",only=changed,previous_review=review,
            allowed_resolution_fingerprints=allowed_resolution_fingerprints)
        return revised, checked

    async def _generate_write_first(self, task_id: str) -> ReportSnapshot:
        """Write first, cite after (2026-10-12).

        outline -> packets -> method table -> one prose call per section ([E#] markers)
        -> server split/ids/ledger -> dedupe -> ONE batched stance call
        -> per-sentence remediation (drop / 待核实) -> support-rate decision -> snapshot.
        No whole-section rewrites, no grounding/pedagogy/editor loops. Every paid stage
        is cached by input fingerprint, so a retry only pays for what never completed.
        """
        from ..models.reader_report import NarrativeSectionCited
        from . import write_first as wf
        from .critical_claim_rewrite import demote_table
        from .evidence_gate import gap_ratio_for
        from .evidence_ledger import extract_claims
        from .reader_report_prompts import (
            _allowed_anchor_catalog,
            build_section_cited_messages,
            sent_prompt_text,
        )
        from .report_generation_failure import failure_for_validation

        settings = get_settings()
        self._preconditions(task_id)
        mode = self._bound_reader_mode()
        if mode in {"shadow", "v2"}:
            preflight = self._compile_support_preflight()
            if mode == "v2" and preflight.disposition in {"invalid", "waiting_user"}:
                raise ReaderReportPipelineError(
                    f"reader support preflight {preflight.disposition}",
                    failure_code="SUPPORT_PLAN_INVALID",
                )
            self._ensure_v2_packets()
        if self.reader_mode == "v2":
            self.outline_finalizer.allow_multi_object = True
        self._paid_call_cap = settings.report_write_first_max_calls
        outline = await self._outline()
        self._apply_v2_support_gate(outline)
        packets = await self._packets(outline)
        self._comparison_table = await self._method_comparison_table(packets)
        writing_packets = self._packets_with_table_support(self._packets_for_writing(packets))
        evidence_text = _evidence_quotes(writing_packets)

        docs: dict[str, wf.SectionDoc] = {}
        catalogs: dict[str, dict[str, dict[str, object]]] = {}
        for key in CANONICAL_SECTION_KEYS:
            self._assert_v2_packets_writable({key: writing_packets[key]})
            catalog = wf.reference_catalog(_allowed_anchor_catalog(writing_packets[key]))
            view = wf.prompt_catalog(catalog, evidence_text)
            packet = writing_packets[key]
            cited = await self._stage(
                stage_name="section_write_cited",
                section_key=key,
                inputs=sent_prompt_text(build_section_cited_messages(outline, packet, catalog=view)),
                call=lambda packet=packet, view=view: self.stages.write_section_cited(
                    outline, packet, catalog=view
                ),
                load=NarrativeSectionCited.model_validate,
            )
            docs[key] = wf.parse_section(cited, key)
            catalogs[key] = catalog
            dependency = self._stage_output_fingerprints.get(("section_write_cited", key))
            if dependency is not None:
                self._draft_dependencies[key] = dependency

        deduped = wf.dedupe_docs(docs, CANONICAL_SECTION_KEYS)
        drafts = {key: wf.materialize(docs[key], catalogs[key]) for key in CANONICAL_SECTION_KEYS}
        await self._judge_claim_stance(
            outline=outline, drafts=drafts, packets=writing_packets, reviews=[],
        )
        claims, _links, verdicts, _summary = self._compute_ledger(
            outline=outline, drafts=drafts, reviews=[],
        )
        pre_rate = wf.support_rate(claims, verdicts)
        max_gap = gap_ratio_for(
            _gap_template(self.context.task),
            overrides=settings.report_gap_ratio_by_template,
            default=settings.report_gap_ratio_default,
        )
        draft_claims = [c for c in claims if c.section_key in set(CANONICAL_SECTION_KEYS)]
        actions = wf.remediate(docs, draft_claims, verdicts, max_gap_ratio=max_gap)
        old_text = {c.claim_key: (c.section_key, c.text) for c in claims}
        drafts = {key: wf.materialize(docs[key], catalogs[key]) for key in CANONICAL_SECTION_KEYS}
        self._rekey_stance_links(old_text, drafts, extract_claims)
        table, demoted = demote_table(self._comparison_table, claims, verdicts)
        if demoted:
            from ..models.method_comparison import comparability

            self._comparison_table = table.model_copy(update={"comparability": comparability(table)})
        claims, _links, verdicts, _summary = self._compute_ledger(
            outline=outline, drafts=drafts, reviews=[],
        )
        decision = wf.decide(
            claims, verdicts,
            max_gap_ratio=max_gap,
            min_support_rate=settings.report_write_first_min_support_rate,
        )
        logger.info(
            "REPORT_WRITE_FIRST task=%s claims=%d support_rate_before=%.2f support_rate_after=%.2f "
            "deduped=%d dropped=%d marked=%d table_demoted=%d level=%s reasons=%s paid_calls=%d",
            task_id, len(claims), pre_rate, wf.support_rate(claims, verdicts), len(deduped),
            sum(1 for a in actions if a.action == "dropped"),
            sum(1 for a in actions if a.action == "marked"),
            demoted, decision.level, ",".join(decision.reasons) or "-", len(self._usage),
        )
        if not decision.publish:
            raise ReaderReportPipelineError(
                "Reader-ready evidence ledger gate is blocked",
                failure=failure_for_validation(list(decision.reasons)),
            )
        self._ledger_decision = decision
        table = self._comparison_table
        names = {row.method_id: row.name for row in (table.rows if table else [])}
        self._quick_read = wf.quick_read(
            docs,
            CANONICAL_SECTION_KEYS,
            scenarios=[
                {
                    "scenario": item.scenario,
                    "choice": "、".join(names.get(m, m) for m in item.method_ids),
                    "why": item.rationale,
                }
                for item in (table.scenarios if table else [])
            ],
        )
        return await self._append_snapshot(
            task_id=task_id,
            outline=outline,
            packets=packets,
            drafts=drafts,
            reviews=[],
            validation_issues=[],
        )

    async def _generate_slot(self, task_id: str) -> ReportSnapshot:
        """Hybrid slot flow (P1-27, 2026-10-12).

        outline -> packets -> method table (cached fill; numbers code-checked)
        -> slot plan (server-owned facts, one owner chapter each, templates)
        -> per chapter ONE JSON verbalization (or none in template mode)
        -> per-sentence code checks (numbers / names / overclaim / coverage)
        -> ONE batched stance call for model-written sentences only
        -> failing sentences fall back to their template; never a rewrite loop.
        """
        from ..models.reader_report import SlotVerbalization
        from ..models.report_v3 import ReportConclusionStatus
        from . import slot_report as sr
        from . import write_first as wf
        from .critical_claim_rewrite import demote_table
        from .evidence_gate import gap_ratio_for
        from .reader_report_prompts import (
            _allowed_anchor_catalog,
            build_section_slots_messages,
            sent_prompt_text,
        )
        from .report_generation_failure import failure_for_validation

        settings = get_settings()
        self._preconditions(task_id)
        mode = self._bound_reader_mode()
        if mode in {"shadow", "v2"}:
            preflight = self._compile_support_preflight()
            if mode == "v2" and preflight.disposition in {"invalid", "waiting_user"}:
                raise ReaderReportPipelineError(
                    f"reader support preflight {preflight.disposition}",
                    failure_code="SUPPORT_PLAN_INVALID",
                )
            self._ensure_v2_packets()
        if self.reader_mode == "v2":
            self.outline_finalizer.allow_multi_object = True
        self._paid_call_cap = settings.report_slot_max_calls
        outline = await self._outline()
        self._apply_v2_support_gate(outline)
        packets = await self._packets(outline)
        try:
            table = await self._method_comparison_table(packets)
        except ReaderReportPipelineError as exc:
            if getattr(exc, "failure_code", None) != "BUDGET_EXHAUSTED":
                raise
            table = None
        table = sr.normalize_table(table)
        self._comparison_table = table
        writing_packets = self._packets_for_writing(packets)
        evidence_text = _evidence_quotes(writing_packets)
        catalogs = {
            key: wf.reference_catalog(_allowed_anchor_catalog(writing_packets[key]))
            for key in CANONICAL_SECTION_KEYS
        }
        plan = sr.build_plan(outline=outline, catalogs=catalogs, packets=writing_packets, table=table)
        # P1/P3: evidence-poor chapters fold into a host chapter and are hidden from the reader
        self._hidden_sections = sr.fold_thin_chapters(plan)
        await self._stage(
            stage_name="slot_build",
            section_key=None,
            inputs=plan.dump(),
            call=lambda: plan.dump(),
            load=lambda data: data,
            dump=lambda data: data,
        )
        backfill: list[dict[str, object]] = []
        if settings.report_slot_benchmark_backfill and table is not None:
            from .benchmark_backfill import fetch_notes

            backfill = await fetch_notes(
                [row.name for row in table.rows],
                urls=settings.report_slot_benchmark_urls,
                timeout_s=settings.report_slot_benchmark_timeout_s,
            )

        docs, traces = sr.template_docs(plan)
        fallbacks: dict[str, str] = {}
        seen_free_text: list[str] = []
        verbalized: dict[str, object] = {}
        repairs: dict[str, dict] = {}
        if settings.report_slot_verbalize == "llm":
            for key in CANONICAL_SECTION_KEYS:
                chapter = plan.chapters[key]
                if (key == "limitations_and_references" or key in plan.hidden
                        or not any(s.refs for s in chapter.verbalizable)):
                    continue  # nothing to verbalize: the chapter stays deterministic
                regenerate = (
                    {"operation": self.operation_key, "feedback": self.feedback or ""}
                    if self.target_section == key
                    else None
                )
                payload = sr.verbalize_payload(plan, key, outline, regenerate=regenerate)
                response = None
                try:
                    response = await self._stage(
                        stage_name="section_verbalize",
                        section_key=key,
                        inputs=sent_prompt_text(build_section_slots_messages(payload)),
                        call=lambda payload=payload: self.stages.verbalize_section(payload),
                        load=SlotVerbalization.model_validate,
                    )
                except Exception as exc:  # noqa: BLE001 - a chapter never fails the report
                    _reraise_account_failure(exc)
                    fallbacks[key] = getattr(exc, "failure_code", None) or type(exc).__name__
                    logger.warning("REPORT_SLOT_VERBALIZE_FAILED task=%s section=%s reason=%s; repairing per slot",
                                   task_id, key, fallbacks[key])
                failures: list[dict] = []
                doc, chapter_traces = sr.apply_verbalization(
                    plan, key, response or SlotVerbalization(), outline,
                    seen_free_text=seen_free_text, failures=failures,
                )
                verbalized[key] = response
                repair = sr.repair_payload(plan, key, outline, failures) if failures else None
                if repair is not None:
                    repairs[key] = repair
                if response is None and not any(t.source == "llm" for t in chapter_traces):
                    logger.warning("REPORT_SLOT_TEMPLATE_FALLBACK task=%s section=%s reason=%s",
                                   task_id, key, fallbacks[key])
                else:
                    fallbacks.pop(key, None)
                docs[key] = doc
                traces = [t for t in traces if t.section_key != key] + chapter_traces
            # one batched, targeted repair call for every failing sentence of every chapter
            retry_by = await self._slot_batch_repair(plan, repairs) if repairs else {}
            if retry_by:
                seen_free_text.clear()
                for key, response in verbalized.items():
                    doc, chapter_traces = sr.apply_verbalization(
                        plan, key, response or SlotVerbalization(), outline,
                        seen_free_text=seen_free_text, retry=retry_by.get(key),
                    )
                    if any(t.source == "llm" for t in chapter_traces):
                        fallbacks.pop(key, None)
                    docs[key] = doc
                    traces = [t for t in traces if t.section_key != key] + chapter_traces
        deduped = sr.dedupe_free_text(docs)
        if settings.report_slot_verbalize == "llm":
            await self._slot_targeted_rewrite(docs, plan, evidence_text, traces)

        def materialize_all():
            return {key: wf.materialize(docs[key], plan.catalogs[key]) for key in CANONICAL_SECTION_KEYS}

        drafts = materialize_all()
        model_written = {(t.section_key, _norm_text(t.text)): t for t in traces if t.source == "llm"}
        self._claim_stance_links = None
        if model_written or settings.report_slot_verbalize == "llm":
            await self._slot_stance(drafts, evidence_text, model_written)
        claims, _links, verdicts, _summary = self._compute_ledger(outline=outline, drafts=drafts, reviews=[])
        swapped = 0
        stance_kept = 0
        placed: set[str] = set()
        # kept "insufficient" sentences still count as ledger gaps: never keep so many that the
        # gap gate blocks the whole report -- past the cap they fall back to their templates
        keep_cap = int(gap_ratio_for(
            _gap_template(self.context.task),
            overrides=settings.report_gap_ratio_by_template,
            default=settings.report_gap_ratio_default,
        ) * len(claims) * 0.5)
        for claim in claims:
            trace = model_written.get((claim.section_key, _norm_text(claim.text)))
            if trace is None or verdicts.get(claim.claim_key) == "supported":
                continue
            if _derived_only(trace.slot_ids):
                continue  # server-computed rule/summary: judged by rule below, not against raw evidence
            if trace.reason == "support":
                # an unsupported explanation sentence is simply dropped (its fact is stated elsewhere)
                if sr.replace_with_templates(docs[claim.section_key], plan, trace.text, [], placed):
                    swapped += 1
                    trace.source, trace.reason = "replaced", f"support_stance:{verdicts.get(claim.claim_key)}"
                continue
            if (verdicts.get(claim.claim_key) == "insufficient" and stance_kept < keep_cap
                    and _close_to_slots(plan, claim.section_key, trace)):
                # validator already proved numbers/entities/hedge match the slot, and the
                # sentence adds little beyond it: "not enough evidence" is the judge's gap, keep it
                stance_kept += 1
                continue
            stub_ids = sr.source_stub_slot_ids(plan, claim.section_key, trace.slot_ids)
            if stub_ids and set(stub_ids) == set(trace.slot_ids):
                # a "there is an English source on this" pointer: if the paraphrase is not
                # backed, drop it rather than publishing an empty stub sentence
                if sr.replace_with_templates(docs[claim.section_key], plan, trace.text, [], placed):
                    swapped += 1
                    trace.source, trace.reason = "replaced", f"stub_drop:{verdicts.get(claim.claim_key)}"
                continue
            if sr.replace_with_templates(docs[claim.section_key], plan, trace.text, trace.slot_ids, placed):
                swapped += 1
                trace.source, trace.reason = "replaced", f"stance:{verdicts.get(claim.claim_key)}"
                for slot in plan.chapters[claim.section_key].slots:
                    if slot.slot_id in trace.slot_ids and slot.refs:
                        traces.append(sr.SentenceTrace(claim.section_key, slot.template, [slot.slot_id], "template", "stance_fallback"))
        if swapped:
            old_text = {c.claim_key: (c.section_key, c.text) for c in claims}
            from .evidence_ledger import extract_claims

            drafts = materialize_all()
            self._rekey_stance_links(old_text, drafts, extract_claims)
        # Collapse repeated hedges ("按 MO…静态推断", "（未经实测）") only AFTER the stance check:
        # a stripped sentence loses the context the judge needs and comes back "neutral".
        collapsed = self._collapse_after_stance(docs, traces, drafts, materialize_all)
        if collapsed:
            drafts = materialize_all()
        if settings.report_final_polish and settings.report_slot_verbalize == "llm":
            if await self._slot_final_polish(docs, traces, drafts, materialize_all):
                drafts = materialize_all()
            # polish rewrites can echo a neighbour clause; run the restatement backstop again
            redup = sr.dedupe_free_text(docs) + sr.trim_inner_restatements(docs)
            if redup:
                drafts = materialize_all()
        from . import final_polish as fp

        # server check: at most one non-concrete sentence per visible chapter
        self._concrete_dropped = fp.enforce_concrete(
            docs, [k for k in CANONICAL_SECTION_KEYS if k not in plan.hidden])
        if sr.drop_empty_source_mentions(docs) or self._concrete_dropped:
            drafts = materialize_all()
        self._rule_links(drafts, traces, evidence_text)
        claims, _links, verdicts, _summary = self._compute_ledger(outline=outline, drafts=drafts, reviews=[])
        table2, demoted = demote_table(self._comparison_table, claims, verdicts)
        if demoted:
            from ..models.method_comparison import comparability

            self._comparison_table = table2.model_copy(update={"comparability": comparability(table2)})
            claims, _links, verdicts, _summary = self._compute_ledger(outline=outline, drafts=drafts, reviews=[])
        max_gap = gap_ratio_for(
            _gap_template(self.context.task),
            overrides=settings.report_gap_ratio_by_template,
            default=settings.report_gap_ratio_default,
        )
        decision = wf.decide(
            claims, verdicts,
            max_gap_ratio=max_gap,
            min_support_rate=settings.report_write_first_min_support_rate,
        )
        sources = [t.source for t in traces]
        logger.info(
            "REPORT_SLOT task=%s claims=%d support_rate=%.2f slots=%d llm_sentences=%d template_sentences=%d "
            "stance_swapped=%d deduped=%d fallback_chapters=%d table_demoted=%d status=%s level=%s reasons=%s paid_calls=%d",
            task_id, len(claims), wf.support_rate(claims, verdicts),
            sum(len(ch.slots) for ch in plan.chapters.values()), sources.count("llm"), sources.count("template"),
            swapped, len(deduped), len(fallbacks), demoted, plan.status, decision.level,
            ",".join(decision.reasons) or "-", len(self._usage),
        )
        if (
            not decision.publish
            and "EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED" in decision.reasons
            and _recovery_retry_active(self.session.get_bind(), task_id)
        ):
            # An approved retry must change something: every remaining model-written
            # sentence the judge did not support falls back to its evidence template
            # (no keep_cap), then the gate is evaluated again. Before this the retry
            # replayed the cached stages and re-blocked in 0.2s (YOLO 07c3788f).
            strict = strict_gap_fallback(claims, verdicts, traces, docs, plan)
            if strict:
                drafts = materialize_all()
                self._rule_links(drafts, traces, evidence_text)
                claims, _links, verdicts, _summary = self._compute_ledger(
                    outline=outline, drafts=drafts, reviews=[]
                )
                decision = wf.decide(
                    claims, verdicts,
                    max_gap_ratio=max_gap,
                    min_support_rate=settings.report_write_first_min_support_rate,
                )
            logger.info(
                "REPORT_SLOT_RECOVERY task=%s strict_swapped=%d level=%s reasons=%s",
                task_id, strict, decision.level, ",".join(decision.reasons) or "-",
            )
        if not decision.publish:
            by_key = {c.claim_key: c for c in claims}
            logger.warning(
                "REPORT_SLOT_BLOCKED task=%s reasons=%s support_rate=%.2f gaps=%s",
                task_id, ",".join(decision.reasons), wf.support_rate(claims, verdicts),
                " | ".join(
                    f"{g.get('section_key')}:{g.get('verdict')}:{getattr(by_key.get(g.get('claim_key')), 'text', '')[:70]}"
                    for g in list(getattr(decision, "gaps", None) or getattr(decision, "details", None) or ())[:25]
                    if isinstance(g, dict)
                ),
            )
            raise ReaderReportPipelineError(
                "Reader-ready evidence ledger gate is blocked",
                failure=failure_for_validation(list(decision.reasons)),
            )
        self._ledger_decision = decision
        self._conclusion_status_override = ReportConclusionStatus(plan.status)
        self._quick_read = sr.quick_read(plan, docs)
        if backfill:
            self._quick_read["external_benchmarks"] = backfill
        self._mechanism = self._mechanism_for_snapshot(task_id)
        self._papers = self._papers_for_snapshot(task_id)
        self._slot_trace = {
            "flow": "slot",
            "verbalize": settings.report_slot_verbalize,
            "conclusion_status": plan.status,
            "status_reasons": plan.status_reasons,
            "llm_sentences": sources.count("llm") + sources.count("polished"),
            "template_sentences": sources.count("template"),
            "polished_templates": sources.count("polished"),
            "template_reasons": dict(Counter(t.reason or "fixed" for t in traces if t.source == "template")),
            "fallback_chapters": fallbacks,
            "stance_swapped": swapped,
            "stance_kept_insufficient": stance_kept,
            "deduped": len(deduped),
            "boilerplate_collapsed": len(collapsed),
            "final_polish": getattr(self, "_polish_stats", None),
            "targeted_rewrite": getattr(self, "_targeted_stats", None),
            "concrete_dropped": len(getattr(self, "_concrete_dropped", None) or []),
            "hidden_sections": list(plan.hidden),
            "sentences": [
                {"section": t.section_key, "slots": t.slot_ids, "source": t.source, "reason": t.reason,
                 **({"text": t.text[:160]} if t.source != "llm" else {})}
                for t in traces
            ][:200],
        }
        return await self._append_snapshot(
            task_id=task_id,
            outline=outline,
            packets=packets,
            drafts=drafts,
            reviews=[],
            validation_issues=[],
        )

    async def _slot_stance(self, drafts, evidence_text, model_written) -> None:
        """ONE batched stance call: model-written sentences + non-numeric table claims only."""
        if get_settings().report_claim_stance_judge != "llm":
            return
        try:
            from ..models.reader_report import ClaimStanceResponse
            from .claim_stance import apply_stance_judgments, model_payload, stance_pairs
            from .evidence_ledger import extract_claims
            from .method_comparison_ledger import table_claims
            from .reader_report_prompts import build_claim_stance_messages, sent_prompt_text

            claims, links = extract_claims(drafts)
            t_claims, t_links = table_claims(getattr(self, "_comparison_table", None))
            keep = {
                c.claim_key for c in claims if (c.section_key, _norm_text(c.text)) in model_written
            } | {
                c.claim_key for c in t_claims if c.kind != "table_cell" or c.criticality != "critical"
            }
            claims = [c for c in [*claims, *t_claims] if c.claim_key in keep]
            links = [link for link in [*links, *t_links] if link.claim_key in keep]
            pairs = stance_pairs(claims, links, evidence_text, per_claim=True,
                                 max_pairs=get_settings().report_claim_stance_max_pairs)
            if not pairs:
                return
            payload = model_payload(pairs)
            response = await self._stage(
                stage_name="claim_stance_check",
                section_key=None,
                inputs=sent_prompt_text(build_claim_stance_messages(payload)),
                call=lambda: self.stages.judge_claim_stance(payload),
                load=ClaimStanceResponse.model_validate,
            )
            identity = self.stages.identity("claim_stance_check")
            judge = f"llm:{identity.model_profile_id}:{identity.prompt_version}"
            self._claim_stance_links = {
                (link.claim_key, link.evidence_id, link.support_claim_id): link
                for link in apply_stance_judgments(links, pairs, response, judge=judge)
                if link.judge == judge
            }
            if os.environ.get("MO_DEBUG_STANCE"):
                labels = {j.pair_index: j.label for j in getattr(response, "judgments", [])}
                for pair in pairs:
                    if labels.get(pair["pair_index"]) != "supports":
                        logger.warning(
                            "STANCE_NOT_SUPPORTED task=%s label=%s claim=%s || evidence=%s",
                            self.context.task.task_id, labels.get(pair["pair_index"]),
                            str(pair.get("claim"))[:160], str(pair.get("evidence"))[:400].replace("\n", " / "),
                        )
        except Exception as exc:  # noqa: BLE001 - unjudged model sentences fall back to templates
            _reraise_account_failure(exc)
            logger.warning("SLOT_STANCE_SKIPPED task=%s", self.context.task.task_id, exc_info=True)

    def _rule_links(self, drafts, traces, evidence_text) -> None:
        """Deterministic support for server-owned sentences.

        * template sentences restate a support row verbatim -> supports (judge rule:slot-template)
        * numeric table cells whose numbers are attributed in their evidence -> supports
        """
        from .evidence_ledger import extract_claims
        from .method_comparison_fill import numbers_attributed
        from .method_comparison_ledger import table_claims
        from ..models.method_comparison import cell_claim_key

        templates: dict[str, list[str]] = {}
        for trace in traces:
            # model wording of a server-computed decision/summary slot already passed check_sentence
            # (numbers + names); its truth is the server rule, so it is rule-supported like the template
            if trace.source == "template" or (trace.source == "llm" and _derived_only(trace.slot_ids)):
                templates.setdefault(trace.section_key, []).append(_norm_text(trace.text))
        judged = dict(getattr(self, "_claim_stance_links", None) or {})
        claims, links = extract_claims(drafts)
        by_claim: dict[str, list] = {}
        for link in links:
            by_claim.setdefault(link.claim_key, []).append(link)
        for claim in claims:
            text = _norm_text(claim.text)
            if not any(text == t or (len(text) >= 8 and text in t) for t in templates.get(claim.section_key, [])):
                continue
            for link in by_claim.get(claim.claim_key, []):
                judged[(link.claim_key, link.evidence_id, link.support_claim_id)] = replace(
                    link, stance="supports", confidence=1.0, judge="rule:slot-template"
                )
        table = getattr(self, "_comparison_table", None)
        if table is not None:
            ok_keys = {
                cell_claim_key(row, cell)
                for row in table.rows for cell in row.cells
                if cell.status == "filled" and cell.evidence_ids
                and numbers_in_value(cell.value)
                and numbers_attributed(cell.value, row, cell.evidence_ids, evidence_text, cell=cell)
            }
            _claims, t_links = table_claims(table)
            for link in t_links:
                if link.claim_key in ok_keys:
                    judged[(link.claim_key, link.evidence_id, link.support_claim_id)] = replace(
                        link, stance="supports", confidence=1.0, judge="rule:table-numbers"
                    )
        self._claim_stance_links = judged

    async def _slot_batch_repair(self, plan, repairs):
        """All failing slot sentences of all chapters, with the server's error per sentence, in one call."""
        from .reader_report_prompts import build_slot_repair_batch_messages, sent_prompt_text
        from ..models.reader_report import SlotRepairBatch

        first = next(iter(repairs.values()))
        payload = {
            "conclusion_status": first.get("conclusion_status"),
            "core_terms": first.get("core_terms"),
            "chapters": [
                {k: v for k, v in rep.items() if k in {"section_key", "title", "chapter_purpose", "body_slots", "repair"}}
                for rep in repairs.values()
            ],
        }
        try:
            batch = await self._stage(
                stage_name="section_verbalize_repair_batch",
                section_key=None,
                inputs=sent_prompt_text(build_slot_repair_batch_messages(payload)),
                call=lambda: self.stages.repair_slots_batch(payload),
                load=SlotRepairBatch.model_validate,
            )
        except Exception as exc:  # noqa: BLE001 - failing sentences keep their templates
            _reraise_account_failure(exc)
            logger.warning("REPORT_SLOT_REPAIR_FAILED task=%s reason=%s", self.context.task.task_id,
                           getattr(exc, "failure_code", None) or type(exc).__name__)
            return {}
        out = {key: batch.for_section(key) for key in repairs if batch.for_section(key) is not None}
        return out

    async def _slot_final_polish(self, docs, traces, drafts, materialize_all):
        """Bounded copy-edit pass (STORM polish / OpenScholar feedback, server fact-checked)."""
        from . import final_polish as fp
        from .reader_report_prompts import build_final_polish_messages, sent_prompt_text

        hidden = set(getattr(self, "_hidden_sections", None) or ())
        targets = fp.polish_targets(docs, [k for k in CANONICAL_SECTION_KEYS if k not in hidden], {}, set())
        if not targets:
            return []
        template_texts = {t.text for t in traces if t.source == "template"}
        payload = fp.polish_payload(targets, {}, "zh", template_texts)
        try:
            response = await self._stage(
                stage_name="final_polish",
                section_key=None,
                inputs=sent_prompt_text(build_final_polish_messages(payload)),
                call=lambda: self.stages.polish_report(payload),
                load=fp.FinalPolishResponse.model_validate,
            )
        except Exception as exc:  # noqa: BLE001 - polish is optional; the unpolished report stands
            _reraise_account_failure(exc)
            logger.warning("REPORT_FINAL_POLISH_SKIPPED task=%s", self.context.task.task_id, exc_info=True)
            return []
        before_docs = drafts
        changed, rejected = fp.apply_polish(targets, response, docs)
        self._polish_stats = {"candidates": len(targets), "accepted": len(changed), "rejected": rejected}
        logger.info(
            "REPORT_FINAL_POLISH task=%s candidates=%d accepted=%d rejected=%d",
            self.context.task.task_id, len(targets), len(changed), rejected,
        )
        if not changed:
            return []
        norm = lambda text: " ".join(str(text).split())  # noqa: E731
        lookup = {(key, norm(old)): new for key, old, new in changed}
        for trace in traces:
            new = lookup.get((trace.section_key, norm(trace.text)))
            if new is not None:
                trace.text = new
                if trace.source == "template":
                    trace.source = "polished"  # model-written now, same strict number/entity check
        self._remap_stance_after_edits(before_docs, changed, materialize_all)
        return changed

    async def _slot_targeted_rewrite(self, docs, plan, evidence_text, traces):
        """P2 (OpenScholar-style): weakest vague sentences per chapter -> targeted retrieval over the
        task's evidence pool -> one batched call: concrete replacement (cited) or delete."""
        from . import report_targeted as rt
        from .slot_report import SentenceTrace
        from .reader_report_prompts import build_targeted_rewrite_messages, sent_prompt_text
        from ..models.reader_report import NarrativeSentenceField

        keys = [k for k in CANONICAL_SECTION_KEYS if k not in plan.hidden and k != "limitations_and_references"]
        items = rt.vague_sentences(docs, keys, skip_fields={NarrativeSentenceField.TITLE})
        pool = rt.evidence_pool(plan.catalogs, evidence_text)
        if not items or not pool:
            self._targeted_stats = {"items": len(items), "pool": len(pool)}
            return
        titles = {k: plan.chapters[k].title for k in keys}
        payload, picks = rt.build_payload(items, pool, titles)
        try:
            response = await self._stage(
                stage_name="targeted_rewrite",
                section_key=None,
                inputs=sent_prompt_text(build_targeted_rewrite_messages(payload)),
                call=lambda: self.stages.targeted_rewrite(payload),
                load=rt.TargetedRewriteResponse.model_validate,
            )
        except Exception:  # noqa: BLE001 - optional pass; the report stands without it
            logger.warning("REPORT_TARGETED_REWRITE_SKIPPED task=%s", self.context.task.task_id, exc_info=True)
            self._targeted_stats = {"items": len(items), "pool": len(pool), "skipped": True}
            return
        stats = rt.apply(items, picks, pool, response, docs, plan.catalogs)
        # a replacement is model wording: trace it as "llm" so the stance judge checks it against
        # the excerpt it cites (an untraced sentence would count as an unsupported ledger gap)
        for key, old, new in stats.pop("_replaced", []):
            trace = next((t for t in traces if t.section_key == key and _norm_text(old) in _norm_text(t.text)), None)
            slot_ids = list(trace.slot_ids) if trace is not None else []
            traces.append(SentenceTrace(key, new, slot_ids, "llm", "targeted_rewrite"))
        self._targeted_stats = {**stats, "pool": len(pool)}
        logger.info("REPORT_TARGETED_REWRITE task=%s %s", self.context.task.task_id, self._targeted_stats)

    def _remap_stance_after_edits(self, drafts, edits, materialize_all):
        from .evidence_ledger import extract_claims

        before, _ = extract_claims(drafts)
        norm = lambda text: " ".join(str(text).split())  # noqa: E731
        remap = {(key, norm(old)): new for key, old, new in edits}
        old_text = {}
        for claim in before:
            text = claim.text
            for (key, old), new in remap.items():
                if key == claim.section_key and old and old in norm(text):
                    text = norm(text).replace(old, norm(new))
                    break
            old_text[claim.claim_key] = (claim.section_key, text)
        self._rekey_stance_links(old_text, materialize_all(), extract_claims)

    def _collapse_after_stance(self, docs, traces, drafts, materialize_all):
        from . import slot_report as sr
        from .evidence_ledger import extract_claims

        before, _ = extract_claims(drafts)
        collapsed = sr.collapse_doc_boilerplate(docs, traces)
        if not collapsed:
            return collapsed
        norm = lambda text: " ".join(str(text).split())  # noqa: E731
        remap = {(key, norm(old)): new for key, old, new in collapsed}
        old_text = {}
        for claim in before:
            text = claim.text
            for (key, old), new in remap.items():
                if key == claim.section_key and old and old in norm(text):
                    text = norm(text).replace(old, norm(new))
                    break
            old_text[claim.claim_key] = (claim.section_key, text)
        self._rekey_stance_links(old_text, materialize_all(), extract_claims)
        return collapsed

    def _rekey_stance_links(self, old_text, drafts, extract_claims) -> None:
        """Remediation renumbers sentence ids; carry judged links to unchanged sentences."""
        judged = getattr(self, "_claim_stance_links", None)
        if not judged:
            return
        new_claims, _ = extract_claims(drafts)
        by_text = {(c.section_key, " ".join(c.text.split())): c.claim_key for c in new_claims}
        rekeyed = {}
        for (claim_key, evidence_id, support_id), link in judged.items():
            section, text = old_text.get(claim_key, (None, None))
            new_key = by_text.get((section, " ".join((text or "").split()))) if section else None
            new_key = new_key or claim_key
            rekeyed[(new_key, evidence_id, support_id)] = replace(link, claim_key=new_key)
        self._claim_stance_links = rekeyed

    def _record_usage(self, stage_name, section_key, sink) -> None:
        from .write_first import estimate_cost_cny

        prompt = sum(int(item.get("prompt_tokens", 0)) for item in sink)
        completion = sum(int(item.get("completion_tokens", 0)) for item in sink)
        entry = {
            "stage": stage_name,
            "section": section_key or "",
            "provider_responses": len(sink),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cost_cny_estimate": round(estimate_cost_cny(prompt, completion), 4),
        }
        self._usage.append(entry)
        logger.info(
            "REPORT_CALL_USAGE task=%s stage=%s section=%s responses=%d prompt=%d completion=%d cost_cny=%.4f",
            self.context.task.task_id, stage_name, section_key or "-", len(sink), prompt, completion,
            entry["cost_cny_estimate"],
        )

    def usage_summary(self) -> dict[str, object]:
        from .write_first import estimate_cost_cny

        prompt = sum(int(e["prompt_tokens"]) for e in self._usage)
        completion = sum(int(e["completion_tokens"]) for e in self._usage)
        return {
            "paid_calls": len(self._usage),
            "call_cap": self._paid_call_cap,
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cost_cny_estimate": round(estimate_cost_cny(prompt, completion), 4),
            "by_stage": self._usage[-40:],
        }

    async def _generate_for_operation(self, task_id: str) -> ReportSnapshot:
        if get_settings().report_flow == "slot":
            return await self._generate_slot(task_id)
        if get_settings().report_flow == "write_first" and self.target_section is None:
            return await self._generate_write_first(task_id)
        self._preconditions(task_id)
        mode = self._bound_reader_mode()
        if mode in {"shadow", "v2"}:
            preflight = self._compile_support_preflight()
            if mode == "v2" and preflight.disposition in {"invalid", "waiting_user"}:
                raise ReaderReportPipelineError(
                    f"reader support preflight {preflight.disposition}",
                    failure_code="SUPPORT_PLAN_INVALID",
                )
            self._ensure_v2_packets()
        if self.reader_mode == "v2":
            self.outline_finalizer.allow_multi_object = True
        outline = await self._outline()
        self._apply_v2_support_gate(outline)
        packets = await self._packets(outline)
        self._comparison_table = await self._method_comparison_table(packets)
        if self.reader_mode == "shadow":
            self.support_diff_count = self._support_diff_count(packets)
        writing_packets = self._packets_with_table_support(self._packets_for_writing(packets))
        drafts = await self._write_sections(
            outline=outline,
            packets=writing_packets,
            revisions=(
                {self.target_section: self._generation_directive}
                if self.target_section is not None
                else None
            ),
        )
        drafts = await self._repair_model_sentences(
            drafts, writing_packets, outline=outline, stage_name="section_support_regeneration"
        )

        pre_grounding_draft_fingerprint = narrative_report_fingerprint(
            [drafts[key] for key in CANONICAL_SECTION_KEYS]
        )
        grounding = await self._review_grounding(drafts, writing_packets)
        semantic_location_validator = getattr(
            self.validator,
            "semantic_revision_locations",
            None,
        )
        semantic_locations = (
            semantic_location_validator(
                drafts=list(drafts.values()),
                artifacts=self.artifacts,
                evidence_items=self.context.evidence_items,
            )
            if callable(semantic_location_validator)
            else {}
        )
        grounding_targets = list(
            dict.fromkeys(
                [issue.section_key for issue in grounding.issues]
                + [
                    assessment.section_key
                    for assessment in grounding.binding_assessments
                    if assessment.status == "unsupported"
                    and assessment.section_key is not None
                ]
                + list(semantic_locations)
            )
        )
        if grounding_targets:
            grounding_location_keys = _grounding_revision_location_keys(
                grounding,
                drafts,
                grounding_targets,
            )
            for key, locations in semantic_locations.items():
                grounding_location_keys.setdefault(key, set()).update(locations)
            drafts, skipped = await self._regenerate_with_ledger_fallback(
                outline=outline,
                packets=writing_packets,
                stage_name="section_grounding_regeneration",
                revisions=_grounding_revision_directives(
                    grounding,
                    grounding_targets,
                    semantic_locations=semantic_locations,
                    packets=writing_packets,
                ),
                only=grounding_targets,
                existing=drafts,
                authorized_revision_locations=(
                    grounding_location_keys
                ),
            )
            self._reject_model_sentences(drafts, writing_packets)

        pedagogy = await self._review_pedagogy(drafts)
        pedagogy_issues = self.validator.validate_pedagogy(
            pedagogy, list(drafts.values())
        )
        pedagogy_targets = list(
            dict.fromkeys(
                issue.regeneration_target
                for issue in pedagogy_issues
                if issue.regeneration_target is not None
            )
        )
        if pedagogy_targets:
            pedagogy_location_keys = _pedagogy_revision_location_keys(
                pedagogy,
                drafts,
                pedagogy_targets,
            )
            pedagogy_targets = [
                target
                for target in pedagogy_targets
                if pedagogy_location_keys.get(target)
            ]
        if pedagogy_targets:
            drafts, _ = await self._regenerate_with_ledger_fallback(
                outline=outline,
                packets=writing_packets,
                stage_name="section_pedagogy_regeneration",
                revisions=_pedagogy_revision_directives(
                    pedagogy,
                    pedagogy_targets,
                ),
                only=pedagogy_targets,
                existing=drafts,
                authorized_revision_locations=pedagogy_location_keys,
            )
            self._reject_model_sentences(drafts, writing_packets)

        self._recheck_resolved_support()
        from .reader_report_prompts import build_editor_messages, sent_prompt_text

        section_output_fingerprints = {
            key: self._draft_dependencies[key] for key in CANONICAL_SECTION_KEYS
        }
        editor_drafts_in = [drafts[key] for key in CANONICAL_SECTION_KEYS]

        def call_editor():
            method = self.stages.edit
            parameters = inspect.signature(method).parameters
            supports_kwargs = any(
                parameter.kind is inspect.Parameter.VAR_KEYWORD
                for parameter in parameters.values()
            )
            if supports_kwargs or "section_output_fingerprints" in parameters:
                return method(
                    outline,
                    editor_drafts_in,
                    section_output_fingerprints=section_output_fingerprints,
                )
            return method(outline, editor_drafts_in)

        edit_result = await self._stage(
            stage_name="constrained_editor",
            section_key=None,
            inputs=sent_prompt_text(
                build_editor_messages(
                    outline,
                    editor_drafts_in,
                    section_output_fingerprints=section_output_fingerprints,
                )
            ),
            legacy_inputs={
                "outline": outline.model_dump(mode="json"),
                "drafts": [
                    drafts[key].model_dump(mode="json")
                    for key in CANONICAL_SECTION_KEYS
                ],
                "section_output_fingerprints": section_output_fingerprints,
                "generation_directive": self._generation_directive,
            },
            call=call_editor,
            load=GlobalEditResult.model_validate,
        )
        edited = {
            draft.section_key: draft
            for draft in edit_result.edited_section_drafts
        }
        if set(edited) != set(CANONICAL_SECTION_KEYS):
            raise ReaderReportPipelineError(
                "Reader-ready editor omitted a required section"
            )
        editor_drafts = {
            key: edited[key].model_copy(deep=True)
            for key in CANONICAL_SECTION_KEYS
        }
        edited = await self._repair_model_sentences(
            edited, writing_packets, outline=outline, stage_name="section_post_edit_support_regeneration"
        )

        post_grounding = await self._review_grounding(
            edited,
            writing_packets,
            review_stage="post_edit",
            allowed_resolution_fingerprints=[
                canonical_grounding_issue_fingerprint(
                    issue,
                    draft_fingerprint=pre_grounding_draft_fingerprint,
                )
                for issue in grounding.issues
                if issue.severity.value == "critical"
            ],
        )
        post_grounding_targets = list(
            dict.fromkeys(
                [
                    issue.section_key
                    for issue in post_grounding.issues
                ]
                + [
                    assessment.section_key
                    for assessment in post_grounding.binding_assessments
                    if assessment.status == "unsupported"
                    and assessment.section_key is not None
                ]
            )
        )
        final_grounding = post_grounding
        if (
            post_grounding.status == "needs_revision"
            and post_grounding_targets
        ):
            edited, skipped = await self._regenerate_with_ledger_fallback(
                outline=outline,
                packets=writing_packets,
                stage_name="section_post_edit_grounding_regeneration",
                revisions=_grounding_revision_directives(
                    post_grounding,
                    post_grounding_targets,
                    packets=writing_packets,
                ),
                only=post_grounding_targets,
                existing=edited,
                authorized_revision_locations=(
                    _grounding_revision_location_keys(
                        post_grounding,
                        edited,
                        post_grounding_targets,
                    )
                ),
            )
            self._reject_model_sentences(edited, writing_packets)
            reviewed_targets = [key for key in post_grounding_targets if key not in skipped]
            if reviewed_targets:
                final_grounding = await self._review_grounding(
                    edited,
                    writing_packets,
                    review_stage="post_edit",
                    allowed_resolution_fingerprints=[
                        canonical_grounding_issue_fingerprint(
                            issue,
                            draft_fingerprint=(
                                pre_grounding_draft_fingerprint
                            ),
                        )
                        for issue in grounding.issues
                        if issue.severity.value == "critical"
                    ],
                    stage_name="grounding_review_final",
                    only=reviewed_targets,
                    previous_review=post_grounding,
                )
        reviews: list[GroundingReview | PedagogyReview] = [
            grounding,
            pedagogy,
            post_grounding,
        ]
        if final_grounding is not post_grounding:
            reviews.append(final_grounding)
        async def validate_final(stage_name):
            validation_inputs = {
                "validation_contract": ("scoped-support-v2-20261005-r5" if stage_name == "deterministic_validation_final_sentences"
                    else "scoped-support-v2-20261005-r4" if stage_name == "deterministic_validation_final_precise"
                    else "scoped-support-v2-20261005-r3" if stage_name == "deterministic_validation_final_feedback"
                    else "scoped-support-v2-20261004-r2"),
                "support_packets": {
                    key: value.model_dump(mode="json") for key, value in self.v2_packets.items()
                } if self.reader_mode == "v2" else None,
                "outline": outline.model_dump(mode="json"),
                "packets": {
                    key: packets[key].model_dump(mode="json")
                    for key in CANONICAL_SECTION_KEYS
                },
                "drafts": {
                    key: drafts[key].model_dump(mode="json")
                    for key in CANONICAL_SECTION_KEYS
                },
                "edited": {
                    key: edited[key].model_dump(mode="json")
                    for key in CANONICAL_SECTION_KEYS
                },
                "editor_drafts": {
                    key: editor_drafts[key].model_dump(mode="json")
                    for key in CANONICAL_SECTION_KEYS
                },
                "reviews": [review.model_dump(mode="json") for review in reviews],
                "pre_grounding_draft_fingerprint": (
                    pre_grounding_draft_fingerprint
                ),
                "generation_directive": self._generation_directive,
            }
            issues = await self._stage(
                stage_name=stage_name,
                section_key=None,
                inputs=validation_inputs,
                call=lambda: self.validator.validate(
                    outline=outline,
                    packets=packets,
                    drafts=list(drafts.values()),
                    reviews=reviews,
                    edited_drafts=[edited[key] for key in CANONICAL_SECTION_KEYS],
                    editor_drafts=[
                        editor_drafts[key] for key in CANONICAL_SECTION_KEYS
                    ],
                    artifacts=self.artifacts,
                    evidence_items=self.context.evidence_items,
                    output_language=OutputLanguage(
                        self.context.task.output_language.value
                    ),
                    pre_grounding_draft_fingerprint=(
                        pre_grounding_draft_fingerprint
                    ),
                    support_entries=tuple(
                        entry
                        for packet in self.v2_packets.values()
                        for entry in packet.selected_support_entries  # type: ignore[attr-defined]
                    )
                    if self.reader_mode == "v2"
                    else (),
                    support_packets=self.v2_packets if self.reader_mode == "v2" else None,
                ),
                load=lambda value: list(value.get("issues", [])),
                dump=lambda value: {
                    "issues": [
                        issue.model_dump(mode="json")
                        if isinstance(issue, BaseModel)
                        else dict(issue)
                        for issue in value
                    ]
                },
            )
            return [
                ValidationIssue.model_validate(issue) for issue in issues
            ]

        validation_issues = await validate_final("deterministic_validation")
        from .report_final_gate import current_publish_blockers

        if self.reader_mode == "v2" and current_publish_blockers(validation_issues):
            edited, repaired_review = await self._repair_final_validation(
                outline=outline, drafts=edited, packets=writing_packets,
                review=final_grounding, issues=validation_issues,
                allowed_resolution_fingerprints=[
                    canonical_grounding_issue_fingerprint(issue,
                        draft_fingerprint=pre_grounding_draft_fingerprint)
                    for issue in grounding.issues if issue.severity.value == "critical"
                ],
            )
            if repaired_review is not final_grounding:
                final_grounding = repaired_review
                reviews.append(repaired_review)
                validation_issues = await validate_final("deterministic_validation_final_repair")
        if self.reader_mode == "v2" and current_publish_blockers(validation_issues):
            edited, feedback_review = await self._repair_final_feedback(
                outline=outline, drafts=edited, packets=writing_packets,
                review=final_grounding, issues=validation_issues,
                allowed_resolution_fingerprints=[
                    canonical_grounding_issue_fingerprint(issue, draft_fingerprint=pre_grounding_draft_fingerprint)
                    for issue in grounding.issues if issue.severity.value == "critical"],
            )
            if feedback_review is not final_grounding:
                final_grounding = feedback_review
                reviews.append(feedback_review)
                validation_issues = await validate_final("deterministic_validation_final_feedback")
        if self.reader_mode == "v2" and current_publish_blockers(validation_issues):
            edited, precise_review = await self._repair_final_feedback(
                outline=outline, drafts=edited, packets=writing_packets,
                review=final_grounding, issues=validation_issues, precise=True,
                allowed_resolution_fingerprints=[
                    canonical_grounding_issue_fingerprint(issue, draft_fingerprint=pre_grounding_draft_fingerprint)
                    for issue in grounding.issues if issue.severity.value == "critical"],
            )
            if precise_review is not final_grounding:
                final_grounding = precise_review
                reviews.append(precise_review)
                validation_issues = await validate_final("deterministic_validation_final_precise")
        # Bounded text patches can address newly exposed precise review failures.
        # Cache keys include the current drafts; approvals and both budgets still apply.
        for _ in range(3):
            if self.reader_mode != "v2" or not current_publish_blockers(validation_issues):
                break
            edited, sentence_review = await self._repair_final_sentences(
                drafts=edited, packets=writing_packets, review=final_grounding, issues=validation_issues,
                allowed_resolution_fingerprints=[
                    canonical_grounding_issue_fingerprint(issue,draft_fingerprint=pre_grounding_draft_fingerprint)
                    for issue in grounding.issues if issue.severity.value == "critical"])
            if sentence_review is not final_grounding:
                final_grounding = sentence_review
                reviews.append(sentence_review)
                validation_issues = await validate_final("deterministic_validation_final_sentences")
            else:
                break
        table = self._comparison_table
        if table is not None and table.scenarios:
            scenario_ids = {
                evidence_id
                for scenario in table.scenarios
                for evidence_id in scenario.evidence_ids
            }
            cited = {
                evidence_id
                for anchor in edited["decision_path"].claim_anchors
                for evidence_id in anchor.evidence_ids
            }
            if scenario_ids and not scenario_ids & cited:
                self._method_table_issues.append("METHOD_TABLE_SCENARIO_UNUSED")
        if self._method_table_issues:
            validation_issues = [
                *validation_issues,
                *[
                    ValidationIssue(code=code, message=code, blocking=False)
                    for code in self._method_table_issues
                ],
            ]
        from .report_dedupe import dedupe_drafts

        edited, _deduped = dedupe_drafts(edited, CANONICAL_SECTION_KEYS)
        await self._judge_claim_stance(
            outline=outline, drafts=edited, packets=packets, reviews=reviews,
        )
        self._ledger_decision = None
        if get_settings().report_evidence_gate_mode == "enforce":
            from .evidence_gate import decide_publication, gap_ratio_for
            from .report_generation_failure import failure_for_validation

            blockers = current_publish_blockers(validation_issues)
            claims, _links, verdicts, _summary = self._compute_ledger(
                outline=outline, drafts=edited, reviews=reviews,
            )
            decision = decide_publication(
                [issue.code for issue in blockers],
                claims,
                verdicts,
                allow_gaps=get_settings().report_gap_publication_enabled,
                max_gap_ratio=gap_ratio_for(
                    _gap_template(self.context.task),
                    overrides=get_settings().report_gap_ratio_by_template,
                    default=get_settings().report_gap_ratio_default,
                ),
            )
            logger.info(
                "REPORT_EVIDENCE_GATE task=%s publish=%s level=%s reasons=%s adjudicated=%s gaps=%d",
                task_id,
                decision.publish,
                decision.level,
                ",".join(decision.reasons) or "-",
                ",".join(decision.adjudicated_codes) or "-",
                len(decision.gaps),
            )
            if (
                not decision.publish
                and "EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED" in decision.reasons
                and get_settings().report_critical_claim_rewrite == "on"
            ):
                self._ledger_outline = outline
                edited, rewritten = await self._rewrite_critical_claims(
                    claims=claims, links=_links, verdicts=verdicts, drafts=edited,
                    packets=packets, reviews=reviews,
                )
                if rewritten:
                    claims, _links, verdicts, _summary = self._compute_ledger(
                        outline=outline, drafts=edited, reviews=reviews,
                    )
                    decision = decide_publication(
                        [issue.code for issue in blockers],
                        claims,
                        verdicts,
                        allow_gaps=get_settings().report_gap_publication_enabled,
                        max_gap_ratio=gap_ratio_for(
                            _gap_template(self.context.task),
                            overrides=get_settings().report_gap_ratio_by_template,
                            default=get_settings().report_gap_ratio_default,
                        ),
                    )
                    logger.warning(
                        "CRITICAL_CLAIM_REWRITE task=%s rewritten=%d publish=%s level=%s",
                        task_id, len(rewritten), decision.publish, decision.level,
                    )
            if not decision.publish:
                logger.warning(
                    "REPORT_EVIDENCE_GATE_BLOCKED task=%s unsupported_critical=%s",
                    task_id,
                    [
                        (claim.section_key, claim.kind, str(verdicts.get(claim.claim_key)), claim.text[:60])
                        for claim in claims
                        if claim.criticality == "critical"
                        and str(verdicts.get(claim.claim_key)).lower().split(".")[-1] != "supported"
                    ][:20],
                )
                raise ReaderReportPipelineError(
                    "Reader-ready evidence ledger gate is blocked",
                    failure=failure_for_validation(
                        [*decision.reasons, *[issue.code for issue in blockers]]
                    ),
                )
            validation_issues = [
                issue.model_copy(update={"blocking": False})
                if issue.blocking and issue.code in decision.adjudicated_codes
                else issue
                for issue in validation_issues
            ]
            self._ledger_decision = decision
        if current_publish_blockers(validation_issues):
            from .report_generation_failure import failure_for_validation

            raise ReaderReportPipelineError(
                "Reader-ready deterministic validation is blocked",
                failure=failure_for_validation([issue.code for issue in validation_issues if issue.blocking]),
            )
        return await self._append_snapshot(
            task_id=task_id,
            outline=outline,
            packets=packets,
            drafts=edited,
            reviews=reviews,
            validation_issues=validation_issues,
        )


def splice_untouched_sections(new: ReportSnapshot, base: ReportSnapshot, target: str) -> ReportSnapshot:
    """A one-section regenerate must not touch any other chapter: the pipeline re-runs every
    chapter through shared stages (dedupe, polish, title), so the untouched chapters are copied
    back byte-for-byte from the base snapshot -- text, title, claims, citations, visibility."""
    old_by_key = {section.key: section for section in base.sections}
    if not old_by_key or any(section.key not in old_by_key for section in new.sections):
        return new
    markdown = new.markdown
    sections = []
    for section in new.sections:
        old = old_by_key[section.key]
        if section.key == target:
            sections.append(section)
            continue
        if old.hidden == section.hidden and not section.hidden and section.markdown:
            if section.markdown != old.markdown and markdown.count(section.markdown) != 1:
                return new  # ambiguous: keep the full regeneration rather than corrupt the article
            markdown = markdown.replace(section.markdown, old.markdown, 1)
        elif old.hidden != section.hidden:
            return new  # visibility changed: renumbering would not be byte-identical, keep as is
        sections.append(old)
    if target != "conclusion":
        # title / quick-read header comes from the conclusion chapter: keep it with that chapter
        first_new = next((x.markdown for x in new.sections if not x.hidden and x.markdown), None)
        first_old = next((x.markdown for x in base.sections if not x.hidden and x.markdown), None)
        if first_new and first_old and first_old in base.markdown:
            head_new = new.markdown.split(first_new, 1)[0]
            head_old = base.markdown.split(first_old, 1)[0]
            if head_new and markdown.startswith(head_new):
                link = f"/report/{target})"
                new_nav = next((line for line in head_new.split("\n") if link in line), None)
                head_old = "\n".join(new_nav if (new_nav and link in line) else line
                                      for line in head_old.split("\n"))
                markdown = head_old + markdown[len(head_new):]
    return new.model_copy(update={"sections": sections, "markdown": markdown})
