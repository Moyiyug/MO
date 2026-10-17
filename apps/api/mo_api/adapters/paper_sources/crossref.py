"""Crossref DOI lookup, venue, and retraction flag."""

from __future__ import annotations

from urllib.parse import quote

from mo_api.adapters.paper_sources.base import PaperSource, SourceUnavailable
from mo_api.adapters.paper_sources.registry import register_source
from mo_api.models.paper import PaperIds, PaperRecord, VenueType, normalize_doi

API = "https://api.crossref.org"
_TYPE_MAP: dict[str, VenueType] = {
    "journal-article": "journal",
    "proceedings-article": "conference",
    "posted-content": "preprint",
}


def map_message(message: dict | None) -> PaperRecord | None:
    if not message:
        return None
    doi = normalize_doi(message.get("DOI") if isinstance(message.get("DOI"), str) else None)
    titles = message.get("title") or []
    title = titles[0].strip() if titles and isinstance(titles[0], str) else ""
    if not doi or not title:
        return None
    containers = message.get("container-title") or []
    venue = containers[0].strip() if containers and isinstance(containers[0], str) else None
    raw_type = message.get("type") if isinstance(message.get("type"), str) else ""
    authors = []
    for author in message.get("author") or []:
        if not isinstance(author, dict):
            continue
        name = " ".join(
            part for part in ((author.get("given") or "").strip(), (author.get("family") or "").strip()) if part
        )
        if name:
            authors.append(name)
    count = message.get("is-referenced-by-count")
    return PaperRecord(
        ids=PaperIds(doi=doi),
        title=title,
        authors=authors[:20],
        year=_year(message),
        venue=venue or None,
        venue_type=_TYPE_MAP.get(raw_type, "other" if raw_type else "unknown"),
        cited_by_count=count if isinstance(count, int) else None,
        is_retracted=_retracted(message),
        publication_types=[raw_type] if raw_type else [],
        sources=["crossref"],
    )


@register_source("crossref")
class CrossrefSource(PaperSource):
    name = "crossref"

    async def probe(self) -> bool:
        try:
            response = await self.http.get(
                f"{API}/works",
                params=self._params({"rows": "0"}),
                source=self.name,
            )
        except SourceUnavailable:
            return False
        return response.status_code == 200

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        if not ids.doi:
            return None
        payload = await self._json(f"{API}/works/{quote(ids.doi, safe='/')}")
        if not payload:
            return None
        message = payload.get("message") if isinstance(payload, dict) else None
        return map_message(message if isinstance(message, dict) else None)

    async def _json(self, url: str) -> dict | None:
        response = await self.http.get(url, params=self._params({}), source=self.name)
        if response.status_code != 200:
            return None
        payload = response.json()
        return payload if isinstance(payload, dict) else None

    def _params(self, params: dict) -> dict:
        merged = dict(params)
        settings = self.settings
        if settings is None:
            return merged
        email = (getattr(settings, "paper_scout_contact_email", "") or "").strip()
        if email:
            merged["mailto"] = email
        return merged


def _year(message: dict) -> int | None:
    for key in ("published", "published-print", "issued", "created"):
        parts = (message.get(key) or {}).get("date-parts") if isinstance(message.get(key), dict) else None
        if parts and parts[0] and isinstance(parts[0][0], int):
            return parts[0][0]
    return None


def _retracted(message: dict) -> bool:
    for item in message.get("update-to") or []:
        if isinstance(item, dict) and item.get("type") == "retraction":
            return True
    relation = message.get("relation") or {}
    return isinstance(relation, dict) and "retraction" in relation
