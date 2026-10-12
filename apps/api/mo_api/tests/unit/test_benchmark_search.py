from mo_api.adapters.paper_research.benchmark_search import (
    benchmark_queries,
    method_names_from_repos,
    method_number_excerpt,
)


def test_names_and_queries_carry_method_names():
    names = method_names_from_repos(["https://github.com/nmslib/hnswlib", "https://github.com/spotify/annoy/"])
    assert names == ["hnswlib", "annoy"]
    queries = benchmark_queries(names)
    assert queries and all("hnswlib" in q or "annoy" in q for q in queries)
    assert any("ann-benchmarks" in q for q in queries)
    assert benchmark_queries(["only"]) == []


def test_excerpt_keeps_number_lines_naming_a_method():
    text = "Intro text without numbers about vectors.\nhnswlib reaches 0.95 recall at 5000 QPS.\nLuceneHnsw 0.953 2237\nannoy builds in 12 s."
    out = method_number_excerpt(text, ["hnswlib", "annoy"])
    assert "hnswlib reaches 0.95" in out and "annoy builds in 12 s." in out
    assert "Intro" not in out and "LuceneHnsw" not in out
