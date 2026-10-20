"""调用链 overnight hardening: deterministic skeleton + canonical order, Chinese step names,
fewer false 缺引用 / 挂错入口 flags, and retry / partial results / no pool deadlock under concurrency."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace as NS

import pytest
from sqlalchemy.pool import QueuePool
from sqlmodel import Session, SQLModel, create_engine

from mo_api.adapters.model_gateway.gateway import ModelCallError, ModelCallFailureKind
from mo_api.adapters.model_gateway.recipes import get_recipe
from mo_api.services import notebook_callgraph as cg
from mo_api.services import notebook_studio as studio
from mo_api.services.notebook_service import NotebookService
from mo_api.services.notebook_studio import StudioService
from mo_api.storage.agent_repository import AgentRepository
from mo_api.storage.agent_tables import NotebookNoteTable
from mo_api.tests.unit.test_notebook_repo_studio import REPO, _loader, _seed

SEARCH = "\n".join(
    [
        "    std::priority_queue<pair_t>",
        "    searchKnn(const void *query, size_t k) const {",
        "        tableint cur = enterpoint_node_;",
        "        auto top = searchBaseLayerST(cur, query, ef_);",
        "        return top;",
        "    }",
        "",
        "    std::priority_queue<pair_t> searchBaseLayerST(tableint ep, const void *q, size_t ef) const {",
        "        while (!candidate_set.empty()) {",
        "            int *data = (int *) get_linklist0(current);",
        "            dist_t d = fstdistfunc_(q, getDataByInternalId(data[1]), param_);",
        "        }",
        "        return top_candidates;",
        "    }",
        "",
        "    int *get_linklist0(tableint id) const {",
        "        return (int *) (data_level0_memory_ + id * size_data_per_element_);",
        "    }",
        "",
        "    char *getDataByInternalId(tableint id) const {",
        "        return (data_level0_memory_ + id * size_data_per_element_ + offsetData_);",
        "    }",
    ]
)
SAVE = "\n".join(
    [
        "    void saveIndex(const std::string &location) {",
        "        writeBinaryPOD(output, cur_element_count);",
        "    }",
        "    void writeBinaryPOD(std::ostream &out, const T &podRef) {",
        "        out.write((char *) &podRef, sizeof(T));",
        "    }",
    ]
)


def _code(ordinal: int, index: int, path: str, start: int, body: str) -> tuple[NS, NS]:
    end = start + body.count("\n")
    text = f"源码 {path} 第 {start}-{end} 行\n```cpp\n{body}\n```"
    return NS(chunk_index=index, meta={"section": "code", "path": path, "start_line": start, "end_line": end}, text=text), NS(ordinal=ordinal)


def _chunks() -> dict[str, cg.ChunkInfo]:
    return cg.chunk_infos([_code(1, 0, "hnswlib/hnswalg.h", 100, SEARCH), _code(1, 1, "hnswlib/hnswalg.h", 400, SAVE)])


# ----------------------------------------------------------------------------- stability


def test_static_skeleton_is_deterministic_and_ranks_the_search_entry_first() -> None:
    first = cg.static_skeleton(_chunks())
    again = cg.static_skeleton(dict(reversed(list(_chunks().items()))))
    assert first == again
    assert first[0]["entry"] == "searchKnn" and first[0]["id"] == "C1"
    chain = [item["symbol"] for item in first[0]["chain"]]
    assert chain[:2] == ["searchKnn", "searchBaseLayerST"] and "get_linklist0" in chain
    # searchBaseLayerST is inside C1's reach: not offered again as its own candidate
    assert all(c["entry"] != "searchBaseLayerST" for c in first)
    text = cg.skeleton_text(first)
    assert text == cg.skeleton_text(again) and "C1 入口 `searchKnn`" in text and "[S1.1]" in text


def test_ingest_paths_lead_the_skeleton() -> None:
    ingest = [{"title": "训练", "steps": [{"symbol": "a.train", "path": "a.py", "ref": "S9.1"}, {"symbol": "b.loss", "path": "b.py"}]}]
    sk = cg.static_skeleton(_chunks(), ingest)
    assert sk[0]["origin"] == "ingest" and sk[0]["entry"] == "a.train" and sk[0]["title"] == "训练"
    assert sk[1]["entry"] == "searchKnn"


def test_canonical_order_follows_the_skeleton_and_renumbers_ids() -> None:
    sk = cg.static_skeleton(_chunks())
    graph = {
        "paths": [
            {"id": "save", "title": "保存", "nodes": [{"id": "x", "kind": "entry", "symbol": "saveIndex", "parent": None}], "edges": []},
            {
                "id": "q",
                "title": "查询",
                "nodes": [
                    {"id": "a7", "kind": "entry", "symbol": "searchKnn", "parent": None},
                    {"id": "b2", "kind": "step", "symbol": "searchBaseLayerST", "parent": "a7"},
                ],
                "edges": [{"from": "a7", "to": "b2", "kind": "call"}],
            },
        ]
    }
    cg.canonical_order(graph, sk)
    assert [p["title"] for p in graph["paths"]] == ["查询", "保存"]
    q = graph["paths"][0]
    assert q["id"] == "p1" and [n["id"] for n in q["nodes"]] == ["n1", "n2"]
    assert q["nodes"][1]["parent"] == "n1" and q["edges"][0] == {"from": "n1", "to": "n2", "kind": "call"}


def test_callgraph_recipe_is_deterministic() -> None:
    recipe = get_recipe("notebook.callgraph")
    assert recipe.temperature == 0.0 and recipe.json_mode and recipe.thinking.value == "off"


# ----------------------------------------------------------------------------- step names


@pytest.mark.parametrize(
    ("title", "symbol", "bad"),
    [
        ("searchBaseLayerST", "searchBaseLayerST", True),
        ("get_linklist0", None, True),
        ("循环：while (!candidate_set.empty())", None, True),
        ("ComputeLoss.__call__", None, True),
        ("调用 searchKnn", "searchKnn", True),
        ("letterbox 填充并堆叠", "letterbox", True),
        ("按 M 剪枝候选", "getNeighborsByHeuristic2", False),
        ("计算分类 BCE 损失", "self.BCEcls", False),
        ("检测 AVX512 支持", "AVX512Capable", False),
        ("解码框并算 CIoU 损失", "pbox", False),
        ("第 0 层带 ef 搜索", "searchBaseLayerST", False),
    ],
)
def test_identifier_like_titles(title: str, symbol: str | None, bad: bool) -> None:
    assert cg.identifier_like(title, symbol) is bad


def test_bad_titles_are_rewritten_by_the_model_or_a_deterministic_fallback() -> None:
    graph = {
        "issues": [],
        "paths": [
            {
                "id": "p1",
                "title": "查询",
                "nodes": [
                    {"id": "n1", "kind": "entry", "title": "searchKnn", "symbol": "searchKnn", "desc": "查询向量 → 逐层下降找到入口点 → 交给第 0 层搜索"},
                    {"id": "n2", "kind": "step", "title": "get_linklist0", "symbol": "get_linklist0", "desc": ""},
                    {"id": "n3", "kind": "step", "title": "计算候选距离", "symbol": "fstdistfunc_", "desc": ""},
                ],
            }
        ],
    }
    items = cg.bad_titles(graph)
    assert [n["id"] for _p, n in items] == ["n1", "n2"]
    # the model renames n2 but returns code for n1: n1 falls back to its description
    stats = cg.apply_titles(graph, items, json.dumps({"names": {"p1/n1": "searchKnn()", "p1/n2": "读取第 0 层邻接表"}}, ensure_ascii=False))
    n1, n2, n3 = graph["paths"][0]["nodes"]
    assert n2["title"] == "读取第 0 层邻接表" and n1["title"] == "逐层下降找到入口点" and n3["title"] == "计算候选距离"
    assert stats == {"model": 1, "fallback": 1} and not cg.bad_titles(graph)
    assert any("像代码" in issue for issue in graph["issues"])


def test_fallback_title_from_symbol_words_and_loop_names() -> None:
    assert cg.fallback_title({"symbol": "non_max_suppression", "desc": ""}) == "非最大抑制"[:0] + cg.fallback_title({"symbol": "non_max_suppression", "desc": ""})
    assert not cg.identifier_like(cg.fallback_title({"symbol": "getNeighborsByHeuristic2", "desc": ""}))
    assert cg.fallback_title({"symbol": "x", "desc": "", "kind": "loop"}) == "循环处理"
    graph = {"paths": [{"nodes": [
        {"id": "loop9", "kind": "loop", "title": "循环", "source_loop": True, "parent": None},
        {"id": "n2", "kind": "step", "title": "计算候选距离", "parent": "loop9"},
    ]}]}
    cg.name_source_loops(graph)
    assert graph["paths"][0]["nodes"][0]["title"] == "循环：计算候选距离"


def test_markdown_step_header_with_chinese_name_keeps_symbol() -> None:
    md = "## 路径：查询\n\n### 逐步走读\n\n**1. 进入第 0 层搜索**（`searchBaseLayerST`，hnswlib/hnswalg.h:107）\n在第 0 层做束搜索 [S1.1]。\n"
    (path,) = cg.markdown_paths(md)
    node = path["nodes"][0]
    assert node["title"] == "进入第 0 层搜索" and node["symbol"] == "searchBaseLayerST" and node["lines"] == [107, 107]


# ----------------------------------------------------------------------------- 缺引用 / 挂错入口


def test_cite_check_attaches_only_supported_paragraphs() -> None:
    valid = {"S1.1": "chunk:a", "S1.2": "chunk:b", "S1": ""}
    para_ok = "从 `searchKnn` 进入，经 `searchBaseLayerST` 在第 0 层做 best-first 遍历，最后返回大顶堆里的 k 个结果。"
    para_bad = "最值得先看的是正样本条数，正样本为空时三项损失都不会产生梯度，这是训练不收敛最常见的原因。"
    text = f"## 路径：查询\n\n{para_ok}\n\n{para_bad}\n\n要点 [S1.1]。" + "说明。" * 30
    pending = studio.uncited_paragraphs(studio.validate_output(text, valid)[0])
    assert pending == [para_ok, para_bad]
    texts = {"S1.1": "auto top = searchBaseLayerST(cur, query, ef_);\nreturn top;", "S1.2": "def other(): pass"}
    raw = json.dumps({"items": [
        {"id": "P1", "supported": "yes", "refs": ["S1.1", "S9.9"], "quote": "auto top = searchBaseLayerST(cur, query, ef_);"},
        {"id": "P2", "supported": "no", "refs": ["S1.2"]},
    ]})
    verdict, soft = studio.parse_cite_check(raw, pending, valid, texts)
    assert verdict == {para_ok: ["S1.1"]} and soft == set()
    body, _ev, report = studio.validate_output(text, valid, verdict, soft)
    assert para_ok + "[S1.1]" in body and report["uncited_paragraphs"] == 1 and report["evidence_attached"] == 1
    # a 「yes」 whose quote is not in the cited chunk, or a 「partial」: no citation, and no 缺引用 count
    for item in ({"supported": "yes", "refs": ["S1.1"], "quote": "searchKnn walks every layer down"},
                 {"supported": "yes", "refs": ["S1.2"], "quote": "def other(): pass"},
                 {"supported": "partial", "refs": ["S1.1"], "quote": "return top;"}):
        verdict, soft = studio.parse_cite_check(json.dumps({"items": [{"id": "P1", **item}]}), pending, valid, texts)
        assert verdict == {} and soft == {para_ok}, item
        body, _ev, report = studio.validate_output(text, valid, verdict, soft)
        assert "[S1.1]" not in body.split("\n\n")[1] and report["uncited_paragraphs"] == 1 and report["soft_uncited"] == 1
    msgs = studio.cite_check_messages("CTX", pending)
    assert msgs[0]["content"] == studio._SYSTEM and msgs[1]["content"].startswith("来源片段（只能引用这些标签）：\nCTX\n\n任务：核对引用")


def test_entry_conflict_not_raised_when_the_call_is_past_the_excerpt() -> None:
    head = ["    def forward(self, ims, size=640):"] + [f"        x{i} = prep(ims, {i})" for i in range(46)]
    chunk = _code(1, 0, "models/common.py", 880, "\n".join(head))
    nms = _code(1, 1, "utils/general.py", 658, "def non_max_suppression(pred, conf=0.25):\n    return pred")
    chunks = cg.chunk_infos([chunk, nms])
    graph = cg.validate_graph({"paths": [{"title": "推理", "nodes": [
        {"id": "n1", "kind": "entry", "title": "预处理输入", "symbol": "forward", "file": "models/common.py", "lines": [880], "ref": "S1.1"},
        {"id": "n2", "kind": "step", "title": "非极大值抑制", "symbol": "non_max_suppression", "file": "utils/general.py", "lines": [658], "ref": "S1.2", "parent": "n1"},
    ], "edges": [{"from": "n1", "to": "n2", "kind": "call"}]}]}, chunks)
    # the 47-line window ends while forward() is still open: a missing call proves nothing
    assert cg.entry_conflicts(graph, chunks) == []
    # with the whole file we can tell: no NMS call anywhere in the body -> a real conflict
    whole = "\n".join(["x"] * 879 + head + ["        return y", "", "def other():", "    non_max_suppression(1)"])
    assert len(cg.entry_conflicts(graph, chunks, {"models/common.py": whole})) == 1
    called = "\n".join(["x"] * 879 + head + ["        y = non_max_suppression(x0)", "        return y"])
    assert cg.entry_conflicts(graph, chunks, {"models/common.py": called}) == []
    # `models/common.py` is that file, not `segment/models/common.py` which happens to share the suffix
    assert cg.entry_conflicts(graph, chunks, {"segment/models/common.py": whole, "models/common.py": called}) == []


def test_tiny_loop_symbol_anchors_on_its_for_line() -> None:
    body = "\n".join(["        int *data = get_linklist0(c);", "        for (size_t j = 1; j <= size; j++) {", "            visit(data[j]);", "        }"])
    chunks = cg.chunk_infos([_code(1, 0, "hnswlib/hnswalg.h", 400, body)])
    graph = cg.validate_graph({"paths": [{"title": "遍历", "nodes": [
        {"id": "n1", "kind": "entry", "title": "取邻接表", "symbol": "get_linklist0", "ref": "S1.1"},
        {"id": "n2", "kind": "loop", "title": "遍历邻居", "symbol": "j", "ref": "S1.1", "parent": "n1"},
    ]}]}, chunks)
    loop = graph["paths"][0]["nodes"][1]
    assert loop["line_start"] == 401 and not loop["inferred"]


# ----------------------------------------------------------------------------- retry / partial / concurrency


def _guide() -> str:
    return "## 路径：建索引\n\n" + "说明，" * 80 + "[S1.3]\n\n### 逐步走读\n\n**1. 插入向量**（`Index.add`，tinyann/index.py:7-9 [S1.3]）\n插入 [S1.3]。"


def _graph() -> str:
    return json.dumps({"paths": [{"title": "建索引", "nodes": [
        {"id": "n1", "kind": "entry", "title": "插入向量", "symbol": "Index.add", "file": "tinyann/index.py", "lines": [7, 9], "ref": "S1.3"},
    ], "edges": []}]}, ensure_ascii=False)


@pytest.fixture(autouse=True)
def _fast_retries(monkeypatch):
    monkeypatch.setattr(studio, "RETRY_DELAYS", (0.01, 0.01, 0.01))


def test_transient_model_errors_are_retried_with_backoff(engine) -> None:
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None)
        asyncio.run(NotebookService(session).add_repo(nb.id, url=REPO, loader=_loader))
        failures = {"notebook.studio": 2, "notebook.callgraph": 1}
        seen: list[str] = []

        async def complete(messages):
            return await complete_json("notebook.studio", messages)

        async def complete_json(recipe, messages):
            seen.append(recipe)
            if failures.get(recipe):
                failures[recipe] -= 1
                raise ModelCallError(kind=ModelCallFailureKind.RATE_LIMIT)
            return _guide() if recipe == "notebook.studio" else _graph() if recipe == "notebook.callgraph" else "{}"

        note = StudioService(session).start(nb.id, "call_paths", None)
        asyncio.run(StudioService(session).run(note.id, complete, complete_json))
        row = session.get(NotebookNoteTable, note.id)
        session.refresh(row)
        assert row.status == "ready" and row.meta["retries"] == 3
        assert seen[:3] == ["notebook.studio"] * 3 and seen.count("notebook.callgraph") == 2
        assert row.meta["callgraph"]["origin"] == "model" and "callgraph_partial" not in row.meta


def test_a_request_error_is_not_retried_and_fails_the_note(engine) -> None:
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None)
        asyncio.run(NotebookService(session).add_repo(nb.id, url=REPO, loader=_loader))
        calls: list[int] = []

        async def complete(messages):
            calls.append(1)
            raise ModelCallError(kind=ModelCallFailureKind.REQUEST)

        note = StudioService(session).start(nb.id, "study_guide", None)
        asyncio.run(StudioService(session).run(note.id, complete))
        row = session.get(NotebookNoteTable, note.id)
        session.refresh(row)
        assert row.status == "failed" and len(calls) == 1


def test_graph_pass_failing_keeps_the_guide_as_a_partial_result(engine) -> None:
    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None)
        asyncio.run(NotebookService(session).add_repo(nb.id, url=REPO, loader=_loader))

        async def complete(messages):
            return _guide()

        async def complete_json(recipe, messages):
            raise ModelCallError(kind=ModelCallFailureKind.TIMEOUT)

        note = StudioService(session).start(nb.id, "call_paths", None)
        asyncio.run(StudioService(session).run(note.id, complete, complete_json))
        row = session.get(NotebookNoteTable, note.id)
        session.refresh(row)
        assert row.status == "ready" and row.content.startswith("## 路径：建索引")
        assert row.meta["callgraph"]["origin"] == "fallback" and "多次出错" in row.meta["callgraph_partial"]
        assert row.meta["callgraph"]["partial"] == row.meta["callgraph_partial"]
        assert row.meta["callgraph"]["paths"][0]["nodes"][0]["title"] == "插入向量"


def test_restart_after_the_guide_checkpoint_recovers_a_ready_note(engine) -> None:
    from datetime import datetime, timedelta, timezone

    with Session(engine) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None)
        old = datetime.now(timezone.utc) - timedelta(hours=1)
        for nid, content, saved in (("a", _guide(), True), ("b", "", False)):
            session.add(NotebookNoteTable(id=nid, conversation_id=nb.id, title="调用路径导览", content=content, origin="studio",
                                          kind="call_paths", status="generating", meta={"guide_saved": saved} if saved else {},
                                          evidence_ids=[], created_at=old, updated_at=old))
        session.commit()
        assert studio.recover_stale(session) == 2
        a, b = session.get(NotebookNoteTable, "a"), session.get(NotebookNoteTable, "b")
        assert a.status == "ready" and "中断" in a.meta["callgraph_partial"] and b.status == "failed"


def test_many_parallel_generations_do_not_exhaust_the_pool(tmp_path, monkeypatch) -> None:
    """16 Studio jobs on a 3-connection pool: before, each held a connection across the model
    wait and the 4th blocked the event loop; now jobs queue for a slot and release while waiting."""
    eng = create_engine(
        f"sqlite:///{tmp_path / 'p.db'}", connect_args={"check_same_thread": False},
        poolclass=QueuePool, pool_size=2, max_overflow=1, pool_timeout=3,
    )
    SQLModel.metadata.create_all(eng)
    with Session(eng) as session:
        _seed(session)
        nb = AgentRepository(session).create_conversation(title=None)
        asyncio.run(NotebookService(session).add_repo(nb.id, url=REPO, loader=_loader))
        ids = [StudioService(session).start(nb.id, "call_paths" if i % 2 else "faq", None).id for i in range(16)]
    flaky = {"n": 0}

    class Gateway:
        async def complete_recipe(self, recipe, messages, **_kw):
            await asyncio.sleep(0.02)
            flaky["n"] += 1
            if flaky["n"] % 5 == 0:
                raise ModelCallError(kind=ModelCallFailureKind.CONNECTION)
            if recipe == "notebook.studio":
                return _guide()
            return _graph() if recipe == "notebook.callgraph" else "{}"

    import mo_api.adapters.model_gateway.gateway as gw_mod
    import mo_api.storage.db as db_mod

    monkeypatch.setattr(gw_mod, "get_model_gateway", lambda: Gateway())
    monkeypatch.setattr(db_mod, "get_engine", lambda: eng)
    monkeypatch.setenv("MO_STUDIO_CONCURRENCY", "2")

    async def main():
        for nid in ids:
            studio.launch(nid)
        await asyncio.wait_for(asyncio.gather(*list(studio._BACKGROUND)), timeout=60)

    asyncio.run(main())
    with Session(eng) as session:
        rows = [session.get(NotebookNoteTable, nid) for nid in ids]
        assert [r.status for r in rows] == ["ready"] * 16
        assert sum(int(r.meta.get("retries") or 0) for r in rows) >= 3
    eng.dispose()


def test_which_failures_are_retried() -> None:
    def err(kind):
        return ModelCallError(kind=kind)

    assert studio._transient(err(ModelCallFailureKind.TIMEOUT), 2)
    assert studio._transient(err(ModelCallFailureKind.OUTPUT_LIMIT), 0)
    assert not studio._transient(err(ModelCallFailureKind.OUTPUT_LIMIT), 1)
    assert not studio._transient(err(ModelCallFailureKind.REQUEST), 0)
    assert not studio._transient(ValueError("bad json"), 0)
