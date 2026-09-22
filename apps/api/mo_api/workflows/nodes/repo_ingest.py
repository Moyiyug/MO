"""repo_ingest 节点：克隆/摄取仓库并构建 RepoCard。"""

from __future__ import annotations

import logging
import traceback as _tb

from langgraph.types import interrupt

logger = logging.getLogger("mo_api.repo_ingest")

from ...agents.repo_card import build_repo_card
from ...config import get_settings
from ...models.enums import NodeStatus
from sqlmodel import Session

from ...services.repo_ingest_metrics import onnx_minilm_cache_present
from ...services.repo_ingest_pipeline import PipelineHooks, RepoIngestPipeline, RepoOutcome
from ...services.report_seed_service import ReportSeedService
from ...services.repo_ingest_metrics import measure_stage, safe_progress
from ...storage import db
from ...storage.repositories import RepoCardRepository
from ..execute_context import get_context, maybe_skip_node, publish_node_event
from ..state import MOState

NODE_ID = "repo_ingest"


async def repo_ingest(state: MOState) -> MOState:
    task_id = state.get("task_id", "")
    ctx = get_context(task_id)
    permissions = state.get("permissions") or {}

    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}

    if not permissions.get("allow_repo_clone", True):
        decision = interrupt(
            {
                "action": "repo_clone",
                "requires_approval": True,
                "node": NODE_ID,
            }
        )
        if not decision.get("approved"):
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.FAILED,
                error_message="仓库克隆未获批准",
                logs=["repo clone rejected by user"],
            )
            errors = list(state.get("errors") or [])
            errors.append({"node": NODE_ID, "msg": "clone not approved"})
            return {"errors": errors}

    await publish_node_event(
        ctx,
        NODE_ID,
        NodeStatus.RUNNING,
        input_summary="正在摄取仓库",
        logs=["repo ingest started"],
    )

    repo_cards = list(state.get("repo_cards") or [])
    evidence_items = list(state.get("evidence_items") or [])
    ingested_repos = list(state.get("ingested_repos") or [])
    errors = list(state.get("errors") or [])
    all_evidence_ids: list[str] = []
    vector_store = ctx.vector_store_factory(task_id)
    repo_urls = list(state.get("repo_urls") or [])
    repo_count = len(repo_urls)
    settings = get_settings()
    plan_version = getattr(ctx, "plan_version", None)
    if plan_version is not None and not onnx_minilm_cache_present():
        decision = interrupt(
            {
                "action": "embedding_cache",
                "requires_approval": True,
                "node": NODE_ID,
                "reason": "EMBEDDING_MODEL_CACHE_MISSING",
                "required_action": "停止并由部署者预置本地模型缓存",
                "impact": "缺少本地向量模型缓存时不能摄取仓库",
            }
        )
        if not decision.get("approved"):
            errors.append({"node": NODE_ID, "msg": "embedding cache missing"})
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.FAILED,
                error_message="缺少本地模型缓存",
                logs=["embedding cache missing"],
            )
            return {"errors": errors}

    pending = [url for url in repo_urls if url not in ingested_repos]
    skipped: list[str] = []
    for repo_url in list(pending):
        with Session(db.get_engine()) as session:
            if RepoCardRepository(session).exists_for_repo(task_id, repo_url):
                ingested_repos.append(repo_url)
                skipped.append(repo_url)
    pending = [url for url in pending if url not in skipped]

    async def _clone(_position: int, repo_url: str):
        with measure_stage("ingest"):
            return await ctx.repo_adapter.ingest(repo_url)

    async def _embed(position: int, repo_url: str, digest):
        await publish_node_event(
            ctx,
            NODE_ID,
            NodeStatus.RUNNING,
            logs=[safe_progress(position + 1, repo_count, "ingest", 1, 1)],
        )
        return digest

    async def _write(position: int, repo_url: str, digest):
        n_chunks = await vector_store.add_chunks(
            digest.content, source_uri=digest.source_uri
        )
        await publish_node_event(
            ctx,
            NODE_ID,
            NodeStatus.RUNNING,
            logs=[safe_progress(position + 1, repo_count, "index", n_chunks, n_chunks)],
        )
        return digest

    async def _card(position: int, repo_url: str, digest) -> RepoOutcome:
        try:
            with measure_stage("card"):
                card = await build_repo_card(
                    task_id,
                    digest,
                    ctx.model_gateway,
                    ctx.evidence_service,
                )
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=[safe_progress(position + 1, repo_count, "card", 1, 1)],
            )
            with Session(db.get_engine()) as session:
                RepoCardRepository(session).create(card)
            return RepoOutcome(
                position,
                repo_url,
                card=card.model_dump(mode="json"),
                evidence_ids=list(card.evidence_ids),
            )
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}".strip()
            if not detail or detail == f"{type(exc).__name__}:":
                detail = f"{type(exc).__name__}（无详细消息）"
            logger.warning(
                "repo ingest failed for %s: %s\n%s",
                repo_url, detail, _tb.format_exc(),
            )
            await publish_node_event(
                ctx,
                NODE_ID,
                NodeStatus.RUNNING,
                logs=[f"repo ingest failed for {repo_url}: {detail}"],
            )
            return RepoOutcome(position, repo_url, safe_error_code=detail[:200])

    pipeline = RepoIngestPipeline(
        PipelineHooks(clone=_clone, embed=_embed, write=_write, card=_card),
        max_inflight=settings.repo_ingest_max_inflight,
        max_buffer_bytes=settings.repo_ingest_max_buffer_bytes,
        card_concurrency=settings.repo_card_concurrency,
    )
    outcomes = await pipeline.run(pending)
    reviews = [item for item in outcomes if item.needs_review]
    if reviews:
        decision = interrupt(
            {
                "action": "repo_ingest_review",
                "requires_approval": True,
                "node": NODE_ID,
                "reason": reviews[0].safe_error_code or "needs_review",
                "required_action": "批准后才继续该仓库的未完成阶段",
                "impact": "未批准不会自动重试可能已经产生费用的模型请求",
            }
        )
        if not decision.get("approved"):
            errors.append({"node": NODE_ID, "msg": "ingest review rejected"})
    for item in outcomes:
        if item.card:
            ingested_repos.append(item.repo_url)
            repo_cards.append(item.card)
            all_evidence_ids.extend(item.evidence_ids)
        elif item.safe_error_code and not item.needs_review:
            errors.append(
                {"node": NODE_ID, "repo": item.repo_url, "msg": item.safe_error_code}
            )

    # 从 DB 重建 evidence_items（避免 state 累积重复）
    evidence_items = [
        item.model_dump(mode="json")
        for item in ctx.evidence_service.list_by_task(task_id)
    ]

    if repo_urls and not repo_cards:
        summary = (
            errors[-1].get("msg", "all repositories failed to ingest")
            if errors
            else "no repository content ingested"
        )
        await publish_node_event(
            ctx,
            NODE_ID,
            NodeStatus.FAILED,
            error_message=summary[:200],
            logs=[f"repo ingest failed: {summary}"],
        )
        raise RuntimeError(summary)

    result: MOState = {
        "repo_cards": repo_cards,
        "evidence_items": evidence_items,
        "ingested_repos": ingested_repos,
    }
    if errors:
        result["errors"] = errors

    try:
        with Session(db.get_engine()) as session:
            cards_for_seed = RepoCardRepository(session).list_by_task(task_id)
            if cards_for_seed:
                narrative_lines = [f"本次共摄取 {len(cards_for_seed)} 个仓库。"]
                for card in cards_for_seed:
                    narrative_lines.append(
                        f"- {card.repo_name}: "
                        f"{card.summary[:180] if card.summary else '暂无摘要'}；"
                        f"主要语言 {card.primary_language or '未知'}；"
                        f"入口 {', '.join(card.entrypoints[:3]) or '未识别'}。"
                    )
                seed_evidence_ids = list(
                    dict.fromkeys(
                        eid for card in cards_for_seed for eid in card.evidence_ids
                    )
                )
                ReportSeedService(session).upsert_seed(
                    task_id=task_id,
                    section_key="repo_overview",
                    node=NODE_ID,
                    narrative_seed="\n".join(narrative_lines),
                    structured_data={
                        "repo_cards": [
                            card.model_dump(mode="json") for card in cards_for_seed
                        ],
                        "ingested_repos": list(ingested_repos),
                        "errors": list(errors),
                    },
                    evidence_ids=seed_evidence_ids or all_evidence_ids,
                    warnings=[
                        str(error.get("msg", ""))
                        for error in errors
                        if isinstance(error, dict) and error.get("msg")
                    ],
                )
    except Exception as exc:
        logger.warning("repo_overview seed write failed: %s", exc)
    return result
