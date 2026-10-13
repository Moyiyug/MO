from mo_api.services.mechanism.bridge import detect_binding
from mo_api.services.mechanism.entries import pick_entry
from mo_api.services.mechanism.repo_map import build_repo_map
from mo_api.services.mechanism.symbols import build_symbol_index
from mo_api.services.mechanism.trace import TraceBudget, TraceCaps, trace_path
from mo_api.tests.unit.fixtures_mechanism import FAISS_LIKE, HNSW_LIKE, LGBM_LIKE, source_for


def _caps(**overrides) -> TraceCaps:
    values = dict(max_files=18, max_functions=10, max_depth=4, max_steps=8, snippet_chars=2400)
    values.update(overrides)
    return TraceCaps(**values)


def _trace(files, phase, **cap_overrides):
    src = source_for(files)
    index = build_symbol_index(src)
    mapped = build_repo_map(index)
    kind = detect_binding(src)
    entry = pick_entry(phase, src, index, mapped, overrides=None)
    assert entry is not None
    caps = _caps(**cap_overrides)
    plan = trace_path(
        entry,
        src,
        index,
        mapped,
        kind,
        caps,
        repo_slug="repo",
        budget=TraceBudget(caps),
    )
    return plan


def test_hnsw_build_trace_reaches_native():
    plan = _trace(HNSW_LIKE, "build")
    names = [step.qualname for step in plan.steps]
    assert names[0] == "add_items"
    assert any(name.endswith("addItems") or name.endswith("addPoint") for name in names[1:])
    assert any(
        name.endswith("getRandomLevel") or name.endswith("searchBaseLayer") for name in names
    )
    assert any(loc.path == "hnswlib/hnswalg.h" for step in plan.steps for loc in step.locations)


def test_caps_produce_uncovered():
    plan = _trace(HNSW_LIKE, "build", max_functions=2)
    assert any(item.reason == "cap_functions" for item in plan.uncovered)


def test_faiss_virtual_add_unconfirmed():
    plan = _trace(FAISS_LIKE, "build")
    add_steps = [step for step in plan.steps if step.qualname.endswith("::add") or step.qualname == "add"]
    assert add_steps
    assert any(step.status == "unconfirmed" and len(step.candidates) >= 2 for step in add_steps)


def test_lgbm_train_trace_ctypes():
    plan = _trace(LGBM_LIKE, "train")
    names = [step.qualname for step in plan.steps]
    assert any(name.endswith("Booster.update") or name.endswith(".update") for name in names)
    update_at = next(i for i, name in enumerate(names) if name.endswith("update"))
    assert names[update_at + 1] == "LGBM_BoosterUpdateOneIter"
    assert names[update_at + 2] == "GBDT::TrainOneIter"
