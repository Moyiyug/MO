"""repo_discovery 节点（PRD F-015）：点名抽取 -> DiscoveryBrief -> 召回解析 -> 补漏搜索 -> 去镜像 -> 结构过滤 -> keep/drop 重排。

仅取仓库元数据（低成本、不克隆），产出 RepoCandidate 候选清单写入图状态，
随后在 PlanMode 中由用户确认（R-001/R-002）。所有外部调用失败均降级，
不让 PlanMode 因发现失败而硬中断。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import re

from ...adapters.model_gateway.gateway import ModelGateway, get_model_gateway
from ...adapters.repo_discovery import (
    RepoDiscoveryAdapter,
    RepoDiscoveryError,
    get_repo_discovery_adapter,
)
from ...config import get_settings
from ...models.repo_discovery import DiscoveryBrief, RepoCandidate
from ..state import MOState
from .repo_discovery_brief import (
    extract_named_repos,
    generate_discovery_brief,
    sanitize_fill_in_query,
)
from .repo_discovery_structure import filter_non_engineering

logger = logging.getLogger("mo_api.repo_discovery")

NODE_ID = "repo_discovery"


def _name_from_url(url: str) -> str:
    m = re.search(r"github\.com/([^/]+/[^/?#]+)", url)
    if m:
        return m.group(1).removesuffix(".git")
    return url


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _normalize_name_token(value: str) -> str:
    return value.lower().replace("-", "").replace("_", "")


def _repo_segment(repo_name: str) -> str:
    return repo_name.rsplit("/", 1)[-1]


def _brand_matches_repo(brand_name: str, repo_name: str) -> bool:
    brand = _normalize_name_token(brand_name)
    segment = _normalize_name_token(_repo_segment(repo_name))
    if not brand or not segment:
        return False
    return brand == segment or brand in segment or segment in brand


def _seed_url_set(repo_urls: list[str]) -> set[str]:
    seeds: set[str] = set()
    for raw in repo_urls:
        url = raw.strip()
        if not url:
            continue
        seeds.add(url)
        if url.endswith(".git"):
            seeds.add(url[: -len(".git")])
        else:
            seeds.add(f"{url}.git")
    return seeds


def _is_user_seed_url(candidate: RepoCandidate, seed_urls: set[str]) -> bool:
    if candidate.repo_url in seed_urls:
        return True
    github_url = f"https://github.com/{candidate.repo_name}"
    return github_url in seed_urls or f"{github_url}.git" in seed_urls


def _merge_discovered_by_url(
    preferred: list[RepoCandidate], extra: list[RepoCandidate]
) -> list[RepoCandidate]:
    by_url: dict[str, RepoCandidate] = {}
    for candidate in preferred:
        by_url[candidate.repo_url] = candidate
    for candidate in extra:
        if candidate.repo_url not in by_url:
            by_url[candidate.repo_url] = candidate
    return list(by_url.values())


async def resolve_recalled(
    brief: DiscoveryBrief,
    adapter: RepoDiscoveryAdapter,
    *,
    min_stars: int,
) -> list[RepoCandidate]:
    """落实模型召回：解析成功且达到星级门槛才保留。"""
    resolved: list[RepoCandidate] = []
    for item in brief.recalled:
        owner_repo = (item.owner_repo or "").strip()
        candidate: RepoCandidate | None = None
        try:
            if owner_repo:
                candidate = await adapter.resolve_repo(owner_repo)
            elif item.brand_name.strip():
                hits = await adapter.search_by_name(item.brand_name, limit=3)
                matched = [
                    hit for hit in hits if _brand_matches_repo(item.brand_name, hit.repo_name)
                ]
                if matched:
                    candidate = max(matched, key=lambda hit: hit.stars)
        except RepoDiscoveryError:
            logger.debug("resolve recalled failed: %s", item.brand_name)
            continue
        if candidate is None:
            continue
        if min_stars > 0 and candidate.stars < min_stars:
            continue
        resolved.append(
            candidate.model_copy(
                update={
                    "discovered_by": "model_recall",
                    "relevance_reason": item.reason,
                }
            )
        )
    return resolved


def dedupe_by_repo_name(candidates: list[RepoCandidate]) -> list[RepoCandidate]:
    """同一 repo 名（忽略 owner、大小写）只留 stars 最高者。"""
    best: dict[str, RepoCandidate] = {}
    order: list[str] = []
    for candidate in candidates:
        key = _repo_segment(candidate.repo_name).lower()
        existing = best.get(key)
        if existing is None:
            best[key] = candidate
            order.append(key)
        elif candidate.stars > existing.stars:
            best[key] = candidate
    return [best[key] for key in order]


def drop_dot_github(candidates: list[RepoCandidate]) -> list[RepoCandidate]:
    """丢掉仓库名为 .github 的 profile 仓。"""
    return [c for c in candidates if _repo_segment(c.repo_name).lower() != ".github"]


async def _resolve_extracted_names(
    names: list[str],
    adapter: RepoDiscoveryAdapter,
    *,
    min_stars: int,
    seed_urls: set[str],
    skip_names: set[str],
) -> list[RepoCandidate]:
    out: list[RepoCandidate] = []
    seen = {name.lower() for name in skip_names}
    for full_name in names:
        key = full_name.lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            candidate = await adapter.resolve_repo(full_name)
        except RepoDiscoveryError:
            logger.debug("resolve named repo failed: %s", full_name)
            continue
        if candidate is None:
            continue
        if (
            min_stars > 0
            and candidate.stars < min_stars
            and not _is_user_seed_url(candidate, seed_urls)
        ):
            continue
        out.append(candidate)
    return out


_RERANK_LABELS = (
    "software_project",
    "off_topic",
    "mirror_or_copy",
    "non_code",
    "listicle",
)


def _is_protected_from_rerank_drop(
    candidate: RepoCandidate, protected_urls: set[str]
) -> bool:
    if candidate.discovered_by == "user_seed":
        return True
    return _is_user_seed_url(candidate, protected_urls)


async def _rerank(
    goal: str,
    candidates: list[RepoCandidate],
    gateway: ModelGateway,
    *,
    repo_urls: list[str] | None = None,
    builtin_urls: set[str] | None = None,
) -> None:
    """LLM keep/drop + 相关性分；失败则 stars 归一化且不删除。原地修改 candidates。"""
    if not candidates:
        return

    def _stars_fallback() -> None:
        max_stars = max((c.stars for c in candidates), default=0) or 1
        for c in candidates:
            c.relevance_score = round(min(1.0, c.stars / max_stars), 3)
            if not c.relevance_reason:
                c.relevance_reason = "按 stars 热度排序（未启用模型相关性评估）"

    protected_urls = _seed_url_set([*(repo_urls or []), *(builtin_urls or set())])

    listing = "\n".join(
        f"{i}. {c.repo_name} (stars={c.stars}, lang={c.language or 'n/a'}): "
        f"{(c.description or '')[:160]}"
        for i, c in enumerate(candidates)
    )
    labels = " | ".join(_RERANK_LABELS)
    prompt = (
        "Judge whether each repository is a software project relevant to the research goal.\n"
        "Use only the repository name, description, and language. "
        "Do not do political classification.\n"
        "Return ONLY a JSON array of objects:\n"
        '[{"index":0,"keep":true,"score":0.9,"label":"software_project","reason":"..."}].\n'
        f"label must be one of: {labels}.\n"
        "keep=true for an on-topic software project; keep=false to drop "
        "(off_topic, mirror_or_copy, non_code, or listicle).\n"
        "score is relevance from 0 to 1.\n\n"
        f"Research goal: {goal}\n\nRepositories:\n{listing}"
    )
    try:
        raw = await gateway.complete_recipe(
            "discovery.rerank",
            [{"role": "user", "content": prompt}],
        )
    except Exception:  # noqa: BLE001
        _stars_fallback()
        return

    text = _strip_code_fence(raw)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        _stars_fallback()
        return

    if not isinstance(data, list):
        _stars_fallback()
        return

    parsed: dict[int, tuple[bool, float, str]] = {}
    for entry in data:
        if not isinstance(entry, dict):
            continue
        idx = entry.get("index")
        if not isinstance(idx, int) or not (0 <= idx < len(candidates)):
            continue
        if idx in parsed:
            continue
        keep = entry.get("keep")
        if not isinstance(keep, bool):
            continue
        try:
            score = float(entry.get("score", 0.0))
        except (TypeError, ValueError):
            continue
        parsed[idx] = (
            keep,
            max(0.0, min(1.0, score)),
            str(entry.get("reason", ""))[:300],
        )

    if not parsed:
        _stars_fallback()
        return

    # keep=True 全是 1.0 且 ≥3 条：模型未区分，回退且不删除
    keep_true_scores = [score for keep, score, _ in parsed.values() if keep]
    if len(keep_true_scores) >= 3 and all(score == 1.0 for score in keep_true_scores):
        _stars_fallback()
        return

    kept: list[RepoCandidate] = []
    for i, candidate in enumerate(candidates):
        entry = parsed.get(i)
        if entry is None:
            kept.append(candidate)
            continue
        keep, score, reason = entry
        candidate.relevance_score = score
        candidate.relevance_reason = reason
        if keep or _is_protected_from_rerank_drop(candidate, protected_urls):
            kept.append(candidate)
    candidates[:] = kept


def _merge_seeds_and_selection(
    discovered: list[RepoCandidate], repo_urls: list[str]
) -> list[RepoCandidate]:
    """合并已发现候选与用户种子/已选仓库；已选项置顶。"""
    by_url: dict[str, RepoCandidate] = {c.repo_url: c for c in discovered}
    seed_urls = _seed_url_set(repo_urls)
    seeded_names: set[str] = set()
    for key, candidate in list(by_url.items()):
        if _is_user_seed_url(candidate, seed_urls):
            # The user named this repo; discovery only enriched its metadata.
            by_url[key] = candidate.model_copy(
                update={"selected": True, "discovered_by": "user_seed"}
            )
            seeded_names.add(candidate.repo_name.lower())
    for url in repo_urls:
        url = url.strip()
        if not url:
            continue
        if url in by_url:
            continue
        if _name_from_url(url).lower() in seeded_names:
            continue
        else:
            by_url[url] = RepoCandidate(
                repo_url=url,
                repo_name=_name_from_url(url),
                relevance_score=1.0,
                relevance_reason="用户提供的种子仓库",
                selected=True,
                discovered_by="user_seed",
            )
    merged = list(by_url.values())
    merged.sort(key=lambda c: (not c.selected, -c.relevance_score, -c.stars))
    return merged


def _cap_to_max_candidates(
    merged: list[RepoCandidate], max_candidates: int
) -> list[RepoCandidate]:
    """Keep every selected/user_seed row, then fill remaining slots up to max."""
    if max_candidates < 0 or len(merged) <= max_candidates:
        return merged
    pinned: list[RepoCandidate] = []
    rest: list[RepoCandidate] = []
    for candidate in merged:
        if candidate.selected or candidate.discovered_by == "user_seed":
            pinned.append(candidate)
        else:
            rest.append(candidate)
    if len(pinned) >= max_candidates:
        return pinned
    return pinned + rest[: max_candidates - len(pinned)]


def _is_rag_framework_topic(goal: str, template: str | None = None) -> bool:
    text = f"{goal} {template or ''}".lower()
    return "rag" in text and any(
        marker in text
        for marker in (
            "framework",
            "architecture",
            "架构",
            "框架",
            "comparison",
            "对比",
            "调研",
        )
    )


def _rag_framework_candidates() -> list[RepoCandidate]:
    """Stable built-in candidates for the RAG framework survey demo."""
    return [
        RepoCandidate(
            repo_url="https://github.com/langchain-ai/langchain",
            repo_name="langchain-ai/langchain",
            description="LLM application framework with chains, tools, agents, and retrieval integrations.",
            stars=95000,
            language="Python",
            topics=["llm", "rag", "agents", "framework"],
            relevance_score=0.98,
            relevance_reason="内置 RAG 架构调研候选：LLM/RAG 应用编排生态代表。",
            selected=True,
            discovered_by="github_search",
        ),
        RepoCandidate(
            repo_url="https://github.com/run-llama/llama_index",
            repo_name="run-llama/llama_index",
            description="Data framework focused on indexing, retrieval, and RAG application pipelines.",
            stars=38000,
            language="Python",
            topics=["rag", "llm", "retrieval", "index"],
            relevance_score=0.96,
            relevance_reason="内置 RAG 架构调研候选：面向 RAG 数据索引与检索链路。",
            selected=True,
            discovered_by="github_search",
        ),
        RepoCandidate(
            repo_url="https://github.com/deepset-ai/haystack",
            repo_name="deepset-ai/haystack",
            description="Framework for production search, retrieval, and LLM pipelines.",
            stars=17000,
            language="Python",
            topics=["rag", "search", "llm", "pipeline"],
            relevance_score=0.94,
            relevance_reason="内置 RAG 架构调研候选：搜索/检索管道与生产 RAG 场景代表。",
            selected=True,
            discovered_by="github_search",
        ),
    ]


async def discover_candidates(
    goal: str,
    repo_urls: list[str],
    *,
    adapter: RepoDiscoveryAdapter,
    gateway: ModelGateway,
    template: str | None = None,
) -> tuple[list[RepoCandidate], str | None]:
    """核心发现流程（可注入 adapter/gateway，便于单测）。"""
    settings = get_settings()
    note: str | None = None
    discovered: list[RepoCandidate] = []
    builtins = _rag_framework_candidates() if _is_rag_framework_topic(goal, template) else []

    # DemoMode：离线返回预烤候选，保证无网络也能演示自动发现（F-014）
    if getattr(settings, "demo_mode", False):
        from ...demo.fixtures import build_demo_repo_candidates

        discovered = build_demo_repo_candidates()
        if builtins:
            builtin_urls = {c.repo_url for c in builtins}
            discovered = builtins + [
                c for c in discovered if c.repo_url not in builtin_urls
            ]
        merged = _cap_to_max_candidates(
            _merge_seeds_and_selection(discovered, repo_urls),
            settings.repo_discovery_max_candidates,
        )
        return merged, "DemoMode：使用离线预烤候选仓库。"

    if settings.repo_discovery_enabled and goal.strip():
        min_stars = int(getattr(settings, "repo_discovery_min_stars", 200) or 0)
        named = extract_named_repos(goal)
        try:
            brief = await generate_discovery_brief(goal, gateway)
        except Exception:  # noqa: BLE001 - brief 失败则降级为 goal 查询
            brief = None

        def _goal_fallback_queries() -> list[str]:
            fallback = goal.strip()[:120]
            cleaned = sanitize_fill_in_query(fallback) if fallback else ""
            return [cleaned] if cleaned else []

        recalled: list[RepoCandidate] = []
        if brief is None:
            fill_in_queries = _goal_fallback_queries()
        else:
            recalled = await resolve_recalled(brief, adapter, min_stars=min_stars)
            fill_in_queries = []
            for query in brief.fill_in_queries:
                if not str(query).strip():
                    continue
                cleaned = sanitize_fill_in_query(query)
                if cleaned:
                    fill_in_queries.append(cleaned)
            if not fill_in_queries:
                fill_in_queries = _goal_fallback_queries()

        named_resolved = await _resolve_extracted_names(
            named,
            adapter,
            min_stars=min_stars,
            seed_urls=_seed_url_set(repo_urls),
            skip_names={candidate.repo_name for candidate in recalled},
        )

        searched: list[RepoCandidate] = []
        try:
            if fill_in_queries:
                searched = await adapter.search(
                    fill_in_queries,
                    per_query=settings.repo_discovery_per_query,
                    limit=settings.repo_discovery_max_candidates,
                )
        except RepoDiscoveryError as exc:
            note = f"自动发现失败，已降级：{exc}"
            logger.warning("repo discovery failed: %s", exc)

        discovered = drop_dot_github(
            dedupe_by_repo_name(
                _merge_discovered_by_url(recalled + named_resolved, searched)
            )
        )
        if discovered:
            discovered, dropped_n = await filter_non_engineering(
                discovered, adapter, repo_urls=repo_urls
            )
            if dropped_n > 0:
                filter_note = f"已过滤 {dropped_n} 个非工程仓"
                note = f"{note}；{filter_note}" if note else filter_note
        if discovered:
            await _rerank(
                goal,
                discovered,
                gateway,
                repo_urls=repo_urls,
                builtin_urls={c.repo_url for c in builtins} if builtins else set(),
            )
            if builtins:
                builtin_urls = {c.repo_url for c in builtins}
                discovered = builtins + [
                    c for c in discovered if c.repo_url not in builtin_urls
                ]
            discovered.sort(key=lambda c: (not c.selected, -c.relevance_score, -c.stars))
    elif not settings.repo_discovery_enabled:
        note = "自动发现已禁用（REPO_DISCOVERY_ENABLED=false），仅使用用户提供的仓库。"

    if builtins and not discovered:
        discovered = builtins
        builtin_note = "使用内置 RAG 架构调研候选仓库；可在计划页改选。"
        note = f"{note}；{builtin_note}" if note else builtin_note

    merged = _cap_to_max_candidates(
        _merge_seeds_and_selection(discovered, repo_urls),
        settings.repo_discovery_max_candidates,
    )
    if not merged and not note:
        note = "未发现相关仓库，请在创建任务时补充仓库 URL 或调整研究目标。"
    return merged, note


def _run_sync(coro):
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # 极少数情况下已处于事件循环中：在独立线程运行，避免嵌套循环报错
    if loop.is_running():
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
            return ex.submit(lambda: asyncio.run(coro)).result()
    return asyncio.run(coro)


def repo_discovery(state: MOState) -> MOState:
    """PlanMode 同步节点：调用异步发现流程，把候选写入图状态。"""
    goal = state.get("goal", "") or ""
    repo_urls = list(state.get("repo_urls") or [])
    template = state.get("template")

    adapter = get_repo_discovery_adapter()
    gateway = get_model_gateway()

    candidates, note = _run_sync(
        discover_candidates(
            goal,
            repo_urls,
            adapter=adapter,
            gateway=gateway,
            template=str(template) if template else None,
        )
    )

    update: MOState = {
        "repo_candidates": [c.model_dump(mode="json") for c in candidates]
    }
    if note:
        update["discovery_note"] = note
        errors = list(state.get("errors") or [])
        errors.append({"node": NODE_ID, "message": note})
        update["errors"] = errors
    return update
