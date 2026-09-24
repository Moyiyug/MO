"""Synthetic report-support cases built by the production artifact builders."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from mo_api.models.enums import ClaimLabel, EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.report_support import ReportPreflightResult, ResearchContract, SupportCatalog
from mo_api.models.research_artifact import (
    ArtifactType,
    Contradiction,
    EvidenceSide,
    ResearchArtifact,
)
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.artifact_builders import ArtifactBuildRequest, ArtifactBuilderRegistry
from mo_api.services.report_chapter_support import compile_chapter_support
from mo_api.services.report_context import ReportContext
from mo_api.services.report_research_contract import freeze_research_contract
from mo_api.services.report_support_catalog import SupportCatalogError, build_support_catalog
from mo_api.storage.research_artifact_repository import ArtifactCandidate

_FIXTURE = (
    Path(__file__).resolve().parents[1]
    / "fixtures"
    / "research_quality"
    / "report-support-v2-cases.json"
)
_NOW = datetime(2026, 9, 24, tzinfo=timezone.utc)
_REPO_URL = "https://github.com/example/local-method"


@lru_cache(maxsize=1)
def load_support_cases() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def support_shape_names() -> tuple[str, ...]:
    return tuple(item["name"] for item in load_support_cases()["shapes"])


def support_template_names() -> tuple[str, ...]:
    return tuple(load_support_cases()["templates"])


class SupportCase:
    def __init__(
        self,
        *,
        name: str,
        template: str,
        context: ReportContext,
        artifacts: dict[ArtifactType, ResearchArtifact],
        contract: ResearchContract,
        catalog: SupportCatalog | None,
        catalog_error: str | None,
        alternate_evidence: list[EvidenceItem],
        duplicate_body_error: str | None,
        expected_disposition: str | None,
    ) -> None:
        self.name = name
        self.template = template
        self.context = context
        self.artifacts = artifacts
        self.contract = contract
        self.catalog = catalog
        self.catalog_error = catalog_error
        self.alternate_evidence = alternate_evidence
        self.duplicate_body_error = duplicate_body_error
        self.expected_disposition = expected_disposition

    def preflight(self) -> ReportPreflightResult:
        if self.catalog is None:
            raise SupportCatalogError(
                self.catalog_error or "SUPPORT_PLAN_INVALID",
                "this case has no support catalog",
            )
        return compile_chapter_support(self.contract, self.catalog)

    def chapter(self, result: ReportPreflightResult, section_key: str):
        return next(item for item in result.chapters if item.section_key == section_key)

    def with_unrelated_claim(self) -> SupportCatalog:
        landscape = self.artifacts[ArtifactType.RESEARCH_LANDSCAPE]
        claim = ReportClaim(
            id="landscape-unrelated",
            claim="an unrelated local landscape note",
            label=ClaimLabel.PENDING,
            evidence_ids=[],
        )
        updated = dict(self.artifacts)
        updated[ArtifactType.RESEARCH_LANDSCAPE] = landscape.model_copy(
            update={"claims": [*landscape.claims, claim]}
        )
        return build_support_catalog(
            self.contract, updated, self.context.evidence_items
        )

    def with_method_fact(self) -> SupportCatalog:
        evidence_id = self.context.evidence_items[0].id
        claim = ReportClaim(
            id="method-fact",
            claim="the local method records one documented workflow",
            label=ClaimLabel.FACT,
            evidence_ids=[evidence_id],
        )
        updated = dict(self.artifacts)
        method = self.artifacts[ArtifactType.METHOD_ASSESSMENT]
        updated[ArtifactType.METHOD_ASSESSMENT] = method.model_copy(update={"claims": [claim]})
        return build_support_catalog(self.contract, updated, self.context.evidence_items)

    def with_relevant_counterevidence(self) -> SupportCatalog:
        evidence_id = self.context.evidence_items[0].id
        updated = dict(self.artifacts)
        method = updated[ArtifactType.METHOD_ASSESSMENT]
        updated[ArtifactType.METHOD_ASSESSMENT] = method.model_copy(
            update={
                "claims": [
                    ReportClaim(
                        id="method-fact",
                        claim="the local method records one documented workflow",
                        label=ClaimLabel.FACT,
                        evidence_ids=[evidence_id],
                    )
                ]
            }
        )
        evidence_map = updated[ArtifactType.EVIDENCE_MAP]
        payload = evidence_map.payload.model_copy(
            update={
                "contradictions": [
                    Contradiction(
                        topic="shared-metric-direction",
                        left=EvidenceSide(summary="higher", evidence_ids=[evidence_id]),
                        right=EvidenceSide(summary="lower", evidence_ids=[evidence_id]),
                    )
                ]
            }
        )
        updated[ArtifactType.EVIDENCE_MAP] = evidence_map.model_copy(update={"payload": payload})
        return build_support_catalog(self.contract, updated, self.context.evidence_items)


def make_support_case(name: str, template: str = "method_selection") -> SupportCase:
    document = load_support_cases()
    if template not in document["templates"]:
        raise ValueError(f"unknown report template: {template}")
    shape = next((item for item in document["shapes"] if item["name"] == name), None)
    if shape is None:
        raise ValueError(f"unknown support case: {name}")
    task_id = f"case-{name}"
    evidence = [_evidence_item(item, task_id) for item in shape["evidence"]]
    alternate = [_evidence_item(item, task_id) for item in shape.get("alternate_evidence", [])]
    context = _context(task_id, template, shape, evidence)
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    artifacts = {kind: _materialize(candidate) for kind, candidate in built.items()}
    if "contradiction" in shape:
        artifacts[ArtifactType.EVIDENCE_MAP] = _with_contradiction(
            artifacts[ArtifactType.EVIDENCE_MAP],
            shape["contradiction"],
            [item.id for item in evidence],
        )
    contract = freeze_research_contract(context)
    catalog: SupportCatalog | None
    catalog_error: str | None
    try:
        catalog = build_support_catalog(contract, artifacts, evidence)
        catalog_error = None
    except SupportCatalogError as exc:
        catalog = None
        catalog_error = exc.code
    return SupportCase(
        name=name,
        template=template,
        context=context,
        artifacts=artifacts,
        contract=contract,
        catalog=catalog,
        catalog_error=catalog_error,
        alternate_evidence=alternate,
        duplicate_body_error=shape.get("duplicate_body_error"),
        expected_disposition=shape.get("expected_disposition"),
    )


def _evidence_item(spec: dict, task_id: str) -> EvidenceItem:
    owner = task_id if spec["task_scope"] == "same" else "other-task"
    return EvidenceItem(
        id=spec["id"],
        task_id=owner,
        source_type=SourceType.REPO_FILE,
        source_uri=_REPO_URL,
        quote_or_summary=spec["quote"],
        strength=EvidenceStrength.STRONG,
        created_at=_NOW,
    )


def _context(
    task_id: str,
    template: str,
    shape: dict,
    evidence: list[EvidenceItem],
) -> ReportContext:
    language = OutputLanguage(shape["language"])
    task = TaskResponse(
        task_id=task_id,
        goal=shape["goal"],
        status=TaskStatus.PLAN_APPROVED,
        repo_urls=[_REPO_URL],
        paper_urls=[],
        output_language=language,
        template=template,
        permissions=TaskPermissions(),
        created_at=_NOW,
        updated_at=_NOW,
    )
    plan = Plan(
        id=f"plan-{task_id}",
        task_id=task_id,
        task_summary=shape["goal"],
        confirmed_context=[_REPO_URL],
        created_at=_NOW,
    )
    card = RepoCard(
        id=f"repo-{task_id}",
        task_id=task_id,
        repo_url=_REPO_URL,
        repo_name="local-method",
        summary="A synthetic local method card",
        project_type="library",
        evidence_ids=[item.id for item in evidence if item.task_id == task_id],
    )
    return ReportContext(
        task=task,
        plan=plan,
        plan_version=1,
        plan_approved=True,
        repo_cards=[card],
        evidence_items=evidence,
    )


def _materialize(candidate: ArtifactCandidate) -> ResearchArtifact:
    return candidate.to_artifact(version=1, supersedes_id=None).model_copy(
        update={"id": f"{candidate.task_id}-{candidate.artifact_type.value}"}
    )


def _with_contradiction(artifact: ResearchArtifact, spec: dict, evidence_ids: list[str]):
    left_id, right_id = evidence_ids
    payload = artifact.payload.model_copy(
        update={
            "contradictions": [
                Contradiction(
                    topic=spec["topic"],
                    left=EvidenceSide(summary=spec["left"], evidence_ids=[left_id]),
                    right=EvidenceSide(summary=spec["right"], evidence_ids=[right_id]),
                )
            ]
        }
    )
    return artifact.model_copy(update={"payload": payload})
