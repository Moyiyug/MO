import pytest

from mo_api.models.method_comparison import ComparisonCell


def test_model_cell_requires_evidence_and_conditions():
    with pytest.raises(ValueError):
        ComparisonCell(column="core_idea", value="x", status="filled", source="model")
    with pytest.raises(ValueError):
        ComparisonCell(column="metric_accuracy", value="85%", status="filled", source="model", evidence_ids=["e"])
    ComparisonCell(column="metric_accuracy", status="not_reported", source="model")
