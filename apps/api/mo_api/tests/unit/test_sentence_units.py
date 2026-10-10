from mo_api.models.reader_report import NarrativeAnchorRepairById
from mo_api.services.reader_report_llm import _apply_anchor_repair
from mo_api.services.sentence_units import UnknownSentenceId, repair_by_id_to_location, sentence_units
from mo_api.tests.unit.test_reader_report_validation import _draft

import pytest

_BINDING_FIELDS = {"claim_id", "evidence_ids", "label", "relationship", "requires_user_review"}


def test_sentence_ids_are_stable_and_unique():
    draft = _draft("conclusion")
    first = [unit.sentence_id for unit in sentence_units(draft)]
    second = [unit.sentence_id for unit in sentence_units(draft.model_copy(deep=True))]
    assert first == second
    assert len(set(first)) == len(first)


def test_repair_by_id_round_trips_through_existing_apply():
    full = _draft("conclusion")
    missing = full.claim_anchors[-1]
    draft = full.model_copy(update={"claim_anchors": full.claim_anchors[:-1]}, deep=True)
    unit = next(u for u in sentence_units(draft) if u.location == missing.location)
    repair = repair_by_id_to_location(
        draft,
        NarrativeAnchorRepairById.model_validate(
            {"bindings": [{"sentence_id": unit.sentence_id,
                           "anchors": [missing.model_dump(mode="json", include=_BINDING_FIELDS)]}]}
        ),
    )
    assert len(_apply_anchor_repair(draft, repair).claim_anchors) == len(full.claim_anchors)


def test_unknown_sentence_id_is_rejected():
    draft = _draft("conclusion")
    anchor = draft.claim_anchors[0].model_dump(mode="json", include=_BINDING_FIELDS)
    with pytest.raises(UnknownSentenceId):
        repair_by_id_to_location(
            draft,
            NarrativeAnchorRepairById.model_validate(
                {"bindings": [{"sentence_id": "0" * 12, "anchors": [anchor]}]}
            ),
        )


def test_text_change_changes_id():
    draft = _draft("conclusion")
    changed = draft.model_copy(update={"lead": draft.lead + " 补充。"}, deep=True)
    lead_ids = lambda d: [u.sentence_id for u in sentence_units(d) if u.block_id == "lead"]
    assert lead_ids(draft)[0] != lead_ids(changed)[0] or len(lead_ids(changed)) > 1
