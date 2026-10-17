"""Quality gate. Hand-built records, this_year=2026, fake embeddings."""

from __future__ import annotations

import math

from mo_api.models.paper import PaperCandidate, PaperIds, PaperRecord
from mo_api.services.papers.quality import (
    MIN_RELEVANCE,
    W_EXPL,
    W_QUAL,
    W_REL,
    W_ROLE,
    W_SRC,
    classify_role,
    explanatory,
    hard_reject,
    quality,
    relevance,
    score_candidates,
)

_YEAR = 2026


def _record(**overrides) -> PaperRecord:
    data = {
        "ids": PaperIds(arxiv_id="1603.09320"),
        "title": "HNSW graph search",
        "abstract": "We study hnswlib nearest neighbor search on graphs.",
        "year": 2020,
        "venue": "arXiv",
        "venue_type": "preprint",
        "cited_by_count": 20,
        "sources": ["arxiv"],
    }
    data.update(overrides)
    return PaperRecord(**data)


def _candidate(**overrides) -> PaperCandidate:
    data = {
        "record": _record(),
        "origin": "keyword_search",
        "origin_detail": "query: hnsw",
        "repo_url": "https://github.com/nmslib/hnswlib",
        "protected": False,
    }
    data.update(overrides)
    return PaperCandidate(**data)


def test_reject_retracted():
    candidate = _candidate(record=_record(is_retracted=True))
    assert hard_reject(candidate, ["hnsw"], this_year=_YEAR) == "retracted"


def test_reject_missing_abstract():
    candidate = _candidate(record=_record(abstract=""))
    assert hard_reject(candidate, ["hnsw"], this_year=_YEAR) == "no_abstract_no_title"
    assert hard_reject(_candidate(record=_record(title="  ")), ["hnsw"], this_year=_YEAR) == "no_abstract_no_title"


def test_reject_off_topic():
    candidate = _candidate(record=_record(title="Quantum cooking", abstract="A book of recipes."))
    assert hard_reject(candidate, ["hnswlib"], this_year=_YEAR) == "off_topic"


def test_reject_predatory_venue():
    candidate = _candidate(
        record=_record(venue="International Journal of Advanced Research in Computing", venue_type="journal")
    )
    assert hard_reject(candidate, ["hnsw"], this_year=_YEAR) == "low_quality_venue"
    named = _candidate(record=_record(venue="IJRASET proceedings", venue_type="conference"))
    assert hard_reject(named, ["hnsw"], this_year=_YEAR) == "low_quality_venue"


def test_reject_stale_preprint():
    stale = _candidate(record=_record(year=2021, cited_by_count=2, venue_type="preprint"))
    assert hard_reject(stale, ["hnsw"], this_year=_YEAR) == "stale_preprint"
    fresh = _candidate(record=_record(year=2025, cited_by_count=2, venue_type="preprint"))
    assert hard_reject(fresh, ["hnsw"], this_year=_YEAR) is None


def test_reject_non_paper_type():
    candidate = _candidate(record=_record(publication_types=["dataset"]))
    assert hard_reject(candidate, ["hnsw"], this_year=_YEAR) == "non_paper"


def test_reject_too_short():
    short = _candidate(signals={"pages": 2})
    assert hard_reject(short, ["hnsw"], this_year=_YEAR) == "too_short"
    long = _candidate(signals={"pages": 12})
    assert hard_reject(long, ["hnsw"], this_year=_YEAR) is None
    unknown = _candidate()
    assert hard_reject(unknown, ["hnsw"], this_year=_YEAR) is None


def test_reject_duplicate_preprint_merged_into_journal():
    preprint = _candidate(
        origin="repo_citation",
        origin_detail="README.md#L12",
        protected=True,
        signals={"primary": True},
        record=_record(year=2016, venue="arXiv", venue_type="preprint", cited_by_count=10),
    )
    journal = _candidate(
        origin="keyword_search",
        record=_record(
            ids=PaperIds(arxiv_id="1603.09320", doi="10.1109/tpami.2018.2889473"),
            year=2018,
            venue="IEEE TPAMI",
            venue_type="journal",
            cited_by_count=400,
        ),
    )
    scored = score_candidates(
        [preprint, journal],
        ["hnsw"],
        ["hnsw"],
        embed=None,
        repo_text="hnswlib",
        this_year=_YEAR,
        min_score=0.45,
    )
    kept = [item for item in scored if item.rejected is None]
    dropped = [item for item in scored if item.rejected == "duplicate"]
    assert len(kept) == 1
    assert len(dropped) == 1
    assert kept[0].origin == "repo_citation"
    assert kept[0].protected is True
    assert kept[0].record.venue == "IEEE TPAMI"
    assert kept[0].record.year == 2018
    assert kept[0].record.ids.arxiv_id == "1603.09320"
    assert kept[0].record.venue_type == "journal"


def test_protected_only_h1_h2():
    candidate = _candidate(
        origin="repo_citation",
        protected=True,
        signals={"primary": True},
        record=_record(
            year=2019,
            cited_by_count=0,
            venue_type="preprint",
            title="Unrelated title",
            abstract="No anchor words here at all.",
        ),
    )
    assert hard_reject(candidate, ["hnswlib"], this_year=_YEAR) is None
    retracted = candidate.model_copy(update={"record": candidate.record.model_copy(update={"is_retracted": True})})
    assert hard_reject(retracted, ["hnswlib"], this_year=_YEAR) == "retracted"


def test_relevance_title_hit_beats_abstract():
    title_hit = _candidate(record=_record(title="HNSW graphs", abstract="nothing else"))
    abstract_hit = _candidate(record=_record(title="Graph structures", abstract="uses hnsw once"))
    title_score, title_info = relevance(title_hit, ["hnsw"], None, None)
    abstract_score, abstract_info = relevance(abstract_hit, ["hnsw"], None, None)
    assert title_info["lex"] == 1.0
    assert abstract_info["lex"] == round(1 / 3, 10) or abs(abstract_info["lex"] - (1 / 3)) < 1e-9
    assert title_score > abstract_score


def test_relevance_without_embedding():
    candidate = _candidate(record=_record(title="HNSW graphs", abstract="plain"))
    score, info = relevance(candidate, ["hnsw"], None, None)
    assert info["emb"] == -1.0
    assert score == info["lex"] == 1.0

    def _boom(_texts):
        raise RuntimeError("model missing")

    scored = score_candidates(
        [candidate],
        ["hnsw"],
        ["hnsw"],
        embed=_boom,
        repo_text="hnsw",
        this_year=_YEAR,
        min_score=0.0,
    )
    assert scored[0].signals["emb"] == -1.0
    assert scored[0].rejected is None


def test_weak_relevance_rejected():
    candidate = _candidate(record=_record(title="Graph structures", abstract="mentions hnsw once"))
    scored = score_candidates(
        [candidate],
        ["hnsw"],
        [],
        embed=None,
        repo_text="",
        this_year=_YEAR,
        min_score=0.0,
    )
    assert scored[0].rejected == "weak_relevance"
    assert scored[0].signals["s1"] < MIN_RELEVANCE


def test_quality_citations_normalized_by_age():
    # 3000 cites over 11 years is about 273/year; 300 cites over 3 years is 100/year.
    # Both are past the annual cap (50), so a journal score saturates at 1.
    older = _candidate(record=_record(year=2016, cited_by_count=3000, venue_type="journal", venue="IEEE TPAMI"))
    younger = _candidate(record=_record(year=2024, cited_by_count=300, venue_type="journal", venue="NeurIPS"))
    older_annual = 3000 / (2026 - 2016 + 1)
    younger_annual = 300 / (2026 - 2024 + 1)
    assert older_annual > younger_annual > 50
    assert quality(older, this_year=_YEAR) == quality(younger, this_year=_YEAR) == 1.0
    # Same modest total: the newer paper has the higher annual rate and the higher score.
    recent = _candidate(record=_record(year=2024, cited_by_count=30, venue_type="preprint"))
    aged = _candidate(record=_record(year=2016, cited_by_count=30, venue_type="preprint"))
    assert (30 / 3) > (30 / 11)
    assert quality(recent, this_year=_YEAR) > quality(aged, this_year=_YEAR)


def test_explanatory_patterns():
    rich = _candidate(
        record=_record(abstract="We show that the trade-off explains the result in detail.")
    )
    thin = _candidate(record=_record(abstract="We show that it works."))
    assert explanatory(rich, "related") == 1.0
    assert abs(explanatory(thin, "related") - (1 / 3)) < 1e-9
    assert explanatory(thin, "survey") == 0.8


def test_classify_role_survey_benchmark_original():
    original = _candidate(protected=True, signals={"primary": True}, record=_record(title="Some notes"))
    by_name = _candidate(record=_record(title="Efficient HNSW graphs"))
    survey = _candidate(
        record=_record(title="A survey of graph search", publication_types=["Review"], abstract="Overview.")
    )
    benchmark = _candidate(
        record=_record(
            title="ANN benchmark",
            abstract="We evaluate hnswlib and faiss on one machine.",
        )
    )
    related = _candidate(record=_record(title="Notes on indexing", abstract="A short remark."))
    assert classify_role(original, ["hnsw"]) == "original"
    assert classify_role(by_name, ["HNSW"]) != "original"  # a name in the title alone is not "original"
    assert classify_role(survey, ["faiss"]) == "survey"
    assert classify_role(benchmark, ["hnswlib", "faiss"]) == "benchmark"
    assert classify_role(related, ["hnsw"]) == "related"


def test_score_formula_exact():
    candidate = _candidate(
        origin="keyword_search",
        record=_record(
            title="HNSW search structures",
            abstract="We show that the trade-off explains the result.",
            year=2024,
            venue="IEEE TPAMI",
            venue_type="journal",
            cited_by_count=300,
            influential_citations=12,
        ),
    )
    annual = 300 / (2026 - 2024 + 1)
    citation_term = min(0.4, math.log1p(annual) / math.log1p(50) * 0.4)
    s1, s2, s3, s4, s5 = 1.0, min(1.0, 0.6 + citation_term + 0.1), 1.0, 0.3, 0.4
    expected = W_REL * s1 + W_QUAL * s2 + W_EXPL * s3 + W_ROLE * s4 + W_SRC * s5
    scored = score_candidates(
        [candidate],
        ["hnsw"],
        ["hnsw"],
        embed=None,
        repo_text="hnswlib",
        this_year=_YEAR,
        min_score=0.45,
    )[0]
    assert scored.rejected is None
    assert scored.signals["role"] == "related"
    assert round(scored.score, 3) == round(expected, 3)
