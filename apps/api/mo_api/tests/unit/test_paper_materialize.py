"""Paper URL materialization for PaperQA: parsing, download, cache, guards."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from mo_api.services.notebook_ingest import SourceIngestError
from mo_api.services.papers.materialize import (
    MaterializedPaper,
    MaterializeFailure,
    materialize_paper,
    materialize_papers,
    parse_paper_url,
    strip_back_matter,
)

_ARXIV_ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry>
<title>Efficient and robust approximate nearest neighbor search using HNSW graphs</title>
<author><name>Yu. A. Malkov</name></author><author><name>D. A. Yashunin</name></author>
<published>2016-03-30T00:00:00Z</published></entry></feed>"""
_PDF = b"%PDF-1.4\n" + b"x" * 200


@dataclass
class _Got:
    data: bytes
    content_type: str = "application/pdf"
    charset: str | None = None
    final_url: str = ""


class _Fetch:
    def __init__(self, routes: dict):
        self.routes = routes
        self.calls: list[str] = []

    async def __call__(self, url, max_bytes=None):
        self.calls.append(url)
        for prefix, value in self.routes.items():
            if url.startswith(prefix):
                if isinstance(value, Exception):
                    raise value
                return _Got(value)
        raise SourceIngestError("URL_FETCH_FAILED", "网页返回 HTTP 404，无法读取")


@pytest.mark.parametrize(
    ("raw", "arxiv_id"),
    [
        ("https://arxiv.org/abs/1603.09320", "1603.09320"),
        ("https://arxiv.org/abs/1603.09320v4", "1603.09320"),
        ("https://arxiv.org/pdf/1506.02640v5", "1506.02640"),
        ("http://export.arxiv.org/abs/2304.00501", "2304.00501"),
        ("arXiv:1603.09320", "1603.09320"),
        ("1603.09320", "1603.09320"),
        ("https://arxiv.org/abs/cs/0101001", "cs/0101001"),
    ],
)
def test_parse_arxiv_forms(raw, arxiv_id):
    ref = parse_paper_url(raw)
    assert ref is not None and ref.kind == "arxiv"
    assert ref.arxiv_id == arxiv_id
    assert ref.fetch_url == f"https://arxiv.org/pdf/{arxiv_id}"


def test_parse_other_forms():
    assert parse_paper_url("https://openreview.net/forum?id=abc").fetch_url == "https://openreview.net/pdf?id=abc"
    assert parse_paper_url("https://x.org/paper.pdf").kind == "pdf"
    assert parse_paper_url("https://x.org/paper").kind == "page"
    # Local paths are never accepted: task input must not read server files.
    assert parse_paper_url("/etc/passwd") is None
    assert parse_paper_url("README.md") is None
    assert parse_paper_url("file:///etc/passwd") is None


@pytest.mark.asyncio
async def test_arxiv_pdf_with_metadata_and_cache(tmp_path):
    fetch = _Fetch({"https://export.arxiv.org/api/query": _ARXIV_ATOM, "https://arxiv.org/pdf/1603.09320": _PDF})
    paper = await materialize_paper("https://arxiv.org/abs/1603.09320", cache_dir=tmp_path, fetch=fetch)
    assert isinstance(paper, MaterializedPaper)
    assert paper.kind == "pdf" and paper.docname == "Malkov2016"
    assert "Malkov" in paper.citation and "arXiv:1603.09320" in paper.citation
    assert paper.title.startswith("Efficient and robust")
    calls = len(fetch.calls)
    again = await materialize_paper("arXiv:1603.09320", cache_dir=tmp_path, fetch=fetch)
    assert isinstance(again, MaterializedPaper) and again.path == paper.path
    assert again.source_url == "arXiv:1603.09320"
    assert len(fetch.calls) == calls  # second task reuses the file


@pytest.mark.asyncio
async def test_oversized_arxiv_pdf_falls_back_to_html(tmp_path):
    body = "<html><body><h1>A Review of YOLO</h1>" + "<p>" + ("YOLO detects objects. " * 200) + "</p></body></html>"
    fetch = _Fetch(
        {
            "https://export.arxiv.org/api/query": _ARXIV_ATOM,
            "https://arxiv.org/pdf/": SourceIngestError("URL_TOO_LARGE", "网页内容超过 40 MB 上限。"),
            "https://arxiv.org/html/": body.encode(),
        }
    )
    paper = await materialize_paper("arXiv:2304.00501", cache_dir=tmp_path, fetch=fetch)
    assert isinstance(paper, MaterializedPaper) and paper.kind == "text"
    assert paper.path.endswith(".txt")


@pytest.mark.asyncio
async def test_landing_page_follows_citation_pdf_url(tmp_path):
    page = b'<html><head><meta name="citation_title" content="Some Paper"><meta name="citation_pdf_url" content="https://x.org/p.pdf"></head></html>'
    fetch = _Fetch({"https://x.org/landing": page, "https://x.org/p.pdf": _PDF})
    paper = await materialize_paper("https://x.org/landing", cache_dir=tmp_path, fetch=fetch)
    assert isinstance(paper, MaterializedPaper) and paper.kind == "pdf"
    assert paper.title == "Some Paper"


@pytest.mark.asyncio
async def test_short_page_is_not_fulltext(tmp_path):
    fetch = _Fetch({"https://x.org/paywall": b"<html><body>Sign in to read</body></html>"})
    result = await materialize_paper("https://x.org/paywall", cache_dir=tmp_path, fetch=fetch)
    assert isinstance(result, MaterializeFailure) and result.code == "PAPER_NOT_FULLTEXT"


@pytest.mark.asyncio
async def test_private_address_is_blocked_by_real_fetcher(tmp_path):
    result = await materialize_paper("http://127.0.0.1/paper.pdf", cache_dir=tmp_path)
    assert isinstance(result, MaterializeFailure)
    assert result.code == "URL_BLOCKED"
    assert "下载失败" in result.message


@pytest.mark.asyncio
async def test_duplicate_papers_and_docname_collisions(tmp_path):
    other = _ARXIV_ATOM.replace(b"2016-03-30", b"2016-05-01")
    fetch = _Fetch(
        {
            "https://export.arxiv.org/api/query?id_list=1603.09320": _ARXIV_ATOM,
            "https://export.arxiv.org/api/query?id_list=1605.00001": other,
            "https://arxiv.org/pdf/1603.09320": _PDF,
            "https://arxiv.org/pdf/1605.00001": _PDF + b"different",
        }
    )
    papers, failures = await materialize_papers(
        ["arXiv:1603.09320", "https://arxiv.org/abs/1603.09320", "arXiv:1605.00001", "not a url"],
        cache_dir=tmp_path,
        fetch=fetch,
    )
    assert [p.docname for p in papers] == ["Malkov2016", "Malkov2016b"]
    assert [f.code for f in failures] == ["PAPER_URL_INVALID"]


def test_strip_back_matter_keeps_body():
    text = "# T\n" + "body\n" * 100 + "## References\n[1] a\n[2] b\n"
    assert "References" not in strip_back_matter(text)
    early = "# T\n## References\n" + "body\n" * 100
    assert strip_back_matter(early) == early
