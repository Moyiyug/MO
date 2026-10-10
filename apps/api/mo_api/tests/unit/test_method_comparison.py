from datetime import datetime, timezone

import pytest

from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
    cell_claim_key,
    comparability,
    comparable_pair,
    reproduction_difficulty,
)
from mo_api.models.repo import RepoCard
from mo_api.models.repo_discovery import RepoCandidate
from mo_api.models.reproducibility import ReproducibilityScore
from mo_api.services.method_comparison_prefill import build_prefill


def _metric(col, v, ds="imagenet", hw=None, by="original_authors"):
    return ComparisonCell(column=col, value=v, status="filled", source="model", evidence_ids=["e1"],
        conditions=MeasurementConditions(metric="top-1", unit="%", dataset=ds, hardware=hw, measured_by=by))


def _table(*rows):
    t = MethodComparisonTable(rows=list(rows)); t.comparability = comparability(t); return t


def test_same_conditions_comparable():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy","83%", ds="ImageNet")]))
    assert t.comparability[0].comparable and comparable_pair(t, "metric_accuracy", "a", "b")


def test_different_dataset_not_comparable():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy","83%", ds="cifar10")]))
    assert not t.comparability[0].comparable and not comparable_pair(t, "metric_accuracy", "a", "b")


def test_speed_needs_hardware_and_known_measurer():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_speed","30ms", hw="A100")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_speed","20ms")]),
               ComparisonRow(method_id="c", name="C", cells=[_metric("metric_speed","25ms", hw="A100", by="unknown")]))
    n = t.comparability[0]
    assert not n.comparable and n.groups == [["a"], ["b"], ["c"]]


def test_single_filled_column_has_no_note():
    t = _table(ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")]))
    assert t.comparability == []


def test_model_cell_requires_evidence_and_conditions():
    with pytest.raises(ValueError):
        ComparisonCell(column="core_idea", value="x", status="filled", source="model")
    with pytest.raises(ValueError):
        ComparisonCell(column="metric_accuracy", value="85%", status="filled", source="model", evidence_ids=["e"])
    ComparisonCell(column="metric_accuracy", status="not_reported", source="model")


def test_difficulty_and_claim_key():
    assert [reproduction_difficulty(x) for x in (None, 0.8, 0.5, 0.1)] == ["未评估","较易","中等","较难"]
    r = ComparisonRow(method_id="a", name="A", cells=[_metric("metric_accuracy","85%")])
    k = cell_claim_key(r, r.cells[0]); assert k.startswith("method_comparison:cell:") and k == cell_claim_key(r, r.cells[0])


def test_prefill_server_cells():
    card = RepoCard(id="c1", task_id="t", repo_url="https://github.com/o/a", repo_name="o/a", summary="s", license="MIT", evidence_ids=["ev1"])
    card2 = RepoCard(id="c2", task_id="t", repo_url="https://github.com/o/b", repo_name="o/b", summary="s")
    score = ReproducibilityScore(repo_url=card.repo_url, repo_name="o/a", overall_score=0.55, evidence_ids=["ev2"], missing_info=["无 GPU 说明"])
    cand = RepoCandidate(repo_url="https://github.com/o/a/", repo_name="o/a", stars=1200, pushed_at="2026-09-01T00:00:00Z")
    t = build_prefill([card, card2], [score], [cand], now=datetime(2026, 10, 10, tzinfo=timezone.utc))
    a, b = t.rows
    assert a.cell("code_availability").value == "有开源代码（MIT）"
    assert a.cell("maintenance_activity").value.startswith("活跃（最近提交 2026-09-01，★1200")
    assert a.cell("reproducibility").value.startswith("中等") and a.cell("reproducibility").evidence_ids == ["ev2"]
    assert b.cell("code_availability").status == "gap" and b.cell("maintenance_activity").status == "not_reported"
    assert b.cell("reproducibility").status == "not_reported"
