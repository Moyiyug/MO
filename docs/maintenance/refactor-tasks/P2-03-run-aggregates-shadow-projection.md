# P2-03 执行控制 7 张聚合表与影子投影（“双写”）

> 阶段：P2。对应：主文档 ARCH-002 “目标架构”“数据模型”“迁移与兼容”第 2 步（P2-c）。前置：P1-06（Alembic）、P1-07（UTC 时间）、P2-01、P2-02；迁移链上还要求 P1-16（`0002_evidence_ledger`）与 P1-11（`0003_publication_level`）已合入。规模：L（5 个提交）。
> 默认**关闭**（`EXECUTION_CONTROL_PROJECTION=false`）。新表只写不读；任何读路径都不改。
> **2026-10-10 与 P1 对齐**：迁移链为 `0001_baseline`（P1-06）→ `0002_evidence_ledger`（P1-16）→ `0003_publication_level`（P1-11）→ **`0004_run_aggregates`（本任务）**。P1-16 的 `report_ledger_claims`/`report_ledger_links` 是**报告证据账本**，不是执行控制表：**不在本任务的 13 张旧表中、不投影、不对账**（注意别和 `report_transport_ledger` 混淆）。投影源表清单以本文 §2 的 13 张为准。

## 1. 目标

1. 新建 7 张聚合表：`runs`、`run_attempts`、`run_calls`、`run_grants`、`run_interrupts`、`run_decisions`、`run_audit`。
2. 实现**确定性投影器** `project_task(connection, task_id)`：从 13 张旧表读取该任务的全部行，删除并重建该任务在新表中的行。幂等：执行多次结果相同。
3. “双写”用投影实现，而不是改每个写入点：
   - ORM 写入：在 `Session` 的 `after_flush` 收集被改动的任务，在 `after_flush_postexec` 中、**同一事务内**重建投影（已用最小原型验证：提交后投影更新、回滚时投影一起回滚）。
   - 原始 SQL 写入（`report_budget.py` 中 13 处）：在同一连接内调用 `project_operation(connection, operation_key)`。
4. 一次性回填命令：`python -m mo_api.storage.run_projection backfill`。

为什么用投影而不是在每个服务里写两遍：旧表仍是唯一事实来源，新表永远可以从旧表重建；投影出错只影响影子数据，P2-04 的对账脚本会发现。

## 2. 背景

13 张旧表（列名已从代码核对）：

| 旧表 | 主键 | 列 |
|---|---|---|
| `execution_leases` | task_id | owner_id, acquired_at, heartbeat_at, expires_at |
| `pending_interrupts` | id | task_id, node, kind, status, reason, required_action, risk, idempotency_key, created_at, resolved_at |
| `execution_boundaries` | interrupt_id | task_id, plan_version, input_fingerprint, failure_code, failure_data |
| `execution_start_intents` | id | task_id, plan_version, interrupt_id, input_fingerprint, approved_budget_id, idempotency_key, payload_hash, status, requested_at |
| `report_generation_operations` | operation_key | task_id, owner_id, status, started_at, completed_at, report_id, error_summary, reader_contract_version |
| `research_generation_operations` | operation_key | task_id, owner, target_kind, target_key, base_version, input_fingerprint, status, result_artifact_ids, result_snapshot_id, started_at, completed_at, error_summary |
| `report_generation_stages` | id | operation_key, task_id, plan_version, artifact_source_fingerprint, stage_name, section_key, input_fingerprint, prompt_version, logical_route, model_profile_id, status, attempt_number, structured_output, output_fingerprint, error_summary, output_validation_status, failure_data, created_at, updated_at |
| `report_transport_ledger` | ledger_id | operation_key, logical_call_id, transport_attempt_id, parent_call_id, request_state, issue_fingerprint, repair_strategy, grant_id, stage_key, created_at |
| `report_call_reservations` | reservation_id | operation_key, stage_key, attempt, state, created_at, grant_id |
| `report_budget_grants` | id | task_id, plan_version, research_fingerprint, interrupt_id, source_request_id, mode, max_logical_calls, max_transport_attempts, max_wall_seconds, activated_at, deadline_at, acknowledge_unknown, status |
| `report_recovery_requests` | id | task_id, interrupt_id, idempotency_key, payload_hash, decision, created_at |
| `report_regeneration_plans` | id | task_id, idempotency_key, payload_hash, plan, status, created_at |
| `report_operation_reconciliation_audits` | id | task_id, operation_key, evidence, previous_reader_status, previous_research_status, applied_status, created_at |

- 状态枚举：`ReportGenerationStatus` / `GenerationOperationStatus` / 阶段状态都是 `running|completed|failed|needs_review`；`InterruptKind = step_approval|replan|report_recovery`；`InterruptStatus = requested|waiting_user|resume_pending|resolved`。
- 原始 SQL 写入点（`services/report_budget.py`）：`:61`、`:79`、`:994` INSERT reservations；`:161`、`:950` INSERT ledger；`:125`、`:820`、`:1210`、`:1339` UPDATE reservations；`:266`、`:834`、`:1311`、`:1323` UPDATE ledger。（`storage/db.py` 中的 UPDATE/INSERT 属于旧库就地升级，不处理。）

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| 新建 `apps/api/mo_api/storage/run_tables.py` | 7 个 SQLModel 表 |
| 新建 `apps/api/mo_api/storage/run_projection.py` | 投影器、事件钩子、回填 CLI |
| `apps/api/mo_api/storage/alembic/env.py` | 导入 `run_tables` 注册元数据 |
| 新建 `apps/api/mo_api/storage/alembic/versions/0004_run_aggregates.py` | 迁移 |
| `apps/api/mo_api/services/report_budget.py` | 13 处原始写入后各加一行 |
| `apps/api/mo_api/config.py` | `execution_control_projection: bool = False` |
| `apps/api/mo_api/main.py` | 启动时按开关安装钩子 |
| 新建 `apps/api/mo_api/tests/unit/test_run_projection.py` | 测试 |

## 4. 逐步修改

### 提交 1：新表

`storage/run_tables.py`（每张表都带 `task_id`、`source_table`、`source_id`，便于按任务重建与对账）：

```python
"""ExecutionControl aggregates. Shadow projection of legacy control tables (P2-03)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


class RunTable(SQLModel, table=True):
    __tablename__ = "runs"
    run_id: str = Field(primary_key=True)            # operation_key，或 "execute:<task_id>"
    task_id: str = Field(index=True)
    kind: str                                        # report | research | execute
    state: str                                       # running | succeeded | failed | needs_review
    owner_id: str | None = None
    plan_version: int | None = None
    input_fingerprint: str | None = None
    checkpoint_ref: str | None = None                # P2-04 之后才使用
    lease_heartbeat_at: datetime | None = None
    lease_expires_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    error_summary: str | None = None
    detail: dict | None = Field(default=None, sa_column=Column(JSON))
    legacy_incomplete: bool = False
    source_table: str
    source_id: str


class RunAttemptTable(SQLModel, table=True):
    __tablename__ = "run_attempts"
    attempt_id: str = Field(primary_key=True)
    run_id: str = Field(index=True)
    task_id: str = Field(index=True)
    stage: str
    section_key: str | None = None
    attempt_number: int = 1
    outcome: str                                     # running | ok | failed | needs_review
    issue_codes: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    input_fingerprint: str | None = None
    prompt_version: str | None = None
    model_profile_id: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    source_table: str
    source_id: str


class RunCallTable(SQLModel, table=True):
    __tablename__ = "run_calls"
    call_id: str = Field(primary_key=True)
    run_id: str = Field(index=True)
    task_id: str = Field(index=True)
    call_kind: str                                   # transport | reservation
    grant_id: str | None = Field(default=None, index=True)
    stage_key: str | None = None
    logical_call_id: str | None = None
    transport_attempt_id: str | None = None
    parent_call_id: str | None = None
    attempt: int | None = None
    request_state: str
    issue_fingerprint: str | None = None
    repair_strategy: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost: float | None = None
    created_at: datetime | None = None
    source_table: str
    source_id: str


class RunGrantTable(SQLModel, table=True):
    __tablename__ = "run_grants"
    grant_id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    interrupt_id: str | None = None
    source: str                                      # 旧表 mode
    status: str
    plan_version: int | None = None
    max_logical_calls: int
    max_transport_attempts: int
    max_wall_seconds: int
    acknowledge_unknown: bool = False
    activated_at: datetime | None = None
    deadline_at: datetime | None = None
    detail: dict | None = Field(default=None, sa_column=Column(JSON))
    source_table: str
    source_id: str


class RunInterruptTable(SQLModel, table=True):
    __tablename__ = "run_interrupts"
    interrupt_id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    kind: str
    status: str
    node: str | None = None
    reason_code: str | None = None                   # boundary.failure_code
    failure_data: dict | None = Field(default=None, sa_column=Column(JSON))
    plan_version: int | None = None
    input_fingerprint: str | None = None
    allowed_actions: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    requires_charge_ack: bool = False
    idempotency_key: str | None = None
    created_at: datetime | None = None
    resolved_at: datetime | None = None
    source_table: str
    source_id: str


class RunDecisionTable(SQLModel, table=True):
    __tablename__ = "run_decisions"
    decision_id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    interrupt_id: str | None = Field(default=None, index=True)
    decision_kind: str                               # start_intent | recovery | regeneration_plan
    status: str | None = None
    grant_id: str | None = None
    idempotency_key: str | None = None
    payload_hash: str | None = None
    detail: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime | None = None
    source_table: str
    source_id: str


class RunAuditTable(SQLModel, table=True):
    __tablename__ = "run_audit"
    audit_id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    run_id: str | None = None
    evidence: dict | None = Field(default=None, sa_column=Column(JSON))
    previous_reader_status: str | None = None
    previous_research_status: str | None = None
    applied_status: str | None = None
    created_at: datetime | None = None
    source_table: str
    source_id: str
```

与主文档 ER 图的差异（有意为之，写入 PR 描述）：`report_regeneration_plans` 没有 operation 关联，投影为 `run_decisions`（`decision_kind="regeneration_plan"`），而不是 attempt 的字段；`execution_leases` 投影为 `kind="execute"` 的 run 的租约列。

旧表里 `evidence`、`decision`、`plan`、`failure_data`、`result_artifact_ids` 是 JSON 列，投影时原样复制到 `detail`/`evidence`/`failure_data`。若 P1-07 已完成，在本文件末尾调用 `apply_utc_datetime(SQLModel.metadata)` 的方式与其它表模块一致（`rg -n "apply_utc_datetime" apps/api/mo_api/storage`）。

迁移 `0004_run_aggregates.py`：`down_revision` 为当前 head（`python -m mo_api.storage.migrate current` 查看；若 P1-16、P1-11 已合入则是 `0003_publication_level`）。用 autogenerate 生成（`env.py` 先导入 `run_tables`），检查只包含 7 个 `create_table` 和索引；`downgrade` 删除这 7 张表。

### 提交 2：投影器（纯函数，可单测）

`storage/run_projection.py` 的核心结构：

```python
"""Deterministic shadow projection: legacy control tables -> run_* aggregates."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable

from sqlalchemy.engine import Connection

logger = logging.getLogger(__name__)

RUN_TABLES = ("runs", "run_attempts", "run_calls", "run_grants", "run_interrupts", "run_decisions", "run_audit")
LEGACY_TABLES = frozenset({
    "execution_leases", "pending_interrupts", "execution_boundaries", "execution_start_intents",
    "report_generation_operations", "research_generation_operations", "report_generation_stages",
    "report_transport_ledger", "report_call_reservations", "report_budget_grants",
    "report_recovery_requests", "report_regeneration_plans", "report_operation_reconciliation_audits",
})
_RUN_STATE = {"running": "running", "completed": "succeeded", "failed": "failed", "needs_review": "needs_review"}
_ATTEMPT_OUTCOME = {"running": "running", "completed": "ok", "failed": "failed", "needs_review": "needs_review"}


def _rows(conn: Connection, sql: str, params: tuple) -> list[dict]:
    return [dict(row._mapping) for row in conn.exec_driver_sql(sql, params)]


def _json(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def _insert(conn: Connection, table: str, row: dict) -> None:
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    values = tuple(json.dumps(v) if isinstance(v, (dict, list)) else v for v in row.values())
    conn.exec_driver_sql(f"INSERT INTO {table} ({columns}) VALUES ({marks})", values)


def project_task(conn: Connection, task_id: str) -> None:
    """Delete then rebuild every run_* row of one task, in the caller's transaction."""
    for table in RUN_TABLES:
        conn.exec_driver_sql(f"DELETE FROM {table} WHERE task_id = ?", (task_id,))
    for table, row in _projected_rows(conn, task_id):
        _insert(conn, table, row)


def _projected_rows(conn: Connection, task_id: str) -> Iterable[tuple[str, dict]]:
    yield from _runs(conn, task_id)
    yield from _attempts(conn, task_id)
    yield from _calls(conn, task_id)
    yield from _grants(conn, task_id)
    yield from _interrupts(conn, task_id)
    yield from _decisions(conn, task_id)
    yield from _audit(conn, task_id)
```

每个 `_xxx` 函数按 §2 的列表逐列映射。示例（其余照此写）：

```python
def _runs(conn, task_id):
    for r in _rows(conn, "SELECT * FROM report_generation_operations WHERE task_id = ?", (task_id,)):
        state = _RUN_STATE.get(r["status"], "needs_review")
        yield "runs", {
            "run_id": r["operation_key"], "task_id": task_id, "kind": "report", "state": state,
            "owner_id": r["owner_id"], "started_at": r["started_at"], "completed_at": r["completed_at"],
            "error_summary": r["error_summary"],
            "detail": {"report_id": r["report_id"], "reader_contract_version": r["reader_contract_version"]},
            "legacy_incomplete": r["status"] not in _RUN_STATE,
            "source_table": "report_generation_operations", "source_id": r["operation_key"],
        }
    for r in _rows(conn, "SELECT * FROM research_generation_operations WHERE task_id = ?", (task_id,)):
        yield "runs", {
            "run_id": r["operation_key"], "task_id": task_id, "kind": "research",
            "state": _RUN_STATE.get(r["status"], "needs_review"), "owner_id": r["owner"],
            "plan_version": r["base_version"], "input_fingerprint": r["input_fingerprint"],
            "started_at": r["started_at"], "completed_at": r["completed_at"], "error_summary": r["error_summary"],
            "detail": {"target_kind": r["target_kind"], "target_key": r["target_key"],
                       "result_artifact_ids": _json(r["result_artifact_ids"]),
                       "result_snapshot_id": r["result_snapshot_id"]},
            "legacy_incomplete": r["status"] not in _RUN_STATE,
            "source_table": "research_generation_operations", "source_id": r["operation_key"],
        }
    for r in _rows(conn, "SELECT * FROM execution_leases WHERE task_id = ?", (task_id,)):
        yield "runs", {
            "run_id": f"execute:{task_id}", "task_id": task_id, "kind": "execute", "state": "running",
            "owner_id": r["owner_id"], "started_at": r["acquired_at"],
            "lease_heartbeat_at": r["heartbeat_at"], "lease_expires_at": r["expires_at"],
            "source_table": "execution_leases", "source_id": task_id,
        }
```

其余映射要点：

- `_attempts`：`report_generation_stages` → `attempt_id=id, run_id=operation_key, stage=stage_name, outcome=_ATTEMPT_OUTCOME.get(status, "needs_review"), issue_codes=(_json(failure_data) or {}).get("issue_codes", [])`，其余同名列直接复制。
- `_calls`：ledger → `call_kind="transport", call_id=ledger_id, run_id=operation_key`；reservations → `call_kind="reservation", call_id=reservation_id, request_state=state, attempt=attempt`。这两张表没有 `task_id` 列，用 `WHERE operation_key IN (SELECT operation_key FROM report_generation_operations WHERE task_id = ? UNION SELECT operation_key FROM research_generation_operations WHERE task_id = ?)` 取行。
- `_grants`：`report_budget_grants` → `grant_id=id, source=mode`，`detail={"research_fingerprint", "source_request_id"}`。
- `_interrupts`：`pending_interrupts LEFT JOIN execution_boundaries ON interrupt_id = id`；`reason_code=failure_code`；当 `kind == "report_recovery"` 时 `allowed_actions, requires_charge_ack = recovery_allowed_actions(failure_code=..., failure_data=_json(failure_data))`（从 `mo_api.services.report_operation_close` 函数内导入，避免循环导入），否则 `[]`/`False`。
- `_decisions`：start_intents（`decision_kind="start_intent", grant_id=approved_budget_id, created_at=requested_at`，`detail={"plan_version","input_fingerprint"}`）；recovery_requests（`decision_kind="recovery", detail=_json(decision), grant_id=(_json(decision) or {}).get("grant_id")`）；regeneration_plans（`decision_kind="regeneration_plan", detail=_json(plan)`）。
- `_audit`：`audit_id=id, run_id=operation_key, evidence=_json(evidence)`。
- `source_table`/`source_id` 每行必填。

再加：

```python
def task_id_for_operation(conn: Connection, operation_key: str) -> str | None:
    for table in ("report_generation_operations", "research_generation_operations"):
        row = conn.exec_driver_sql(f"SELECT task_id FROM {table} WHERE operation_key = ?", (operation_key,)).first()
        if row is not None:
            return row[0]
    return None


def project_operation(conn: Connection, operation_key: str) -> None:
    if not projection_enabled():
        return
    task_id = task_id_for_operation(conn, operation_key)
    if task_id is not None:
        _safe_project(conn, task_id)


def projection_enabled() -> bool:
    from ..config import get_settings
    return bool(getattr(get_settings(), "execution_control_projection", False))


def _safe_project(conn: Connection, task_id: str) -> None:
    try:
        project_task(conn, task_id)
    except Exception:  # shadow data must never break a business write
        logger.warning("RUN_PROJECTION_FAILED task=%s", task_id, exc_info=True)
```

注意 `_safe_project` 吞掉异常时可能留下半成品投影；这由 P2-04 的对账发现并重建，不影响旧表。

### 提交 3：ORM 钩子与原始 SQL 接线

`run_projection.py` 追加：

```python
import itertools

from sqlalchemy import event
from sqlmodel import Session

_INSTALLED = False


def _task_of(obj) -> str | None:
    task_id = getattr(obj, "task_id", None)
    if task_id:
        return task_id
    return None   # ledger/reservation 走原始 SQL，不经过 ORM


def _after_flush(session, _ctx) -> None:
    touched = session.info.setdefault("run_projection_tasks", set())
    for obj in itertools.chain(session.new, session.dirty, session.deleted):
        if getattr(type(obj), "__tablename__", None) in LEGACY_TABLES:
            task_id = _task_of(obj)
            if task_id:
                touched.add(task_id)


def _after_flush_postexec(session, _ctx) -> None:
    tasks = session.info.pop("run_projection_tasks", set())
    if not tasks:
        return
    conn = session.connection()
    for task_id in sorted(tasks):
        _safe_project(conn, task_id)


def install_projection_hooks() -> None:
    global _INSTALLED
    if _INSTALLED or not projection_enabled():
        return
    event.listen(Session, "after_flush", _after_flush)
    event.listen(Session, "after_flush_postexec", _after_flush_postexec)
    _INSTALLED = True
```

`main.py` 在 `init_db()` 之后调用 `install_projection_hooks()`。

`report_budget.py` 的 13 处原始写入：每处 `with engine.begin() as connection:`（或同等写法）块内、写入语句之后加一行（变量名以该处实际为准）：

```python
            project_operation(connection, operation_key)
```

`with engine.begin()` 只出现在 `:122`、`:148`、`:263`、`:545`、`:817`；其余写入点位于接收 `connection` 参数的函数中（如 `:61`、`:79`、`:950`、`:994`、`:1210`、`:1311`、`:1323`、`:1339`），在该写入语句之后用同一个连接调用即可。某处拿不到 `operation_key` 时，**停下来报告**，不要猜。

文件顶部：`from ..storage.run_projection import project_operation`（若引起循环导入，改为函数内导入）。**只加这一行，不改 SQL**。

### 提交 4：回填 CLI

```python
def backfill(engine) -> int:
    with engine.begin() as conn:
        task_ids = [r[0] for r in conn.exec_driver_sql("SELECT id FROM tasks ORDER BY id")]
        for task_id in task_ids:
            project_task(conn, task_id)
    return len(task_ids)


if __name__ == "__main__":
    import argparse

    from .db import get_engine

    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backfill"])
    parser.parse_args()
    print(f"projected tasks={backfill(get_engine())}")
```

（任务表名用 `rg -n "__tablename__ = \"tasks\"" apps/api/mo_api/storage/tables.py` 确认。）只在数据库副本上演练。

### 提交 5：配置与文档

`config.py`：`execution_control_projection: bool = False`；`.env.example` 注释；`docs/context/MO_Backend.md` 增加一段“执行控制影子投影”的说明。

## 5. 不要改动

- 13 张旧表的结构与任何读取路径。
- `report_budget.py` 中的 SQL 语句本身（只加投影调用行）。
- 不删除、不迁移旧数据；回填只写新表。
- 开关默认 `False`。

## 6. 测试

`tests/unit/test_run_projection.py`：

1. 建临时库（`SQLModel.metadata.create_all`，并 `import mo_api.storage.run_tables`），用现有仓储/表类插入一组覆盖 13 张表的样例行（可复用 `tests/integration/test_report_recovery_lifecycle.py` 的 `_seed` 和 `ReportRecoveryService.open_wait`、`decide` 生成中断、边界、授权、恢复请求）。
2. `project_task` 两次，新表内容完全相同（幂等）；每张新表的行数等于对应旧表行数之和。
3. 未知状态（直接 SQL 把 operation 状态改成 `"weird"`）→ `state="needs_review"`、`legacy_incomplete=1`。
4. 钩子：`monkeypatch` 开关为 True 并 `install_projection_hooks()`，ORM 提交后投影自动更新；`session.rollback()` 后投影不变（原型已验证）。测试结束移除监听（`event.remove`）避免影响其它测试。
5. 原始 SQL 路径：调用 `report_budget` 中一个写 ledger 的公开函数后，`run_calls` 出现对应行。
6. 投影器抛异常（monkeypatch `_projected_rows`）时，业务写入仍成功提交。
7. 开关为 False：新表始终为空。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_run_projection.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
EXECUTION_CONTROL_PROJECTION=true apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

最后一条：开关打开时全量测试也必须通过（证明影子写入不影响业务）。

## 7. 验收清单

- [ ] 迁移可升可降；7 张新表建立。
- [ ] 开关关闭/打开两种情况下全量离线测试都通过。
- [ ] 投影幂等；回滚时投影一并回滚。
- [ ] 13 处原始写入都接了 `project_operation`（`rg -c "project_operation" apps/api/mo_api/services/report_budget.py` ≥ 13）。
- [ ] 回填只在副本上演练过，并记录耗时。

## 8. 回滚

关闭开关即停止写入；回退代码后执行降级迁移删除 7 张表。旧表从未被修改，无数据风险。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P2-03：新增 7 张执行控制聚合表，并用“确定性投影”从 13 张旧表影子写入。默认关闭，不改任何读路径和旧表。
完整设计与代码在 docs/maintenance/refactor-tasks/P2-03-run-aggregates-shadow-projection.md §4。

第 1 步：新建 storage/run_tables.py（照抄 7 个表类）；env.py 导入它；autogenerate 迁移 0004_run_aggregates（down_revision 为当前 head），检查只含 7 张表。提交。
第 2 步：新建 storage/run_projection.py：project_task（先删该任务的新表行，再按文档映射插入）、各 _xxx 映射函数、project_operation、_safe_project。写测试 1–3、6。提交。
第 3 步：加 ORM 钩子（after_flush 收集 task_id，after_flush_postexec 同事务重建）与 install_projection_hooks；main.py 在 init_db 之后调用。report_budget.py 的 13 处原始写入各加一行 project_operation(connection, operation_key)，不改 SQL。写测试 4、5、7。提交。
第 4 步：回填 CLI（python -m mo_api.storage.run_projection backfill），只在数据库副本上演练。提交。
第 5 步：config.py 加 execution_control_projection=False，更新 .env.example 与 MO_Backend.md。提交。

约束：不改旧表结构、读取路径和 report_budget.py 的 SQL；投影失败只记 warning。
每步运行后端全量离线测试；第 3 步后再用 EXECUTION_CONTROL_PROJECTION=true 跑一遍全量。
```
