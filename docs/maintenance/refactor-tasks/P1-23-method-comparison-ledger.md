# P1-23 方法比较表进入证据账本（逐格论断、关键性、立场判定）

> 阶段：P1。对应：[方法比较设计](../2026-10-10-method-comparison-design.md) §3.4；决定清单 D3（已确认）、M4、M6（均已确认 2026-10-10）。
> 前置：P1-17（账本）、P1-22 提交 2（表在流水线上可用）。P1-18 已合入时同时接入判官。**建议在 P1-19 提交 4（默认 `enforce`）之前合入。** 规模：S–M（2 个提交）。基线：`master` `0d74c8c`。
> 本任务代码为草图（依赖 P1-17 的 `LedgerClaim`/`LedgerLink`，当前 master 尚无），实施时按“核对”确认。

## 1. 目标

1. 纯函数 `table_claims(table)`：每个模型填写的 `filled` 格、每条场景建议、每条冲突说明 → 一条 `LedgerClaim` + 若干 `LedgerLink`（初始 `unverified`）。
2. 关键性（D3）：指标格与场景建议 = `critical`；核心思路、数据需求、冲突 = `non_critical`。服务器格不进账本（M4）。`not_reported` 不是论断。`gap` 格记为论断且无链接（判为 `insufficient`，计缺口）。
3. 账本计算（P1-17 `_record_evidence_ledger` / P1-19 `_compute_ledger`）把这些论断与正文论断合并；P1-18 判官的配对把它们纳入（关键优先，共享 64 对上限）。

## 2. 背景

- P1-17：`services/evidence_ledger.py` 的 `LedgerClaim`（`claim_key, section_key, sentence_id, block_id, ordinal, text, text_hash, kind, criticality, support_claim_ids`）、`LedgerLink`、`summarize`。
- P1-16 表 `report_ledger_claims.kind` 为字符串列，`table_cell` / `table_scenario` / `table_conflict` 无需迁移。
- P1-18 `stance_pairs(claims, links, evidence_text)`：按关键性排序截断。

## 3. 涉及文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/method_comparison_ledger.py` | 新建（提交 1） |
| `apps/api/mo_api/tests/unit/test_method_comparison_ledger.py` | 新建（提交 1） |
| `apps/api/mo_api/services/reader_report_pipeline.py` | 账本计算处合并表论断（提交 2） |

## 4. 步骤

### 提交 1：纯函数

```python
"""Method comparison table -> evidence ledger claims (P1-23)."""

from __future__ import annotations

import hashlib

from ..models.method_comparison import METRIC_COLUMNS, MethodComparisonTable, cell_claim_key
from .evidence_ledger import LedgerClaim, LedgerLink
from .method_comparison_render import COLUMN_TITLES_ZH
from .reader_report_validation import narrative_sentence_hash

CRITICAL_TABLE_COLUMNS = METRIC_COLUMNS  # D3: numeric metric cells are critical
SECTION = "method_comparison"


def _sid(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def table_claims(table: MethodComparisonTable | None) -> tuple[list[LedgerClaim], list[LedgerLink]]:
    if table is None:
        return [], []
    claims: list[LedgerClaim] = []
    links: list[LedgerLink] = []

    def add(key: str, text: str, kind: str, critical: bool, evidence_ids, block: str, ordinal: int) -> None:
        claims.append(LedgerClaim(
            claim_key=key, section_key=SECTION, sentence_id=_sid(key), block_id=block, ordinal=ordinal,
            text=text, text_hash=narrative_sentence_hash(text), kind=kind,
            criticality="critical" if critical else "non_critical", support_claim_ids=(),
        ))
        for eid in dict.fromkeys(evidence_ids):
            links.append(LedgerLink(claim_key=key, evidence_id=eid, support_claim_id="", relationship="support",
                                    origin="method_table"))

    ordinal = 0
    for row in table.rows:
        for cell in row.cells:
            if cell.source != "model" or cell.status == "not_reported":
                continue
            ordinal += 1
            cond = cell.conditions
            where = f"（{cond.dataset}，{cond.hardware}，测量方：{cond.measured_by}）" if cond else ""
            text = f"{row.name} 的{COLUMN_TITLES_ZH[cell.column]}：{cell.value or '（未填）'}{where}"
            key = cell_claim_key(row, cell)
            add(key, text, "table_cell", cell.column in CRITICAL_TABLE_COLUMNS,
                cell.evidence_ids if cell.status == "filled" else (), "method_table", ordinal)
    names = {r.method_id: r.name for r in table.rows}
    for i, s in enumerate(table.scenarios):
        text = f"场景“{s.scenario}”推荐 {'、'.join(names.get(m, m) for m in s.method_ids)}：{s.rationale}"
        add(f"{SECTION}:scenario:{_sid(text)}", text, "table_scenario", True, s.evidence_ids, "method_scenarios", i)
    for i, c in enumerate(table.conflicts):
        text = f"{c.topic}：{c.condition_difference}"
        add(f"{SECTION}:conflict:{_sid(text)}", text, "table_conflict", False,
            [*c.left_evidence_ids, *c.right_evidence_ids], "method_conflicts", i)
    return claims, links
```

核对：`LedgerLink` 的字段名与默认值（P1-17 §4），`relationship` 取值是否与 P1-17 链接一致；`support_claim_id` 若 P1-16 表为非空列，用 `claim_key` 代替空串。

测试 `tests/unit/test_method_comparison_ledger.py`（写法参照 `test_method_comparison.py` 的 `_metric`/`_table`）：

1. 两行表：A 精度 `filled`（e1）、A 核心思路 `filled`（e2）、B 精度 `not_reported`、B 核心思路 `gap`、A 开源代码（server）→ 论断 3 条（A 精度 critical、A 核心思路 non_critical、B 核心思路 non_critical 无链接）；服务器格与 `not_reported` 不出现。
2. 1 条场景 → `table_scenario` 且 critical；1 条冲突 → 两边证据都有链接，non_critical。
3. `claim_key` 稳定（同输入两次相同）且互不重复。
4. 与 P1-17 `summarize` 联用：A 精度链接判 `supports`，B 核心思路无链接 → `insufficient` 计入非关键缺口。

### 提交 2：合入账本计算

- 在 P1-17 `_record_evidence_ledger`（P1-19 后为 `_compute_ledger`）中，`extract_claims(...)` 之后：

```python
            table_claims_, table_links = table_claims(getattr(self, "_comparison_table", None))
            claims = [*claims, *table_claims_]
            links = [*links, *table_links]
```

- P1-18 `stance_pairs` 需要证据原文：表链接的 `evidence_id` 都来自方法比较章证据包，已在 `evidence_text` 映射中；核对映射的构造处，若只收集了正文锚点的证据，补上 `packets["method_comparison"].evidence`。
- P1-11 `gap_summary.gaps`（P1-19 提交 3）：表论断的缺口条目 `section_key="method_comparison"`，前端缺口清单无需改动。
- 测试：流水线用例 `test_method_table_claims_in_ledger`：`on` + 假填表 → `REPORT_EVIDENCE_LEDGER` 日志的 `claims` 计数增加表论断数；`enforce` 下关键表格论断 `insufficient` → 阻断原因 `EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED`。

## 5. 不要碰

- 不改 `CRITICAL_SECTIONS`、`is_critical`（正文规则）、阈值、门禁规则；只新增表论断。
- 服务器格不进账本（M4 若改为 B 再另开任务）。

## 6. 测试

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_method_comparison_ledger.py apps/api/mo_api/tests/unit/test_evidence_ledger.py
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider -n auto apps/api/mo_api/tests/unit/test_reader_report_pipeline.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n auto
```

## 7. 验收

- [ ] 关键性符合 D3；服务器格、`not_reported` 不成论断。
- [ ] 账本计数包含表论断；判官配对包含关键表论断。
- [ ] `enforce` 下关键表论断不受支持即阻断；非关键表缺口计入缺口比例。

## 8. 回滚

回退 2 个提交；或 `REPORT_METHOD_COMPARISON_TABLE=off`（表无模型格 → 无表论断）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-23（第 N 步，共 2 步）：把方法比较表接入证据账本。草图在 docs/maintenance/refactor-tasks/P1-23-method-comparison-ledger.md §4。前置：services/evidence_ledger.py（P1-17）与 services/method_comparison_fill.py（P1-22）必须存在，否则停止。
第 1 步：新建 services/method_comparison_ledger.py 与 4 个用例，按“核对”对齐 LedgerClaim/LedgerLink 字段。提交。
第 2 步：账本计算合并表论断；判官证据原文映射补方法比较章证据；1 个流水线用例。提交。
约束：不改正文关键性规则、阈值、门禁；不调用真实模型。
```
