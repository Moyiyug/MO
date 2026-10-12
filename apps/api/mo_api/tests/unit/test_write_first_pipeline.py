"""Offline end-to-end replay of the write_first report flow with a fake gateway.

Asserts the whole flow publishes, the number of paid calls is bounded, a retry
re-uses every completed stage (zero new paid calls), and unsupported sentences
are removed/marked rather than triggering rewrites.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, select

from mo_api.models.enums import OutputLanguage
from mo_api.models.reader_report import ClaimStanceResponse, NarrativeSectionCited
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS
from mo_api.services.reader_report_pipeline import ReaderReportPipelineError, ReaderReportStageIdentity
from mo_api.storage.tables import ReportGenerationStageTable
from mo_api.tests.unit.test_reader_report_pipeline import (
    FakeStages,
    _pipeline,
    _seed_approved_context,
)

pytestmark = pytest.mark.write_first

PAID = {"outline_candidate", "outline_repair", "section_write_cited", "claim_stance_check",
        "method_comparison_table_fill", "method_comparison_table_translate"}


class WriteFirstStages(FakeStages):
    def __init__(self, *, refute: str = "可疑", **kwargs):
        super().__init__(**kwargs)
        self.refute = refute
        self.stance_payloads: list[dict] = []

    def identity(self, stage_name: str) -> ReaderReportStageIdentity:
        paid = stage_name in PAID
        return ReaderReportStageIdentity(
            logical_route=f"route:{stage_name}",
            prompt_version="fake-v1" if paid else "deterministic-v1",
            model_profile_id="fake-profile" if paid else "deterministic",
            paid=paid,
        )

    async def write_section_cited(self, outline, packet, *, catalog):
        key = packet.section_key
        self._called(f"cited:{key}")
        ref = catalog[0]["ref"] if catalog else "E1"
        return NarrativeSectionCited.model_validate({
            "section_key": key,
            "title": f"{key} 标题",
            "lead": f"{key} 的核心结论有资料支持[{ref}]。",
            "paragraphs": [
                {"anchor": "p1", "text": f"{key} 第一段给出有依据的事实[{ref}]。可以把它想成一张地图[T]。"},
                {"anchor": "p2", "text": f"这是一句在每章都重复出现的套话[{ref}]。{key} 中有一句可疑的说法[{ref}]。"},
                {"anchor": "p3", "text": f"{key} 第三段还有一句没有引用的话。"},
            ],
            "limitations": ["现有资料没有给出硬件信息。"],
            "key_takeaway": f"{key} 的要点。",
            "glossary": [{"term": "召回率", "definition": "找回真正近邻的比例。"}],
        })

    async def judge_claim_stance(self, payload):
        self._called("stance")
        self.stance_payloads.append(payload)
        return ClaimStanceResponse.model_validate({
            "judgments": [
                {"pair_index": pair["pair_index"],
                 "label": "refutes" if self.refute in pair["claim"] else "supports",
                 "confidence": 0.9}
                for pair in payload["pairs"]
            ]
        })


def _paid_rows(engine):
    with Session(engine) as session:
        return [
            row for row in session.exec(select(ReportGenerationStageTable)).all()
            if row.stage_name in PAID
        ]


@pytest.mark.asyncio
async def test_write_first_end_to_end_is_bounded_and_publishes(engine, caplog):
    stages = WriteFirstStages(language="zh", engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session, language=OutputLanguage.ZH)
        with caplog.at_level("INFO", logger="mo_api.services.reader_report_pipeline"):
            snapshot = await _pipeline(session, stages).generate("t1")

    calls = stages.call_counts
    assert calls["outline"] == 1
    assert sum(v for k, v in calls.items() if k.startswith("cited:")) == len(CANONICAL_SECTION_KEYS)
    assert calls["stance"] == 1  # one batched verification pass
    assert not any(k.startswith("section:") for k in calls)  # no legacy section rewrites
    assert "grounding" not in calls and "pedagogy" not in calls and "editor" not in calls
    paid = _paid_rows(engine)
    assert len(paid) <= 1 + 1 + 1 + len(CANONICAL_SECTION_KEYS) + 1  # outline, table x2, sections, stance

    from mo_api.storage.report_v3_repository import ReportQualityEvaluationRepository
    with Session(engine) as s2:
        ev = ReportQualityEvaluationRepository(s2).get_for_snapshot(snapshot.id)
    # This seed's artifacts miss a run log / decision fields (artifact rules outside the
    # report text); nothing in the written report itself may block.
    assert set(ev.blocking_issue_codes) <= {"REPRODUCTION_RUN_LOG_REQUIRED", "DECISION_FIELD_REQUIRED"}
    md = snapshot.markdown
    assert any(
        "REPORT_WRITE_FIRST " in r.getMessage() and "level=reader_ready" in r.getMessage()
        for r in caplog.records
    )
    assert "速读" in md and "术语表" in md and "关键要点" in md
    assert "可疑" not in md  # refuted sentences are dropped, never rewritten
    assert md.count("这是一句在每章都重复出现的套话") <= 1  # dedupe across chapters
    import re

    assert not re.search(r"\[E[1-9]\d*\]", md) and "[T]" not in md  # table refs like [E01] are reader refs
    assert "待核实" in md  # uncited claims stay visible but marked
    usage = snapshot.provenance.usage_summary
    assert usage is not None and usage["call_cap"] >= usage["paid_calls"] >= 1
    assert any("REPORT_WRITE_FIRST " in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_write_first_retry_pays_only_for_missing_stages(engine, monkeypatch):
    """A run that stops half-way (here: the hard call cap) is resumed; completed
    outline/section stages are reused from the stage table, never paid again."""
    from mo_api.config import get_settings
    from mo_api.services.reader_report_pipeline import ReaderReadyReportPipeline
    from mo_api.services.report_context import ReportContextService
    from mo_api.storage.research_artifact_repository import ResearchArtifactRepository
    from mo_api.tests.unit.test_reader_report_pipeline import _PassValidator

    monkeypatch.setattr(get_settings(), "report_write_first_max_calls", 5)
    first = WriteFirstStages(language="zh", engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session, language=OutputLanguage.ZH)
        with pytest.raises(ReaderReportPipelineError):
            await _pipeline(session, first).generate("t1")
    written_first = {k for k in first.call_counts if k.startswith("cited:")}
    assert 0 < len(written_first) < len(CANONICAL_SECTION_KEYS)

    monkeypatch.setattr(get_settings(), "report_write_first_max_calls", 16)
    second = WriteFirstStages(language="zh", engine=engine)
    with Session(engine) as session:
        pipeline = ReaderReadyReportPipeline(
            session,
            context=ReportContextService(session).build("t1"),
            artifacts=ResearchArtifactRepository(session).list_latest_set("t1"),
            operation_key="t1:reader-ready:test",
            stages=second,
            validator=_PassValidator(),
        )
        await pipeline.generate("t1")
    written_second = {k for k in second.call_counts if k.startswith("cited:")}
    assert "outline" not in second.call_counts
    assert written_first.isdisjoint(written_second)
    assert len(written_first) + len(written_second) == len(CANONICAL_SECTION_KEYS)
    assert second.call_counts["stance"] == 1


@pytest.mark.asyncio
async def test_write_first_call_cap_is_hard(engine, monkeypatch):
    from mo_api.config import get_settings

    monkeypatch.setattr(get_settings(), "report_write_first_max_calls", 4)
    stages = WriteFirstStages(language="zh", engine=engine)
    with Session(engine) as session:
        _seed_approved_context(session, language=OutputLanguage.ZH)
        with pytest.raises(ReaderReportPipelineError):
            await _pipeline(session, stages).generate("t1")
    assert sum(v for k, v in stages.call_counts.items() if k.startswith("cited:")) <= 4
