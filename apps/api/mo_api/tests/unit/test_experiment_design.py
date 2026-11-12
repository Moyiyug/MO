import pytest
from pydantic import ValidationError


pytestmark = pytest.mark.pure_unit


@pytest.mark.parametrize(("values", "expected"), [
    ({"total_samples": 1797, "held_out_samples": 200, "disjoint_query_base": True,
      "planned_base_sizes": [200, 500, 1800]}, {"SAMPLE_CAPACITY_EXCEEDED"}),
    ({"total_samples": 5, "held_out_samples": 6, "disjoint_query_base": True},
     {"SAMPLE_CAPACITY_EXCEEDED"}),
    ({"total_samples": 1797, "held_out_samples": 200, "planned_base_sizes": [1800]}, set()),
    ({"planned_base_sizes": [0, -1]}, {"INVALID_BASE_SIZE"}),
    ({"evaluation_goal": "same_corpus_accuracy", "candidate_scope": "subset", "truth_scope": "full"},
     {"TRUTH_SCOPE_MISMATCH"}),
    ({"evaluation_goal": "same_corpus_accuracy", "candidate_scope": "same", "truth_scope": "same"},
     {"COMPARISON_SCOPE_UNKNOWN"}),
    ({"evaluation_goal": "same_corpus_accuracy"}, {"COMPARISON_SCOPE_UNKNOWN"}),
    ({"evaluation_goal": "corpus_coverage", "candidate_scope": "subset", "truth_scope": "full"}, set()),
    ({"claimed_single_factor": True, "varied_factors": ["size", " size ", "query", " "]},
     {"MULTIPLE_FACTORS_CHANGED"}),
    ({"claimed_single_factor": True, "varied_factors": ["size", " size ", " "]}, set()),
    ({"returned_k": 10, "truth_k": 10}, {"EQUAL_SET_SIZE_METRICS"}),
])
def test_checks_declared_conditions(values, expected):
    from mo_api.models.experiment_design import ExperimentDesign
    from mo_api.services.experiment_design import check_experiment_design

    spec = ExperimentDesign(objective="最小验证实验", **values)
    assert {issue.code for issue in check_experiment_design(spec)} == expected


@pytest.mark.parametrize("values", [
    {"planned_base_sizes": [True]},
    {"planned_base_sizes": ["1"]},
    {"planned_base_sizes": [1.0]},
    {"planned_base_sizes": [float("nan")]},
    {"planned_base_sizes": [1] * 13},
    {"candidate_scope": "a" * 501},
    {"evidence_refs": {"invented_field": ["S1.2"]}},
    {"schema_version": True},
])
def test_rejects_invalid_shapes(values):
    from mo_api.models.experiment_design import ExperimentDesign

    with pytest.raises(ValidationError):
        ExperimentDesign(objective="最小验证实验", **values)


def test_fingerprint_ignores_key_order_but_tracks_condition_changes():
    from mo_api.models.experiment_design import ExperimentDesign
    from mo_api.services.experiment_design import design_fingerprint

    design = ExperimentDesign(objective="最小验证实验", total_samples=1797, held_out_samples=200,
                              evidence_refs={"total_samples": ["S1.1"], "held_out_samples": ["S2.1"]})
    reordered = ExperimentDesign.model_validate({
        **design.model_dump(), "evidence_refs": {"held_out_samples": ["S2.1"], "total_samples": ["S1.1"]},
    })
    assert design_fingerprint(design) == design_fingerprint(reordered)
    assert design_fingerprint(design) != design_fingerprint(design.model_copy(update={"held_out_samples": 201}))
