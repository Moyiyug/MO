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

    caller = d("faiss::IndexIVF::add", "faiss/IndexIVF.cpp")
    own = d("faiss::IndexIVF::insert", "faiss/IndexIVF.cpp", 40, 60)
    other = d("faiss::OperatingPoints::insert", "faiss/AutoTune.cpp", 1, 80)
    idx = SymbolIndex(definitions=[caller, own, other], references=[], by_name={"insert": [own, other]})
    src = source_for({"faiss/IndexIVF.cpp": "#include <faiss/IndexIVF.h>\n"})
    ref = Reference(name="insert", path=caller.path, line=5, enclosing=caller.qualname, receiver=None)
    ranked = resolve_call(ref, caller, idx, {"faiss/AutoTune.cpp": 9.0}, src)
    assert ranked[0] is own and not ambiguous_resolution(ref, caller, ranked, src)

    idx2 = SymbolIndex(definitions=[caller, other], references=[], by_name={"insert": [other]})
    ref2 = Reference(name="insert", path=caller.path, line=5, enclosing=caller.qualname, receiver="invlists")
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


def _cdef(q, path, lines=(1, 20)):
    from mo_api.services.mechanism.symbols import Definition

    return Definition(name=q.split("::")[-1], qualname=q, kind="method", path=path,
                      start_line=lines[0], end_line=lines[1], signature=q + "()", language="cpp")


def test_inherited_smart_ptr_member_resolves_via_registry_default():
    from mo_api.services.mechanism.symbols import Reference
    from mo_api.services.mechanism.trace import _typed_receiver_pick, ambiguous_resolution

    files = {
        "include/lib/learner.h": "class Learner { protected:\n  std::unique_ptr<Booster> gbm_;\n};\n",
        "include/lib/gbm.h": "class Booster { virtual void DoBoost() = 0; };\n",
        "src/gbm/tree.cc": "class GBTree : public Booster { void DoBoost(); };\nREGISTER_GBM(GBTree, \"gbtree\")\n",
        "src/gbm/linear.cc": "class GBLinear : public Booster { void DoBoost(); };\nREGISTER_GBM(GBLinear, \"gblinear\")\n",
        "src/learner.cc": (
            '#include "lib/learner.h"\n'
            'struct P { void decl() { DECLARE_FIELD(booster).set_default("gbtree"); } };\n'
            "void LearnerImpl::UpdateOneIter() { gbm_->DoBoost(); }\n"
        ),
    }
    src = source_for(files)
    caller = _cdef("LearnerImpl::UpdateOneIter", "src/learner.cc", (3, 3))
    ranked = [_cdef("GBLinear::DoBoost", "src/gbm/linear.cc"), _cdef("GBTree::DoBoost", "src/gbm/tree.cc")]
    ref = Reference(name="DoBoost", path="src/learner.cc", line=3, enclosing=caller.qualname, receiver="gbm_")
    assert _typed_receiver_pick(ref, caller, ranked, src).qualname == "GBTree::DoBoost"
    # Without a declared default the factory dispatch stays undecided.
    files["src/learner.cc"] = files["src/learner.cc"].replace('set_default("gbtree")', 'describe("x")')
    src2 = source_for(files)
    assert _typed_receiver_pick(ref, caller, ranked, src2) is None
    assert ambiguous_resolution(ref, caller, ranked, src2)


_TPL_LIB = (
    "template<typename S, typename Distance, class Policy>\n"
    "class Index {\n"
    "public:\n"
    "  typedef Distance D;\n"
    "  void build() {\n"
    "    Policy::template build<S>(this);\n"
    "    D::create_split(this);\n"
    "  }\n"
    "};\n"
)


def _tpl_files(module: str) -> dict[str, str]:
    return {
        "src/lib.h": _TPL_LIB,
        "setup.py": "args += ['-DMULTI_BUILD']\n",
        "src/module.cc": "static PyMethodDef methods[] = {};\n" + module,
        "src/gomodule.h": "x = new Index<int, Euclid, SinglePolicy>(f);\n",
    }


def test_template_dispatch_from_instantiation_sites():
    from mo_api.services.mechanism.symbols import Reference
    from mo_api.services.mechanism.trace import template_dispatch

    module = (
        "#ifdef MULTI_BUILD\n  typedef MultiPolicy BuildPolicy;\n#else\n  typedef SinglePolicy BuildPolicy;\n#endif\n"
        "a = new Index<int, Angular, BuildPolicy>(f);\n"
        "b = new Index<int, Angular, BuildPolicy>(f);\n"
        "c = new Index<int, Euclid, BuildPolicy>(f);\n"
    )
    src = source_for(_tpl_files(module))
    caller = _cdef("Index::build", "src/lib.h", (5, 8))
    policy = Reference(name="build", path="src/lib.h", line=6, enclosing=caller.qualname, receiver=None)
    split = Reference(name="create_split", path="src/lib.h", line=7, enclosing=caller.qualname, receiver=None)
    # Only the Python extension's sites count, and the build config enables MULTI_BUILD.
    assert template_dispatch(policy, caller, src) == ["MultiPolicy"]
    # Two metrics instantiated: both stay candidates, the more common one first.
    assert template_dispatch(split, caller, src) == ["Angular", "Euclid"]
    # A call not qualified by a template parameter is not template dispatch.
    plain = Reference(name="build", path="src/lib.h", line=5, enclosing=caller.qualname, receiver=None)
    assert template_dispatch(plain, caller, src) is None
    # Macro not defined by the build: the #else branch.
    files = _tpl_files(module)
    files["setup.py"] = "args = []\n"
    assert template_dispatch(policy, caller, source_for(files)) == ["SinglePolicy"]


import pytest


@pytest.mark.parametrize("max_functions", [10, 4])
def test_template_dispatch_in_trace_confirms_single_and_flags_multi(max_functions):
    files = _tpl_files(
        "#ifdef MULTI_BUILD\n  typedef MultiPolicy BuildPolicy;\n#else\n  typedef SinglePolicy BuildPolicy;\n#endif\n"
        "a = new Index<int, Angular, BuildPolicy>(f);\n"
        "c = new Index<int, Euclid, BuildPolicy>(f);\n"
    )
    files["src/lib.h"] += (
        "class MultiPolicy {\npublic:\n  static void build(void* p) {\n    int a = 1;\n    int b = 2;\n    run(p);\n  }\n};\n"
        "class SinglePolicy {\npublic:\n  static void build(void* p) {\n    int a = 1;\n    int b = 2;\n    run(p);\n  }\n};\n"
        "class Angular {\npublic:\n  static void create_split(void* n) {\n    int a = 1;\n    int b = 2;\n    two_means(n);\n  }\n};\n"
        "class Euclid {\npublic:\n  static void create_split(void* n) {\n    int a = 1;\n    int b = 2;\n    two_means(n);\n  }\n};\n"
        "void two_means(void* n) {\n  int a = 1;\n  int b = 2;\n  int c = 3;\n  int d = 4;\n}\n"
    )
    from mo_api.services.mechanism.symbols import build_symbol_index
    from mo_api.services.mechanism.repo_map import build_repo_map
    from mo_api.services.mechanism.entries import EntryPoint

    src = source_for(files)
    index = build_symbol_index(src)
    mapped = build_repo_map(index)
    entry_def = next(d for d in index.by_name["build"] if d.qualname == "Index::build")
    # 4 functions: the policy hand-off and the split chain must still reach two_means.
    caps = _caps(max_functions=max_functions)
    entry = EntryPoint(phase="build", definition=entry_def, reason="override")
    plan = trace_path(entry, src, index, mapped, "cpython", caps, repo_slug="r", budget=TraceBudget(caps))
    by = {s.qualname: s for s in plan.steps}
    assert by["MultiPolicy::build"].status == "confirmed"
    assert "SinglePolicy::build" not in by
    assert by["Angular::create_split"].status == "unconfirmed"
    assert by["Angular::create_split"].candidates[:2] == ["Angular::create_split", "Euclid::create_split"]
    assert "two_means" in by


def test_tight_budget_follows_core_callee_down():
    from mo_api.services.mechanism.trace import TraceBudget as TB

    caps = _caps(max_functions=4)
    b = TB(caps)
    b.functions_traced = 1
    assert b.room() == 3
    b.start_path(2)
    assert b.room() == 2


def test_statement_end_line_spans_binding_registration():
    from mo_api.services.mechanism.source import statement_end_line

    text = 'm.def("x", &f);\n    .def("add_items",\n        &Index::addItems,\n        py::arg("data"),\n        py::arg("k") = 1)\n    .def("y", &g);\n'
    offset = text.index('.def("add_items"')
    assert statement_end_line(text, offset) == 5
    assert statement_end_line("no parens here", 0) == 1


def test_setup_and_config_calls_are_not_mechanism_steps():
    from mo_api.services.mechanism.trace import _PLUMBING_NAME, _PY_SETUP_NAME

    for name in ("Configure", "InitializeModel", "LGBM_BoosterValidateFeatureNames", "ValidateDMatrix"):
        assert _PLUMBING_NAME.search(name), name
    for name in ("Train", "DoBoost", "checkpoint", "validate", "two_means"):
        assert not _PLUMBING_NAME.search(name), name
    assert _PY_SETUP_NAME.match("add_valid") and _PY_SETUP_NAME.match("_update_params")
    assert not _PY_SETUP_NAME.match("update")


def test_untyped_call_result_receiver_is_not_attached_as_step():
    files = {
        "src/io.h": "class MMAPFile { char* Data(); };\nclass Other { char* Data(); };\n",
        "src/io.cc": (
            '#include "io.h"\n'
            "char* MMAPFile::Data() {\n  int a = 1;\n  int b = 2;\n  int c = 3;\n  return 0;\n}\n"
            "char* Other::Data() {\n  int a = 1;\n  int b = 2;\n  int c = 3;\n  return 0;\n}\n"
        ),
        "src/learner.cc": (
            '#include "io.h"\n'
            "void Learner::Step() {\n  auto g = gpair_.Grad()->Data();\n  int a = 1;\n  int b = 2;\n}\n"
        ),
    }
    from mo_api.services.mechanism.entries import EntryPoint

    src = source_for(files)
    index = build_symbol_index(src)
    mapped = build_repo_map(index)
    entry_def = next(d for d in index.by_name["Step"] if d.qualname == "Learner::Step")
    caps = _caps()
    plan = trace_path(EntryPoint(phase="train", definition=entry_def, reason="override"), src, index, mapped,
                      "cpython", caps, repo_slug="r", budget=TraceBudget(caps))
    assert [s.qualname for s in plan.steps] == ["Learner::Step"]


def _indexed_trace(files):
    src = source_for(files)
    index = build_symbol_index(src)
    return src, index, build_repo_map(index)
