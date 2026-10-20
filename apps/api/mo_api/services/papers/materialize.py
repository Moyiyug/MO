"""Turn user-declared paper URLs into local files PaperQA can read.

Every network read goes through ``notebook_ingest.fetch_bytes`` (SSRF guard on
each redirect hop, byte cap, per-read timeout) and is wrapped in an overall
deadline. Files are cached under ``<paper_index_dir>/files`` keyed by the
normalized source, so a second task with the same paper does not download it
again. arXiv metadata (title, authors, year) becomes the PaperQA citation, so
PaperQA never needs an LLM call to guess one.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

logger = logging.getLogger("mo_api.paper_materialize")

MAX_PAPER_BYTES = 40 * 1024 * 1024
MAX_META_BYTES = 512 * 1024
DOWNLOAD_DEADLINE_S = 120.0
MIN_TEXT_CHARS = 2000
_ARXIV_NEW = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(v\d+)?(?![\d])")
_ARXIV_OLD = re.compile(r"([a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?", re.IGNORECASE)
_ATOM = "{http://www.w3.org/2005/Atom}"


@dataclass
class PaperRef:
    source_url: str
    kind: str  # arxiv | openreview | pdf | page
    fetch_url: str
    arxiv_id: str | None = None


@dataclass
class MaterializedPaper:
    source_url: str
    path: str
    docname: str
    citation: str
    title: str = ""
    authors: list[str] = field(default_factory=list)
    year: str = ""
    arxiv_id: str | None = None
    kind: str = "pdf"  # pdf | text
    content_hash: str = ""

    def to_json(self) -> dict:
        return asdict(self)


@dataclass
class MaterializeFailure:
    source_url: str
    code: str
    message: str  # Chinese, safe to show


def parse_paper_url(raw: str) -> PaperRef | None:
    text = (raw or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered.startswith("arxiv:"):
        text = text.split(":", 1)[1].strip()
        lowered = text.lower()
    if not lowered.startswith(("http://", "https://")):
        match = _ARXIV_NEW.fullmatch(text) or _ARXIV_OLD.fullmatch(text)
        if match:
            arxiv_id = match.group(1)
            return PaperRef(text, "arxiv", f"https://arxiv.org/pdf/{arxiv_id}", arxiv_id)
        return None
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if host.endswith("arxiv.org"):
        path = parts.path
        match = _ARXIV_NEW.search(path) or _ARXIV_OLD.search(path.lstrip("/").split("/", 1)[-1])
        if match:
            arxiv_id = match.group(1)
            return PaperRef(text, "arxiv", f"https://arxiv.org/pdf/{arxiv_id}", arxiv_id)
    if host.endswith("openreview.net"):
        note = (parse_qs(parts.query).get("id") or [""])[0]
        if note:
            return PaperRef(text, "openreview", f"https://openreview.net/pdf?id={note}")
    if parts.path.lower().endswith(".pdf"):
        return PaperRef(text, "pdf", text)
    return PaperRef(text, "page", text)


_BACK_MATTER = re.compile(
    r"^#{1,4}\s*(?:\d+\s+)?(?:references|bibliography|acknowledg(?:e)?ments?)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)


def strip_back_matter(text: str) -> str:
    """Drop the reference list (and anything after it) from an HTML paper.

    Retrieval otherwise returns bibliography chunks that only name other
    papers. Kept when the heading would cut more than half the paper.
    """
    match = _BACK_MATTER.search(text or "")
    if match and match.start() > len(text) * 0.5:
        return text[: match.start()].rstrip()
    return text


def _cache_key(ref: PaperRef) -> str:
    basis = f"arxiv:{ref.arxiv_id}" if ref.arxiv_id else ref.fetch_url
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]


def _docname(authors: list[str], year: str, fallback: str) -> str:
    surname = ""
    if authors:
        surname = re.sub(r"[^A-Za-z\-]", "", authors[0].split()[-1]) or ""
    name = f"{surname}{year}" if surname and year else fallback
    return name[:40] or fallback


def _citation(title: str, authors: list[str], year: str, source: str) -> str:
    who = ", ".join(authors[:3]) + (" et al" if len(authors) > 3 else "")
    bits = [b for b in (who, f"“{title}”" if title else "", year, source) if b]
    return ". ".join(bits)[:400]


async def _arxiv_meta(arxiv_id: str, fetch) -> tuple[str, list[str], str]:
    try:
        got = await fetch(
            f"https://export.arxiv.org/api/query?id_list={arxiv_id}", max_bytes=MAX_META_BYTES
        )
        root = ElementTree.fromstring(got.data)
        entry = root.find(f"{_ATOM}entry")
        if entry is None:
            return "", [], ""
        title = " ".join((entry.findtext(f"{_ATOM}title") or "").split())
        authors = [
            " ".join((a.findtext(f"{_ATOM}name") or "").split())
            for a in entry.findall(f"{_ATOM}author")
        ]
        year = (entry.findtext(f"{_ATOM}published") or "")[:4]
        return title, [a for a in authors if a], year
    except Exception:  # noqa: BLE001 - metadata is optional
        logger.info("PAPER_ARXIV_META_FAILED id=%s", arxiv_id)
        return "", [], ""


_PDF_META = re.compile(r'<meta[^>]+name=["\']citation_pdf_url["\'][^>]+content=["\']([^"\']+)', re.I)
_TITLE_META = re.compile(r'<meta[^>]+name=["\']citation_title["\'][^>]+content=["\']([^"\']+)', re.I)


async def materialize_paper(
    raw_url: str, *, cache_dir: str | Path, fetch=None
) -> MaterializedPaper | MaterializeFailure:
    """Download (or reuse) one paper. Never raises for network/content problems."""
    from mo_api.services.notebook_ingest import SourceIngestError, fetch_bytes, html_to_text

    fetch = fetch or (lambda url, max_bytes=MAX_PAPER_BYTES: fetch_bytes(url, max_bytes=max_bytes))
    ref = parse_paper_url(raw_url)
    if ref is None:
        return MaterializeFailure(raw_url, "PAPER_URL_INVALID", "论文链接格式无法识别（支持 arXiv、OpenReview、PDF 直链或论文网页）。")
    root = Path(cache_dir) / "files"
    root.mkdir(parents=True, exist_ok=True)
    key = _cache_key(ref)
    meta_path = root / f"{key}.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text("utf-8"))
            if Path(meta["path"]).exists():
                meta["source_url"] = raw_url
                return MaterializedPaper(**meta)
        except Exception:  # noqa: BLE001 - rebuild a broken cache entry
            pass

    async def _download() -> MaterializedPaper | MaterializeFailure:
        title, authors, year = "", [], ""
        if ref.arxiv_id:
            title, authors, year = await _arxiv_meta(ref.arxiv_id, fetch)
        try:
            got = await fetch(ref.fetch_url)
        except SourceIngestError as exc:
            if not ref.arxiv_id:
                return MaterializeFailure(raw_url, exc.code, f"论文下载失败：{exc.message}")
            # Oversized or unreachable arXiv PDF: the arXiv HTML rendering
            # carries the same text without figures.
            got = None
            for host in ("arxiv.org/html", "ar5iv.labs.arxiv.org/html"):
                try:
                    got = await fetch(f"https://{host}/{ref.arxiv_id}", max_bytes=MAX_PAPER_BYTES)
                    break
                except SourceIngestError:
                    continue
            if got is None:
                return MaterializeFailure(raw_url, exc.code, f"论文下载失败：{exc.message}")
        data = got.data
        kind = "pdf"
        if data[:5] != b"%PDF-":
            text_html = data.decode(got.charset or "utf-8", errors="replace")
            pdf_link = _PDF_META.search(text_html)
            if pdf_link and ref.kind == "page" and not ref.arxiv_id:
                title = title or " ".join((_TITLE_META.search(text_html) or [None, ""])[1].split())
                try:
                    got = await fetch(pdf_link.group(1))
                    data = got.data
                except SourceIngestError as exc:
                    return MaterializeFailure(raw_url, exc.code, f"论文 PDF 下载失败：{exc.message}")
            if data[:5] != b"%PDF-":
                page_title, body = html_to_text(text_html)
                body = strip_back_matter(body)
                if len(body) < MIN_TEXT_CHARS:
                    return MaterializeFailure(raw_url, "PAPER_NOT_FULLTEXT", "该链接没有返回论文 PDF 或足够长的正文（可能需要登录或付费）。")
                title = title or page_title
                data = body.encode("utf-8")
                kind = "text"
        digest = hashlib.sha256(data).hexdigest()
        path = root / f"{key}.{'pdf' if kind == 'pdf' else 'txt'}"
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        fallback = f"arXiv{ref.arxiv_id}" if ref.arxiv_id else f"paper-{digest[:6]}"
        paper = MaterializedPaper(
            source_url=raw_url,
            path=str(path),
            docname=_docname(authors, year, fallback),
            citation=_citation(title, authors, year, f"arXiv:{ref.arxiv_id}" if ref.arxiv_id else ref.fetch_url),
            title=title,
            authors=authors,
            year=year,
            arxiv_id=ref.arxiv_id,
            kind=kind,
            content_hash=digest,
        )
        meta_path.write_text(json.dumps(paper.to_json(), ensure_ascii=False), "utf-8")
        return paper

    try:
        return await asyncio.wait_for(_download(), timeout=DOWNLOAD_DEADLINE_S)
    except asyncio.TimeoutError:
        return MaterializeFailure(raw_url, "PAPER_DOWNLOAD_TIMEOUT", "论文下载超时（超过 2 分钟）。")


async def materialize_papers(
    urls: list[str], *, cache_dir: str | Path, fetch=None
) -> tuple[list[MaterializedPaper], list[MaterializeFailure]]:
    papers: list[MaterializedPaper] = []
    failures: list[MaterializeFailure] = []
    seen: set[str] = set()
    for url in urls:
        result = await materialize_paper(url, cache_dir=cache_dir, fetch=fetch)
        if isinstance(result, MaterializeFailure):
            failures.append(result)
            continue
        if result.content_hash in seen:
            continue
        seen.add(result.content_hash)
        # Distinct docnames keep PaperQA citations unambiguous.
        names = {p.docname for p in papers}
        if result.docname in names:
            suffix = 2
            while f"{result.docname}{chr(96 + suffix)}" in names:
                suffix += 1
            result.docname = f"{result.docname}{chr(96 + suffix)}"
        papers.append(result)
    return papers, failures
