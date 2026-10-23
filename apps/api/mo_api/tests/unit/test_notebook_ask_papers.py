"""ask_papers: PDF repair, figure/table items, citation mapping, caps and fallback."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from mo_api.services import notebook_ask_papers as ap
from mo_api.services import notebook_paper as npp


def test_repair_pages_fixes_hyphenation_and_kerning_splits() -> None:
    pages = [
        "Hierarchical graphs. A co mparison of Hi- erarchical NSW shows an ad-\nvantage. The numb er of layers.",
        "comparison comparison number number advantage the the the the. t he index i ndex. SEARCH-LA YER and SEARCH-LAYER.",
        "a header-only build; in to the graph; into into; multi-layer graphs. in in in in to to to to.",
    ]
    out = "\n".join(npp.repair_pages(pages))
    for good in ("comparison of Hierarchical", "advantage", "number of", "the index index", "SEARCH-LAYER and", "header-only", "multi-layer"):
        assert good in out, good
    assert "in to the" in out  # both fragments are common words: left alone
    assert len(npp.repair_pages(pages)) == 3


def test_figures_and_tables_are_separate_items() -> None:
    paper = npp.PaperText("t", [
        "Body text mentions Fig. 5 for 1-NN search.\nFig. 3. Plots for query time vs mL parameter\nfor 10M random vectors.\nMore body.",
        "TABLE 3.\nParameters for comparison between HNSW and Faiss\nAlgorithm Build time Peak memory\nHierarchical NSW 5.6 hours 64 Gb M=16\nFaiss 12 hours 30 Gb\n",
    ], True, [])
    items = npp.figures_and_tables(paper)
    kinds = {(i["kind"], i["label"], i["page"]) for i in items}
    assert ("paper_figure", "Fig. 3", 1) in kinds and ("paper_table", "Table 3", 2) in kinds
    assert not any(i["label"] == "Fig. 5" for i in items)  # in-text mention, not a caption
    table = next(i for i in items if i["kind"] == "paper_table")
    assert "5.6 hours 64 Gb" in table["text"] and "Faiss 12 hours" in table["text"]
    chunks, _tree = npp.build_chunks(paper, title="t", authors=[], year="", paper_key="k")
    assert [c.meta["section"] for c in chunks][-2:] == ["paper_figure", "paper_table"]


def test_bracket_citations_remap_passages_to_quoting_chunk() -> None:
    text = ap.bracket_citations("结论（S1.30, S1.12）。另一句 (S1.40)", {"S1.30": "S1.31"})
    assert text == "结论[S1.31][S1.12]。另一句 [S1.40]"


def test_passages_merge_adjacent_chunks_and_pick_quote_part() -> None:
    row = SimpleNamespace(id="src", ordinal=2, title="HNSW")
    mk = lambda i, t, h="4 ALG", sec="paper_text", p=5: SimpleNamespace(id=f"c{i}", source_id="src", chunk_index=i, text=t, meta={"section": sec, "heading": h, "page": p})  # noqa: E731
    items = ap.passages([mk(4, "alpha beta"), mk(5, "the heuristic examines candidates"), mk(9, "Fig. 7. x", "Fig. 7", "paper_figure")], [row])
    assert [p["name"] for p in items] == ["S2.5", "S2.10"]
    assert ap._part_for_quote(items[0], "The heuristic examines candidates")["ref"] == "S2.6"


def test_cost_estimate_scales_with_passages() -> None:
    one = [{"text": "x" * 2700}]
    assert 0 < ap.estimate_cost(one) < ap.estimate_cost(one * 10) < 0.05


class _NoPapers:
    def _source_rows(self, _nid):
        return [SimpleNamespace(kind="repo", enabled=True, status="ready", meta={})]

    def search(self, _nid, _q, limit=6):
        return [{"ref": "S1.2", "source_title": "repo", "location": {}, "text": "code", "evidence_id": "nbchunk:x"}]


def test_falls_back_to_page_retrieval_without_fulltext_papers(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(ap, "_telemetry", lambda row: None)
    out = asyncio.run(ap.ask_papers(_NoPapers(), "nb", "问题？"))
    assert out["status"] == "fallback" and out["reason"] == "NO_FULLTEXT_PAPERS"
    assert out["results"][0]["ref"] == "S1.2" and out["evidence_ids"] == ["nbchunk:x"]


def test_timeout_falls_back(monkeypatch) -> None:
    row = SimpleNamespace(id="src", ordinal=1, title="P", kind="paper", enabled=True, status="ready",
                          meta={"tree": [{"id": "n1", "title": "4 ALG", "page_start": 1, "page_end": 1, "chunks": [2, 2], "gist": ""}]})
    chunk = SimpleNamespace(id="c1", source_id="src", chunk_index=1, text="the heuristic", meta={"section": "paper_text", "heading": "4 ALG", "page": 1})

    class Svc(_NoPapers):
        def _source_rows(self, _nid):
            return [row]

        def enabled_chunks(self, _nid):
            return [(chunk, row)]

    async def slow(*_a, **_k):
        await asyncio.sleep(5)

    async def picks(*_a, **_k):
        return ["1:n1"]

    seen = []
    monkeypatch.setattr(ap, "_telemetry", seen.append)
    monkeypatch.setattr(ap, "run_paperqa", slow)
    monkeypatch.setattr(ap, "pick_sections", picks)
    monkeypatch.setattr(npp, "hybrid_rank", lambda q, chunks, rows, limit: [0])
    monkeypatch.setattr(asyncio, "wait_for", _short_wait_for(asyncio.wait_for))
    out = asyncio.run(ap.ask_papers(Svc(), "nb", "问题？", timeout_s=0.2))
    assert out["status"] == "fallback" and out["reason"] == "TIMEOUT"
    assert seen and seen[-1]["status"] == "fallback" and seen[-1]["sections"] == ["1:n1 4 ALG"]


def _short_wait_for(real):
    async def wait_for(aw, timeout):
        return await real(aw, timeout=min(timeout, 0.2))
    return wait_for
