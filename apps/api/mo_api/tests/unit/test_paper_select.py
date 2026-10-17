"""Paper selection and Chinese reasons. this_year=2026."""

from __future__ import annotations

from mo_api.models.paper import PaperCandidate, PaperIds, PaperRecord
from mo_api.services.papers.select import build_reason, select_papers

_YEAR = 2026
_REPO_A = "https://github.com/nmslib/hnswlib"
_REPO_B = "https://github.com/facebookresearch/faiss"


def _record(arxiv: str, title: str, **overrides) -> PaperRecord:
    data = {
        "ids": PaperIds(arxiv_id=arxiv),
        "title": title,
        "abstract": "We study the method.",
        "year": 2018,
        "venue": "IEEE TPAMI",
        "venue_type": "journal",
        "cited_by_count": 2790,
        "sources": ["arxiv"],
    }
    data.update(overrides)
    return PaperRecord(**data)


def _candidate(arxiv: str, title: str, *, role: str, score: float, origin: str = "keyword_search", **overrides) -> PaperCandidate:
    extra_signals = {"role": role, "s1": score, "anchors_hit": ["HNSW"]}
    extra_signals.update(overrides.pop("signals", {}))
    base = PaperCandidate(
        record=overrides.pop("record", _record(arxiv, title)),
        origin=origin,
        origin_detail=overrides.pop("origin_detail", "query: hnsw"),
        repo_url=overrides.pop("repo_url", _REPO_A),
        protected=overrides.pop("protected", False),
        score=score,
        signals={"s1": score},
        rejected=overrides.pop("rejected", None),
    )
    return base.model_copy(update={"signals": extra_signals, **overrides})


def test_roles_order_and_caps():
    papers = [
        _candidate("1603.09320", "HNSW original A", role="original", score=0.9, origin="repo_citation"),
        _candidate("1603.09321", "HNSW original B", role="original", score=0.8),
        _candidate("1706.00001", "A survey of graphs", role="survey", score=0.7),
        _candidate("1706.00002", "Another survey", role="survey", score=0.6),
        _candidate("1801.00001", "ANN benchmark", role="benchmark", score=0.75),
        _candidate("1801.00002", "Other benchmark", role="benchmark", score=0.2),
        _candidate("1901.00001", "Related high", role="related", score=0.66),
        _candidate("1901.00002", "Related low", role="related", score=0.55),
    ]
    picks, _preview = select_papers({_REPO_A: papers}, per_repo=4, total=8, this_year=_YEAR)
    assert [item.role for item in picks] == ["original", "survey", "benchmark", "related"]
    assert [item.paper_key for item in picks] == [
        "arxiv:1603.09320",
        "arxiv:1706.00001",
        "arxiv:1801.00001",
        "arxiv:1901.00001",
    ]


def test_shared_paper_counted_once():
    shared_a = _candidate("1603.09320", "HNSW", role="original", score=0.9, origin="repo_citation", repo_url=_REPO_A)
    shared_b = shared_a.model_copy(update={"repo_url": _REPO_B, "score": 0.85})
    extra = _candidate("1706.03762", "Attention", role="related", score=0.95, repo_url=_REPO_B)
    picks, _preview = select_papers(
        {_REPO_A: [shared_a], _REPO_B: [shared_b, extra]},
        per_repo=4,
        total=2,
        this_year=_YEAR,
    )
    assert {item.paper_key for item in picks} == {"arxiv:1603.09320", "arxiv:1706.03762"}
    shared_picks = [item for item in picks if item.paper_key == "arxiv:1603.09320"]
    assert len(picks) == 3
    assert sorted(item.repo_url for item in shared_picks) == sorted([_REPO_A, _REPO_B])


def test_protected_original_always_kept():
    protected = _candidate(
        "1603.09320",
        "HNSW",
        role="original",
        score=0.4,
        origin="repo_citation",
        protected=True,
        signals={"role": "original", "s1": 0.4, "anchors_hit": ["HNSW"], "primary": 1.0},
    )
    louder = _candidate("1706.03762", "Other original", role="original", score=0.95)
    picks, _preview = select_papers({_REPO_A: [louder, protected]}, per_repo=1, total=1, this_year=_YEAR)
    assert [item.paper_key for item in picks] == ["arxiv:1603.09320"]

    other_repo = _candidate("1801.00001", "Popular related", role="related", score=0.99, repo_url=_REPO_B)
    picks, _preview = select_papers(
        {_REPO_A: [protected], _REPO_B: [other_repo]},
        per_repo=2,
        total=1,
        this_year=_YEAR,
    )
    assert {item.paper_key for item in picks} == {"arxiv:1603.09320"}


def test_no_threshold_lowering_when_few():
    kept = _candidate("1603.09320", "HNSW", role="original", score=0.8, origin="repo_citation")
    rejected = _candidate(
        "1999.00001",
        "Off topic",
        role="related",
        score=0.0,
        rejected="off_topic",
        signals={"role": "related", "s1": 0.1, "anchors_hit": []},
    )
    picks, preview = select_papers({_REPO_A: [kept, rejected]}, per_repo=4, total=8, this_year=_YEAR)
    assert [item.paper_key for item in picks] == ["arxiv:1603.09320"]
    assert [{k: v for k, v in row.items() if k != "signals"} for row in preview] == [
        {"title": "Off topic", "reason_code": "off_topic", "reason_zh": "和仓库主题无关"}
    ]
    assert preview[0]["signals"]["s1"] == 0.1  # per-score signals stay in the stored result


def test_reason_text_examples():
    original = _candidate(
        "1603.09320",
        "HNSW",
        role="original",
        score=0.9,
        origin="repo_citation",
        origin_detail="README.md#L12",
        protected=True,
        record=_record("1603.09320", "HNSW", year=2018, venue="IEEE TPAMI", cited_by_count=2790),
    )
    survey = _candidate(
        "2301.00001",
        "A survey of graph indexes",
        role="survey",
        score=0.8,
        origin="citation_graph",
        origin_detail="cites arxiv:1603.09320",
        record=_record(
            "2301.00001",
            "A survey of graph indexes",
            year=2023,
            venue="ACM CSUR",
            cited_by_count=160,
            abstract="The abstract discusses hnsw and faiss.",
        ),
        signals={"role": "survey", "s1": 0.8, "anchors_hit": ["hnsw", "faiss"]},
    )
    benchmark = _candidate(
        "2401.00001",
        "HNSW benchmark",
        role="benchmark",
        score=0.7,
        origin="keyword_search",
        origin_detail="query: hnsw benchmark",
        record=_record(
            "2401.00001",
            "HNSW benchmark",
            year=2024,
            venue="arXiv",
            venue_type="preprint",
            cited_by_count=9,
        ),
    )
    assert build_reason(original, "original", ["HNSW"], this_year=_YEAR) == (
        "原始论文：仓库 README.md 第 12 行直接引用；标题含 HNSW；IEEE TPAMI 2018，年均被引 310 次"
    )
    assert build_reason(survey, "survey", ["hnsw", "faiss"], this_year=_YEAR) == (
        "综述：引用了仓库原始论文；摘要提到 hnsw、faiss；ACM CSUR 2023，年均被引 40 次"
    )
    assert build_reason(benchmark, "benchmark", ["HNSW"], this_year=_YEAR) == (
        "基准评测：按仓库主题检索得到；标题含 HNSW；arXiv 预印本，年均被引 3 次"
    )


def test_rejected_preview_sorted_by_relevance():
    rows = []
    for index, (arxiv, s1, code) in enumerate(
        (
            ("2000.00001", 0.2, "low_score"),
            ("2000.00002", 0.91, "weak_relevance"),
            ("2000.00003", 0.5, "stale_preprint"),
            ("2000.00004", 0.01, "off_topic"),
            ("2000.00005", 0.4, "non_paper"),
            ("2000.00006", 0.7, "low_quality_venue"),
            ("2000.00007", 0.6, "too_short"),
            ("2000.00008", 0.3, "duplicate"),
            ("2000.00009", 0.8, "retracted"),
            ("2000.00010", 0.15, "no_abstract_no_title"),
            ("2000.00011", 0.05, "off_topic"),
            ("2000.00012", 0.95, "low_score"),
        )
    ):
        rows.append(
            _candidate(
                arxiv,
                f"Paper {index}",
                role="related",
                score=0.0,
                rejected=code,
                signals={"role": "related", "s1": s1, "anchors_hit": []},
            )
        )
    _picks, preview = select_papers({_REPO_A: rows}, per_repo=4, total=8, this_year=_YEAR)
    assert len(preview) == 10
    assert [item["reason_code"] for item in preview[:3]] == ["low_score", "weak_relevance", "retracted"]
    scores = [0.95, 0.91, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.15]
    assert preview[0]["title"] == "Paper 11"
    assert [item["reason_zh"] for item in preview[:3]] == ["综合得分不够", "相关性不够强", "已撤稿"]
    assert scores[0] > scores[1] > scores[2]
