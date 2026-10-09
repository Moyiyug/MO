"""Desensitized replay of the 2026-09-26 three-repo report failures.

Each case calls a shipped validator, support resolver, packet builder, or
comparison node. Active failures stay strict xfails until their owner slice
removes the mark. Fixed identity bugs stay green and fail if the old parse
strategy is injected.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlmodel import Session

from mo_api.models.enums import ClaimLabel, EvidenceStrength, NodeStatus, SourceType
from mo_api.models.evidence import EvidenceItem
from mo_api.models.reader_report import (
    NarrativeClaimAnchor,
    NarrativeParagraph,
    NarrativeSentence,
    NarrativeSentenceField,
    NarrativeSentenceKind,
    NarrativeSectionDraft,
    NarrativeSentenceLocation,
    NarrativeSupportRelationship,
    SectionEvidenceItem,
    SectionEvidencePacket,
)
from mo_api.models.repo import RepoCard
from mo_api.models.report_support import (
    ChapterRequirement,
    ChapterSupportPlan,
    EvidenceRef,
    ResearchContract,
    SupportCatalog,
    SupportEntry,
    SupportOrigin,
)
from mo_api.models.report_v3 import ArtifactReference, ReportConclusionStatus
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.evidence_service import EvidenceService
from mo_api.services.reader_report_evidence import SectionEvidencePacketBuilder
from mo_api.services.reader_report_llm import (
    ReaderReportOutlinePlanner,
    ReaderReportStageError,
)
from mo_api.services.reader_report_prompts import ReaderReportPromptLoader
from mo_api.services.reader_report_validation import ReaderReportValidator
from mo_api.services.report_chapter_support import (
    build_section_packet,
    compile_chapter_support,
)
from mo_api.services.report_context import source_fingerprint
from mo_api.services.report_reader_mode import reader_contract_mode
from mo_api.services.report_support_policy import (
    bindings_from_production_draft,
    resolve_support,
    validate_bindings,
)
from mo_api.storage.repositories import (
    ReportGenerationOperationRepository,
    RepoCardRepository,
)
from mo_api.storage.tables import ReportGenerationOperationTable, TaskTable
from mo_api.tests.unit.test_reader_report_llm import AsyncFakeGateway
from mo_api.tests.unit.test_reader_report_validation import (
    ReaderReportValidator as _SameValidator,
    _replace_conclusion_paragraph,
    _sync_section_sentences,
    _valid_inputs,
)
from mo_api.tests.unit.test_report_support_v2 import _binding_case
from mo_api.workflows.execute_context import (
    ExecuteContext,
    clear_context,
    register_context,
)
from mo_api.workflows.nodes.comparison_builder import comparison_builder

FIXTURE_ROOT = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "reader_report_live_regressions"
)
NODE_PREFIX = (
    "apps/api/mo_api/tests/integration/test_reader_report_failure_replay.py::"
)


def _load(name: str):
    path = FIXTURE_ROOT / name
    if path.suffix == ".txt":
        return path.read_text(encoding="utf-8")
    return json.loads(path.read_text(encoding="utf-8"))


def _manifest() -> dict:
    return _load("manifest.json")


def _sha256(name: str) -> str:
    # Text fixtures use canonical LF hashes; Git may check them out as CRLF.
    content = (FIXTURE_ROOT / name).read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(content).hexdigest()
    return f"sha256:{digest}"


def _contract(
    *,
    task_id: str,
    goal: str,
    approved: tuple[str, ...] = (),
) -> ResearchContract:
    fingerprint = source_fingerprint(
        {"task_id": task_id, "goal": goal, "approved": list(approved)}
    )
    return ResearchContract(
        task_id=task_id,
        plan_id="plan-replay",
        plan_version=1,
        goal=goal,
        template="method_selection",
        output_language="en",
        approved_objects=approved,
        confirmed_constraints=(),
        unknowns=(),
        fingerprint=fingerprint,
    )


def _origin(pointer: str, text: str) -> SupportOrigin:
    return SupportOrigin(
        artifact=ArtifactReference(
            artifact_type=ArtifactType.METHOD_ASSESSMENT,
            artifact_id="artifact-replay",
            version=1,
        ),
        pointer=pointer,
        value_hash=source_fingerprint({"text": text}),
    )


def _entry(
    *,
    support_id: str,
    claim_id: str | None,
    text: str,
    evidence_id: str,
    kind: str = "claim",
    use: str = "assertion",
    label: ClaimLabel | None = ClaimLabel.FACT,
) -> SupportEntry:
    return SupportEntry(
        support_id=support_id,
        kind=kind,  # type: ignore[arg-type]
        origin=_origin(f"/replay/{support_id}", text),
        claim_id=claim_id,
        label=label,
        text=text,
        evidence_refs=(
            EvidenceRef(
                evidence_id=evidence_id,
                content_hash=source_fingerprint({"evidence": evidence_id}),
            ),
        ),
        depends_on=(),
        allowed_uses=(use,),  # type: ignore[arg-type]
        requires_user_review=False,
    )


def _catalog(contract: ResearchContract, entries: tuple[SupportEntry, ...]) -> SupportCatalog:
    return SupportCatalog(
        task_id=contract.task_id,
        contract_fingerprint=contract.fingerprint,
        entries=entries,
        relations=(),
        fingerprint=source_fingerprint(
            {"entries": [item.support_id for item in entries]}
        ),
    )


def _chapter(
    contract: ResearchContract,
    section_key: str,
    support_ids: tuple[str, ...],
    required_use: str,
) -> ChapterSupportPlan:
    return ChapterSupportPlan(
        section_key=section_key,  # type: ignore[arg-type]
        owner_artifact_type=ArtifactType.METHOD_ASSESSMENT,
        requirements=(
            ChapterRequirement(
                requirement_id=f"{section_key}.replay",
                purpose="replay",
                required_use=required_use,  # type: ignore[arg-type]
                support_ids=support_ids,
                gap_ids=(),
                status="bounded",
            ),
        ),
        support_ids=support_ids,
        conclusion_ceiling=ReportConclusionStatus.INSUFFICIENT,
        dependency_fingerprint=source_fingerprint({"section": section_key}),
    )


def _evidence(task_id: str, evidence_id: str, text: str, uri: str) -> EvidenceItem:
    return EvidenceItem(
        id=evidence_id,
        task_id=task_id,
        source_type=SourceType.REPO_FILE,
        source_uri=uri,
        locator="README.md",
        quote_or_summary=text,
        strength=EvidenceStrength.MEDIUM,
        created_at=datetime.now(timezone.utc),
    )


def _identity_draft(spec: dict):
    text = spec["text"]
    location = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=0,
    )
    draft = NarrativeSectionDraft(
        section_key="method_comparison",
        title="Method comparison",
        lead="The compared routes stay on one axis.",
        paragraphs=[NarrativeParagraph(anchor="p1", text=text)],
        sentence_annotations=[
            NarrativeSentence(
                location=location,
                text=text,
                kind=NarrativeSentenceKind.CLAIM,
            )
        ],
        claim_anchors=[
            NarrativeClaimAnchor(
                paragraph_anchor="p1",
                sentence_index=0,
                location=location,
                claim_id=spec["unique_alias"],
                evidence_ids=[spec["evidence_id"]],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            )
        ],
    )
    entry = _entry(
        support_id=spec["support_id"],
        claim_id=spec["unique_alias"],
        text=text,
        evidence_id=spec["evidence_id"],
    )
    contract = _contract(
        task_id=spec["task_id"],
        goal="Compare public training routes on one axis.",
    )
    catalog = _catalog(contract, (entry,))
    packet = build_section_packet(
        contract,
        catalog,
        _chapter(contract, "method_comparison", (entry.support_id,), "assertion"),
        [],
    )
    return draft, packet, catalog


def _assert_unique_alias_resolves() -> None:
    spec = _load("v2_identity.json")
    draft, packet, catalog = _identity_draft(spec)
    resolved = resolve_support(catalog, spec["support_id"], spec["use"])
    assert resolved.support_id == spec["support_id"]
    projected = bindings_from_production_draft(draft, packet)
    assert projected is not None
    assert projected.bindings[0].support_ids == (spec["support_id"],)


def _numeric_views():
    spec = _load("numeric_context.json")
    task_id = spec["task_id"]
    accuracy = _evidence(
        task_id,
        "ev-accuracy",
        spec["accuracy_text"],
        "https://github.com/keras-team/keras",
    )
    documentation = _evidence(
        task_id,
        "ev-docs",
        spec["documentation_text"],
        "https://github.com/facebookresearch/detectron2",
    )
    observations, _forbidden = SectionEvidencePacketBuilder._numeric_observations(
        [accuracy, documentation]
    )
    return spec, [accuracy, documentation], observations


def _observation_packet(evidence: EvidenceItem, observation) -> SectionEvidencePacket:
    projected = SectionEvidenceItem(
        evidence_id=evidence.id,
        reader_ref="1",
        source_type=evidence.source_type,
        source_uri=evidence.source_uri,
        locator=evidence.locator,
        quote_or_summary=evidence.quote_or_summary,
    )
    return SectionEvidencePacket(
        task_id=evidence.task_id,
        section_key="method_comparison",
        research_question="Which library fits one accuracy axis?",
        scope=["public sample"],
        evidence=[projected],
        allowed_numeric_observations=[observation],
        fingerprint=source_fingerprint({"evidence": evidence.id}),
    )


def _unapproved(text: str, evidence: EvidenceItem, observation) -> bool:
    packet = _observation_packet(evidence, observation)
    return ReaderReportValidator()._contains_unapproved_number(
        text,
        packet=packet,
        evidence_by_id={evidence.id: evidence},
        task_id=evidence.task_id,
    )


def _conclusion_issues(text: str, source: str):
    inputs = _valid_inputs()
    evidence = next(item for item in inputs["evidence_items"] if item.id == "e1")
    evidence.quote_or_summary = f"{evidence.quote_or_summary} {source}"
    from mo_api.tests.unit.test_reader_report_validation import _rebuild_packets

    _rebuild_packets(inputs)
    inputs["output_language"] = "zh"
    inputs["outline"].language = "zh"
    _replace_conclusion_paragraph(inputs, text)
    return ReaderReportValidator().validate(**inputs)


def _semantic_conclusion_block(issues) -> bool:
    return any(
        issue.code == "NARRATIVE_CLAIM_ANCHOR_INVALID"
        and issue.section_key == "conclusion"
        and issue.regeneration_target == "conclusion"
        for issue in issues
    )


def test_legal_support_id_and_unique_alias_resolve() -> None:
    _assert_unique_alias_resolves()


def test_fixed_identity_regression_fails_when_old_parse_is_forced(monkeypatch) -> None:
    def old_support_id_for_claim(packet, claim_id: str) -> str | None:
        for entry in getattr(packet, "selected_support_entries", ()) or ():
            if entry.support_id == claim_id:
                return entry.support_id
        return None

    monkeypatch.setattr(
        "mo_api.services.report_support_policy._support_id_for_claim",
        old_support_id_for_claim,
    )
    with pytest.raises(AssertionError):
        _assert_unique_alias_resolves()


def test_same_number_on_different_metrics_are_not_interchangeable() -> None:
    spec, evidence, observations = _numeric_views()
    by_evidence = {item.evidence_ids[0]: item for item in observations}
    accuracy = by_evidence["ev-accuracy"]
    documentation = by_evidence["ev-docs"]
    assert accuracy.value == documentation.value
    assert accuracy.unit == documentation.unit
    assert accuracy.context.metric != documentation.context.metric
    assert not _unapproved(spec["accuracy_sentence"], evidence[0], accuracy)
    assert _unapproved(spec["documentation_sentence"], evidence[0], accuracy)
    assert _unapproved(spec["percent_sentence"], evidence[0], accuracy)


def test_v2_packet_keeps_shared_numeric_observations() -> None:
    spec, evidence, observations = _numeric_views()
    entries = (
        _entry(
            support_id="sup-accuracy",
            claim_id="alias-accuracy",
            text=spec["accuracy_text"],
            evidence_id="ev-accuracy",
        ),
        _entry(
            support_id="sup-docs",
            claim_id="alias-docs",
            text=spec["documentation_text"],
            evidence_id="ev-docs",
        ),
    )
    contract = _contract(
        task_id=spec["task_id"],
        goal="Compare accuracy and documentation as separate metrics.",
        approved=(
            "https://github.com/keras-team/keras",
            "https://github.com/facebookresearch/detectron2",
        ),
    )
    catalog = _catalog(contract, entries)
    packet = build_section_packet(
        contract,
        catalog,
        _chapter(
            contract,
            "method_comparison",
            tuple(item.support_id for item in entries),
            "assertion",
        ),
        evidence,
    )
    projected = {
        (item.value, item.unit, tuple(item.evidence_ids))
        for item in packet.allowed_numeric_observations
    }
    expected = {
        (item.value, item.unit, tuple(item.evidence_ids)) for item in observations
    }
    assert projected == expected


def test_supported_chinese_paraphrase_passes_real_validator() -> None:
    spec = _load("chapter_coverage.json")
    issues = _conclusion_issues(spec["supported_paraphrase"], spec["source"])
    assert not _semantic_conclusion_block(issues)


def test_exaggerated_chinese_claim_is_rejected() -> None:
    spec = _load("chapter_coverage.json")
    issues = _conclusion_issues(spec["exaggerated_claim"], spec["source"])
    assert _semantic_conclusion_block(issues)


def test_chinese_subject_swap_is_rejected() -> None:
    spec = _load("chapter_coverage.json")
    issues = _conclusion_issues(
        "Nimbus 在公开样本上使用顺序层。",
        spec["source"],
    )
    assert _semantic_conclusion_block(issues)


def test_chinese_number_on_the_wrong_axis_is_rejected() -> None:
    spec = _load("chapter_coverage.json")
    issues = _conclusion_issues(
        "训练路线的耗时是 99 ms。",
        spec["source"],
    )
    assert _semantic_conclusion_block(issues)


def test_chinese_negation_reversal_is_rejected() -> None:
    spec = _load("chapter_coverage.json")
    issues = _conclusion_issues(
        "训练路线在公开样本上并不使用顺序层。",
        spec["source"],
    )
    assert _semantic_conclusion_block(issues)


def test_chinese_subject_swap_without_judgment_or_unsupported_stays_review() -> None:
    from mo_api.models.reader_report import GroundingReview
    from mo_api.services.reader_report_validation import narrative_sentence_hash
    from mo_api.tests.unit.test_reader_report_validation import (
        _rebuild_packets,
        _replace_conclusion_paragraph,
        _valid_inputs,
    )

    spec = _load("chapter_coverage.json")
    sentence = "推理路线在公开样本上使用顺序层。"
    sentence_hash = narrative_sentence_hash(sentence)

    def _issues_after(mutate) -> list:
        inputs = _valid_inputs()
        evidence = next(item for item in inputs["evidence_items"] if item.id == "e1")
        evidence.quote_or_summary = f"{evidence.quote_or_summary} {spec['source']}"
        _rebuild_packets(inputs)
        inputs["output_language"] = "zh"
        inputs["outline"].language = "zh"
        _replace_conclusion_paragraph(inputs, sentence)
        review = next(item for item in inputs["reviews"] if isinstance(item, GroundingReview))
        mutate(review)
        return ReaderReportValidator().validate(**inputs)

    missing = _issues_after(
        lambda review: setattr(
            review,
            "binding_assessments",
            [item for item in review.binding_assessments if item.sentence_hash != sentence_hash],
        )
    )
    unsupported = _issues_after(
        lambda review: setattr(
            review,
            "binding_assessments",
            [
                item.model_copy(update={"status": "unsupported"}) if item.sentence_hash == sentence_hash else item
                for item in review.binding_assessments
            ],
        )
    )
    assert _semantic_conclusion_block(missing)
    assert _semantic_conclusion_block(unsupported)


def test_chinese_paraphrase_without_grounding_judgment_stays_review() -> None:
    from mo_api.models.reader_report import GroundingReview
    from mo_api.services.reader_report_validation import narrative_sentence_hash
    from mo_api.tests.unit.test_reader_report_validation import (
        _rebuild_packets,
        _replace_conclusion_paragraph,
        _valid_inputs,
    )

    spec = _load("chapter_coverage.json")
    sentence = spec["supported_paraphrase"]
    sentence_hash = narrative_sentence_hash(sentence)

    def _issues_after(mutate) -> list:
        inputs = _valid_inputs()
        evidence = next(item for item in inputs["evidence_items"] if item.id == "e1")
        evidence.quote_or_summary = f"{evidence.quote_or_summary} {spec['source']}"
        _rebuild_packets(inputs)
        inputs["output_language"] = "zh"
        inputs["outline"].language = "zh"
        _replace_conclusion_paragraph(inputs, sentence)
        review = next(
            item for item in inputs["reviews"] if isinstance(item, GroundingReview)
        )
        mutate(review)
        return ReaderReportValidator().validate(**inputs)

    missing = _issues_after(
        lambda review: setattr(
            review,
            "binding_assessments",
            [
                item
                for item in review.binding_assessments
                if item.sentence_hash != sentence_hash
            ],
        )
    )
    unsupported = _issues_after(
        lambda review: setattr(
            review,
            "binding_assessments",
            [
                (
                    item.model_copy(update={"status": "unsupported"})
                    if item.sentence_hash == sentence_hash
                    else item
                )
                for item in review.binding_assessments
            ],
        )
    )
    mismatched = _issues_after(
        lambda review: setattr(review, "draft_fingerprint", "sha256:" + "d" * 64)
    )
    assert _semantic_conclusion_block(missing)
    assert _semantic_conclusion_block(unsupported)
    assert _semantic_conclusion_block(mismatched)


def test_real_validator_checks_the_revised_production_sentence() -> None:
    from mo_api.models.enums import ClaimLabel
    from mo_api.models.reader_report import (
        NarrativeClaimAnchor,
        NarrativeParagraph,
        NarrativeSectionDraft,
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSentenceLocation,
        NarrativeSupportRelationship,
    )
    from mo_api.services.reader_report_validation import (
        narrative_section_fingerprint,
        narrative_sentence_hash,
    )
    from mo_api.services.report_sentence_revision import apply_v2_production_revision

    spec = _load("chapter_coverage.json")
    _draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    entry = catalog.entries[0].model_copy(update={
        "kind": "claim", "allowed_uses": ("assertion",),
        "label": ClaimLabel.FACT, "text": spec["source"],
    })
    catalog = catalog.model_copy(update={"entries": (entry,)})
    packet = packet.model_copy(update={
        "selected_support_entries": (entry,),
        "evidence": (_evidence("t1", "e1", spec["source"], "https://example.test/source"),),
    })
    title_location = NarrativeSentenceLocation(field=NarrativeSentenceField.TITLE)
    lead_location = NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD)
    location = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=0,
    )
    previous = NarrativeSectionDraft(
        section_key="experiment_plan",
        title="实验计划",
        lead="计划导语。",
        paragraphs=[NarrativeParagraph(anchor="p1", text="原句保持到修订前。")],
        sentence_annotations=[
            NarrativeSentence(
                location=title_location,
                text="实验计划",
                kind=NarrativeSentenceKind.TEACHING,
            ),
            NarrativeSentence(
                location=lead_location,
                text="计划导语。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
            NarrativeSentence(
                location=location,
                text="原句保持到修订前。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
        ],
        claim_anchors=[
            NarrativeClaimAnchor(
                location=lead_location,
                claim_id="not-in-packet",
                label=ClaimLabel.PENDING,
                relationship=NarrativeSupportRelationship.SUPPORT,
            ),
            NarrativeClaimAnchor(
                location=location,
                claim_id="support-1",
                evidence_ids=["e1"],
                label=ClaimLabel.FACT,
                relationship=NarrativeSupportRelationship.SUPPORT,
            ),
        ],
    )

    def _revise(text: str) -> str:
        candidate = previous.model_copy(
            update={
                "paragraphs": [NarrativeParagraph(anchor="p1", text=text)],
                "sentence_annotations": [
                    NarrativeSentence(
                        location=location,
                        text=text,
                        kind=NarrativeSentenceKind.CLAIM,
                    )
                ],
            }
        )
        revised = apply_v2_production_revision(
            previous,
            candidate,
            packet,
            catalog,
            {location.model_dump_json()},
        )
        paragraph_sentence = next(
            item.text
            for item in revised.sentence_annotations
            if item.location == location
        )
        anchor = next(item for item in revised.claim_anchors if item.location == location)
        assert paragraph_sentence == text
        assert paragraph_sentence != "原句保持到修订前。"
        assert anchor.sentence_content_hash == narrative_sentence_hash(paragraph_sentence)
        assert anchor.section_draft_fingerprint == narrative_section_fingerprint(revised)
        return paragraph_sentence

    paraphrase = _revise(spec["supported_paraphrase"])
    exaggerated = _revise(spec["exaggerated_claim"])
    assert not _semantic_conclusion_block(
        _conclusion_issues(paraphrase, spec["source"])
    )
    assert _semantic_conclusion_block(
        _conclusion_issues(exaggerated, spec["source"])
    )


def test_corrected_candidate_is_not_blocked_by_obsolete_draft() -> None:
    from mo_api.services.report_final_gate import (
        current_publish_blockers,
        historical_audit_issues,
    )

    spec = _load("stale_draft.json")
    inputs = _valid_inputs()
    obsolete = next(item for item in inputs["drafts"] if item.section_key == "conclusion")
    obsolete.paragraphs[0].text = spec["obsolete_wording"]
    _sync_section_sentences(obsolete)
    issues = ReaderReportValidator().validate(**inputs)
    historical = historical_audit_issues(issues)
    assert historical
    assert not any(issue.blocking for issue in historical)
    assert current_publish_blockers(issues) == []


def test_still_wrong_revision_is_rejected_by_real_validator() -> None:
    spec = _load("stale_draft.json")
    inputs = _valid_inputs()
    for stage in ("drafts", "edited_drafts"):
        section = next(item for item in inputs[stage] if item.section_key == "conclusion")
        section.paragraphs[0].text = spec["still_wrong_wording"]
        _sync_section_sentences(section)
    from mo_api.tests.unit.test_reader_report_validation import (
        _refresh_post_edit_grounding,
    )

    _refresh_post_edit_grounding(inputs)
    issues = ReaderReportValidator().validate(**inputs)
    assert any(issue.blocking for issue in issues)
    assert _semantic_conclusion_block(issues) or any(
        issue.code
        in {
            "NUMERIC_SOURCE_CONTEXT_MISSING",
            "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME",
            "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED",
        }
        for issue in issues
    )


def test_missing_binding_is_rejected() -> None:
    spec = _load("section_revision.json")
    draft, packet, catalog = _binding_case(spec["text"], spec["kind"])
    cleared = draft.model_copy(
        update={
            "bindings": (
                draft.bindings[0].model_copy(update={"support_ids": ()}),
            )
        }
    )
    codes = {item.code for item in validate_bindings(cleared, packet, catalog)}
    assert "ASSERTION_KIND_MISMATCH" in codes


def test_proposal_text_is_not_a_finished_win() -> None:
    spec = _load("section_revision.json")
    draft, packet, catalog = _binding_case(spec["text"], spec["kind"])
    codes = {item.code for item in validate_bindings(draft, packet, catalog)}
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" not in codes


@pytest.mark.asyncio
async def test_duplicate_json_keys_are_a_hard_format_error() -> None:
    raw = _load("duplicate_keys.txt")
    gateway = AsyncFakeGateway(lambda *_args: raw)
    with pytest.raises(ReaderReportStageError, match="duplicate"):
        await ReaderReportOutlinePlanner(
            gateway=gateway,
            prompt_loader=ReaderReportPromptLoader(),
        ).plan({}, [])
    assert len(gateway.calls) == 1


async def _one_of_three_comparison(engine) -> tuple[dict, list[object]]:
    spec = _load("three_repo_replay.json")
    task_id = spec["task_id"]
    bus_events: list[object] = []

    class _Bus:
        async def publish(self, event):
            bus_events.append(event)
            return event

    with Session(engine) as session:
        session.add(
            TaskTable(
                id=task_id,
                goal=spec["goal"],
                repo_urls=list(spec["approved_repo_urls"]),
                paper_urls=[],
                output_language="zh",
                template="method_selection",
                permissions={},
                status="EXECUTING",
                created_at=datetime.now(timezone.utc),
            )
        )
        session.commit()
        RepoCardRepository(session).create(
            RepoCard(
                id="card-keras",
                task_id=task_id,
                repo_url=spec["succeeded_repo_urls"][0],
                repo_name="keras",
                summary="One succeeded public training library.",
                primary_language="Python",
            )
        )
        register_context(
            task_id,
            ExecuteContext(
                task_id=task_id,
                event_bus=_Bus(),
                evidence_service=EvidenceService(session),
                repo_adapter=object(),  # type: ignore[arg-type]
                paper_adapter=object(),  # type: ignore[arg-type]
                web_adapter=object(),  # type: ignore[arg-type]
                model_gateway=object(),  # type: ignore[arg-type]
                vector_store_factory=lambda _task: object(),  # type: ignore[arg-type]
                sandbox_runner=object(),  # type: ignore[arg-type]
            ),
        )
        try:
            result = await comparison_builder({"task_id": task_id})
        finally:
            clear_context(task_id)
    return result, bus_events


def _assert_partial_set_does_not_skip(result: dict, bus_events: list[object]) -> None:
    skipped = [
        event
        for event in bus_events
        if getattr(event, "status", None) is NodeStatus.SKIPPED
        and (
            "fewer than 2" in " ".join(getattr(event, "logs", None) or [])
            or "仓库不足" in (getattr(event, "input_summary", None) or "")
        )
    ]
    assert skipped == []
    assert result.get("comparison") is not None or result.get("needs_replan") is True


@pytest.mark.asyncio
async def test_approved_three_repo_target_with_one_success_does_not_skip(engine) -> None:
    result, bus_events = await _one_of_three_comparison(engine)
    _assert_partial_set_does_not_skip(result, bus_events)


@pytest.mark.asyncio
async def test_partial_repo_guard_fails_when_coverage_is_forced_to_skip(
    monkeypatch, engine
) -> None:
    monkeypatch.setattr(
        "mo_api.workflows.nodes.comparison_builder.comparison_coverage",
        lambda *_args, **_kwargs: "skip",
    )
    result, bus_events = await _one_of_three_comparison(engine)
    with pytest.raises(AssertionError):
        _assert_partial_set_does_not_skip(result, bus_events)


def test_research_question_remains_distinct_from_execution_limit() -> None:
    spec = _load("chapter_coverage.json")
    contract = _contract(
        task_id="replay-question",
        goal=spec["research_question"],
        approved=tuple(spec["approved_repos"]),
    )
    entry = _entry(
        support_id="sup-question",
        claim_id="alias-question",
        text=spec["research_question"],
        evidence_id="ev-question",
    )
    preflight = compile_chapter_support(contract, _catalog(contract, (entry,)))
    assert contract.goal == spec["research_question"]
    assert spec["execution_limit_only"] not in contract.goal
    assert "RESEARCH_SCOPE_UNRESOLVED" not in preflight.issue_codes


def test_execution_limit_does_not_satisfy_problem_framing() -> None:
    spec = _load("chapter_coverage.json")
    text = spec["execution_limit_only"]
    contract = _contract(
        task_id="replay-problem-framing",
        goal=spec["research_question"],
        approved=tuple(spec["approved_repos"]),
    )
    entry = _entry(
        support_id="sup-budget",
        claim_id=None,
        text=text,
        evidence_id="ev-budget",
        kind="constraint",
        use="scope",
        label=None,
    )
    preflight = compile_chapter_support(contract, _catalog(contract, (entry,)))
    problem = next(
        chapter
        for chapter in preflight.chapters
        if chapter.section_key == "problem_framing"
    )
    assert "RESEARCH_QUESTION_UNSATISFIED" in preflight.issue_codes or any(
        requirement.requirement_id == "problem_framing.question"
        and requirement.status != "supported"
        for requirement in problem.requirements
    )


def test_partial_repo_set_does_not_satisfy_method_comparison() -> None:
    spec = _load("chapter_coverage.json")
    contract = _contract(
        task_id="replay-method-coverage",
        goal=spec["research_question"],
        approved=tuple(spec["approved_repos"]),
    )
    entry = _entry(
        support_id="sup-one-repo",
        claim_id="alias-one-repo",
        text="Keras route accuracy was 85% on dataset alpha.",
        evidence_id="ev-one-repo",
    )
    preflight = compile_chapter_support(contract, _catalog(contract, (entry,)))
    assert "APPROVED_OBJECT_COVERAGE_GAP" in preflight.issue_codes


def test_missing_run_log_is_an_explicit_preflight_gap() -> None:
    spec = _load("chapter_coverage.json")
    contract = _contract(
        task_id="replay-run-log-gap",
        goal=spec["research_question"],
        approved=tuple(spec["approved_repos"]),
    )
    entry = _entry(
        support_id="sup-static",
        claim_id="alias-static",
        text=spec["source"],
        evidence_id="ev-static",
        kind="source_observation",
        use="source_attribution",
        label=ClaimLabel.FACT,
    )
    preflight = compile_chapter_support(contract, _catalog(contract, (entry,)))
    gaps = next(
        chapter
        for chapter in preflight.chapters
        if chapter.section_key == "gaps_and_contradictions"
    )
    assert any(requirement.status == "gap" for requirement in gaps.requirements)


def test_reader_mode_code_default_and_env_override(monkeypatch) -> None:
    from mo_api.config import Settings, get_settings

    spec = _load("chapter_coverage.json")["reader_mode"]
    monkeypatch.delenv("REPORT_READER_CONTRACT_MODE", raising=False)
    assert Settings(_env_file=None).report_reader_contract_mode == spec["code_default"]
    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", spec["env_override"])
    get_settings.cache_clear()
    try:
        assert reader_contract_mode() == spec["env_override"]
    finally:
        get_settings.cache_clear()


def test_bound_operation_mode_survives_environment_change(engine, monkeypatch) -> None:
    from mo_api.config import get_settings

    spec = _load("chapter_coverage.json")["reader_mode"]
    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", spec["later_environment"])
    get_settings.cache_clear()
    try:
        with Session(engine) as session:
            session.add(
                ReportGenerationOperationTable(
                    operation_key="replay:reader",
                    task_id="replay-mode",
                    owner_id="reader-pipeline",
                    status="running",
                    started_at=datetime.now(timezone.utc),
                    reader_contract_version=spec["bound_operation"],
                )
            )
            session.commit()
            stored = ReportGenerationOperationRepository(session).bind_reader_contract_mode(
                task_id="replay-mode",
                operation_key="replay:reader",
                owner_id="reader-pipeline",
                mode=reader_contract_mode(),
            )
        assert reader_contract_mode() == spec["later_environment"]
        assert stored == spec["bound_operation"]
    finally:
        get_settings.cache_clear()


def test_unbound_historical_operation_is_not_upgraded_to_the_current_mode(
    engine, monkeypatch
) -> None:
    """An old row with no stored mode stays on the legacy compatibility read."""
    from mo_api.config import get_settings

    monkeypatch.setenv("REPORT_READER_CONTRACT_MODE", "v2")
    get_settings.cache_clear()
    try:
        with Session(engine) as session:
            session.add(
                ReportGenerationOperationTable(
                    operation_key="replay:historical",
                    task_id="replay-historical",
                    owner_id="reader-pipeline",
                    status="needs_review",
                    started_at=datetime.now(timezone.utc),
                    error_summary="duplicate json key",
                    reader_contract_version=None,
                )
            )
            session.commit()
            stored = ReportGenerationOperationRepository(session).bind_reader_contract_mode(
                task_id="replay-historical",
                operation_key="replay:historical",
                owner_id="reader-pipeline",
                mode=reader_contract_mode(),
            )
            session.expire_all()
            row = session.get(ReportGenerationOperationTable, "replay:historical")
        assert reader_contract_mode() == "v2"
        assert stored == "legacy"
        assert row is not None
        assert row.reader_contract_version in {None, "legacy"}
        assert row.reader_contract_version != "v2"
        assert row.status == "needs_review"
        assert row.error_summary == "duplicate json key"
    finally:
        get_settings.cache_clear()


def test_manifest_binds_cases_to_issue_hash_and_node() -> None:
    manifest = _manifest()
    assert manifest["schema_version"] == 1
    assert manifest["source_task"] == "desensitized-from-b56d6c99"
    assert manifest["code_version"] == "07b85420261fa218739c28b96587800cb8744bc8"
    cases = manifest["cases"]
    assert cases
    functions = {
        name
        for name, value in inspect.getmembers(inspect.getmodule(test_manifest_binds_cases_to_issue_hash_and_node))
        if name.startswith("test_") and inspect.isfunction(value)
    }
    seen: set[str] = set()
    for case in cases:
        node_name = case["pytest_node_id"].split("::", 1)[1]
        assert case["pytest_node_id"] == NODE_PREFIX + node_name
        assert node_name in functions
        assert node_name not in seen
        seen.add(node_name)
        assert case["issue_id"]
        assert case["fixture_sha256"] == _sha256(case["fixture"])
        assert case["expected"] in {"pass", "fail"}
        assert case["status"] in {"active_failure", "fixed_regression", "hypothesis"}
        assert case["reader_modes"]
    chapter_rows = _load("chapter_coverage.json")["chapters"]
    assert [row["section_key"] for row in chapter_rows] == [
        "conclusion",
        "problem_framing",
        "research_landscape",
        "method_comparison",
        "gaps_and_contradictions",
        "experiment_plan",
        "decision_path",
        "limitations_and_references",
    ]
    case_ids = {case["case_id"] for case in cases}
    for row in chapter_rows:
        assert row["positive_case_id"] in case_ids
        assert row["negative_case_id"] in case_ids
    assert _SameValidator is ReaderReportValidator
