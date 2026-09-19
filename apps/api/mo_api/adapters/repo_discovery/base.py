"""RepoDiscovery 适配器抽象基类（PRD F-015）。"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ...models.repo_discovery import RepoCandidate, RepoStructure


class RepoDiscoveryError(Exception):
    """仓库发现失败（脱敏，不含 token/堆栈）。"""


class RepoDiscoveryAdapter(ABC):
    @abstractmethod
    async def search(
        self,
        queries: list[str],
        *,
        per_query: int = 5,
        limit: int = 15,
    ) -> list[RepoCandidate]:
        """按关键词查询，返回去重后的候选仓库列表（按 stars 降序）。"""

    async def resolve_repo(self, full_name: str) -> RepoCandidate | None:
        """按 owner/repo 精确解析。默认不支持，避免打断现有 fake 子类。"""
        return None

    async def search_by_name(self, brand: str, *, limit: int = 3) -> list[RepoCandidate]:
        """按仓库名搜索。默认不支持，避免打断现有 fake 子类。"""
        return []

    async def inspect_structure(self, full_name: str) -> RepoStructure | None:
        """探查根目录与语言结构。默认不支持，避免打断现有 fake 子类。"""
        return None
