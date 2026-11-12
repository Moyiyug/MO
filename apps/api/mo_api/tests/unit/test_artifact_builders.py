from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from mo_api.models.comparison import ComparisonMatrix, DimensionScore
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


@pytest.mark.parametrize(("goal", "truth_id", "expected"), [
    ("same_corpus_accuracy", "subset", "conditionally_consistent"),
    ("same_corpus_accuracy", "full", "blocked"),
    ("corpus_coverage", "full", "conditionally_consistent"),
    ("same_corpus_accuracy", "other-read", "needs_information"),
    ("same_corpus_accuracy", "another-task", "needs_information"),
    ("same_corpus_accuracy", "README.md", "needs_information"),
])
def test_artifact_review_resolves_exact_dataset_file_evidence(report_context, goal, truth_id, expected):
    from mo_api.models.experiment_design import ExperimentDesign
    from mo_api.models.mechanism import CodeLocation
    from mo_api.services.artifact_validation import ClaimEvidenceValidator, artifact_experiment_review

    evidence = report_context.evidence_items[0]
    for item_id, task_id, path in (
        ("subset", "t1", "data/subset.csv"), ("full", "t1", "data/full.csv"),
        ("other-read", "t1", "data/subset.csv"), ("another-task", "t2", "data/full.csv"),
        ("README.md", "t1", "README.md"),
    ):
        location = CodeLocation(path=path, start_line=3 if item_id == "other-read" else 1, end_line=5)
        report_context.evidence_items.append(evidence.model_copy(update={
            "id": item_id, "task_id": task_id, "locator": location.locator,
        }))
    design = ExperimentDesign(objective="比较同库真值", evaluation_goal=goal,
                              candidate_scope="subset", truth_scope=truth_id)
    artifact = ArtifactBuilderRegistry.deterministic().build_one(
        ArtifactType.EXPERIMENT_PLAN, ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    )
    artifact.payload.experiment_design = design
    review = artifact_experiment_review(design, artifact.task_id, report_context.evidence_items)
    assert review.status == expected
    issues = ClaimEvidenceValidator().validate(task_id=artifact.task_id,
        artifacts={ArtifactType.EXPERIMENT_PLAN: artifact}, evidence_items=report_context.evidence_items)
    assert any(issue.code == "TRUTH_SCOPE_MISMATCH" and issue.blocking for issue in issues) is (expected == "blocked")


@pytest.mark.asyncio
@pytest.mark.parametrize("repaired", [True, False])
async def test_experiment_design_extraction_repairs_once_and_recomputes_review(report_context, repaired):
    report_context.task.template = "experiment_planning"
    report_context.evidence_items[0].quote_or_summary = '{"experiment_conditions":{"total_samples":1797}}'
    request = ArtifactBuildRequest(context=report_context, generation_reason="workflow")
    artifact_type = ArtifactType.EXPERIMENT_PLAN
    before = ArtifactBuilderRegistry.deterministic().build_one(artifact_type, request)
    assert before.payload.experiment_review.status == "needs_information"

    class Gateway:
        calls = 0

        def resolve_role(self, role):
            return ModelProfile(id="fixture", provider="fake", model_name="offline", api_key_env="IGNORED_TEST_KEY",
                                capabilities=ModelCapability(text=True, json_mode=True))

        async def complete_recipe(self, recipe_id, messages):
            assert recipe_id == "artifact.enhance"
            self.calls += 1
            if self.calls == 1:
                data = json.loads(messages[1]["content"].split("<untrusted_source_data>\n", 1)[1].split(
                    "\n</untrusted_source_data>", 1)[0])
                payload = data["current_payload"]
                assert "experiment_review" not in payload
                payload["experiment_review"] = {"status": "forged"}
                payload["experiment_design"] = {"objective": "容量", "total_samples": "1797"}
                return json.dumps({"payload": payload})
            assert self.calls == 2 and '"type": "int_type"' in messages[-1]["content"]
            return json.dumps({"objective": "容量", "total_samples": 1797 if repaired else True,
                               "evidence_refs": {"total_samples": ["e1"]}})

    gateway = Gateway()
    built = await ArtifactBuilderRegistry.deterministic(ModelGatewayArtifactEnhancer(gateway)).build_one_enhanced(
        artifact_type, request
    )
    assert gateway.calls == 2
    if repaired:
        assert built.payload.experiment_design.total_samples == 1797
        assert built.payload.experiment_review.status == "conditionally_consistent"
    else:
        assert built.payload.experiment_design is None
        assert built.payload.experiment_review.status == "needs_information"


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


def _method_case(repos: list[dict], scores: list[dict]) -> tuple[ReportContext, dict]:
    evidence: list[EvidenceItem] = []
    seen: set[str] = set()
    for repo in repos:
        for evidence_id, source_uri, source_type in repo["evidence"]:
            if evidence_id in seen:
                continue
            seen.add(evidence_id)
            evidence.append(
                EvidenceItem(
                    id=evidence_id,
                    task_id="t-compare",
                    source_type=source_type,
                    source_uri=source_uri,
                    quote_or_summary=f"evidence {evidence_id}",
                    strength=EvidenceStrength.MEDIUM,
                    created_at=NOW,
                )
            )
    cards = [
        RepoCard(
            id=f"card-{index}",
            task_id="t-compare",
            repo_url=repo["url"],
            repo_name=repo["name"],
            summary=repo["name"],
            project_type="library",
            evidence_ids=[item[0] for item in repo["evidence"]],
        )
        for index, repo in enumerate(repos, start=1)
    ]
    context = ReportContext(
        task=TaskResponse(
            task_id="t-compare",
            goal="Compare the approved repositories",
            status=TaskStatus.REPORT_DRAFT,
            repo_urls=[repo["url"] for repo in repos],
            paper_urls=[],
            output_language=OutputLanguage.EN,
            template="method_selection",
            permissions=TaskPermissions(),
            created_at=NOW,
            updated_at=NOW,
        ),
        plan=Plan(
            id="plan-compare",
            task_id="t-compare",
            task_summary="Compare the approved repositories",
            confirmed_context=[repo["url"] for repo in repos],
            created_at=NOW,
        ),
        plan_version=1,
        plan_approved=True,
        repo_cards=cards,
        evidence_items=evidence,
        comparison=ComparisonMatrix(
            id="comparison-t-compare",
            task_id="t-compare",
            repo_urls=[repo["url"] for repo in repos],
            scores=[
                DimensionScore(
                    dimension=score["dimension"],
                    repo_url=score["url"],
                    score=0.5,
                    rationale=score["rationale"],
                    evidence_ids=list(score["evidence_ids"]),
                )
                for score in scores
            ],
            generated_at=NOW,
        ),
    )
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    return context, built


def test_production_builder_three_repo_comparison_claims_are_owner_inferences():
    from mo_api.tests.helpers.report_production_case import (
        PACKET_FIXTURE,
        _context_from_spec,
        load_fixture,
    )

    context = _context_from_spec(load_fixture(PACKET_FIXTURE))
    built = ArtifactBuilderRegistry.deterministic().build_all(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.payload.methods) == 3
    assert len(method.claims) == 3
    claims_by_id = {claim.id: claim for claim in method.claims}
    expected = {
        "https://github.com/keras-team/keras": ("keras", ["ev-repo-file"]),
        "https://github.com/facebookresearch/detectron2": (
            "detectron2",
            ["ev-model-inference"],
        ),
        "https://github.com/apple-aiml-research/ml-cvnets": (
            "ml-cvnets",
            ["ev-web"],
        ),
    }
    for url, (name, evidence_ids) in expected.items():
        row = next(item for item in method.payload.methods if item.repo_url == url)
        assert row.name == name
        assert len(row.comparison_evidence) == 1
        unit = row.comparison_evidence[0]
        claim = claims_by_id[unit.claim_id]
        assert claim.label is ClaimLabel.INFERENCE
        assert claim.confidence == 0.5
        assert claim.requires_user_review is True
        assert claim.evidence_ids == evidence_ids
        assert unit.evidence_ids == evidence_ids
        assert claim.claim == f"{name} / technical_route: Static layout only."
    evidence_map = built[ArtifactType.EVIDENCE_MAP]
    owner_ids = {claim.id for claim in method.claims}
    assert owner_ids.isdisjoint({claim.id for claim in evidence_map.claims})
    assert owner_ids <= {
        link.claim_id for link in evidence_map.payload.claim_evidence_links
    }


def test_same_display_name_on_two_urls_keeps_distinct_comparison_claims():
    apple = "https://github.com/apple-aiml-research/ml-cvnets"
    facebook = "https://github.com/facebookresearch/CVNets"
    _, built = _method_case(
        [
            {
                "name": "CVNets",
                "url": apple,
                "evidence": [("ev-apple", apple, SourceType.REPO_FILE)],
            },
            {
                "name": "CVNets",
                "url": facebook,
                "evidence": [("ev-facebook", facebook, SourceType.WEB)],
            },
        ],
        [
            {
                "url": apple,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-apple"],
            },
            {
                "url": facebook,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-facebook"],
            },
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.claims) == 2
    assert len({claim.id for claim in method.claims}) == 2
    assert {item.repo_url for item in method.payload.methods} == {apple, facebook}
    assert {claim.evidence_ids[0] for claim in method.claims} == {"ev-apple", "ev-facebook"}
    assert all(claim.label is ClaimLabel.INFERENCE for claim in method.claims)
    assert all(claim.claim == "CVNets / documentation: Static layout only." for claim in method.claims)


def test_duplicate_dimension_is_a_pending_gap_not_two_inferences():
    url = "https://github.com/owner/repo-a"
    _, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [("ev-a", url, SourceType.REPO_FILE)],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-a"],
            },
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Another static note.",
                "evidence_ids": ["ev-a"],
            },
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.claims) == 1
    claim = method.claims[0]
    assert claim.label is ClaimLabel.PENDING
    assert claim.evidence_ids == []
    assert len(method.payload.methods[0].comparison_evidence) == 1
    assert method.payload.methods[0].comparison_evidence[0].evidence_ids == []
    assert method.payload.methods[0].comparison_evidence[0].claim_id == claim.id


def test_missing_score_evidence_is_a_gap_and_does_not_use_card_evidence():
    url = "https://github.com/owner/repo-a"
    _, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [("ev-card", url, SourceType.REPO_FILE)],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": [],
            }
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.claims) == 1
    claim = method.claims[0]
    unit = method.payload.methods[0].comparison_evidence[0]
    assert claim.label is ClaimLabel.PENDING
    assert claim.evidence_ids == []
    assert unit.evidence_ids == []
    assert "ev-card" not in unit.evidence_ids
    assert "ev-card" not in claim.evidence_ids


def test_wrong_repo_evidence_does_not_become_an_inference_claim():
    owned = "https://github.com/owner/repo-a"
    other = "https://github.com/owner/repo-b"
    _, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": owned,
                "evidence": [("ev-owned", owned, SourceType.REPO_FILE)],
            },
            {
                "name": "repo-b",
                "url": other,
                "evidence": [("ev-other", other, SourceType.REPO_FILE)],
            },
        ],
        [
            {
                "url": owned,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-other"],
            }
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    owned_row = next(item for item in method.payload.methods if item.repo_url == owned)
    assert len(owned_row.comparison_evidence) == 1
    claim = next(item for item in method.claims if item.id == owned_row.comparison_evidence[0].claim_id)
    assert claim.label is ClaimLabel.PENDING
    assert claim.evidence_ids == []
    assert "ev-other" not in owned_row.comparison_evidence[0].evidence_ids
    assert "ev-owned" not in claim.evidence_ids


def test_static_score_worded_as_accuracy_or_winner_is_not_an_inference():
    url = "https://github.com/owner/repo-a"
    _, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [("ev-a", url, SourceType.REPO_FILE)],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "reported accuracy makes this the winner",
                "evidence_ids": ["ev-a"],
            }
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.claims) == 1
    claim = method.claims[0]
    assert claim.label is ClaimLabel.PENDING
    assert "accuracy" not in claim.claim.lower()
    assert "winner" not in claim.claim.lower()
    assert claim.evidence_ids == []


def test_overclaim_before_an_internal_colon_is_not_a_comparison_inference():
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog

    url = "https://github.com/owner/repo-a"
    rationale = "accuracy: the docs list the modules"
    context, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [("ev-a", url, SourceType.REPO_FILE)],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": rationale,
                "evidence_ids": ["ev-a"],
            }
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.claims) == 1
    claim = method.claims[0]
    assert claim.label is ClaimLabel.PENDING
    assert claim.label is not ClaimLabel.INFERENCE
    assert claim.evidence_ids == []
    assert "accuracy" not in claim.claim.lower()
    assert rationale not in claim.claim
    artifacts = {
        kind: item.to_artifact(version=1, supersedes_id=None) for kind, item in built.items()
    }
    catalog = build_support_catalog(
        freeze_research_contract(context),
        artifacts,
        context.evidence_items,
    )
    projected = [entry for entry in catalog.entries if entry.claim_id == claim.id]
    assert len(projected) == 1
    assert projected[0].label is ClaimLabel.PENDING
    assert "assertion" not in projected[0].allowed_uses
    assert not any(
        entry.label is ClaimLabel.INFERENCE
        and "method_comparison.compare" in entry.affected_requirement_ids
        for entry in catalog.entries
    )


def test_run_log_evidence_does_not_reuse_the_static_comparison_claim():
    url = "https://github.com/owner/repo-a"
    _, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [("ev-run", url, SourceType.RUN_LOG)],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-run"],
            }
        ],
    )
    claim = built[ArtifactType.METHOD_ASSESSMENT].claims[0]
    assert claim.label is ClaimLabel.PENDING
    assert claim.evidence_ids == []
    assert "Static layout only." not in claim.claim


def test_comparison_claim_id_stays_stable_when_assessment_text_changes():
    import hashlib
    import json

    url = "https://github.com/owner/repo-a"
    repos = [
        {
            "name": "repo-a",
            "url": url,
            "evidence": [("ev-a", url, SourceType.REPO_FILE)],
        }
    ]

    def one(rationale: str):
        _, built = _method_case(
            repos,
            [
                {
                    "url": url,
                    "dimension": "documentation",
                    "rationale": rationale,
                    "evidence_ids": ["ev-a"],
                }
            ],
        )
        return built[ArtifactType.METHOD_ASSESSMENT].claims[0]

    first = one("Static layout only.")
    second = one("Static notes only.")
    raw = json.dumps(
        ["t-compare", url, "documentation"],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    expected = "comparison-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    assert first.id == second.id == expected
    assert first.claim != second.claim
    assert first.label is ClaimLabel.INFERENCE
    assert second.label is ClaimLabel.INFERENCE


def test_common_axis_missing_on_one_approved_repo_is_an_explicit_gap():
    urls = [
        "https://github.com/owner/repo-a",
        "https://github.com/owner/repo-b",
        "https://github.com/owner/repo-c",
    ]
    _, built = _method_case(
        [
            {
                "name": name,
                "url": url,
                "evidence": [(f"ev-{name}", url, SourceType.REPO_FILE)],
            }
            for name, url in zip(("repo-a", "repo-b", "repo-c"), urls, strict=True)
        ],
        [
            {
                "url": urls[0],
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-repo-a"],
            },
            {
                "url": urls[1],
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-repo-b"],
            },
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    by_url = {item.repo_url: item for item in method.payload.methods}
    assert all(len(item.comparison_evidence) == 1 for item in by_url.values())
    claims = {item.repo_url: next(claim for claim in method.claims if claim.id == item.comparison_evidence[0].claim_id) for item in method.payload.methods}
    assert claims[urls[0]].label is ClaimLabel.INFERENCE
    assert claims[urls[0]].evidence_ids == ["ev-repo-a"]
    assert claims[urls[1]].label is ClaimLabel.INFERENCE
    assert claims[urls[2]].label is ClaimLabel.PENDING
    assert claims[urls[2]].evidence_ids == []


def test_comparison_claim_evidence_and_selection_projection():
    from mo_api.services.artifact_validation import ClaimEvidenceValidator
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog

    url = "https://github.com/owner/repo-a"
    context, built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [
                    ("ev-score", url, SourceType.REPO_FILE),
                    ("ev-extra", url, SourceType.WEB),
                ],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-score"],
            }
        ],
    )
    method = built[ArtifactType.METHOD_ASSESSMENT]
    assert len(method.claims) == 1
    claim = method.claims[0]
    assert claim.label is ClaimLabel.INFERENCE
    assert claim.evidence_ids == ["ev-score"]
    assert method.payload.methods[0].comparison_evidence[0].evidence_ids == ["ev-score"]
    artifacts = {
        kind: item.to_artifact(version=1, supersedes_id=None) for kind, item in built.items()
    }
    issues = ClaimEvidenceValidator().validate(
        task_id=context.task.task_id,
        artifacts=artifacts,
        evidence_items=context.evidence_items,
    )
    assert not any(issue.code.startswith(("COMPARISON_", "STATIC_")) for issue in issues)
    contract = freeze_research_contract(context)
    catalog = build_support_catalog(contract, artifacts, context.evidence_items)
    owner = next(entry for entry in catalog.entries if entry.claim_id == claim.id)
    assert owner.object_refs == (url,)
    assert owner.criterion_id == "documentation"
    assert "method_comparison.selection" not in owner.affected_requirement_ids
    selection = [
        entry
        for entry in catalog.entries
        if "method_comparison.selection" in entry.affected_requirement_ids
    ]
    assert len(selection) == 1
    assert selection[0].kind == "proposal"
    assert selection[0].allowed_uses == ("planned_action",)
    assert "assertion" not in selection[0].allowed_uses
    assert owner.support_id in selection[0].depends_on
    condition = built[ArtifactType.DECISION_MEMO].payload.decision_triggers[0].condition
    assert condition in selection[0].text
    assert any(
        relation.kind == "condition_for" and condition == relation.description
        for relation in catalog.relations
    )
    changed = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [
                    ("ev-score", url, SourceType.REPO_FILE),
                    ("ev-extra", url, SourceType.WEB),
                ],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Static notes only.",
                "evidence_ids": ["ev-score"],
            }
        ],
    )[1]
    assert changed[ArtifactType.METHOD_ASSESSMENT].claims[0].id == claim.id
    changed_artifacts = {
        kind: item.to_artifact(version=1, supersedes_id=None)
        for kind, item in changed.items()
    }
    changed_catalog = build_support_catalog(
        contract, changed_artifacts, context.evidence_items
    )
    changed_owner = next(
        entry for entry in changed_catalog.entries if entry.claim_id == claim.id
    )
    assert changed_owner.origin.value_hash != owner.origin.value_hash


@pytest.mark.asyncio
async def test_enhancer_cannot_change_comparison_claim_id_or_evidence_origin():
    url = "https://github.com/owner/repo-a"
    context, _built = _method_case(
        [
            {
                "name": "repo-a",
                "url": url,
                "evidence": [("ev-score", url, SourceType.REPO_FILE)],
            }
        ],
        [
            {
                "url": url,
                "dimension": "documentation",
                "rationale": "Static layout only.",
                "evidence_ids": ["ev-score"],
            }
        ],
    )

    class Gateway:
        def __init__(self):
            self.profile = ModelProfile(
                id="artifact-enhancer-profile",
                provider="fake",
                model_name="offline",
                api_key_env="IGNORED_TEST_KEY",
                capabilities=ModelCapability(text=True, json_mode=True),
            )

        def resolve_role(self, role):
            return self.profile

        async def complete_recipe(self, recipe_id, messages, **kwargs):
            user_payload = json.loads(
                messages[1]["content"].split("<untrusted_source_data>\n", 1)[1].split(
                    "\n</untrusted_source_data>", 1
                )[0]
            )
            payload = user_payload["current_payload"]
            if user_payload["artifact_type"] == "method_assessment":
                payload["methods"][0]["comparison_evidence"][0]["claim_id"] = "rewritten-claim"
            return json.dumps({"payload": payload})

    enhanced = await ArtifactBuilderRegistry.deterministic(
        enhancer=ModelGatewayArtifactEnhancer(Gateway())
    ).build_all_enhanced(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    method = enhanced[ArtifactType.METHOD_ASSESSMENT]
    assert method.provenance.authoring_source is AuthoringSource.DETERMINISTIC_BUILDER
    assert method.provenance.warnings
    assert method.claims[0].id != "rewritten-claim"
    assert method.payload.methods[0].comparison_evidence[0].claim_id == method.claims[0].id
    assert "rewritten-claim" not in {claim.id for claim in enhanced[ArtifactType.EVIDENCE_MAP].claims}

    class OriginEnhancer:
        async def enhance(self, candidate, *, output_language, revision_request=None):
            if candidate.artifact_type is not ArtifactType.METHOD_ASSESSMENT:
                return candidate
            claims = [
                claim.model_copy(update={"evidence_ids": ["ev-other"]})
                for claim in candidate.claims
            ]
            return candidate.model_copy(update={"claims": claims})

    preserved = await ArtifactBuilderRegistry.deterministic(
        enhancer=OriginEnhancer()
    ).build_all_enhanced(
        ArtifactBuildRequest(context=context, generation_reason="workflow")
    )
    assert preserved[ArtifactType.METHOD_ASSESSMENT].claims[0].evidence_ids == ["ev-score"]
    assert preserved[ArtifactType.METHOD_ASSESSMENT].provenance.warnings
