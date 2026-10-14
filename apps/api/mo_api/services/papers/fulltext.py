"""Turn downloaded arXiv HTML or PDF bytes into sectioned plain text.

pypdf is imported only while reading a PDF, so importing this module does not
require the library. Cache layout is added with load_paper_text.
"""

from __future__ import annotations

import base64
import io
import logging
import re
from dataclasses import dataclass
from html.parser import HTMLParser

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
