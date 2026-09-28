"""Catalog projection: fingerprints, pointers, and typed reference failures."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from mo_api.models.research_artifact import ArtifactType, ResearchArtifact
from mo_api.services.report_chapter_support import server_outline_issues
from mo_api.services.report_research_contract import ResearchContractError, freeze_research_contract
from mo_api.services.report_support_catalog import (
    SupportCatalogError,
    build_support_catalog,
    reject_out_of_range_pointer,
)
from mo_api.services.report_support_compatibility import project_v1_catalog
from mo_api.tests.helpers.report_support_cases import make_support_case


def test_missing_approved_plan_is_rejected():
    case = make_support_case("evidence-map-only")
    context = case.context.model_copy(update={"plan_approved": False})
    with pytest.raises(ResearchContractError) as caught:
        freeze_research_contract(context)
    assert caught.value.code == "SUPPORT_PLAN_INVALID"


def test_multi_repository_goal_does_not_require_one_repo_name():
    case = make_support_case("evidence-map-only")
    contract = case.contract.model_copy(
        update={
            "approved_objects": (
                "https://github.com/example/local-method",
                "https://github.com/example/other-method",
            ),
            "goal": "Compare the approved methods",
        }
    )
    assert "RESEARCH_OBJECT_MISMATCH" not in server_outline_issues(contract.goal, contract)
    assert "RESEARCH_OBJECT_MISMATCH" in server_outline_issues(
        "Use unknown/other-repo only", contract
    )


def test_same_id_changed_evidence_is_not_reused():
    case = make_support_case("evidence-map-only")
    changed = [
        case.context.evidence_items[0].model_copy(
            update={"quote_or_summary": "changed assertion"}
        )
    ]
    updated = build_support_catalog(case.contract, case.artifacts, changed)
    assert case.catalog.fingerprint != updated.fingerprint


def test_shuffled_evidence_keeps_the_catalog_fingerprint():
    case = make_support_case("chinese-synonym")
    items = list(case.context.evidence_items)
    forward = build_support_catalog(case.contract, case.artifacts, items)
    backward = build_support_catalog(case.contract, case.artifacts, list(reversed(items)))
    assert forward.fingerprint == backward.fingerprint


def test_source_claim_hypothesis_and_recommendation_projection():
    case = make_support_case("evidence-map-only")
    catalog = project_v1_catalog(case.contract, case.artifacts, case.context.evidence_items)
    source = next(entry for entry in catalog.entries if entry.claim_id == "source-ev-local-1")
    assert source.kind == "source_observation"
    assert source.allowed_uses == ("source_attribution",)
    proposals = [entry for entry in catalog.entries if entry.kind == "proposal"]
    assert any(entry.origin.pointer.startswith("/payload/hypotheses/") for entry in proposals)
    assert any("该条未可用于肯定推荐。" in entry.text for entry in proposals)


def test_duplicate_claim_cross_task_and_missing_reference_fail():
    case = make_support_case("evidence-map-only")
    source = case.artifacts[ArtifactType.EVIDENCE_MAP].claims[0]
    updated = dict(case.artifacts)
    updated[ArtifactType.DECISION_MEMO] = case.artifacts[ArtifactType.DECISION_MEMO].model_copy(
        update={"claims": [source.model_copy(update={"claim": source.claim + " changed"})]}
    )
    with pytest.raises(SupportCatalogError) as collision:
        build_support_catalog(case.contract, updated, case.context.evidence_items)
    assert collision.value.code == "CLAIM_ID_COLLISION"
    assert make_support_case("cross-task").catalog_error == "EVIDENCE_REFERENCE_INVALID"
    with pytest.raises(SupportCatalogError) as missing:
        build_support_catalog(case.contract, case.artifacts, [])
    assert missing.value.code == "EVIDENCE_REFERENCE_INVALID"


def test_payload_type_mismatch_and_out_of_range_pointer_are_rejected():
    case = make_support_case("proposal-only")
    brief = case.artifacts[ArtifactType.RESEARCH_BRIEF]
    data = brief.model_dump(mode="json")
    data["artifact_type"] = ArtifactType.EVIDENCE_MAP.value
    with pytest.raises((ValidationError, ValueError)):
        ResearchArtifact.model_validate(data)
    with pytest.raises(SupportCatalogError) as caught:
        reject_out_of_range_pointer(1, "/claims/4")
    assert caught.value.code == "EVIDENCE_REFERENCE_INVALID"


def test_catalog_pointers_stay_inside_generated_collections():
    case = make_support_case("evidence-map-only")
    for entry in case.catalog.entries:
        artifact_ref = entry.origin.artifact
        if artifact_ref is None:
            continue
        artifact = case.artifacts[artifact_ref.artifact_type]
        pointer = entry.origin.pointer
        if pointer.startswith("/claims/"):
            assert int(pointer.split("/")[2]) < len(artifact.claims)


def test_old_method_assessment_snapshot_projects_without_rewrite():
    from mo_api.models.research_artifact import (
        ComparisonEvidence,
        MethodAssessment,
        MethodAssessmentPayload,
    )

    case = make_support_case("evidence-map-only")
    method = case.artifacts[ArtifactType.METHOD_ASSESSMENT]
    old_method = MethodAssessment(
        method_id="m-old",
        name="local-method",
        conceptual_contribution="idea",
        empirical_support="notes",
        implementation_maturity="library",
        reproducibility="static",
        transferability="unknown",
        comparison_evidence=[
            ComparisonEvidence(
                criterion="quality",
                assessment="noted",
                evidence_ids=["ev-local-1"],
            )
        ],
    )
    updated = dict(case.artifacts)
    updated[ArtifactType.METHOD_ASSESSMENT] = method.model_copy(
        update={
            "payload": MethodAssessmentPayload(methods=[old_method]),
            "claims": [],
        }
    )
    before = {
        kind: artifact.model_dump(mode="json") for kind, artifact in updated.items()
    }
    catalog = project_v1_catalog(case.contract, updated, case.context.evidence_items)
    assert {
        kind: artifact.model_dump(mode="json") for kind, artifact in updated.items()
    } == before
    assert catalog.entries
    assert not any(
        entry.criterion_id == "quality" and entry.label is not None and entry.label.value == "inference"
        for entry in catalog.entries
    )


def test_criterion_change_rewrites_comparison_consumers_only():
    from types import SimpleNamespace

    from mo_api.services.report_support_dependencies import plan_targeted_regeneration

    entries = (
        SimpleNamespace(support_id="cmp", criterion_id="documentation"),
        SimpleNamespace(support_id="other", criterion_id=None),
    )
    unrelated = plan_targeted_regeneration(
        target_section="conclusion",
        feedback_category="accuracy",
        changed_support_ids=("other",),
        support_entries=entries,
    )
    assert "method_comparison" not in unrelated["rewrite_sections"]
    compared = plan_targeted_regeneration(
        target_section="conclusion",
        feedback_category="accuracy",
        changed_support_ids=("cmp",),
        support_entries=entries,
    )
    assert set(compared["rewrite_sections"]) >= {
        "method_comparison",
        "conclusion",
        "decision_path",
    }


def test_one_sided_contradiction_records_a_gap():
    case = make_support_case("contradiction-both-sides")
    evidence_map = case.artifacts[ArtifactType.EVIDENCE_MAP]
    contradiction = evidence_map.payload.contradictions[0].model_copy(
        update={
            "right": evidence_map.payload.contradictions[0].right.model_copy(
                update={"evidence_ids": ["ev-missing"]}
            )
        }
    )
    payload = evidence_map.payload.model_copy(update={"contradictions": [contradiction]})
    updated = dict(case.artifacts)
    updated[ArtifactType.EVIDENCE_MAP] = evidence_map.model_copy(update={"payload": payload})
    catalog = build_support_catalog(
        case.contract, updated, case.context.evidence_items
    )
    assert any(entry.kind == "gap" and entry.origin.pointer.endswith("/missing") for entry in catalog.entries)
