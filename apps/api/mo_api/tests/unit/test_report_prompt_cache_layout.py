"""Outline request layout keeps a byte-stable prefix across re-plans (DeepSeek prefix cache)."""

from __future__ import annotations

import json
from datetime import timedelta

from mo_api.models.enums import EvidenceStrength, SourceType
from mo_api.models.evidence import EvidenceItem
from mo_api.services.reader_report_prompts import (
    build_outline_messages,
    outline_stage_fingerprint_text,
    sent_prompt_text,
)
from mo_api.tests.unit.test_reader_report_outline import NOW, _context


def _evidence(eid: str, minutes: int) -> EvidenceItem:
    return EvidenceItem(
        id=eid,
        task_id="task-1",
        source_type=SourceType.REPO_FILE,
        source_uri="https://github.com/example/repo-a/blob/main/a.py",
        locator="a.py:1",
        quote_or_summary=f"evidence {eid} " * 20,
        strength=EvidenceStrength.MEDIUM,
        created_at=NOW + timedelta(minutes=minutes),
    )


ARTIFACTS = [{"artifact_type": "research_brief", "claims": [], "version": 1}]


def _data(text: str) -> dict:
    start = text.index("<untrusted_source_data>\n") + len("<untrusted_source_data>\n")
    return json.loads(text[start: text.rindex("\n</untrusted_source_data>")])


def _payload(request) -> dict:
    return _data(request.messages[1]["content"])


def test_outline_layout_is_a_reordering_of_the_sorted_payload():
    context = _context(evidence_items=[_evidence("ff", 0), _evidence("aa", 5)])
    request = build_outline_messages(context, ARTIFACTS, attempt=1)
    legacy = outline_stage_fingerprint_text(context, ARTIFACTS, attempt=1)
    sent = sent_prompt_text(request)
    assert sent != legacy
    legacy_payload = _data(legacy)
    payload = _payload(request)
    assert payload["context"]["evidence"] != legacy_payload["context"]["evidence"]  # creation order
    payload["context"]["evidence"] = sorted(payload["context"]["evidence"], key=lambda e: e["id"])
    assert payload == legacy_payload
    assert [e["id"] for e in _payload(request)["context"]["evidence"]] == ["ff", "aa"]
    assert list(_payload(request)) == ["context", "artifact_summaries", "attempt", "retry_feedback"]
    assert list(_payload(request)["context"])[:2] == ["fingerprint_version", "task"]


def test_new_evidence_and_artifact_versions_keep_the_earlier_prefix():
    before = _context(evidence_items=[_evidence("ff", 0), _evidence("aa", 5)])
    after = _context(evidence_items=[_evidence("ff", 0), _evidence("aa", 5), _evidence("00", 9)])
    first = sent_prompt_text(build_outline_messages(before, ARTIFACTS))
    bumped = [{**ARTIFACTS[0], "version": 2}]
    second = sent_prompt_text(build_outline_messages(after, bumped, attempt=2, retry_feedback=["x"]))
    common = 0
    while common < min(len(first), len(second)) and first[common] == second[common]:
        common += 1
    # everything up to the end of the old evidence list is shared
    assert '"id":"aa"' in first[:common]
    assert first[common:].startswith(",") or second[common:].startswith(",")
    assert common > len(first) * 0.8
