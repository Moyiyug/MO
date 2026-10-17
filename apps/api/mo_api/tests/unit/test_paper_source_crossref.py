"""P5-04 Crossref source. Offline fixtures only."""

import json
from pathlib import Path

import pytest
import respx

import mo_api.adapters.paper_sources.arxiv as arxiv_source
import mo_api.adapters.paper_sources.openalex as openalex_source
import mo_api.adapters.paper_sources.semantic_scholar as semantic_scholar_source
from mo_api.adapters.paper_sources.crossref import CrossrefSource, map_message
from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.registry import SOURCE_FACTORIES
from mo_api.models.paper import PaperIds

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "papers"
_WORK = json.loads((_FIXTURES / "crossref_work.json").read_text(encoding="utf-8"))
_RETRACTED = json.loads((_FIXTURES / "crossref_retracted.json").read_text(encoding="utf-8"))


def _source() -> tuple[CrossrefSource, SourceHttp]:
    async def sleep(_seconds: float) -> None:
        return None

    http = SourceHttp(timeout_s=5, max_requests=5, sleep=sleep, clock=lambda: 0.0)
    return CrossrefSource(http), http


def test_map_types():
    journal = map_message(_WORK["message"])
    conference = map_message(
        {
            "DOI": "10.1000/conf",
            "title": ["A conference paper"],
            "container-title": ["NeurIPS"],
            "type": "proceedings-article",
            "published": {"date-parts": [[2021]]},
        }
    )
    preprint = map_message(
        {
            "DOI": "10.1000/pre",
            "title": ["A preprint"],
            "type": "posted-content",
            "issued": {"date-parts": [[2019]]},
        }
    )
    assert journal is not None and journal.venue_type == "journal"
    assert journal.venue == "IEEE Transactions on Pattern Analysis and Machine Intelligence"
    assert journal.year == 2018
    assert journal.cited_by_count == 2500
    assert journal.authors == ["Yu. A. Malkov"]
    assert journal.ids.doi == "10.1109/tpami.2018.2889473"
    assert journal.sources == ["crossref"]
    assert conference is not None and conference.venue_type == "conference"
    assert preprint is not None and preprint.venue_type == "preprint" and preprint.year == 2019
    assert arxiv_source.ArxivSource and openalex_source.OpenAlexSource
    assert semantic_scholar_source.SemanticScholarSource
    assert {"arxiv", "openalex", "semantic_scholar", "crossref"} <= set(SOURCE_FACTORIES)


def test_retraction_flag():
    retracted = map_message(_RETRACTED["message"])
    assert retracted is not None
    assert retracted.is_retracted is True
    by_relation = map_message(
        {
            "DOI": "10.1000/rel",
            "title": ["Related notice"],
            "type": "journal-article",
            "relation": {"retraction": [{"id": "10.1000/notice"}]},
        }
    )
    assert by_relation is not None and by_relation.is_retracted is True
    clean = map_message(_WORK["message"])
    assert clean is not None and clean.is_retracted is False


@pytest.mark.asyncio
async def test_no_doi_returns_none():
    source, http = _source()
    with respx.mock:
        found = await source.get_by_ids(PaperIds(arxiv_id="1603.09320"))
    await http.aclose()
    assert found is None
