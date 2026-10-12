# P1-07 时间字段统一为带时区 UTC，解除 sqlmodel/FastAPI 锁定

> 阶段：P1。对应：主文档 ARCH-015 P1-b、P1-c。前置：P1-06。规模：L（3 个提交）。

## 1. 目标

1. 存储层：所有 `DateTime` 列读出时都是带 `UTC` 时区的 `datetime`（目前写入带时区、读出不带）。存储格式不变（SQLite 中仍存“UTC 无后缀”），**不需要数据迁移**。
2. API：时间字段统一输出带 `Z` 的 ISO 8601；前端解析复核。
3. 在上述完成后，升级 `sqlmodel`、`fastapi` 到当时最新稳定版并解除锁定说明。

## 2. 背景

- 已证实（基线 `607eb98` 实测）：写入时 `_utcnow()` 返回带时区值（`apps/api/mo_api/storage/tables.py:15-16`，`agent_tables.py:11-12`，`repo_ingest_tables.py:15-16`），但 SQLite `DateTime` 列读出为**无时区**值。例：写入 `PendingInterruptTable.created_at` 后读回 `2026-10-09 12:12:41.953649`，`tzinfo=None`。
- 因此代码中散落着多处“无时区就当 UTC”的补丁：`services/repo_ingest_control.py:144-145`、`report_operation_close.py:141-142`、`report_recovery_service.py:400`、`smoke_session.py:659-660`、`report_progress.py:155`、`report_budget.py:517-518`。
- `sqlmodel>=0.0.45` 拒绝无时区 datetime 并把 UTC 序列化为 `Z`，曾导致 27 个测试失败；`fastapi>=0.137` 改为惰性 `include_router`，`app.routes` 不再平铺（`tests/unit/test_agent_architecture_boundaries.py:63-70` 依赖它）。当前锁定 `sqlmodel==0.0.44`、`fastapi==0.136.3`（`apps/api/requirements.txt:1-9` 注释）。
- 三张表模块共 49 个 `DateTime` 列（`607eb98` 实测；`0d74c8c` 复核仍为 49 列、33 张表）。若 P1-16/P1-11 已先合入，账本两张表各多 1 个 `created_at`，测试中“全部 DateTime 列已替换”按实际列数断言，不要写死 49。
- 前端 3 处 `new Date(...)`：`features/research-artifacts/components/ArtifactProvenance.tsx`、`features/workflow/WorkflowNodeDetailPanel.tsx`、`features/tasks/components/TaskListItem.tsx`。无后缀字符串会被浏览器当作**本地时间**解析（风险：显示偏差）。

## 3. 要改的文件

| 提交 | 文件 |
|---|---|
| 1 | 新建 `apps/api/mo_api/storage/types.py`；`tables.py`、`agent_tables.py`、`repo_ingest_tables.py` 末尾各加一行；新建 `tests/unit/test_utc_datetime.py` |
| 2 | 前端 3 个组件（只在需要时）；`MO_Backend.md` 时间格式说明 |
| 3 | `apps/api/requirements.txt`、`apps/api/constraints.txt`、`test_agent_architecture_boundaries.py`（如仍需）、其他失败测试 |

## 4. 逐步修改

### 提交 1：`UTCDateTime`

1. `storage/types.py`：

```python
"""UTC-aware datetime column type. Stores naive UTC (unchanged format), returns aware UTC."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import MetaData
from sqlalchemy.types import DateTime, TypeDecorator


class UTCDateTime(TypeDecorator):
    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


def apply_utc_datetime(metadata: MetaData) -> int:
    """Swap plain DateTime columns to UTCDateTime. Idempotent; returns the number changed."""
    changed = 0
    for table in metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, DateTime) and not isinstance(column.type, UTCDateTime):
                column.type = UTCDateTime()
                changed += 1
    return changed
```

2. 在 `tables.py`、`agent_tables.py`、`repo_ingest_tables.py` **文件末尾**各加：

```python
from .types import apply_utc_datetime as _apply_utc_datetime  # noqa: E402

_apply_utc_datetime(SQLModel.metadata)
```

   （确认各文件已 `from sqlmodel import SQLModel`；没有就加。）这种写法已在基线上验证：替换 49 列后，写入东八区时间读回为对应 UTC 带时区值，比较查询结果正确。

3. 本地跑一次快速层（`apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4`；本任务属于第 2 级触发条件），推送后再看 CI `backend-full` 补齐 slow 用例的失败。预期会有一些测试失败，原因是断言了无时区值（例如 `== datetime(2026, 6, 1, 12, 0)`）。逐个修正**测试期望**为带 `timezone.utc` 的值；如果失败来自生产代码中“带时区与无时区比较”的 `TypeError`，把那一侧改为带时区，**不要**把 `UTCDateTime` 改回去。把修改清单写进提交说明。

4. 上面列出的 6 处“无时区就当 UTC”补丁暂时保留（它们对带时区值是无操作）；在提交说明中列出，下个任务再清理。

5. `test_utc_datetime.py`：
   - 用内存 SQLite + `SQLModel.metadata.create_all`，写入东八区 `20:00` 的 `PendingInterruptTable.created_at`，读回等于 UTC `12:00` 且 `tzinfo is timezone.utc`。
   - `apply_utc_datetime(SQLModel.metadata)` 第二次调用返回 0（幂等）。
   - 遍历 `SQLModel.metadata` 断言没有非 `UTCDateTime` 的 `DateTime` 列。
   - 写入无时区值被当作 UTC。

### 提交 2：API 与前端

1. 启动本地后端，`GET /api/tasks?limit=1` 观察 `created_at` 带 `Z` 或 `+00:00`（pydantic 2 对 UTC 带时区值输出 `Z`）。在 `MO_Backend.md` API 约定处写明“所有时间为 UTC ISO 8601，带 `Z`”。
2. 前端 3 处 `new Date(x)`：带 `Z` 的字符串解析正确，无需改代码；只为每处补一个 Vitest 用例，输入 `'2026-06-01T12:00:00Z'`，断言显示结果与 `toLocale*` 期望一致（时区用 `process.env.TZ = 'UTC'` 或在测试里固定）。

### 提交 3：升级 sqlmodel 与 FastAPI（独立虚拟环境先试）

```bash
uv venv /tmp/mo-upgrade-venv --python 3.13
uv pip install --python /tmp/mo-upgrade-venv/bin/python -r apps/api/requirements.txt -c apps/api/constraints.txt
uv pip install --python /tmp/mo-upgrade-venv/bin/python -U sqlmodel fastapi
/tmp/mo-upgrade-venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4
```

- 失败若来自 FastAPI 惰性路由（`app.routes` 不再含全部 `APIRoute`），把相应测试改为从 `app.openapi()["paths"]` 取路由，**不要**改生产路由结构。
- 全部通过后，把 `sqlmodel`、`fastapi` 及其被带动升级的传递依赖写回 `requirements.txt`（`==`）与 `constraints.txt`（用 `uv pip freeze` 重新生成，保留文件头注释并更新说明），删除 `requirements.txt` 顶部“升级这两个包前需先适配”的注释。
- 用正式 venv 重装，本地跑一次快速层（`-n 4`）与改动相关的前端脚本；全量与前端四项由 CI 负责，推送后检查。

## 5. 不要改动

- 存储格式（不做数据迁移，不改列类型的底层 `DateTime`）。
- LangGraph checkpoint 库。
- 不顺手删除 6 处补丁函数（另起任务）。
- 不升级 sqlmodel/FastAPI 以外的直接依赖（被动带动的传递依赖除外，需在提交说明列出）。

## 6. 测试

本任务影响所有表的时间列，属于第 2 级触发条件：每个提交结束时本地跑**一次**快速层（`apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4`）；**全量不在本地跑**，由 CI `backend-full` 负责，推送后失败就在分支修复。每一步之间可先用 testmon：`apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2`。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_utc_datetime.py
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4
# 提交 2 只改了少量前端组件：只跑相关 Vitest 文件；四项全跑由 CI frontend 负责
cd apps/web && npm run test:unit -- <相关测试文件>
```

## 7. 验收清单

- [x] 所有 ORM 读出的时间带 UTC 时区；`test_utc_datetime.py` 通过。
- [x] API 时间统一带 `Z`，文档已写明。
- [x] sqlmodel、FastAPI 升级到当时最新稳定版，锁文件更新，本地快速层与 CI `backend-full` 通过。
- [x] P1-06 的迁移对比测试仍无差异（`UTCDateTime` 底层仍是 `DateTime`）。

## 8. 回滚

- 提交 1、2：回退即可，数据格式未变。
- 提交 3：回退锁文件并按锁重装。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-07（分 3 次提交，每次只做一个）：时间字段统一为带时区 UTC。详细说明见 docs/maintenance/refactor-tasks/P1-07-utc-datetime-normalization.md。

提交 1：新建 apps/api/mo_api/storage/types.py，按任务文件 §4 实现 UTCDateTime(TypeDecorator, impl=DateTime, cache_ok=True)：写入时无时区当 UTC、转 UTC 后去掉 tzinfo；读出时补 UTC。实现幂等的 apply_utc_datetime(metadata)。在 storage/tables.py、agent_tables.py、repo_ingest_tables.py 末尾调用它。新建 tests/unit/test_utc_datetime.py（东八区写入读回为 UTC、幂等、全部 DateTime 列已替换、无时区写入当 UTC）。本地跑一次快速层（-n 4），推送后看 CI backend-full；失败的测试把期望值改为带 timezone.utc；生产代码只在出现带/不带时区比较错误时修正。不要做数据迁移。
提交 2：确认 API 时间输出带 Z，在 docs/context/MO_Backend.md 写明；为前端 3 处 new Date 的组件各补一个 Vitest 用例。
提交 3：先在 /tmp 独立 venv 中升级 sqlmodel 和 fastapi 跑快速层（-n 4）；FastAPI 惰性路由导致的测试失败改为从 app.openapi()["paths"] 取路由。全部通过后更新 requirements.txt（==）与 constraints.txt（uv pip freeze 重新生成），删除“升级前需先适配”注释，正式 venv 重装并跑一次快速层与相关前端脚本；全量与前端四项看推送后的 CI。
```
