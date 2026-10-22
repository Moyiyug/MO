"""Papers as notebook sources: page-aware chunks, dedupe, abstract-only, page labels, quotas."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.services import notebook_paper as npp
from mo_api.services.notebook_service import NotebookService
from mo_api.services.papers.materialize import MaterializedPaper, MaterializeFailure
from mo_api.storage.agent_repository import AgentRepository

PAGES = [
    "Efficient ANN search with HNSW\nYu A. Malkov\nAbstract\nWe present HNSW, a graph-based index. " + "Layered graphs speed up search. " * 20,
    "1 Introduction\nNearest neighbour search is important. " + "Background text. " * 40,
    "4 Algorithm\nThe parameter M controls the number of neighbours. A reasonable range of M is from 5 to 48. " + "Details. " * 30
    + "\n4.2 Search\nGreedy search descends layers. " + "More. " * 30,
    "References\n[1] Someone. A paper. 2001.",
]


def _pdf(tmp_path) -> str:
    import pymupdf

    doc = pymupdf.open()
    for text in PAGES:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 560, 800), text, fontsize=8)
    path = tmp_path / "p.pdf"
    doc.save(path)
    return str(path)


@pytest.fixture(autouse=True)
def _no_embedder(monkeypatch, tmp_path):
    monkeypatch.setenv("MO_PAPER_SEMANTIC", "0")
    monkeypatch.setattr(npp, "_EMBEDDER", None)
    monkeypatch.setattr(npp, "_vec_dir", lambda: tmp_path)


def test_parse_pdf_pages_keeps_page_numbers_and_headings(tmp_path) -> None:
    paper = npp.parse_pdf_pages(open(_pdf(tmp_path), "rb").read())
    assert paper.paged and len(paper.pages) == 4
    chunks, tree = npp.build_chunks(paper, title="HNSW", authors=["Yu A. Malkov"], year="2016", paper_key="arxiv:1603.09320")
    assert chunks[0].meta["section"] == "paper_guide" and "摘要" in chunks[0].text and len(chunks[0].text) <= 1500
    m = [c for c in chunks if "range of M" in c.text.replace("\n", " ")][0]
    assert m.meta["page"] == 3 and m.meta["heading"] == "4 Algorithm"
    assert any(c.meta.get("heading") == "4.2 Search" for c in chunks)
    assert not any("Someone. A paper" in c.text for c in chunks)  # reference list dropped
    titles = [n["title"] for n in tree]
    assert "4.2 Search" in titles and tree[titles.index("4 Algorithm")]["page_start"] == 3


def test_add_paper_dedupes_and_labels_pages(engine, tmp_path) -> None:
    path = _pdf(tmp_path)

    async def materialize(url, cache_dir):
        return MaterializedPaper(source_url=url, path=path, docname="Malkov2016", citation="", title="HNSW paper",
                                 authors=["Yu A. Malkov"], year="2016", arxiv_id="1603.09320", kind="pdf")

    with Session(engine) as session:
        nb = AgentRepository(session).create_conversation(title=None)
        svc = NotebookService(session)
        first = asyncio.run(svc.add_paper(nb.id, "arXiv:1603.09320v4", materialize=materialize))
        again = asyncio.run(svc.add_paper(nb.id, "https://arxiv.org/abs/1603.09320", materialize=materialize))
        assert first.kind == "paper" and again.id == first.id and again.duplicate
        assert first.paper["paper_key"] == "arxiv:1603.09320" and first.paper["pages"] == 4
        # force the retrieval path (not the "all excerpts" path) by padding with a big text source
        svc.add_text(nb.id, title="pad", text="无关的内容填充。" * 6000)
        stable, retrieved, refs = svc.build_context_parts(nb.id, "论文里 M 的推荐范围是多少")
        assert "p.3 · 4 Algorithm" in (retrieved or "")
        hits = svc.search(nb.id, "range of M neighbours", limit=3)
        assert hits[0]["location"]["page"] == 3


def test_abstract_only_fallback(engine) -> None:
    async def materialize(url, cache_dir):
        return MaterializeFailure(url, "PAPER_DOWNLOAD_FAILED", "下载失败")

    async def abstract(arxiv_id):
        return "Title X", ["A B"], "2020", "We study X. " * 10

    with Session(engine) as session:
        nb = AgentRepository(session).create_conversation(title=None)
        src = asyncio.run(NotebookService(session).add_paper(nb.id, "2001.00001", materialize=materialize, abstract_fetch=abstract))
    assert src.paper["abstract_only"] and src.paper["fulltext"] == "abstract_only" and src.title == "Title X"


def test_hybrid_rank_quotas_keep_code_and_paper() -> None:
    chunks = [SimpleNamespace(text=f"hnsw search layer {i}", meta={"section": "paper_text"}, source_id="p", chunk_index=i + 1) for i in range(10)]
    chunks += [SimpleNamespace(text="def search(self, q): hnsw", meta={"path": "a.py"}, source_id="r", chunk_index=i + 1) for i in range(2)]
    order = npp.hybrid_rank("为什么 hnsw search 快", chunks, {}, limit=8)
    kinds = [("paper" if chunks[i].meta.get("section") else "code") for i in order]
    assert kinds.count("code") == 2 and kinds.count("paper") == 6


def test_tree_pick_parsing() -> None:
    assert npp.parse_tree_pick('{"nodes":["3:n2","9:n9","3:n4"]}', {"3:n2", "3:n4"}) == ["3:n2", "3:n4"]


def test_code_question_reaches_code_chunks_through_vectors(monkeypatch, tmp_path) -> None:
    """A Chinese code question shares no words with English code; vectors bring the code in."""
    import numpy as np

    class FakeEmbedder:
        def embed_query(self, text):
            return [1.0, 0.0]

        def embed_documents(self, texts):
            return [[1.0, 0.0] if "searchBaseLayer" in t else [0.0, 1.0] for t in texts]

    monkeypatch.setattr(npp, "_vec_dir", lambda: tmp_path)
    monkeypatch.setattr(npp, "embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(npp, "source_vectors", lambda sid: np.zeros((20, 2), dtype=np.float32))
    npp._VEC_CACHE.clear()
    chunks = [SimpleNamespace(id=f"p{i}", text=f"分层 搜索 结构 {i}", meta={"section": "paper_text"}, source_id="p", chunk_index=i + 1) for i in range(10)]
    chunks += [SimpleNamespace(id=f"l{i}", text="分层 搜索 结构 账本摘要", meta={"section": "paper"}, source_id="r", chunk_index=20 + i) for i in range(3)]
    chunks += [SimpleNamespace(id="c0", text="void other() {}", meta={"section": "code"}, source_id="r", chunk_index=30)]
    chunks += [SimpleNamespace(id="c1", text="searchBaseLayerST(ep, q, ef)", meta={"section": "code"}, source_id="r", chunk_index=31)]
    order = npp.hybrid_rank("分层结构在搜索时怎么用？代码里怎么实现？", chunks, {}, limit=8)
    assert len(chunks) - 1 in order  # the matching code chunk
    no_code = npp.hybrid_rank("分层结构在搜索时怎么用？", chunks, {}, limit=8)
    assert len(chunks) - 1 not in no_code[:6]
