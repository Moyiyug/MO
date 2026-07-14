from __future__ import annotations

from datetime import datetime, timezone

import pytest

from mo_api.models.enums import EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.research_artifact import ArtifactType, AuthoringSource
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.artifact_builders import (
    BUILD_ORDER,
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
)
from mo_api.services.report_context import ReportContext, source_fingerprint


NOW = datetime.now(timezone.utc)


@pytest.fixture
def report_context() -> ReportContext:
    return ReportContext(
        task=TaskResponse(
            task_id="t1", goal="Compare reproducible methods",
            status=TaskStatus.REPORT_DRAFT,
            repo_urls=["https://github.com/owner/repo-a"], paper_urls=[],
            output_language=OutputLanguage.EN, template="method_selection",
            permissions=TaskPermissions(), created_at=NOW, updated_at=NOW,
        ),
        plan=Plan(id="p1", task_id="t1", task_summary="Compare methods", unknowns=["runtime cost"]),
        plan_version=2,
        plan_approved=True,
        repo_cards=[RepoCard(
            id="repo-card-1", task_id="t1", repo_url="https://github.com/owner/repo-a",
            repo_name="owner/repo-a", summary="A reproducible method",
            project_type="library", evidence_ids=["e1"], risks=["limited benchmarks"],
        )],
        evidence_items=[EvidenceItem(
            id="e1", task_id="t1", source_type=SourceType.REPO_FILE,
            source_uri="https://github.com/owner/repo-a", locator="README.md",
            quote_or_summary="Documented setup and tests", strength=EvidenceStrength.STRONG,
            created_at=NOW,
        )],
    )


def test_source_fingerprint_is_stable_and_content_sensitive(report_context):
    assert source_fingerprint({"b": 2, "a": 1}) == source_fingerprint({"a": 1, "b": 2})
    first = report_context.source_fingerprint()
    changed = report_context.model_copy(deep=True)
    changed.evidence_items[0].quote_or_summary = "Changed evidence content"
    assert changed.source_fingerprint() != first


def test_context_fingerprint_ignores_non_input_task_status(report_context):
    changed = report_context.model_copy(deep=True)
    changed.task.status = TaskStatus.DONE
    assert changed.source_fingerprint() == report_context.source_fingerprint()


@pytest.mark.parametrize("artifact_type", list(ArtifactType))
def test_registry_builds_all_artifact_types(artifact_type, report_context):
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert tuple(built) == BUILD_ORDER
    assert built[artifact_type].artifact_type is artifact_type
    assert built[artifact_type].provenance.source_fingerprint.startswith("sha256:")


def test_experiment_plan_has_falsification_criteria(report_context):
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    plan = built[ArtifactType.EXPERIMENT_PLAN].payload
    assert plan.falsification_criteria
    assert all(h.falsification_criteria for h in plan.hypotheses)


def test_evidence_map_links_only_real_artifact_claims(report_context):
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )

    claim_ids = {
        claim.id
        for candidate in built.values()
        for claim in candidate.claims
    }
    linked_claim_ids = {
        link.claim_id
        for link in built[ArtifactType.EVIDENCE_MAP].payload.claim_evidence_links
    }

    assert claim_ids
    assert linked_claim_ids == claim_ids


def test_candidates_record_generation_time_not_task_creation_time(report_context):
    started_at = datetime.now(timezone.utc)
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert all(item.created_at >= started_at for item in built.values())


@pytest.mark.asyncio
async def test_successful_enhancer_is_revalidated_and_marked(report_context):
    class Enhancer:
        async def enhance(self, candidate, *, output_language):
            assert output_language == "en"
            return candidate.model_copy(
                update={
                    "provenance": candidate.provenance.model_copy(
                        update={"model_profile_id": "configured-profile"}
                    )
                }
            )

    built = await ArtifactBuilderRegistry.deterministic(enhancer=Enhancer()).build_all_enhanced(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert all(item.provenance.authoring_source is AuthoringSource.MODEL_ENHANCED for item in built.values())
    assert all(item.provenance.model_profile_id == "configured-profile" for item in built.values())


@pytest.mark.asyncio
async def test_enhancer_failure_preserves_deterministic_candidate_and_sanitizes_warning(report_context):
    class Enhancer:
        async def enhance(self, candidate, *, output_language):
            raise RuntimeError("failed at C:\\Users\\Admin\\secret.py api_key=top-secret")

    built = await ArtifactBuilderRegistry.deterministic(enhancer=Enhancer()).build_all_enhanced(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    for item in built.values():
        assert item.provenance.authoring_source is AuthoringSource.DETERMINISTIC_BUILDER
        warning = " ".join(item.provenance.warnings).lower()
        assert "top-secret" not in warning
        assert "users\\admin" not in warning
        assert "enhancement failed" in warning


@pytest.mark.asyncio
async def test_enhancer_cannot_change_artifact_identity(report_context):
    class Enhancer:
        async def enhance(self, candidate, *, output_language):
            return candidate.model_copy(update={"artifact_type": ArtifactType.DECISION_MEMO})

    built = await ArtifactBuilderRegistry.deterministic(enhancer=Enhancer()).build_all_enhanced(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert tuple(built) == BUILD_ORDER
    assert all(kind is candidate.artifact_type for kind, candidate in built.items())
    assert any(candidate.provenance.warnings for candidate in built.values())
