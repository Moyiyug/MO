"""Structured call-path graphs: schema, server-side validation against source chunks, old-note fallback."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace as NS

from sqlmodel import Session

from mo_api.services import notebook_callgraph as cg
from mo_api.services.notebook_service import NotebookService
from mo_api.services.notebook_studio import StudioService
from mo_api.storage.agent_repository import AgentRepository
from mo_api.storage.agent_tables import NotebookNoteTable
from mo_api.tests.unit.test_notebook_repo_studio import REPO, _loader, _seed

ALG = "\n".join(
    [
        "    template <bool bare_bone_search = true>",
        "    std::priority_queue<pair_t> searchBaseLayerST(",
        "        tableint ep_id, const void *data_point, size_t ef) const {",
        "        VisitedList *vl = visited_list_pool_->getFreeVisitedList();",
        "        while (!candidate_set.empty()) {",
        "            auto current = candidate_set.top();",
        "            if (current.first > lowerBound) {",
        "                break;",
        "            }",
        "            int *data = (int *) get_linklist0(current.second);",
        "            for (size_t j = 1; j <= size; j++) {",
        "                dist_t dist = fstdistfunc_(data_point, getDataByInternalId(data[j]), dist_func_param_);",
        "            }",
        "        }",
        "        return top_candidates;",
        "    }",
    ]
)
API = "\n".join(
    [
        "    virtual DistanceLabelVector searchKnnCloserFirst(const void* q, size_t k) const {",
        "        auto result = searchKnnCloserFirstNoExceptions(q, k);",
        "        return std::move(result).value();",
        "    }",
    ]
)


def _code_chunk(ordinal: int, index: int, path: str, start: int, body: str, *, fence: str = "```") -> tuple[NS, NS]:
    end = start + body.count("\n")
    text = f"源码 {path} 第 {start}-{end} 行；包含：x\n{fence}cpp\n{body}\n{fence}"
    meta = {"section": "code", "path": path, "start_line": start, "end_line": end, "language": "cpp"}
    return NS(chunk_index=index, meta=meta, text=text), NS(ordinal=ordinal)


def _chunks() -> dict[str, cg.ChunkInfo]:
    pairs = [
        (NS(chunk_index=0, meta={"section": "overview"}, text="仓库：hnswlib"), NS(ordinal=1)),
        _code_chunk(1, 1, "hnswlib/hnswalg.h", 335, ALG),
        _code_chunk(1, 2, "hnswlib/hnswlib.h", 405, API),
    ]
    return cg.chunk_infos(pairs)


def test_source_lines_code_and_call_step_with_long_fence() -> None:
    info = _chunks()["S1.2"]
    assert info.lines[0] == (335, "    template <bool bare_bone_search = true>")
    assert info.span == (335, 350)
    step_text = "调用路径「训练」第 1 步\n代码（train.py 第 106-108 行）：\n````python\ndef train(hyp):\n    x = '```'\n    return x\n````"
    lines = cg.source_lines(step_text, {"section": "call_step", "snippet_lines": [106, 108], "start_line": 106, "end_line": 530})
    assert [n for n, _ in lines] == [106, 107, 108] and lines[1][1].endswith("'```'")
    assert cg.source_lines("README 片段", {"section": "readme", "path": "README.md"}) == []


def test_symbol_variants() -> None:
    assert cg.symbol_variants("utils.loss.ComputeLoss.__call__")[:3] == [
        "utils.loss.ComputeLoss.__call__", "ComputeLoss.__call__", "ComputeLoss::__call__"
    ]
    assert "searchBaseLayerST" in cg.symbol_variants("searchBaseLayerST<bare_bone_search, collect_metrics>")
    assert "final_vector" in cg.symbol_variants("final_vector[--sz]")


def _raw_graph() -> dict:
    return {
        "summary": "一次查询 = 包装层 + 第 0 层束搜索 [S1.2]",
        "paths": [
            {
                "id": "query",
                "title": "查询 k 近邻",
                "summary": "从包装接口进入，落到第 0 层束搜索 [S1.3]",
                "nodes": [
                    {"id": "n1", "kind": "entry", "title": "查询入口", "symbol": "searchKnnCloserFirst", "file": "hnswlib.h",
                     "lines": [405, 408], "ref": "S1.3", "refs": ["S1.3", "S1.2"], "desc": "包装不抛异常版本 [S1.3]", "parent": None},
                    # wrong ref (S1.3) and a line outside its chunk: repaired to S1.2 / real line 336
                    {"id": "n2", "kind": "step", "title": "第 0 层束搜索", "symbol": "searchBaseLayerST", "file": "hnswalg.h",
                     "lines": [100, 120], "ref": "S1.3", "parent": "n1", "debug_tip": "看 lowerBound [S1.9]"},
                    {"id": "n3", "kind": "loop", "title": "弹出最近候选", "symbol": "candidate_set", "lines": [339], "ref": "S1.2", "parent": "n2"},
                    {"id": "n4", "kind": "step", "title": "读邻接表", "symbol": "get_linklist0", "ref": "S1.2", "parent": "n3"},
                    {"id": "n5", "kind": "step", "title": "算距离", "symbol": "fstdistfunc_", "ref": "S1.2", "parent": "n3"},
                    {"id": "n6", "kind": "step", "title": "逐层下钻", "symbol": "searchKnnNoExceptions", "file": "hnswalg.h",
                     "lines": [900, 950], "ref": "S1.2", "parent": "n9"},
                    {"id": "n7", "kind": "output", "title": "返回结果堆", "symbol": "top_candidates", "ref": "S1.2", "parent": "n2"},
                    {"title": ""},
                ],
                "edges": [
                    {"from": "n1", "to": "n2", "kind": "call"},
                    {"from": "n2", "to": "n3", "kind": "call"},
                    {"from": "n3", "to": "n4", "kind": "call", "label": "继续"},
                    {"from": "n4", "to": "n5", "kind": "call"},
                    {"from": "n5", "to": "n3", "kind": "call", "label": "下一轮"},
                    {"from": "n3", "to": "n7", "kind": "branch", "label": "候选劣于第 ef 名"},
                    {"from": "n7", "to": "zz", "kind": "return"},
                    {"from": "n1", "to": "n2", "kind": "call"},
                ],
            }
        ],
    }


def test_validate_graph_anchors_repairs_and_downgrades() -> None:
    graph = cg.validate_graph(_raw_graph(), _chunks())
    assert graph and graph["version"] == 2 and graph["origin"] == "model"
    assert graph["summary"] == "一次查询 = 包装层 + 第 0 层束搜索" and graph["refs"] == ["S1.2"]
    path = graph["paths"][0]
    nodes = {n["id"]: n for n in path["nodes"]}
    assert len(nodes) == 7  # the title-less node is dropped

    n1 = nodes["n1"]
    assert n1["file"] == "hnswlib/hnswlib.h" and n1["line_start"] == 405 and n1["refs"] == ["S1.3"]  # S1.2 does not mention it
    assert n1["snippet"]["lines"][0] == {"n": 405, "t": API.splitlines()[0]} and n1["snippet"]["focus"] == 405
    assert n1["desc"] == "包装不抛异常版本"

    n2 = nodes["n2"]
    assert n2["refs"] == ["S1.2"] and n2["line_start"] == 336 and n2["file"] == "hnswlib/hnswalg.h"
    assert all(line["t"] == ALG.splitlines()[line["n"] - 335] for line in n2["snippet"]["lines"])  # cut from real lines
    assert n2["debug_tip"] == "看 lowerBound" and n2["parent"] == "n1"

    assert nodes["n3"]["kind"] == "loop" and nodes["n3"]["line_start"] == 339
    assert nodes["n5"]["line_start"] == 346

    n6 = nodes["n6"]  # symbol absent from every chunk → inferred, no fabricated location/snippet
    assert n6["inferred"] and n6["kind"] == "inferred" and n6["snippet"] is None and n6["line_start"] is None and n6["refs"] == []
    assert n6["parent"] is None  # unknown parent reset

    kinds = {(e["from"], e["to"]): e["kind"] for e in path["edges"]}
    assert kinds[("n5", "n3")] == "loop_back"  # a backwards edge is a loop back edge
    assert kinds[("n3", "n7")] == "branch"
    assert ("n7", "zz") not in kinds and sum(1 for e in path["edges"] if (e["from"], e["to"]) == ("n1", "n2")) == 1
    assert any(e.get("auto") and e["to"] == "n6" for e in path["edges"])  # orphan chained in order
    assert path["stats"] == {"steps": 7, "files": 2, "loops": 1, "branches": 0, "inferred": 1, "citations": 2}
    joined = "\n".join(graph["issues"])
    assert "S1.9" in joined and "searchKnnNoExceptions" in joined and "已改为 S1.2" in joined


def test_validate_graph_qualified_symbol_prefers_owning_class() -> None:
    a = "class DetectMultiBackend:\n    def forward(self, im):\n        return self.model(im)"
    b = "class AutoShape:\n    def forward(self, ims, size=640):\n        return self.model(ims)"
    pairs = [_code_chunk(1, 0, "models/common.py", 685, a), _code_chunk(1, 1, "models/common.py", 880, b)]
    chunks = cg.chunk_infos(pairs)
    graph = cg.validate_graph(
        {"paths": [{"title": "预测", "nodes": [
            {"id": "n1", "title": "统一前向", "symbol": "models.common.DetectMultiBackend.forward", "refs": ["S1.2", "S1.1"]},
            {"id": "n2", "title": "预处理串联", "symbol": "AutoShape.forward", "refs": ["S1.1", "S1.2"]},
        ]}]},
        chunks,
    )
    n1, n2 = graph["paths"][0]["nodes"]
    assert (n1["line_start"], n1["refs"]) == (686, ["S1.1"])
    assert (n2["line_start"], n2["refs"]) == (881, ["S1.2"])


def test_validate_graph_rejects_garbage() -> None:
    assert cg.validate_graph(None, _chunks()) is None
    assert cg.validate_graph({"paths": [{"nodes": [{"title": ""}]}]}, _chunks()) is None
    assert cg.parse_graph("不是 JSON") is None
    assert cg.parse_graph('前言 {"paths": []} 后记') == {"paths": []}


OLD_MD = """# 调用路径导览

## 路径：查询 k 近邻（`searchKnnCloserFirst` → `searchBaseLayerST`）

这条路径从便利接口进入。

### 逐步走读

**1. `searchKnnCloserFirst`**（hnswlib.h:405-408 行区间 [S1.3]）
转调不抛异常版本。随后返回结果 [S1.3]。

**2. `searchBaseLayerST`**（hnswalg.h:335-350 [S1.2]）
在第 0 层做束搜索 [S1.2]。

```cpp
**3. 这不是步骤**
```

**3. 逐层下钻**（推断）
具体实现不在片段里，以下根据结构推断。

### 调试建议

- 看 `lowerBound` [S1.2]
"""


def test_fallback_from_markdown_is_a_validated_chain() -> None:
    graph = cg.fallback_graph(OLD_MD, {}, _chunks())
    assert graph["origin"] == "fallback" and graph["fallback"] == "linear"
    (path,) = graph["paths"]
    assert path["title"] == "查询 k 近邻"
    n1, n2, n3 = path["nodes"]
    assert n1["kind"] == "entry" and n1["line_start"] == 405 and n1["snippet"]["ref"] == "S1.3"
    assert n2["line_start"] == 336 and n2["desc"] == "在第 0 层做束搜索。"
    assert n3["inferred"] and n3["snippet"] is None and n3["title"] == "逐层下钻"
    assert [(e["from"], e["to"]) for e in path["edges"]] == [("n1", "n2"), ("n2", "n3")]


def test_fallback_prefers_v1_steps() -> None:
    meta = {"graph": {"paths": [{"title": "查询", "steps": [
        {"order": 1, "title": "包装入口", "symbol": "searchKnnCloserFirst", "path": "hnswlib/hnswlib.h", "ref": "S1.3"},
        {"order": 2, "title": "第 0 层搜索", "symbol": "searchBaseLayerST", "path": "hnswlib/hnswalg.h", "ref": "S1.2"},
    ]}]}}
    graph = cg.fallback_graph(OLD_MD, meta, _chunks())
    nodes = graph["paths"][0]["nodes"]
    assert [n["title"] for n in nodes] == ["包装入口", "第 0 层搜索"]
    assert nodes[1]["desc"] == "在第 0 层做束搜索。" and nodes[1]["snippet"]["focus"] == 336


def _graph_json() -> str:
    return json.dumps({
        "summary": "建索引：先抽层级再连边",
        "paths": [{"id": "build", "title": "建索引", "nodes": [
            {"id": "n1", "kind": "entry", "title": "插入向量", "symbol": "Index.add", "file": "tinyann/index.py", "lines": [7, 9], "ref": "S1.3"},
            {"id": "n2", "kind": "output", "title": "连接邻居", "symbol": "graph.link", "file": "tinyann/graph.py", "lines": [1, 3], "ref": "S1.4", "parent": "n1"},
            {"id": "n3", "kind": "step", "title": "幻觉步骤", "symbol": "Index.teleport", "ref": "S1.3"},
        ], "edges": [{"from": "n1", "to": "n2", "kind": "call"}]}],
    }, ensure_ascii=False)


def test_studio_call_paths_store_validated_graph_and_api_returns_it(engine) -> None:
    from fastapi.testclient import TestClient

    from mo_api.main import app
    from mo_api.storage.db import get_session

    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None)
        asyncio.run(NotebookService(session).add_repo(nb.id, url=REPO, loader=_loader))
        calls: list[list[dict]] = []

        async def complete(messages):
            calls.append(messages)
            if len(calls) == 1:
                return "## 路径：建索引\n\n" + "说明，" * 80 + "[S1.3]\n\n### 逐步走读\n\n**1. `Index.add`**（tinyann/index.py:7-9 [S1.3]）\n插入 [S1.3]。"
            return _graph_json()

        note = StudioService(session).start(nb.id, "call_paths", None)
        asyncio.run(StudioService(session).run(note.id, complete))
        row = session.get(NotebookNoteTable, note.id)
        session.refresh(row)
        # Index.add calls self._link, not graph.link: one repair round, then the edge stays dashed
        assert row.status == "ready" and len(calls) == 3
        assert "结构化调用图" in calls[1][1]["content"] and "[S1.3]" in calls[1][1]["content"]
        assert "调用关系不成立" in calls[2][-1]["content"] and "graph.link" in calls[2][-1]["content"]
        edge = row.meta["callgraph"]["paths"][0]["edges"][0]
        assert edge["from"] == "n1" and edge["to"] == "n2" and edge["inferred"] is True
        graph = row.meta["callgraph"]
        assert graph["origin"] == "model"
        n1, n2, n3 = graph["paths"][0]["nodes"]
        assert n1["snippet"]["lines"][0]["t"] == "    def add(self, vec):" and n1["line_start"] == 7
        assert n2["file"] == "tinyann/graph.py" and n2["snippet"]["lines"][0]["t"] == "def link(a, b):"
        assert n3["inferred"] and n3["snippet"] is None

        # model graph unusable → note still ready, graph built from the Markdown steps
        second = StudioService(session).start(nb.id, "call_paths", None)
        calls.clear()

        async def bad_graph(messages):
            calls.append(messages)
            return "## 路径：建索引\n\n" + "说明，" * 80 + "[S1.3]\n\n**1. `Index.add`**（tinyann/index.py:7-9 [S1.3]）\n插入。" if len(calls) == 1 else "{oops"

        asyncio.run(StudioService(session).run(second.id, bad_graph))
        row2 = session.get(NotebookNoteTable, second.id)
        session.refresh(row2)
        assert row2.status == "ready" and row2.meta["callgraph"]["origin"] == "fallback"
        assert len(calls) == 3  # Markdown + graph + one retry for the unparsable graph
        nb_id, note_id = nb.id, note.id
        old = NotebookNoteTable(id="old1", conversation_id=nb.id, title="旧调用路径", content=OLD_MD.replace("hnswlib.h:405-408 行区间 [S1.3]", "tinyann/index.py:7-9 [S1.3]"),
                                origin="studio", kind="call_paths", status="ready", meta={}, evidence_ids=[],
                                created_at=row.created_at, updated_at=row.updated_at)
        session.add(old)
        session.commit()

    def _session():
        with Session(engine) as s:
            yield s

    app.dependency_overrides[get_session] = _session
    try:
        client = TestClient(app)
        res = client.get(f"/api/notebooks/{nb_id}/notes/{note_id}/callgraph")
        assert res.status_code == 200 and res.json()["paths"][0]["nodes"][0]["snippet"]["start"] == 7
        res = client.get(f"/api/notebooks/{nb_id}/notes/old1/callgraph")
        body = res.json()
        assert res.status_code == 200 and body["fallback"] == "linear"
        assert body["paths"][0]["nodes"][0]["symbol"] == "searchKnnCloserFirst"
        assert client.get(f"/api/notebooks/{nb_id}/notes/nope/callgraph").status_code == 404
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_loop_and_branch_nodes_anchor_on_their_while_and_if_lines() -> None:
    body = "\n".join([
        "        candidateSet.emplace(-dist, ep_id);",
        "        lowerBound = dist;",
        "        while (!candidateSet.empty()) {",
        "            auto curr = candidateSet.top();",
        "            if ((-curr.first) > lowerBound && top.size() == ef) {",
        "                break;",
        "            }",
        "        }",
    ])
    chunks = cg.chunk_infos([_code_chunk(1, 0, "hnswlib/hnswalg.h", 259, body)])
    graph = cg.validate_graph({"paths": [{"title": "建图", "nodes": [
        {"id": "l", "kind": "loop", "title": "候选集循环", "symbol": "candidateSet", "lines": [259, 262], "ref": "S1.1"},
        {"id": "b", "kind": "branch", "title": "提前退出", "symbol": "lowerBound", "lines": [260], "ref": "S1.1", "parent": "l"},
        {"id": "i", "kind": "inferred", "title": "逐层下钻", "symbol": "candidateSet", "lines": [259], "ref": "S1.1"},
    ]}]}, chunks)
    loop, branch, inferred = graph["paths"][0]["nodes"]
    assert loop["line_start"] == 261 and branch["line_start"] == 263
    # the model said "inferred": never pinned to a snippet even when the name occurs somewhere
    assert inferred["inferred"] and inferred["snippet"] is None and inferred["line_start"] is None and inferred["refs"] == ["S1.1"]


LOSS = "\n".join([
    "    def __call__(self, p, targets):",
    "        \"\"\"Compute losses.",
    "",
    "        Returns:",
    "            loss (tensor): total loss used for backward",
    "        \"\"\"",
    "        lbox = torch.zeros(1)  # box loss",
    "        tcls, tbox = self.build_targets(p, targets)",
    "        for i, pi in enumerate(p):",
    "            b, a = indices[i]",
    "            pbox = pi[b, a]",
    "            lbox += (1.0 - iou).mean()",
    "            lobj += self.BCEobj(pi[..., 4], tobj)",
    "        loss = lbox + lobj",
    "        return loss * bs, torch.cat((lbox, lobj)).detach()",
])


def _loss_chunks() -> dict[str, cg.ChunkInfo]:
    chunks = cg.chunk_infos([_code_chunk(1, 0, "utils/loss.py", 134, LOSS)])
    chunks["S1.1"].symbol = "utils.loss.ComputeLoss.__call__"
    return chunks


def test_output_anchors_on_return_line_never_docstring_and_duplicates_merge() -> None:
    chunks = _loss_chunks()
    graph = cg.validate_graph({"paths": [{"title": "算损失", "nodes": [
        {"id": "a", "kind": "entry", "title": "算损失", "symbol": "ComputeLoss.__call__", "lines": [134], "ref": "S1.1"},
        {"id": "b", "kind": "step", "title": "取目标", "symbol": "build_targets", "lines": [134], "ref": "S1.1", "parent": "a"},
        {"id": "c", "kind": "step", "title": "又是取目标", "symbol": "build_targets", "lines": [141], "ref": "S1.1", "parent": "a"},
        {"id": "d", "kind": "output", "title": "返回总损失", "symbol": "loss", "lines": [134, 136], "ref": "S1.1", "parent": "a"},
    ], "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "c"}, {"from": "c", "to": "d"}]}]}, chunks)
    path = graph["paths"][0]
    ids = [n["id"] for n in path["nodes"]]
    assert ids == ["a", "b", "d"]  # c pointed at the same line as b: merged
    out = path["nodes"][2]
    assert out["line_start"] == 148 and out["snippet"]["lines"][0]["t"].strip().startswith("return loss")
    assert ("b", "d") in {(e["from"], e["to"]) for e in path["edges"]}
    assert any("已合并" in issue for issue in graph["issues"])


def test_source_loop_is_detected_from_python_indentation() -> None:
    chunks = _loss_chunks()
    raw = {"paths": [{"title": "算损失", "nodes": [
        {"id": "a", "kind": "entry", "title": "算损失", "symbol": "ComputeLoss.__call__", "ref": "S1.1"},
        {"id": "b", "kind": "step", "title": "取预测框", "symbol": "pbox", "ref": "S1.1", "parent": "a"},
        {"id": "c", "kind": "step", "title": "累加框损失", "symbol": "lbox", "lines": [145], "ref": "S1.1", "parent": "a"},
        {"id": "d", "kind": "step", "title": "累加置信度损失", "symbol": "BCEobj", "ref": "S1.1", "parent": "a"},
        {"id": "e", "kind": "output", "title": "总损失", "symbol": "loss", "ref": "S1.1", "parent": "a"},
    ]}]}
    for _ in range(2):  # deterministic: same graph twice
        path = cg.validate_graph(raw, chunks)["paths"][0]
        loop = next(n for n in path["nodes"] if n["kind"] == "loop")
        assert loop["line_start"] == 142 and loop["source_loop"] and loop["parent"] == "a"
        assert [n["id"] for n in path["nodes"]].index(loop["id"]) == 1
        body = {n["id"]: n["parent"] for n in path["nodes"] if n["id"] in {"b", "c", "d"}}
        assert body == {"b": loop["id"], "c": loop["id"], "d": loop["id"]}
        kinds = {(e["from"], e["to"]): e["kind"] for e in path["edges"]}
        assert kinds[("d", loop["id"])] == "loop_back" and kinds[(loop["id"], "e")] == "call"
        assert path["stats"]["loops"] == 1


def test_cpp_loop_head_node_gets_loop_back_and_exit() -> None:
    chunks = _chunks()
    path = cg.validate_graph({"paths": [{"title": "搜索", "nodes": [
        {"id": "s", "kind": "entry", "title": "底层搜索", "symbol": "searchBaseLayerST", "ref": "S1.2"},
        {"id": "w", "kind": "step", "title": "候选循环", "symbol": "candidate_set", "lines": [339], "ref": "S1.2", "parent": "s"},
        {"id": "g", "kind": "step", "title": "取邻居", "symbol": "get_linklist0", "ref": "S1.2", "parent": "s"},
        {"id": "o", "kind": "output", "title": "返回结果", "symbol": "top_candidates", "ref": "S1.2", "parent": "s"},
    ]}]}, chunks)["paths"][0]
    nodes = {n["id"]: n for n in path["nodes"]}
    assert nodes["w"]["kind"] == "loop" and nodes["g"]["parent"] == "w"
    assert nodes["o"]["line_start"] == 349  # the return line
    edges = {(e["from"], e["to"]): e for e in path["edges"]}
    assert edges[("g", "w")]["kind"] == "loop_back" and edges[("w", "o")]["label"] == "循环结束"


def test_return_edges_go_back_to_the_caller() -> None:
    chunks = _loss_chunks()
    nodes = [
        {"id": "t", "kind": "entry", "title": "训练", "symbol": "train"},
        {"id": "a", "kind": "step", "title": "算损失", "symbol": "ComputeLoss.__call__", "ref": "S1.1", "parent": "t"},
        {"id": "b", "kind": "step", "title": "初始化", "symbol": "lbox", "lines": [140], "ref": "S1.1", "parent": "a"},
        {"id": "x", "kind": "inferred", "title": "记录", "symbol": "log", "parent": "t"},
    ]
    edges = [
        {"from": "t", "to": "a"}, {"from": "a", "to": "b"},
        {"from": "b", "to": "x", "kind": "return", "label": "损失"},  # wrong target: caller of __call__ is t
        {"from": "t", "to": "x", "kind": "return"},  # entry has no caller
    ]
    graph = cg.validate_graph({"paths": [{"title": "p", "nodes": nodes, "edges": edges}]}, chunks)
    got = {(e["from"], e["to"], e["kind"]) for e in graph["paths"][0]["edges"]}
    assert ("b", "t", "return") in got and ("b", "x", "return") not in got
    assert ("t", "x", "call") in got
    assert any("回到调用方" in i for i in graph["issues"])


def test_entry_conflicts_flag_a_second_entry_stitched_into_a_path() -> None:
    detect = "\n".join([
        "def run(weights, source):",
        "    model = DetectMultiBackend(weights)",
        "    pred = model(im)",
        "    pred = non_max_suppression(pred)",
    ])
    common = "\n".join([
        "class AutoShape(nn.Module):",
        "    def forward(self, ims, size=640):",
        "        y = self.model(x)",
        "        return Detections(ims, y)",
    ])
    backend = "\n".join([
        "class DetectMultiBackend(nn.Module):",
        "    def forward(self, im, augment=False):",
        "        y = self.model(im)",
        "        return y",
    ])
    chunks = cg.chunk_infos([
        _code_chunk(1, 0, "detect.py", 71, detect),
        _code_chunk(1, 1, "models/common.py", 880, common),
        _code_chunk(1, 2, "models/common.py", 680, backend),
    ])
    graph = cg.validate_graph({"paths": [{"id": "p2", "title": "推理", "nodes": [
        {"id": "m1", "kind": "entry", "title": "推理入口", "symbol": "run", "ref": "S1.1"},
        {"id": "m2", "kind": "step", "title": "统一输入", "symbol": "AutoShape.forward", "ref": "S1.2", "parent": "m1"},
        {"id": "m4", "kind": "step", "title": "多后端前向", "symbol": "DetectMultiBackend.forward", "ref": "S1.3", "parent": "m1"},
    ], "edges": [{"from": "m1", "to": "m2"}, {"from": "m1", "to": "m4"}]}]}, chunks)
    conflicts = cg.entry_conflicts(graph, chunks)
    assert [(c["from"], c["to"]) for c in conflicts] == [("m1", "m2")]
    cg.mark_conflicts(graph, conflicts)
    edges = {(e["from"], e["to"]): e for e in graph["paths"][0]["edges"]}
    assert edges[("m1", "m2")]["inferred"] is True and not edges[("m1", "m4")].get("inferred")
    assert "AutoShape.forward" in graph["issues"][-1]


def test_generic_method_needs_its_class_and_loops_snap_and_misplaced_statements_flag() -> None:
    common = "\n".join([
        "class AutoShape(nn.Module):",
        "    def forward(self, ims, size=640):",
        "        if isinstance(ims, torch.Tensor):",
        "            return self.model(ims)",
        "        for i, im in enumerate(ims):",
        "            x = letterbox(im)",
    ])
    backend = "\n".join([
        "class DetectMultiBackend(nn.Module):",
        "    def forward(self, im, augment=False):",
        "        y = self.model(im)",
        "        return y",
    ])
    chunks = cg.chunk_infos([
        _code_chunk(1, 0, "models/common.py", 880, common),
        _code_chunk(1, 1, "models/common.py", 680, backend),
    ])
    graph = cg.validate_graph({"paths": [{"id": "p", "title": "推理", "nodes": [
        {"id": "k1", "kind": "output", "title": "模型前向", "symbol": "BaseModel.forward", "ref": "S1.2"},
        {"id": "k2", "kind": "step", "title": "多后端前向", "symbol": "DetectMultiBackend.forward", "ref": "S1.2", "parent": "k1"},
        {"id": "k3", "kind": "branch", "title": "是否张量", "symbol": "isinstance", "ref": "S1.1", "parent": "k2"},
        {"id": "k4", "kind": "loop", "title": "逐图", "symbol": "i", "lines": [885], "ref": "S1.1", "parent": "k2"},
    ]}]}, chunks)
    nodes = {n["id"]: n for n in graph["paths"][0]["nodes"]}
    # BaseModel is not in the sources: its `forward` must not borrow DetectMultiBackend.forward
    assert nodes["k1"]["inferred"] and nodes["k1"]["snippet"] is None and nodes["k1"]["kind"] == "entry"
    assert nodes["k4"]["line_start"] == 884  # snapped to the `for` line
    conflicts = cg.entry_conflicts(graph, chunks)
    flagged = {c["to"] for c in conflicts}
    assert {"k3", "k4"} <= flagged and all("挂错了调用方" in c["text"] for c in conflicts if c["to"] in {"k3", "k4"})


def test_one_letter_symbols_and_line_only_nodes_never_land_on_comments() -> None:
    body = "\n".join([
        "    def forward(self, im):",
        "        if self.pt:",
        "            y = self.model(im)",
        "        # im = im.resize((192, 320))",
        "        return self.from_numpy(y)",
    ])
    chunks = cg.chunk_infos([_code_chunk(1, 0, "models/common.py", 685, body)])
    chunks["S1.1"].symbol = "models.common.DetectMultiBackend.forward"
    nodes = cg.validate_graph({"paths": [{"title": "p", "nodes": [
        {"id": "a", "kind": "entry", "title": "前向", "symbol": "DetectMultiBackend.forward", "ref": "S1.1"},
        {"id": "o", "kind": "output", "title": "写出预测", "symbol": "y", "lines": [688], "ref": "S1.1", "parent": "a"},
    ]}]}, chunks)["paths"][0]["nodes"]
    out = nodes[1]
    assert out["line_start"] == 689 and out["snippet"]["lines"][0]["t"].strip().startswith("return")


def test_mostly_inferred_path_is_dropped_when_a_solid_one_exists() -> None:
    chunks = _chunks()
    graph = cg.validate_graph({"paths": [
        {"title": "搜索", "nodes": [
            {"id": "s", "kind": "entry", "title": "底层搜索", "symbol": "searchBaseLayerST", "ref": "S1.2"},
            {"id": "o", "kind": "output", "title": "返回", "symbol": "top_candidates", "ref": "S1.2", "parent": "s"},
        ]},
        {"title": "猜的", "nodes": [
            {"id": "a", "kind": "entry", "title": "猜一", "symbol": "Nope.a"},
            {"id": "b", "kind": "step", "title": "猜二", "symbol": "Nope.b"},
            {"id": "c", "kind": "step", "title": "真的", "symbol": "searchBaseLayerST", "ref": "S1.2"},
            {"id": "d", "kind": "step", "title": "猜三", "symbol": "Nope.d"},
        ]},
    ]}, chunks)
    assert [p["title"] for p in graph["paths"]] == ["搜索"]
    assert any("猜的" in i and "已去掉" in i for i in graph["issues"])
    only_guess = cg.validate_graph({"paths": [{"title": "猜的", "nodes": [{"id": "a", "title": "猜", "symbol": "Nope.a"}]}]}, chunks)
    assert only_guess is not None and only_guess["paths"][0]["title"] == "猜的"  # never empties the graph


def test_model_loop_on_a_declaration_is_moved_to_the_real_loop_head() -> None:
    chunks = _chunks()
    path = cg.validate_graph({"paths": [{"title": "搜索", "nodes": [
        {"id": "s", "kind": "entry", "title": "底层搜索", "symbol": "searchBaseLayerST", "ref": "S1.2"},
        {"id": "w", "kind": "loop", "title": "候选循环", "symbol": "visited_list_pool_", "ref": "S1.2", "parent": "s"},
        {"id": "a", "kind": "step", "title": "取堆顶", "symbol": "current", "lines": [340], "ref": "S1.2", "parent": "w"},
        {"id": "g", "kind": "step", "title": "取邻居", "symbol": "get_linklist0", "ref": "S1.2", "parent": "w"},
        {"id": "o", "kind": "output", "title": "返回结果", "symbol": "top_candidates", "ref": "S1.2", "parent": "s"},
    ]}]}, chunks)["paths"][0]
    loops = [n for n in path["nodes"] if n["kind"] == "loop"]
    assert [n["id"] for n in loops] == ["w"] and loops[0]["line_start"] == 339
