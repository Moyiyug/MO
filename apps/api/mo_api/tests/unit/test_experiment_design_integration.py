from sqlmodel import Session

from mo_api.services.proposal_service import ProposalService
from mo_api.storage.agent_tables import ConversationTable


def test_proposal_tool_advertises_typed_design_without_bypassing_facade_repair():
    from mo_api.agents.tools.domain_tools import ProposalContractArgs

    schema = ProposalContractArgs.model_json_schema()["properties"]["experiment_design"]
    candidate = next(option for option in schema["anyOf"] if option.get("type") == "object")
    fields = candidate["properties"]
    assert {option["type"] for option in fields["claimed_single_factor"]["anyOf"]} == {"boolean", "null"}
    refs = fields["evidence_refs"]["additionalProperties"]
    assert refs["type"] == "array" and refs["items"]["type"] == "string"
    invalid = {"objective": "检查比较范围", "evidence_refs": ["S1.1"]}
    assert ProposalContractArgs(experiment_design=invalid).experiment_design == invalid


def test_unresolvable_notebook_reference_and_contract_edit(engine):
    from mo_api.models.experiment_design import ExperimentDesign

    with Session(engine) as session:
        session.add(ConversationTable(id="proposal-design", title="实验方案", status="active"))
        session.commit()
        service = ProposalService(session)
        service.create("proposal-design")
        design = ExperimentDesign(objective="检查留出容量", total_samples=1797,
                                  evidence_refs={"total_samples": ["[S99.3]"]})
        service.draft_contract("proposal-design", {"research_question": "规模影响多大？"},
                               by_user=True, experiment_design=design)
        row = service.require("proposal-design")
        review = row.state["experiment_review"]
        assert review["status"] == "needs_information"
        assert "total_samples" in review["unconfirmed_fields"]
        assert "total_samples" not in review["checked_fields"]
        assert service.contract_snapshot(row)["experiment_design"]["total_samples"] == 1797

        service.draft_contract("proposal-design", {"scope": ["只看训练子集"]}, by_user=True)
        row = service.require("proposal-design")
        assert row.state["experiment_design"]["total_samples"] == 1797
        assert row.state["experiment_review"]["issues"][0]["code"] == "DESIGN_REVIEW_STALE"


def test_source_binding_tracks_content_and_scope_requires_resolution():
    from mo_api.models.experiment_design import ExperimentDesign
    from mo_api.services.experiment_design import DesignSource, review_experiment_design

    design = ExperimentDesign(objective="同库评测", evaluation_goal="same_corpus_accuracy",
                              candidate_scope="alias", truth_scope="alias")
    source = DesignSource("data.csv", "v1", "a" * 64)
    unresolved = review_experiment_design(design, {"data.csv": source})
    assert unresolved.status == "needs_information"
    assert "COMPARISON_SCOPE_UNKNOWN" in {issue.code for issue in unresolved.issues}

    resolved = review_experiment_design(design, {"data.csv": source}, scopes={"alias": source})
    changed = review_experiment_design(design, {"data.csv": DesignSource("data.csv", "v1", "b" * 64)})
    assert resolved.status == "conditionally_consistent"
    assert unresolved.design_hash == changed.design_hash
    assert unresolved.source_binding != changed.source_binding

    other_source = DesignSource("subset.csv", "v1", "c" * 64)
    distinct = design.model_copy(update={"truth_scope": "different"})
    assert review_experiment_design(distinct, {}).status == "needs_information"
    scopes = {"alias": source, "different": other_source}
    assert review_experiment_design(distinct, scopes, scopes=scopes).status == "blocked"
    coverage = distinct.model_copy(update={"evaluation_goal": "corpus_coverage"})
    assert review_experiment_design(coverage, scopes, scopes=scopes).status == "conditionally_consistent"


def test_only_an_objective_does_not_pass_a_structured_experiment_review():
    from mo_api.models.experiment_design import ExperimentDesign
    from mo_api.services.experiment_design import design_needs_confirmation, review_experiment_design

    design = ExperimentDesign(objective="比较检索速度")
    review = review_experiment_design(design, {})
    assert review.status == "needs_information"
    assert design_needs_confirmation(design, review)


def test_proposal_review_is_stale_when_its_notebook_evidence_changes(engine):
    from mo_api.models.experiment_design import ExperimentDesign
    from mo_api.services.notebook_service import NotebookService

    with Session(engine) as session:
        cid = "proposal-source-change"
        session.add(ConversationTable(id=cid, status="active"))
        session.commit()
        service = ProposalService(session)
        service.create(cid)
        notebooks = NotebookService(session)
        first = notebooks.add_text(cid, title="规模", text='{"experiment_conditions":{"total_samples":1797}}')
        second = notebooks.add_text(cid, title="冲突规模", text='{"experiment_conditions":{"total_samples":1800}}')
        conflicting = ExperimentDesign(objective="容量", total_samples=1797,
                                       evidence_refs={"total_samples": [f"{first.ref}.1", f"{second.ref}.1"]})
        service.draft_contract(cid, {}, by_user=True, experiment_design=conflicting)
        assert "total_samples" in service.view(service.require(cid))["experiment_review"]["unconfirmed_fields"]

        known = conflicting.model_copy(update={"evidence_refs": {"total_samples": [f"{first.ref}.1"]}})
        service.draft_contract(cid, {}, by_user=True, experiment_design=known)
        assert service.view(service.require(cid))["experiment_review"]["status"] == "conditionally_consistent"
        notebooks.delete_source(cid, first.id)
        row = service.require(cid)
        assert service.view(row)["experiment_review"]["issues"][0]["code"] == "DESIGN_REVIEW_STALE"
        assert row.state["experiment_review"]["status"] == "conditionally_consistent"
