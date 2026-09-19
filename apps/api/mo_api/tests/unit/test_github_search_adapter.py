"""GitHubSearchAdapter 单测（F-015）。

全部用 respx mock httpx，禁止真实联网。
"""

from __future__ import annotations

import httpx
import pytest
import respx

from mo_api.adapters.repo_discovery import GitHubSearchAdapter
from mo_api.adapters.repo_discovery.base import RepoDiscoveryError
from mo_api.adapters.repo_discovery.github_search_adapter import (
    apply_min_stars_qualifier,
)

_BASE = "https://api.github.com"


def _item(
    full_name: str,
    stars: int,
    *,
    lang: str = "Python",
    size: int = 0,
    fork: bool = False,
    archived: bool = False,
) -> dict:
    return {
        "full_name": full_name,
        "html_url": f"https://github.com/{full_name}",
        "description": f"desc of {full_name}",
        "stargazers_count": stars,
        "language": lang,
        "pushed_at": "2026-01-01T00:00:00Z",
        "topics": ["llm", "agent"],
        "size": size,
        "fork": fork,
        "archived": archived,
    }


@respx.mock
async def test_search_maps_items_sorted_by_stars() -> None:
    respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(
            200,
            json={"items": [_item("a/low", 250), _item("b/high", 1000)]},
        )
    )
    adapter = GitHubSearchAdapter()
    out = await adapter.search(["llm agent"], per_query=5, limit=10)

    assert [c.repo_name for c in out] == ["b/high", "a/low"]
    assert out[0].stars == 1000
    assert out[0].repo_url == "https://github.com/b/high"
    assert out[0].language == "Python"
    assert out[0].discovered_by == "github_search"
    assert "llm" in out[0].topics


@respx.mock
async def test_search_dedupes_keeping_higher_stars() -> None:
    respx.get(f"{_BASE}/search/repositories").mock(
        side_effect=[
            httpx.Response(200, json={"items": [_item("x/dup", 250)]}),
            httpx.Response(200, json={"items": [_item("x/dup", 800)]}),
        ]
    )
    adapter = GitHubSearchAdapter()
    out = await adapter.search(["q1", "q2"], per_query=5, limit=10)

    assert len(out) == 1
    assert out[0].stars == 800


@respx.mock
async def test_search_respects_limit() -> None:
    items = [_item(f"o/r{i}", 200 + i) for i in range(20)]
    respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(200, json={"items": items})
    )
    adapter = GitHubSearchAdapter()
    out = await adapter.search(["q"], per_query=20, limit=5)
    assert len(out) == 5


async def test_search_empty_queries_returns_empty() -> None:
    adapter = GitHubSearchAdapter()
    assert await adapter.search(["", "  "]) == []


@respx.mock
async def test_search_http_error_wrapped() -> None:
    respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(403, json={"message": "rate limited"})
    )
    adapter = GitHubSearchAdapter()
    with pytest.raises(RepoDiscoveryError):
        await adapter.search(["q"])


@respx.mock
async def test_search_sends_auth_header_when_token_present(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secrettoken123")
    route = respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    adapter = GitHubSearchAdapter()
    await adapter.search(["q"])

    assert route.called
    auth = route.calls.last.request.headers.get("Authorization")
    assert auth == "Bearer ghp_secrettoken123"


def test_apply_min_stars_qualifier_appends_when_missing() -> None:
    assert apply_min_stars_qualifier("rag framework", 200) == (
        "rag framework stars:>=200"
    )


def test_apply_min_stars_qualifier_skips_when_disabled_or_present() -> None:
    assert apply_min_stars_qualifier("rag framework", 0) == "rag framework"
    assert apply_min_stars_qualifier("rag stars:>=1000", 200) == "rag stars:>=1000"


@respx.mock
async def test_search_appends_min_stars_qualifier_to_query() -> None:
    route = respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    adapter = GitHubSearchAdapter()
    await adapter.search(["rag framework"])

    query = route.calls.last.request.url.params.get("q")
    assert query is not None
    assert "rag framework" in query
    assert "stars:>=200" in query


@respx.mock
async def test_search_drops_repos_below_min_stars() -> None:
    respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    _item("o/homework", 12),
                    _item("o/framework", 12000),
                ]
            },
        )
    )
    adapter = GitHubSearchAdapter()
    out = await adapter.search(["rag"], per_query=5, limit=10)

    assert [c.repo_name for c in out] == ["o/framework"]
    assert out[0].stars == 12000


@respx.mock
async def test_resolve_repo_maps_github_payload() -> None:
    respx.get(f"{_BASE}/repos/ultralytics/ultralytics").mock(
        return_value=httpx.Response(200, json=_item("ultralytics/ultralytics", 30000))
    )
    got = await GitHubSearchAdapter().resolve_repo("ultralytics/ultralytics")
    assert got is not None
    assert got.stars == 30000
    assert got.repo_name == "ultralytics/ultralytics"
    assert got.discovered_by == "github_search"


@respx.mock
async def test_resolve_repo_404_returns_none() -> None:
    respx.get(f"{_BASE}/repos/no/such").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    assert await GitHubSearchAdapter().resolve_repo("no/such") is None


@respx.mock
async def test_resolve_repo_http_error_raises() -> None:
    respx.get(f"{_BASE}/repos/o/r").mock(
        return_value=httpx.Response(403, json={"message": "rate limited"})
    )
    with pytest.raises(RepoDiscoveryError):
        await GitHubSearchAdapter().resolve_repo("o/r")


@respx.mock
async def test_illegal_full_name_skips_http() -> None:
    route = respx.route(host="api.github.com").mock(
        return_value=httpx.Response(200, json={})
    )
    adapter = GitHubSearchAdapter()
    assert await adapter.resolve_repo("noslash") is None
    assert await adapter.resolve_repo("a/b/c") is None
    assert await adapter.inspect_structure("noslash") is None
    assert await adapter.inspect_structure("a/b/c") is None
    assert not route.called


@respx.mock
async def test_search_by_name_query_contains_in_name_and_min_stars() -> None:
    route = respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(200, json={"items": [_item("o/brand", 500)]})
    )
    out = await GitHubSearchAdapter().search_by_name("brand")
    query = route.calls.last.request.url.params.get("q")
    assert query is not None
    assert "brand in:name" in query
    assert "stars:>=200" in query
    assert route.calls.last.request.url.params.get("sort") == "stars"
    assert [c.repo_name for c in out] == ["o/brand"]


@respx.mock
async def test_search_by_name_reuses_min_stars_post_filter() -> None:
    respx.get(f"{_BASE}/search/repositories").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    _item("o/homework", 12),
                    _item("o/framework", 500),
                ]
            },
        )
    )
    out = await GitHubSearchAdapter().search_by_name("framework")
    assert [c.repo_name for c in out] == ["o/framework"]


@respx.mock
async def test_inspect_structure_lists_root_names() -> None:
    respx.get(f"{_BASE}/repos/o/r").mock(
        return_value=httpx.Response(200, json=_item("o/r", 500, lang="Python"))
    )
    respx.get(f"{_BASE}/repos/o/r/contents/").mock(
        return_value=httpx.Response(200, json=[{"name": "pyproject.toml", "type": "file"}])
    )
    respx.get(f"{_BASE}/repos/o/r/languages").mock(
        return_value=httpx.Response(200, json={"Python": 1000})
    )
    struct = await GitHubSearchAdapter().inspect_structure("o/r")
    assert struct is not None
    assert "pyproject.toml" in struct.root_names
    assert struct.owner == "o"
    assert struct.repo == "r"
    assert struct.language == "Python"
    assert struct.languages == {"Python": 1000}


@respx.mock
async def test_inspect_structure_http_error_returns_none() -> None:
    respx.get(f"{_BASE}/repos/o/r").mock(
        return_value=httpx.Response(500, json={"message": "boom"})
    )
    respx.get(f"{_BASE}/repos/o/r/contents/").mock(
        return_value=httpx.Response(200, json=[{"name": "pyproject.toml", "type": "file"}])
    )
    respx.get(f"{_BASE}/repos/o/r/languages").mock(
        return_value=httpx.Response(200, json={"Python": 1000})
    )
    assert await GitHubSearchAdapter().inspect_structure("o/r") is None


@respx.mock
async def test_inspect_structure_contents_404_returns_none() -> None:
    respx.get(f"{_BASE}/repos/o/r").mock(
        return_value=httpx.Response(200, json=_item("o/r", 500, lang="Python"))
    )
    respx.get(f"{_BASE}/repos/o/r/contents/").mock(
        return_value=httpx.Response(404, json={"message": "Not Found"})
    )
    respx.get(f"{_BASE}/repos/o/r/languages").mock(
        return_value=httpx.Response(200, json={"Python": 1000})
    )
    assert await GitHubSearchAdapter().inspect_structure("o/r") is None
