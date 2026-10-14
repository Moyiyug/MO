"""arXiv metadata, search, and full-text download. Parsing of the bytes is later."""

from __future__ import annotations

import base64
import re
import xml.etree.ElementTree as ET

from mo_api.adapters.paper_sources.base import PaperSource, SourceUnavailable
from mo_api.adapters.paper_sources.registry import register_source
from mo_api.models.paper import PaperIds, PaperRecord, normalize_arxiv_id, normalize_doi

API = "http://export.arxiv.org/api/query"
_ATOM = "{http://www.w3.org/2005/Atom}"
_ARXIV_NS = "{http://arxiv.org/schemas/atom}"
_SPACE = re.compile(r"\s+")
_SYNTAX = re.compile(r"[:()\[\]{}]")
_BATCH = 20


def build_search_query(query: str) -> str:
    """Wrap cleaned text as all:"...". Quoted phrases stay quoted. Drop arXiv syntax."""
    pieces: list[str] = []
    for match in re.finditer(r'"([^"]*)"|([^"]+)', query):
        raw = match.group(1) if match.group(1) is not None else match.group(2)
        cleaned = _SPACE.sub(" ", _SYNTAX.sub(" ", raw or "")).strip()
        if cleaned:
            pieces.append(f'all:"{cleaned}"')
    if not pieces:
        return 'all:""'
    return "+AND+".join(pieces)


def parse_feed(xml_text: str) -> list[PaperRecord]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    records: list[PaperRecord] = []
    for entry in root.findall(f"{_ATOM}entry"):
        record = _entry_to_record(entry)
        if record is not None:
            records.append(record)
    return records


def _squash(value: str | None) -> str:
    return _SPACE.sub(" ", value or "").strip()


def _entry_to_record(entry: ET.Element) -> PaperRecord | None:
    id_text = _text(entry, "id")
    arxiv_id = normalize_arxiv_id(id_text)
    title = _squash(_text(entry, "title"))
    if not arxiv_id or not title or title.lower() == "error":
        return None
    summary = _squash(_text(entry, "summary"))
    published = _text(entry, "published") or ""
    year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
    authors = [_squash(name.text) for name in entry.findall(f"{_ATOM}author/{_ATOM}name") if name.text]
    doi = normalize_doi(_text_ns(entry, _ARXIV_NS, "doi"))
    journal = _squash(_text_ns(entry, _ARXIV_NS, "journal_ref"))
    concepts = []
    for category in entry.findall(f"{_ATOM}category"):
        term = (category.attrib.get("term") or "").strip()
        if term:
            concepts.append(term)
    ids = PaperIds(arxiv_id=arxiv_id, doi=doi)
    return PaperRecord(
        ids=ids,
        title=title,
        abstract=summary,
        authors=authors[:20],
        year=year,
        venue=journal or "arXiv",
        venue_type="journal" if journal else "preprint",
        cited_by_count=None,
        is_oa=True,
        pdf_url=f"https://arxiv.org/pdf/{arxiv_id}",
        concepts=concepts[:12],
        sources=["arxiv"],
    )


def _text(entry: ET.Element, local: str) -> str | None:
    node = entry.find(f"{_ATOM}{local}")
    if node is None or node.text is None:
        return None
    return node.text


def _text_ns(entry: ET.Element, namespace: str, local: str) -> str | None:
    node = entry.find(f"{namespace}{local}")
    if node is None or node.text is None:
        return None
    return node.text


@register_source("arxiv")
class ArxivSource(PaperSource):
    name = "arxiv"

    async def probe(self) -> bool:
        try:
            response = await self.http.get(
                API,
                params={"id_list": "1706.03762", "max_results": "1"},
                source=self.name,
            )
        except SourceUnavailable:
            return False
        if response.status_code != 200:
            return False
        return bool(parse_feed(response.text))

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        if not ids.arxiv_id:
            return None
        found = await self.get_many([ids.arxiv_id])
        return found[0] if found else None

    async def get_many(self, arxiv_ids: list[str]) -> list[PaperRecord]:
        records: list[PaperRecord] = []
        cleaned = [item for item in (normalize_arxiv_id(raw) for raw in arxiv_ids) if item]
        for start in range(0, len(cleaned), _BATCH):
            chunk = cleaned[start : start + _BATCH]
            response = await self.http.get(
                API,
                params={"id_list": ",".join(chunk)},
                source=self.name,
            )
            if response.status_code != 200:
                continue
            records.extend(parse_feed(response.text))
        return records

    async def search(self, query: str, limit: int = 10) -> list[PaperRecord]:
        response = await self.http.get(
            API,
            params={
                "search_query": build_search_query(query),
                "start": "0",
                "max_results": str(limit),
                "sortBy": "relevance",
            },
            source=self.name,
        )
        if response.status_code != 200:
            return []
        return parse_feed(response.text)

    async def fulltext(self, record: PaperRecord) -> tuple[str, str] | None:
        arxiv_id = record.ids.arxiv_id
        if not arxiv_id:
            return None
        html = await self._get_or_none(f"https://arxiv.org/html/{arxiv_id}")
        if html is not None and html.status_code == 200:
            text = html.text
            if "<article" in text or "ltx_document" in text:
                return ("arxiv_html", text)
        pdf = await self._get_or_none(f"https://arxiv.org/pdf/{arxiv_id}", accept_bytes=True)
        if pdf is None or pdf.status_code != 200:
            return None
        content_type = pdf.headers.get("content-type", "")
        if "pdf" not in content_type.lower():
            return None
        encoded = base64.b64encode(pdf.content).decode("ascii")
        return ("pdf", encoded)

    async def _get_or_none(self, url: str, *, accept_bytes: bool = False):
        try:
            return await self.http.get(url, source=self.name, accept_bytes=accept_bytes)
        except SourceUnavailable:
            return None
