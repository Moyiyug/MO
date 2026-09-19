"""RepoDiscovery 根目录结构过滤（PRD F-015）。

用 GitHub 元数据（根目录文件名与语言占比）丢掉非工程仓，不克隆。
inspect 失败或返回 None 时保留该仓。用户 seed URL 豁免。
"""

from __future__ import annotations

import asyncio
import logging
import re

from ...adapters.repo_discovery.base import RepoDiscoveryAdapter
from ...models.repo_discovery import RepoCandidate, RepoStructure

logger = logging.getLogger("mo_api.repo_discovery")

_ENGINEERING_MANIFESTS = frozenset(
    {
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "requirements.txt",
        "package.json",
        "package-lock.json",
        "Cargo.toml",
        "go.mod",
        "CMakeLists.txt",
        "pom.xml",
        "build.gradle",
        "Makefile",
        "Dockerfile",
        "composer.json",
        "Pipfile",
    }
)

_ENGINEERING_LANGUAGES = frozenset(
    {
        "Python",
        "TypeScript",
        "JavaScript",
        "Go",
        "Rust",
        "C",
        "C++",
        "Java",
        "Kotlin",
        "Swift",
        "C#",
        "Ruby",
        "PHP",
        "Scala",
        "Lua",
        "R",
        "Shell",
        "Jupyter Notebook",
    }
)

_INSPECT_CONCURRENCY = 5


def is_engineering_repo(struct: RepoStructure) -> bool:
    """根据根目录与语言判断是否为软件工程仓。"""
    if struct.repo == ".github":
        return False
    if any(name in _ENGINEERING_MANIFESTS for name in struct.root_names):
        return True
    if struct.language in _ENGINEERING_LANGUAGES:
        return True
    total = sum(struct.languages.values())
    if total > 0:
        engineering_bytes = sum(
            count
            for name, count in struct.languages.items()
            if name in _ENGINEERING_LANGUAGES
        )
        if engineering_bytes / total >= 0.30:
            return True
    return False


def _normalize_repo_url(url: str) -> str:
    value = (url or "").strip().rstrip("/")
    if value.lower().endswith(".git"):
        value = value[:-4].rstrip("/")
    return value


def _seed_url_set(repo_urls: list[str] | None) -> set[str]:
    seeds: set[str] = set()
    for raw in repo_urls or []:
        normalized = _normalize_repo_url(raw)
        if normalized:
            seeds.add(normalized)
    return seeds


def _is_seed_candidate(candidate: RepoCandidate, seeds: set[str]) -> bool:
    if not seeds:
        return False
    if _normalize_repo_url(candidate.repo_url) in seeds:
        return True
    github_url = _normalize_repo_url(f"https://github.com/{candidate.repo_name}")
    return github_url in seeds


def _candidate_full_name(candidate: RepoCandidate) -> str:
    name = (candidate.repo_name or "").strip().removesuffix(".git")
    if name.count("/") == 1:
        return name
    match = re.search(r"github\.com/([^/]+/[^/?#]+)", candidate.repo_url or "")
    if match:
        return match.group(1).removesuffix(".git")
    return name


async def filter_non_engineering(
    candidates: list[RepoCandidate],
    adapter: RepoDiscoveryAdapter,
    repo_urls: list[str] | None = None,
) -> tuple[list[RepoCandidate], int]:
    """丢掉非工程仓。user_seed 与原始 repo_urls 豁免；inspect None 则保留。"""
    if not candidates:
        return [], 0

    seeds = _seed_url_set(repo_urls)
    sem = asyncio.Semaphore(_INSPECT_CONCURRENCY)

    async def _keep(candidate: RepoCandidate) -> bool:
        if candidate.discovered_by == "user_seed" or _is_seed_candidate(
            candidate, seeds
        ):
            return True
        try:
            async with sem:
                struct = await adapter.inspect_structure(_candidate_full_name(candidate))
        except Exception:  # noqa: BLE001 - 结构检查失败则保留
            logger.debug("inspect_structure failed: %s", candidate.repo_name)
            return True
        if struct is None:
            return True
        return is_engineering_repo(struct)

    flags = await asyncio.gather(*[_keep(candidate) for candidate in candidates])
    kept = [candidate for candidate, keep in zip(candidates, flags, strict=True) if keep]
    dropped = len(candidates) - len(kept)
    return kept, dropped
