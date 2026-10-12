from __future__ import annotations

from types import SimpleNamespace

from mo_api.services.critical_claim_rewrite import (
    CriticalRewriteResponse,
    acceptable,
    rewrite_targets,
)

EVIDENCE = ["LuceneHnsw(n_cands=100) 0.953 2237.429 on sift-128-euclidean"]


def _claim(key, criticality="critical", kind="claim"):
    return SimpleNamespace(claim_key=key, criticality=criticality, kind=kind, section_key="conclusion", text=key)


def test_targets_are_critical_unsupported_narrative_claims_only():
    claims = [_claim("a"), _claim("b"), _claim("c", criticality="non_critical"), _claim("d", kind="table_scenario"), _claim("e")]
    verdicts = {"a": "insufficient", "b": "supported", "c": "insufficient", "d": "contradicted", "e": "contradicted"}
    assert [c.claim_key for c in rewrite_targets(claims, verdicts)] == ["a", "e"]


def test_rewrite_may_not_invent_numbers_or_add_sentences():
    old = "hnswlib 召回率达 0.953。"
    assert not acceptable(old, "hnswlib 召回率达 0.99。", EVIDENCE)
    assert not acceptable(old, "现有资料未报告。另外它很快。", EVIDENCE)
    assert not acceptable(old, old, EVIDENCE)
    assert acceptable(old, "现有资料未报告 hnswlib 在 sift-128 上的召回率。", EVIDENCE)


def test_response_actions_are_closed():
    parsed = CriticalRewriteResponse.model_validate({"items": [{"index": 0, "action": "not_reported", "text": "现有资料未报告。"}]})
    assert parsed.items[0].action == "not_reported"


def test_unsupported_critical_table_claims_are_demoted_not_loosened():
    from mo_api.models.method_comparison import (
        ComparisonCell, ComparisonRow, MeasurementConditions, MethodComparisonTable, ScenarioRecommendation,
    )
    from mo_api.services.critical_claim_rewrite import demote_table
    from mo_api.services.method_comparison_ledger import table_claims

    cond = MeasurementConditions(metric="recall", unit="%", dataset="sift", measured_by="third_party")
    table = MethodComparisonTable(rows=[ComparisonRow(method_id="spotify/annoy", name="annoy", cells=[
        ComparisonCell(column="metric_accuracy", value="81.7%", status="filled", source="model",
                       evidence_ids=["e7"], conditions=cond),
    ])], scenarios=[ScenarioRecommendation(scenario="低维", method_ids=["spotify/annoy"], basis_columns=["metric_accuracy"],
                                       rationale="更准", evidence_ids=["e7"])])
    claims, _ = table_claims(table)
    verdicts = {c.claim_key: "contradicted" for c in claims}
    out, changes = demote_table(table, claims, verdicts)
    assert changes == 2
    cell = out.rows[0].cell("metric_accuracy")
    assert cell.status == "not_reported" and cell.value == "" and cell.evidence_ids == []
    assert out.scenarios == []
    assert table_claims(out)[0] == []  # nothing critical left unsupported


def test_source_attributed_critical_sentences_are_targets_too():
    from mo_api.services.critical_claim_rewrite import rewrite_targets
    from types import SimpleNamespace as N

    claims = [N(claim_key="a", criticality="critical", kind="source_attributed_claim", text="x"),
              N(claim_key="b", criticality="critical", kind="table_cell", text="y")]
    assert [c.claim_key for c in rewrite_targets(claims, {"a": "insufficient", "b": "insufficient"})] == ["a"]
