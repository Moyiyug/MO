from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from mo_api.models.enums import ClaimLabel, EvidenceStrength, OutputLanguage, SourceType, TaskStatus
from mo_api.models.evidence import EvidenceItem, ReportClaim
from mo_api.models.model import ModelCapability, ModelProfile, ModelRole
from mo_api.models.plan import Plan
from mo_api.models.repo import RepoCard
from mo_api.models.research_artifact import ArtifactType, AuthoringSource
from mo_api.models.task import TaskPermissions, TaskResponse
from mo_api.services.artifact_builders import (
    BUILD_ORDER,
    ArtifactBuildRequest,
    ArtifactBuilderRegistry,
    ModelGatewayArtifactEnhancer,
)
from mo_api.services.report_context import ReportContext, source_fingerprint
from mo_api.services.report_v3_regeneration import ResearchReportRegenerationService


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


def test_chinese_task_localizes_deterministic_artifact_narrative(report_context):
    context = report_context.model_copy(deep=True)
    context.task.output_language = OutputLanguage.ZH
    context.task.goal = "比较可复现方法"
    context.plan.task_summary = "比较候选方法"
    context.plan.unknowns = ["运行成本"]

    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )

    brief = built[ArtifactType.RESEARCH_BRIEF].payload
    methods = built[ArtifactType.METHOD_ASSESSMENT].payload
    experiment = built[ArtifactType.EXPERIMENT_PLAN].payload
    decision = built[ArtifactType.DECISION_MEMO].payload

    assert brief.success_criteria == ["基于证据完成比较与决策"]
    assert brief.inclusion_criteria == ["纳入已批准任务和计划中的来源"]
    assert brief.constraints[0] == "最长运行时间：30 分钟"
    assert methods.methods[0].empirical_support == "已收集证据"
    assert methods.methods[0].transferability == "需要结合具体场景验证"
    assert experiment.hypotheses[0].statement == "所选方法在已批准的成功标准上优于基线"
    assert experiment.expected_outputs == ["运行日志", "指标表", "环境清单"]
    assert decision.recommendations[0].scenario == "当前已批准范围"
    assert decision.recommendations[0].recommendation == "优先评估 owner/repo-a"
    assert decision.confidence_statement == "有证据支持，但结论仍有条件限制"
    assert methods.methods[0].conceptual_contribution == "A reproducible method"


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


def test_deterministic_builder_emits_typed_gap_and_decision_relationships(
    report_context,
):
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    decision = built[ArtifactType.DECISION_MEMO].payload
    recommendation = decision.recommendations[0]
    trigger_by_id = {
        trigger.id: trigger
        for trigger in decision.decision_triggers
        if trigger.id is not None
    }

    assert recommendation.id
    assert recommendation.condition_trigger_ids
    assert set(recommendation.condition_trigger_ids) <= trigger_by_id.keys()
    assert all(
        recommendation.id in trigger_by_id[trigger_id].recommendation_ids
        and trigger_by_id[trigger_id].relationship == "condition_for"
        for trigger_id in recommendation.condition_trigger_ids
    )

    no_evidence = report_context.model_copy(deep=True)
    no_evidence.evidence_items = []
    no_evidence.repo_cards = []
    sparse = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=no_evidence, generation_reason="workflow")
    )
    gaps = sparse[ArtifactType.EVIDENCE_MAP].payload.coverage_gaps
    assert gaps
    assert all(gap.controls_decision is not None for gap in gaps)


def test_evidence_map_links_follow_completed_owner_claims(report_context):
    calls: list[ArtifactType] = []
    registry = ArtifactBuilderRegistry.deterministic()
    original = dict(registry.builders)

    def wrap(kind):
        builder = original[kind]

        def wrapped(request):
            calls.append(kind)
            return builder(request)

        return wrapped

    registry.builders = {kind: wrap(kind) for kind in original}

    def method_with_claim(request):
        calls.append(ArtifactType.METHOD_ASSESSMENT)
        candidate = original[ArtifactType.METHOD_ASSESSMENT](request)
        candidate.claims = [
            ReportClaim(
                id="method-fact",
                claim="the local method records one documented workflow",
                label=ClaimLabel.FACT,
                evidence_ids=["e1"],
            )
        ]
        return candidate

    registry.builders[ArtifactType.METHOD_ASSESSMENT] = method_with_claim
    built = registry.build_all(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    assert calls[-1] is ArtifactType.EVIDENCE_MAP
    evidence_map = built[ArtifactType.EVIDENCE_MAP]
    claim_ids = {claim.id for candidate in built.values() for claim in candidate.claims}
    link_ids = {link.claim_id for link in evidence_map.payload.claim_evidence_links}
    assert link_ids == claim_ids
    assert "method-fact" in link_ids
    assert "method-fact" not in {claim.id for claim in evidence_map.claims}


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
@pytest.mark.asyncio
async def test_enhancer_cannot_change_claim_ids(report_context):
    class Enhancer:
        async def enhance(self, candidate, *, output_language):
            return candidate.model_copy(update={"claims": []})

    built = await ArtifactBuilderRegistry.deterministic(enhancer=Enhancer()).build_all_enhanced(
        ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    evidence_map = built[ArtifactType.EVIDENCE_MAP]
    assert [claim.id for claim in evidence_map.claims] == ["source-e1"]
    assert evidence_map.provenance.warnings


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


@pytest.mark.asyncio
async def test_default_regeneration_service_uses_gateway_enhancer_with_revision_data(
    report_context,
):
    class CapturingGateway:
        def __init__(self):
            self.calls = []
            self.profile = ModelProfile(
                id="artifact-enhancer-profile",
                provider="fake",
                model_name="offline",
                api_key_env="IGNORED_TEST_KEY",
                capabilities=ModelCapability(text=True, json_mode=True),
            )

        def resolve_role(self, role):
            assert role is ModelRole.FAST
            return self.profile

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            self.calls.append(
                {
                    "recipe_id": recipe_id,
                    "messages": messages,
                    "kwargs": kwargs,
                }
            )
            user_payload = json.loads(
                messages[1]["content"].split(
                    "<untrusted_source_data>\n", 1
                )[1].split("\n</untrusted_source_data>", 1)[0]
            )
            payload = user_payload["current_payload"]
            payload["confidence_statement"] = user_payload[
                "revision_request"
            ]["feedback"]
            return json.dumps({"payload": payload})

    gateway = CapturingGateway()
    service = ResearchReportRegenerationService(
        None,
        model_gateway=gateway,
    )
    assert isinstance(
        service.builder_registry.enhancer,
        ModelGatewayArtifactEnhancer,
    )
    revision = {
        "target_section": "conclusion",
        "feedback_category": "accuracy",
        "feedback": "State the bounded accuracy correction.",
    }
    candidate = await service.builder_registry.build_one_enhanced(
        ArtifactType.DECISION_MEMO,
        ArtifactBuildRequest(
            context=report_context,
            generation_reason="targeted_regeneration",
            revision_request=revision,
        ),
    )

    assert candidate.payload.confidence_statement == revision["feedback"]
    call = gateway.calls[0]
    assert revision["feedback"] not in call["messages"][0]["content"]
    assert [message["role"] for message in call["messages"]] == ["system", "user"]
    user_payload = json.loads(
        call["messages"][1]["content"].split(
            "<untrusted_source_data>\n", 1
        )[1].split("\n</untrusted_source_data>", 1)[0]
    )
    assert user_payload["revision_request"] == revision
    assert user_payload["current_payload"]
    assert call["recipe_id"] == "artifact.enhance"
    assert "max_tokens" not in call["kwargs"]
    assert "thinking" not in call["kwargs"]
    assert "json_mode" not in call["kwargs"]
    assert candidate.provenance.model_profile_id == "artifact-enhancer-profile"
