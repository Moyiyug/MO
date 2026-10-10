"""Server-owned sentence identities. Deterministic; never model-authored."""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass

from ..models.reader_report import (
    NarrativeAnchorRepair,
    NarrativeAnchorRepairById,
    NarrativeClaimAnchor,
    NarrativeSectionDraft,
    NarrativeSentenceField,
    NarrativeSentenceLocation,
)
from .reader_report_validation import iter_narrative_sentences


@dataclass(frozen=True)
class SentenceUnit:
    sentence_id: str
    block_id: str
    ordinal: int
    location: NarrativeSentenceLocation
    text: str


class UnknownSentenceId(ValueError):
    pass


def _block_id(location: NarrativeSentenceLocation) -> str:
    if location.paragraph_anchor is not None:
        return f"{location.field.value}:{location.paragraph_anchor}"
    if location.item_index is not None:
        return f"{location.field.value}:{location.item_index}"
    return location.field.value


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def sentence_id_for(section_key: str, block_id: str, ordinal: int, text: str) -> str:
    raw = "\x1f".join((section_key, block_id, str(ordinal), _normalize(text)))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def sentence_units(draft: NarrativeSectionDraft) -> list[SentenceUnit]:
    section_key = str(getattr(draft.section_key, "value", draft.section_key))
    units: list[SentenceUnit] = []
    for location, text in iter_narrative_sentences(draft):
        block = _block_id(location)
        units.append(
            SentenceUnit(
                sentence_id=sentence_id_for(section_key, block, location.sentence_index, text),
                block_id=block,
                ordinal=location.sentence_index,
                location=location,
                text=text,
            )
        )
    return units


def repair_by_id_to_location(
    draft: NarrativeSectionDraft,
    repair: NarrativeAnchorRepairById,
) -> NarrativeAnchorRepair:
    units = {unit.sentence_id: unit for unit in sentence_units(draft)}
    anchors: list[NarrativeClaimAnchor] = []
    for item in repair.bindings:
        unit = units.get(item.sentence_id)
        if unit is None:
            raise UnknownSentenceId(item.sentence_id)
        for binding in item.anchors:
            anchors.append(
                NarrativeClaimAnchor(
                    location=unit.location,
                    paragraph_anchor=(
                        unit.location.paragraph_anchor
                        if unit.location.field is NarrativeSentenceField.PARAGRAPH
                        else None
                    ),
                    sentence_index=unit.location.sentence_index,
                    **binding.model_dump(),
                )
            )
    return NarrativeAnchorRepair(claim_anchors=anchors)
