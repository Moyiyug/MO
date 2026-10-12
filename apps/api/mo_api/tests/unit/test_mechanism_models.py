import pytest
from mo_api.config import Settings
from mo_api.models.mechanism import CodeLocation, MechanismEdge, MechanismPath, MechanismStep

def _loc(a=1, b=3):
    return CodeLocation(path="hnswlib/hnswalg.h", start_line=a, end_line=b, symbol="addPoint", language="cpp")

def _step(i):
    return MechanismStep(step_id=f"r:build:{i}", order=i, phase="build", title="t", what="w", locations=[_loc()], status="confirmed")

def test_location_order_and_locator():
    assert _loc(10, 42).locator == "hnswlib/hnswalg.h#L10-L42"
    with pytest.raises(ValueError):
        _loc(5, 4)

def test_step_needs_location():
    with pytest.raises(ValueError):
        MechanismStep(step_id="x", order=1, phase="build", title="t", what="w", locations=[], status="confirmed")

def test_edges_must_reference_steps():
    MechanismPath(path_id="build", phase="build", title="t", entry=_loc(), steps=[_step(1), _step(2)],
                  edges=[MechanismEdge(source="r:build:1", target="r:build:2")])
    with pytest.raises(ValueError):
        MechanismPath(path_id="build", phase="build", title="t", entry=_loc(), steps=[_step(1)],
                      edges=[MechanismEdge(source="r:build:1", target="nope")])

def test_settings_default_off():
    s = Settings(_env_file=None)
    assert s.mechanism_explainer is False and s.mechanism_max_calls == 6 and s.mechanism_max_files == 18
