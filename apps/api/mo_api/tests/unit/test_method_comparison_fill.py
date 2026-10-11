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
