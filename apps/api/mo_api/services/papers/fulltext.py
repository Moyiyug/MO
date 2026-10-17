"""Turn downloaded arXiv HTML or PDF bytes into sectioned plain text.

pypdf is imported only while reading a PDF, so importing this module does not
require the library.

Cached full text is JSON in ``paper_records.fulltext`` (the column
``fulltext_kind`` is the ``PaperText.kind``):

``{"v": 1, "joined": "<PaperText.joined()>", "sections": [["key", "title", "body"], ...]}``
"""

from __future__ import annotations

import base64
import io
import json
import logging
import re
from dataclasses import dataclass
from html.parser import HTMLParser

from mo_api.adapters.paper_sources.base import SourceBudgetExceeded, SourceUnavailable
from mo_api.models.paper import FulltextKind, PaperRecord

logger = logging.getLogger(__name__)

SECTION_KEYS = ("abstract", "introduction", "method", "experiments", "limitations", "other")
SECTION_PATTERNS = {
    "introduction": r"introduction",
    "method": r"method|approach|algorithm|our model|proposed|framework",
    "experiments": r"experiment|evaluation|results|benchmark",
    "limitations": r"limitation|discussion|conclusion|future work",
}
DROP_SECTIONS = r"references|bibliography|acknowledg|appendix"
_HEADING = "\n\x1fH\x1f"
_NUMBER_PREFIX = re.compile(r"^(?:(?:\d+\.)*\d+|[IVXLC]+)\.?\s+", re.IGNORECASE)
_HYPHEN_BREAK = re.compile(r"([A-Za-z])-\n([A-Za-z])")


@dataclass
class PaperText:
    kind: FulltextKind
    sections: list[tuple[str, str, str]]

    def joined(self) -> str:
        parts: list[str] = []
        for _key, title, body in self.sections:
            if title:
                parts.append(title)
            if body:
                parts.append(body)
        return "\n".join(parts).strip()


def parse_arxiv_html(html: str, *, max_chars: int) -> PaperText:
    parser = _ArxivHTML()
    parser.feed(html or "")
    parser.close()
    sections = _sections_from_marked(parser.text())
    return PaperText(kind="arxiv_html", sections=_trim(sections, max_chars))


def parse_pdf_base64(b64: str, *, max_chars: int, record: PaperRecord | None = None) -> PaperText:
    key = record.ids.key if record is not None else "unknown"
    try:
        payload = base64.b64decode(b64 or "", validate=False)
        plain = _dehyphenate(_pdf_text(payload))
    except Exception:
        logger.warning("PAPER_PDF_PARSE_FAILED key=%s", key)
        if record is not None:
            return abstract_only(record)
        return PaperText(kind="abstract_only", sections=[("abstract", "Abstract", "")])
    return PaperText(kind="pdf", sections=_trim(_sections_from_plain(plain), max_chars))


def abstract_only(record: PaperRecord) -> PaperText:
    return PaperText(kind="abstract_only", sections=[("abstract", "Abstract", (record.abstract or "").strip())])


_EXCERPT_LIMITS = {
    "abstract": None,
    "introduction": 2500,
    "method": 3500,
    "experiments": 3000,
    "limitations": 1500,
}


def select_excerpts(text: PaperText, budget: int) -> str:
    """Fill the card budget. Experiment paragraphs with numbers come first."""
    if budget <= 0:
        return ""
    grouped: dict[str, list[tuple[str, str]]] = {key: [] for key in SECTION_KEYS}
    for key, title, body in text.sections:
        grouped.setdefault(key, []).append((title or key, body))
    result = ""
    for key, limit in _EXCERPT_LIMITS.items():
        items = grouped.get(key) or []
        body = _excerpt_body(key, items, limit)
        if not body:
            continue
        label = items[0][0] or key
        piece = f"[{label}]\n{body}"
        addition = piece if not result else "\n" + piece
        room = budget - len(result)
        if room <= 0:
            break
        if len(addition) > room:
            result += addition[:room].rstrip()
            break
        result += addition
    return result


async def load_paper_text(reg, repo_cache, record: PaperRecord, settings) -> PaperText:
    """Use the cached parse when present. Otherwise download, parse, and store it."""
    cached = repo_cache.get_record(record.ids.key)
    if cached is not None and cached[2]:
        loaded = _from_cache(cached[1], cached[2], record)
        if loaded is not None:
            return loaded
    max_chars = int(settings.paper_scout_fulltext_chars)
    try:
        text = await _download_text(reg, record, max_chars, settings)
    except SourceBudgetExceeded:
        # The request cap is spent: keep the paper on its abstract instead of losing the whole scout.
        return abstract_only(record)
    repo_cache.upsert_record(record, fulltext_kind=text.kind, fulltext=_dump(text))
    return text


async def fetch_oa_pdf(http, record: PaperRecord) -> str | None:
    """Download an open-access PDF and return base64. None when it is not a PDF."""
    urls = [url for url in (record.pdf_url, record.oa_url) if url]
    for url in urls:
        try:
            response = await http.get(url, source="oa", accept_bytes=True)
        except SourceBudgetExceeded:
            raise
        except SourceUnavailable:
            continue
        except Exception:
            logger.info("paper oa pdf failed")
            continue
        if response is None or response.status_code != 200:
            continue
        content_type = ""
        headers = getattr(response, "headers", {}) or {}
        if hasattr(headers, "get"):
            content_type = headers.get("content-type", "") or ""
        path = url.split("?", 1)[0].lower()
        if "pdf" not in content_type.lower() and not path.endswith(".pdf"):
            continue
        content = getattr(response, "content", b"") or b""
        if not content:
            continue
        return base64.b64encode(content).decode("ascii")
    return None


async def _download_text(reg, record: PaperRecord, max_chars: int, settings=None) -> PaperText:
    http = _registry_http(reg)
    if http is not None:
        from mo_api.services.papers.fulltext_chain import fetch_fulltext

        if settings is None:
            from mo_api.config import get_settings

            settings = get_settings()
        downloaded = await fetch_fulltext(http, record, settings)
        parsed = _parse_download(downloaded, record, max_chars)
        if parsed is not None and parsed.joined():
            return parsed
        return abstract_only(record)
    for source in list(reg.available()) if record.ids.arxiv_id else []:
        if getattr(source, "name", "") != "arxiv" or not hasattr(source, "fulltext"):
            continue
        try:
            downloaded = await source.fulltext(record)
        except SourceBudgetExceeded:
            raise
        except Exception:
            downloaded = None
        parsed = _parse_download(downloaded, record, max_chars)
        if parsed is not None:
            return parsed
    encoded = await _oa_from_registry(reg, record)
    if encoded:
        return parse_pdf_base64(encoded, max_chars=max_chars, record=record)
    return abstract_only(record)


def _registry_http(reg):
    sources = list(getattr(reg, "_sources", [])) or list(getattr(reg, "available", lambda: [])())
    for source in sources:
        http = getattr(source, "http", None)
        if http is not None and hasattr(http, "get"):
            return http
    return None


def _parse_download(downloaded, record: PaperRecord, max_chars: int) -> PaperText | None:
    if not downloaded or not isinstance(downloaded, tuple) or len(downloaded) != 2:
        return None
    kind, payload = downloaded
    if kind == "arxiv_html" and payload:
        return parse_arxiv_html(payload, max_chars=max_chars)
    if kind == "pdf" and payload:
        return parse_pdf_base64(payload, max_chars=max_chars, record=record)
    return None


async def _oa_from_registry(reg, record: PaperRecord) -> str | None:
    sources = list(getattr(reg, "_sources", [])) or list(reg.available())
    for source in sources:
        http = getattr(source, "http", None)
        if http is None:
            continue
        encoded = await fetch_oa_pdf(http, record)
        if encoded:
            return encoded
    return None


def _dump(text: PaperText) -> str:
    return json.dumps(
        {"v": 1, "joined": text.joined(), "sections": [list(section) for section in text.sections]},
        ensure_ascii=False,
    )


def _from_cache(kind: str | None, payload: str, record: PaperRecord) -> PaperText | None:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return None
    raw_sections = data.get("sections") if isinstance(data, dict) else None
    if not isinstance(raw_sections, list) or not raw_sections:
        return None
    sections: list[tuple[str, str, str]] = []
    for item in raw_sections:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            return None
        sections.append((str(item[0]), str(item[1]), str(item[2])))
    resolved = kind if kind in {"arxiv_html", "pdf", "abstract_only"} else "abstract_only"
    return PaperText(kind=resolved, sections=sections)


def _excerpt_body(key: str, items: list[tuple[str, str]], limit: int | None) -> str:
    bodies = [body for _title, body in items if body]
    if key == "experiments":
        paragraphs: list[str] = []
        for body in bodies:
            paragraphs.extend(part for part in re.split(r"\n+", body) if part.strip())
        numbered = [part for part in paragraphs if re.search(r"\d", part)]
        plain = [part for part in paragraphs if part not in numbered]
        text = "\n".join(numbered + plain)
    else:
        text = "\n".join(bodies)
    if limit is None:
        return text
    return text[:limit]


def _pdf_text(payload: bytes) -> str:
    import pypdf

    reader = pypdf.PdfReader(io.BytesIO(payload))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def _dehyphenate(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    return _HYPHEN_BREAK.sub(r"\1\2", normalized)


class _ArxivHTML(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._out: list[str] = []
        self._math = 0
        self._table = 0
        self._figure = 0
        self._caption = 0
        self._cell: list[str] | None = None
        self._row: list[str] = []

    def text(self) -> str:
        return "".join(self._out)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        values = {key.lower(): value or "" for key, value in attrs}
        if name == "math":
            self._math += 1
            alt = values.get("alttext")
            if alt:
                self._emit(alt + " ")
            return
        if self._math:
            return
        if name in {"h2", "h3"}:
            self._emit(_HEADING)
            return
        if name == "table":
            self._table += 1
        elif name == "tr" and self._table:
            self._row = []
        elif name in {"td", "th"} and self._table:
            self._cell = []
        elif name == "figure":
            self._figure += 1
        elif name == "figcaption":
            self._caption += 1
        elif name == "br":
            self._emit("\n")
        elif name == "p":
            self._emit("\n")

    def handle_endtag(self, tag: str) -> None:
        name = tag.lower()
        if name == "math" and self._math:
            self._math -= 1
            return
        if self._math:
            return
        if name in {"h2", "h3"}:
            self._emit("\n")
            return
        if name in {"td", "th"} and self._cell is not None:
            self._row.append(re.sub(r"\s+", " ", "".join(self._cell)).strip())
            self._cell = None
            return
        if name == "tr" and self._table and self._row:
            self._emit(" | ".join(cell for cell in self._row if cell) + "\n")
            self._row = []
            return
        if name == "table" and self._table:
            self._table -= 1
        elif name == "figcaption" and self._caption:
            self._caption -= 1
        elif name == "figure" and self._figure:
            self._figure -= 1

    def handle_data(self, data: str) -> None:
        if self._math or not data:
            return
        if self._figure and not self._caption:
            return
        if self._cell is not None:
            self._cell.append(data)
            return
        if self._table:
            return
        self._emit(data)

    def _emit(self, text: str) -> None:
        self._out.append(text)


def _sections_from_marked(text: str) -> list[tuple[str, str, str]]:
    chunks = text.split(_HEADING)
    sections: list[tuple[str, str, str]] = []
    preamble = _clean_body(chunks[0])
    if preamble:
        sections.append(("other", "", preamble))
    for chunk in chunks[1:]:
        lines = chunk.split("\n", 1)
        title = re.sub(r"\s+", " ", lines[0]).strip()
        body = _clean_body(lines[1] if len(lines) > 1 else "")
        key = _classify(title)
        if key == "drop":
            break
        sections.append((key, title, body))
    return sections


def _sections_from_plain(text: str) -> list[tuple[str, str, str]]:
    sections: list[tuple[str, str, str]] = []
    title = ""
    key = "other"
    buffer: list[str] = []

    def flush() -> None:
        body = _clean_body("\n".join(buffer))
        if title or body:
            sections.append((key, title, body))

    for line in text.split("\n"):
        heading = _heading_key(line)
        if heading is None:
            buffer.append(line)
            continue
        if heading == "drop":
            flush()
            return sections
        flush()
        buffer = []
        key, title = heading, line.strip()
    flush()
    return sections


def _heading_key(line: str) -> str | None:
    stripped = re.sub(r"\s+", " ", line).strip()
    if not stripped or len(stripped) > 80:
        return None
    cleaned = _NUMBER_PREFIX.sub("", stripped)
    key = _classify(stripped)
    if key != "other":
        return key
    if _NUMBER_PREFIX.match(stripped) and cleaned and len(cleaned.split()) <= 6:
        return "other"
    return None


def _classify(title: str) -> str:
    cleaned = _NUMBER_PREFIX.sub("", title.strip())
    if re.search(DROP_SECTIONS, cleaned, re.IGNORECASE):
        return "drop"
    if re.search(r"\babstract\b", cleaned, re.IGNORECASE):
        return "abstract"
    for key, pattern in SECTION_PATTERNS.items():
        if re.search(pattern, cleaned, re.IGNORECASE):
            return key
    return "other"


def _clean_body(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    compact = "\n".join(line for line in lines if line)
    return re.sub(r"\n{3,}", "\n\n", compact).strip()


def _trim(sections: list[tuple[str, str, str]], max_chars: int) -> list[tuple[str, str, str]]:
    if max_chars < 0:
        max_chars = 0
    kept: list[tuple[str, str, str]] = []
    used = 0
    for key, title, body in sections:
        room = max_chars - used
        if room <= 0:
            break
        chunk = body[:room]
        kept.append((key, title, chunk))
        used += len(chunk)
    return kept
