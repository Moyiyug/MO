"""Apply one section's text and bindings together, or return the draft unchanged."""

from __future__ import annotations

import hashlib
import json

from ..models.report_revision import NarrativeUnit, SectionRevision
from ..models.report_support import (
    NarrativeSectionDraftV2,
    SectionEvidencePacketV2,
    SupportCatalog,
)
from .report_support_policy import SupportUseError, resolve_packet_support


class SectionRevisionRejected(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def section_fingerprint(units: tuple[NarrativeUnit, ...]) -> str:
    payload = [
        {
            "unit_id": unit.unit_id,
            "position": unit.position,
            "role": unit.role,
            "text": unit.text,
            "support_ids": list(unit.support_ids),
        }
        for unit in units
    ]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"sha256:{hashlib.sha256(raw.encode('utf-8')).hexdigest()}"


def units_from_draft(draft: NarrativeSectionDraftV2) -> tuple[NarrativeUnit, ...]:
    stored = getattr(draft, "units", ()) or ()
    if stored:
        return tuple(stored)
    units: list[NarrativeUnit] = []
    position = 0
    if draft.lead:
        binding = next(
            (
                item
                for item in draft.bindings
                if getattr(item.location.field, "value", item.location.field) == "lead"
            ),
            None,
        )
        units.append(
            NarrativeUnit(
                unit_id="lead",
                position=position,
                role=(binding.kind if binding is not None else "structural"),
                text=draft.lead,
                support_ids=(binding.support_ids if binding is not None else ()),
            )
        )
        position += 1
    for paragraph in draft.paragraphs:
        binding = next(
            (
                item
                for item in draft.bindings
                if getattr(item.location, "paragraph_anchor", None) == paragraph.anchor
            ),
            None,
        )
        units.append(
            NarrativeUnit(
                unit_id=paragraph.anchor,
                position=position,
                role=(binding.kind if binding is not None else "structural"),
                text=paragraph.text,
                support_ids=(binding.support_ids if binding is not None else ()),
            )
        )
        position += 1
    return tuple(units)


def apply_section_revision(
    current: NarrativeSectionDraftV2,
    revision: SectionRevision,
    packet: SectionEvidencePacketV2,
    catalog: SupportCatalog,
) -> NarrativeSectionDraftV2:
    """Replace authorized units. Any rejection leaves the previous draft unchanged."""
    if revision.section_key != current.section_key:
        raise SectionRevisionRejected("SECTION_MISMATCH")
    units = units_from_draft(current)
    if revision.base_fingerprint != section_fingerprint(units):
        raise SectionRevisionRejected("STALE_BASE_FINGERPRINT")
    by_id = {unit.unit_id: unit for unit in units}
    if any(item.unit_id not in by_id for item in revision.replacements):
        raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
    updated = dict(by_id)
    for replacement in revision.replacements:
        previous = by_id[replacement.unit_id]
        if previous.role == "structural" and replacement.support_ids:
            raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
        for support_id in replacement.support_ids:
            try:
                resolve_packet_support(catalog, packet, support_id, _use_for_role(previous.role))
            except SupportUseError as exc:
                raise SectionRevisionRejected(exc.code) from exc
        if previous.role == "proposal" and _states_finished_result(replacement.text):
            raise SectionRevisionRejected("PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED")
        updated[replacement.unit_id] = previous.model_copy(
            update={"text": replacement.text, "support_ids": replacement.support_ids}
        )
    for unit_id in revision.deleted_optional_unit_ids:
        unit = by_id.get(unit_id)
        if unit is None or not unit.optional:
            raise SectionRevisionRejected("UNIT_NOT_AUTHORIZED")
        updated.pop(unit_id, None)
    ordered = tuple(
        updated[unit.unit_id] for unit in units if unit.unit_id in updated
    )
    return _draft_with_units(current, ordered)


def _use_for_role(role: str) -> str:
    return {
        "assertion": "assertion",
        "source_attribution": "source_attribution",
        "scope": "scope",
        "proposal": "planned_action",
        "gap": "gap_notice",
    }.get(role, "assertion")


def _states_finished_result(text: str) -> bool:
    lowered = text.casefold()
    markers = ("已经验证", "已达到", "已完成", "has been verified", "reached 90%")
    return any(marker in lowered for marker in markers)


def _draft_with_units(
    current: NarrativeSectionDraftV2,
    units: tuple[NarrativeUnit, ...],
) -> NarrativeSectionDraftV2:
    lead = current.lead
    paragraphs = list(current.paragraphs)
    for unit in units:
        if unit.unit_id == "lead":
            lead = unit.text
            continue
        paragraphs = [
            paragraph.model_copy(update={"text": unit.text})
            if paragraph.anchor == unit.unit_id
            else paragraph
            for paragraph in paragraphs
        ]
    update = {"lead": lead, "paragraphs": tuple(paragraphs)}
    if "units" in current.__class__.model_fields:
        update["units"] = units
    return current.model_copy(update=update)
