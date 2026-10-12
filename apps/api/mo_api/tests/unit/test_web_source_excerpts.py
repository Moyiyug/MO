"""Web evidence keeps scraped page text instead of a bare URL."""

from __future__ import annotations

from mo_api.adapters.paper_research.gpt_researcher_adapter import _web_sources


class _Researcher:
    def __init__(self, sources):
        self._sources = sources

    def get_research_sources(self):
        return self._sources


def test_scraped_content_becomes_the_summary_with_numeric_paragraphs_first():
    page = "\n".join(
        ["Intro paragraph about vector search libraries and their history."] * 40
        + ["hnswlib reached recall 0.98 at 1.2 ms per query on SIFT1M with M=16."]
    )
    sources = _web_sources(["https://a.example"], _Researcher([{"url": "https://a.example", "raw_content": page}]))
    assert "recall 0.98" in sources[0].summary
    assert len(sources[0].summary) <= 1500


def test_missing_content_falls_back_to_the_url_marker():
    sources = _web_sources(["https://b.example"], _Researcher([{"url": "https://b.example", "raw_content": ""}]))
    assert sources[0].summary == "Web source: https://b.example"
    assert _web_sources(["https://c.example"])[0].summary == "Web source: https://c.example"


def test_tokens_in_scraped_text_are_redacted():
    page = "Example config api_key=sk-secret-value and more text about ANN benchmarks here."
    sources = _web_sources(["https://d.example"], _Researcher([{"url": "https://d.example", "content": page}]))
    assert "sk-secret-value" not in sources[0].summary
