"""Section writing v3 (P1-20): the model writes prose only; a second bounded call
selects kind + support per server-owned sentence_id. Coordinates never leave the
server. Pure materialization; no model calls here."""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..models.reader_report import (
    NarrativeAnchorBinding,
    NarrativeClaimAnchor,
    NarrativeSectionDraft,
    NarrativeSentence,
    NarrativeSentenceField,
    NarrativeSentenceKind,
)
from .sentence_units import sentence_units


class SentenceSupportItem(BaseModel):
    sentence_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    kind: NarrativeSentenceKind
    anchors: list[NarrativeAnchorBinding] = Field(default_factory=list, max_length=2)


class SectionSentenceSupport(BaseModel):
    sentences: list[SentenceSupportItem] = Field(default_factory=list, max_length=48)


def prose_draft(prose) -> NarrativeSectionDraft:
    data = prose.model_dump(mode="json")
    data.update({"sentence_annotations": [], "claim_anchors": []})
    return NarrativeSectionDraft.model_validate(data)


def materialize_v3(
    prose: NarrativeSectionDraft,
    support: SectionSentenceSupport,
) -> tuple[NarrativeSectionDraft, list[str]]:
    """Returns the draft plus unknown/duplicate sentence ids (ignored, logged by caller).
    Sentences the model skipped become CLAIM with no anchors, so the existing
    bounded anchor repair (or the ledger) handles them; nothing is silently exempt."""
    units = sentence_units(prose)
    by_id = {unit.sentence_id: unit for unit in units}
    chosen: dict[str, SentenceSupportItem] = {}
    rejected: list[str] = []
    for item in support.sentences:
        if item.sentence_id not in by_id or item.sentence_id in chosen:
            rejected.append(item.sentence_id)
            continue
        chosen[item.sentence_id] = item
    annotations: list[NarrativeSentence] = []
    anchors: list[NarrativeClaimAnchor] = []
    for unit in units:
        item = chosen.get(unit.sentence_id)
        kind = item.kind if item is not None else NarrativeSentenceKind.CLAIM
        annotations.append(NarrativeSentence(location=unit.location, text=unit.text, kind=kind))
        for binding in (item.anchors if item is not None else []):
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
    draft = prose.model_copy(update={"sentence_annotations": annotations, "claim_anchors": anchors[:24]})
    return NarrativeSectionDraft.model_validate(draft.model_dump()), rejected
