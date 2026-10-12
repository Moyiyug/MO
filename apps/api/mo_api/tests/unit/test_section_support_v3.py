from __future__ import annotations

import json

import pytest

from mo_api.config import get_settings
from mo_api.models.reader_report import NarrativeParagraph, NarrativeSectionProse
from mo_api.services.section_support_v3 import SectionSentenceSupport, materialize_v3, prose_draft
from mo_api.services.sentence_units import sentence_units

ANCHOR = {"claim_id": "c1", "evidence_ids": ["e1"], "label": "fact", "relationship": "support"}


def _prose():
    return prose_draft(NarrativeSectionProse(
        section_key="conclusion", title="结论", lead="hnswlib 查询更快。",
        paragraphs=[NarrativeParagraph(anchor="p1", text="第一句成立。第二句也成立。")],
    ))


def test_materialize_binds_every_selected_sentence():
    bare = _prose()
    units = sentence_units(bare)
    support = SectionSentenceSupport.model_validate({"sentences": [
        {"sentence_id": u.sentence_id, "kind": "teaching" if u.location.field.value == "title" else "claim",
         "anchors": [ANCHOR]} for u in units]})
    draft, rejected = materialize_v3(bare, support)
    assert rejected == []
    assert len(draft.sentence_annotations) == len(units) == len(draft.claim_anchors)
    from mo_api.services.reader_report_validation import bind_narrative_draft_fingerprints

    assert bind_narrative_draft_fingerprints(draft).claim_anchors[0].sentence_content_hash


def test_unknown_duplicate_and_missing_ids():
    bare = _prose()
    units = sentence_units(bare)
    first = {"sentence_id": units[0].sentence_id, "kind": "teaching", "anchors": [ANCHOR]}
    payload = {"sentences": [first, first, {"sentence_id": "f" * 12, "kind": "claim", "anchors": [ANCHOR]}]}
    draft, rejected = materialize_v3(bare, SectionSentenceSupport.model_validate(payload))
    assert rejected == [units[0].sentence_id, "f" * 12]
    assert [s.kind.value for s in draft.sentence_annotations[1:]] == ["claim"] * (len(units) - 1)
    assert len(draft.claim_anchors) == 1
