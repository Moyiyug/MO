"""P5-04 record merge. No network."""

from mo_api.adapters.paper_sources.merge import merge_records, same_paper
from mo_api.models.paper import PaperIds, PaperRecord


def _record(**kwargs) -> PaperRecord:
    ids = kwargs.pop("ids", PaperIds(doi="10.1000/one"))
    data = {
        "ids": ids,
        "title": "Hierarchical navigable small world graphs",
        "year": 2018,
        "venue_type": "unknown",
    }
    data.update(kwargs)
    return PaperRecord(**data)


def test_merge_prefers_journal_and_max_citations():
    preprint = _record(
        ids=PaperIds(arxiv_id="1603.09320"),
        title="HNSW graphs",
        abstract="short",
        year=2016,
        venue="arXiv",
        venue_type="preprint",
        cited_by_count=120,
        influential_citations=1,
        is_oa=True,
        concepts=["Graph"],
        sources=["arxiv"],
    )
    journal = _record(
        ids=PaperIds(doi="10.1109/tpami.2018.2889473", openalex_id="W9"),
        title="HNSW graphs",
        abstract="a much longer abstract from the journal version",
        year=2018,
        venue="IEEE TPAMI",
        venue_type="journal",
        cited_by_count=40,
        influential_citations=9,
        is_retracted=False,
        concepts=["Nearest neighbor search"],
        publication_types=["article"],
        sources=["openalex"],
    )
    merged = merge_records([preprint, journal])
    assert merged.venue_type == "journal"
    assert merged.venue == "IEEE TPAMI"
    assert merged.cited_by_count == 120
    assert merged.influential_citations == 9
    assert merged.abstract == journal.abstract
    assert merged.year == 2016
    assert merged.ids.arxiv_id == "1603.09320"
    assert merged.ids.doi == "10.1109/tpami.2018.2889473"
    assert merged.ids.openalex_id == "W9"
    assert merged.sources == ["arxiv", "openalex"]
    assert merged.concepts == ["Graph", "Nearest neighbor search"]
    assert merged.is_oa is True


def test_same_paper_by_title():
    left = _record(ids=PaperIds(doi="10.1000/left"), year=2020, title="Graph based nearest neighbor search")
    right = _record(ids=PaperIds(s2_id="abc"), year=2022, title="Graph-based nearest neighbor search!")
    assert same_paper(left, right) is True


def test_same_paper_different_years_false():
    left = _record(ids=PaperIds(doi="10.1000/left"), year=2010, title="Graph based nearest neighbor search")
    right = _record(ids=PaperIds(s2_id="abc"), year=2014, title="Graph based nearest neighbor search")
    assert same_paper(left, right) is False
