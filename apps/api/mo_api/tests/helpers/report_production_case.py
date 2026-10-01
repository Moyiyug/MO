"""Minimal production-builder case for the empty method-comparison packet.

The catalog is not hand-built. Artifacts come from the deterministic registry
and ResearchArtifactRepository.create_next. make_support_case stays on one
fictional repository and never appends through that repository.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

# Set before the gateway import path, which can import LiteLLM.
os.environ["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"

from sqlmodel import Session

from mo_api.models.comparison import ComparisonMatrix, DimensionScore
from mo_api.models.enums import OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.research_artifact import ArtifactType, ResearchArtifact
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.report_context import ReportContext
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository

FIXTURE_ROOT = (
    Path(__file__).resolve().parents[1] / "fixtures" / "reader_report_live_regressions"
)
PACKET_FIXTURE = "method_comparison_empty_packet.json"
RETRY_FIXTURE = "mixed_retry_sequence.json"
_NOW = datetime(2026, 9, 28, tzinfo=timezone.utc)
_REQUIRED_SOURCES = {SourceType.REPO_FILE, SourceType.MODEL_INFERENCE, SourceType.WEB}


class RecordedSend(NamedTuple):
    recipe_id: str
    input_digest: str


def input_digest(messages: object) -> str:
    raw = json.dumps(
        messages,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class RecordingGateway:
    """Stand-in provider. Records recipe id, input digest, and send count."""

    def __init__(self) -> None:
        self.sends: list[RecordedSend] = []

    @property
    def send_count(self) -> int:
        return len(self.sends)

    async def complete_recipe(
        self,
        recipe_id: str,
        messages: list,
        *,
        max_tokens: int | None = None,
        retry_ambiguous: bool = True,
    ) -> str:
        del max_tokens, retry_ambiguous
        self.sends.append(RecordedSend(str(recipe_id), input_digest(messages)))
        return ""


class ProductionCase:
    def __init__(
        self,
        *,
        context: ReportContext,
        artifacts: dict[ArtifactType, ResearchArtifact],
        engine: object,
        task_id: str,
        gateway: RecordingGateway,
    ) -> None:
        self.context = context
        self.artifacts = artifacts
        self.engine = engine
        self.task_id = task_id
        self.gateway = gateway


def persist_production_context(session, case: ProductionCase) -> None:
    """Store the in-memory case so ReportContextService rebuilds the same fingerprint."""
    from mo_api.storage.repositories import (
        ComparisonRepository,
        EvidenceRepository,
        PlanRepository,
        RepoCardRepository,
    )
    from mo_api.storage.tables import TaskTable

    context = case.context
    task = context.task
    session.add(
        TaskTable(
            id=task.task_id,
            goal=task.goal,
            repo_urls=list(task.repo_urls),
            paper_urls=list(task.paper_urls),
            output_language=task.output_language.value,
            template=task.template,
            permissions=task.permissions.model_dump(mode="json"),
            status=task.status.value,
            created_at=task.created_at,
        )
    )
    session.commit()
    PlanRepository(session).create(
        plan=context.plan,
        version=int(context.plan_version or 1),
        thread_id=f"{task.task_id}:v1",
        approved=True,
    )
    for card in context.repo_cards:
        RepoCardRepository(session).create(card)
    for item in context.evidence_items:
        EvidenceRepository(session).create(item)
    if context.comparison is not None:
        ComparisonRepository(session).upsert_by_task(context.comparison)


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURE_ROOT / name).read_text(encoding="utf-8"))


def build_production_case(engine: object, *, score_evidence: bool = True) -> ProductionCase:
    _refuse_runtime_database(engine)
    spec = load_fixture(PACKET_FIXTURE)
    context = _context_from_spec(spec)
    if not score_evidence:
        if context.comparison is None:
            raise ValueError("unsupported case starts from the comparison fixture")
        context = context.model_copy(deep=True)
        context.comparison.scores = [
            score.model_copy(update={"evidence_ids": []})
            for score in context.comparison.scores
        ]
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    with Session(engine) as session:
        repository = ResearchArtifactRepository(session)
        for candidate in built.values():
            repository.create_next(candidate)
        session.commit()
        artifacts = repository.list_latest_set(context.task.task_id)
    return ProductionCase(
        context=context,
        artifacts=artifacts,
        engine=engine,
        task_id=context.task.task_id,
        gateway=RecordingGateway(),
    )


def build_unsupported_production_case(engine: object) -> ProductionCase:
    """Same approved repos, but scores have no evidence the builder can validate."""
    return build_production_case(engine, score_evidence=False)


def _refuse_runtime_database(engine: object) -> None:
    normalized = str(getattr(engine, "url", "")).replace("\\", "/")
    if normalized.endswith("runtime/mo.db"):
        raise RuntimeError("production case refuses the worktree runtime database")


def _context_from_spec(spec: dict) -> ReportContext:
    minimal = spec["minimal_input"]
    if spec["scenarios"]["expected_fix"].get("marker_only") is not True:
        raise ValueError("expected_fix must stay a marker and not a built catalog")
    task_id = minimal["task_id"]
    if task_id == spec["source_ref"]["task_id"]:
        raise ValueError("minimal task id must stay desensitized")
    repos = minimal["repos"]
    if len(repos) != 3:
        raise ValueError("faithful case needs three repositories")
    evidence = [_evidence_item(item, task_id, repos) for item in minimal["evidence"]]
    source_types = {item.source_type for item in evidence}
    if source_types != _REQUIRED_SOURCES or SourceType.RUN_LOG in source_types:
        raise ValueError("faithful evidence needs repo_file, model_inference, and web only")
    if not minimal["unknowns"]:
        raise ValueError("faithful case needs an unresolved question")
    urls = [item["url"] for item in repos]
    by_repo = {item["repo"]: item["id"] for item in minimal["evidence"]}
    cards = [
        RepoCard(
            id=f"card-{item['name']}",
            task_id=task_id,
            repo_url=item["url"],
            repo_name=item["name"],
            summary=item["summary"],
            project_type="library",
            evidence_ids=[by_repo[item["name"]]],
        )
        for item in repos
    ]
    comparison_spec = minimal["comparison"]
    comparison = ComparisonMatrix(
        id=f"comparison-{task_id}",
        task_id=task_id,
        repo_urls=urls,
        scores=[
            DimensionScore(
                dimension=comparison_spec["dimension"],
                repo_url=item["url"],
                score=comparison_spec["score"],
                rationale=comparison_spec["assessment"],
                evidence_ids=[by_repo[item["name"]]],
            )
            for item in repos
        ],
        generated_at=_NOW,
    )
    task = TaskResponse(
        task_id=task_id,
        goal=minimal["goal"],
        status=TaskStatus(minimal["task_status"]),
        repo_urls=urls,
        paper_urls=[],
        output_language=OutputLanguage(minimal["output_language"]),
        template=minimal["template"],
        permissions=TaskPermissions(),
        created_at=_NOW,
        updated_at=_NOW,
    )
    plan = Plan(
        id=minimal["plan_id"],
        task_id=task_id,
        task_summary=minimal["goal"],
        confirmed_context=list(urls),
        unknowns=list(minimal["unknowns"]),
        created_at=_NOW,
    )
    if not minimal["plan_approved"] or int(minimal["plan_version"]) < 1:
        raise ValueError("an approved plan version is required")
    return ReportContext(
        task=task,
        plan=plan,
        plan_version=int(minimal["plan_version"]),
        plan_approved=True,
        repo_cards=cards,
        evidence_items=evidence,
        comparison=comparison,
    )


def _evidence_item(spec: dict, task_id: str, repos: list[dict]) -> EvidenceItem:
    source_type = SourceType(spec["source_type"])
    if source_type is SourceType.RUN_LOG:
        raise ValueError("run_log evidence is not part of the faithful minimal input")
    repo = next(item for item in repos if item["name"] == spec["repo"])
    return EvidenceItem(
        id=spec["id"],
        task_id=task_id,
        source_type=source_type,
        source_uri=repo["url"],
        quote_or_summary=spec["summary"],
        created_at=_NOW,
    )
