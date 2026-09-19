"""仓库自动发现数据模型（PRD F-015 RepoDiscovery）。

用户给出研究目标后，MO 通过 GitHub Search API + LLM 发现高相关热门仓库，
产出 RepoCandidate 列表，在 PlanMode 中由用户确认后再进入克隆/调研（R-001/R-002）。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DiscoveredBy = Literal["github_search", "user_seed", "model_recall"]

DiscoveryIntent = Literal[
    "named_repo",
    "framework_comparison",
    "algorithm_survey",
    "tooling",
    "other",
]

RecallConfidence = Literal["high", "medium"]


class RepoCandidate(BaseModel):
    """候选仓库（发现结果或用户种子）。"""

    repo_url: str
    repo_name: str
    description: str | None = None
    stars: int = 0
    language: str | None = None
    pushed_at: str | None = None
    topics: list[str] = Field(default_factory=list)
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    relevance_reason: str = ""
    selected: bool = False
    discovered_by: DiscoveredBy = "github_search"


class RecalledProject(BaseModel):
    """模型召回的著名项目（尚未经 GitHub 解析）。"""

    brand_name: str
    owner_repo: str | None = None
    reason: str
    confidence: RecallConfidence


class DiscoveryBrief(BaseModel):
    """一次 LLM 产出的发现简报：意图、点名、召回与补漏查询。"""

    intent: DiscoveryIntent
    domain: str
    named_in_user_text: list[str] = Field(default_factory=list)
    recalled: list[RecalledProject] = Field(default_factory=list, max_length=8)
    fill_in_queries: list[str] = Field(default_factory=list, max_length=3)


class RepoStructure(BaseModel):
    """GitHub 元数据探查结果（根目录与语言占比，用于非工程过滤）。"""

    owner: str
    repo: str
    language: str | None = None
    languages: dict[str, int] = Field(default_factory=dict)
    root_names: list[str] = Field(default_factory=list)
    size_kb: int
    fork: bool
    archived: bool


class RepoCandidateListResponse(BaseModel):
    """候选仓库列表响应。"""

    task_id: str
    candidates: list[RepoCandidate] = Field(default_factory=list)
    discovery_note: str | None = None


class RepoCandidateSelectRequest(BaseModel):
    """用户提交选中的候选仓库（写回 task.repo_urls）。"""

    selected_repo_urls: list[str] = Field(min_length=1, max_length=5)
