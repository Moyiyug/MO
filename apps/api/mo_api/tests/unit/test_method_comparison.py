from datetime import datetime, timezone

import pytest

from mo_api.models.method_comparison import (
    ComparisonCell,
    ComparisonRow,
    MeasurementConditions,
    MethodComparisonTable,
    ScenarioRecommendation,
    cell_claim_key,
    comparability,
    comparable_pair,
    reproduction_difficulty,
)
from mo_api.models.repo import RepoCard
from mo_api.models.repo_discovery import RepoCandidate
from mo_api.models.reproducibility import ReproducibilityScore
from mo_api.services.method_comparison_fill import TableFillResponse, materialize_table
from mo_api.services.method_comparison_prefill import build_prefill
from mo_api.services.method_comparison_render import render_comparison_markdown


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


PREFILL = MethodComparisonTable(rows=[
    ComparisonRow(method_id="a", name="A", cells=[ComparisonCell(column="code_availability", value="有", status="filled", source="server", evidence_ids=["ea"])]),
    ComparisonRow(method_id="b", name="B", cells=[]),
])
REF = {"E1": "e1", "E2": "e2"}
NUM = {("85.2", "%"): {"e1"}, ("83", "%"): {"e2"}}
COND = {"metric": "top-1", "unit": "%", "dataset": "ImageNet", "measured_by": "original_authors"}

def _fill(**kw):
    return TableFillResponse.model_validate(kw)

def test_fill_validates_numbers_and_refs():
    t, issues = materialize_table(PREFILL, _fill(cells=[
        {"row_index": 0, "column": "metric_accuracy", "value": "85.2%", "evidence_refs": ["E1"], "conditions": COND},
        {"row_index": 1, "column": "metric_accuracy", "value": "90%", "evidence_refs": ["E2"], "conditions": COND},
        {"row_index": 1, "column": "core_idea", "value": "x", "evidence_refs": ["E9"]},
        {"row_index": 0, "column": "code_availability", "value": "无", "evidence_refs": ["E1"]},
    ]), ref_to_id=REF, numeric=NUM)
    a, b = t.rows
    assert a.cell("metric_accuracy").status == "filled" and a.cell("metric_accuracy").evidence_ids == ["e1"]
    assert b.cell("metric_accuracy").status == "gap" and b.cell("core_idea").status == "gap"
    assert a.cell("code_availability").value == "有"  # server cell not overridden
    assert [c.column for c in a.cells] == list(PREFILL.columns)
    assert set(issues) == {"METHOD_TABLE_NUMBER_UNSUPPORTED", "METHOD_TABLE_UNKNOWN_EVIDENCE_REF",
                           "METHOD_TABLE_CELL_UNSUPPORTED", "METHOD_TABLE_SERVER_CELL_OVERRIDE"}

def test_scenario_on_incomparable_metric_is_dropped():
    cond_b = {**COND, "dataset": "CIFAR-10"}
    t, issues = materialize_table(PREFILL, _fill(
        cells=[{"row_index": 0, "column": "metric_accuracy", "value": "85.2%", "evidence_refs": ["E1"], "conditions": COND},
               {"row_index": 1, "column": "metric_accuracy", "value": "83%", "evidence_refs": ["E2"], "conditions": cond_b}],
        scenarios=[{"scenario": "追求精度", "row_indexes": [0], "basis_columns": ["metric_accuracy"], "rationale": "A 更准", "evidence_refs": ["E1"]},
                   {"scenario": "需要开源", "row_indexes": [0], "basis_columns": ["metric_accuracy", "code_availability"], "rationale": "A 有代码", "evidence_refs": ["E1"]}],
        conflicts=[{"topic": "精度差异", "left_refs": ["E1"], "right_refs": ["E2"], "condition_difference": "数据集不同"}],
    ), ref_to_id=REF, numeric=NUM)
    assert [s.scenario for s in t.scenarios] == ["需要开源"] and t.scenarios[0].basis_columns == ["code_availability"]
    assert "METHOD_TABLE_SCENARIO_INCOMPARABLE" in issues and "METHOD_TABLE_SCENARIO_DROPPED" in issues
    assert len(t.conflicts) == 1


def test_render_marks_not_comparable_and_escapes():
    t = _table(ComparisonRow(method_id="a", name="A|x", cells=[_metric("metric_accuracy","85%")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy","83%", ds="cifar10")]))
    md = render_comparison_markdown(t, reader_ref={"e1": "E1"})
    assert md.splitlines()[0].startswith("| 方法 | 核心思路 |")
    assert "A\\|x" in md and "⚠ 不可直接比较" in md and "[E1]" in md
    assert "证据不足" in md  # missing core_idea cell
    assert "**可比性说明**" in md

def test_render_empty():
    assert "暂无" in render_comparison_markdown(MethodComparisonTable(), reader_ref={})


def test_render_escapes_pipes_once_when_safe_already_escapes_them():
    def gfm_safe(value: str) -> str:
        return value.replace("|", "\\|")

    table = _table(ComparisonRow(
        method_id="a",
        name="A|x",
        cells=[_metric("metric_accuracy", "85%")],
    ), ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy", "80%")]))
    table.scenarios = [ScenarioRecommendation(
        scenario="需要开源",
        method_ids=["a"],
        basis_columns=["code_availability"],
        rationale="有代码",
        evidence_ids=["e1"],
    )]
    md = render_comparison_markdown(table, reader_ref={"e1": "E1"}, safe=gfm_safe)
    assert "A\\|x" in md
    assert "A\\\\|x" not in md
    assert "：A\\|x。" in md


ANN = MethodComparisonTable(rows=[
    ComparisonRow(method_id="nmslib/hnswlib", name="hnswlib", cells=[]),
    ComparisonRow(method_id="spotify/annoy", name="annoy", cells=[]),
])
ANN_COND = {"metric": "recall@10", "unit": "", "dataset": "sift-128-euclidean", "measured_by": "third_party"}
LUCENE = ("ann-benchmarks results for HNSW search [LUCENE-9937] sift-128-euclidean Parameters: M=16 "
          "LuceneVectorsOnly() 1.000 6.764 LuceneHnsw(n_cands=10) 0.603 7736.968 LuceneHnsw(n_cands=100) 0.953 2237.429")
BERN = "On glove-100 annoy reaches recall 0.92 at 1000 queries per second; hnswlib is the fastest."


def _ann_fill(value, ref, row=0):
    return _fill(cells=[{"row_index": row, "column": "metric_accuracy", "value": value,
                         "evidence_refs": [ref], "conditions": ANN_COND}])


def test_lucene_hnsw_number_is_not_attributed_to_hnswlib():
    t, issues = materialize_table(ANN, _ann_fill("0.953", "E1"), ref_to_id={"E1": "lucene"},
                                  numeric={("0.953", ""): {"lucene"}}, evidence_text={"lucene": LUCENE})
    cell = t.rows[0].cell("metric_accuracy")
    assert cell.status == "not_reported" and cell.value == "" and cell.evidence_ids == []
    assert "METHOD_TABLE_NUMBER_MISATTRIBUTED" in issues


def test_number_next_to_the_same_method_is_kept():
    t, issues = materialize_table(ANN, _ann_fill("0.92", "E2", row=1), ref_to_id={"E2": "bern"},
                                  numeric={("0.92", ""): {"bern"}}, evidence_text={"bern": BERN})
    cell = t.rows[1].cell("metric_accuracy")
    assert cell.status == "filled" and cell.value == "0.92" and cell.evidence_ids == ["bern"]
    assert "METHOD_TABLE_NUMBER_MISATTRIBUTED" not in issues


def test_english_cells_are_detected_and_translations_validated():
    from mo_api.services.method_comparison_fill import (
        CellTranslationResponse, apply_translations, english_cells, mostly_english,
    )

    eng = "C++ header-only HNSW implementation with Python bindings via pybind11"
    assert mostly_english(eng) and not mostly_english("基于 HNSW 图的 C++ 头文件库")
    table = MethodComparisonTable(rows=[ComparisonRow(method_id="nmslib/hnswlib", name="hnswlib", cells=[
        ComparisonCell(column="core_idea", value=eng, status="filled", source="model", evidence_ids=["e1"]),
        ComparisonCell(column="data_requirements", value="dims under 100 work best for 2 trees", status="filled", source="model", evidence_ids=["e1"]),
    ])])
    targets = english_cells(table)
    assert targets == [(0, "core_idea"), (0, "data_requirements")]
    out = apply_translations(table, targets, CellTranslationResponse.model_validate({"items": [
        {"index": 0, "text": "仅头文件的 C++ HNSW 实现，通过 pybind11 提供 Python 绑定"},
        {"index": 1, "text": "维度低于 50 时效果最好"},  # number changed -> rejected
    ]}))
    assert out.rows[0].cell("core_idea").value.startswith("仅头文件")
    assert out.rows[0].cell("data_requirements").value.startswith("dims")


def test_critical_rewrite_prompt_has_natural_hedge_examples():
    from pathlib import Path

    text = (Path(__file__).parents[2] / "prompts/reader_report/critical_claim_rewrite.v1.md").read_text(encoding="utf-8")
    assert "现有公开资料未给出" in text and "never talk about the report" in text


def test_relative_speed_from_algorithm_name_is_filled_for_hnswlib():
    text = "on Fashion-MNIST, HNSW is 2.9× faster than Annoy under Recall at T=0.95."
    fill = _fill(cells=[{"row_index": 0, "column": "metric_speed", "value": "2.9×（相对 annoy）",
                         "status": "filled", "evidence_refs": ["E1"],
                         "conditions": {"metric": "speedup", "unit": "×", "dataset": "Fashion-MNIST",
                                        "measured_by": "third_party", "setting": "T=0.95, same recall"}}])
    t, _issues = materialize_table(ANN, fill, ref_to_id={"E1": "paper"},
                                   numeric={("2.9", "×"): {"paper"}}, evidence_text={"paper": text})
    cell = t.rows[0].cell("metric_speed")
    assert cell.status == "filled" and "2.9" in cell.value
