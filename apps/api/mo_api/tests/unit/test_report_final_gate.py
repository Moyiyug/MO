"""Current-candidate publish gate versus historical draft audit."""

from __future__ import annotations

from mo_api.services.artifact_validation import ValidationIssue
from mo_api.services.reader_report_validation import ReaderReportValidator
from mo_api.services.report_final_gate import (
    current_publish_blockers,
    historical_audit_issues,
)
from mo_api.tests.integration.test_reader_report_failure_replay import _load
from mo_api.tests.unit.test_reader_report_validation import (
    _sync_section_sentences,
    _valid_inputs,
)


def test_obsolete_draft_is_audited_without_blocking_the_candidate() -> None:
    spec = _load("stale_draft.json")
    inputs = _valid_inputs()
    obsolete = next(item for item in inputs["drafts"] if item.section_key == "conclusion")
    obsolete.paragraphs[0].text = spec["obsolete_wording"]
    _sync_section_sentences(obsolete)
    issues = ReaderReportValidator().validate(**inputs)
    assert historical_audit_issues(issues)
    assert current_publish_blockers(issues) == []


def test_unauthorized_edit_still_blocks_publish() -> None:
    issue = ValidationIssue(
        code="EDITOR_UNAPPROVED_CLAIM",
        message="unauthorized",
        blocking=True,
        field="edited_drafts.claim_anchors",
    )
    assert current_publish_blockers([issue]) == [issue]


def test_stale_review_field_still_blocks_publish() -> None:
    issue = ValidationIssue(
        code="GROUNDING_REVIEW_STALE",
        message="stale review",
        blocking=True,
        field="reviews.grounding",
    )
    assert current_publish_blockers([issue]) == [issue]
