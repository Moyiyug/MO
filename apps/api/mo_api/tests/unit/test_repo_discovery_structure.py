"""RepoDiscovery 根目录结构过滤单测（F-015）。

假 adapter、禁止真实联网。
"""

from __future__ import annotations

import asyncio

from mo_api.models.repo_discovery import RepoCandidate, RepoStructure
from mo_api.workflows.nodes.repo_discovery_structure import (
    filter_non_engineering,
    is_engineering_repo,
)


def _html_struct(**overrides) -> RepoStructure:
    data = dict(
        owner="cirosantilli",
        repo="china-dictatorship",
        language="HTML",
        languages={"HTML": 9000},
        root_names=["README.md", "index.html"],
        size_kb=100,
        fork=False,
        archived=False,
    )
    data.update(overrides)
    return RepoStructure(**data)


def _python_struct(**overrides) -> RepoStructure:
    data = dict(
        owner="psf",
        repo="requests",
        language="Python",
        languages={"Python": 8000},
        root_names=["pyproject.toml", "src"],
        size_kb=100,
        fork=False,
        archived=False,
    )
    data.update(overrides)
    return RepoStructure(**data)


def _candidate(
    name: str,
    *,
    discovered_by: str = "github_search",
    url: str | None = None,
) -> RepoCandidate:
    return RepoCandidate(
        repo_url=url or f"https://github.com/{name}",
        repo_name=name,
        stars=1000,
        discovered_by=discovered_by,  # type: ignore[arg-type]
    )


class _InspectAdapter:
    def __init__(self, mapping: dict[str, RepoStructure | None]) -> None:
        self.mapping = mapping
        self.calls: list[str] = []

    async def inspect_structure(self, full_name: str) -> RepoStructure | None:
        self.calls.append(full_name)
        return self.mapping.get(full_name)


def test_html_propaganda_repo_is_not_engineering() -> None:
    struct = RepoStructure(
        owner="cirosantilli",
        repo="china-dictatorship",
        language="HTML",
        languages={"HTML": 9000},
        root_names=["README.md", "index.html"],
        size_kb=100,
        fork=False,
        archived=False,
    )
    assert is_engineering_repo(struct) is False


def test_python_package_is_engineering() -> None:
    struct = RepoStructure(
        owner="psf",
        repo="requests",
        language="Python",
        languages={"Python": 8000},
        root_names=["pyproject.toml", "src"],
        size_kb=100,
        fork=False,
        archived=False,
    )
    assert is_engineering_repo(struct) is True


def test_dot_github_repo_is_not_engineering() -> None:
    struct = RepoStructure(
        owner="gege-circle",
        repo=".github",
        language=None,
        languages={},
        root_names=["profile"],
        size_kb=1,
        fork=False,
        archived=False,
    )
    assert is_engineering_repo(struct) is False


def test_dot_github_repo_not_engineering_even_with_manifest() -> None:
    struct = _html_struct(
        owner="org",
        repo=".github",
        language="Python",
        languages={"Python": 100},
        root_names=["pyproject.toml"],
    )
    assert is_engineering_repo(struct) is False


def test_manifest_alone_is_engineering() -> None:
    struct = _html_struct(
        owner="o",
        repo="pkg",
        language="HTML",
        languages={"HTML": 9000},
        root_names=["package.json", "README.md"],
    )
    assert is_engineering_repo(struct) is True


def test_primary_engineering_language_is_engineering() -> None:
    struct = _html_struct(
        owner="o",
        repo="go-lib",
        language="Go",
        languages={"Go": 10, "HTML": 90},
        root_names=["README.md"],
    )
    assert is_engineering_repo(struct) is True


def test_engineering_language_share_meets_threshold() -> None:
    struct = _html_struct(
        owner="o",
        repo="mixed",
        language="HTML",
        languages={"Python": 30, "HTML": 70},
        root_names=["README.md"],
    )
    assert is_engineering_repo(struct) is True


def test_engineering_language_share_below_threshold() -> None:
    struct = _html_struct(
        owner="o",
        repo="mixed",
        language="HTML",
        languages={"Python": 29, "HTML": 71},
        root_names=["README.md"],
    )
    assert is_engineering_repo(struct) is False


async def test_filter_drops_non_engineering_keeps_engineering() -> None:
    html = _candidate("cirosantilli/china-dictatorship")
    py = _candidate("psf/requests")
    adapter = _InspectAdapter(
        {
            "cirosantilli/china-dictatorship": _html_struct(),
            "psf/requests": _python_struct(),
        }
    )

    kept, dropped = await filter_non_engineering([html, py], adapter)

    assert [c.repo_name for c in kept] == ["psf/requests"]
    assert dropped == 1
    assert adapter.calls == [
        "cirosantilli/china-dictatorship",
        "psf/requests",
    ]


async def test_filter_keeps_user_seed_html() -> None:
    seed = _candidate(
        "cirosantilli/china-dictatorship",
        discovered_by="user_seed",
    )
    adapter = _InspectAdapter(
        {"cirosantilli/china-dictatorship": _html_struct()}
    )

    kept, dropped = await filter_non_engineering([seed], adapter)

    assert dropped == 0
    assert kept == [seed]
    assert adapter.calls == []


async def test_filter_keeps_when_inspect_returns_none() -> None:
    cand = _candidate("mystery/repo")
    adapter = _InspectAdapter({"mystery/repo": None})

    kept, dropped = await filter_non_engineering([cand], adapter)

    assert dropped == 0
    assert [c.repo_name for c in kept] == ["mystery/repo"]
    assert adapter.calls == ["mystery/repo"]


async def test_filter_skips_original_repo_urls_even_if_github_search() -> None:
    pasted = _candidate(
        "cirosantilli/china-dictatorship",
        discovered_by="github_search",
    )
    adapter = _InspectAdapter(
        {"cirosantilli/china-dictatorship": _html_struct()}
    )

    kept, dropped = await filter_non_engineering(
        [pasted],
        adapter,
        repo_urls=["https://github.com/cirosantilli/china-dictatorship.git"],
    )

    assert dropped == 0
    assert kept == [pasted]
    assert adapter.calls == []


async def test_filter_skips_original_repo_url_with_trailing_slash() -> None:
    pasted = _candidate("o/html-site", discovered_by="github_search")
    adapter = _InspectAdapter({"o/html-site": _html_struct(owner="o", repo="html-site")})

    kept, dropped = await filter_non_engineering(
        [pasted],
        adapter,
        repo_urls=["https://github.com/o/html-site/"],
    )

    assert dropped == 0
    assert adapter.calls == []


async def test_filter_keeps_when_inspect_raises() -> None:
    class _Boom:
        async def inspect_structure(self, full_name: str) -> RepoStructure | None:
            raise RuntimeError("network")

    cand = _candidate("o/html-site")
    kept, dropped = await filter_non_engineering([cand], _Boom())

    assert dropped == 0
    assert [c.repo_name for c in kept] == ["o/html-site"]


async def test_filter_caps_concurrency_at_five() -> None:
    current = 0
    peak = 0

    class _SlowAdapter:
        async def inspect_structure(self, full_name: str) -> RepoStructure | None:
            nonlocal current, peak
            current += 1
            peak = max(peak, current)
            await asyncio.sleep(0.02)
            current -= 1
            return _html_struct(owner="o", repo=full_name.rsplit("/", 1)[-1])

    candidates = [_candidate(f"o/r{i}") for i in range(12)]
    kept, dropped = await filter_non_engineering(candidates, _SlowAdapter())

    assert kept == []
    assert dropped == 12
    assert peak <= 5
