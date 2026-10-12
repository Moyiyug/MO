from dataclasses import replace

from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    ConflictExplanation,
    MeasurementConditions,
    MethodComparisonTable,
    ScenarioRecommendation,
)
from mo_api.services.evidence_ledger import summarize
from mo_api.services.method_comparison_ledger import table_claims


def _cell(column, value="", *, status="filled", source="model", evidence=(), dataset="imagenet"):
    conditions = None
    if column.startswith("metric_") and status == "filled":
        conditions = MeasurementConditions(
            metric="top-1", unit="%", dataset=dataset, measured_by="original_authors",
        )
    return ComparisonCell(
        column=column, value=value, status=status, source=source,
        evidence_ids=list(evidence), conditions=conditions,
    )


def _two_row_table():
    return MethodComparisonTable(rows=[
        ComparisonRow(method_id="a", name="A", cells=[
            _cell("metric_accuracy", "85%", evidence=["e1"]),
            _cell("core_idea", "检索后生成", evidence=["e2"]),
            _cell("code_availability", "有", source="server"),
        ]),
        ComparisonRow(method_id="b", name="B", cells=[
            _cell("metric_accuracy", status="not_reported"),
            _cell("core_idea", status="gap"),
        ]),
    ])


def test_model_cells_become_claims_and_server_or_unreported_do_not():
    claims, links = table_claims(_two_row_table())
    assert len(claims) == 3
    by_kind = {(c.kind, c.criticality, c.text.startswith("A"), "未填" in c.text) for c in claims}
    accuracy = next(c for c in claims if c.criticality == "critical")
    assert accuracy.kind == "table_cell"
    assert "85%" in accuracy.text
    idea = next(c for c in claims if "检索后生成" in c.text)
    assert idea.criticality == "non_critical" and idea.kind == "table_cell"
    gap = next(c for c in claims if "未填" in c.text and c.text.startswith("B"))
    assert gap.criticality == "non_critical" and gap.kind == "table_cell"
    assert not any(l.claim_key == gap.claim_key for l in links)
    assert {l.evidence_id for l in links if l.claim_key == accuracy.claim_key} == {"e1"}
    assert {l.evidence_id for l in links if l.claim_key == idea.claim_key} == {"e2"}
    assert all(l.relationship == "support" and l.stance == "unverified" for l in links)
    assert all(l.origin == "method_table" and l.support_claim_id == l.claim_key for l in links)
    assert "有" not in " ".join(c.text for c in claims)
    assert not any("B 的精度指标" in c.text for c in claims)
    assert len(by_kind) == 3


def test_scenario_is_critical_and_conflict_links_both_sides():
    table = MethodComparisonTable(
        rows=[ComparisonRow(method_id="a", name="A", cells=[_cell("core_idea", status="not_reported")])],
        scenarios=[ScenarioRecommendation(
            scenario="小样本", method_ids=["a"], basis_columns=["core_idea"],
            rationale="先做小规模验证", evidence_ids=["e-scene"],
        )],
        conflicts=[ConflictExplanation(
            topic="精度差异", method_ids=["a"], left_evidence_ids=["e-left"],
            right_evidence_ids=["e-right"], condition_difference="数据集不同",
        )],
    )
    claims, links = table_claims(table)
    scenario = next(c for c in claims if c.kind == "table_scenario")
    conflict = next(c for c in claims if c.kind == "table_conflict")
    assert scenario.criticality == "critical"
    assert conflict.criticality == "non_critical"
    assert {l.evidence_id for l in links if l.claim_key == conflict.claim_key} == {"e-left", "e-right"}
    assert not any(c.kind == "table_cell" for c in claims)


def test_claim_keys_are_stable_and_unique():
    first, _ = table_claims(_two_row_table())
    second, _ = table_claims(_two_row_table())
    keys = [c.claim_key for c in first]
    assert keys == [c.claim_key for c in second]
    assert len(keys) == len(set(keys))


def test_unsupported_gap_counts_as_non_critical_insufficient():
    claims, links = table_claims(_two_row_table())
    accuracy = next(c for c in claims if c.criticality == "critical")
    gap = next(c for c in claims if not any(l.claim_key == c.claim_key for l in links))
    judged = [
        replace(link, stance="supports") if link.claim_key == accuracy.claim_key else link
        for link in links
    ]
    verdicts, summary = summarize(claims, judged)
    assert verdicts[accuracy.claim_key] == "supported"
    assert verdicts[gap.claim_key] == "insufficient"
    assert gap.criticality == "non_critical"
    assert summary.verdicts["insufficient"] >= 1
    assert summary.critical_verdicts["insufficient"] == 0
    assert summary.level == "reader_ready_with_gaps"


def test_non_critical_table_gap_counts_in_the_publication_ratio():
    from mo_api.services.evidence_gate import decide_publication

    claims, links = table_claims(_two_row_table())
    gap = next(c for c in claims if not any(link.claim_key == c.claim_key for link in links))
    assert gap.criticality == "non_critical"
    verdicts = {claim.claim_key: "supported" for claim in claims}
    verdicts[gap.claim_key] = "insufficient"
    blocked = decide_publication([], claims, verdicts, allow_gaps=True, max_gap_ratio=0.30)
    assert blocked.reasons == ("EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED",)
    assert [item["claim_key"] for item in blocked.gaps] == [gap.claim_key]
    published = decide_publication([], claims, verdicts, allow_gaps=True, max_gap_ratio=0.40)
    assert (published.publish, published.level) == (True, "reader_ready_with_gaps")
    assert [item["claim_key"] for item in published.gaps] == [gap.claim_key]
