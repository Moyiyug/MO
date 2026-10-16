"""P5-04 OpenAlex source. respx fixtures only."""

import json
from pathlib import Path

import httpx
import pytest
import respx

from mo_api.adapters.paper_sources.http import SourceHttp
from mo_api.adapters.paper_sources.openalex import (
    API,
    OpenAlexSource,
    inverted_index_to_abstract,
    map_work,
)
from mo_api.models.paper import PaperIds

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "papers"
_WORK = json.loads((_FIXTURES / "openalex_work.json").read_text(encoding="utf-8"))
_CITES = json.loads((_FIXTURES / "openalex_cites.json").read_text(encoding="utf-8"))


def _source() -> tuple[OpenAlexSource, SourceHttp]:
    async def sleep(_seconds: float) -> None:
        return None

    http = SourceHttp(timeout_s=5, max_requests=20, sleep=sleep, clock=lambda: 0.0)
    return OpenAlexSource(http), http


def test_inverted_index_to_abstract():
    text = inverted_index_to_abstract({"world": [1], "Hello": [0], "again": [2]})
    assert text == "Hello world again"
    assert inverted_index_to_abstract(None) == ""
    assert inverted_index_to_abstract(_WORK["abstract_inverted_index"]) == "We present HNSW"


def test_map_work_fields():
    record = map_work(_WORK)
    assert record is not None
    assert record.ids.openalex_id == "W2963403868"
    assert record.ids.doi == "10.1109/tpami.2018.2889473"
    assert record.ids.arxiv_id == "1603.09320"
    assert record.title.startswith("Efficient and robust")
    assert record.abstract == "We present HNSW"
    assert record.year == 2018
    assert record.venue == "IEEE TPAMI"
    assert record.venue_type == "journal"
    assert record.cited_by_count == 2500
    assert record.is_retracted is False
    assert record.is_oa is True
    assert record.oa_url == "https://arxiv.org/pdf/1603.09320"
    assert record.concepts == ["Nearest neighbor search", "Graph"]
    assert record.publication_types == ["article"]
    assert record.authors == ["Yu. A. Malkov"]
    assert record.sources == ["openalex"]


@pytest.mark.asyncio
async def test_arxiv_lookup_tries_datacite_doi():
    source, http = _source()
    datacite = {
        "id": "https://openalex.org/W555",
        "display_name": "From DataCite",
        "publication_year": 2016,
        "ids": {"arxiv": "https://arxiv.org/abs/1603.09320"},
    }
    with respx.mock:
        filtered = respx.get(API + "/works").mock(return_value=httpx.Response(200, json={"results": []}))
        by_doi = respx.get(url__regex=r".*/works/doi:10\.48550/arxiv\.1603\.09320$").mock(
            return_value=httpx.Response(200, json=datacite)
        )
        record = await source.get_by_ids(PaperIds(arxiv_id="1603.09320"))
    await http.aclose()
    assert filtered.called
    assert by_doi.called
    assert record is not None
    assert record.title == "From DataCite"
    assert record.ids.openalex_id == "W555"


@pytest.mark.asyncio
async def test_citations_sorted_and_limited():
    source, http = _source()
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("filter", "").startswith("cites:"):
            seen["sort"] = request.url.params.get("sort", "")
            seen["per-page"] = request.url.params.get("per-page", "")
            return httpx.Response(200, json=_CITES)
        return httpx.Response(200, json=_WORK | {"id": "https://openalex.org/W2963403868"})

    with respx.mock:
        respx.get(url__regex=r"https://api\.openalex\.org/works.*").mock(side_effect=handler)
        found = await source.citations(PaperIds(openalex_id="W2963403868"), limit=2)
    await http.aclose()
    assert seen["sort"] == "cited_by_count:desc"
    assert seen["per-page"] == "2"
    assert [item.ids.openalex_id for item in found] == ["W3", "W4"]
    assert [item.cited_by_count for item in found] == [90, 15]


@pytest.mark.asyncio
async def test_references_batches_of_50():
    source, http = _source()
    ref_ids = [f"W{index}" for index in range(51)]
    seed = {
        "id": "https://openalex.org/WSEED",
        "display_name": "Seed paper",
        "referenced_works": [f"https://openalex.org/{item}" for item in ref_ids],
    }
    batches: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        filt = request.url.params.get("filter", "")
        if filt.startswith("openalex_id:"):
            chunk = filt.split(":", 1)[1].split("|")
            batches.append(chunk)
            results = [
                {"id": f"https://openalex.org/{item}", "display_name": item, "publication_year": 2020}
                for item in chunk
            ]
            return httpx.Response(200, json={"results": results})
        return httpx.Response(200, json=seed)

    with respx.mock:
        respx.get(url__regex=r"https://api\.openalex\.org/works.*").mock(side_effect=handler)
        found = await source.references(PaperIds(openalex_id="WSEED"), limit=51)
    await http.aclose()
    assert [len(chunk) for chunk in batches] == [50, 1]
    assert len(found) == 51
    assert found[0].ids.openalex_id == "W0"
    assert found[-1].ids.openalex_id == "W50"
