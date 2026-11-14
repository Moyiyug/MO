"""Section approval binds exact input; completed requests remain read-only replays."""
from types import SimpleNamespace

import pytest
from sqlmodel import Session

from mo_api.models.report_regeneration import RegenerationPlanApprove, RegenerationPlanCreate
from mo_api.models.report_v3 import RegenerateSectionRequest
from mo_api.services.report_regeneration_plan import ReportRegenerationPlanService
from mo_api.services.report_v3_regeneration import ResearchReportRegenerationService, ReportV3Error
from mo_api.storage.tables import ReportRegenerationPlanTable
from mo_api.tests.unit.test_chat_regeneration_plan import _task


def _plan(session):
    _task(session, "section-approval")
    service = ReportRegenerationPlanService(session)
    plan = service.create("section-approval", RegenerationPlanCreate(
        base_version=7, target_kind="section", target_key="conclusion",
        feedback="Clarify evidence boundaries", feedback_category="accuracy",
        idempotency_key="section-preview-01",
    ))
    return service.approve("section-approval", plan.id, RegenerationPlanApprove(
        expected_fingerprint=plan.fingerprint, approved_budget=plan.proposed_budget,
        idempotency_key="section-approve-01",
    ))


def _request(plan, **changes):
    return RegenerateSectionRequest(**{
        "base_version": 7, "feedback": "Clarify evidence boundaries", "feedback_category": "accuracy",
        "idempotency_key": "section-execute-01", "approved_regeneration_plan_id": plan.id,
        "expected_plan_fingerprint": plan.fingerprint, **changes,
    })


def test_exact_section_claim_succeeds(engine):
    with Session(engine) as session:
        plan = _plan(session)
        ResearchReportRegenerationService(session)._claim_approved_plan(
            "section-approval", SimpleNamespace(version=7, reader_contract_version="reader-support-v2"),
            _request(plan), target_kind="section", target_key="conclusion",
        )
        assert session.get(ReportRegenerationPlanTable, plan.id).status == "claimed"


def test_pre_artifact_binding_section_preview_replays_and_claims_exactly(engine):
    from mo_api.services.report_context import source_fingerprint
    with Session(engine) as session:
        plan = _plan(session)
        preview = RegenerationPlanCreate(
            base_version=7, target_kind="section", target_key="conclusion",
            feedback="Clarify evidence boundaries", feedback_category="accuracy",
            idempotency_key="section-preview-01",
        )
        old_payload = preview.model_dump(mode="json", exclude={"artifact_base_version"})
        row = session.get(ReportRegenerationPlanTable, plan.id)
        row.payload_hash = source_fingerprint(old_payload)
        session.add(row)
        session.commit()
        assert ReportRegenerationPlanService(session).create("section-approval", preview).id == plan.id
        ResearchReportRegenerationService(session)._claim_approved_plan(
            "section-approval", SimpleNamespace(version=7, reader_contract_version="reader-support-v2"),
            _request(plan), target_kind="section", target_key="conclusion",
        )


@pytest.mark.parametrize("change", ["feedback", "category", "target", "kind", "closure", "fingerprint", "base"])
def test_section_claim_rejects_changed_approved_identity(engine, change):
    with Session(engine) as session:
        plan = _plan(session)
        row = session.get(ReportRegenerationPlanTable, plan.id)
        if change in {"kind", "closure"}:
            row.plan = {**row.plan, **({"target_kind": "report"} if change == "kind" else {"reuse_sections": []})}
            session.add(row)
            session.commit()
        changes = {"feedback": {"feedback": "Different feedback"}, "category": {"feedback_category": "depth"},
                   "fingerprint": {"expected_plan_fingerprint": "wrong"}, "base": {"base_version": 6}}.get(change, {})
        with pytest.raises(ReportV3Error):
            ResearchReportRegenerationService(session)._claim_approved_plan(
                "section-approval", SimpleNamespace(version=7, reader_contract_version="reader-support-v2"),
                _request(plan, **changes), target_kind="section",
                target_key="decision_path" if change == "target" else "conclusion",
            )
        assert session.get(ReportRegenerationPlanTable, plan.id).status == "approved"


@pytest.mark.asyncio
async def test_completed_section_replays_before_closure_or_new_version_checks(engine, monkeypatch):
    with Session(engine) as session:
        plan = _plan(session)
        service = ResearchReportRegenerationService(session)
        result = object()
        monkeypatch.setattr(service, "_reuse_feedback", lambda *args: object())
        monkeypatch.setattr(service, "_result_for_feedback", lambda *args: result)
        monkeypatch.setattr(service, "_reject_if_closure_exceeds_approval", lambda *args, **kwargs: pytest.fail("completed replay tried to claim again"))
        assert await service.regenerate_section("section-approval", "conclusion", _request(plan)) is result


@pytest.mark.parametrize("change", [None, "fingerprint", "approval", "missing_approval", "feedback", "category", "target", "unpublished"])
def test_saved_section_receipt_replay_keeps_exact_approval_identity(engine, change):
    from datetime import datetime, timezone
    from mo_api.models.report_v3 import ReportFeedback, ReportSnapshot, ReportSnapshotProvenance
    from mo_api.storage.report_v3_repository import ReportFeedbackRepository, ReportSnapshotRepository
    with Session(engine) as session:
        plan = _plan(session)
        service = ResearchReportRegenerationService(session)
        request = _request(plan)
        service._claim_approved_plan(
            "section-approval", SimpleNamespace(version=7, reader_contract_version="reader-support-v2"),
            request, target_kind="section", target_key="conclusion",
        )
        for version in range(1, 9):
            ReportSnapshotRepository(session).create_next(ReportSnapshot(
                id=f"saved-{version}", task_id="section-approval", version=version,
                report_template="method_selection", artifact_references=[], sections=[], markdown="Saved exact result",
                status="draft", provenance=ReportSnapshotProvenance(renderer_name="test", renderer_version="1", source_fingerprint="source"),
                created_at=datetime.now(timezone.utc), reader_contract_version="reader-support-v2",
            ))
        ReportFeedbackRepository(session).add(ReportFeedback(
            id="saved-feedback", task_id="section-approval", target_kind="section", target_key="conclusion",
            base_version=7, feedback=request.feedback, feedback_category=request.feedback_category,
            idempotency_key=request.idempotency_key, authoring_source="user_revision", created_at=datetime.now(timezone.utc),
            applied_snapshot_version=None if change == "unpublished" else 8,
        ))
        session.commit()
        changes = {"fingerprint": {"expected_plan_fingerprint": "wrong"}, "approval": {"approved_regeneration_plan_id": "other-plan"},
                   "missing_approval": {"approved_regeneration_plan_id": None, "expected_plan_fingerprint": None},
                   "feedback": {"feedback": "Changed feedback"}, "category": {"feedback_category": "depth"}}.get(change, {})
        if change is None:
            assert service._reuse_feedback("section-approval", "section", "conclusion", request).version == 8
        else:
            with pytest.raises(ReportV3Error) as failure:
                service._reuse_feedback("section-approval", "section", "decision_path" if change == "target" else "conclusion", _request(plan, **changes))
            if change == "unpublished":
                assert failure.value.code == "GENERATION_NEEDS_REVIEW"
        assert session.get(ReportRegenerationPlanTable, plan.id).status == "claimed"
