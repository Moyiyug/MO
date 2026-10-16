"""Query generation for paper scout. Fake gateway only; no network."""

from __future__ import annotations

import json

from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.adapters.model_gateway.structured import StructuredReply
from mo_api.config import Settings
from mo_api.models.model import ModelRole, ThinkingLevel
from mo_api.services.mechanism.run import CallBudget
from mo_api.services.papers.queries import (
    QueryContext,
    build_queries,
    fill_queries,
    split_identifier,
    strip_readme_title,
)


def _ctx(**overrides) -> QueryContext:
    data = {
        "repo_url": "https://github.com/nmslib/hnswlib",
        "repo_name": "hnswlib",
        "readme_title": "HNSW",
        "goal": "compare approximate nearest neighbor search",
        "step_terms": ["searchBase", "layerAssign", "insertPoint", "extraTerm"],
        "other_repo_name": None,
    }
    data.update(overrides)
    return QueryContext(**data)


def _settings(**overrides) -> Settings:
    values = {"paper_scout": True}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_split_identifier():
    assert split_identifier("searchBaseLayer") == ["search", "base", "layer"]
    assert split_identifier("add_point") == ["add", "point"]


def test_readme_title_prefix_stripped():
    assert strip_readme_title("Official implementation of Hierarchical Navigable Small World") == (
        "Hierarchical Navigable Small World"
    )
    assert strip_readme_title("PyTorch implementation of HNSW graphs") == "HNSW graphs"
    assert strip_readme_title("Code for Efficient Graph Search") == "Efficient Graph Search"
    ctx = _ctx(readme_title="Official implementation of Hierarchical Navigable Small World graphs")
    assert build_queries(ctx)[0] == '"Hierarchical Navigable Small World graphs"'


def test_build_queries_order_and_cap():
    ctx = _ctx(other_repo_name="faiss")
    assert build_queries(ctx) == [
        '"HNSW"',
        "HNSW survey",
        "HNSW benchmark",
        "HNSW faiss comparison",
        "searchBase layerAssign insertPoint",
    ]
    assert build_queries(ctx, max_queries=3) == ['"HNSW"', "HNSW survey", "HNSW benchmark"]
    bare = _ctx(readme_title=None, other_repo_name=None, step_terms=[])
    assert build_queries(bare) == ['"hnswlib"', "hnswlib survey", "hnswlib benchmark"]


class _Gateway:
    def __init__(self, text: str):
        self.text = text
        self.calls = 0

    async def complete_recipe_structured(self, recipe_id, messages, **kwargs):
        self.calls += 1
        assert recipe_id == "paper.query_fill"
        assert kwargs["tool_name"] == "query_fill"
        return StructuredReply(text=self.text, finish_reason="stop", mode="json_object")


async def test_fill_queries_sanitized_and_budgeted():
    recipe = get_recipe("paper.query_fill")
    assert recipe.role == ModelRole.FAST
    assert recipe.thinking == ThinkingLevel.OFF
    assert recipe.json_mode is True
    assert recipe.max_tokens == 512

    gateway = _Gateway(
        json.dumps(
            {
                "queries": [
                    "hnsw stars:>100 survey",
                    "x" * 120,
                    "benchmark hnsw",
                    "fourth query should be dropped",
                ]
            }
        )
    )
    blocked = CallBudget(max_calls=0)
    assert await fill_queries(gateway, _ctx(), blocked, settings=_settings()) == []
    assert gateway.calls == 0
    assert blocked.used == 0

    off = _Gateway("{}")
    assert await fill_queries(off, _ctx(), CallBudget(max_calls=1), settings=_settings(paper_scout=False)) == []
    assert off.calls == 0

    allowed = CallBudget(max_calls=1)
    found = await fill_queries(gateway, _ctx(), allowed, settings=_settings())
    assert gateway.calls == 1
    assert allowed.used == 1
    assert found == ["hnsw survey", "x" * 80, "benchmark hnsw"]


async def test_fill_queries_bad_json_returns_empty():
    gateway = _Gateway("not json at all")
    found = await fill_queries(gateway, _ctx(), CallBudget(max_calls=2), settings=_settings())
    assert gateway.calls == 1
    assert found == []
