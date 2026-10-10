# P1-24 方法比较表：渲染、前端与导出

> 阶段：P1。对应：[方法比较设计](../2026-10-10-method-comparison-design.md) §3.5。
> 前置：P1-21（纯渲染函数可先做）、P1-22 提交 2（流水线上有表）。规模：M（3 个提交）。基线：`master` `0d74c8c`。
> 提交 1 的渲染纯函数已在 `0d74c8c` 临时工作树实测（2 个用例通过）。

## 1. 目标

1. 方法比较章 Markdown：导语后**先放表**，然后“可比性说明”“来源之间的分歧”“按场景的建议”，再是散文段落。
2. 快照 `ReportSectionV3` 新增可空字段 `comparison_table`（结构化数据，供前端与以后的交互使用）；无迁移（`sections` 是 JSON 列，`storage/tables.py:196`）。
3. 前端：表格横向滚动、单元格换行、“⚠ 不可直接比较”醒目；类型同步。
4. 导出：Markdown 导出（`routers/report.py:202-222`）自动包含表；加用例证明。

## 2. 背景（`master` `0d74c8c`）

- 阅读版渲染：`services/reader_report_renderer.py:291-302` `render(...)`；章节拼装 `:388-406`（标题、导语、段落、列表、证据链接）；内部 id 会被检查（`_collect_internal_ids`，`:312`），格内只能用 `reader_ref`。
- `ReportSectionV3`：`models/report_v3.py:73-80`；前端 `apps/web/src/types/reportV3.ts:81`。
- 前端渲染：`features/report/components/ReportArticle.tsx:52` → `SafeMarkdown`（`remark-gfm` 已启用，`components/common/SafeMarkdown.tsx:3,38,48`）。
- 导出：`report_service.get_cached_report`（`:149-162`）→ `ReportV3CompatibilityMapper.to_legacy(snapshot, ...)` → `markdown`。

## 3. 涉及文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/method_comparison_render.py` | 新建（提交 1） |
| `apps/api/mo_api/tests/unit/test_method_comparison.py` | 追加渲染用例（提交 1） |
| `apps/api/mo_api/models/report_v3.py` | `ReportSectionV3.comparison_table: MethodComparisonTable \| None = None`（提交 2） |
| `apps/api/mo_api/services/reader_report_renderer.py` | `render(..., comparison_table=None, reader_refs=None)`，方法比较章插入表（提交 2） |
| `apps/api/mo_api/services/reader_report_pipeline.py` | `self.renderer.render(...)`（`:1692`）传入 `self._comparison_table` 与方法比较章 `reader_ref` 映射（提交 2） |
| `apps/web/src/types/reportV3.ts`、`ReportArticle.tsx`、样式 | 类型、表格样式（提交 3） |

## 4. 步骤

### 提交 1：渲染纯函数（已验证）

新建 `apps/api/mo_api/services/method_comparison_render.py`（照抄）：

```python
"""Markdown rendering of the method comparison table (P1-24). Pure."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ..models.method_comparison import METRIC_COLUMNS, MethodComparisonTable, comparable_pair

COLUMN_TITLES_ZH = {
    "core_idea": "核心思路",
    "metric_accuracy": "精度指标",
    "metric_speed": "速度指标",
    "metric_memory": "显存/内存",
    "data_requirements": "数据需求",
    "code_availability": "开源代码",
    "maintenance_activity": "维护活跃度",
    "reproducibility": "复现难度",
}
STATUS_ZH = {"not_reported": "未报告", "gap": "证据不足"}
NOT_COMPARABLE_ZH = "⚠ 不可直接比较"


def _cell_text(value: str) -> str:
    return " ".join(value.replace("|", "\\|").split())


def render_comparison_markdown(
    table: MethodComparisonTable,
    *,
    reader_ref: Mapping[str, str],
    safe: Callable[[str], str] = lambda s: s,
) -> str:
    if not table.rows:
        return "> 方法比较表：暂无可比较的方法（证据不足）。"
    cols = list(table.columns)
    lines = [
        "| 方法 | " + " | ".join(COLUMN_TITLES_ZH[c] for c in cols) + " |",
        "|" + "---|" * (len(cols) + 1),
    ]
    not_comparable = {n.column for n in table.comparability if not n.comparable}
    for row in table.rows:
        cells = []
        for col in cols:
            cell = row.cell(col)
            if cell is None or cell.status != "filled":
                cells.append(STATUS_ZH.get(cell.status if cell else "gap", "证据不足"))
                continue
            refs = "".join(f"[{reader_ref[e]}]" for e in cell.evidence_ids if e in reader_ref)
            text = _cell_text(safe(cell.value))
            if col in METRIC_COLUMNS and cell.conditions is not None:
                cond = cell.conditions
                bits = [b for b in (cond.dataset, cond.hardware) if b]
                if bits:
                    text += f"（{_cell_text(safe('，'.join(bits)))}）"
            if col in not_comparable:
                text += f" {NOT_COMPARABLE_ZH}"
            cells.append(f"{text}{refs}" if text else refs)
        lines.append(f"| {_cell_text(safe(row.name))} | " + " | ".join(cells) + " |")
    out = ["\n".join(lines)]
    notes = [n for n in table.comparability if not n.comparable]
    if notes:
        out.append(
            "**可比性说明**\n"
            + "\n".join(f"- {COLUMN_TITLES_ZH[n.column]}：测量条件不一致（数据集、硬件或测量方不同），只能在同组内比较。" for n in notes)
        )
    if table.conflicts:
        out.append(
            "**来源之间的分歧**\n"
            + "\n".join(
                f"- {_cell_text(safe(c.topic))}：{_cell_text(safe(c.condition_difference))}"
                + "".join(f"[{reader_ref[e]}]" for e in (*c.left_evidence_ids, *c.right_evidence_ids) if e in reader_ref)
                for c in table.conflicts
            )
        )
    if table.scenarios:
        names = {r.method_id: r.name for r in table.rows}
        out.append(
            "**按场景的建议**\n"
            + "\n".join(
                f"- {_cell_text(safe(s.scenario))}：{'、'.join(names.get(m, m) for m in s.method_ids)}。{_cell_text(safe(s.rationale))}"
                + "".join(f"[{reader_ref[e]}]" for e in s.evidence_ids if e in reader_ref)
                + (f"（注意：{_cell_text(safe(s.caveat))}）" if s.caveat else "")
                for s in table.scenarios
            )
        )
    return "\n\n".join(out)
```

测试追加：

```python
from mo_api.services.method_comparison_render import render_comparison_markdown

def test_render_marks_not_comparable_and_escapes():
    t = _table(ComparisonRow(method_id="a", name="A|x", cells=[_metric("metric_accuracy","85%")]),
               ComparisonRow(method_id="b", name="B", cells=[_metric("metric_accuracy","83%", ds="cifar10")]))
    md = render_comparison_markdown(t, reader_ref={"e1": "E1"})
    assert md.splitlines()[0].startswith("| 方法 | 核心思路 |")
    assert "A\\|x" in md and "⚠ 不可直接比较" in md and "[E1]" in md
    assert "证据不足" in md  # missing core_idea cell
    assert "**可比性说明**" in md

def test_render_empty():
    assert "暂无" in render_comparison_markdown(MethodComparisonTable(), reader_ref={})
```

### 提交 2：接入阅读版渲染与快照（草图）

1. `models/report_v3.py`：`from .method_comparison import MethodComparisonTable`；`ReportSectionV3` 加 `comparison_table: MethodComparisonTable | None = None`。核对 `report_v3_repository` 的行↔模型转换是否用 `model_dump(mode="json")`/`model_validate`（是则无需改）。
2. `reader_report_renderer.render` 增加关键字参数 `comparison_table: MethodComparisonTable | None = None`、`reader_refs: Mapping[str, str] | None = None`（默认 None，旧调用方不变）。在 `section_parts = [...]`（`:388-392`）之后、段落循环（`:393`）之前：

```python
            if key == "method_comparison" and comparison_table is not None:
                section_parts.extend([
                    "",
                    render_comparison_markdown(comparison_table, reader_ref=reader_refs or {}, safe=safe),
                ])
```

   并在 `ReportSectionV3(...)` 构造中，`key == "method_comparison"` 时传 `comparison_table=comparison_table`。表中证据 id 加入该章 `evidence_ids`。
3. 核对 `safe(...)` 是否会转义 Markdown 表格字符或删除 `[E1]`；若 `safe` 会处理方括号，改为只对文本部分调用 `safe`（`render_comparison_markdown` 已只对文本调用 `safe`）。核对 `_collect_internal_ids` 的检查不会因 `[E1]` 报错（reader_ref 不是内部 id）。
4. 流水线 `:1692` `self.renderer.render(...)`：传 `comparison_table=self._comparison_table`、`reader_refs={i.evidence_id: i.reader_ref for i in packets["method_comparison"].evidence}`（核对 `packets` 在该处的变量名）。
5. 测试：
   - 渲染器用例：有表时方法比较章 Markdown 中表头行出现在第一段正文之前；`comparison_table` 字段被保存；无表时输出与现在完全一致（用现有渲染测试的快照对比）。
   - 导出用例（`tests/unit/test_report_router*.py` 或现有导出测试旁）：快照含表 → `POST /reports/{task_id}/export` 返回的 Markdown 含 `| 方法 | 核心思路 |`。

### 提交 3：前端

1. `types/reportV3.ts`：新增 `MethodComparisonTable`、`ComparisonRow`、`ComparisonCell` 等接口（字段与后端一致，蛇形命名）；`ReportSectionV3` 加 `comparison_table?: MethodComparisonTable | null`。
2. `SafeMarkdown` 的表格：外层包一个 `overflow-x-auto` 容器（通过 `components` 覆盖 `table` 渲染：`table: ({node, ...props}) => <div className="overflow-x-auto"><table {...props} /></div>`），单元格 `min-w-[8rem] align-top`。核对 `SafeMarkdown` 是否已有 `components` 属性，有则合并。
3. “⚠ 不可直接比较”无需特殊组件（文本已含符号）；在 `ReportArticle.test.tsx` 加用例：章节 Markdown 含表 → 渲染出 `<table>`，并包在可横向滚动的容器中。
4. 运行前端：

```bash
cd apps/web && npm run test:contracts && npm run test:unit && npm run lint && npm run build
```

## 5. 不要碰

- 不改 `report_v3_renderer._render_methods`（旧路径）。
- 不改证据链接、导出路由、`SafeMarkdown` 的清洗规则（只加表格容器）。
- 内部 id 不得出现在 Markdown 中。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_method_comparison.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n auto apps/api/mo_api/tests/unit/test_reader_report_renderer.py apps/api/mo_api/tests/unit/test_reader_report_pipeline.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n auto
```

（若渲染器测试文件名不同，先 `rg -l "ReaderReadyReportRenderer" apps/api/mo_api/tests`。）

## 7. 验收

- [ ] 方法比较章：表在正文之前，格内有 [E#] 引用，不可比较列有标记与说明，场景建议与分歧段落出现。
- [ ] 无表时所有现有渲染测试不变。
- [ ] 前端显示表格且可横向滚动；导出 Markdown 含表。

## 8. 回滚

回退 3 个提交；或 `REPORT_METHOD_COMPARISON_TABLE=off`（仍渲染服务器预填列；若要完全不显示表，回退提交 2）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-24（第 N 步，共 3 步）：方法比较表的渲染、前端与导出。代码见 docs/maintenance/refactor-tasks/P1-24-method-comparison-render-export.md §4。
第 1 步：新建 services/method_comparison_render.py 与渲染用例（照抄）。提交。（只需 P1-21 已合入。）
第 2 步：需 P1-22 提交 2 已合入：ReportSectionV3.comparison_table、渲染器插入表、流水线传参、渲染与导出用例。按“核对”确认。提交。
第 3 步：前端类型、表格横向滚动、组件用例；运行前端四项检查。提交。
约束：不改旧渲染路径与导出路由；Markdown 中不得出现内部 id。
```
