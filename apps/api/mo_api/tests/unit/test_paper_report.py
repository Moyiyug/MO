"""Paper chapter on the report snapshot. Offline slot pipeline, no model calls."""

import html

import pytest
from sqlmodel import Session, select

from mo_api.config import get_settings
from mo_api.models.paper import CardField, KeyNumber, PaperCard, PaperPick, PaperScoutResult, StepPaperLink
from mo_api.services.paper_render import render_papers_markdown
from mo_api.storage.paper_repository import PaperRepository
from mo_api.storage.tables import PaperScoutResultTable
from mo_api.tests.unit.test_mechanism_report import _shown_repo
from mo_api.tests.unit.test_slot_pipeline import SlotStages, _run

@pytest.fixture(autouse=True)
def _keep_all_chapters(monkeypatch):
    """Thin fixtures: keep every chapter so the chapter-order assertions stay meaningful."""
    monkeypatch.setattr("mo_api.services.slot_report.fold_thin_chapters", lambda plan: [])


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


def test_render_full_card() -> None:
    text = render_papers_markdown(_shown_result(), lambda value: str(value))
    assert text is not None
    assert "## 论文怎么说" in text
    assert "本次找到 1 篇达标论文（原始论文 1 篇、综述 0 篇、基准评测 0 篇、应用案例 0 篇）。" in text
    assert "论文来源暂不可用：Semantic Scholar。" in text
    assert "只找到 1 篇达标论文，没有为了凑数放宽标准。" in text
    assert "#### [原始论文] [Efficient and robust approximate nearest neighbor search using HNSW graphs](https://arxiv.org/abs/1603.09320)（只读到摘要）（2018，IEEE TPAMI）" in text
    assert "- 为什么选它：因为仓库引用了这篇论文" in text
    assert "- 解决什么问题：近邻搜索需要同时保住召回和速度 [ev-problem]" in text
    assert "- 方法：" not in text  # unverified field is left out, no placeholder
    assert "| recall@10 | 0.95 | — | SIFT1M, M=16 |" in text
    # a quote without a number repeats the field line above it, so it is left out (2026-10-23)
    assert "a navigable small world graph keeps long-range links" not in text.split("- 方法")[0]
    assert "#### 论文和代码对得上的地方" in text
    assert "hnswlib · search ← 论文：“searchBaseLayer scans the base layer”" in text
    assert "#### 没选的论文和原因（1）" in text
    assert "| Predatory venue | 刊物质量不够 |" in text


def test_render_unverified_hidden() -> None:
    result = _shown_result()
    text = render_papers_markdown(result, lambda value: str(value))
    assert text is not None
    assert "HIDDEN_METHOD_PROSE" not in text
    assert "未核对" not in text


def test_render_skipped_one_line() -> None:
    down = PaperScoutResult(status="skipped", skip_reason="论文来源暂不可用")
    assert render_papers_markdown(down, lambda value: str(value)) == "论文来源暂不可用，本次未做论文调研。"
    off = PaperScoutResult(status="skipped", skip_reason="未开启论文调研")
    assert render_papers_markdown(off, lambda value: str(value)) is None


def test_render_escapes_when_safe() -> None:
    result = _shown_result()
    result.cards[0].title = "<script>alert(1)</script>"
    text = render_papers_markdown(result, html.escape)
    assert text is not None
    assert "<script>" not in text
    assert "&lt;script&gt;" in text


@pytest.mark.asyncio
async def test_render_order_before_mechanism(engine, monkeypatch) -> None:
    _pin(monkeypatch, enabled=True)
    monkeypatch.setattr(get_settings(), "mechanism_explainer", True)

    def _list(self, task_id, plan_version):
        return [_shown_repo()]

    monkeypatch.setattr(
        "mo_api.storage.mechanism_repository.MechanismRepository.list_for_task",
        _list,
    )
    _save(engine, _shown_result(), fingerprint="fp-order")
    snapshot = await _run(engine, SlotStages(misbehave=False, language="zh", engine=engine))
    paper_at = snapshot.markdown.index("论文怎么说")
    mechanism_at = snapshot.markdown.index("它内部怎么运作")
    chapter_3 = snapshot.markdown.index("## 3.")
    chapter_4 = snapshot.markdown.index("## 4.")
    assert chapter_3 < paper_at < mechanism_at < chapter_4


def _shown_result() -> PaperScoutResult:
    return PaperScoutResult(
        status="partial",
        source_status={"openalex": "ok", "semantic_scholar": "unavailable"},
        picks=[
            PaperPick(
                paper_key="hnsw",
                role="original",
                repo_url="https://github.com/nmslib/hnswlib",
                score=0.9,
                reason="因为仓库引用了这篇论文",
                origin="repo_citation",
            )
        ],
        cards=[
            PaperCard(
                paper_key="hnsw",
                title="Efficient and robust approximate nearest neighbor search using HNSW graphs",
                year=2018,
                venue="IEEE TPAMI",
                url="https://arxiv.org/abs/1603.09320",
                fulltext_kind="abstract_only",
                status="extracted",
                problem=CardField(
                    text="近邻搜索需要同时保住召回和速度",
                    quote="nearest neighbor search must keep recall and speed",
                    section="abstract",
                    verified=True,
                ),
                method=CardField(
                    text="HIDDEN_METHOD_PROSE",
                    quote="not shown",
                    section="method",
                    verified=False,
                ),
                rationale=CardField(
                    text="层级图让搜索先走远边",
                    quote="a navigable small world graph keeps long-range links",
                    section="method",
                    verified=True,
                ),
                key_numbers=[
                    KeyNumber(
                        metric="recall@10",
                        value="0.95",
                        setting="SIFT1M, M=16",
                        quote="recall@10 was 0.95 on SIFT1M with M=16",
                        verified=True,
                    )
                ],
            )
        ],
        step_links=[
            StepPaperLink(
                repo_url="https://github.com/nmslib/hnswlib",
                step_id="search",
                paper_key="hnsw",
                matched_terms=["search", "layer"],
                quote="searchBaseLayer scans the base layer",
            )
        ],
        rejected_preview=[{"title": "Predatory venue", "reason_code": "low_quality_venue", "reason_zh": "刊物质量不够"}],
        evidence_index={"hnsw#card#problem": "ev-problem", "hnsw#card#rationale": "ev-rationale"},
    )


def test_reader_labels_replace_raw_evidence_ids():
    result = _shown_result()
    raw = render_papers_markdown(result, lambda value: str(value), {})
    assert "[ev-problem]" not in raw
    labeled = render_papers_markdown(result, lambda value: str(value), {"ev-problem": "E07"})
    assert "近邻搜索需要同时保住召回和速度 [E07]" in labeled
