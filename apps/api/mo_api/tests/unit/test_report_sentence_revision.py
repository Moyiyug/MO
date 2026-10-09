"""Atomic text-and-binding revision."""

from __future__ import annotations

import pytest

from mo_api.models.report_revision import SectionRevision, UnitReplacement
from mo_api.services.report_sentence_revision import (
    SectionRevisionRejected,
    apply_section_revision,
    apply_v2_production_revision,
    section_fingerprint,
    units_from_draft,
)
from mo_api.tests.unit.test_report_support_v2 import _binding_case


def _revision(
    draft,
    text: str,
    support_ids: tuple[str, ...] | None = None,
    *,
    fingerprint: str | None = None,
    unit_id: str = "p1",
):
    units = units_from_draft(draft)
    target = next(unit for unit in units if unit.unit_id == unit_id)
    return SectionRevision(
        section_key=draft.section_key,
        base_fingerprint=fingerprint or section_fingerprint(units),
        replacements=(
            UnitReplacement(
                unit_id=target.unit_id,
                text=text,
                support_ids=support_ids if support_ids is not None else target.support_ids,
            ),
        ),
    )


def test_revision_changes_one_paragraph_and_keeps_the_other() -> None:
    draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    extra = draft.paragraphs[0].model_copy(update={"anchor": "p2", "text": "另一段保持原句。"})
    draft = draft.model_copy(update={"paragraphs": (draft.paragraphs[0], extra)})
    revised = apply_section_revision(
        draft,
        _revision(draft, "下一步比较仍然只是计划。"),
        packet,
        catalog,
    )
    assert revised.paragraphs[0].text == "下一步比较仍然只是计划。"
    assert revised.paragraphs[1].text == "另一段保持原句。"


def test_finished_result_is_rejected_and_the_draft_stays() -> None:
    draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    with pytest.raises(SectionRevisionRejected) as caught:
        apply_section_revision(
            draft,
            _revision(draft, "实验已达到 90%。", unit_id="lead"),
            packet,
            catalog,
        )
    assert caught.value.code == "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED"
    assert draft.paragraphs[0].text == "下一步比较仍是计划。"


def test_stale_fingerprint_and_unknown_unit_are_rejected() -> None:
    draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    with pytest.raises(SectionRevisionRejected) as stale:
        apply_section_revision(
            draft,
            _revision(draft, "下一步比较仍然只是计划。", fingerprint="sha256:" + "ab" * 32),
            packet,
            catalog,
        )
    assert stale.value.code == "STALE_BASE_FINGERPRINT"
    foreign = _revision(draft, "下一步比较仍然只是计划。")
    foreign = foreign.model_copy(
        update={
            "replacements": (
                foreign.replacements[0].model_copy(update={"unit_id": "missing"}),
            )
        }
    )
    with pytest.raises(SectionRevisionRejected) as missing:
        apply_section_revision(draft, foreign, packet, catalog)
    assert missing.value.code == "UNIT_NOT_AUTHORIZED"


def test_second_sentence_binding_changes_and_the_first_stays() -> None:
    from mo_api.models.reader_report import NarrativeSentenceField, NarrativeSentenceLocation
    from mo_api.models.report_support import SentenceBindingV2

    draft, packet, catalog = _binding_case("第一句保持不变。第二句会被改写。", "proposal")
    first = SentenceBindingV2(
        location=NarrativeSentenceLocation(
            field=NarrativeSentenceField.PARAGRAPH,
            paragraph_anchor="p1",
            sentence_index=0,
        ),
        sentence_hash="sha256:" + "1" * 64,
        kind="proposal",
        support_ids=("support-1",),
    )
    second = first.model_copy(
        update={
            "location": NarrativeSentenceLocation(
                field=NarrativeSentenceField.PARAGRAPH,
                paragraph_anchor="p1",
                sentence_index=1,
            ),
            "sentence_hash": "sha256:" + "2" * 64,
        }
    )
    draft = draft.model_copy(update={"lead": "计划导语。", "bindings": (first, second)})
    prior_first = first
    prior_second = second
    revision = SectionRevision(
        section_key=draft.section_key,
        base_fingerprint=section_fingerprint(units_from_draft(draft)),
        replacements=(
            UnitReplacement(
                unit_id="paragraph:p1:1",
                text="第二句已经改写。",
                support_ids=("support-1",),
            ),
        ),
    )
    revised = apply_section_revision(draft, revision, packet, catalog)
    updated = next(
        item
        for item in revised.bindings
        if item.location.paragraph_anchor == "p1" and item.location.sentence_index == 1
    )
    untouched = next(
        item
        for item in revised.bindings
        if item.location.paragraph_anchor == "p1" and item.location.sentence_index == 0
    )
    assert updated.support_ids == ("support-1",)
    assert updated.sentence_hash != prior_second.sentence_hash
    assert untouched == prior_first
    assert revised.paragraphs[0].text.split("。")[0] == "第一句保持不变"


async def test_v2_production_revision_changes_only_the_authorized_sentence(monkeypatch) -> None:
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
    from mo_api.services import report_sentence_revision as revision_service
    from mo_api.services.reader_report_pipeline import (
        ReaderReadyReportPipeline,
        ReaderReportPipelineError,
    )
    from mo_api.services.reader_report_validation import (
        narrative_section_fingerprint,
        narrative_sentence_hash,
    )

    draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    blocked = _revision(draft, "下一步比较仍然只是计划。").model_copy(
        update={"authorized_unit_ids": ("lead",), "prior_texts": (draft.lead,)}
    )
    with pytest.raises(SectionRevisionRejected) as unauthorized:
        apply_section_revision(draft, blocked, packet, catalog)
    assert unauthorized.value.code == "UNIT_NOT_AUTHORIZED"
    assert draft.paragraphs[0].text == "下一步比较仍是计划。"

    lead = "计划导语。"
    paragraph = "第一句保持不变。第二句会被改写。"
    other = "另一段保持原句。"
    title_location = NarrativeSentenceLocation(field=NarrativeSentenceField.TITLE)
    lead_location = NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD)
    first = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=0,
    )
    second = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=1,
    )
    other_location = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p2",
        sentence_index=0,
    )

    def _pending(location: NarrativeSentenceLocation, claim_id: str) -> NarrativeClaimAnchor:
        return NarrativeClaimAnchor(
            location=location,
            claim_id=claim_id,
            label=ClaimLabel.PENDING,
            relationship=NarrativeSupportRelationship.SUPPORT,
        )

    previous = NarrativeSectionDraft(
        section_key="experiment_plan",
        title="实验计划",
        lead=lead,
        paragraphs=[
            NarrativeParagraph(anchor="p1", text=paragraph),
            NarrativeParagraph(anchor="p2", text=other),
        ],
        sentence_annotations=[
            NarrativeSentence(
                location=title_location,
                text="实验计划",
                kind=NarrativeSentenceKind.TEACHING,
            ),
            NarrativeSentence(
                location=lead_location,
                text=lead,
                kind=NarrativeSentenceKind.PROPOSAL,
            ),
            NarrativeSentence(
                location=first,
                text="第一句保持不变。",
                kind=NarrativeSentenceKind.PROPOSAL,
            ),
            NarrativeSentence(
                location=second,
                text="第二句会被改写。",
                kind=NarrativeSentenceKind.PROPOSAL,
            ),
            NarrativeSentence(
                location=other_location,
                text=other,
                kind=NarrativeSentenceKind.PROPOSAL,
            ),
        ],
        claim_anchors=[
            _pending(lead_location, "support-1"),
            _pending(first, "support-1"),
            _pending(second, "support-1"),
            _pending(other_location, "support-1"),
        ],
    )
    candidate = previous.model_copy(
        update={
            "lead": "不该改导语。",
            "paragraphs": [
                NarrativeParagraph(anchor="p1", text="第一句保持不变。第二句已经改写。"),
                NarrativeParagraph(anchor="p2", text="不该被采用。"),
            ],
            "sentence_annotations": [
                NarrativeSentence(
                    location=second,
                    text="第二句已经改写。",
                    kind=NarrativeSentenceKind.PROPOSAL,
                )
            ],
        }
    )
    location_key = second.model_dump_json()
    captured: dict[str, object] = {}
    real_apply = revision_service.apply_section_revision

    def spy(current, revision, packet, catalog):
        captured["revision"] = revision
        return real_apply(current, revision, packet, catalog)

    monkeypatch.setattr(revision_service, "apply_section_revision", spy)
    with pytest.raises(SectionRevisionRejected) as missing_bindings:
        apply_v2_production_revision(
            previous.model_copy(update={"sentence_annotations": []}),
            candidate,
            packet,
            catalog,
            {location_key},
        )
    assert missing_bindings.value.code == "UNIT_NOT_AUTHORIZED"
    assert "revision" not in captured

    revised = apply_v2_production_revision(
        previous,
        candidate,
        packet,
        catalog,
        {location_key},
    )
    revision = captured["revision"]
    assert revision.payload_version == 2
    assert revision.authorized_unit_ids == ("paragraph:p1:1",)
    assert revision.prior_texts == ("第二句会被改写。",)
    assert revision.replacements[0].unit_id == "paragraph:p1:1"
    assert revision.replacements[0].text == "第二句已经改写。"
    assert revision.replacements[0].support_ids == ("support-1",)
    assert revised is not previous
    assert revised.lead == lead
    assert revised.paragraphs[0].text == "第一句保持不变。第二句已经改写。"
    assert revised.paragraphs[1].text == other
    assert previous.paragraphs[0].text == paragraph
    revised_second = next(
        item for item in revised.sentence_annotations if item.location == second
    )
    previous_second = next(
        item for item in previous.sentence_annotations if item.location == second
    )
    assert revised_second.text == "第二句已经改写。"
    assert revised_second.location == previous_second.location
    assert len(revised.sentence_annotations) == len(previous.sentence_annotations)
    revised_anchor = next(item for item in revised.claim_anchors if item.location == second)
    assert revised_anchor.claim_id == "support-1"
    assert revised_anchor.sentence_content_hash == narrative_sentence_hash("第二句已经改写。")
    assert revised_anchor.section_draft_fingerprint == narrative_section_fingerprint(revised)

    v2_calls: list[object] = []
    bounded_calls: list[object] = []

    def fake_v2(previous, candidate, packet, catalog, allowed_location_keys):
        v2_calls.append(catalog)
        if catalog is None:
            raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
        return previous

    def fake_bounded(previous, candidate, *, allowed_location_keys):
        bounded_calls.append(set(allowed_location_keys))
        return previous

    with pytest.raises(SectionRevisionRejected) as missing_catalog_direct:
        apply_v2_production_revision(previous, candidate, packet, None, {location_key})
    assert missing_catalog_direct.value.code == "UNIT_NOT_AUTHORIZED"

    monkeypatch.setattr(revision_service, "apply_v2_production_revision", fake_v2)
    monkeypatch.setattr(
        "mo_api.services.reader_report_pipeline._apply_bounded_section_revision",
        fake_bounded,
    )
    allowed = {location_key}
    key = "experiment_plan"

    class _Model:
        def __init__(self, payload: dict[str, object]) -> None:
            self._payload = payload
            self.section_key = payload.get("section_key")

        def model_dump(self, mode: str = "python") -> dict[str, object]:
            return dict(self._payload)

    class _Stages:
        async def write_section(self, outline, packet, *, revision=None):
            return candidate

    class _Pipeline:
        def __init__(self, mode: str, support_catalog: object) -> None:
            self.reader_mode = mode
            self.support_catalog = support_catalog
            self.stages = _Stages()
            self.stage_calls: list[str] = []
            self._stage_output_fingerprints: dict[object, object] = {}
            self._draft_dependencies: dict[object, object] = {}

        async def _stage(self, **kwargs):
            self.stage_calls.append(str(kwargs.get("stage_name")))
            return await kwargs["call"]()

        def _assert_v2_packets_writable(self, packets=None) -> None:
            return None

    async def _run(mode: str, support_catalog: object):
        with pytest.raises(ReaderReportPipelineError) as caught:
            await ReaderReadyReportPipeline._write_sections(
                _Pipeline(mode, support_catalog),
                outline=_Model({"chapter_plans": []}),
                packets={key: _Model({"section_key": key})},
                only=[key],
                existing={key: previous},
                authorized_revision_locations={key: allowed},
            )
        return caught.value

    sentinel = object()
    await _run("v2", sentinel)
    assert v2_calls == [sentinel]
    assert bounded_calls == []
    v2_calls.clear()
    missing_catalog = await _run("v2", None)
    assert missing_catalog.failure_code == "UNIT_NOT_AUTHORIZED"
    assert missing_catalog.failure.request_state == "response_recorded"
    assert bounded_calls == []
    v2_calls.clear()
    await _run("legacy", None)
    assert v2_calls == []
    assert bounded_calls == [allowed]
    bounded_calls.clear()
    await _run("shadow", None)
    assert v2_calls == []
    assert bounded_calls == [allowed]

    for mode in ("v2", "legacy", "shadow"):
        skipped = _Pipeline(mode, sentinel)
        v2_calls.clear()
        bounded_calls.clear()
        with pytest.raises(ReaderReportPipelineError):
            await ReaderReadyReportPipeline._write_sections(
                skipped,
                outline=_Model({"chapter_plans": []}),
                packets={key: _Model({"section_key": key})},
                only=[key],
                existing={key: previous},
                authorized_revision_locations={key: set()},
            )
        assert v2_calls == []
        assert bounded_calls == []
        assert skipped.stage_calls == []


def test_v2_production_revision_changes_one_limitation_sentence() -> None:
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
    from mo_api.services.reader_report_validation import narrative_sentence_hash

    _draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    title_location = NarrativeSentenceLocation(field=NarrativeSentenceField.TITLE)
    lead_location = NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD)
    paragraph_location = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=0,
    )
    limitation_location = NarrativeSentenceLocation(
        field=NarrativeSentenceField.LIMITATION,
        item_index=0,
        sentence_index=0,
    )

    def _pending(location: NarrativeSentenceLocation, claim_id: str) -> NarrativeClaimAnchor:
        return NarrativeClaimAnchor(
            location=location,
            claim_id=claim_id,
            label=ClaimLabel.PENDING,
            relationship=NarrativeSupportRelationship.SUPPORT,
        )

    previous = NarrativeSectionDraft(
        section_key="experiment_plan",
        title="实验计划",
        lead="计划导语。",
        paragraphs=[NarrativeParagraph(anchor="p1", text="段落保持不变。")],
        limitations=["局限原句。"],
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
                location=paragraph_location,
                text="段落保持不变。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
            NarrativeSentence(
                location=limitation_location,
                text="局限原句。",
                kind=NarrativeSentenceKind.LIMITATION,
            ),
        ],
        claim_anchors=[
            _pending(lead_location, "not-in-packet"),
            _pending(paragraph_location, "not-in-packet"),
            _pending(limitation_location, "not-in-packet"),
        ],
    )
    candidate = previous.model_copy(
        update={
            "limitations": ["局限已经改写。"],
            "sentence_annotations": [
                NarrativeSentence(
                    location=limitation_location,
                    text="局限已经改写。",
                    kind=NarrativeSentenceKind.LIMITATION,
                )
            ],
        }
    )
    with pytest.raises(SectionRevisionRejected) as invalid:
        apply_v2_production_revision(previous, candidate, packet, catalog, {limitation_location.model_dump_json()})
    assert invalid.value.code == "EVIDENCE_REFERENCE_INVALID"
    gap = catalog.entries[0].model_copy(update={"kind": "gap", "allowed_uses": ("gap_notice",)})
    catalog = catalog.model_copy(update={"entries": (gap,)})
    packet = packet.model_copy(update={"selected_support_entries": (gap,)})
    candidate.claim_anchors = [
        anchor.model_copy(update={"claim_id": gap.support_id})
        if anchor.location == limitation_location else anchor
        for anchor in candidate.claim_anchors
    ]
    revised = apply_v2_production_revision(
        previous, candidate, packet, catalog, {limitation_location.model_dump_json()},
    )
    assert revised.limitations == ["局限已经改写。"]
    assert revised.paragraphs[0].text == "段落保持不变。"
    anchor = next(item for item in revised.claim_anchors if item.location == limitation_location)
    returned = next(
        item.text for item in revised.sentence_annotations if item.location == limitation_location
    )
    assert returned == "局限已经改写。"
    assert anchor.sentence_content_hash == narrative_sentence_hash(returned)


def test_unlocated_grounding_issue_does_not_authorize_every_sentence() -> None:
    from mo_api.models.reader_report import (
        GroundingReview,
        GroundingReviewIssue,
        NarrativeParagraph,
        NarrativeSectionDraft,
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSentenceLocation,
        ReviewSeverity,
    )
    from mo_api.services.reader_report_pipeline import _grounding_revision_location_keys

    first = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=0,
    )
    second = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p2",
        sentence_index=0,
    )
    draft = NarrativeSectionDraft(
        section_key="experiment_plan",
        title="实验计划",
        lead="计划导语。",
        paragraphs=[
            NarrativeParagraph(anchor="p1", text="第一段。"),
            NarrativeParagraph(anchor="p2", text="第二段。"),
        ],
        sentence_annotations=[
            NarrativeSentence(
                location=first,
                text="第一段。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
            NarrativeSentence(
                location=second,
                text="第二段。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
        ],
    )
    review = GroundingReview(
        status="needs_revision",
        summary="The issue names no paragraph or claim.",
        issues=[
            GroundingReviewIssue(
                issue_code="NARRATIVE_CLAIM_ANCHOR_INVALID",
                severity=ReviewSeverity.CRITICAL,
                section_key="experiment_plan",
                paragraph_anchor=None,
                claim_id=None,
                revision_instruction="Do not rewrite every sentence.",
                message="The issue has no location.",
            )
        ],
    )
    keys = _grounding_revision_location_keys(
        review,
        {"experiment_plan": draft},
        ["experiment_plan"],
    )
    assert keys["experiment_plan"] == set()
    assert keys["experiment_plan"].isdisjoint(
        {item.location.model_dump_json() for item in draft.sentence_annotations}
    )


def test_pedagogy_locations_follow_the_named_paragraph_only() -> None:
    from mo_api.models.reader_report import (
        NarrativeParagraph,
        NarrativeSectionDraft,
        NarrativeSentence,
        NarrativeSentenceField,
        NarrativeSentenceKind,
        NarrativeSentenceLocation,
        PedagogyReview,
        PedagogyReviewIssue,
        ReviewSeverity,
    )
    from mo_api.services.reader_report_pipeline import _pedagogy_revision_location_keys

    named = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=0,
    )
    other = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p2",
        sentence_index=0,
    )
    plan = NarrativeSectionDraft(
        section_key="experiment_plan",
        title="实验计划",
        lead="计划导语。",
        paragraphs=[
            NarrativeParagraph(anchor="p1", text="只改这一段。"),
            NarrativeParagraph(anchor="p2", text="这一段不授权。"),
        ],
        sentence_annotations=[
            NarrativeSentence(
                location=named,
                text="只改这一段。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
            NarrativeSentence(
                location=other,
                text="这一段不授权。",
                kind=NarrativeSentenceKind.CLAIM,
            ),
        ],
    )
    conclusion = NarrativeSectionDraft(
        section_key="conclusion",
        title="结论",
        lead="结论导语。",
        paragraphs=[NarrativeParagraph(anchor="p1", text="结论段。")],
        sentence_annotations=[
            NarrativeSentence(
                location=NarrativeSentenceLocation(
                    field=NarrativeSentenceField.PARAGRAPH,
                    paragraph_anchor="p1",
                    sentence_index=0,
                ),
                text="结论段。",
                kind=NarrativeSentenceKind.CLAIM,
            )
        ],
    )
    review = PedagogyReview(
        status="needs_revision",
        summary="Only the named paragraph is authorized.",
        issues=[
            PedagogyReviewIssue(
                issue_code="CORE_TERM_UNEXPLAINED",
                severity=ReviewSeverity.WARNING,
                section_key="experiment_plan",
                paragraph_anchor="p1",
                revision_instruction="Explain only the named paragraph.",
                message="Paragraph p1 needs a clearer term.",
            ),
            PedagogyReviewIssue(
                issue_code="CORE_TERM_UNEXPLAINED",
                severity=ReviewSeverity.WARNING,
                section_key="conclusion",
                paragraph_anchor=None,
                revision_instruction="No paragraph was named.",
                message="A missing anchor does not authorize the section.",
            ),
        ],
    )
    keys = _pedagogy_revision_location_keys(
        review,
        {"experiment_plan": plan, "conclusion": conclusion},
        ["experiment_plan", "conclusion"],
    )
    assert set(keys) == {"experiment_plan"}
    assert keys["experiment_plan"] == {named.model_dump_json()}


def _draft_with_optional_lists():
    from mo_api.models.reader_report import NarrativeSentenceField, NarrativeSentenceLocation
    from mo_api.models.report_support import SentenceBindingV2
    from mo_api.services.reader_report_evidence import split_narrative_sentence_spans

    draft, packet, catalog = _binding_case("下一步比较仍是计划。", "proposal")
    question = "第一问保留吗？第二问应该变成第一问。"
    spans = split_narrative_sentence_spans(question)
    draft = draft.model_copy(
        update={
            "teaching_examples": ("例子保持不变。",),
            "limitations": ("局限不能删除。",),
            "follow_up_questions": (question,),
            "bindings": (
                *draft.bindings,
                SentenceBindingV2(
                    location=NarrativeSentenceLocation(
                        field=NarrativeSentenceField.FOLLOW_UP_QUESTION,
                        item_index=0,
                        sentence_index=0,
                    ),
                    sentence_hash="sha256:" + "a" * 64,
                    kind="structural",
                    support_ids=(),
                    structural_reason="question",
                ),
                SentenceBindingV2(
                    location=NarrativeSentenceLocation(
                        field=NarrativeSentenceField.FOLLOW_UP_QUESTION,
                        item_index=0,
                        sentence_index=1,
                    ),
                    sentence_hash="sha256:" + "b" * 64,
                    kind="structural",
                    support_ids=(),
                    structural_reason="question",
                ),
            ),
        }
    )
    return draft, packet, catalog, spans


def test_optional_follow_up_delete_reindexes_the_next_sentence() -> None:
    draft, packet, catalog, spans = _draft_with_optional_lists()
    units = units_from_draft(draft)
    by_id = {unit.unit_id: unit for unit in units}
    assert [text for text, _span in spans] == [
        "第一问保留吗？",
        "第二问应该变成第一问。",
    ]
    assert by_id["follow_up_question:0:0"].optional is True
    assert by_id["follow_up_question:0:1"].optional is True
    assert by_id["teaching_example:0:0"].optional is True
    assert by_id["lead"].optional is False
    assert by_id["p1"].optional is False
    assert by_id["limitation:0:0"].optional is False
    revision = SectionRevision(
        section_key=draft.section_key,
        base_fingerprint=section_fingerprint(units),
        replacements=(),
        deleted_optional_unit_ids=("follow_up_question:0:0",),
    )
    revised = apply_section_revision(draft, revision, packet, catalog)
    assert revised.follow_up_questions == ("第二问应该变成第一问。",)
    assert revised.teaching_examples == draft.teaching_examples
    assert revised.limitations == draft.limitations
    assert revised.paragraphs[0].text == draft.paragraphs[0].text
    assert revised.lead == draft.lead
    follow_ups = [
        item
        for item in revised.bindings
        if item.location.field.value == "follow_up_question"
    ]
    assert len(follow_ups) == 1
    assert follow_ups[0].location.item_index == 0
    assert follow_ups[0].location.sentence_index == 0
    assert follow_ups[0].sentence_hash == "sha256:" + "b" * 64
    assert draft.follow_up_questions[0] == "第一问保留吗？第二问应该变成第一问。"


def test_required_paragraph_delete_is_rejected_and_draft_stays() -> None:
    draft, packet, catalog, _spans = _draft_with_optional_lists()
    units = units_from_draft(draft)
    for unit_id in ("p1", "lead", "limitation:0:0"):
        revision = SectionRevision(
            section_key=draft.section_key,
            base_fingerprint=section_fingerprint(units),
            replacements=(),
            deleted_optional_unit_ids=(unit_id,),
        )
        with pytest.raises(SectionRevisionRejected) as caught:
            apply_section_revision(draft, revision, packet, catalog)
        assert caught.value.code == "UNIT_NOT_AUTHORIZED"
    assert draft.paragraphs[0].text == "下一步比较仍是计划。"
    assert draft.lead == "下一步比较仍是计划。"
    assert draft.limitations == ("局限不能删除。",)
    assert draft.follow_up_questions == ("第一问保留吗？第二问应该变成第一问。",)
