"""Artifact versions and report versions are separate approval identities."""
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.models.report_regeneration import RegenerationPlanCreate, RegenerationPlanApprove
from mo_api.models.report_v3 import CANONICAL_SECTION_KEYS, RegenerateArtifactRequest
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.report_regeneration_plan import ReportRegenerationPlanService
from mo_api.services.report_v3_regeneration import ResearchReportRegenerationService, ReportV3Error
from mo_api.tests.unit.test_chat_regeneration_plan import _task


def _plan(session):
    _task(session, "approval-task")
    service = ReportRegenerationPlanService(session)
    plan = service.create("approval-task", RegenerationPlanCreate(
        base_version=7, artifact_base_version=2, target_kind="artifact", target_key="method_assessment",
        feedback="Clarify evidence boundaries", feedback_category="accuracy",
        idempotency_key="preview-artifact-01",
    ))
    return service.approve("approval-task", plan.id, RegenerationPlanApprove(
        expected_fingerprint=plan.fingerprint, approved_budget=plan.proposed_budget,
        idempotency_key="approve-artifact-01",
    ))


def test_artifact_preview_describes_actual_artifact_and_full_report_render(engine):
    with Session(engine) as session:
        plan = _plan(session)
        assert plan.owner_artifact_type == ArtifactType.METHOD_ASSESSMENT
        assert plan.artifact_types_to_rebuild == (ArtifactType.METHOD_ASSESSMENT,)
        assert plan.rewrite_sections == tuple(CANONICAL_SECTION_KEYS)
        assert plan.reuse_sections == ()
        assert plan.base_artifact_version == 2


def test_artifact_claim_uses_report_version_not_artifact_version(engine):
    with Session(engine) as session:
        plan = _plan(session)
        request = RegenerateArtifactRequest(
            base_version=2, feedback="Clarify evidence boundaries", feedback_category="accuracy",
            idempotency_key="execute-artifact-01", approved_regeneration_plan_id=plan.id,
            expected_plan_fingerprint=plan.fingerprint,
        )
        ResearchReportRegenerationService(session)._claim_approved_plan(
            "approval-task", SimpleNamespace(version=7, reader_contract_version="reader-support-v2"), request,
            target_kind="artifact", target_key="method_assessment",
        )


def test_approval_replay_cannot_reset_a_claimed_plan(engine):
    with Session(engine) as session:
        plan = _plan(session)
        service = ReportRegenerationPlanService(session)
        service.claim_for_execution("approval-task", plan.id, fingerprint=plan.fingerprint, idempotency_key="execute-artifact-01", base_version=7)
        replay = service.approve("approval-task", plan.id, RegenerationPlanApprove(
            expected_fingerprint=plan.fingerprint, approved_budget=plan.proposed_budget,
            idempotency_key="approve-artifact-01",
        ))
        assert replay.status == "claimed"


@pytest.mark.parametrize("change", ["feedback", "target", "snapshot", "artifact_version", "old_closure"])
def test_artifact_claim_rejects_a_different_approved_object(engine, change):
    from mo_api.storage.tables import ReportRegenerationPlanTable
    with Session(engine) as session:
        plan = _plan(session)
        if change == "old_closure":
            row = session.get(ReportRegenerationPlanTable, plan.id)
            row.plan = {**row.plan, "rewrite_sections": [], "artifact_types_to_rebuild": []}
            session.add(row)
            session.commit()
        request = RegenerateArtifactRequest(
            base_version=3 if change == "artifact_version" else 2, feedback="Different feedback" if change == "feedback" else "Clarify evidence boundaries",
            feedback_category="accuracy", idempotency_key="execute-artifact-01",
            approved_regeneration_plan_id=plan.id, expected_plan_fingerprint=plan.fingerprint,
        )
        with pytest.raises(ReportV3Error):
            ResearchReportRegenerationService(session)._claim_approved_plan(
                "approval-task", SimpleNamespace(version=8 if change == "snapshot" else 7, reader_contract_version="reader-support-v2"), request,
                target_kind="artifact", target_key="evidence_map" if change == "target" else "method_assessment",
            )


@pytest.mark.asyncio
async def test_successful_artifact_request_replays_before_claim_and_new_version_checks(engine, monkeypatch):
    with Session(engine) as session:
        plan = _plan(session)
        service = ResearchReportRegenerationService(session)
        result = object()
        monkeypatch.setattr(service, "_reuse_feedback", lambda *args: object())
        monkeypatch.setattr(service, "_result_for_feedback", lambda *args: result)
        # The plan may be claimed and the current artifact/report versions may have advanced.
        monkeypatch.setattr(service, "_reject_if_closure_exceeds_approval", lambda *args, **kwargs: pytest.fail("replayed request attempted a new claim"))
        actual = await service.regenerate_artifact("approval-task", ArtifactType.METHOD_ASSESSMENT, RegenerateArtifactRequest(
            base_version=2, feedback="Clarify evidence boundaries", feedback_category="accuracy",
            idempotency_key="execute-artifact-01", approved_regeneration_plan_id=plan.id,
            expected_plan_fingerprint=plan.fingerprint,
        ))
        assert actual is result
