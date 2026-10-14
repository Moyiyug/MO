"""P5-03 arXiv source. respx only; no live arXiv calls."""

import base64
from pathlib import Path

import httpx
import pytest
import respx

from mo_api.adapters.paper_sources.arxiv import (
    API,
    ArxivSource,
    build_search_query,
    parse_feed,
)
from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SOURCE_FACTORIES
from mo_api.models.paper import PaperIds, PaperRecord

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "papers"
_HNSW = (_FIXTURES / "arxiv_hnsw.xml").read_text(encoding="utf-8")
_EMPTY = (_FIXTURES / "arxiv_search_empty.xml").read_text(encoding="utf-8")


def _source() -> tuple[ArxivSource, SourceHttp]:
    async def sleep(_seconds: float) -> None:
        return None

    http = SourceHttp(timeout_s=5, max_requests=10, sleep=sleep, clock=lambda: 0.0)
    return ArxivSource(http), http


def test_parse_feed_fields():
    records = parse_feed(_HNSW)
    assert [item.ids.arxiv_id for item in records] == ["1603.09320", "1706.03762"]
    assert [item.year for item in records] == [2016, 2017]
    assert records[0].authors == ["Yu. A. Malkov", "D. A. Yashunin"]
    assert records[1].authors == ["Ashish Vaswani"]
    assert records[0].venue_type == "journal"
    assert records[0].venue == "IEEE TPAMI 2020"
    assert records[0].ids.doi == "10.1109/tpami.2018.2889473"
    assert records[1].venue_type == "preprint"
    assert records[1].venue == "arXiv"
    assert records[1].ids.doi is None
    assert records[0].title == "Efficient and robust approximate nearest neighbor search"
    assert records[0].abstract == "A hierarchical navigable small world graph."
    assert records[0].sources == ["arxiv"]
    assert records[0].is_oa is True
    assert records[0].pdf_url == "https://arxiv.org/pdf/1603.09320"
    assert records[0].cited_by_count is None
    assert records[0].concepts == ["cs.DS", "cs.IR"]
    assert "arxiv" in SOURCE_FACTORIES


def test_search_query_escaping():
    assert build_search_query("hnsw graph search") == 'all:"hnsw graph search"'
    escaped = build_search_query("faiss: (gpu)")
    assert "(" not in escaped
    assert ")" not in escaped
    user_part = escaped.removeprefix("all:")
    assert ":" not in user_part
    assert "(" not in user_part
    quoted = build_search_query('hnsw "graph search"')
    assert 'all:"graph search"' in quoted


@pytest.mark.asyncio
async def test_search_empty_feed():
    source, http = _source()
    with respx.mock:
        respx.get(API).mock(return_value=httpx.Response(200, text=_EMPTY))
        found = await source.search("nothing useful")
    await http.aclose()
    assert found == []


@pytest.mark.asyncio
async def test_fulltext_prefers_html():
    source, http = _source()
    record = PaperRecord(ids=PaperIds(arxiv_id="1603.09320"), title="HNSW")
    with respx.mock:
        html = respx.get("https://arxiv.org/html/1603.09320").mock(
            return_value=httpx.Response(200, text="<article><h1>HNSW</h1></article>")
        )
        pdf = respx.get("https://arxiv.org/pdf/1603.09320").mock(
            return_value=httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
        )
        kind, raw = await source.fulltext(record)
    await http.aclose()
    assert kind == "arxiv_html"
    assert "<article" in raw
    assert html.called
    assert not pdf.called


@pytest.mark.asyncio
async def test_fulltext_falls_back_to_pdf():
    source, http = _source()
    record = PaperRecord(ids=PaperIds(arxiv_id="1603.09320"), title="HNSW")
    payload = b"%PDF-1.4 fake"
    with respx.mock:
        respx.get("https://arxiv.org/html/1603.09320").mock(return_value=httpx.Response(404, text="missing"))
        respx.get("https://arxiv.org/pdf/1603.09320").mock(
            return_value=httpx.Response(200, content=payload, headers={"content-type": "application/pdf"})
        )
        kind, raw = await source.fulltext(record)
    await http.aclose()
    assert kind == "pdf"
    assert base64.b64decode(raw) == payload


@pytest.mark.asyncio
async def test_fulltext_none_when_both_fail():
    source, http = _source()
    record = PaperRecord(ids=PaperIds(arxiv_id="1603.09320"), title="HNSW")
    with respx.mock:
        respx.get("https://arxiv.org/html/1603.09320").mock(return_value=httpx.Response(404, text="no"))
        respx.get("https://arxiv.org/pdf/1603.09320").mock(return_value=httpx.Response(404, text="no"))
        found = await source.fulltext(record)
    await http.aclose()
    assert found is None


@pytest.mark.asyncio
async def test_probe_false_on_connect_error():
    source, http = _source()
    with respx.mock:
        respx.get(API).mock(side_effect=httpx.ConnectError("dns failed"))
        ok = await source.probe()
    await http.aclose()
    assert ok is False
