"""Candidate collection with in-memory sources and a temporary SQLite cache."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlmodel import SQLModel

from mo_api.adapters.paper_sources.base import SourceBudgetExceeded, SourceUnavailable
from mo_api.adapters.paper_sources.registry import SourceRegistry
from mo_api.config import Settings
from mo_api.models.paper import PaperIds, PaperRecord
from mo_api.services.papers.collect import collect_candidates, resolve_citation
from mo_api.services.papers.queries import QueryContext
from mo_api.services.papers.repo_citations import RepoCitation
from mo_api.storage import tables as _tables  # noqa: F401
from mo_api.storage.paper_repository import PaperRepository

_REPO = "https://github.com/nmslib/hnswlib"


class MemSource:
    def __init__(self, name: str):
        self.name = name
        self.calls: list[tuple] = []
        self.by_ids: dict[str, PaperRecord] = {}
        self.searches: dict[str, list[PaperRecord]] = {}
        self.refs: dict[str, list[PaperRecord]] = {}
        self.cites: dict[str, list[PaperRecord]] = {}
        self.error: Exception | None = None
        self.error_on: set[str] = set()

    async def probe(self) -> bool:
        return True

    async def get_by_ids(self, ids: PaperIds):
        self.calls.append(("get_by_ids", ids.key))
        self._maybe_fail(ids.key)
        return self.by_ids.get(ids.key)

    async def search(self, query: str, limit: int = 10):
        self.calls.append(("search", query, limit))
        self._maybe_fail(query)
        return list(self.searches.get(query, []))[:limit]

    async def references(self, ids: PaperIds, limit: int = 50):
        self.calls.append(("references", ids.key, limit))
        self._maybe_fail(ids.key)
        return list(self.refs.get(ids.key, []))[:limit]

    async def citations(self, ids: PaperIds, limit: int = 50):
        self.calls.append(("citations", ids.key, limit))
        self._maybe_fail(ids.key)
        return list(self.cites.get(ids.key, []))[:limit]

    def _maybe_fail(self, key: str) -> None:
        if self.error is not None and (not self.error_on or key in self.error_on):
            raise self.error


def _record(arxiv: str, title: str, abstract: str = "hnswlib graph") -> PaperRecord:
    return PaperRecord(
        ids=PaperIds(arxiv_id=arxiv),
        title=title,
        abstract=abstract,
        year=2016,
        sources=["arxiv"],
    )


def _citation(arxiv: str | None, *, title: str | None = None, line: int = 4, path: str = "README.md"):
    return RepoCitation(
        ids=PaperIds(arxiv_id=arxiv) if arxiv else None,
        title=title,
        path=path,
        line=line,
        primary=True,
        raw=title or arxiv or "",
    )


def _ctx() -> QueryContext:
    return QueryContext(
        repo_url=_REPO,
        repo_name="hnswlib",
        readme_title="HNSW",
        goal="approximate nearest neighbor search",
        step_terms=["searchBaseLayer"],
        other_repo_name=None,
    )


def _settings(**overrides) -> Settings:
    values = {"paper_scout": True, "paper_scout_citation_fanout": 7, "paper_scout_max_calls": 1}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def _cache(tmp_path) -> PaperRepository:
    engine = create_engine(f"sqlite:///{tmp_path / 'papers.db'}")
    SQLModel.metadata.create_all(engine)
    return PaperRepository(engine)


def _registry(*sources: MemSource) -> SourceRegistry:
    registry = SourceRegistry(sources)
    for source in sources:
        registry.mark(source.name, "ok")
    return registry


async def test_cache_hit_skips_sources(tmp_path):
    cached = _record("1603.09320", "hnswlib original paper")
    cache = _cache(tmp_path)
    cache.upsert_record(cached)
    source = MemSource("arxiv")
    source.by_ids[cached.ids.key] = _record("1603.09320", "source copy that must not win")
    found = await resolve_citation(_registry(source), cache, _citation("1603.09320"))
    assert found is not None
    assert found.title == "hnswlib original paper"
    assert source.calls == []


async def test_title_only_citation_resolved_by_search(tmp_path):
    title = "Hierarchical navigable small world"
    hit = _record("1603.09320", title, abstract="graph search")
    source = MemSource("arxiv")
    source.searches[title] = [
        _record("1706.03762", "Attention is all you need"),
        hit,
    ]
    found = await resolve_citation(_registry(source), _cache(tmp_path), _citation(None, title=title))
    assert found is not None
    assert found.ids.arxiv_id == "1603.09320"
    assert ("search", title, 3) in source.calls
    assert all(call[0] != "get_by_ids" for call in source.calls)


async def test_citation_graph_origin_detail(tmp_path):
    seed = _record("1603.09320", "hnswlib original")
    cited = _record("1706.03762", "hnswlib survey of graphs")
    citing = _record("1801.00001", "hnswlib benchmark study")
    source = MemSource("openalex")
    source.by_ids[seed.ids.key] = seed
    source.refs[seed.ids.key] = [cited]
    source.cites[seed.ids.key] = [citing]
    extras = [
        _record("1801.00002", "hnswlib note two"),
        _record("1801.00003", "hnswlib note three"),
    ]
    for extra in extras:
        source.by_ids[extra.ids.key] = extra
    citations = [_citation("1603.09320", line=12), _citation("1801.00002", line=3), _citation("1801.00003", line=4)]
    found, codes = await collect_candidates(
        _registry(source),
        _cache(tmp_path),
        repo_url=_REPO,
        citations=citations,
        query_ctx=_ctx(),
        settings=_settings(),
    )
    assert codes == []
    by_key = {item.record.ids.key: item for item in found}
    assert by_key[cited.ids.key].origin == "citation_graph"
    assert by_key[cited.ids.key].origin_detail == f"cites {seed.ids.key}"
    assert by_key[citing.ids.key].origin_detail == f"cited by {seed.ids.key}"
    assert ("references", seed.ids.key, 7) in source.calls
    assert ("citations", seed.ids.key, 7) in source.calls
    assert all(call[0] != "search" for call in source.calls)


async def test_keyword_layer_skipped_when_enough(tmp_path):
    source = MemSource("arxiv")
    citations = []
    for index, arxiv in enumerate(("1603.09320", "1706.03762", "1801.00001"), start=1):
        record = _record(arxiv, f"hnswlib paper {index}")
        source.by_ids[record.ids.key] = record
        citations.append(_citation(arxiv, line=index))
    found, codes = await collect_candidates(
        _registry(source),
        _cache(tmp_path),
        repo_url=_REPO,
        citations=citations,
        query_ctx=_ctx(),
        settings=_settings(),
    )
    assert codes == []
    assert len(found) == 3
    assert all(item.origin == "repo_citation" and item.protected for item in found)
    assert all(call[0] != "search" for call in source.calls)


async def test_keyword_layer_used_when_few(tmp_path):
    seed = _record("1603.09320", "Unrelated theorem", abstract="no shared vocabulary")
    keyword_hit = _record("1901.00001", "hnswlib benchmark")
    source = MemSource("arxiv")
    source.by_ids[seed.ids.key] = seed
    source.searches['"HNSW"'] = [keyword_hit]
    found, codes = await collect_candidates(
        _registry(source),
        _cache(tmp_path),
        repo_url=_REPO,
        citations=[_citation("1603.09320")],
        query_ctx=_ctx(),
        settings=_settings(),
    )
    assert codes == []
    by_key = {item.record.ids.key: item for item in found}
    assert by_key[keyword_hit.ids.key].origin == "keyword_search"
    assert by_key[keyword_hit.ids.key].origin_detail == 'query: "HNSW"'
    assert ("search", '"HNSW"', 10) in source.calls


async def test_merge_keeps_most_reliable_origin(tmp_path):
    record = _record("1603.09320", "Unrelated theorem", abstract="no shared vocabulary")
    richer = _record("1603.09320", "Unrelated theorem", abstract="no shared vocabulary, longer")
    richer.cited_by_count = 20
    source = MemSource("arxiv")
    source.by_ids[record.ids.key] = record
    source.searches['"HNSW"'] = [richer]
    found, _codes = await collect_candidates(
        _registry(source),
        _cache(tmp_path),
        repo_url=_REPO,
        citations=[_citation("1603.09320", line=9)],
        query_ctx=_ctx(),
        settings=_settings(),
    )
    assert len([item for item in found if item.record.ids.arxiv_id == "1603.09320"]) == 1
    kept = next(item for item in found if item.record.ids.arxiv_id == "1603.09320")
    assert kept.origin == "repo_citation"
    assert kept.protected is True
    assert kept.origin_detail == "README.md#L9"
    assert kept.record.cited_by_count == 20


async def test_unavailable_source_skipped(tmp_path):
    down = MemSource("semantic_scholar")
    down.error = SourceUnavailable("down")
    up = MemSource("arxiv")
    record = _record("1603.09320", "hnswlib original")
    up.by_ids[record.ids.key] = record
    found = await resolve_citation(_registry(down, up), _cache(tmp_path), _citation("1603.09320"))
    assert found is not None
    assert found.ids.arxiv_id == "1603.09320"
    registry = _registry(down, up)
    await resolve_citation(registry, _cache(tmp_path), _citation("1603.09320"))
    assert registry.status["semantic_scholar"] == "unavailable"


async def test_request_budget_exceeded_returns_partial(tmp_path):
    first = _record("1603.09320", "hnswlib original")
    second_key = PaperIds(arxiv_id="1706.03762").key
    source = MemSource("arxiv")
    source.by_ids[first.ids.key] = first
    source.error = SourceBudgetExceeded("cap")
    source.error_on = {second_key}
    found, codes = await collect_candidates(
        _registry(source),
        _cache(tmp_path),
        repo_url=_REPO,
        citations=[_citation("1603.09320"), _citation("1706.03762")],
        query_ctx=_ctx(),
        settings=_settings(),
    )
    assert codes == ["REQUEST_BUDGET_EXCEEDED"]
    assert [item.record.ids.arxiv_id for item in found] == ["1603.09320"]
    assert found[0].origin == "repo_citation"
