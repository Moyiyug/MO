"""Shared numeric observations for V1 and V2 packets."""

from __future__ import annotations

from datetime import datetime, timezone

from mo_api.models.enums import EvidenceStrength, SourceType
from mo_api.models.evidence import EvidenceItem
from mo_api.services.reader_report_evidence import extract_numeric_observations
from mo_api.services.reader_report_validation import ReaderReportValidator
from mo_api.tests.integration.test_reader_report_failure_replay import (
    _observation_packet,
)


def _item(evidence_id: str, text: str) -> EvidenceItem:
    return EvidenceItem(
        id=evidence_id,
        task_id="replay-numeric-context",
        source_type=SourceType.REPO_FILE,
        source_uri="https://github.com/keras-team/keras",
        locator="README.md",
        quote_or_summary=text,
        strength=EvidenceStrength.MEDIUM,
        created_at=datetime.now(timezone.utc),
    )


def test_shared_extractor_keeps_same_number_on_different_metrics() -> None:
    accuracy = _item("ev-accuracy", "Keras route accuracy was 85% on dataset alpha.")
    documentation = _item(
        "ev-docs",
        "Detectron2 documentation score was 85% on dataset beta.",
    )
    observations, _forbidden = extract_numeric_observations([accuracy, documentation])
    assert {(item.value, item.unit, tuple(item.evidence_ids)) for item in observations} == {
        ("85", "%", ("ev-accuracy",)),
        ("85", "%", ("ev-docs",)),
    }
    assert observations[0].context.metric != observations[1].context.metric
    validator = ReaderReportValidator()
    accuracy_observation = next(
        item for item in observations if item.evidence_ids == ["ev-accuracy"]
    )
    assert validator._contains_unapproved_number(
        "Detectron2 documentation score was 85% on dataset beta.",
        packet=_observation_packet(accuracy, accuracy_observation),
        evidence_by_id={accuracy.id: accuracy},
        task_id=accuracy.task_id,
    )
    assert validator._contains_unapproved_number(
        "The plan targets 85% accuracy on dataset alpha.",
        packet=_observation_packet(accuracy, accuracy_observation),
        evidence_by_id={accuracy.id: accuracy},
        task_id=accuracy.task_id,
    )
