# P2-04 对账、读切换与旧表下线

> 阶段：P2。对应：主文档 ARCH-002 “迁移与兼容”第 3–5 步（P2-d）。前置：P2-03（影子投影已开启并运行至少一个版本周期）。规模：L，分 3 个子阶段，**每个子阶段单独发布、单独评审**。
> 子阶段 C（停写旧表/删表）涉及数据形态变更，必须由仓库负责人批准；弱模型只按本文件执行 A、B，C 只准备草案。

## 1. 目标

- **A 对账**：脚本逐任务比较“旧表 → 期望投影”与“新表实际内容”，以及三个读模型在两边的结果；差异为 0 才允许进入 B。
- **B 读切换**：三条读路径改为可配置：`legacy`（默认）、`shadow_compare`（两边都算、记录差异、返回旧结果）、`runs`（返回新结果）。
  1. 报告进度中的恢复摘要（中断、允许动作、是否需确认扣费）。
  2. 任务阻塞投影（P0-05 的 `public_task_blocking`）。
  3. 授权剩余时间 `grant_remaining_seconds`。
- **C 下线（草案）**：写路径改为直接写新聚合、停写旧表、下一个大版本删表。

## 2. 背景

- 投影器：P2-03 `storage/run_projection.py`（`_projected_rows(conn, task_id)`、`project_task`）。
- 读路径 1：`services/report_progress.py:191-216` `ReportProgressService._recovery_boundary`（读 `PendingInterruptRepository.get_active` + `ExecutionBoundaryTable` + `claimed_start_intent`），`:237-290` `_with_recovery` 用 `recovery_allowed_actions` 计算动作。
- 读路径 2：`services/task_blocking.py`（P0-05 新建）`public_task_blocking`。
- 读路径 3：`services/report_budget.py:742` `grant_remaining_seconds(engine, grant_id, now)` 读 `report_budget_grants.deadline_at`。
- 主文档指标：`decision_rejected_total{reason}` 非零即告警。

## 3. 要改的文件

| 子阶段 | 文件 | 改动 |
|---|---|---|
| A | 新建 `apps/api/mo_api/storage/run_reconcile.py` | 对账逻辑 + CLI |
| A | 新建 `apps/api/mo_api/tests/unit/test_run_reconcile.py` | 测试 |
| B | 新建 `apps/api/mo_api/services/run_read_model.py` | 三个新读函数 |
| B | `config.py` | `execution_control_read_model` |
| B | `report_progress.py`、`task_blocking.py`、`report_budget.py` | 按开关分流 |
| C | 只写设计文档 `docs/maintenance/<日期>-run-aggregate-write-switch.md` | 草案 |

## 4. 逐步修改

### 子阶段 A：对账

`run_reconcile.py`：

```python
"""Compare legacy-derived expectations with run_* rows. Read-only."""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy.engine import Connection

from .run_projection import RUN_TABLES, _projected_rows

_PK = {
    "runs": "run_id", "run_attempts": "attempt_id", "run_calls": "call_id", "run_grants": "grant_id",
    "run_interrupts": "interrupt_id", "run_decisions": "decision_id", "run_audit": "audit_id",
}


@dataclass
class TaskDiff:
    task_id: str
    missing: list[str] = field(default_factory=list)      # "table:pk"
    unexpected: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)       # "table:pk:column"


def _norm(value):
    if isinstance(value, str):
        try:
            return json.loads(value) if value[:1] in "[{" else value
        except ValueError:
            return value
    if isinstance(value, bool):
        return int(value)
    return value


def reconcile_task(conn: Connection, task_id: str) -> TaskDiff:
    diff = TaskDiff(task_id)
    expected: dict[str, dict[str, dict]] = defaultdict(dict)
    for table, row in _projected_rows(conn, task_id):
        expected[table][str(row[_PK[table]])] = row
    for table in RUN_TABLES:
        actual = {
            str(r[_PK[table]]): dict(r)
            for r in (row._mapping for row in conn.exec_driver_sql(f"SELECT * FROM {table} WHERE task_id = ?", (task_id,)))
        }
        for pk in expected[table].keys() - actual.keys():
            diff.missing.append(f"{table}:{pk}")
        for pk in actual.keys() - expected[table].keys():
            diff.unexpected.append(f"{table}:{pk}")
        for pk in expected[table].keys() & actual.keys():
            for column, value in expected[table][pk].items():
                if _norm(value) != _norm(actual[pk].get(column)):
                    diff.changed.append(f"{table}:{pk}:{column}")
    return diff


def reconcile_all(conn: Connection) -> list[TaskDiff]:
    task_ids = [r[0] for r in conn.exec_driver_sql("SELECT id FROM tasks ORDER BY id")]
    return [d for d in (reconcile_task(conn, t) for t in task_ids) if d.missing or d.unexpected or d.changed]
```

CLI：`python -m mo_api.storage.run_reconcile [--repair]`：打印每个有差异的任务（只打印表名、主键、列名，**不打印值**），退出码 = 0（无差异）或 1；`--repair` 对有差异的任务调用 `project_task` 重建，再对账一次。

时间列比较：若 P1-07 已完成，两边都是 UTC aware；否则 `_norm` 中把 `datetime` 和 ISO 字符串统一成 `isoformat()` 再比较（遇到时先写测试复现再改）。

### 子阶段 B：读切换

`config.py`：

```python
    execution_control_read_model: Literal["legacy", "shadow_compare", "runs"] = "legacy"
```

`services/run_read_model.py`：

```python
"""Read models over run_* aggregates. Must return the same shape as the legacy readers."""

from __future__ import annotations

import logging
from datetime import datetime

from sqlmodel import Session, select

from ..storage.run_tables import RunGrantTable, RunInterruptTable

logger = logging.getLogger(__name__)
_ACTIVE = ("waiting_user", "resume_pending")


def active_report_recovery(session: Session, task_id: str) -> RunInterruptTable | None:
    statement = (
        select(RunInterruptTable)
        .where(RunInterruptTable.task_id == task_id)
        .where(RunInterruptTable.kind == "report_recovery")
        .where(RunInterruptTable.status.in_(_ACTIVE))
        .order_by(RunInterruptTable.created_at.desc())
    )
    return session.exec(statement).first()


def recovery_actions(row: RunInterruptTable) -> tuple[list[str], bool]:
    return list(row.allowed_actions or []), bool(row.requires_charge_ack)


def grant_deadline(session: Session, grant_id: str) -> datetime | None:
    row = session.get(RunGrantTable, grant_id)
    return None if row is None else row.deadline_at


def read_mode() -> str:
    from ..config import get_settings
    return str(getattr(get_settings(), "execution_control_read_model", "legacy"))


def compare(name: str, task_id: str, legacy, runs) -> None:
    if legacy != runs:
        logger.warning("RUN_READ_MODEL_DIFF read=%s task=%s", name, task_id)
```

接线模式（三处相同）：

```python
mode = read_mode()
legacy_value = <原有计算>
if mode == "legacy":
    return legacy_value
runs_value = <用 run_read_model 计算，形状与 legacy_value 相同>
if mode == "shadow_compare":
    compare("<读路径名>", task_id, legacy_value, runs_value)
    return legacy_value
return runs_value
```

- 读路径 1：在 `_with_recovery` 里，`actions, ack = recovery_allowed_actions(...)` 之后按上面模式比较 `(actions, ack)` 与 `recovery_actions(active_report_recovery(...))`。`_recovery_boundary` 的 `claimed_start_intent` 判断**保持旧逻辑**（它依赖任务状态，B 阶段不迁移）。
- 读路径 2：`public_task_blocking` 中 `pending_interrupt` 相关字段同理。
- 读路径 3：`grant_remaining_seconds` 只有 `engine` 没有 `session`；用 `with Session(engine) as session:` 读 `grant_deadline`，再套同样的剩余秒数计算。

顺序：先部署 `shadow_compare` 观察一个版本周期，`RUN_READ_MODEL_DIFF` 为 0 且对账为 0，再切 `runs`。

### 子阶段 C：下线（只写草案，不实现）

草案需覆盖：

1. 写路径迁移顺序（建议：grants → calls → interrupts/decisions → attempts → runs），每步用新聚合写入 + 反向投影到旧表（保持旧读路径可用），每步一个开关。
2. 停写旧表的条件：所有读路径都在 `runs` 模式运行一个版本周期、对账差异 0、`decision_rejected_total` 为 0。
3. 删表范围只限 P2-03 的 13 张执行控制旧表；**不得删除** P1-16 的 `report_ledger_claims`/`report_ledger_links` 与 P1-11 的快照列。删表迁移放在下一个大版本，删除前导出旧表到归档文件，`downgrade` 只能重建空表（写明这是不可逆操作）。
4. 验收：执行控制表 ≤ 7；`report_budget.py` + `report_generation_failure.py` + `report_operation_close.py` 行数合计下降 ≥ 40%。

## 5. 不要改动

- A、B 阶段不改任何写路径、不删任何旧表或旧列。
- `_recovery_boundary` 中与任务状态、开始意图相关的判断。
- 默认读模式必须是 `legacy`。
- C 阶段不写代码。

## 6. 测试

- `test_run_reconcile.py`：
  1. 投影后对账为空；
  2. 手工改一行新表的列 → 报告 `changed`；删一行 → `missing`；多插一行 → `unexpected`；
  3. `--repair` 后对账为空；
  4. CLI 输出不包含任何列值（用一个含特殊字符串的值断言它不出现在输出中）。
- 读切换：对三条读路径分别写参数化测试（`legacy`/`shadow_compare`/`runs`），在投影开启的同一数据上三种模式返回值相等；`shadow_compare` 下人为制造差异时出现 `RUN_READ_MODEL_DIFF` 日志（`caplog`）且返回旧值。
- 全量：

```bash
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
EXECUTION_CONTROL_PROJECTION=true EXECUTION_CONTROL_READ_MODEL=shadow_compare apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
EXECUTION_CONTROL_PROJECTION=true EXECUTION_CONTROL_READ_MODEL=runs apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

三种组合都必须全绿。

## 7. 验收清单

- [ ] A：对账脚本在数据库副本上运行，差异为 0（或修复后为 0），结果记录到 `docs/context/MO_Process.md`。
- [ ] B：三种读模式下全量离线测试通过；默认仍为 `legacy`。
- [ ] B：`shadow_compare` 观察期内无 `RUN_READ_MODEL_DIFF`。
- [ ] C：草案文档已提交评审，未写代码。

## 8. 回滚

读模式切回 `legacy` 即可；A、B 没有数据变更。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P2-04 子阶段 A 和 B：执行控制新聚合的对账与读切换。不改任何写路径，不删任何表。默认读模式 legacy。
完整代码在 docs/maintenance/refactor-tasks/P2-04-reconcile-read-switch-retire.md §4。

A 步：新建 apps/api/mo_api/storage/run_reconcile.py（reconcile_task、reconcile_all、CLI，--repair 调用 project_task；输出只含表名/主键/列名，不含值）。写 test_run_reconcile.py 的 4 个用例。提交。
B 步：config.py 加 execution_control_read_model: Literal["legacy","shadow_compare","runs"]="legacy"。新建 services/run_read_model.py。按文档的“三种模式”模板分别改 report_progress._with_recovery 的动作计算、task_blocking.public_task_blocking、report_budget.grant_remaining_seconds。_recovery_boundary 中与开始意图相关的判断保持不变。写参数化测试。提交。

不要做子阶段 C（停写旧表、删表）；那需要仓库负责人批准。
每步运行文档 §6 的三条全量测试命令，都必须通过。
```
