"""Offline replay of the hybrid slot report flow (P1-27) with a fake gateway.

No network, no model: every "model" answer below is hand-written, including bad
ones (invented numbers, unknown library names, overclaims, missing slots).
"""

from __future__ import annotations

import re

import pytest
from sqlmodel import Session, select

from mo_api.config import get_settings
from mo_api.models.enums import OutputLanguage
from mo_api.models.reader_report import ClaimStanceResponse, SlotVerbalization
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.services.reader_report_pipeline import ReaderReportStageIdentity
from mo_api.storage.tables import ReportGenerationStageTable
from mo_api.tests.unit.test_reader_report_pipeline import (
    FakeStages,
    _pipeline,
    _seed_approved_context,
)

pytestmark = pytest.mark.write_first

@pytest.fixture(autouse=True)
def _keep_all_chapters(monkeypatch):
    """These fixtures carry one fact per chapter; folding thin chapters (P1) is covered in
    test_slot_report, so keep all eight chapters here to exercise the per-chapter paths."""
    monkeypatch.setattr("mo_api.services.slot_report.fold_thin_chapters", lambda plan: [])
    # Targeted rewrites use the notebook embedder directly, bypassing the shared
    # load_paper_embedder fixture. This offline replay must not download ONNX files.
    monkeypatch.setattr("mo_api.services.notebook_paper.embedder", lambda: None)


PAID = {"outline_candidate", "outline_repair", "section_verbalize", "section_verbalize_repair", "section_verbalize_repair_batch", "final_polish", "claim_stance_check",
        "method_comparison_table_fill", "method_comparison_table_translate"}


class SlotStages(FakeStages):
    """Writes each chapter from its slots; sometimes misbehaves on purpose."""

    def __init__(self, *, misbehave: bool = True, refute: str = "", **kwargs):
        super().__init__(**kwargs)
        self.misbehave = misbehave
        self.refute = refute
        self.payloads: dict[str, dict] = {}
        self.repair_payloads: dict[str, dict] = {}
        self.fail_chapters: set[str] = set()
        self.bad_repair = False
        self.stance_payloads: list[dict] = []

    def identity(self, stage_name: str) -> ReaderReportStageIdentity:
        paid = stage_name in PAID
        return ReaderReportStageIdentity(
            logical_route=f"route:{stage_name}",
            prompt_version="fake-v1" if paid else "deterministic-v1",
            model_profile_id="fake-profile" if paid else "deterministic",
            paid=paid,
        )

    async def repair_slots_batch(self, payload):
        from mo_api.models.reader_report import SlotRepairBatch

        self._called("repair_batch")
        chapters = []
        for chapter in payload["chapters"]:
            key = chapter["section_key"]
            self._called(f"repair:{key}")
            self.repair_payloads[key] = chapter
            if self.bad_repair:
                sentences = [{"text": s["statement"].rstrip("。") + "，快 99 倍。", "slot_ids": [s["slot_id"]]}
                             for s in chapter["body_slots"]]
            else:
                sentences = [{"text": "改写后：" + s["statement"], "slot_ids": [s["slot_id"]]}
                             for s in chapter["body_slots"]]
            chapters.append({"section_key": key, "sentences": sentences})
        return SlotRepairBatch.model_validate({"chapters": chapters})

    async def verbalize_section(self, payload, *, stage_name="section_verbalize"):
        key = payload["section_key"]
        if stage_name == "section_verbalize_repair":
            self._called(f"repair:{key}")
            self.repair_payloads[key] = payload
            if self.bad_repair:
                return SlotVerbalization.model_validate({"lead": [], "paragraphs": [{"sentences": [
                    {"text": s["statement"].rstrip("。") + "，快 99 倍。", "slot_ids": [s["slot_id"]]}
                    for s in payload["body_slots"]]}]})
            return SlotVerbalization.model_validate({"lead": [], "paragraphs": [{"sentences": [
                {"text": "改写后：" + s["statement"], "slot_ids": [s["slot_id"]]} for s in payload["body_slots"]]}]})
        self._called(f"verbalize:{key}")
        self.payloads[key] = payload
        if key in self.fail_chapters:
            from mo_api.services.reader_report_llm import ReaderReportStageError

            raise ReaderReportStageError("unusable JSON")
        sentences = []
        for index, slot in enumerate(payload["body_slots"]):
            if slot["kind"] == "explain":
                sentences.append({"text": "换句话说，这一点决定了读者该先看哪里。", "slot_ids": [slot["slot_id"]]})
                continue
            text = "通俗地说：" + slot["statement"]
            if self.misbehave and index == 0:
                text = slot["statement"].rstrip("。") + "，比 FAISS 快 37 倍。"  # invented number + name
            sentences.append({"text": text, "slot_ids": [slot["slot_id"]]})
        if self.misbehave and payload["body_slots"]:
            sentences.append({"text": "这证明了它在所有场景都更好。", "slot_ids": []})  # overclaim
        lead = [{"text": "先说这一章要解决什么问题。", "slot_ids": []}]
        return SlotVerbalization.model_validate({"lead": lead, "paragraphs": [{"sentences": sentences}]})

    async def judge_claim_stance(self, payload):
        self._called("stance")
        self.stance_payloads.append(payload)
        return ClaimStanceResponse.model_validate({
            "judgments": [
                {"pair_index": pair["pair_index"],
                 "label": "refutes" if self.refute and self.refute in pair["claim"] else "supports",
                 "confidence": 0.9}
                for pair in payload["pairs"]
            ]
        })


@pytest.fixture
def slot_flow(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "report_flow", "slot")
    monkeypatch.setattr(settings, "report_slot_verbalize", "llm")
    monkeypatch.setattr(settings, "report_slot_max_calls", 14)
    return settings


def _paid_rows(engine):
    with Session(engine) as session:
        return [r for r in session.exec(select(ReportGenerationStageTable)).all() if r.stage_name in PAID]


def _body(md: str) -> str:
    """Report text without the evidence-reference tokens ([E01]) and links."""
    md = re.sub(r"\[E\d+\]", "", md)
    return re.sub(r"\(/tasks/[^)]*\)", "", md)


async def _run(engine, stages, **kwargs):
    """First run seeds the task; later runs re-read the SAME stored artifacts (like production)."""
    with Session(engine) as session:
        if not kwargs.pop("seeded", False):
            _seed_approved_context(session, language=OutputLanguage.ZH)
            return await _pipeline(session, stages, **kwargs).generate("t1")
        from mo_api.services.reader_report_pipeline import ReaderReadyReportPipeline
        from mo_api.services.report_context import ReportContextService
        from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
        from mo_api.tests.unit.test_reader_report_pipeline import _PassValidator

        pipeline = ReaderReadyReportPipeline(
            session,
            context=ReportContextService(session).build("t1"),
            artifacts=ResearchArtifactRepository(session).list_latest_set("t1"),
            stages=stages,
            validator=_PassValidator(),
            **kwargs,
        )
        return await pipeline.generate("t1")


@pytest.mark.asyncio
async def test_slot_flow_is_bounded_and_rejects_bad_model_sentences(engine, slot_flow, caplog):
    stages = SlotStages(language="zh", engine=engine)
    with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
        snapshot = await _run(engine, stages)
    calls = stages.call_counts
    verbalized = sum(v for k, v in calls.items() if k.startswith("verbalize:"))
    assert 1 <= verbalized <= len(CANONICAL_SECTION_KEYS) - 1  # limitations chapter is pure template
    assert calls["stance"] <= 1
    assert not any(k.startswith(("cited:", "section:")) for k in calls)
    assert "grounding" not in calls and "editor" not in calls and "pedagogy" not in calls
    paid = _paid_rows(engine)
    assert len(paid) <= get_settings().report_slot_max_calls
    usage = snapshot.provenance.usage_summary
    assert usage["call_cap"] == 14 and usage["paid_calls"] <= 14
    md = _body(snapshot.markdown)
    # invented number / unknown library / overclaim never reach the reader
    assert "37" not in md and "FAISS" not in md and "证明了" not in md
    # boilerplate repeated by the model across chapters is published at most once
    assert md.count("先说这一章要解决什么问题") <= 1
    assert "未说明" not in md and "待核实" not in md
    trace = snapshot.provenance.slot_trace
    assert trace["flow"] == "slot" and trace["llm_sentences"] >= 1
    assert any(item["reason"].startswith("number") for item in trace["sentences"])
    # conclusion status: one value everywhere
    status_zh = {"supported": "证据支持", "conditional": "有条件成立", "insufficient": "无法下结论"}
    status = getattr(snapshot.conclusion_status, "value", snapshot.conclusion_status)
    assert trace["conclusion_status"] == status
    assert (f"结论状态：{status_zh[status]}" in snapshot.markdown) == (status == "insufficient")
    assert not any(other in snapshot.markdown for key, other in status_zh.items() if key != status)
    assert any("REPORT_SLOT " in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_template_mode_makes_no_report_model_calls(engine, slot_flow, monkeypatch):
    monkeypatch.setattr(slot_flow, "report_slot_verbalize", "template")
    stages = SlotStages(language="zh", engine=engine)
    snapshot = await _run(engine, stages)
    assert not any(k.startswith("verbalize:") for k in stages.call_counts)
    assert "stance" not in stages.call_counts
    assert snapshot.provenance.slot_trace["llm_sentences"] == 0
    assert snapshot.markdown.count("##") >= len(CANONICAL_SECTION_KEYS)


@pytest.mark.asyncio
async def test_call_cap_falls_back_to_templates_instead_of_failing(engine, slot_flow, monkeypatch):
    monkeypatch.setattr(slot_flow, "report_slot_max_calls", 2)
    stages = SlotStages(language="zh", engine=engine)
    snapshot = await _run(engine, stages)
    assert len(_paid_rows(engine)) <= 2
    assert snapshot.provenance.slot_trace["fallback_chapters"]
    assert "37" not in _body(snapshot.markdown)


@pytest.mark.asyncio
async def test_retry_and_section_regenerate_reuse_cached_chapters(engine, slot_flow):
    first = SlotStages(language="zh", engine=engine)
    await _run(engine, first)
    written = {k for k in first.call_counts if k.startswith("verbalize:")}
    assert "verbalize:research_landscape" in written

    again = SlotStages(language="zh", engine=engine)
    await _run(engine, again, seeded=True, operation_key="t1:reader-ready:retry")
    assert not any(k.startswith("verbalize:") for k in again.call_counts)  # all cached

    regen = SlotStages(language="zh", engine=engine)
    snapshot = await _run(engine, regen, seeded=True, operation_key="t1:reader-ready:regen",
                          target_section="research_landscape", feedback="更通俗一些")
    assert {k for k in regen.call_counts if k.startswith("verbalize:")} == {"verbalize:research_landscape"}
    assert regen.payloads["research_landscape"]["regenerate"]["feedback"] == "更通俗一些"
    assert snapshot.provenance.slot_trace["flow"] == "slot"


@pytest.mark.asyncio
async def test_progress_rows_use_registered_step_names(engine, slot_flow):
    from mo_api.services.report_progress import _STAGE_PHASE

    await _run(engine, SlotStages(language="zh", engine=engine))
    with Session(engine) as session:
        names = {row.stage_name for row in session.exec(select(ReportGenerationStageTable)).all()}
    assert {"slot_build", "section_verbalize"} <= names
    unknown = {n for n in names if n not in _STAGE_PHASE and n not in {"evidence_packet"}}
    assert not unknown, unknown


@pytest.mark.asyncio
async def test_failing_sentences_get_one_feedback_round_then_template_per_sentence(engine, slot_flow):
    stages = SlotStages(language="zh", engine=engine)
    snapshot = await _run(engine, stages)
    calls = stages.call_counts
    assert all(v == 1 for k, v in calls.items() if k.startswith("repair:"))  # max one round per chapter
    assert calls.get("repair_batch") == 1  # one batched call for all chapters
    assert any(k.startswith("repair:") for k in calls)
    # only the failing slots go back, with the reason in plain words
    for key, payload in stages.repair_payloads.items():
        assert len(payload["body_slots"]) < len(stages.payloads[key]["body_slots"]) or len(stages.payloads[key]["body_slots"]) == 1
        assert payload["repair"] and all(item["problem"] for item in payload["repair"])
    md = _body(snapshot.markdown)
    assert "37" not in md and "改写后" in md
    trace = snapshot.provenance.slot_trace
    assert not trace["fallback_chapters"]
    assert len(_paid_rows(engine)) <= get_settings().report_slot_max_calls


@pytest.mark.asyncio
async def test_bad_repair_falls_back_per_sentence_not_per_chapter(engine, slot_flow):
    stages = SlotStages(language="zh", engine=engine)
    stages.bad_repair = True
    snapshot = await _run(engine, stages)
    md = _body(snapshot.markdown)
    assert "99" not in md and "37" not in md
    trace = snapshot.provenance.slot_trace
    assert not trace["fallback_chapters"]
    assert trace["llm_sentences"] > 0  # the good sentences of every chapter survive


@pytest.mark.asyncio
async def test_unusable_chapter_answer_is_rewritten_slot_by_slot(engine, slot_flow, caplog):
    stages = SlotStages(language="zh", engine=engine, misbehave=False)
    stages.fail_chapters = {"research_landscape"}
    with caplog.at_level("WARNING", logger="mo_api.services.reader_report_pipeline"):
        snapshot = await _run(engine, stages)
    assert stages.call_counts.get("repair:research_landscape") == 1
    assert "research_landscape" not in snapshot.provenance.slot_trace["fallback_chapters"]
    assert "REPORT_SLOT_VERBALIZE_FAILED" in caplog.text
