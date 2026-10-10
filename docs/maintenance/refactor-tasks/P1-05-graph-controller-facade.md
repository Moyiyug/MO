# P1-05 `GraphController` 门面收敛状态更新

> 阶段：P1。对应：主文档 ARCH-013 第 2、3 步。前置：P1-04（契约测试必须先在主干）。规模：M。

## 1. 目标

1. 新建 `workflows/graph_controller.py`，把业务代码对 `aupdate_state` 的 3 处直接调用收敛为 3 个语义化方法；**行为完全不变**。
2. 在图定义中声明 `repo_ingest` 的 `Command` 目标（`destinations`），让拓扑导出与实际一致。
3. 加一条静态检查测试：生产代码中 `aupdate_state` 只允许出现在门面模块。

## 2. 背景

- 直接调用点（基线 `607eb98`）：
  - `apps/api/mo_api/services/execution_service.py:375`：`await graph.aupdate_state(config, {}, as_node="comparison_builder")`（报告边界重新进入报告节点）。
  - `execution_service.py:1012`：`await graph.aupdate_state(config, refreshed, as_node=START)`（范围变化，从头重跑）。
  - `execution_service.py:1015-1026`：范围不变时用 `Command(update=update, goto=pending_next)` 保留原待执行节点；无待执行节点时直接 `aupdate_state(config, update)`。
- 图定义：`apps/api/mo_api/workflows/execute_graph.py:50-61`；`repo_ingest` 可 `goto` 自身（`workflows/nodes/repo_ingest.py:1444-1482`）或 `code_understanding`（`execute_graph.py:47`）。
- 实测：当前 `get_graph().draw_mermaid()` 只画出 `__start__ → repo_ingest → __end__`，看不到后续节点；`add_node(..., destinations=("repo_ingest", "code_understanding"))` 后导出完整（LangGraph 1.2.12 的 `StateGraph.add_node` 支持 `destinations` 参数，已验证）。
- P1-04 的契约测试覆盖这三种语义。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/workflows/graph_controller.py` | 门面 |
| `apps/api/mo_api/services/execution_service.py` | 3 处调用改用门面 |
| `apps/api/mo_api/workflows/execute_graph.py` | `repo_ingest` 加 `destinations` |
| 新建 `apps/api/mo_api/tests/unit/test_graph_controller.py` | 门面单测 + 静态检查 + 拓扑快照 |

## 4. 逐步修改

> **提交划分（粒度审计 2026-10-10）**：提交 1 = 第 1、4 项（新建 `GraphController` 与其测试，不改调用方）；提交 2 = 第 2–3 项（替换 `execution_service.py` 与 `execute_graph.py` 调用点），每个提交后跑 P1-04 契约测试。

1. `graph_controller.py`：

```python
"""The only place that writes LangGraph checkpoint state outside graph execution."""

from __future__ import annotations

from typing import Any

from langgraph.graph import START
from langgraph.types import Command


class GraphController:
    def __init__(self, graph: Any, config: dict) -> None:
        self._graph = graph
        self._config = config

    async def snapshot(self) -> Any:
        return await self._graph.aget_state(self._config)

    async def patch_preserving_route(self, update: dict) -> None:
        """Write values without changing which node runs next.

        update_state without as_node recomputes successors from static edges only;
        nodes routed by Command would lose their route (see P1-04 contract test).
        """
        snapshot = await self.snapshot()
        pending = [str(node) for node in (snapshot.next or ())]
        if pending:
            await self._graph.aupdate_state(self._config, Command(update=update, goto=pending))
        else:
            await self._graph.aupdate_state(self._config, update)

    async def restart_from_start(self, values: dict) -> None:
        """Replace inputs and run the whole graph again on resume."""
        await self._graph.aupdate_state(self._config, values, as_node=START)

    async def reenter_report_node(self) -> None:
        """Schedule report_writer again after a terminal checkpoint without a report."""
        await self._graph.aupdate_state(self._config, {}, as_node="comparison_builder")
```

2. `execution_service.py` 替换（先 `from ..workflows.graph_controller import GraphController`，放在已有 workflows 导入附近）：
   - `:375` → `await GraphController(graph, config).reenter_report_node()`
   - `:1012`（以及它上面的 `from langgraph.graph import START`，如不再使用则删除）→ `await GraphController(graph, config).restart_from_start(refreshed)`
   - `:1014-1026` 整个 `else:` 分支 → 

```python
        else:
            update = {"disabled_node_ids": state.get("disabled_node_ids", [])}
            await GraphController(graph, config).patch_preserving_route(update)
```

   注意：原代码用的是已取得的 `snapshot.next`，门面会重新读取一次快照。两次读取之间没有其他写入（同一协程内），行为一致。保留原注释的要点到门面 docstring 中即可。

3. `execute_graph.py:52`：

```python
    graph.add_node(
        "repo_ingest",
        route_repo_ingest,
        destinations=("repo_ingest", "code_understanding"),
    )
```

4. `test_graph_controller.py`：
   - 复用 P1-04 的桩图写法（可从 `test_execute_graph_resume_contract` 导入 `stub_graph` fixture 不方便，就复制 `_make`/fixture），分别验证 `patch_preserving_route` 在“有待执行节点”和“已结束”两种情况、`restart_from_start`、`reenter_report_node`（暂停在 `comparison_builder` 之后跑完，再调用后 `next == ("report_writer",)`）。
   - 静态检查：

```python
from pathlib import Path

def test_aupdate_state_only_in_controller() -> None:
    package = Path(__file__).resolve().parents[2]
    offenders = []
    for path in package.rglob("*.py"):
        rel = path.relative_to(package).as_posix()
        if rel.startswith("tests/") or rel == "workflows/graph_controller.py":
            continue
        if "aupdate_state(" in path.read_text(encoding="utf-8") or "update_state(" in path.read_text(encoding="utf-8"):
            offenders.append(rel)
    assert offenders == []
```

   - 拓扑快照：断言 `build_execute_graph(InMemorySaver()).get_graph().draw_mermaid()` 包含 `repo_ingest -.-> code_understanding;` 与 `report_writer --> __end__;`。

## 5. 不要改动

- 不改变任何恢复语义、锁、lease、事件发布顺序。
- 不替换 `aget_state` 的只读调用（可选，后续再做）。
- 不改节点实现；不改 `EXECUTE_EDGES`。
- 不改 P1-04 的契约测试。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_graph_controller.py apps/api/mo_api/tests/unit/test_execute_graph_resume_contract.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_plan_flow.py apps/api/mo_api/tests/unit/test_execute_graph.py
```

`rg -n "aupdate_state|update_state\(" apps/api/mo_api --glob '!**/tests/**'` 只应命中 `graph_controller.py`。最后按 README §3 跑第 1 级 testmon（`-n 2`）；本任务改 `execution_service.py`，属于第 2 级触发条件，跑一次快速层（`-n 2`）；全量由 CI 负责。

## 7. 验收清单

- [x] 生产代码中 `aupdate_state` 只在门面出现（静态测试保证）。
- [x] P1-04 契约测试、`test_plan_flow.py` 全部通过。
- [x] Mermaid 导出显示完整拓扑。
- [x] 第 1 级 testmon 通过、推送后 CI `backend-fast`/`backend-full` 通过。

## 8. 回滚

回退提交；门面是纯包装，回退无数据影响。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-05：把执行服务对 LangGraph aupdate_state 的直接调用收敛到门面，行为不变。

1. 新建 apps/api/mo_api/workflows/graph_controller.py，类 GraphController(graph, config)，方法：snapshot()、patch_preserving_route(update)（读快照，有 next 时用 Command(update=update, goto=list(next))，否则直接 aupdate_state(config, update)）、restart_from_start(values)（as_node=START）、reenter_report_node()（aupdate_state(config, {}, as_node="comparison_builder")）。代码见任务文件 §4。
2. apps/api/mo_api/services/execution_service.py：第 375 行附近改为 GraphController(graph, config).reenter_report_node()；第 1012 行附近改为 restart_from_start(refreshed)；第 1014-1026 行的 else 分支改为 patch_preserving_route({"disabled_node_ids": ...})。删除不再使用的局部导入。
3. apps/api/mo_api/workflows/execute_graph.py：repo_ingest 的 add_node 增加 destinations=("repo_ingest", "code_understanding")。
4. 新建 apps/api/mo_api/tests/unit/test_graph_controller.py：用桩节点 + InMemorySaver 测试 4 个方法；静态测试保证 mo_api 非测试代码中只有 graph_controller.py 含 "update_state("；断言 draw_mermaid() 含 "repo_ingest -.-> code_understanding;"。
5. 不要改恢复语义、锁、lease、节点实现、EXECUTE_EDGES，不要改 P1-04 的测试。
6. 运行 test_graph_controller.py、test_execute_graph_resume_contract.py、integration/test_plan_flow.py、unit/test_execute_graph.py，再按 README §3 第 1 级运行 testmon（`--testmon --testmon-forceselect -m "not live_model" -n 2`）；仅当满足第 2 级触发条件（共享基础设施、testmon 选中 >300 例或验收明确要求）时，每个任务跑一次快速层（`-n 2`）；全量由 CI 负责。
```
