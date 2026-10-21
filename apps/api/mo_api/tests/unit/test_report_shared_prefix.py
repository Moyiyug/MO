"""All report stages of one generation are sent behind one byte-identical system message
(preamble + research dossier); the stage prompt follows it (DeepSeek prefix caching)."""

from __future__ import annotations

import json
import re

from mo_api.services import reader_report_prompts as rp

CONTEXT = {
    "task": {"goal": "调研 hnswlib", "repo_urls": ["https://github.com/nmslib/hnswlib"]},
    "plan_version": 1,
    "evidence": [{"id": "e1", "text": "M=16 recall 0.95"}, {"id": "e2", "text": "ef=100"}],
}


def _payload(user_content: str):
    body = re.search(r"<untrusted_source_data>\n(.*)\n</untrusted_source_data>", user_content, re.S)
    return json.loads(body.group(1))


def test_unbound_requests_are_sent_unchanged() -> None:
    request = rp.build_outline_messages(CONTEXT, [])
    assert rp.with_shared_prefix(request.messages) is request.messages


def test_every_stage_starts_with_the_same_dossier_message() -> None:
    outline = rp.build_outline_messages(CONTEXT, [{"artifact_type": "decision_memo", "version": 3}])
    section = rp.build_section_slots_messages({"section_key": "conclusion", "body_slots": []})
    stance = rp.build_claim_stance_messages({"pairs": []})
    with rp.shared_report_prefix(CONTEXT):
        sent = [rp.with_shared_prefix(r.messages) for r in (outline, section, stance)]
    firsts = {json.dumps(messages[0], ensure_ascii=False) for messages in sent}
    assert len(firsts) == 1
    first = sent[0][0]
    assert first["role"] == "system" and first["content"].startswith(rp.SHARED_PREAMBLE)
    assert rp.shared_dossier_text(CONTEXT) in first["content"]
    for request, messages in zip((outline, section, stance), sent):
        # stage prompt is the second system message, stage data last
        assert messages[1] == request.messages[0]
        assert messages[-1]["role"] == "user"
        assert len(messages) == len(request.messages) + 1


def test_outline_references_the_dossier_instead_of_repeating_it() -> None:
    outline = rp.build_outline_messages(CONTEXT, [{"artifact_type": "decision_memo"}], attempt=2)
    with rp.shared_report_prefix(CONTEXT):
        sent = rp.with_shared_prefix(outline.messages)
    dossier = rp.shared_dossier_text(CONTEXT)
    assert dossier not in sent[-1]["content"]
    payload = _payload(sent[-1]["content"])
    assert payload["context"] == rp.SHARED_DOSSIER_REF
    assert payload["attempt"] == 2 and payload["artifact_summaries"] == [{"artifact_type": "decision_memo"}]
    # the stage-cache identity is computed from the stage request alone and is unchanged
    assert rp.sent_prompt_text(outline) == rp.sent_prompt_text(rp.build_outline_messages(
        CONTEXT, [{"artifact_type": "decision_memo"}], attempt=2))


def test_new_evidence_only_changes_the_dossier_tail() -> None:
    before = rp.shared_dossier_text(CONTEXT)
    grown = dict(CONTEXT, evidence=[*CONTEXT["evidence"], {"id": "e3", "text": "new paper"}])
    after = rp.shared_dossier_text(grown)
    common = len(before) - len(before.split('"evidence":', 1)[1]) + len('"evidence":')
    assert after[:common] == before[:common]


def test_switch_off_restores_the_old_layout(monkeypatch) -> None:
    from mo_api import config

    settings = config.get_settings()
    monkeypatch.setattr(settings, "report_shared_prefix", False)
    request = rp.build_section_slots_messages({"section_key": "conclusion"})
    with rp.shared_report_prefix(CONTEXT):
        assert rp.with_shared_prefix(request.messages) is request.messages


def test_oversized_dossier_falls_back_to_the_old_layout(monkeypatch) -> None:
    monkeypatch.setattr(rp, "MAX_SHARED_DOSSIER_CHARS", 10)
    request = rp.build_section_slots_messages({"section_key": "conclusion"})
    with rp.shared_report_prefix(CONTEXT):
        assert rp.with_shared_prefix(request.messages) is request.messages
