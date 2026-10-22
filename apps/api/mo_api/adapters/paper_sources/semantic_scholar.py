"""Semantic Scholar metadata and citation graph. The API key stays in a header."""

from __future__ import annotations

import os

from urllib.parse import quote

from mo_api.adapters.paper_sources.base import PaperSource, SourceUnavailable
from mo_api.adapters.paper_sources.registry import register_source
from mo_api.models.paper import PaperIds, PaperRecord, VenueType, normalize_arxiv_id, normalize_doi

API = "https://api.semanticscholar.org/graph/v1"
_PAPER_FIELDS = (
    "title",
    "abstract",
    "year",
    "venue",
    "citationCount",
    "influentialCitationCount",
    "publicationTypes",
    "externalIds",
    "isOpenAccess",
    "openAccessPdf",
)


def map_paper(paper: dict | None) -> PaperRecord | None:
    if not paper:
        return None
    title = (paper.get("title") or "").strip()
    external = paper.get("externalIds") or {}
    arxiv_id = normalize_arxiv_id(external.get("ArXiv") if isinstance(external, dict) else None)
    doi = normalize_doi(external.get("DOI") if isinstance(external, dict) else None)
    s2_id = (paper.get("paperId") or "").strip() or None
    if not title or not any((arxiv_id, doi, s2_id)):
        return None
    types = [item for item in (paper.get("publicationTypes") or []) if isinstance(item, str)]
    venue = (paper.get("venue") or "").strip() or None
    pdf = ((paper.get("openAccessPdf") or {}).get("url") or "").strip() or None
    authors = []
    for author in paper.get("authors") or []:
        if isinstance(author, dict):
            name = (author.get("name") or "").strip()
            if name:
                authors.append(name)
    year = paper.get("year")
    citations = paper.get("citationCount")
    influential = paper.get("influentialCitationCount")
    return PaperRecord(
        ids=PaperIds(arxiv_id=arxiv_id, doi=doi, s2_id=s2_id),
        title=title,
        abstract=(paper.get("abstract") or "").strip(),
        authors=authors[:20],
        year=int(year) if isinstance(year, int) else None,
        venue=venue,
        venue_type=_venue_type(types, venue, arxiv_id),
        cited_by_count=citations if isinstance(citations, int) else None,
        influential_citations=influential if isinstance(influential, int) else None,
        is_oa=bool(paper.get("isOpenAccess")),
        oa_url=pdf,
        pdf_url=pdf,
        publication_types=types,
        sources=["semantic_scholar"],
    )


@register_source("semantic_scholar")
class SemanticScholarSource(PaperSource):
    name = "semantic_scholar"

    async def probe(self) -> bool:
        try:
            response = await self.http.get(
                f"{API}/paper/ARXIV:1706.03762",
                params={"fields": "title"},
                headers=self._headers(),
                source=self.name,
            )
        except SourceUnavailable:
            return False
        return response.status_code == 200

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        paper_id = _path_id(ids)
        if not paper_id:
            return None
        payload = await self._json(f"{API}/paper/{_quote_id(paper_id)}", {"fields": _fields()})
        return map_paper(payload)

    async def search(self, query: str, limit: int = 10) -> list[PaperRecord]:
        payload = await self._json(
            f"{API}/paper/search",
            {"query": query, "limit": str(max(1, min(limit, 10))), "fields": _fields()},
        )
        return _rows(payload, None)

    async def references(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        return await self._neighbors(ids, "references", "citedPaper", limit)

    async def citations(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        return await self._neighbors(ids, "citations", "citingPaper", limit)

    async def _neighbors(self, ids: PaperIds, kind: str, key: str, limit: int) -> list[PaperRecord]:
        paper_id = _path_id(ids)
        if not paper_id:
            return []
        payload = await self._json(
            f"{API}/paper/{_quote_id(paper_id)}/{kind}",
            {"fields": _fields(key), "limit": str(max(1, min(limit, 100)))},
        )
        return _rows(payload, key)[:limit]

    async def _json(self, url: str, params: dict) -> dict | None:
        response = await self.http.get(url, params=params, headers=self._headers(), source=self.name)
        if response.status_code != 200:
            return None
        payload = response.json()
        return payload if isinstance(payload, dict) else None

    def _headers(self) -> dict[str, str]:
        # Read at call time: a key saved in Settings lands in os.environ without a restart.
        key = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "").strip()
        if not key and self.settings is not None:
            key = (getattr(self.settings, "semantic_scholar_api_key", "") or "").strip()
        if not key:
            return {}
        return {"x-api-key": key}


def _fields(prefix: str = "") -> str:
    if not prefix:
        return ",".join(_PAPER_FIELDS)
    return ",".join(f"{prefix}.{name}" for name in _PAPER_FIELDS)


def _path_id(ids: PaperIds) -> str | None:
    if ids.arxiv_id:
        return f"ARXIV:{ids.arxiv_id}"
    if ids.doi:
        return f"DOI:{ids.doi}"
    if ids.s2_id:
        return ids.s2_id
    return None


def _quote_id(paper_id: str) -> str:
    return quote(paper_id, safe=":")


def _venue_type(types: list[str], venue: str | None, arxiv_id: str | None) -> VenueType:
    lowered = [item.lower() for item in types]
    if any("conference" in item for item in lowered):
        return "conference"
    if any("journal" in item for item in lowered):
        return "journal"
    if arxiv_id and not venue:
        return "preprint"
    if venue:
        return "other"
    return "unknown"


def _rows(payload: dict | None, nested: str | None) -> list[PaperRecord]:
    if not payload:
        return []
    items = payload.get("data") if "data" in payload else [payload]
    records: list[PaperRecord] = []
    for item in items or []:
        paper = item.get(nested) if nested and isinstance(item, dict) else item
        record = map_paper(paper if isinstance(paper, dict) else None)
        if record is not None:
            records.append(record)
    return records
