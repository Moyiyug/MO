"""Table-fill cells tolerate the value shapes DeepSeek returned in the 2026-10-11 live run."""

from __future__ import annotations

from mo_api.services.method_comparison_fill import TableFillCell, TableFillResponse


def test_null_value_becomes_empty_for_not_reported_cells():
    cell = TableFillCell.model_validate(
        {"row_index": 1, "column": "metric_speed", "value": None, "status": "not_reported"}
    )
    assert cell.value == ""


def test_numeric_value_is_kept_as_text():
    cell = TableFillCell.model_validate({"row_index": 0, "column": "metric_accuracy", "value": 0.97})
    assert cell.value == "0.97"


def test_long_value_is_truncated_to_the_cell_limit():
    cell = TableFillCell.model_validate({"row_index": 0, "column": "core_idea", "value": "长" * 260})
    assert len(cell.value) == 200
    assert cell.value.endswith("…")


def test_live_shaped_response_parses():
    raw = (
        '{"type":"json_object","cells":['
        '{"row_index":0,"column":"core_idea","value":"' + "模块化库" * 60 + '","status":"filled",'
        '"evidence_refs":["E01"],"conditions":null},'
        '{"row_index":1,"column":"metric_speed","value":null,"status":"not_reported",'
        '"evidence_refs":[],"conditions":null}]}'
    )
    response = TableFillResponse.model_validate_json(raw)
    assert [cell.value == "" for cell in response.cells] == [False, True]


def test_reference_library_is_attributed_by_algorithm_word() -> None:
    from types import SimpleNamespace

    from mo_api.services.method_comparison_fill import numbers_attributed

    row = SimpleNamespace(name="hnswlib", method_id="nmslib/hnswlib")
    text = {"e": "on Fashion-MNIST, HNSW is 2.9× faster than Annoy under Recall"}
    assert numbers_attributed("2.9×（相对 annoy）", row, ["e"], text)
    lucene = {"e": "LuceneHnsw reaches recall 0.953"}
    assert not numbers_attributed("0.953", row, ["e"], lucene)


def test_truncated_slot_answer_keeps_a_complete_last_sentence() -> None:
    from mo_api.models.reader_report import SlotVerbalization

    v = SlotVerbalization.model_validate({"paragraphs": [{"sentences": [{"text": "A 完整。"}, {"text": "B 也完整。"}]}]})
    v.drop_tail()
    assert [s.text for s in v.paragraphs[0].sentences] == ["A 完整。", "B 也完整。"]
    v = SlotVerbalization.model_validate({"paragraphs": [{"sentences": [{"text": "A 完整。"}, {"text": "B 被截"}]}]})
    v.drop_tail()
    assert [s.text for s in v.paragraphs[0].sentences] == ["A 完整。"]


def test_relative_speed_is_extracted_from_real_arxiv_excerpt():
    from mo_api.models.method_comparison import ComparisonRow, MethodComparisonTable
    from mo_api.services.method_comparison_fill import relative_speed_cells

    text = ("cross-algorithm differences can widen or narrow. At T=0.95T=0.95, SymphonyQG is 3.1×3.1\\times faster "
            "than HNSW on MNIST under Recall but 6.9×6.9\\times faster under 1/Ratio1/\\text{Ratio}; on Fashion-MNIST, "
            "HNSW is 2.9×2.9\\times faster than Annoy under Recall but only 1.4×1.4\\times faster under 1/Ratio")
    cols = ["core_idea", "metric_accuracy", "metric_speed", "metric_memory", "data_requirements"]
    rows = [ComparisonRow(method_id="spotify/annoy", name="annoy", cells=[]),
            ComparisonRow(method_id="nmslib/hnswlib", name="hnswlib", cells=[])]
    table = MethodComparisonTable(columns=cols, rows=rows)
    out, n = relative_speed_cells(table, [("ev1", text)])
    assert n == 1
    cell = next(c for c in out.rows[1].cells if c.column == "metric_speed")
    assert cell.value == "2.9×（相对 annoy）" and cell.evidence_ids == ["ev1"]
    assert cell.conditions.dataset == "Fashion-MNIST" and cell.conditions.setting == "T=0.95"
    assert not any(c.column == "metric_speed" for c in out.rows[0].cells)  # SymphonyQG is not a row


def test_relative_speed_needs_both_names_to_be_rows():
    from mo_api.models.method_comparison import ComparisonRow, MethodComparisonTable
    from mo_api.services.method_comparison_fill import relative_speed_cells

    cols = ["metric_speed"]
    table = MethodComparisonTable(columns=cols, rows=[ComparisonRow(method_id="facebookresearch/faiss", name="faiss", cells=[]),
                                                       ComparisonRow(method_id="nmslib/hnswlib", name="hnswlib", cells=[])])
    assert relative_speed_cells(table, [("e", "ScaNN is 2.0× faster than HNSW on GloVe.")])[1] == 0


def test_invented_baseline_is_stripped():
    from mo_api.services.method_comparison_fill import strip_unsupported_baseline

    ev = ["Annoy fails on MNIST while exhibiting a 3.07x speedup on Fashion-MNIST."]
    assert strip_unsupported_baseline("3.07×（相对 hnswlib）", ev) == ("3.07×（基线未说明）", True)
    assert strip_unsupported_baseline("2.9×（相对 annoy）", ["HNSW is 2.9x faster than Annoy"])[1] is False
