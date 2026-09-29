from __future__ import annotations

from datetime import datetime, timezone

import mo_api.models.report_v3 as report_v3_models
import pytest
import pytest_asyncio
from sqlmodel import Session

from mo_api.models.enums import TaskStatus
from pydantic import ValidationError

from mo_api.models.report_v3 import (
    CANONICAL_SECTION_KEYS,
    RegenerateArtifactRequest,
    RegenerateSectionRequest,
    ReportConclusionStatus,
    ReportSnapshotStatus,
)
from mo_api.models.research_artifact import ArtifactType
from mo_api.services.report_v3_renderer import ReportNarrativeRenderer
from mo_api.services.report_v3_compatibility import ReportV3CompatibilityMapper
from mo_api.services.report_v3_regeneration import (
    ReportV3Error,
    ResearchReportRegenerationService,
)
from mo_api.services.research_quality import ReportQualityGate
from mo_api.storage.report_v3_repository import (
    ReportFeedbackRepository,
    ReportQualityEvaluationRepository,
    ReportSnapshotRepository,
)
from mo_api.storage.research_artifact_repository import ArtifactCandidate, ResearchArtifactRepository
from mo_api.storage.repositories import EvidenceRepository, ReportRepository
from mo_api.storage.tables import ReportQualityEvaluationTable, ReportSnapshotTable, TaskTable

from .test_research_artifacts_api import seeded_v3_task  # noqa: F401


async def _artifact_versions(client, task_id: str) -> dict[str, int]:
    response = await client.get(f"/api/tasks/{task_id}/artifacts")
    assert response.status_code == 200
    return {item["artifact_type"]: item["version"] for item in response.json()}


def _set_status(engine, task_id: str, status: TaskStatus) -> None:
    with Session(engine) as session:
        row = session.get(TaskTable, task_id)
        row.status = status.value
        session.add(row)
        session.commit()


def _mark_reader_ready(engine, task_id: str, *, conclusion_status: str = "insufficient") -> None:
    with Session(engine) as session:
        snapshot = ReportSnapshotRepository(session).get_latest(task_id)
        assert snapshot is not None
        assert [section.key for section in snapshot.sections] == list(CANONICAL_SECTION_KEYS)
        row = session.get(ReportSnapshotTable, snapshot.id)
        assert row is not None
        row.reader_ready = True
        row.narrative_workflow_version = "reader-v1"
        row.conclusion_status = conclusion_status
        row.reading_time_minutes = 6
        session.add(row)
        session.commit()


@pytest.mark.asyncio
async def test_targeted_regeneration_only_versions_target(client, seeded_v3_task):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/artifacts/method_assessment/regenerate",
        json={
            "base_version": before["method_assessment"],
            "feedback": "Separate evidence from maturity.",
            "feedback_category": "accuracy",
            "idempotency_key": "method-regen-0001",
        },
    )
    assert response.status_code == 200
    result = response.json()
    assert result["artifact"]["artifact_type"] == "method_assessment"
    assert result["artifact"]["version"] == before["method_assessment"] + 1
    assert result["snapshot"]["version"] == 2
    assert result["evaluation"]["evaluator_version"] == "deterministic-v1"
    assert result["feedback_id"]
    after = await _artifact_versions(client, seeded_v3_task)
    assert after["method_assessment"] == before["method_assessment"] + 1
    assert all(after[key] == value for key, value in before.items() if key != "method_assessment")


def test_regeneration_feedback_category_is_typed_and_optional():
    assert (
        RegenerateSectionRequest(
            base_version=1,
            feedback="Add an example.",
            feedback_category="examples",
            idempotency_key="typed-feedback-1",
        ).feedback_category
        == "examples"
    )
    assert (
        RegenerateSectionRequest(
            base_version=1,
            feedback="Keep the current safe behavior.",
            idempotency_key="typed-feedback-2",
        ).feedback_category
        is None
    )
    with pytest.raises(ValidationError):
        RegenerateSectionRequest(
            base_version=1,
            feedback="Guess the route.",
            feedback_category="style",
            idempotency_key="typed-feedback-3",
        )


def test_revision_directive_is_typed_and_uses_request_feedback_bounds():
    assert hasattr(report_v3_models, "RevisionDirective")
    directive_type = report_v3_models.RevisionDirective

    directive = directive_type(
        target_section="conclusion",
        feedback_category="accuracy",
        feedback="Correct the supported conclusion.",
    )

    assert directive.model_dump(mode="json") == {
        "target_section": "conclusion",
        "feedback_category": "accuracy",
        "feedback": "Correct the supported conclusion.",
    }
    with pytest.raises(ValidationError):
        directive_type(
            target_section="conclusion",
            feedback_category="accuracy",
            feedback="x" * 4001,
        )


@pytest.mark.asyncio
async def test_same_idempotency_key_reuses_result(client, seeded_v3_task):
    payload = {"base_version": 1, "feedback": "Clarify tradeoffs.", "idempotency_key": "memo-regen-0001"}
    first = await client.post(f"/api/tasks/{seeded_v3_task}/artifacts/decision_memo/regenerate", json=payload)
    versions_after_first = await _artifact_versions(client, seeded_v3_task)
    second = await client.post(f"/api/tasks/{seeded_v3_task}/artifacts/decision_memo/regenerate", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json()["snapshot"]["id"] == second.json()["snapshot"]["id"]
    assert first.json()["feedback_id"] == second.json()["feedback_id"]
    assert await _artifact_versions(client, seeded_v3_task) == versions_after_first


@pytest.mark.asyncio
async def test_invalid_regenerated_candidate_returns_validation_error(
    seeded_v3_task, engine,
):
    class InvalidRegistry:
        async def build_one_enhanced(self, artifact_type, request):
            return ArtifactCandidate.model_validate(
                {"task_id": seeded_v3_task, "artifact_type": artifact_type}
            )

    with Session(engine) as session:
        service = ResearchReportRegenerationService(
            session, builder_registry=InvalidRegistry()
        )
        with pytest.raises(ReportV3Error) as caught:
            await service.regenerate_artifact(
                seeded_v3_task,
                ArtifactType.METHOD_ASSESSMENT,
                RegenerateArtifactRequest(
                    base_version=1,
                    feedback="Rebuild invalid candidate.",
                    idempotency_key="invalid-candidate-1",
                ),
            )

    assert caught.value.code == "ARTIFACT_VALIDATION_FAILED"
    assert caught.value.status_code == 422
    assert caught.value.next_action

    with Session(engine) as session:
        feedback = ReportFeedbackRepository(session).get_by_idempotency_key(
            seeded_v3_task, "invalid-candidate-1"
        )
        assert feedback is not None
        assert feedback.applied_snapshot_version is None
        with pytest.raises(ReportV3Error) as retry:
            await ResearchReportRegenerationService(
                session, builder_registry=InvalidRegistry()
            ).regenerate_artifact(
                seeded_v3_task,
                ArtifactType.METHOD_ASSESSMENT,
                RegenerateArtifactRequest(
                    base_version=1,
                    feedback="Rebuild invalid candidate.",
                    idempotency_key="invalid-candidate-1",
                ),
            )
    assert retry.value.code == "GENERATION_NEEDS_REVIEW"


@pytest.mark.asyncio
async def test_stale_base_and_root_scope_feedback_return_stable_errors(client, seeded_v3_task):
    stale = await client.post(
        f"/api/tasks/{seeded_v3_task}/artifacts/evidence_map/regenerate",
        json={"base_version": 99, "feedback": "Improve links", "idempotency_key": "evidence-regen-1"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"] == "VERSION_CONFLICT"
    assert stale.json()["next_action"]
    full_required = await client.post(
        f"/api/tasks/{seeded_v3_task}/artifacts/research_brief/regenerate",
        json={"base_version": 1, "feedback": "Change the research question and scope", "idempotency_key": "brief-regen-0001"},
    )
    assert full_required.status_code == 409
    assert full_required.json()["error"] == "RESEARCH_REPLAN_REQUIRED"


@pytest.mark.asyncio
async def test_section_regeneration_versions_primary_owner(client, seeded_v3_task):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={"base_version": before["decision_memo"], "feedback": "Clarify confidence", "idempotency_key": "section-regen-0001"},
    )
    assert response.status_code == 200
    after = await _artifact_versions(client, seeded_v3_task)
    assert after["decision_memo"] == before["decision_memo"] + 1
    assert all(after[key] == value for key, value in before.items() if key != "decision_memo")


@pytest.mark.asyncio
async def test_narrative_feedback_does_not_silently_use_legacy_renderer(
    client, seeded_v3_task,
):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={
            "base_version": before["decision_memo"],
            "feedback": "Explain the mechanism in more depth.",
            "feedback_category": "depth",
            "idempotency_key": "legacy-narrative-0001",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"] == "REPORT_NOT_READY"
    assert await _artifact_versions(client, seeded_v3_task) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["accuracy", "evidence_boundary"])
async def test_accuracy_feedback_does_not_silently_use_legacy_renderer(
    client, seeded_v3_task, category,
):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={
            "base_version": before["decision_memo"],
            "feedback": "Correct the conclusion.",
            "feedback_category": category,
            "idempotency_key": f"legacy-{category}-0001",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"] == "REPORT_NOT_READY"
    assert await _artifact_versions(client, seeded_v3_task) == before


@pytest.mark.asyncio
async def test_narrative_category_is_rejected_on_artifact_endpoint(
    client, seeded_v3_task,
):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/artifacts/decision_memo/regenerate",
        json={
            "base_version": before["decision_memo"],
            "feedback": "Explain the mechanism.",
            "feedback_category": "depth",
            "idempotency_key": "artifact-depth-0001",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"] == "INVALID_FEEDBACK_CATEGORY"
    assert await _artifact_versions(client, seeded_v3_task) == before


@pytest.mark.asyncio
async def test_scope_changing_section_feedback_requires_full_regeneration(
    client, seeded_v3_task,
):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={
            "base_version": before["decision_memo"],
            "feedback": "Change the research question and scope.",
            "feedback_category": "depth",
            "idempotency_key": "section-scope-change-0001",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"] == "RESEARCH_REPLAN_REQUIRED"
    assert await _artifact_versions(client, seeded_v3_task) == before


@pytest.mark.asyncio
async def test_scope_change_precedes_artifact_category_rejection(
    client, seeded_v3_task,
):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/artifacts/decision_memo/regenerate",
        json={
            "base_version": before["decision_memo"],
            "feedback": "Change the research scope.",
            "feedback_category": "depth",
            "idempotency_key": "artifact-scope-change-0001",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"] == "RESEARCH_REPLAN_REQUIRED"
    assert await _artifact_versions(client, seeded_v3_task) == before


@pytest.mark.asyncio
async def test_chinese_root_change_intent_requires_full_regeneration(
    client, seeded_v3_task,
):
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={
            "base_version": 1,
            "feedback": "修改研究问题和研究范围。",
            "idempotency_key": "section-root-change-zh-0001",
        },
    )

    assert response.status_code == 409
    assert response.json()["error"] == "RESEARCH_REPLAN_REQUIRED"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("feedback", "idempotency_key"),
    [
        ("Update the research scope.", "root-update-scope-en-0001"),
        ("Redefine the research question.", "root-redefine-question-en-0001"),
        ("Add research data sources.", "root-add-data-sources-en-0001"),
        ("Change only the research scope.", "root-only-scope-en-0001"),
        ("更新研究范围。", "root-update-scope-zh-0001"),
        ("重新界定研究问题。", "root-redefine-question-zh-0001"),
        ("添加研究数据源。", "root-add-data-sources-zh-0001"),
        (
            "Do not change citations; change research scope.",
            "root-local-negation-mixed-0001",
        ),
        ("不要修改引用；更新研究范围。", "root-local-negation-zh-0001"),
    ],
)
async def test_clause_local_root_mutations_require_full_regeneration(
    client, seeded_v3_task, feedback, idempotency_key,
):
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={
            "base_version": 1,
            "feedback": feedback,
            "idempotency_key": idempotency_key,
        },
    )

    assert response.status_code == 409
    assert response.json()["error"] == "RESEARCH_REPLAN_REQUIRED"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "feedback,idempotency_key",
    [
        ("Clarify the scope limitations.", "ordinary-scope-en-0001"),
        ("Compare citations and sources.", "ordinary-source-en-0001"),
        (
            "Update the method limitations and constraints.",
            "ordinary-method-en-0001",
        ),
        ("解释研究范围的限制。", "ordinary-scope-zh-0001"),
        ("比较引用来源并说明方法局限。", "ordinary-source-zh-0001"),
        ("修改方法局限与约束说明。", "ordinary-method-zh-0001"),
        (
            "Update the conclusion to clarify research scope limitations.",
            "ordinary-update-conclusion-en-0001",
        ),
        (
            "Do not change the research scope; clarify its limitations.",
            "ordinary-local-negation-en-0001",
        ),
        (
            "Do not ever change research scope.",
            "ordinary-local-negation-ever-en-0001",
        ),
        ("更新结论以澄清研究范围限制。", "ordinary-update-conclusion-zh-0001"),
        ("不要修改研究范围；说明其限制。", "ordinary-local-negation-zh-0001"),
        ("不应修改研究范围。", "ordinary-local-negation-should-not-zh-0001"),
        ("请勿修改研究范围。", "ordinary-local-negation-do-not-zh-0001"),
    ],
)
async def test_ordinary_root_terms_do_not_force_full_regeneration(
    client, seeded_v3_task, feedback, idempotency_key,
):
    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/report/sections/conclusion/regenerate",
        json={
            "base_version": 1,
            "feedback": feedback,
            "idempotency_key": idempotency_key,
        },
    )

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_full_regeneration_without_a_plan_does_not_version_artifacts(
    client, seeded_v3_task
):
    before = await _artifact_versions(client, seeded_v3_task)
    response = await client.post(f"/api/tasks/{seeded_v3_task}/regenerate-report")
    assert response.status_code == 409
    assert response.json()["error"] == "REGENERATION_APPROVAL_REQUIRED"
    after = await _artifact_versions(client, seeded_v3_task)
    assert after == before


@pytest.mark.asyncio
async def test_v3_snapshot_without_evaluation_does_not_fall_back_to_legacy(
    client, seeded_v3_task, engine,
):
    with Session(engine) as session:
        snapshot = ReportSnapshotRepository(session).get_latest(seeded_v3_task)
        assert snapshot is not None
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(
            snapshot.id
        )
        assert evaluation is not None
        legacy = ReportV3CompatibilityMapper().to_legacy(snapshot, evaluation).model_copy(
            update={"id": "legacy-only", "report_version": "v2"}
        )
        ReportRepository(session).upsert_by_task(legacy)
        row = session.get(ReportQualityEvaluationTable, evaluation.id)
        assert row is not None
        session.delete(row)
        task_row = session.get(TaskTable, seeded_v3_task)
        assert task_row is not None
        task_row.status = TaskStatus.REPORT_DRAFT.value
        session.add(task_row)
        session.commit()

    response = await client.get(f"/api/tasks/{seeded_v3_task}/report")

    assert response.status_code == 409
    assert response.json()["error"] == "GENERATION_NEEDS_REVIEW"


@pytest_asyncio.fixture
async def blocked_v3_task(engine, seeded_v3_task) -> str:
    task_id = seeded_v3_task
    with Session(engine) as session:
        artifact_repo = ResearchArtifactRepository(session)
        artifacts = artifact_repo.list_latest_set(task_id)
        current = artifacts[ArtifactType.EXPERIMENT_PLAN]
        blocked_payload = current.payload.model_copy(update={"falsification_criteria": []})
        blocked = artifact_repo.create_next(
            ArtifactCandidate(
                task_id=task_id, artifact_type=ArtifactType.EXPERIMENT_PLAN,
                payload=blocked_payload, claims=current.claims,
                evidence_ids=current.evidence_ids, provenance=current.provenance,
                created_at=datetime.now(timezone.utc),
            ),
            expected_base_version=current.version,
        )
        artifacts[ArtifactType.EXPERIMENT_PLAN] = blocked
        snapshot = ReportNarrativeRenderer().render(
            task_id=task_id, template="method_selection", artifacts=artifacts, output_language="en"
        )
        snapshot = snapshot.model_copy(update={
            "status": ReportSnapshotStatus.BLOCKED,
            "reader_ready": True,
            "narrative_workflow_version": "reader-v1",
            "conclusion_status": ReportConclusionStatus.INSUFFICIENT,
            "reading_time_minutes": 6,
        })
        evaluation = ReportQualityGate("deterministic-v1").evaluate(
            task_id=task_id, snapshot_id=snapshot.id, artifacts=artifacts,
            evidence_items=EvidenceRepository(session).list_by_task(task_id), snapshot=snapshot,
        )
        snapshot = snapshot.model_copy(update={"quality_evaluation_id": evaluation.id})
        ReportSnapshotRepository(session).create_next(snapshot, expected_base_version=1)
        ReportQualityEvaluationRepository(session).add(evaluation)
        row = session.get(TaskTable, task_id)
        row.status = TaskStatus.REVIEW_REQUIRED.value
        session.add(row)
        session.commit()
    return task_id


@pytest.mark.asyncio
async def test_blocked_snapshot_cannot_confirm(client, blocked_v3_task):
    response = await client.post(f"/api/tasks/{blocked_v3_task}/confirm-report", json={})
    assert response.status_code == 409
    assert response.json()["error"] == "QUALITY_GATE_BLOCKED"
    assert "DETERMINISTIC_GATE_REQUIRED" in response.json()["issue_codes"]


@pytest.mark.asyncio
async def test_unblocked_snapshot_confirms(client, seeded_v3_task, engine):
    _mark_reader_ready(engine, seeded_v3_task)
    _set_status(engine, seeded_v3_task, TaskStatus.REVIEW_REQUIRED)
    response = await client.post(f"/api/tasks/{seeded_v3_task}/confirm-report", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "DONE"
    latest = await client.get(f"/api/tasks/{seeded_v3_task}/report/versions/1")
    assert latest.json()["status"] == "confirmed"


@pytest.mark.asyncio
async def test_legacy_compatible_snapshot_remains_readable_but_cannot_confirm(
    client, seeded_v3_task, engine,
):
    _set_status(engine, seeded_v3_task, TaskStatus.REVIEW_REQUIRED)

    readable = await client.get(f"/api/tasks/{seeded_v3_task}/report/versions/1")
    rejected = await client.post(f"/api/tasks/{seeded_v3_task}/confirm-report", json={})

    assert readable.status_code == 200
    assert readable.json()["reader_ready"] is False
    assert rejected.status_code == 409
    assert rejected.json()["error"] == "QUALITY_GATE_BLOCKED"
    assert "READER_NARRATIVE_REQUIRED" in rejected.json()["issue_codes"]


@pytest.mark.asyncio
async def test_persisted_non_deterministic_quality_cannot_confirm(
    client, seeded_v3_task, engine,
):
    _mark_reader_ready(engine, seeded_v3_task)
    with Session(engine) as session:
        snapshot = ReportSnapshotRepository(session).get_latest(seeded_v3_task)
        assert snapshot is not None
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(snapshot.id)
        assert evaluation is not None
        row = session.get(ReportQualityEvaluationTable, evaluation.id)
        assert row is not None
        row.evaluation_data = {**row.evaluation_data, "deterministic_gate_passed": False}
        session.add(row)
        session.commit()
    _set_status(engine, seeded_v3_task, TaskStatus.REVIEW_REQUIRED)

    rejected = await client.post(f"/api/tasks/{seeded_v3_task}/confirm-report", json={})

    assert rejected.status_code == 409
    assert rejected.json()["error"] == "QUALITY_GATE_BLOCKED"
    assert "DETERMINISTIC_GATE_REQUIRED" in rejected.json()["issue_codes"]


@pytest.mark.asyncio
async def test_snapshot_without_persisted_evaluation_cannot_confirm(
    client, seeded_v3_task, engine,
):
    with Session(engine) as session:
        snapshot = ReportSnapshotRepository(session).get_latest(seeded_v3_task)
        assert snapshot is not None
        evaluation = ReportQualityEvaluationRepository(session).get_for_snapshot(
            snapshot.id
        )
        assert evaluation is not None
        row = session.get(ReportQualityEvaluationTable, evaluation.id)
        assert row is not None
        session.delete(row)
        task_row = session.get(TaskTable, seeded_v3_task)
        assert task_row is not None
        task_row.status = TaskStatus.REVIEW_REQUIRED.value
        session.add(task_row)
        session.commit()

    response = await client.post(
        f"/api/tasks/{seeded_v3_task}/confirm-report", json={}
    )

    assert response.status_code == 409
    assert response.json()["error"] == "GENERATION_NEEDS_REVIEW"
