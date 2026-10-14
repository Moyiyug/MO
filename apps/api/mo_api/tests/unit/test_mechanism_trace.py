from mo_api.models.mechanism import CodeLocation
from mo_api.services.mechanism.bridge import detect_binding
from mo_api.services.mechanism.entries import pick_entry
from mo_api.services.mechanism.repo_map import build_repo_map
from mo_api.services.mechanism.symbols import build_symbol_index
from mo_api.services.mechanism.trace import (
    StepDraft,
    TraceBudget,
    TraceCaps,
    build_edges,
    merge_small_steps,
    trace_path,
)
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


def _draft(order: int, qualname: str, *, lines: int = 3, loop: bool = False, callees: list[str] | None = None):
    return StepDraft(
        step_id=f"repo:build:{order}",
        order=order,
        phase="build",
        qualname=qualname,
        locations=[CodeLocation(path="a.py", start_line=1, end_line=lines, language="python")],
        excerpt=qualname,
        callees=list(callees or []),
        params_candidates=[],
        status="confirmed",
        candidates=[],
        loop=loop,
    )


def test_merge_small_steps_and_renumber():
    steps = [
        _draft(1, "open", lines=30),
        _draft(2, "tiny", lines=4),
        _draft(3, "close", lines=20),
    ]
    merged = merge_small_steps(steps, 8)
    assert [step.qualname for step in merged] == ["open", "close"]
    assert [step.order for step in merged] == [1, 2]
    assert [step.step_id for step in merged] == ["repo:build:1", "repo:build:2"]
    assert any(loc.end_line == 4 for loc in merged[0].locations)


def test_loop_edge_created():
    steps = [
        _draft(1, "caller", lines=20, callees=["inner"]),
        _draft(2, "inner", lines=6, loop=True),
    ]
    edges = build_edges(steps)
    assert any(edge.kind == "next" and edge.target == "repo:build:2" for edge in edges)
    assert any(
        edge.kind == "loop" and edge.source == "repo:build:2" and edge.target == "repo:build:1"
        for edge in edges
    )


def test_shared_budget_across_paths():
    src = source_for(HNSW_LIKE)
    index = build_symbol_index(src)
    mapped = build_repo_map(index)
    kind = detect_binding(src)
    caps = _caps(max_files=1, max_functions=6)
    budget = TraceBudget(caps)
    plans = []
    for phase in ("build", "query"):
        entry = pick_entry(phase, src, index, mapped, overrides=None)
        assert entry is not None
        plans.append(
            trace_path(
                entry,
                src,
                index,
                mapped,
                kind,
                caps,
                repo_slug="repo",
                budget=budget,
            )
        )
    assert len(budget.files_read) <= caps.max_files
    assert budget.files_read == plans[0].files_read | plans[1].files_read


def test_same_name_resolution_prefers_owner_and_flags_unrelated():
    from mo_api.services.mechanism.symbols import Definition, Reference, SymbolIndex
    from mo_api.services.mechanism.trace import ambiguous_resolution, resolve_call

    def d(q, path, a=1, b=30):
        return Definition(name=q.rsplit("::", 1)[-1], qualname=q, kind="method", path=path,
                          start_line=a, end_line=b, signature="", language="cpp")

    caller = d("faiss::IndexIVF::reset", "faiss/IndexIVF.cpp")
    own = d("faiss::IndexIVF::clear", "faiss/IndexIVF.cpp", 40, 60)
    other = d("faiss::OperatingPoints::clear", "faiss/AutoTune.cpp", 1, 80)
    idx = SymbolIndex(definitions=[caller, own, other], references=[], by_name={"clear": [own, other]})
    src = source_for({"faiss/IndexIVF.cpp": "#include <faiss/IndexIVF.h>\n"})
    ref = Reference(name="clear", path=caller.path, line=5, enclosing=caller.qualname, receiver=None)
    ranked = resolve_call(ref, caller, idx, {"faiss/AutoTune.cpp": 9.0}, src)
    assert ranked[0] is own and not ambiguous_resolution(ref, caller, ranked, src)

    idx2 = SymbolIndex(definitions=[caller, other], references=[], by_name={"clear": [other]})
    ref2 = Reference(name="clear", path=caller.path, line=5, enclosing=caller.qualname, receiver="invlists")
    ranked2 = resolve_call(ref2, caller, idx2, {}, src)
    assert ranked2[0] is other and ambiguous_resolution(ref2, caller, ranked2, src)


def test_params_drop_self_and_cls():
    from types import SimpleNamespace

    from mo_api.services.mechanism.trace import _params

    item = SimpleNamespace(signature="def train(self, params, *args, fobj=None, **kwargs)")
    assert _params(item) == ["params", "fobj"]
    assert _params(SimpleNamespace(signature="def make(cls, dim)")) == ["dim"]


def test_typed_receiver_and_base_default_confirm():
    from mo_api.services.mechanism.symbols import Definition, Reference
    from mo_api.services.mechanism.trace import _base_default, _typed_receiver_pick, ambiguous_resolution

    files = {
        "src/algo.h": (
            "class Iface { virtual void run() = 0; };\n"
            "class Impl : public Iface { void run(); };\n"
            "class Other : public Iface { void run(); };\n"
            "class Base { };\nclass Kid : public Base { };\n"
        ),
        "src/driver.h": "class Driver { std::unique_ptr<Iface> eng_; Impl* impl_; };\n",
        "src/driver.cpp": "void Driver::go() { impl_->run(); eng_->run(); }\n",
    }
    src = source_for(files)

    def d(q, path="src/algo.cpp", lines=(1, 20)):
        return Definition(name=q.split("::")[-1], qualname=q, kind="method", path=path,
                          start_line=lines[0], end_line=lines[1], signature=q + "()", language="cpp")

    caller = d("Driver::go", "src/driver.cpp")
    ranked = [d("Other::run"), d("Impl::run")]
    ref = Reference(name="run", path="src/driver.cpp", line=1, enclosing="Driver::go", receiver="impl_")
    assert _typed_receiver_pick(ref, caller, ranked, src).qualname == "Impl::run"
    # Declared as the interface with two overrides: still undecided.
    ref2 = Reference(name="run", path="src/driver.cpp", line=1, enclosing="Driver::go", receiver="eng_")
    assert _typed_receiver_pick(ref2, caller, ranked, src) is None
    assert ambiguous_resolution(ref2, caller, ranked, src)
    # Base implementation every other candidate derives from = default path.
    assert _base_default(ref, [d("Base::fit"), d("Kid::fit")], src)
    assert not _base_default(ref, [d("Impl::run"), d("Other::run")], src)


def test_regex_fallback_skips_control_blocks_and_keeps_receivers():
    from mo_api.services.mechanism.symbols import _index_regex

    text = "bool G::Step() {\n  if (x) {\n    learner_->Train(a);\n  }\n  return true;\n}\n"
    defs, refs, _ = _index_regex("src/g.cpp", text, "cpp")
    assert [item.qualname for item in defs] == ["G::Step"]
    train = [ref for ref in refs if ref.name == "Train"][0]
    assert train.enclosing == "G::Step" and train.receiver == "learner_"
