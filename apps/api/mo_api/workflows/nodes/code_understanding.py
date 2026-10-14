"""code_understanding 节点：向量检索 + LLM 代码理解。"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlmodel import Session

from ...models.enums import (
    CODE_INSIGHT_LOCATOR_CORE_MODULE_PREFIX,
    CODE_INSIGHT_LOCATOR_EXECUTION_PATH,
    CODE_INSIGHT_LOCATOR_REPO_SUMMARY,
    CODE_INSIGHT_PREFIX_CORE_MODULE,
    ClaimLabel,
    EvidenceStrength,
    NodeStatus,
    SourceType,
)
from ...models.evidence import EvidenceItem
from ...models.repo_ingest import RepoHit, canonical_source_uri
from ...services.report_seed_service import ReportSeedService
from ...storage import db
from ...storage.repo_ingest_repository import RepoIngestRepository
from ...storage.vector_store import RepoVectorError
from ..execute_context import ExecuteContext, get_context, maybe_skip_node, publish_node_event
from ..state import MOState

logger = logging.getLogger("mo_api.code_understanding")

NODE_ID = "code_understanding"
PROMPT_VERSION = "code.understanding.sources.v2"
PROMPT_CHAR_BUDGET = 6000
MAX_SNIPPETS_PER_REPO = 2
MAX_SNIPPET_CHARS = 800
GAP_LOCATOR = "code:understanding_gap"
_V2_INSTRUCTIONS = (
    "prompt_version: code.understanding.sources.v2\n"
    "Respond with JSON only. One object per repo section. "
    "Do not copy modules or execution paths across repositories.\n"
    '{"repositories":[{"repo_url":"...","core_modules":["..."],"execution_path":"..."}]}\n'
)


def _parse_insights(raw: str) -> dict:
    """Legacy object schema only. v2 must not call this."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        logger.debug("JSON parse failed for LLM output: %s", text[:100])
    return {
        "core_modules": re.findall(r'"core_modules"\s*:\s*\[(.*?)\]', text, re.DOTALL),
        "execution_path": "",
    }


def _as_plan_version(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _published_urls(
    task_id: str, plan_version: int | None
) -> tuple[int | None, list[str], bool]:
    """Return ``(version, urls, ambiguous)``.

    A caller pin reads only that version. With no pin, a single published
    version is that version. Two published versions are ambiguous: do not
    pick one and do not fall back to another.
    """
    records = RepoIngestRepository(db.get_engine()).list_by_task(task_id)
    published = [
        row
        for row in records
        if isinstance(row.published_collection, str) and row.published_collection.strip()
    ]
    if plan_version is not None:
        urls = [
            row.canonical_source_uri
            for row in published
            if row.plan_version == plan_version
        ]
        return plan_version, urls, False
    if not published:
        return None, [], False
    versions = {row.plan_version for row in published}
    if len(versions) == 1:
        version = next(iter(versions))
        urls = [
            row.canonical_source_uri
            for row in published
            if row.plan_version == version
        ]
        return version, urls, False
    urls: list[str] = []
    seen: set[str] = set()
    for row in published:
        url = row.canonical_source_uri
        if url in seen:
            continue
        seen.add(url)
        urls.append(url)
    return None, urls, True


def _fit_header(goal: str, budget: int) -> str:
    base = f"{_V2_INSTRUCTIONS}Goal: "
    full = f"{base}{goal}\n"
    if len(full) <= budget:
        return full
    room = budget - len(base) - 1
    if room < 0:
        return full[:budget]
    return f"{base}{goal[:room]}\n"


def _render_section(url: str, hits: list[RepoHit], lengths: list[int]) -> str:
    body = f"## repo {url}\n"
    for hit, length in zip(hits, lengths, strict=True):
        if length <= 0:
            continue
        body += f"- locator: {hit.locator}\n{hit.document[:length]}\n"
    return body


def _second_snippet_cost(hit: RepoHit) -> int:
    """Locator line, one document character, and the trailing newline."""
    return len(f"- locator: {hit.locator}\n") + 2


def _usable_hits(hits: list[RepoHit]) -> list[RepoHit]:
    usable = [hit for hit in hits if isinstance(hit.document, str) and hit.document]
    return usable[:MAX_SNIPPETS_PER_REPO]


@dataclass
class _PromptRepo:
    url: str
    hits: list[RepoHit]
    lengths: list[int]


def _grow_repo(item: _PromptRepo, extra: int) -> int:
    """Give this repo one more snippet character, or open its second snippet."""
    for index, hit in enumerate(item.hits):
        if item.lengths[index] <= 0:
            continue
        cap = min(MAX_SNIPPET_CHARS, len(hit.document))
        if item.lengths[index] < cap:
            item.lengths[index] += 1
            return 1
        next_index = index + 1
        if next_index >= len(item.hits) or item.lengths[next_index] > 0:
            continue
        opening = _second_snippet_cost(item.hits[next_index])
        if opening > extra:
            return 0
        item.lengths[next_index] = 1
        return opening
    return 0


def build_v2_prompt(
    goal: str, packets: list[tuple[str, list[RepoHit]]]
) -> tuple[str, list[str], list[tuple[str, str]]]:
    """One prompt. One-snippet minima first; leftover characters rotate.

    A second snippet is opened only after the first snippet is full and the
    locator line still fits. That keeps a later repo from being dropped so an
    earlier repo can reserve two snippets.
    """
    budget = PROMPT_CHAR_BUDGET
    header = _fit_header(goal, budget)
    gaps: list[tuple[str, str]] = []
    prepared: list[tuple[str, list[RepoHit]]] = []
    for url, hits in packets:
        usable = _usable_hits(hits)
        if not usable:
            gaps.append((url, "no_hits"))
            continue
        prepared.append((url, usable))

    included: list[_PromptRepo] = []
    used = len(header)
    for url, usable in prepared:
        lengths = [1] + [0] * (len(usable) - 1)
        rendered = _render_section(url, usable, lengths)
        if used + len(rendered) > budget:
            gaps.append((url, "prompt_budget"))
            continue
        included.append(_PromptRepo(url, usable, lengths))
        used += len(rendered)

    extra = budget - used
    while extra > 0:
        progressed = False
        for item in included:
            if extra <= 0:
                break
            spent = _grow_repo(item, extra)
            if spent:
                extra -= spent
                progressed = True
        if not progressed:
            break

    parts = [header]
    included_urls = [item.url for item in included]
    for item in included:
        parts.append(_render_section(item.url, item.hits, item.lengths))
    return "".join(parts), included_urls, gaps


def _filter_hits(url: str, raw: list) -> list[RepoHit]:
    try:
        canonical = canonical_source_uri(url)
    except ValueError:
        return []
    kept: list[RepoHit] = []
    for hit in raw:
        source = getattr(hit, "source_uri", None)
        document = getattr(hit, "document", None)
        if not isinstance(source, str) or not isinstance(document, str) or not document:
            continue
        try:
            if canonical_source_uri(source) != canonical:
                continue
        except ValueError:
            continue
        if isinstance(hit, RepoHit):
            kept.append(hit)
            continue
        locator = getattr(hit, "locator", "")
        distance = getattr(hit, "distance", 0.0)
        try:
            distance_f = float(distance)
        except (TypeError, ValueError):
            distance_f = 0.0
        kept.append(
            RepoHit(
                document=document,
                locator=str(locator or ""),
                source_uri=canonical,
                distance=distance_f,
            )
        )
    return kept


def _strip_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_v2_repositories(raw: str) -> list | None:
    """None means the v2 payload is illegal. Do not regex-salvage modules."""
    try:
        data = json.loads(_strip_fence(raw))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    repositories = data.get("repositories")
    if not isinstance(repositories, list):
        return None
    return repositories


def _canonical_repo(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return canonical_source_uri(value)
    except ValueError:
        return None


def _modules(value: object) -> list[str] | None:
    if not isinstance(value, list):
        return None
    modules: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            return None
        modules.append(item.strip())
    return modules[:10]


def _execution_path(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _new_evidence(
    *,
    task_id: str,
    source_uri: str,
    locator: str,
    quote: str,
    strength: EvidenceStrength,
) -> EvidenceItem:
    return EvidenceItem(
        id=uuid.uuid4().hex,
        task_id=task_id,
        source_type=SourceType.MODEL_INFERENCE,
        source_uri=source_uri,
        locator=locator,
        quote_or_summary=quote[:2000],
        strength=strength,
        created_at=datetime.now(timezone.utc),
    )


async def _legacy_code_understanding(
    state: MOState,
    ctx: ExecuteContext,
    vector_store,
    task_id: str,
    goal: str,
) -> dict:
    hits = await vector_store.query(goal or "main entrypoint", n=5)
    context_snippets = "\n\n".join(
        f"[{h['locator']}]\n{h['document'][:800]}" for h in hits
    )

    prompt = (
        "Given the research goal and code snippets, respond with JSON:\n"
        '{"core_modules":["..."], "execution_path":"..."}\n\n'
        f"Goal: {goal}\n\nSnippets:\n{context_snippets[:6000]}"
    )
    raw = await ctx.model_gateway.complete_recipe(
        "code.understanding",
        [{"role": "user", "content": prompt}],
    )
    parsed = _parse_insights(raw)
    core_modules = parsed.get("core_modules") or []
    if isinstance(core_modules, list) and core_modules and isinstance(core_modules[0], str):
        modules = core_modules
    elif isinstance(core_modules, list) and core_modules:
        modules = re.findall(r'"([^"]+)"', str(core_modules[0]))
    else:
        modules = re.findall(r'"([^"]+)"', raw)[:5]

    execution_path = parsed.get("execution_path") or ""
    if not execution_path:
        match = re.search(r'"execution_path"\s*:\s*"([^"]+)"', raw)
        execution_path = match.group(1) if match else "unknown"

    code_insights = list(state.get("code_insights") or [])
    evidence_ids: list[str] = []

    ingested = (
        state.get("ingested_repos")
        or state.get("repo_urls")
        or ["unknown"]
    )
    primary_repo = ingested[0]

    if primary_repo == "unknown":
        await publish_node_event(
            ctx,
            NODE_ID,
            NodeStatus.RUNNING,
            logs=["code understanding: no ingested repos found, attribution may be incomplete"],
        )

    for module in modules[:10]:
        item = _new_evidence(
            task_id=task_id,
            source_uri=primary_repo,
            locator=f"{CODE_INSIGHT_LOCATOR_CORE_MODULE_PREFIX}{module}",
            quote=f"{CODE_INSIGHT_PREFIX_CORE_MODULE} {module}",
            strength=EvidenceStrength.MEDIUM,
        )
        eid = ctx.evidence_service.add(item)
        evidence_ids.append(eid)
        code_insights.append(
            {
                "type": "core_module",
                "module": module,
                "evidence_id": eid,
                "label": ClaimLabel.INFERENCE.value,
                "repo_url": primary_repo,
            }
        )

    path_item = _new_evidence(
        task_id=task_id,
        source_uri=primary_repo,
        locator=CODE_INSIGHT_LOCATOR_EXECUTION_PATH,
        quote=str(execution_path),
        strength=EvidenceStrength.MEDIUM,
    )
    path_eid = ctx.evidence_service.add(path_item)
    evidence_ids.append(path_eid)
    code_insights.append(
        {
            "type": "execution_path",
            "path": execution_path,
            "evidence_id": path_eid,
            "label": ClaimLabel.INFERENCE.value,
            "repo_url": primary_repo,
        }
    )

    for repo_url in ingested:
        summary_item = _new_evidence(
            task_id=task_id,
            source_uri=repo_url,
            locator=CODE_INSIGHT_LOCATOR_REPO_SUMMARY,
            quote=(
                f"Code understanding for {repo_url}: "
                f"{len(modules)} core modules, execution path: {execution_path}"
            ),
            strength=EvidenceStrength.MEDIUM,
        )
        seid = ctx.evidence_service.add(summary_item)
        evidence_ids.append(seid)
        code_insights.append(
            {
                "type": "repo_summary",
                "repo_url": repo_url,
                "evidence_id": seid,
                "label": ClaimLabel.INFERENCE.value,
            }
        )

    evidence_items = [
        item.model_dump(mode="json")
        for item in ctx.evidence_service.list_by_task(task_id)
    ]
    _write_legacy_seed(
        task_id,
        modules,
        execution_path,
        code_insights,
        primary_repo,
        evidence_ids,
    )
    return {"code_insights": code_insights, "evidence_items": evidence_items}


def _write_legacy_seed(
    task_id: str,
    modules: list,
    execution_path: object,
    code_insights: list[dict],
    primary_repo: str,
    evidence_ids: list[str],
) -> None:
    try:
        narrative_lines = ["代码结构分析识别了以下核心模块和执行路径："]
        if modules:
            narrative_lines.append("核心模块：" + ", ".join(str(m) for m in modules[:10]))
        if execution_path:
            narrative_lines.append(f"执行路径：{execution_path}")
        with Session(db.get_engine()) as session:
            ReportSeedService(session).upsert_seed(
                task_id=task_id,
                section_key="technical_route",
                node=NODE_ID,
                narrative_seed="\n".join(narrative_lines),
                structured_data={
                    "core_modules": [str(m) for m in modules[:10]],
                    "execution_path": str(execution_path),
                    "code_insights": code_insights,
                    "primary_repo": str(primary_repo),
                },
                evidence_ids=evidence_ids,
                warnings=[] if primary_repo != "unknown" else ["仓库归因不完整"],
            )
    except Exception as exc:
        logger.warning("technical_route seed write failed: %s", exc)


def _attribute_v2(
    raw: str, included: list[str]
) -> tuple[list[tuple[str, list[str], str]], list[tuple[str, str]]]:
    parsed = _parse_v2_repositories(raw)
    if parsed is None:
        return [], [(url, "invalid_response") for url in included]
    allowed = set(included)
    first: dict[str, dict] = {}
    for item in parsed:
        if not isinstance(item, dict):
            continue
        url = _canonical_repo(item.get("repo_url"))
        if url is None or url not in allowed or url in first:
            continue
        first[url] = item
    analyzed: list[tuple[str, list[str], str]] = []
    gaps: list[tuple[str, str]] = []
    for url in included:
        item = first.get(url)
        if item is None:
            gaps.append((url, "missing_model_repo"))
            continue
        modules = _modules(item.get("core_modules"))
        path = _execution_path(item.get("execution_path"))
        if modules is None or path is None:
            gaps.append((url, "invalid_repo"))
            continue
        analyzed.append((url, modules, path))
    return analyzed, gaps


async def _v2_code_understanding(
    state: MOState,
    ctx: ExecuteContext,
    vector_store,
    task_id: str,
    goal: str,
    urls: list[str],
    *,
    blocked_reason: str | None = None,
) -> dict:
    text = goal or "main entrypoint"
    packets: list[tuple[str, list[RepoHit]]] = []
    gaps: list[tuple[str, str]] = []
    if blocked_reason is not None:
        # No collection is this execution's. Do not query either version.
        gaps = [(url, blocked_reason) for url in urls]
    else:
        for url in urls:
            try:
                raw_hits = await vector_store.query_repo(url, text, n=5)
            except RepoVectorError:
                gaps.append((url, "index_unavailable"))
                continue
            packets.append((url, _filter_hits(url, list(raw_hits or []))))

    if packets:
        prompt, included, fit_gaps = build_v2_prompt(goal, packets)
        gaps.extend(fit_gaps)
        raw = await ctx.model_gateway.complete_recipe(
            "code.understanding",
            [{"role": "user", "content": prompt}],
        )
        analyzed, response_gaps = _attribute_v2(raw, included)
        gaps.extend(response_gaps)
    else:
        analyzed = []
    analyzed_by_url = {url: (modules, path) for url, modules, path in analyzed}
    gap_by_url = {url: reason for url, reason in gaps}

    code_insights = list(state.get("code_insights") or [])
    evidence_ids: list[str] = []
    for url in urls:
        found = analyzed_by_url.get(url)
        if found is None:
            reason = gap_by_url.get(url, "missing_model_repo")
            item = _new_evidence(
                task_id=task_id,
                source_uri=url,
                locator=GAP_LOCATOR,
                quote=f"pending {reason} {PROMPT_VERSION}",
                strength=EvidenceStrength.MISSING,
            )
            eid = ctx.evidence_service.add(item)
            evidence_ids.append(eid)
            code_insights.append(
                {
                    "type": "gap",
                    "repo_url": url,
                    "reason": reason,
                    "evidence_id": eid,
                    "label": ClaimLabel.PENDING.value,
                    "prompt_version": PROMPT_VERSION,
                }
            )
            continue
        modules, path = found
        for module in modules:
            item = _new_evidence(
                task_id=task_id,
                source_uri=url,
                locator=f"{CODE_INSIGHT_LOCATOR_CORE_MODULE_PREFIX}{module}",
                quote=f"{CODE_INSIGHT_PREFIX_CORE_MODULE} {module}",
                strength=EvidenceStrength.MEDIUM,
            )
            eid = ctx.evidence_service.add(item)
            evidence_ids.append(eid)
            code_insights.append(
                {
                    "type": "core_module",
                    "module": module,
                    "evidence_id": eid,
                    "label": ClaimLabel.INFERENCE.value,
                    "repo_url": url,
                    "prompt_version": PROMPT_VERSION,
                }
            )
        path_item = _new_evidence(
            task_id=task_id,
            source_uri=url,
            locator=CODE_INSIGHT_LOCATOR_EXECUTION_PATH,
            quote=path,
            strength=EvidenceStrength.MEDIUM,
        )
        path_eid = ctx.evidence_service.add(path_item)
        evidence_ids.append(path_eid)
        code_insights.append(
            {
                "type": "execution_path",
                "path": path,
                "evidence_id": path_eid,
                "label": ClaimLabel.INFERENCE.value,
                "repo_url": url,
                "prompt_version": PROMPT_VERSION,
            }
        )
        summary = _new_evidence(
            task_id=task_id,
            source_uri=url,
            locator=CODE_INSIGHT_LOCATOR_REPO_SUMMARY,
            quote=(
                f"Code understanding for {url}: "
                f"{len(modules)} core modules, execution path: {path}"
            ),
            strength=EvidenceStrength.MEDIUM,
        )
        summary_eid = ctx.evidence_service.add(summary)
        evidence_ids.append(summary_eid)
        code_insights.append(
            {
                "type": "repo_summary",
                "repo_url": url,
                "evidence_id": summary_eid,
                "label": ClaimLabel.INFERENCE.value,
                "prompt_version": PROMPT_VERSION,
            }
        )

    if gaps:
        await publish_node_event(
            ctx,
            NODE_ID,
            NodeStatus.RUNNING,
            logs=[f"code understanding gap: {url} {reason}" for url, reason in gaps],
        )

    evidence_items = [
        item.model_dump(mode="json")
        for item in ctx.evidence_service.list_by_task(task_id)
    ]
    _write_v2_seed(task_id, urls, analyzed_by_url, gap_by_url, code_insights, evidence_ids)
    if blocked_reason is None:
        from ...services.mechanism.run import run_mechanism_explainer

        try:
            mech_urls, ingest_failures = _with_failed_approved(state, urls)
            await run_mechanism_explainer(
                task_id=task_id,
                plan_version=getattr(vector_store, "plan_version", None) or ctx.plan_version,
                urls=mech_urls,
                ingest_failures=ingest_failures,
                topic=goal,
                ctx=ctx,
                store=vector_store,
            )
        except Exception:  # noqa: BLE001 — 机制解读永不拖垮节点
            logger.exception("MECHANISM_HOOK_FAILED task=%s", task_id)
    return {"code_insights": code_insights, "evidence_items": evidence_items}


def _with_failed_approved(state, urls: list[str]) -> tuple[list[str], dict[str, str]]:
    """Keep approved repos that failed ingest in plan order, with their error code.

    vLLM failed ingest (WORKER_RESULT_INVALID) and then vanished from the chapter with
    no trace. An approved repo is either explained or shown with its failure reason.
    """
    published = set(urls)
    codes: dict[str, str] = {}
    for item in state.get("errors") or []:
        if not isinstance(item, dict) or not item.get("repo"):
            continue
        try:
            key = canonical_source_uri(str(item["repo"]))
        except ValueError:
            continue
        codes.setdefault(key, str(item.get("msg") or "INGEST_FAILED"))
    ordered: list[str] = []
    failures: dict[str, str] = {}
    for raw in state.get("repo_urls") or []:
        try:
            url = canonical_source_uri(str(raw))
        except ValueError:
            continue
        if url in ordered:
            continue
        if url in published:
            ordered.append(url)
        else:
            ordered.append(url)
            failures[url] = codes.get(url, "INGEST_FAILED")
    ordered.extend(u for u in urls if u not in ordered)
    return ordered, failures


def _write_v2_seed(
    task_id: str,
    urls: list[str],
    analyzed_by_url: dict[str, tuple[list[str], str]],
    gap_by_url: dict[str, str],
    code_insights: list[dict],
    evidence_ids: list[str],
) -> None:
    repositories: list[dict] = []
    narrative = ["代码结构按仓库归因："]
    warnings: list[str] = []
    for url in urls:
        found = analyzed_by_url.get(url)
        if found is None:
            reason = gap_by_url.get(url, "missing_model_repo")
            repositories.append(
                {
                    "repo_url": url,
                    "status": "gap",
                    "reason": reason,
                    "core_modules": [],
                    "execution_path": "",
                }
            )
            narrative.append(f"{url}：未分析（{reason}）")
            warnings.append(f"{url} {reason}")
            continue
        modules, path = found
        repositories.append(
            {
                "repo_url": url,
                "status": "analyzed",
                "reason": "",
                "core_modules": list(modules),
                "execution_path": path,
            }
        )
        shown = ", ".join(modules) if modules else "（无）"
        narrative.append(f"{url}：核心模块 {shown}；执行路径：{path}")
    try:
        with Session(db.get_engine()) as session:
            ReportSeedService(session).upsert_seed(
                task_id=task_id,
                section_key="technical_route",
                node=NODE_ID,
                narrative_seed="\n".join(narrative),
                structured_data={
                    "prompt_version": PROMPT_VERSION,
                    "repositories": repositories,
                    "code_insights": code_insights,
                },
                evidence_ids=evidence_ids,
                warnings=warnings,
            )
    except Exception as exc:
        logger.warning("technical_route seed write failed: %s", exc)


async def code_understanding(state: MOState) -> dict:
    task_id = state.get("task_id", "")
    goal = state.get("goal", "")
    ctx = get_context(task_id)

    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}

    await publish_node_event(
        ctx,
        NODE_ID,
        NodeStatus.RUNNING,
        input_summary="分析代码结构与执行路径",
        logs=["code understanding started"],
    )

    vector_store = ctx.vector_store_factory(task_id)
    pinned = _as_plan_version(getattr(vector_store, "plan_version", None))
    version, urls, ambiguous = _published_urls(task_id, pinned)
    if ambiguous:
        return await _v2_code_understanding(
            state,
            ctx,
            vector_store,
            task_id,
            goal,
            urls,
            blocked_reason="ambiguous_plan_version",
        )
    if not urls:
        if pinned is not None:
            requested: list[str] = []
            for raw in state.get("repo_urls") or []:
                try:
                    requested.append(canonical_source_uri(str(raw)))
                except ValueError:
                    continue
            return await _v2_code_understanding(
                state,
                ctx,
                vector_store,
                task_id,
                goal,
                requested,
                blocked_reason="index_not_published",
            )
        return await _legacy_code_understanding(state, ctx, vector_store, task_id, goal)
    if pinned is None and version is not None:
        vector_store.plan_version = version
    return await _v2_code_understanding(
        state, ctx, vector_store, task_id, goal, urls
    )
