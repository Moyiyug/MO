"""Run the mechanism explainer for one task. Failures stay inside the repo result."""

from __future__ import annotations

import hashlib
import logging
from contextlib import contextmanager
from dataclasses import dataclass, field

from sqlmodel import Session

from ...models.enums import NodeStatus
from ...models.mechanism import (
    CodeLocation,
    Coverage,
    MechanismPath,
    RepoMechanism,
    TokenUsage,
    UncoveredItem,
)
from ...workflows.execute_context import publish_node_event
from .bridge import detect_binding
from .entries import PHASE_TITLES, choose_phases, pick_entry, vector_candidates
from .evidence import doc_evidence, record_evidence
from .llm import explain_path, summarize
from .repo_map import build_repo_map
from .source import RepoSource, language_of, load_source
from .symbols import build_symbol_index, is_trace_candidate
from .trace import (
    TraceBudget,
    TraceCaps,
    TracePlan,
    build_edges,
    indirect_candidates,
    merge_small_steps,
    trace_path,
)
from .validate import assemble_path, prune_low_value_steps, template_share, validate_summary

logger = logging.getLogger(__name__)

_PROMPT_VERSION = "explain_path.v1|summarize.v1"
_NODE_ID = "code_understanding"


@dataclass
class CallBudget:
    max_calls: int
    used: int = 0
    usage: TokenUsage = field(default_factory=TokenUsage)

    def take(self) -> bool:
        if self.used >= self.max_calls:
            return False
        self.used += 1
        return True

    def add(self, usage: TokenUsage) -> None:
        self.usage = TokenUsage(
            prompt=self.usage.prompt + usage.prompt,
            completion=self.usage.completion + usage.completion,
        )


def _is_network(exc: BaseException) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return True
    name = type(exc).__name__.lower()
    return any(token in name for token in ("timeout", "connect", "network", "http"))


def _repo_name(url: str) -> str:
    tail = url.rstrip("/").rsplit("/", 1)[-1]
    if tail.endswith(".git"):
        tail = tail[:-4]
    return tail or url


def _index_paths(src: RepoSource) -> list[str]:
    selected: list[str] = []
    for path in src.files:
        normalized = path.replace("\\", "/")
        if is_trace_candidate(normalized) or normalized.endswith((".swig", ".i")):
            selected.append(path)
    return selected


def _boost_paths(src: RepoSource) -> list[str]:
    readme = "\n".join(
        text
        for path, text in src.files.items()
        if path.replace("\\", "/").rsplit("/", 1)[-1].lower().startswith("readme")
    )
    if not readme:
        return []
    found: list[str] = []
    for path in src.files:
        base = path.replace("\\", "/").rsplit("/", 1)[-1]
        if len(base) >= 4 and base in readme:
            found.append(path)
    return found


def _readme_text(src: RepoSource) -> str:
    parts = [
        text
        for path, text in src.files.items()
        if path.replace("\\", "/").rsplit("/", 1)[-1].lower().startswith("readme")
    ]
    return "\n".join(parts)


def _placeholder(src: RepoSource) -> CodeLocation:
    path = next((item for item in src.files if item), "README.md")
    return CodeLocation(path=path, start_line=1, end_line=1, language=language_of(path))


def _fingerprint(src: RepoSource, topic: str, settings) -> str:
    caps = "|".join(
        str(getattr(settings, name))
        for name in (
            "mechanism_max_files",
            "mechanism_max_functions",
            "mechanism_max_steps_per_path",
            "mechanism_trace_depth",
            "mechanism_snippet_chars",
            "mechanism_signature_map_tokens",
            "mechanism_max_paths",
            "mechanism_max_calls",
        )
    )
    raw = f"{src.snapshot_ref}|{topic}|{caps}|{_PROMPT_VERSION}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _overrides(settings, url: str, repo_name: str) -> dict[str, str]:
    raw = getattr(settings, "mechanism_entry_overrides", None) or {}
    chosen = raw.get(url) or raw.get(repo_name) or {}
    return dict(chosen)


def _cached(repository, task_id: str, plan_version: int | None, source_uri: str, fingerprint: str):
    row = repository._find(task_id, plan_version, source_uri, fingerprint)
    if row is None:
        return None
    if isinstance(row, RepoMechanism):
        return row
    payload = getattr(row, "payload", None)
    if not payload:
        return None
    return RepoMechanism.model_validate_json(payload)


def _blank(url: str, *, status: str, reason: str) -> RepoMechanism:
    return RepoMechanism(
        source_uri=url,
        repo_name=_repo_name(url),
        status=status,  # type: ignore[arg-type]
        skip_reason=reason,
    )


@contextmanager
def _repository_session():
    from ...storage.db import get_engine

    with Session(get_engine()) as session:
        yield session


async def explain_repo(
    *,
    task_id: str,
    plan_version: int | None,
    url: str,
    topic: str,
    gateway,
    store,
    evidence_service,
    settings,
) -> RepoMechanism:
    """Explain one repository. A failure becomes status=failed and does not raise."""
    try:
        return await _explain_repo(
            task_id=task_id,
            plan_version=plan_version,
            url=url,
            topic=topic,
            gateway=gateway,
            store=store,
            evidence_service=evidence_service,
            settings=settings,
        )
    except Exception as exc:
        logger.exception("MECHANISM_FAILED task=%s repo=%s", task_id, url)
        return _blank(url, status="failed", reason=type(exc).__name__)


async def _explain_repo(
    *,
    task_id: str,
    plan_version: int | None,
    url: str,
    topic: str,
    gateway,
    store,
    evidence_service,
    settings,
) -> RepoMechanism:
    src = load_source(task_id, plan_version, url)
    if src is None:
        return _blank(url, status="skipped", reason="snapshot_missing")
    repo_name = _repo_name(url)
    index = build_symbol_index(src, paths=_index_paths(src))
    mapped = build_repo_map(
        index,
        boost_paths=_boost_paths(src),
        budget_tokens=settings.mechanism_signature_map_tokens,
    )
    phases = choose_phases(topic, _readme_text(src), settings.mechanism_max_paths)
    kind = detect_binding(src)
    caps = TraceCaps(
        max_files=settings.mechanism_max_files,
        max_functions=settings.mechanism_max_functions,
        max_depth=settings.mechanism_trace_depth,
        max_steps=settings.mechanism_max_steps_per_path,
        snippet_chars=settings.mechanism_snippet_chars,
    )
    budget = TraceBudget(caps)
    calls = CallBudget(settings.mechanism_max_calls)
    overrides = _overrides(settings, url, repo_name)
    plans: list[TracePlan] = []
    missing: list[MechanismPath] = []
    for phase in phases:
        hits = await vector_candidates(store, src.source_uri, src, index, phase)
        entry = pick_entry(
            phase, src, index, mapped, overrides=overrides, vector_hits=hits, topic=topic
        )
        if entry is None:
            missing.append(
                MechanismPath(
                    path_id=phase,
                    phase=phase,
                    title=PHASE_TITLES.get(phase, phase),
                    entry=_placeholder(src),
                    uncovered=[UncoveredItem(what=phase, reason="binding_unresolved")],
                )
            )
            continue
        budget.start_path(max(2, settings.mechanism_max_functions // max(1, len(phases))))
        plan = trace_path(
            entry,
            src,
            index,
            mapped,
            kind,
            caps,
            repo_slug=repo_name,
            budget=budget,
        )
        for step in plan.steps:
            if step.status != "unconfirmed" or step.candidates:
                continue
            tail = step.qualname.replace("::", ".").split(".")[-1]
            cls = step.qualname.rsplit("::", 1)[0] if "::" in step.qualname else None
            found = await indirect_candidates(store, src, index, tail, cls)
            step.candidates = [item.qualname for item in found]
        plan.steps = merge_small_steps(
            plan.steps,
            settings.mechanism_max_steps_per_path,
            snippet_chars=settings.mechanism_snippet_chars,
        )
        plan.edges = build_edges(plan.steps)
        plans.append(plan)

    capped = False
    first: dict[str, object] = {}
    for plan in plans:
        if not plan.steps:
            first[plan.phase] = None
            continue
        if not calls.take():
            first[plan.phase] = None
            capped = True
            continue
        try:
            result = await explain_path(
                gateway,
                plan,
                topic=topic,
                repo_name=repo_name,
                map_excerpt=mapped.text,
            )
        except Exception as exc:
            if not _is_network(exc):
                raise
            logger.warning("MECHANISM_LLM_NETWORK repo=%s err=%s", repo_name, type(exc).__name__)
            result = None
        else:
            calls.add(result.usage)
        first[plan.phase] = result

    failed: dict[str, list[str]] = {}
    drafted: list[tuple[TracePlan, object, dict[str, list[str]]]] = []
    for plan in plans:
        path, problems = assemble_path(
            plan,
            first.get(plan.phase),  # type: ignore[arg-type]
            None,
            index,
            title=PHASE_TITLES.get(plan.phase, plan.phase),
        )
        failed.update(problems)
        drafted.append((plan, path, problems))

    repair = None
    if failed:
        logger.info("MECHANISM_STEP_REJECT repo=%s round=1 problems=%s", repo_name, failed)
        if calls.take():
            combined = TracePlan(
                repo_slug=repo_name,
                phase=plans[0].phase,
                entry=plans[0].entry,
                steps=[step for plan in plans for step in plan.steps],
                edges=[],
                uncovered=[],
                files_read=set(),
                functions_traced=0,
            )
            try:
                repair = await explain_path(
                    gateway,
                    combined,
                    topic=topic,
                    repo_name=repo_name,
                    map_excerpt=mapped.text,
                    failed=failed,
                )
            except Exception as exc:
                if not _is_network(exc):
                    raise
                logger.warning("MECHANISM_LLM_NETWORK repo=%s err=%s", repo_name, type(exc).__name__)
                repair = None
            else:
                calls.add(repair.usage)
        else:
            capped = True

    paths: list[MechanismPath] = list(missing)
    param_names: list[str] = []
    for plan in plans:
        for step in plan.steps:
            for name in step.params_candidates:
                if name not in param_names:
                    param_names.append(name)
    for plan, _path, _problems in drafted:
        path, _again = assemble_path(
            plan,
            first.get(plan.phase),  # type: ignore[arg-type]
            repair,
            index,
            title=PHASE_TITLES.get(plan.phase, plan.phase),
        )
        if _again and repair is not None:
            logger.info("MECHANISM_STEP_REJECT repo=%s round=2 problems=%s", repo_name, _again)
        paths.append(path)

    confirmed = [step for path in paths for step in path.steps if step.status == "confirmed"]
    summary: dict = {}
    if confirmed:
        if calls.take():
            try:
                summary = await summarize(gateway, repo_name, confirmed, param_names, topic)
            except Exception as exc:
                if not _is_network(exc):
                    raise
                summary = {}
        else:
            capped = True
    cards, highlights, misconceptions, one_line = validate_summary(
        summary, [step for path in paths for step in path.steps], set(param_names)
    )
    # Steps that only say "X is called" fold into a neighbouring explained step;
    # summary items pointing at a folded step are retargeted to where it went.
    folded: dict[str, str] = {}
    for position, path in enumerate(paths):
        before = {step.step_id: step for step in path.steps}
        kept, edges = prune_low_value_steps(list(path.steps), list(path.edges))
        kept_ids = [step.step_id for step in kept]
        for step_id, step in before.items():
            if step_id not in kept_ids:
                target = next((k.step_id for k in kept if any(loc in k.locations for loc in step.locations)), None)
                if target:
                    folded[step_id] = target
        paths[position] = path.model_copy(update={"steps": kept, "edges": edges})
    if folded:
        for item in [*highlights, *misconceptions]:
            item.step_ids = list(dict.fromkeys(folded.get(i, i) for i in item.step_ids))
    languages = sorted({language_of(path) for path in _index_paths(src)})
    repo = RepoMechanism(
        source_uri=url,
        repo_name=repo_name,
        snapshot_ref=src.snapshot_ref,
        languages=languages,
        binding_kind=kind,
        one_line=one_line,
        signature_map=mapped.text,
        paths=paths,
        params=cards,
        highlights=highlights,
        misconceptions=misconceptions,
        coverage=Coverage(
            files_read=len(budget.files_read),
            functions_traced=budget.functions_traced,
            llm_calls=calls.used,
            cost_tokens=calls.usage,
            capped=capped,
        ),
        status="ok",
        size_note=(
            f"仓库过大，仅分析核心代码（已略过 {src.trimmed_files} 个文档、测试或第三方文件）"
            if src.trimmed_files
            else None
        ),
    )
    repo = record_evidence(evidence_service, task_id, repo, src)
    await doc_evidence(store, evidence_service, task_id, repo, src)
    steps = [step for path in repo.paths for step in path.steps]
    all_template = bool(steps) and all(step.status == "template" for step in steps)
    if missing or not steps or all_template:
        repo.status = "partial"
    return repo


async def run_mechanism_explainer(
    *,
    task_id: str,
    plan_version: int | None,
    urls: list[str],
    topic: str,
    ctx,
    store,
    ingest_failures: dict[str, str] | None = None,
) -> list[RepoMechanism]:
    """Explain the first repositories when the switch is on. The switch skips snapshots."""
    from ...config import get_settings

    settings = get_settings()
    if not settings.mechanism_explainer:
        return []
    results: list[RepoMechanism] = []
    with _repository_session() as session:
        from ...storage.mechanism_repository import MechanismRepository

        repository = MechanismRepository(session)
        failures = ingest_failures or {}
        for url in list(urls)[: settings.mechanism_max_repos]:
            if url in failures:
                code = str(failures[url])[:60]
                repo = _blank(url, status="failed", reason=f"ingest:{code}")
                repository.save(task_id, plan_version, repo, f"ingest-failed:{code}")
                repository.session.commit()
                logger.warning("MECHANISM_INGEST_FAILED task=%s repo=%s code=%s", task_id, url, code)
                try:
                    await publish_node_event(
                        ctx,
                        _NODE_ID,
                        NodeStatus.RUNNING,
                        logs=[f"mechanism: {repo.repo_name} not ingested ({code})"],
                    )
                except Exception:
                    logger.exception("MECHANISM_PROGRESS_FAILED task=%s", task_id)
                results.append(repo)
                continue
            repo = await _run_one(
                repository,
                task_id=task_id,
                plan_version=plan_version,
                url=url,
                topic=topic,
                ctx=ctx,
                store=store,
                settings=settings,
            )
            results.append(repo)
    return results


async def _run_one(repository, *, task_id, plan_version, url, topic, ctx, store, settings) -> RepoMechanism:
    try:
        src = load_source(task_id, plan_version, url)
        if src is None:
            repo = _blank(url, status="skipped", reason="snapshot_missing")
        else:
            fingerprint = _fingerprint(src, topic, settings)
            cached = _cached(repository, task_id, plan_version, url, fingerprint)
            if cached is not None:
                repo = cached
            else:
                repo = await explain_repo(
                    task_id=task_id,
                    plan_version=plan_version,
                    url=url,
                    topic=topic,
                    gateway=ctx.model_gateway,
                    store=store,
                    evidence_service=ctx.evidence_service,
                    settings=settings,
                )
                repository.save(task_id, plan_version, repo, fingerprint)
                # Release the SQLite write lock before the progress event and the
                # next repo's evidence writes, which use other sessions.
                repository.session.commit()
    except Exception as exc:
        logger.exception("MECHANISM_FAILED task=%s repo=%s", task_id, url)
        repo = _blank(url, status="failed", reason=type(exc).__name__)
    tokens = repo.coverage.cost_tokens.prompt + repo.coverage.cost_tokens.completion
    logger.info(
        "MECHANISM_DONE task=%s repo=%s status=%s calls=%s tokens=%s template_share=%s",
        task_id,
        repo.repo_name,
        repo.status,
        repo.coverage.llm_calls,
        tokens,
        template_share(repo.paths),
    )
    try:
        await publish_node_event(
            ctx,
            _NODE_ID,
            NodeStatus.RUNNING,
            logs=[f"mechanism: {repo.repo_name} {repo.status}"],
        )
    except Exception:
        logger.exception("MECHANISM_PROGRESS_FAILED task=%s", task_id)
    return repo
