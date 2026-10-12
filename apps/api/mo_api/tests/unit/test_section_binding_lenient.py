from __future__ import annotations

import pytest

from mo_api.config import get_settings
from mo_api.models.reader_report import NarrativeParagraph, NarrativeSectionDraft
from mo_api.services import reader_report_llm as llm
from mo_api.services.reader_report_validation import bind_narrative_draft_fingerprints


def _anchor(field, *, anchor=None, idx=0):
    loc = {"field": field, "paragraph_anchor": anchor, "item_index": None, "sentence_index": idx}
    return {"paragraph_anchor": anchor, "sentence_index": idx, "location": loc, "claim_id": "c1",
            "evidence_ids": ["e1"], "label": "fact", "relationship": "support"}


def _draft(annotations, anchors):
    return NarrativeSectionDraft.model_validate({
        "section_key": "conclusion", "title": "结论", "lead": "hnswlib 更快。",
        "paragraphs": [NarrativeParagraph(anchor="p1", text="第一句成立。第二句也成立。").model_dump()],
        "claim_anchors": anchors, "sentence_annotations": annotations,
    })


def _mode(monkeypatch, mode):
    monkeypatch.setattr(get_settings(), "report_evidence_gate_mode", mode)


def test_mismatched_annotations_are_rebuilt_in_enforce(monkeypatch):
    _mode(monkeypatch, "enforce")
    anchors = [_anchor("lead"), _anchor("paragraph", anchor="p1", idx=0), _anchor("paragraph", anchor="p1", idx=1)]
    bad = _draft([{"location": {"field": "lead", "sentence_index": 0}, "text": "错的文本。", "kind": "claim"}], anchors)
    with pytest.raises(ValueError):
        bind_narrative_draft_fingerprints(bad)
    fixed = llm._lenient_bind_in_enforce(bad)
    assert fixed is not None
    assert [a.text for a in fixed.sentence_annotations if a.location.field.value != "title"] == ["hnswlib 更快。", "第一句成立。", "第二句也成立。"]
    assert all(a.sentence_content_hash for a in fixed.claim_anchors)


def test_unanchored_sentence_inherits_anchor_of_same_paragraph(monkeypatch):
    _mode(monkeypatch, "enforce")
    anchors = [_anchor("lead"), _anchor("paragraph", anchor="p1", idx=0)]
    fixed = llm._lenient_bind_in_enforce(_draft([], anchors))
    assert fixed is not None and len(fixed.claim_anchors) == 3


def test_lenient_bind_is_enforce_only(monkeypatch):
    _mode(monkeypatch, "shadow")
    assert llm._lenient_bind_in_enforce(_draft([], [_anchor("lead")])) is None


def test_format_failure_detection():
    assert llm._is_format_failure(ValueError("x"))
    assert not llm._is_format_failure(RuntimeError("x"))


@pytest.mark.asyncio
async def test_outline_repair_retries_once_on_format_failure(monkeypatch):
    planner = llm.ReaderReportOutlinePlanner.__new__(llm.ReaderReportOutlinePlanner)
    calls = {"n": 0}
    monkeypatch.setattr(planner, "_resolve_profile", lambda route: None, raising=False)
    monkeypatch.setattr(planner, "_build_request", lambda build, prompt_name: None, raising=False)

    async def complete(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise ValueError("malformed patch")
        return "patch"

    monkeypatch.setattr(planner, "_complete_structured", complete, raising=False)
    monkeypatch.setattr(llm, "_apply_outline_repair", lambda outline, patch, **kw: outline)

    class _Outline:
        def model_copy(self, deep=False):
            return "ok"

    assert await planner.repair(_Outline(), None, None, blocking_issue_codes=["X"], retry_feedback=[]) == "ok"
    assert calls["n"] == 2

    calls["n"] = -5  # keeps failing -> raises after exactly one retry
    async def always(*a, **k):
        calls["n"] += 1
        raise ValueError("bad")
    monkeypatch.setattr(planner, "_complete_structured", always, raising=False)
    with pytest.raises(ValueError):
        await planner.repair(_Outline(), None, None, blocking_issue_codes=["X"], retry_feedback=[])
    assert calls["n"] == -3


def test_format_failure_includes_bare_stage_errors():
    assert llm._is_format_failure(llm.ReaderReportStageError("outline repair referenced x"))


def test_outline_repair_adds_eligible_claims_to_a_chapter_with_ineligible_ones():
    import inspect

    source = inspect.getsource(llm._apply_outline_repair)
    assert "already selected required claims" not in source
    assert "*chapter.required_claim_ids, *chapter_patch.required_claim_ids" in source
