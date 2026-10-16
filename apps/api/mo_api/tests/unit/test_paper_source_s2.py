"""P5-04 Semantic Scholar source. respx only; the API key stays out of logs."""

import json
import logging
from pathlib import Path

import httpx
import pytest
import respx

from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SourceRegistry
from mo_api.adapters.paper_sources.semantic_scholar import SemanticScholarSource, map_paper
from mo_api.config import Settings
from mo_api.models.paper import PaperIds

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "papers"
_PAPER = json.loads((_FIXTURES / "s2_paper.json").read_text(encoding="utf-8"))
_CITATIONS = json.loads((_FIXTURES / "s2_citations.json").read_text(encoding="utf-8"))
_KEY = "s2-test-key-not-real"


def _source(api_key: str = "") -> tuple[SemanticScholarSource, SourceHttp]:
    async def sleep(_seconds: float) -> None:
        return None

    http = SourceHttp(timeout_s=5, max_requests=10, sleep=sleep, clock=lambda: 0.0)
    source = SemanticScholarSource(http)
    settings = Settings(_env_file=None)
    settings.semantic_scholar_api_key = api_key
    source.settings = settings
    return source, http


def test_map_paper_fields():
    record = map_paper(_PAPER)
    assert record is not None
    assert record.ids.s2_id == "abc123"
    assert record.ids.arxiv_id == "1603.09320"
    assert record.ids.doi == "10.1109/tpami.2018.2889473"
    assert record.year == 2016
    assert record.venue == "IEEE TPAMI"
    assert record.venue_type == "journal"
    assert record.cited_by_count == 2500
    assert record.influential_citations == 320
    assert record.publication_types == ["JournalArticle"]
    assert record.is_oa is True
    assert record.pdf_url == "https://arxiv.org/pdf/1603.09320"
    assert record.authors == ["Yu. A. Malkov"]
    assert record.sources == ["semantic_scholar"]
    citing = map_paper(_CITATIONS["data"][0]["citingPaper"])
    assert citing is not None
    assert citing.publication_types == ["Review", "JournalArticle"]
    assert citing.influential_citations == 12


@pytest.mark.asyncio
async def test_api_key_header_not_logged(caplog):
    source, http = _source(_KEY)
    caplog.set_level(logging.INFO, logger="mo_api.adapters.paper_sources.http")
    with respx.mock:
        route = respx.get(url__regex=r"https://api\.semanticscholar\.org/.*").mock(
            return_value=httpx.Response(200, json=_PAPER)
        )
        record = await source.get_by_ids(PaperIds(arxiv_id="1603.09320"))
    await http.aclose()
    sent = route.calls.last.request
    assert sent.headers["x-api-key"] == _KEY
    assert _KEY not in str(sent.url)
    assert _KEY not in caplog.text
    assert record is not None
    assert record.ids.arxiv_id == "1603.09320"


@pytest.mark.asyncio
async def test_429_marks_rate_limited():
    source, http = _source()
    registry = SourceRegistry([source])
    registry.mark(source.name, "ok")
    with respx.mock:
        respx.get(url__regex=r"https://api\.semanticscholar\.org/.*").mock(
            return_value=httpx.Response(429, headers={"Retry-After": "1"}, text="slow")
        )
        found = await registry.first("get_by_ids", PaperIds(arxiv_id="1603.09320"))
    await http.aclose()
    assert found is None
    assert registry.status["semantic_scholar"] == "rate_limited"
