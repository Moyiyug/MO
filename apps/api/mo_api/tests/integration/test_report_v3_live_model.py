from __future__ import annotations

import os

import pytest
from sqlmodel import Session

from mo_api.adapters.model_gateway.gateway import (
    ModelCallError,
    get_model_gateway,
)
from mo_api.adapters.model_gateway.profiles import ModelConfigError
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.artifact_builders import (
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
    ModelGatewayArtifactEnhancer,
)
from mo_api.services.report_context import ReportContextService
from mo_api.services.report_v3_orchestration import ResearchReportOrchestrationService
from mo_api.storage.report_v3_repository import (
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.research_artifact_repository import ResearchArtifactRepository

from .test_research_artifacts_api import _seed_inputs


pytestmark = [
    pytest.mark.live_model,
    pytest.mark.skipif(
        os.getenv("MO_RUN_LIVE_MODEL_TESTS") != "1",
        reason="set MO_RUN_LIVE_MODEL_TESTS=1 for approved live tests",
    ),
]


def _fail_actionably(exc: Exception) -> None:
    pytest.fail(f"live ModelGateway configuration/call failed: {exc}")


@pytest.mark.asyncio
async def test_live_structured_artifact_enhancement(engine):
    task_id = "live-artifact"
    with Session(engine) as session:
        _seed_inputs(session, task_id)
        context = ReportContextService(session).build(task_id)
        candidate = ArtifactBuilderRegistry.deterministic().build_one(
            ArtifactType.RESEARCH_BRIEF,
            ArtifactBuildRequest(context=context, generation_reason="live_test"),
        )
        try:
            enhanced = await ModelGatewayArtifactEnhancer(
                get_model_gateway(), max_tokens=1600
            ).enhance(candidate, output_language="en")
        except (ModelConfigError, ModelCallError) as exc:
            _fail_actionably(exc)
    assert enhanced.artifact_type is ArtifactType.RESEARCH_BRIEF
    assert enhanced.provenance.model_profile_id
    assert set(enhanced.evidence_ids) == set(candidate.evidence_ids)
    assert enhanced.payload.model_dump(mode="json")


@pytest.mark.asyncio
async def test_live_full_v3_report_persists_typed_output(engine):
    task_id = "live-full-report"
    gateway_enhancer = ModelGatewayArtifactEnhancer(
        get_model_gateway(), max_tokens=1600
    )

    class OneCallEnhancer:
        called = False

        async def enhance(self, candidate, *, output_language):
            if not self.called:
                self.called = True
                return await gateway_enhancer.enhance(
                    candidate, output_language=output_language
                )
            return candidate

    with Session(engine) as session:
        _seed_inputs(session, task_id)
        registry = ArtifactBuilderRegistry.deterministic(enhancer=OneCallEnhancer())
        try:
            snapshot = await ResearchReportOrchestrationService(
                session, builder_registry=registry
            ).generate_for_workflow(task_id)
        except (ModelConfigError, ModelCallError) as exc:
            _fail_actionably(exc)
    with Session(engine) as session:
        stored = ReportSnapshotRepository(session).get_by_id(snapshot.id)
        artifacts = ResearchArtifactRepository(session).list_latest_set(task_id)
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
    assert stored is not None
    assert set(artifacts) == set(ArtifactType)
    assert any(item.provenance.model_profile_id for item in artifacts.values())
    known_evidence = {f"{task_id}-e1", f"{task_id}-run"}
    assert all(set(item.evidence_ids) <= known_evidence for item in artifacts.values())
    assert evaluation is not None
    assert evaluation.evaluator_version == "deterministic-v1"
