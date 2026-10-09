"""RepoDiscovery 发现流程单测（F-015）。

直接测试 discover_candidates（注入 mock adapter/gateway），不触发真实联网/模型。
"""

from __future__ import annotations

import json

import pytest

from mo_api.adapters.repo_discovery.base import (
    RepoDiscoveryAdapter,
    RepoDiscoveryError,
)
from mo_api.models.repo_discovery import (
    DiscoveryBrief,
    RecalledProject,
    RepoCandidate,
    RepoStructure,
)
from mo_api.workflows.nodes import repo_discovery as node


class _FakeProfile:
    id = "fake"


_DEFAULT_BRIEF = {
    "intent": "other",
    "domain": "software",
    "named_in_user_text": [],
    "recalled": [],
    "fill_in_queries": ["llm agent framework", "rag pipeline"],
}


class _FakeGateway:
    def __init__(
        self,
        brief: dict | None = None,
        *,
        rerank: list[dict] | str | None = None,
    ) -> None:
        self._brief = brief
        self._rerank = rerank
        self.recipe_ids: list[str] = []
        self.select_calls: list[dict] = []

    def select(self, **kwargs):
        self.select_calls.append(kwargs)
        return _FakeProfile()

    async def complete_recipe(self, recipe_id, messages, **kwargs):
        self.recipe_ids.append(recipe_id)
        return await self.complete(None, messages, **kwargs)

    async def complete(self, profile, messages, **kwargs):
        if recipe_id := (self.recipe_ids[-1] if self.recipe_ids else None):
            if recipe_id == "discovery.brief":
                payload = self._brief if self._brief is not None else _DEFAULT_BRIEF
                return json.dumps(payload)
            if recipe_id == "discovery.rerank":
                if isinstance(self._rerank, str):
                    return self._rerank
                if self._rerank is not None:
                    return json.dumps(self._rerank)
                return json.dumps(
                    [
                        {
                            "index": 0,
                            "keep": True,
                            "score": 0.95,
                            "label": "software_project",
                            "reason": "strong match",
                        },
                        {
                            "index": 1,
                            "keep": True,
                            "score": 0.40,
                            "label": "software_project",
                            "reason": "weak match",
                        },
                    ]
                )
        content = messages[0]["content"]
        if "fill_in_queries" in content or "recalled" in content:
            payload = self._brief if self._brief is not None else _DEFAULT_BRIEF
            return json.dumps(payload)
        if "search queries" in content:
            return '["llm agent framework", "rag pipeline"]'
        if "relevance" in content.lower() or "keep" in content.lower():
            if isinstance(self._rerank, str):
                return self._rerank
            if self._rerank is not None:
                return json.dumps(self._rerank)
            return json.dumps(
                [
                    {
                        "index": 0,
                        "keep": True,
                        "score": 0.95,
                        "label": "software_project",
                        "reason": "strong match",
                    },
                    {
                        "index": 1,
                        "keep": True,
                        "score": 0.40,
                        "label": "software_project",
                        "reason": "weak match",
                    },
                ]
            )
        return "[]"


def _engineering_structure(full_name: str) -> RepoStructure:
    owner, _, repo = full_name.partition("/")
    return RepoStructure(
        owner=owner or "o",
        repo=repo or full_name,
        language="Python",
        languages={"Python": 1000},
        root_names=["pyproject.toml"],
        size_kb=100,
        fork=False,
        archived=False,
    )


def _html_structure(full_name: str) -> RepoStructure:
    owner, _, repo = full_name.partition("/")
    return RepoStructure(
        owner=owner or "o",
        repo=repo or full_name,
        language="HTML",
        languages={"HTML": 9000},
        root_names=["README.md", "index.html"],
        size_kb=100,
        fork=False,
        archived=False,
    )


class _FakeAdapter(RepoDiscoveryAdapter):
    def __init__(
        self,
        candidates=None,
        *,
        error: bool = False,
        resolve_map: dict[str, RepoCandidate] | None = None,
        name_results: dict[str, list[RepoCandidate]] | None = None,
        inspect_map: dict[str, RepoStructure | None] | None = None,
    ) -> None:
        self._candidates = candidates or []
        self._error = error
        self._resolve_map = resolve_map or {}
        self._name_results = name_results or {}
        self._inspect_map = inspect_map or {}
        self.calls: list[list[str]] = []
        self.resolve_calls: list[str] = []
        self.search_by_name_calls: list[str] = []
        self.inspect_calls: list[str] = []

    async def search(self, queries, *, per_query=5, limit=15):
        self.calls.append(list(queries))
        if self._error:
            raise RepoDiscoveryError("boom")
        return list(self._candidates)

    async def resolve_repo(self, full_name: str) -> RepoCandidate | None:
        self.resolve_calls.append(full_name)
        return self._resolve_map.get(full_name)

    async def search_by_name(self, brand: str, *, limit: int = 3) -> list[RepoCandidate]:
        self.search_by_name_calls.append(brand)
        return list(self._name_results.get(brand, []))[:limit]

    async def inspect_structure(self, full_name: str) -> RepoStructure | None:
        self.inspect_calls.append(full_name)
        if full_name in self._inspect_map:
            return self._inspect_map[full_name]
        return _engineering_structure(full_name)


def _candidate(name: str, stars: int) -> RepoCandidate:
    return RepoCandidate(
        repo_url=f"https://github.com/{name}",
        repo_name=name,
        stars=stars,
        discovered_by="github_search",
    )


def _brief_with_recalled(
    owner_repo: str | None,
    *,
    brand: str = "Ultralytics",
    reason: str = "canonical YOLO implementation",
    fill_in_queries: list[str] | None = None,
) -> dict:
    return {
        "intent": "algorithm_survey",
        "domain": "cv",
        "named_in_user_text": [],
        "recalled": [
            {
                "brand_name": brand,
                "owner_repo": owner_repo,
                "reason": reason,
                "confidence": "high",
            }
        ],
        "fill_in_queries": fill_in_queries or ["object detection"],
    }


@pytest.fixture
def stub_settings(monkeypatch):
    settings = type(
        "S",
        (),
        {
            "repo_discovery_enabled": True,
            "repo_discovery_per_query": 5,
            "repo_discovery_max_candidates": 15,
            "repo_discovery_min_stars": 200,
            "demo_mode": False,
        },
    )()
    monkeypatch.setattr(node, "get_settings", lambda: settings)
    return settings


async def test_discover_ranks_by_relevance(stub_settings) -> None:
    adapter = _FakeAdapter([_candidate("o/a", 10), _candidate("o/b", 999)])
    gateway = _FakeGateway()

    candidates, note = await node.discover_candidates(
        "compare llm agent frameworks", [], adapter=adapter, gateway=gateway
    )

    assert note is None
    assert [c.repo_name for c in candidates] == ["o/a", "o/b"]
    assert candidates[0].relevance_score == 0.95
    assert candidates[1].relevance_score == 0.40
    assert adapter.calls  # 调用了搜索
    assert gateway.recipe_ids == ["discovery.brief", "discovery.rerank"]
    assert gateway.select_calls == []


async def test_seeds_marked_selected_and_first(stub_settings) -> None:
    adapter = _FakeAdapter([_candidate("o/found", 50)])
    candidates, _ = await node.discover_candidates(
        "goal",
        ["https://github.com/o/seed"],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    by_url = {c.repo_url: c for c in candidates}
    seed = by_url["https://github.com/o/seed"]
    assert seed.selected is True
    assert seed.discovered_by == "user_seed"
    # 已选项排在最前
    assert candidates[0].selected is True


async def test_adapter_error_degrades_to_seeds(stub_settings) -> None:
    adapter = _FakeAdapter(error=True)
    candidates, note = await node.discover_candidates(
        "goal",
        ["https://github.com/o/seed"],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    assert note is not None and "降级" in note
    assert [c.repo_name for c in candidates] == ["o/seed"]
    assert candidates[0].discovered_by == "user_seed"


async def test_discovery_disabled_uses_seeds_only(monkeypatch) -> None:
    settings = type(
        "S",
        (),
        {
            "repo_discovery_enabled": False,
            "repo_discovery_per_query": 5,
            "repo_discovery_max_candidates": 15,
            "repo_discovery_min_stars": 200,
            "demo_mode": False,
        },
    )()
    monkeypatch.setattr(node, "get_settings", lambda: settings)

    adapter = _FakeAdapter([_candidate("o/should-not-appear", 100)])
    candidates, note = await node.discover_candidates(
        "goal",
        ["https://github.com/o/seed"],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    assert note is not None and "已禁用" in note
    assert [c.repo_name for c in candidates] == ["o/seed"]
    assert adapter.calls == []  # 未触发搜索
    assert adapter.resolve_calls == []


async def test_no_candidates_returns_note(stub_settings) -> None:
    adapter = _FakeAdapter([])
    candidates, note = await node.discover_candidates(
        "goal", [], adapter=adapter, gateway=_FakeGateway()
    )
    assert candidates == []
    assert note is not None


async def test_rag_framework_topic_pins_builtin_top_three(stub_settings) -> None:
    adapter = _FakeAdapter([_candidate("random/repo", 999999)])

    candidates, note = await node.discover_candidates(
        "RAG 架构调研：对比主流框架",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
        template="rag_framework_comparison",
    )

    assert note is None
    assert [c.repo_url for c in candidates[:3]] == [
        "https://github.com/langchain-ai/langchain",
        "https://github.com/run-llama/llama_index",
        "https://github.com/deepset-ai/haystack",
    ]
    assert all(c.selected for c in candidates[:3])


async def test_rerank_recipe_failure_falls_back_to_stars_without_select(
    stub_settings,
) -> None:
    adapter = _FakeAdapter([
        _candidate("popular", stars=1000),
        _candidate("niche", stars=10),
    ])

    class _FailRerankGateway(_FakeGateway):
        async def complete_recipe(self, recipe_id, messages, **kwargs):
            self.recipe_ids.append(recipe_id)
            if recipe_id == "discovery.rerank":
                raise RuntimeError("upstream")
            return await self.complete(None, messages, **kwargs)

    gateway = _FailRerankGateway()
    candidates, note = await node.discover_candidates(
        "goal", [], adapter=adapter, gateway=gateway
    )

    assert [c.repo_name for c in candidates] == ["popular", "niche"]
    assert "stars 热度" in candidates[0].relevance_reason
    assert gateway.recipe_ids == ["discovery.brief", "discovery.rerank"]
    assert gateway.select_calls == []
    assert note is None


async def test_rerank_falls_back_to_stars_when_llm_returns_bad_json(
    stub_settings,
) -> None:
    """LLM 返回非法 JSON 时 _rerank 应回退到 stars 归一化排序。（F-015）"""
    adapter = _FakeAdapter([
        _candidate("popular", stars=1000),
        _candidate("niche", stars=10),
    ])

    class _BadJsonGateway(_FakeGateway):
        async def complete(self, profile, messages, **kwargs):
            if self.recipe_ids and self.recipe_ids[-1] == "discovery.brief":
                return json.dumps(_DEFAULT_BRIEF)
            # _rerank 收到非 JSON 文本 → 应触发 _stars_fallback
            return "this is not valid json at all"

    candidates, note = await node.discover_candidates(
        "goal", [], adapter=adapter, gateway=_BadJsonGateway()
    )

    # 回退到 stars 排序：popular(1000) 排第一，niche(10) 排第二
    assert len(candidates) == 2
    assert candidates[0].repo_name == "popular"
    assert candidates[1].repo_name == "niche"
    # 回退时 relevance_reason 应包含 "stars 热度"
    assert "stars 热度" in candidates[0].relevance_reason
    assert note is None


async def test_model_recall_resolved_repo_marked_and_kept(stub_settings) -> None:
    recalled = _candidate("ultralytics/ultralytics", 30000)
    search_hit = _candidate("random/search-hit", 500)
    adapter = _FakeAdapter(
        [search_hit],
        resolve_map={"ultralytics/ultralytics": recalled},
    )
    gateway = _FakeGateway(_brief_with_recalled("ultralytics/ultralytics"))

    candidates, note = await node.discover_candidates(
        "yolo research", [], adapter=adapter, gateway=gateway
    )

    names = [c.repo_name for c in candidates]
    assert note is None
    assert "ultralytics/ultralytics" in names
    assert "random/search-hit" in names
    assert names.index("ultralytics/ultralytics") < names.index("random/search-hit")
    ultra = next(c for c in candidates if c.repo_name == "ultralytics/ultralytics")
    assert ultra.discovered_by == "model_recall"
    assert ultra.stars == 30000


async def test_recalled_repo_below_min_stars_dropped(stub_settings) -> None:
    adapter = _FakeAdapter(
        [_candidate("random/search-hit", 500)],
        resolve_map={"hobby/toy": _candidate("hobby/toy", 50)},
    )
    gateway = _FakeGateway(_brief_with_recalled("hobby/toy", brand="Toy"))

    candidates, note = await node.discover_candidates(
        "toy research", [], adapter=adapter, gateway=gateway
    )

    names = [c.repo_name for c in candidates]
    assert "hobby/toy" not in names
    assert "random/search-hit" in names
    assert note is None


async def test_same_repo_name_keeps_highest_stars(stub_settings) -> None:
    adapter = _FakeAdapter([
        _candidate("lobehub/lobe-chat", 70000),
        _candidate("isaccanedo/lobe-chat", 59),
    ])

    candidates, note = await node.discover_candidates(
        "lobe chat research", [], adapter=adapter, gateway=_FakeGateway()
    )

    names = [c.repo_name for c in candidates]
    assert names == ["lobehub/lobe-chat"]
    assert candidates[0].stars == 70000
    assert "isaccanedo/lobe-chat" not in names
    assert note is None


async def test_named_owner_repo_in_goal_is_resolved(stub_settings) -> None:
    named = _candidate("langchain-ai/langchain", 95000)
    adapter = _FakeAdapter(
        [_candidate("random/search-hit", 400)],
        resolve_map={"langchain-ai/langchain": named},
    )

    candidates, note = await node.discover_candidates(
        "对比 langchain-ai/langchain 和其它框架",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    by_name = {c.repo_name: c for c in candidates}
    assert "langchain-ai/langchain" in by_name
    assert "langchain-ai/langchain" in adapter.resolve_calls
    assert by_name["langchain-ai/langchain"].stars == 95000
    assert note is None


async def test_user_seed_below_min_stars_still_present(stub_settings) -> None:
    adapter = _FakeAdapter(
        [],
        resolve_map={"hobby/toy": _candidate("hobby/toy", 50)},
    )

    candidates, _ = await node.discover_candidates(
        "inspect hobby/toy",
        ["https://github.com/hobby/toy"],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    tiny = next(c for c in candidates if c.repo_name == "hobby/toy")
    assert tiny.selected is True
    assert tiny.stars == 50
    assert tiny.repo_url == "https://github.com/hobby/toy"


async def test_resolve_recalled_sets_model_recall_and_reason() -> None:
    brief = DiscoveryBrief(
        intent="algorithm_survey",
        domain="cv",
        recalled=[
            RecalledProject(
                brand_name="Ultralytics",
                owner_repo="ultralytics/ultralytics",
                reason="canonical YOLO implementation",
                confidence="high",
            )
        ],
        fill_in_queries=["yolo"],
    )
    adapter = _FakeAdapter(
        resolve_map={
            "ultralytics/ultralytics": _candidate("ultralytics/ultralytics", 30000)
        }
    )

    out = await node.resolve_recalled(brief, adapter, min_stars=200)

    assert len(out) == 1
    assert out[0].discovered_by == "model_recall"
    assert out[0].relevance_reason == "canonical YOLO implementation"
    assert out[0].stars == 30000


async def test_resolve_recalled_brand_name_skips_unrelated_top_hit() -> None:
    brief = DiscoveryBrief(
        intent="algorithm_survey",
        domain="cv",
        recalled=[
            RecalledProject(
                brand_name="Ultralytics",
                owner_repo=None,
                reason="canonical YOLO implementation",
                confidence="high",
            )
        ],
        fill_in_queries=["yolo"],
    )
    adapter = _FakeAdapter(
        name_results={
            "Ultralytics": [
                _candidate("edu/learn-yolo", 50000),
                _candidate("ultralytics/ultralytics", 30000),
            ]
        }
    )

    out = await node.resolve_recalled(brief, adapter, min_stars=200)

    assert [c.repo_name for c in out] == ["ultralytics/ultralytics"]
    assert out[0].discovered_by == "model_recall"
    assert adapter.search_by_name_calls == ["Ultralytics"]


def test_drop_dot_github_filters_profile_repo() -> None:
    kept = _candidate("psf/requests", 50000)
    dropped = _candidate("org/.github", 200)
    assert [c.repo_name for c in node.drop_dot_github([kept, dropped])] == ["psf/requests"]


def test_dedupe_by_repo_name_keeps_highest_stars() -> None:
    high = _candidate("lobehub/lobe-chat", 70000)
    low = _candidate("isaccanedo/lobe-chat", 59)
    out = node.dedupe_by_repo_name([low, high])
    assert [c.repo_name for c in out] == ["lobehub/lobe-chat"]
    assert out[0].stars == 70000


async def test_discover_drops_non_engineering_and_notes(stub_settings) -> None:
    html = _candidate("cirosantilli/china-dictatorship", 50000)
    py = _candidate("psf/requests", 51000)
    adapter = _FakeAdapter(
        [html, py],
        inspect_map={
            "cirosantilli/china-dictatorship": _html_structure(
                "cirosantilli/china-dictatorship"
            ),
            "psf/requests": _engineering_structure("psf/requests"),
        },
    )

    candidates, note = await node.discover_candidates(
        "research software projects",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    names = [c.repo_name for c in candidates]
    assert "cirosantilli/china-dictatorship" not in names
    assert "psf/requests" in names
    assert note == "已过滤 1 个非工程仓"
    assert "cirosantilli/china-dictatorship" in adapter.inspect_calls
    assert "psf/requests" in adapter.inspect_calls


async def test_discover_keeps_user_pasted_url_even_if_html(stub_settings) -> None:
    html = _candidate("cirosantilli/china-dictatorship", 50000)
    adapter = _FakeAdapter(
        [],
        resolve_map={"cirosantilli/china-dictatorship": html},
        inspect_map={
            "cirosantilli/china-dictatorship": _html_structure(
                "cirosantilli/china-dictatorship"
            )
        },
    )

    candidates, note = await node.discover_candidates(
        "inspect cirosantilli/china-dictatorship",
        ["https://github.com/cirosantilli/china-dictatorship"],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    kept = next(
        c for c in candidates if c.repo_name == "cirosantilli/china-dictatorship"
    )
    assert kept.selected is True
    assert kept.stars == 50000
    assert "cirosantilli/china-dictatorship" not in adapter.inspect_calls
    assert note is None or "非工程仓" not in note


async def test_discover_keeps_when_inspect_returns_none(stub_settings) -> None:
    mystery = _candidate("mystery/repo", 400)
    adapter = _FakeAdapter(
        [mystery],
        inspect_map={"mystery/repo": None},
    )

    candidates, note = await node.discover_candidates(
        "goal",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    assert any(c.repo_name == "mystery/repo" for c in candidates)
    assert note is None
    assert adapter.inspect_calls == ["mystery/repo"]


async def test_rerank_drops_off_topic_keep_false(stub_settings) -> None:
    adapter = _FakeAdapter(
        [_candidate("psf/requests", 51000), _candidate("news/off-topic", 40000)]
    )
    gateway = _FakeGateway(
        rerank=[
            {
                "index": 0,
                "keep": True,
                "score": 0.92,
                "label": "software_project",
                "reason": "http client library",
            },
            {
                "index": 1,
                "keep": False,
                "score": 0.05,
                "label": "off_topic",
                "reason": "not a software project for this goal",
            },
        ]
    )

    candidates, note = await node.discover_candidates(
        "python http client library", [], adapter=adapter, gateway=gateway
    )

    assert [c.repo_name for c in candidates] == ["psf/requests"]
    assert candidates[0].relevance_score == 0.92
    assert note is None


async def test_rerank_all_ones_falls_back_to_stars_without_dropping(stub_settings) -> None:
    adapter = _FakeAdapter(
        [
            _candidate("low/alpha", 300),
            _candidate("mid/beta", 800),
            _candidate("high/gamma", 5000),
        ]
    )
    gateway = _FakeGateway(
        rerank=[
            {
                "index": 0,
                "keep": True,
                "score": 1.0,
                "label": "software_project",
                "reason": "a",
            },
            {
                "index": 1,
                "keep": True,
                "score": 1.0,
                "label": "software_project",
                "reason": "b",
            },
            {
                "index": 2,
                "keep": True,
                "score": 1.0,
                "label": "software_project",
                "reason": "c",
            },
        ]
    )

    candidates, note = await node.discover_candidates(
        "software research", [], adapter=adapter, gateway=gateway
    )

    assert [c.repo_name for c in candidates] == ["high/gamma", "mid/beta", "low/alpha"]
    assert all("stars 热度" in c.relevance_reason for c in candidates)
    assert note is None


async def test_rerank_never_drops_user_seed(stub_settings) -> None:
    seed = RepoCandidate(
        repo_url="https://github.com/hobby/toy",
        repo_name="hobby/toy",
        stars=50,
        discovered_by="user_seed",
        selected=True,
    )
    adapter = _FakeAdapter([seed, _candidate("other/lib", 400)])
    gateway = _FakeGateway(
        rerank=[
            {
                "index": 0,
                "keep": False,
                "score": 0.0,
                "label": "off_topic",
                "reason": "drop seed",
            },
            {
                "index": 1,
                "keep": False,
                "score": 0.0,
                "label": "off_topic",
                "reason": "drop other",
            },
        ]
    )

    candidates, _ = await node.discover_candidates(
        "goal", [], adapter=adapter, gateway=gateway
    )

    names = [c.repo_name for c in candidates]
    assert "hobby/toy" in names
    assert "other/lib" not in names
    toy = next(c for c in candidates if c.repo_name == "hobby/toy")
    assert toy.selected is True
    assert toy.stars == 50
    assert toy.discovered_by == "user_seed"


async def test_search_error_keeps_recalled_and_named(stub_settings) -> None:
    recalled = _candidate("ultralytics/ultralytics", 30000)
    named = _candidate("psf/requests", 51000)
    adapter = _FakeAdapter(
        error=True,
        resolve_map={
            "ultralytics/ultralytics": recalled,
            "psf/requests": named,
        },
    )
    gateway = _FakeGateway(_brief_with_recalled("ultralytics/ultralytics"))

    candidates, note = await node.discover_candidates(
        "compare ultralytics/ultralytics with psf/requests",
        ["https://github.com/o/seed"],
        adapter=adapter,
        gateway=gateway,
    )

    names = [c.repo_name for c in candidates]
    assert "ultralytics/ultralytics" in names
    assert "psf/requests" in names
    assert "o/seed" in names
    assert note is not None and "降级" in note
    assert adapter.calls
    ultra = next(c for c in candidates if c.repo_name == "ultralytics/ultralytics")
    assert ultra.discovered_by == "model_recall"


async def test_rag_builtin_fallback_appends_degraded_note(stub_settings) -> None:
    adapter = _FakeAdapter(error=True)

    candidates, note = await node.discover_candidates(
        "RAG 架构调研：对比主流框架",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
        template="rag_framework_comparison",
    )

    assert [c.repo_url for c in candidates[:3]] == [
        "https://github.com/langchain-ai/langchain",
        "https://github.com/run-llama/llama_index",
        "https://github.com/deepset-ai/haystack",
    ]
    assert note is not None
    assert "降级" in note
    assert "内置 RAG" in note


async def test_rag_builtin_fallback_appends_filter_note(stub_settings) -> None:
    html = _candidate("cirosantilli/china-dictatorship", 50000)
    adapter = _FakeAdapter(
        [html],
        inspect_map={
            "cirosantilli/china-dictatorship": _html_structure(
                "cirosantilli/china-dictatorship"
            )
        },
    )

    candidates, note = await node.discover_candidates(
        "RAG 架构调研：对比主流框架",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
        template="rag_framework_comparison",
    )

    urls = [c.repo_url for c in candidates]
    assert "https://github.com/langchain-ai/langchain" in urls
    assert "cirosantilli/china-dictatorship" not in urls
    assert note is not None
    assert "已过滤" in note
    assert "内置 RAG" in note


async def test_caps_auto_discovered_keeps_selected_seeds(stub_settings) -> None:
    stub_settings.repo_discovery_max_candidates = 2
    adapter = _FakeAdapter(
        [_candidate("o/a", 1000), _candidate("o/b", 900), _candidate("o/c", 800)]
    )

    candidates, _ = await node.discover_candidates(
        "software research",
        ["https://github.com/o/seed"],
        adapter=adapter,
        gateway=_FakeGateway(),
    )

    assert [c.repo_name for c in candidates] == ["o/seed", "o/a"]
    assert candidates[0].selected is True
    assert candidates[0].discovered_by == "user_seed"


async def test_selected_may_exceed_max_candidates(stub_settings) -> None:
    stub_settings.repo_discovery_max_candidates = 2
    adapter = _FakeAdapter([_candidate("random/repo", 999999)])

    candidates, _ = await node.discover_candidates(
        "RAG 架构调研：对比主流框架",
        [],
        adapter=adapter,
        gateway=_FakeGateway(),
        template="rag_framework_comparison",
    )

    urls = [c.repo_url for c in candidates]
    assert urls[:3] == [
        "https://github.com/langchain-ai/langchain",
        "https://github.com/run-llama/llama_index",
        "https://github.com/deepset-ai/haystack",
    ]
    assert "https://github.com/random/repo" not in urls
    assert all(c.selected for c in candidates)


async def test_empty_sanitized_fill_in_queries_fallback_to_goal(stub_settings) -> None:
    adapter = _FakeAdapter([_candidate("o/found", 500)])
    gateway = _FakeGateway(
        {
            "intent": "other",
            "domain": "software",
            "named_in_user_text": [],
            "recalled": [],
            "fill_in_queries": ["stars:>=200", "   "],
        }
    )

    candidates, note = await node.discover_candidates(
        "compare python http libraries",
        [],
        adapter=adapter,
        gateway=gateway,
    )

    assert adapter.calls
    assert adapter.calls[0] == ["compare python http libraries"]
    assert any(c.repo_name == "o/found" for c in candidates)
    assert note is None


async def test_rerank_can_drop_rag_builtin_on_non_rag_topic(stub_settings) -> None:
    langchain = RepoCandidate(
        repo_url="https://github.com/langchain-ai/langchain",
        repo_name="langchain-ai/langchain",
        stars=95000,
        discovered_by="github_search",
    )
    adapter = _FakeAdapter([langchain, _candidate("psf/requests", 51000)])
    gateway = _FakeGateway(
        rerank=[
            {
                "index": 0,
                "keep": False,
                "score": 0.01,
                "label": "off_topic",
                "reason": "not an http client",
            },
            {
                "index": 1,
                "keep": True,
                "score": 0.9,
                "label": "software_project",
                "reason": "http library",
            },
        ]
    )

    candidates, _ = await node.discover_candidates(
        "python http client library",
        [],
        adapter=adapter,
        gateway=gateway,
    )

    assert [c.repo_name for c in candidates] == ["psf/requests"]


async def test_rerank_never_drops_rag_builtins_on_rag_topic(stub_settings) -> None:
    langchain = RepoCandidate(
        repo_url="https://github.com/langchain-ai/langchain",
        repo_name="langchain-ai/langchain",
        stars=95000,
        discovered_by="github_search",
    )
    adapter = _FakeAdapter([langchain, _candidate("other/lib", 400)])
    gateway = _FakeGateway(
        rerank=[
            {
                "index": 0,
                "keep": False,
                "score": 0.0,
                "label": "off_topic",
                "reason": "drop langchain",
            },
            {
                "index": 1,
                "keep": False,
                "score": 0.0,
                "label": "off_topic",
                "reason": "drop other",
            },
        ]
    )

    candidates, _ = await node.discover_candidates(
        "RAG 架构调研：对比主流框架",
        [],
        adapter=adapter,
        gateway=gateway,
        template="rag_framework_comparison",
    )

    urls = [c.repo_url for c in candidates]
    assert "https://github.com/langchain-ai/langchain" in urls
    assert "https://github.com/run-llama/llama_index" in urls
    assert "https://github.com/deepset-ai/haystack" in urls
    assert "https://github.com/other/lib" not in urls


def test_repo_discovery_node_writes_discovery_note(monkeypatch, stub_settings) -> None:
    async def _fake_discover(goal, repo_urls, **kwargs):
        return [_candidate("o/a", 400)], "已过滤 1 个非工程仓"

    monkeypatch.setattr(node, "discover_candidates", _fake_discover)
    monkeypatch.setattr(node, "get_repo_discovery_adapter", lambda: object())
    monkeypatch.setattr(node, "get_model_gateway", lambda: object())

    update = node.repo_discovery({"goal": "research software", "repo_urls": []})

    assert update["discovery_note"] == "已过滤 1 个非工程仓"
    assert update["repo_candidates"][0]["repo_name"] == "o/a"
    assert update["errors"][0]["message"] == "已过滤 1 个非工程仓"



def test_seed_repo_also_found_by_discovery_is_labeled_user_seed() -> None:
    """A repo the user passed in repo_urls stays ``user_seed`` even if recall found it."""
    recalled = RepoCandidate(
        repo_url="https://github.com/pallets/itsdangerous",
        repo_name="pallets/itsdangerous",
        stars=3138,
        relevance_score=1.0,
        discovered_by="model_recall",
    )
    other = RepoCandidate(
        repo_url="https://github.com/pallets/flask",
        repo_name="pallets/flask",
        stars=70000,
        relevance_score=0.5,
        discovered_by="model_recall",
    )
    merged = node._merge_seeds_and_selection(
        [recalled, other], ["https://github.com/pallets/itsdangerous.git"]
    )
    by_name = {c.repo_name: c for c in merged}
    assert len(merged) == 2
    assert by_name["pallets/itsdangerous"].discovered_by == "user_seed"
    assert by_name["pallets/itsdangerous"].selected is True
    assert by_name["pallets/itsdangerous"].stars == 3138
    assert by_name["pallets/flask"].discovered_by == "model_recall"
    assert by_name["pallets/flask"].selected is False
