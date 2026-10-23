"""Call-path determinism: path count and set follow the static skeleton, not the sample."""

from __future__ import annotations

from mo_api.services import notebook_callgraph as cg


def _path(title: str, entry: str) -> dict:
    return {"title": title, "nodes": [{"id": "n1", "kind": "entry", "symbol": entry}, {"id": "n2", "kind": "step", "symbol": "x"}]}


def _cand(cid: str, entry: str, chain: list[str]) -> dict:
    return {"id": cid, "entry": entry, "title": None, "origin": "static",
            "chain": [{"symbol": s, "depth": i, "file": None, "line": None, "ref": None} for i, s in enumerate(chain)]}


SKEL2 = [_cand("C1", "BaseTrainer.train", ["BaseTrainer.train", "BaseTrainer._do_train"]),
         _cand("C2", "BaseModel.predict", ["BaseModel.predict", "BaseModel._predict_once"])]


def test_off_skeleton_extra_path_is_dropped() -> None:
    graph = {"paths": [_path("训练", "BaseTrainer.train"), _path("缩放", "Instances.scale"), _path("预测", "BaseModel.predict")]}
    cg.reconcile_paths(graph, SKEL2, {})
    assert [p["title"] for p in graph["paths"]] == ["训练", "预测"]
    assert any("不在源码骨架" in i for i in graph["issues"])


def test_duplicate_entry_is_merged() -> None:
    graph = {"paths": [_path("训练", "BaseTrainer.train"), _path("训练2", "trainer.BaseTrainer.train"), _path("预测", "BaseModel.predict")]}
    cg.reconcile_paths(graph, SKEL2, {})
    assert [p["title"] for p in graph["paths"]] == ["训练", "预测"]


def test_path_inside_a_candidate_chain_maps_to_it() -> None:
    graph = {"paths": [_path("单次推理", "BaseModel._predict_once"), _path("训练", "BaseTrainer.train")]}
    cg.reconcile_paths(graph, SKEL2, {})
    assert {p["title"] for p in graph["paths"]} == {"训练", "单次推理"}


def test_skeleton_text_states_exact_count() -> None:
    text = cg.skeleton_text([*SKEL2, _cand("C3", "run", ["run", "a"]), _cand("C4", "main", ["main", "b"])])
    assert "恰好画 3 条路径，依次对应 C1、C2、C3" in text
    assert "恰好画 2 条路径" in cg.skeleton_text(SKEL2)
    assert cg.path_target(SKEL2[:1]) is None


def test_fewer_than_two_candidates_caps_at_three() -> None:
    graph = {"paths": [_path(str(i), f"f{i}") for i in range(4)]}
    cg.reconcile_paths(graph, SKEL2[:1], {})
    assert len(graph["paths"]) == 3


def test_align_guide_appends_filled_path_and_drops_off_skeleton_section() -> None:
    guide = (
        "# 导览\n\n## 路径：训练\n\n**1. `BaseTrainer.train`**（a.py:1）\n\n"
        "## 路径：缩放\n\n**1. `Instances.scale`**（b.py:2）\n\n## 小结\n\n完"
    )
    graph = {"paths": [
        {"title": "训练", "nodes": [{"symbol": "BaseTrainer.train"}]},
        {"title": "预测前向", "filled_from": "C2", "nodes": [
            {"symbol": "BaseModel.predict", "file": "t.py", "lines": [5, 5], "refs": ["S1.2"]},
            {"symbol": "BaseModel._predict_once", "file": "t.py", "lines": [9, 9], "refs": []},
        ]},
    ]}
    out = cg.align_guide(guide, graph)
    assert "Instances.scale" not in out and "## 小结" in out
    assert "## 路径：预测前向" in out and "**1. `BaseModel.predict`**（t.py:5）[S1.2]" in out
    assert [p["title"] for p in cg.markdown_paths(out)] == ["训练", "预测前向"]


def test_align_guide_keeps_guide_without_fill() -> None:
    guide = "## 路径：训练\n\n**1. `BaseTrainer.train`**（a.py:1）"
    assert cg.align_guide(guide, {"paths": [{"title": "训练", "nodes": [{"symbol": "BaseTrainer.train"}]}]}) == guide


def test_untyped_python_attribute_call_is_not_a_path_step() -> None:
    from types import SimpleNamespace as N

    from mo_api.services.mechanism.trace import _untyped_py_method

    caller = N(language="python", qualname="models.common.DetectMultiBackend.forward")
    many = [N(qualname=f"models.common.{c}.forward", kind="function") for c in ("AutoShape", "Contract", "C3")]
    assert _untyped_py_method(N(receiver="self.net", name="forward"), caller, many)
    assert not _untyped_py_method(N(receiver="self", name="forward"), caller, many)
    assert not _untyped_py_method(N(receiver="self.net", name="forward"), caller, many[:1])


def test_python_setup_helpers_count_as_plumbing() -> None:
    from mo_api.services.mechanism.trace import _PLUMBING_NAME

    assert _PLUMBING_NAME.search("increment_path") and _PLUMBING_NAME.search("select_device")
    assert not _PLUMBING_NAME.search("non_max_suppression") and not _PLUMBING_NAME.search("scale_boxes")
