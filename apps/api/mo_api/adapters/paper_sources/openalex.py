"""OpenAlex metadata, citation graph, and search."""

from __future__ import annotations

import os

from mo_api.adapters.paper_sources.base import PaperSource, SourceUnavailable
from mo_api.adapters.paper_sources.registry import register_source
from mo_api.models.paper import PaperIds, PaperRecord, VenueType, normalize_arxiv_id, normalize_doi

API = "https://api.openalex.org"
_BATCH = 50


def inverted_index_to_abstract(index: dict | None) -> str:
    if not index:
        return ""
    placed: list[tuple[int, str]] = []
    for word, positions in index.items():
        for position in positions or []:
            placed.append((int(position), str(word)))
    placed.sort(key=lambda item: item[0])
    return " ".join(word for _, word in placed)


def map_work(work: dict | None) -> PaperRecord | None:
    if not work:
        return None
    openalex_id = _openalex_id(work.get("id"))
    doi = normalize_doi(work.get("doi"))
    arxiv_id = _arxiv_id(work)
    if not any((openalex_id, doi, arxiv_id)):
        return None
    location = work.get("primary_location") or {}
    source = location.get("source") or {}
    oa = work.get("open_access") or {}
    concepts = _names(work.get("concepts")) or _names(work.get("topics"))
    authors = []
    for authorship in work.get("authorships") or []:
        name = ((authorship.get("author") or {}).get("display_name") or "").strip()
        if name:
            authors.append(name)
    pub_type = work.get("type")
    pdf_url = location.get("pdf_url") or (work.get("best_oa_location") or {}).get("pdf_url")
    year = work.get("publication_year")
    return PaperRecord(
        ids=PaperIds(arxiv_id=arxiv_id, doi=doi, openalex_id=openalex_id),
        title=(work.get("display_name") or "").strip(),
        abstract=inverted_index_to_abstract(work.get("abstract_inverted_index")),
        authors=authors[:20],
        year=int(year) if isinstance(year, int) else None,
        venue=(source.get("display_name") or None),
        venue_type=_venue_type(source.get("type")),
        cited_by_count=work.get("cited_by_count") if isinstance(work.get("cited_by_count"), int) else None,
        is_retracted=bool(work.get("is_retracted")),
        is_oa=bool(oa.get("is_oa")),
        oa_url=oa.get("oa_url") or None,
        pdf_url=pdf_url or None,
        concepts=concepts[:12],
        publication_types=[pub_type] if isinstance(pub_type, str) and pub_type else [],
        sources=["openalex"],
    )


@register_source("openalex")
class OpenAlexSource(PaperSource):
    name = "openalex"

    async def probe(self) -> bool:
        try:
            response = await self.http.get(
                f"{API}/works",
                params=self._params({"per-page": "1"}),
                source=self.name,
            )
        except SourceUnavailable:
            return False
        return response.status_code == 200

    async def get_by_ids(self, ids: PaperIds) -> PaperRecord | None:
        if ids.doi:
            work = await self._json(f"{API}/works/doi:{ids.doi}")
            record = map_work(work)
            if record is not None:
                return record
        if ids.arxiv_id:
            listed = await self._json(
                f"{API}/works",
                {"filter": f"ids.arxiv:{ids.arxiv_id}", "per-page": "1"},
            )
            record = _first_result(listed)
            if record is not None:
                return record
            datacite = await self._json(f"{API}/works/doi:10.48550/arxiv.{ids.arxiv_id}")
            record = map_work(datacite)
            if record is not None:
                return record
        if ids.openalex_id:
            return map_work(await self._json(f"{API}/works/{ids.openalex_id}"))
        return None

    async def search(self, query: str, limit: int = 10) -> list[PaperRecord]:
        per_page = str(max(1, min(limit, 10)))
        params = {"search": query, "per-page": per_page, "filter": "type:article|review|preprint"}
        payload = await self._json(f"{API}/works", params)
        if payload is None:
            payload = await self._json(f"{API}/works", {"search": query, "per-page": per_page})
        return _results(payload)[:limit]

    async def references(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        work = await self._work_json(ids)
        if not work:
            return []
        wanted = [_openalex_id(item) for item in work.get("referenced_works") or []]
        wanted = [item for item in wanted if item]
        found: list[PaperRecord] = []
        for start in range(0, len(wanted), _BATCH):
            chunk = wanted[start : start + _BATCH]
            payload = await self._json(
                f"{API}/works",
                {"filter": "openalex_id:" + "|".join(chunk), "per-page": "50"},
            )
            found.extend(_results(payload))
            if len(found) >= limit:
                break
        return found[:limit]

    async def citations(self, ids: PaperIds, limit: int = 50) -> list[PaperRecord]:
        work = await self._work_json(ids)
        if not work:
            return []
        openalex_id = _openalex_id(work.get("id"))
        if not openalex_id:
            return []
        capped = max(1, min(limit, 50))
        payload = await self._json(
            f"{API}/works",
            {
                "filter": f"cites:{openalex_id}",
                "sort": "cited_by_count:desc",
                "per-page": str(capped),
            },
        )
        found = _results(payload)
        found.sort(key=lambda record: record.cited_by_count or 0, reverse=True)
        return found[:limit]

    async def _work_json(self, ids: PaperIds) -> dict | None:
        if ids.openalex_id:
            payload = await self._json(f"{API}/works/{ids.openalex_id}")
            if isinstance(payload, dict) and payload.get("id"):
                return payload
        if ids.doi:
            payload = await self._json(f"{API}/works/doi:{ids.doi}")
            if isinstance(payload, dict) and payload.get("id"):
                return payload
        if ids.arxiv_id:
            record = await self.get_by_ids(PaperIds(arxiv_id=ids.arxiv_id))
            if record and record.ids.openalex_id:
                return await self._json(f"{API}/works/{record.ids.openalex_id}")
        return None

    async def _json(self, url: str, params: dict | None = None) -> dict | None:
        response = await self.http.get(url, params=self._params(params or {}), source=self.name)
        if response.status_code != 200:
            return None
        payload = response.json()
        return payload if isinstance(payload, dict) else None

    def _params(self, params: dict) -> dict:
        merged = dict(params)
        settings = self.settings
        # Read the key at call time: a key saved in Settings lands in os.environ without a restart.
        key = os.environ.get("OPENALEX_API_KEY", "").strip()
        if not key and settings is not None:
            key = (getattr(settings, "openalex_api_key", "") or "").strip()
        email = (getattr(settings, "paper_scout_contact_email", "") or "").strip() if settings is not None else ""
        if email:
            merged["mailto"] = email
        if key:
            merged["api_key"] = key
        return merged


def _openalex_id(value: object) -> str | None:
    if not value or not isinstance(value, str):
        return None
    tail = value.rstrip("/").rsplit("/", 1)[-1]
    return tail or None


def _arxiv_id(work: dict) -> str | None:
    raw = (work.get("ids") or {}).get("arxiv")
    found = normalize_arxiv_id(raw if isinstance(raw, str) else None)
    if found:
        return found
    locations = [work.get("primary_location") or {}]
    locations.extend(work.get("locations") or [])
    for location in locations:
        landing = location.get("landing_page_url") if isinstance(location, dict) else None
        found = normalize_arxiv_id(landing if isinstance(landing, str) else None)
        if found:
            return found
    return None


def _venue_type(raw: object) -> VenueType:
    if raw == "journal":
        return "journal"
    if raw == "conference":
        return "conference"
    if raw == "repository":
        return "preprint"
    if not raw:
        return "unknown"
    return "other"


def _names(items: object) -> list[str]:
    names: list[str] = []
    if not isinstance(items, list):
        return names
    for item in items:
        if not isinstance(item, dict):
            continue
        name = (item.get("display_name") or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def _results(payload: dict | None) -> list[PaperRecord]:
    if not payload:
        return []
    records: list[PaperRecord] = []
    for item in payload.get("results") or []:
        record = map_work(item)
        if record is not None:
            records.append(record)
    return records


def _first_result(payload: dict | None) -> PaperRecord | None:
    found = _results(payload)
    return found[0] if found else None
