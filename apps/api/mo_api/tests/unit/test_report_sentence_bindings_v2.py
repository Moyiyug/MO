"""V2 sentence bindings share validate_bindings with grounding and edit."""

from __future__ import annotations

from mo_api.services.reader_report_validation import narrative_sentence_hash
from mo_api.services.report_chapter_support import finalize_support_outline
from mo_api.services.report_support_policy import materialize_v2_bindings, validate_bindings
from mo_api.services.reader_report_pipeline import reader_snapshot_identity
from mo_api.tests.helpers.report_support_cases import make_support_case
from mo_api.tests.unit.test_report_support_contract import _owner_outline
from mo_api.tests.unit.test_report_support_v2 import _binding_case


def _codes(text: str, kind: str) -> set[str]:
    draft, packet, catalog = _binding_case(text, kind)
    return {item.code for item in validate_bindings(draft, packet, catalog)}


def test_structural_sentence_without_claim_passes():
    assert "ASSERTION_KIND_MISMATCH" not in _codes("下一步实验设计。", "structural")


def test_performance_number_marked_structural_fails():
    assert "ASSERTION_KIND_MISMATCH" in _codes("准确率提升 12%。", "structural")


def test_proposed_experiment_cannot_be_reported_as_completed():
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" in _codes(
        "实验已经验证方案优于基线。", "proposal"
    )


def test_source_attribution_cannot_be_reported_as_reproduced():
    assert "STATIC_EVIDENCE_PRESENTED_AS_RUNTIME" in _codes("来源已复现成功。", "source_attribution")


def test_editor_cannot_bind_support_outside_the_packet():
    draft, packet, catalog = _binding_case("下一步实验设计。", "proposal")
    extra = catalog.entries[0].model_copy(update={"support_id": "support-extra"})
    widened = catalog.model_copy(update={"entries": (*catalog.entries, extra)})
    edited = draft.model_copy(
        update={
            "bindings": (
                draft.bindings[0].model_copy(
                    update={"support_ids": ("support-extra",), "structural_reason": None}
                ),
            )
        }
    )
    codes = {item.code for item in validate_bindings(edited, packet, widened)}
    assert "EDITOR_UNAPPROVED_CLAIM" in codes


def test_server_materializes_sentence_hash_and_aliases():
    draft, _packet, catalog = _binding_case("下一步实验设计。", "proposal")
    forged = draft.model_copy(
        update={
            "bindings": (
                draft.bindings[0].model_copy(
                    update={
                        "sentence_hash": "sha256:" + "1" * 64,
                        "support_ids": ("S01",),
                    }
                ),
            )
        }
    )
    materialized, issues = materialize_v2_bindings(
        forged,
        catalog,
        {"S01": catalog.entries[0].support_id},
    )
    assert issues == ()
    assert materialized.bindings[0].sentence_hash == narrative_sentence_hash(forged.lead)
    assert materialized.bindings[0].sentence_hash != "sha256:" + "1" * 64
    assert materialized.bindings[0].support_ids == (catalog.entries[0].support_id,)
    _unchanged, unresolved = materialize_v2_bindings(forged, catalog, {})
    assert "SEMANTIC_ALIAS_UNRESOLVED" in unresolved
    assert _unchanged.bindings[0].support_ids == ()


def test_v2_outline_finalizer_reports_coverage_and_synonyms_without_adding_evidence():
    case = make_support_case("evidence-map-only")
    preflight = case.preflight()
    outline = _owner_outline(case)
    codes = finalize_support_outline(outline, case.contract, preflight)
    assert "OUTLINE_LANGUAGE_MISMATCH" not in codes
    assert "TEACHING_SYNONYM" not in codes
    copied = outline.model_copy(deep=True)
    copied.chapter_plans[1].purpose = copied.chapter_plans[0].purpose
    synonym_codes = finalize_support_outline(copied, case.contract, preflight)
    assert "TEACHING_SYNONYM" in synonym_codes
    assert case.preflight().fingerprint == preflight.fingerprint
    mismatched = outline.model_copy(update={"language": "zh"})
    assert "OUTLINE_LANGUAGE_MISMATCH" in finalize_support_outline(
        mismatched, case.contract, preflight
    )


def test_assertion_checks_its_own_sentence_and_cited_evidence_only():
    from mo_api.models.enums import ClaimLabel, EvidenceStrength, SourceType
    from mo_api.models.evidence import EvidenceItem
    from mo_api.models.reader_report import NarrativeParagraph, NarrativeSentenceField, NarrativeSentenceLocation
    from mo_api.models.report_support import SentenceBindingV2
    from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
    from mo_api.tests.unit.test_report_support_v2 import _binding_case

    draft, packet, catalog = _binding_case("下一步实验设计。", "structural")
    numbered = draft.model_copy(
        update={
            "lead": "下一步实验设计。",
            "paragraphs": (NarrativeParagraph(anchor="p1", text="准确率提升 12%。"),),
        }
    )
    assert "ASSERTION_KIND_MISMATCH" not in {
        item.code for item in validate_bindings(numbered, packet, catalog)
    }

    entry = catalog.entries[0].model_copy(
        update={
            "kind": "claim",
            "allowed_uses": ("assertion",),
            "label": ClaimLabel.FACT,
            "claim_id": "claim-1",
        }
    )
    asserted = catalog.model_copy(update={"entries": (entry,)})
    claimed = draft.model_copy(
        update={
            "lead": "该结论有证据。",
            "bindings": (
                SentenceBindingV2(
                    location=NarrativeSentenceLocation(field=NarrativeSentenceField.LEAD),
                    sentence_hash="sha256:" + "f" * 64,
                    kind="assertion",
                    support_ids=(entry.support_id,),
                ),
            ),
        }
    )
    selected = packet.model_copy(update={"selected_support_entries": (entry,)})
    missing = {item.code for item in validate_bindings(claimed, selected, asserted)}
    assert "EVIDENCE_REFERENCE_INVALID" in missing
    unrelated = EvidenceItem(
        id="other",
        task_id="t1",
        source_type=SourceType.REPO_FILE,
        source_uri="https://example.test/other",
        quote_or_summary="unrelated",
        strength=EvidenceStrength.WEAK,
        created_at=__import__("datetime").datetime(2026, 9, 24, tzinfo=__import__("datetime").timezone.utc),
    )
    still_missing = {
        item.code
        for item in validate_bindings(
            claimed,
            selected.model_copy(update={"evidence": (unrelated,)}),
            asserted,
        )
    }
    assert "EVIDENCE_REFERENCE_INVALID" in still_missing
    cited = unrelated.model_copy(update={"id": "e1"})
    assert "EVIDENCE_REFERENCE_INVALID" not in {
        item.code
        for item in validate_bindings(
            claimed,
            selected.model_copy(update={"evidence": (cited,)}),
            asserted,
        )
    }
    second = entry.model_copy(update={"support_id": "support-2"})
    both = asserted.model_copy(update={"entries": (entry, second)})
    multi = claimed.model_copy(
        update={
            "bindings": (
                claimed.bindings[0].model_copy(
                    update={"support_ids": (entry.support_id, second.support_id)}
                ),
            )
        }
    )
    multi_codes = {
        item.code
        for item in validate_bindings(
            multi,
            selected.model_copy(update={"evidence": (cited,), "selected_support_entries": (entry,)}),
            both,
        )
    }
    assert "EDITOR_UNAPPROVED_CLAIM" in multi_codes
    assert len(CANONICAL_SECTION_KEYS) == 8
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" not in _codes("目前证据不足。", "proposal")


def test_v2_workflow_version_is_not_schema_version():
    assert reader_snapshot_identity("legacy") == {}
    identity = reader_snapshot_identity("v2")
    assert identity == {
        "narrative_workflow_version": "reader-support-v2",
        "reader_contract_version": "reader-support-v2",
    }
    assert "schema_version" not in identity
