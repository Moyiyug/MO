import asyncio

from mo_api.models.repo_ingest import RepoHit
from mo_api.services.mechanism.entries import (
    choose_phases,
    pick_entry,
    public_api,
    vector_candidates,
)
from mo_api.storage.vector_store import RepoVectorError
from mo_api.services.mechanism.repo_map import build_repo_map
from mo_api.services.mechanism.symbols import build_symbol_index
from mo_api.tests.unit.fixtures_mechanism import HNSW_LIKE, source_for


def _indexed(files):
    src = source_for(files)
    index = build_symbol_index(src)
    return src, index, build_repo_map(index)


def test_choose_phases_by_topic():
    assert choose_phases("hnswlib 对比 Annoy", "", 2) == ["build", "query"]
    assert choose_phases("LightGBM 对比 XGBoost", "", 2) == ["train", "predict"]
    readme = "```python\nmodel.fit(x)\nmodel.predict(x)\n```\n"
    assert choose_phases("which library", readme, 2) == ["train", "predict"]


def test_public_api_includes_binding_defs():
    src, index, _mapped = _indexed(HNSW_LIKE)
    names = public_api(src, index)
    assert "add_items" in names
    assert "knn_query" in names


def test_pick_entry_hnsw_like():
    src, index, mapped = _indexed(HNSW_LIKE)
    build = pick_entry("build", src, index, mapped, overrides=None)
    query = pick_entry("query", src, index, mapped, overrides=None)
    assert build is not None and build.definition.name == "add_items"
    assert query is not None and query.definition.name == "knn_query"


def test_pick_entry_override():
    src, index, mapped = _indexed(HNSW_LIKE)
    chosen = pick_entry(
        "build",
        src,
        index,
        mapped,
        overrides={"build": "hnswlib/hnswalg.h::HierarchicalNSW::addPoint"},
    )
    assert chosen is not None
    assert chosen.reason == "override"
    assert chosen.definition.qualname == "HierarchicalNSW::addPoint"


class _Store:
    def __init__(self, hits: list[RepoHit] | None = None, error: bool = False) -> None:
        self.hits = hits or []
        self.error = error

    async def query_repo(self, source_uri: str, text: str, n: int = 8) -> list[RepoHit]:
        if self.error:
            raise RepoVectorError("unavailable")
        return self.hits[:n]


def test_vector_candidates_maps_hits():
    src, index, mapped = _indexed(HNSW_LIKE)
    document = "searchBaseLayer(data_point, 0);"
    store = _Store(
        [
            RepoHit(
                document=document,
                locator="hnswlib/hnswalg.h",
                source_uri=src.source_uri,
                distance=0.2,
            )
        ]
    )
    found = asyncio.run(vector_candidates(store, src.source_uri, src, index, "add a point"))
    assert [item.name for item in found] == ["addPoint"]
    chosen = pick_entry("persist", src, index, mapped, overrides=None, vector_hits=found)
    assert chosen is not None
    assert chosen.reason == "vector"
    assert chosen.definition.name == "addPoint"


def test_vector_candidates_error_returns_empty():
    src, index, _mapped = _indexed(HNSW_LIKE)
    found = asyncio.run(
        vector_candidates(_Store(error=True), src.source_uri, src, index, "add a point")
    )
    assert found == []
