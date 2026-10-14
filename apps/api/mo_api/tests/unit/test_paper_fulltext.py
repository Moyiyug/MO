"""Offline full-text parsing. HTML fixture and a tiny local PDF. No network."""

from __future__ import annotations

import base64
from pathlib import Path

from sqlalchemy import create_engine
from sqlmodel import SQLModel

from mo_api.adapters.paper_sources.registry import SourceRegistry
from mo_api.config import Settings
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.papers.fulltext import (
    PaperText,
    abstract_only,
    load_paper_text,
    parse_arxiv_html,
    parse_pdf_base64,
    select_excerpts,
)
from mo_api.storage import tables as _tables  # noqa: F401
from mo_api.storage.paper_repository import PaperRepository

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "papers"


def _html() -> str:
    return (_FIXTURES / "arxiv_html_min.html").read_text(encoding="utf-8")


def _record() -> PaperRecord:
    return PaperRecord(
        ids=PaperIds(arxiv_id="1603.09320"),
        title="HNSW",
        abstract="A hierarchical navigable small world graph.",
        sources=["arxiv"],
    )


def test_html_sections_and_drop_references():
    text = parse_arxiv_html(_html(), max_chars=8000)
    keys = [key for key, _title, _body in text.sections]
    assert "introduction" in keys
    assert "method" in keys
    assert "experiments" in keys
    assert "abstract" in keys
    assert "Should be dropped" not in text.joined()
    assert text.kind == "arxiv_html"


def test_html_keeps_table_cells():
    text = parse_arxiv_html(_html(), max_chars=8000)
    assert "Recall | 0.95" in text.joined()


def test_html_math_alttext():
    text = parse_arxiv_html(_html(), max_chars=8000)
    joined = text.joined()
    assert "E=mc^2" in joined
    assert "SHOULD_SKIP" not in joined


def test_pdf_parse_sections():
    payload = (_FIXTURES / "tiny.pdf").read_bytes()
    assert len(payload) < 20_000
    text = parse_pdf_base64(base64.b64encode(payload).decode("ascii"), max_chars=8000)
    bodies = {key: body for key, _title, body in text.sections}
    assert text.kind == "pdf"
    assert "graph" in bodies["introduction"].lower()
    assert "0.95" in bodies["experiments"]


def test_pdf_dehyphenate(monkeypatch):
    monkeypatch.setattr(
        "mo_api.services.papers.fulltext._pdf_text",
        lambda _payload: "1 Introduction\nlay-\nered search\n",
    )
    text = parse_pdf_base64(base64.b64encode(b"ignored").decode("ascii"), max_chars=8000)
    assert "layered search" in text.joined()


def test_pdf_failure_falls_back_to_abstract(monkeypatch, caplog):
    import pypdf

    class _Boom:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("bad pdf")

    monkeypatch.setattr(pypdf, "PdfReader", _Boom)
    with caplog.at_level("WARNING"):
        text = parse_pdf_base64(base64.b64encode(b"%PDF-broken").decode("ascii"), max_chars=8000, record=_record())
    assert text.kind == "abstract_only"
    assert text.joined() == abstract_only(_record()).joined()
    assert "hierarchical navigable" in text.joined()
    assert "PAPER_PDF_PARSE_FAILED key=arxiv:1603.09320" in caplog.text


def _cache(tmp_path, monkeypatch) -> PaperRepository:
    monkeypatch.setattr("mo_api.storage.paper_repository._fulltext_limit", lambda: 24000)
    engine = create_engine(f"sqlite:///{tmp_path / 'papers.db'}")
    SQLModel.metadata.create_all(engine)
    return PaperRepository(engine)


def _settings() -> Settings:
    return Settings(_env_file=None, paper_scout_fulltext_chars=8000)


class _BoomSource:
    name = "arxiv"

    def __init__(self) -> None:
        self.calls = 0

    async def fulltext(self, record):
        self.calls += 1
        raise AssertionError("source should not be called")


class _HtmlSource:
    name = "arxiv"

    async def fulltext(self, record):
        return ("arxiv_html", _html())


def test_load_uses_cache_without_network(tmp_path, monkeypatch):
    import asyncio

    record = _record()
    parsed = parse_arxiv_html(_html(), max_chars=8000)
    cache = _cache(tmp_path, monkeypatch)
    from mo_api.services.papers.fulltext import _dump

    cache.upsert_record(record, fulltext_kind=parsed.kind, fulltext=_dump(parsed))
    source = _BoomSource()
    registry = SourceRegistry([source])
    registry.mark("arxiv", "ok")
    loaded = asyncio.run(load_paper_text(registry, cache, record, _settings()))
    assert source.calls == 0
    assert "HNSW is a small-world graph" in loaded.joined()
    assert loaded.kind == "arxiv_html"


def test_load_writes_cache(tmp_path, monkeypatch):
    import asyncio

    record = _record()
    cache = _cache(tmp_path, monkeypatch)
    registry = SourceRegistry([_HtmlSource()])
    registry.mark("arxiv", "ok")
    loaded = asyncio.run(load_paper_text(registry, cache, record, _settings()))
    stored = cache.get_record(record.ids.key)
    assert stored is not None
    assert stored[1] == "arxiv_html"
    assert "HNSW is a small-world graph" in (stored[2] or "")
    assert loaded.kind == "arxiv_html"
    source = _BoomSource()
    again = SourceRegistry([source])
    again.mark("arxiv", "ok")
    cached = asyncio.run(load_paper_text(again, cache, record, _settings()))
    assert source.calls == 0
    assert "small-world" in cached.joined()


def test_select_excerpts_quota_and_numeric_priority():
    text = PaperText(
        kind="pdf",
        sections=[
            ("abstract", "Abstract", "Short abstract."),
            ("introduction", "1 Introduction", "I" * 3000),
            (
                "experiments",
                "4 Experiments",
                "A qualitative remark about behavior.\nRecall reaches 0.95 on sift.",
            ),
        ],
    )
    excerpts = select_excerpts(text, budget=5000)
    assert excerpts.index("0.95") < excerpts.index("qualitative")
    assert "[Abstract]" in excerpts
    assert "[1 Introduction]" in excerpts
    tight = select_excerpts(text, budget=200)
    assert len(tight) <= 200
    assert tight.startswith("[Abstract]\nShort abstract.")


def test_module_import_does_not_require_pypdf():
    source = Path(__file__).resolve().parents[2] / "services" / "papers" / "fulltext.py"
    text = source.read_text(encoding="utf-8")
    header = text.split("def _pdf_text", 1)[0]
    assert "import pypdf" not in header
    assert "from pypdf" not in header
