"""GitHub Search API 适配器（PRD F-015）。

只读公开仓库元数据（名称/stars/语言/简介/topics），不克隆、不下载，低成本。
token 仅从环境变量读取（config 只存变量名），失败包成 MO 错误对象并脱敏。
"""

from __future__ import annotations

import os
import re

import httpx

from ...services import network_config

from ...config import get_settings
from ...models.repo_discovery import RepoCandidate, RepoStructure
from .base import RepoDiscoveryAdapter, RepoDiscoveryError

_TOKEN_RE = re.compile(r"(gh[a-z]_[A-Za-z0-9]+)")
_STARS_QUALIFIER_RE = re.compile(r"\bstars\s*:", re.IGNORECASE)
_FULL_NAME_RE = re.compile(r"^[^/]+/[^/]+$")


def apply_min_stars_qualifier(query: str, min_stars: int) -> str:
    """Append stars:>=N unless the query already sets a stars qualifier."""
    text = (query or "").strip()
    if min_stars <= 0 or not text or _STARS_QUALIFIER_RE.search(text):
        return text
    return f"{text} stars:>={min_stars}"


def _parse_full_name(full_name: str) -> tuple[str, str] | None:
    text = (full_name or "").strip()
    if not _FULL_NAME_RE.fullmatch(text):
        return None
    owner, repo = text.split("/", 1)
    return owner, repo


def _sanitize_error(message: str) -> str:
    text = message or "repo discovery failed"
    text = _TOKEN_RE.sub("[REDACTED]", text)
    text = re.sub(r"(?i)(token|authorization|api[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return text[:500]


def _to_candidate(item: dict) -> RepoCandidate | None:
    repo_url = item.get("html_url")
    full_name = item.get("full_name")
    if not repo_url or not full_name:
        return None
    raw_desc = item.get("description")
    description: str | None = None
    if raw_desc:
        text = str(raw_desc).strip()
        if text:
            description = text[:240] + ("…" if len(text) > 240 else "")

    return RepoCandidate(
        repo_url=str(repo_url),
        repo_name=str(full_name),
        description=description,
        stars=int(item.get("stargazers_count") or 0),
        language=item.get("language"),
        pushed_at=item.get("pushed_at"),
        topics=list(item.get("topics") or []),
        discovered_by="github_search",
    )


class GitHubSearchAdapter(RepoDiscoveryAdapter):
    def __init__(self, base_url: str | None = None) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.github_api_base_url).rstrip("/")
        self._token_env = settings.github_token_env
        self._timeout = float(settings.repo_discovery_timeout_seconds)
        self._min_stars = int(getattr(settings, "repo_discovery_min_stars", 200) or 0)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = os.environ.get(self._token_env, "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def search(
        self,
        queries: list[str],
        *,
        per_query: int = 5,
        limit: int = 15,
    ) -> list[RepoCandidate]:
        cleaned = [q.strip() for q in queries if q and q.strip()]
        if not cleaned:
            return []

        deduped: dict[str, RepoCandidate] = {}
        try:
            async with httpx.AsyncClient(**network_config.httpx_kwargs(timeout=self._timeout)) as client:
                for query in cleaned:
                    resp = await client.get(
                        f"{self._base_url}/search/repositories",
                        params={
                            "q": apply_min_stars_qualifier(query, self._min_stars),
                            "sort": "stars",
                            "order": "desc",
                            "per_page": max(1, min(per_query, 50)),
                        },
                        headers=self._headers(),
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    for item in data.get("items", []):
                        candidate = _to_candidate(item)
                        if candidate is None:
                            continue
                        if self._min_stars > 0 and candidate.stars < self._min_stars:
                            continue
                        # 去重：保留 stars 更高者
                        existing = deduped.get(candidate.repo_url)
                        if existing is None or candidate.stars > existing.stars:
                            deduped[candidate.repo_url] = candidate
        except httpx.HTTPError as exc:
            raise RepoDiscoveryError(_sanitize_error(str(exc))) from exc
        except Exception as exc:  # noqa: BLE001 - 统一包成 MO 错误对象
            raise RepoDiscoveryError(_sanitize_error(str(exc))) from exc

        ranked = sorted(deduped.values(), key=lambda c: c.stars, reverse=True)
        return ranked[:limit]

    async def resolve_repo(self, full_name: str) -> RepoCandidate | None:
        parsed = _parse_full_name(full_name)
        if parsed is None:
            return None
        owner, repo = parsed
        try:
            async with httpx.AsyncClient(**network_config.httpx_kwargs(timeout=self._timeout)) as client:
                resp = await client.get(
                    f"{self._base_url}/repos/{owner}/{repo}",
                    headers=self._headers(),
                )
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return _to_candidate(resp.json())
        except httpx.HTTPError as exc:
            raise RepoDiscoveryError(_sanitize_error(str(exc))) from exc
        except Exception as exc:  # noqa: BLE001 - 统一包成 MO 错误对象
            raise RepoDiscoveryError(_sanitize_error(str(exc))) from exc

    async def search_by_name(self, brand: str, *, limit: int = 3) -> list[RepoCandidate]:
        text = (brand or "").strip()
        if not text:
            return []
        return await self.search([f"{text} in:name"], per_query=limit, limit=limit)

    async def inspect_structure(self, full_name: str) -> RepoStructure | None:
        parsed = _parse_full_name(full_name)
        if parsed is None:
            return None
        owner, repo = parsed
        try:
            async with httpx.AsyncClient(**network_config.httpx_kwargs(timeout=self._timeout)) as client:
                headers = self._headers()
                repo_resp = await client.get(
                    f"{self._base_url}/repos/{owner}/{repo}",
                    headers=headers,
                )
                repo_resp.raise_for_status()
                repo_data = repo_resp.json()
                if not isinstance(repo_data, dict):
                    return None

                contents_resp = await client.get(
                    f"{self._base_url}/repos/{owner}/{repo}/contents/",
                    headers=headers,
                )
                if contents_resp.status_code == 404:
                    return None
                contents_resp.raise_for_status()
                contents_data = contents_resp.json()
                if not isinstance(contents_data, list):
                    return None

                langs_resp = await client.get(
                    f"{self._base_url}/repos/{owner}/{repo}/languages",
                    headers=headers,
                )
                langs_resp.raise_for_status()
                langs_data = langs_resp.json()
                if not isinstance(langs_data, dict):
                    return None

                root_names = [
                    str(item["name"])
                    for item in contents_data
                    if isinstance(item, dict) and item.get("name")
                ]
                languages = {
                    str(name): int(bytes_count)
                    for name, bytes_count in langs_data.items()
                    if isinstance(bytes_count, int)
                }
                return RepoStructure(
                    owner=owner,
                    repo=repo,
                    language=repo_data.get("language"),
                    languages=languages,
                    root_names=root_names,
                    size_kb=int(repo_data.get("size") or 0),
                    fork=bool(repo_data.get("fork")),
                    archived=bool(repo_data.get("archived")),
                )
        except Exception:  # noqa: BLE001 - 结构检查失败则降级
            return None
