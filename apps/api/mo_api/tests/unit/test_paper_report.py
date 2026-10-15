"""Paper chapter on the report snapshot. Offline slot pipeline, no model calls."""

import pytest
from sqlmodel import Session, select

from mo_api.config import get_settings
from mo_api.models.paper import PaperPick, PaperScoutResult
from mo_api.storage.paper_repository import PaperRepository
from mo_api.storage.tables import PaperScoutResultTable
from mo_api.tests.unit.test_slot_pipeline import SlotStages, _run

MARKER = "因为仓库引用了这篇论文"


def _pin(monkeypatch, *, enabled: bool):
    settings = get_settings()
    monkeypatch.setattr(settings, "report_flow", "slot")
    monkeypatch.setattr(settings, "report_slot_verbalize", "llm")
    monkeypatch.setattr(settings, "report_slot_max_calls", 14)
    monkeypatch.setattr(settings, "report_reader_contract_mode", "legacy")
    monkeypatch.setattr(settings, "mechanism_explainer", False)
    monkeypatch.setattr(settings, "paper_scout", enabled)
    return settings


def _scout(reason: str = MARKER) -> PaperScoutResult:
    return PaperScoutResult(
        status="partial",
        picks=[
            PaperPick(
                paper_key="k1",
                role="original",
                repo_url="https://github.com/owner/method-a",
                score=0.9,
                reason=reason,
                origin="repo_citation",
            )
        ],
    )


def _save(engine, result: PaperScoutResult, fingerprint: str = "fp-papers") -> None:
    PaperRepository(engine).save_result("t1", 1, fingerprint, result)


@pytest.mark.asyncio
async def test_snapshot_includes_papers_when_enabled(engine, monkeypatch) -> None:
    _pin(monkeypatch, enabled=True)
    _save(engine, _scout())
    snapshot = await _run(engine, SlotStages(misbehave=False, language="zh", engine=engine))
    assert snapshot.papers is not None
    assert snapshot.papers.picks[0].reason == MARKER
    assert snapshot.provenance.usage_summary["papers"]["picks"][0]["reason"] == MARKER


@pytest.mark.asyncio
async def test_snapshot_none_when_disabled(engine, monkeypatch) -> None:
    _pin(monkeypatch, enabled=False)
    _save(engine, _scout())
    snapshot = await _run(engine, SlotStages(misbehave=False, language="zh", engine=engine))
    assert snapshot.papers is None
    assert "papers" not in (snapshot.provenance.usage_summary or {})
    assert "论文怎么说" not in snapshot.markdown


@pytest.mark.asyncio
async def test_single_section_regen_keeps_previous_papers(engine, monkeypatch) -> None:
    settings = _pin(monkeypatch, enabled=True)
    _save(engine, _scout("第一版论文"))
    first = await _run(engine, SlotStages(misbehave=False, language="zh", engine=engine))
    assert first.papers is not None
    assert first.papers.picks[0].reason == "第一版论文"

    monkeypatch.setattr(settings, "paper_scout", False)
    with Session(engine) as session:
        row = session.exec(select(PaperScoutResultTable)).first()
        assert row is not None
        session.delete(row)
        session.commit()

    regen = await _run(
        engine,
        SlotStages(misbehave=False, language="zh", engine=engine),
        seeded=True,
        operation_key="t1:reader-ready:paper-regen",
        target_section="research_landscape",
        feedback="更通俗一些",
    )
    assert regen.papers is not None
    assert regen.papers.picks[0].reason == "第一版论文"
