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
    second = NarrativeSentenceLocation(
        field=NarrativeSentenceField.PARAGRAPH,
        paragraph_anchor="p1",
        sentence_index=1,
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
                location=second,
                text="第二句会被改写。",
                kind=NarrativeSentenceKind.PROPOSAL,
            )
        ],
        claim_anchors=[
            NarrativeClaimAnchor(
                location=second,
                claim_id="support-1",
                label=ClaimLabel.PENDING,
                relationship=NarrativeSupportRelationship.SUPPORT,
            )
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
    assert revised.sentence_annotations[0].text == "第二句已经改写。"
    assert revised.sentence_annotations[0].location == previous.sentence_annotations[0].location
    assert len(revised.sentence_annotations) == len(previous.sentence_annotations)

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
            self._stage_output_fingerprints: dict[object, object] = {}
            self._draft_dependencies: dict[object, object] = {}

        async def _stage(self, **kwargs):
            return await kwargs["call"]()

        def _assert_v2_packets_writable(self, packets=None) -> None:
            return None

    async def _run(mode: str, support_catalog: object) -> None:
        with pytest.raises(ReaderReportPipelineError):
            await ReaderReadyReportPipeline._write_sections(
                _Pipeline(mode, support_catalog),
                outline=_Model({"chapter_plans": []}),
                packets={key: _Model({"section_key": key})},
                only=[key],
                existing={key: previous},
                authorized_revision_locations={key: allowed},
            )

    sentinel = object()
    await _run("v2", sentinel)
    assert v2_calls == [sentinel]
    assert bounded_calls == []
    v2_calls.clear()
    with pytest.raises(SectionRevisionRejected) as missing_catalog:
        await _run("v2", None)
    assert missing_catalog.value.code == "UNIT_NOT_AUTHORIZED"
    assert bounded_calls == []
    v2_calls.clear()
    await _run("legacy", None)
    assert v2_calls == []
    assert bounded_calls == [allowed]
    bounded_calls.clear()
    await _run("shadow", None)
    assert v2_calls == []
    assert bounded_calls == [allowed]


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
