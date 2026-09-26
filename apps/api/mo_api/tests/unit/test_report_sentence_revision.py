"""Atomic text-and-binding revision."""

from __future__ import annotations

import pytest

from mo_api.models.report_revision import SectionRevision, UnitReplacement
from mo_api.services.report_sentence_revision import (
    SectionRevisionRejected,
    apply_section_revision,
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
