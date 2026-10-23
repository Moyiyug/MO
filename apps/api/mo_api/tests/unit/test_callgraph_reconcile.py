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
