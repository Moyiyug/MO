"""Merge metadata for one paper and decide whether two records are the same paper."""

from __future__ import annotations

from mo_api.models.paper import PaperIds, PaperRecord, VenueType, normalize_title

_VENUE_RANK = {"journal": 0, "conference": 1, "preprint": 2, "other": 3, "unknown": 4}


def same_paper(a: PaperRecord, b: PaperRecord) -> bool:
    if _shared_id(a, b):
        return True
    if a.year is not None and b.year is not None and abs(a.year - b.year) > 2:
        return False
    left = set(normalize_title(a.title).split())
    right = set(normalize_title(b.title).split())
    if not left or not right:
        return False
    return len(left & right) / len(left | right) >= 0.9


def merge_records(records: list[PaperRecord]) -> PaperRecord:
    if not records:
        raise ValueError("merge_records requires at least one record")
    venue_type = _preferred_venue_type(records)
    venue = _venue_for_type(records, venue_type)
    return PaperRecord(
        ids=PaperIds(
            arxiv_id=_first(record.ids.arxiv_id for record in records),
            doi=_first(record.ids.doi for record in records),
            openalex_id=_first(record.ids.openalex_id for record in records),
            s2_id=_first(record.ids.s2_id for record in records),
        ),
        title=_first(record.title for record in records) or records[0].title,
        abstract=max((record.abstract or "" for record in records), key=len),
        authors=list(next((record.authors for record in records if record.authors), [])),
        year=_min_year(records),
        venue=venue,
        venue_type=venue_type,
        cited_by_count=_max_number(record.cited_by_count for record in records),
        influential_citations=_max_number(record.influential_citations for record in records),
        is_retracted=any(record.is_retracted for record in records),
        is_oa=any(record.is_oa for record in records),
        oa_url=_first(record.oa_url for record in records),
        pdf_url=_first(record.pdf_url for record in records),
        concepts=_union(record.concepts for record in records)[:12],
        publication_types=_union(record.publication_types for record in records),
        sources=_union(record.sources for record in records),
    )


def _shared_id(a: PaperRecord, b: PaperRecord) -> bool:
    pairs = (
        (a.ids.arxiv_id, b.ids.arxiv_id),
        (a.ids.doi, b.ids.doi),
        (a.ids.openalex_id, b.ids.openalex_id),
        (a.ids.s2_id, b.ids.s2_id),
    )
    return any(left and left == right for left, right in pairs)


def _first(values) -> str | None:
    for value in values:
        if value:
            return value
    return None


def _min_year(records: list[PaperRecord]) -> int | None:
    years = [record.year for record in records if record.year is not None]
    return min(years) if years else None


def _max_number(values) -> int | None:
    numbers = [value for value in values if value is not None]
    return max(numbers) if numbers else None


def _preferred_venue_type(records: list[PaperRecord]) -> VenueType:
    return min((record.venue_type for record in records), key=lambda item: _VENUE_RANK[item])


def _venue_for_type(records: list[PaperRecord], venue_type: VenueType) -> str | None:
    for record in records:
        if record.venue and record.venue_type == venue_type:
            return record.venue
    return _first(record.venue for record in records)


def _union(groups) -> list:
    seen: list = []
    for group in groups:
        for item in group:
            if item not in seen:
                seen.append(item)
    return seen
