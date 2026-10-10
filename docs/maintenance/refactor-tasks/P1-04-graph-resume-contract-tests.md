# P1-04 执行图恢复契约测试

> 阶段：P1。对应：主文档 ARCH-013 第 1 步。前置：无。规模：M（实际代码量小，但需要理解 LangGraph 语义）。

## 1. 目标

新增一组**只用桩节点、内存 checkpointer** 的单元测试，固定执行图的三条恢复语义，让“改图拓扑静默破坏恢复”在测试中立刻暴露：

1. 在任一节点后暂停 → 以“保留原待执行节点”的方式更新状态 → 恢复后依次执行剩余节点。
2. 以 `as_node=START` 更新 → 从头重跑。
3. 对用 `Command(goto=...)` 路由的 `repo_ingest`，**直接写 dict** 会让 `next` 变空（记录这个陷阱，防止有人把修复改回去）。

只加测试，不改生产代码。

## 2. 背景

- 执行图：`apps/api/mo_api/workflows/execute_graph.py:30-61`。静态边 `EXECUTE_EDGES`（`:30-38`）不含 `repo_ingest → code_understanding`；`route_repo_ingest`（`:41-47`）用 `Command(goto="code_understanding")` 路由，`repo_ingest` 节点本身还会 `Command(goto="repo_ingest")` 自循环（`workflows/nodes/repo_ingest.py:1444-1482`）。
- 生产中的三种状态更新：
  - `execution_service.py:1012`：范围变化时 `aupdate_state(config, refreshed, as_node=START)`。
  - `execution_service.py:1015-1026`：范围不变时 `Command(update=update, goto=pending_next)`（提交 `114f793` 的修复）。
  - `execution_service.py:375`：报告边界 `aupdate_state(config, {}, as_node="comparison_builder")`。
- 回归历史：提交 `55d7573` 删除静态边后，`test_plan_flow.py::test_executing_replan_pauses_and_resumes_from_checkpoint` 失败 8 天无人发现（主文档 §4.13）。
- `build_execute_graph` 在调用时读取模块全局的节点函数，因此测试可以用 `monkeypatch.setattr(execute_graph, "<node>", stub)` 换成桩节点。
- 本文档中的测试代码已在基线 `607eb98` 上实际运行通过（10 个用例）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/tests/unit/test_execute_graph_resume_contract.py` | 测试 |

## 4. 逐步修改

> **提交划分**：单个提交（只新增测试，已验证 10 passed）。

新建测试文件（完整内容）：

```python
"""Resume contract for the execute graph, with stub nodes and an in-memory saver."""

from __future__ import annotations

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START
from langgraph.types import Command

from mo_api.workflows import execute_graph as eg

_ORDER = [
    "repo_ingest",
    "code_understanding",
    "paper_research",
    "reproducibility",
    "sandbox_runner",
    "comparison_builder",
    "report_writer",
]


def _make(name: str, visited: list[str]):
    async def _node(state):
        del state
        visited.append(name)
        return {}

    return _node


@pytest.fixture
def stub_graph(monkeypatch):
    visited: list[str] = []
    for name in _ORDER:
        monkeypatch.setattr(eg, name, _make(name, visited))
    return eg.build_execute_graph(InMemorySaver()), visited


def _config(thread: str) -> dict:
    return {"configurable": {"thread_id": thread}}


def _initial_state() -> dict:
    return {"task_id": "t-contract", "goal": "g", "repo_urls": [], "paper_urls": []}


async def test_full_run_visits_nodes_in_order(stub_graph) -> None:
    graph, visited = stub_graph
    await graph.ainvoke(_initial_state(), _config("full"))
    assert visited == _ORDER


@pytest.mark.parametrize("paused_after", _ORDER[:-1])
async def test_patch_preserving_route_resumes_to_next_node(stub_graph, paused_after) -> None:
    graph, visited = stub_graph
    config = _config(f"pause-{paused_after}")
    await graph.ainvoke(_initial_state(), config, interrupt_after=[paused_after])
    snapshot = await graph.aget_state(config)
    expected_next = _ORDER[_ORDER.index(paused_after) + 1]
    assert tuple(snapshot.next) == (expected_next,)

    pending = [str(node) for node in snapshot.next]
    await graph.aupdate_state(config, Command(update={"disabled_node_ids": []}, goto=pending))
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER[_ORDER.index(paused_after) + 1 :]


async def test_plain_update_after_command_routed_node_loses_route(stub_graph) -> None:
    """Documents the LangGraph trap fixed in execution_service; do not 'fix' this test."""
    graph, _ = stub_graph
    config = _config("hazard")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["repo_ingest"])
    await graph.aupdate_state(config, {"disabled_node_ids": []})
    snapshot = await graph.aget_state(config)
    assert tuple(snapshot.next) == ()


async def test_update_as_start_reruns_everything(stub_graph) -> None:
    graph, visited = stub_graph
    config = _config("restart")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["paper_research"])
    await graph.aupdate_state(config, {"goal": "g2"}, as_node=START)
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER


async def test_repo_ingest_self_loop_survives_patch(monkeypatch) -> None:
    visited: list[str] = []
    for name in _ORDER[1:]:
        monkeypatch.setattr(eg, name, _make(name, visited))
    calls = {"n": 0}

    async def _ingest(state):
        del state
        visited.append("repo_ingest")
        calls["n"] += 1
        if calls["n"] == 1:
            return Command(update={}, goto="repo_ingest")
        return {}

    monkeypatch.setattr(eg, "repo_ingest", _ingest)
    graph = eg.build_execute_graph(InMemorySaver())
    config = _config("loop")
    await graph.ainvoke(_initial_state(), config, interrupt_after=["repo_ingest"])
    snapshot = await graph.aget_state(config)
    assert tuple(snapshot.next) == ("repo_ingest",)
    await graph.aupdate_state(
        config, Command(update={"disabled_node_ids": []}, goto=[str(n) for n in snapshot.next])
    )
    visited.clear()
    await graph.ainvoke(None, config)
    assert visited == _ORDER
```

说明：
- `_ORDER` 必须与 `EXECUTE_EDGES` 一致；以后改图时，这个列表和测试一起改，评审能直接看到变化。
- `test_plain_update_after_command_routed_node_loses_route` 记录的是 LangGraph 行为，不是期望的业务行为；如果 LangGraph 升级后它失败，说明语义变了，需要重新审视 `execution_service.py:1015-1026`。

## 5. 不要改动

- 不改 `execute_graph.py`、`execution_service.py` 或任何节点（门面与拓扑声明属于 P1-05）。
- 不在测试中调用真实节点、模型或网络。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_execute_graph_resume_contract.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_plan_flow.py -k replan
```

反向验证（不提交）：临时把 `EXECUTE_EDGES` 中 `("code_understanding", "paper_research")` 删掉，契约测试应失败；恢复后通过。

## 7. 验收清单

- [x] 10 个用例全部通过（1 全程 + 6 参数化 + 陷阱 + 重跑 + 自循环）。
- [x] 反向验证能让测试失败。
- [x] 无生产代码改动；后端快速层回归（README §3：`-m "not slow and not live_model" -n auto`；全量由 CI `backend-full` 负责）通过。

## 8. 回滚

删除测试文件。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-04：新增执行图恢复契约测试，只加测试，不改生产代码。

1. 新建 apps/api/mo_api/tests/unit/test_execute_graph_resume_contract.py，内容完全照抄 docs/maintenance/refactor-tasks/P1-04-graph-resume-contract-tests.md §4 的代码。
2. 原理：monkeypatch mo_api.workflows.execute_graph 模块里的 7 个节点函数为桩（记录访问顺序并返回 {}），用 langgraph.checkpoint.memory.InMemorySaver 构建图；用 ainvoke(..., interrupt_after=[节点]) 暂停；用 Command(update=..., goto=snapshot.next) 更新后恢复，断言剩余节点按序执行。
3. 运行 apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_execute_graph_resume_contract.py，应为 10 passed。
4. 反向验证：临时删除 execute_graph.py 的 EXECUTE_EDGES 中 ("code_understanding", "paper_research")，确认测试失败，然后恢复原文件（git diff 必须为空）。
5. 不要修改 execute_graph.py、execution_service.py 或任何节点。跑后端快速层测试（README §3）后在 docs/context/MO_Process.md 记录。
```
