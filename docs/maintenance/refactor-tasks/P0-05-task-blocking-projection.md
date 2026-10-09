# P0-05 任务资源返回阻塞/失败原因 `blocking`

> 阶段：P0。对应：主文档 ARCH-005。前置：无。规模：M。

## 1. 目标

`GET /api/tasks/{task_id}` 增加可选字段 `blocking`，在任务等待用户或失败时说明“停在哪、为什么、属于哪类”。**只做读侧投影，不新增数据库列**，不改变任何状态流转。

## 2. 背景

- `TaskResponse`（`apps/api/mo_api/models/task.py:51-64`）只有 `status` 与 `execution_context`。
- `execution_context` 由 `public_execution_context`（`apps/api/mo_api/services/execution_start_intent.py:87-107`）给出，只在 REPLAN/REPORT_RECOVERY 中断时返回 3 个乐观并发字段，**不含原因**；STEP_APPROVAL 中断完全不可见。
- 中断表已存原因：`PendingInterruptTable` 有 `node`、`kind`、`status`、`reason`、`required_action`、`created_at`（`apps/api/mo_api/storage/tables.py:132-146`）；报告恢复的失败码在 `ExecutionBoundaryTable.failure_code`（`tables.py:274-282`）。
- 失败原因只写进节点事件：`ExecutionService._fail_task`（`apps/api/mo_api/services/execution_service.py:1290-1302`）发布 `NodeStatus.FAILED` 事件（`error_message=message`）后把任务置为 `FAILED`。
- 路由：`apps/api/mo_api/routers/tasks.py:70-89`。
- 脱敏函数：`sanitize_generation_error_summary`（`apps/api/mo_api/models/research_generation.py:21-33`），去掉路径、凭据、堆栈。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/models/task.py` | 新增 `TaskBlocking` 模型；`TaskResponse.blocking: TaskBlocking | None = None` |
| 新建 `apps/api/mo_api/services/task_blocking.py` | `public_task_blocking(session, task_id, status) -> TaskBlocking | None` |
| `apps/api/mo_api/routers/tasks.py` | `get_task` 里调用并填充 |
| `apps/web/src/types/task.ts` | `TaskResponse` 增加可选 `blocking` 类型 |
| 新建 `apps/api/mo_api/tests/integration/test_task_blocking.py` | 见 §6 |

## 4. 逐步修改

1. `models/task.py`：

```python
class TaskBlocking(BaseModel):
    """Why the task is paused or failed. Safe for public display."""

    kind: Literal["step_approval", "replan", "report_recovery", "failure"]
    reason_code: str | None = None
    reason: str | None = None
    node: str | None = None
    since: datetime | None = None
    required_action: str | None = None
```

   `TaskResponse` 末尾加 `blocking: TaskBlocking | None = None`。

2. `services/task_blocking.py`：

```python
from __future__ import annotations
from sqlmodel import Session
from ..models.enums import NodeStatus, TaskStatus
from ..models.execution_control import InterruptStatus
from ..models.research_generation import sanitize_generation_error_summary
from ..models.task import TaskBlocking
from ..storage.repositories import EventRepository, PendingInterruptRepository
from ..storage.tables import ExecutionBoundaryTable

_OPEN = {InterruptStatus.REQUESTED, InterruptStatus.WAITING_USER, InterruptStatus.RESUME_PENDING}


def _safe(text: str | None, limit: int = 300) -> str | None:
    if not text:
        return None
    return sanitize_generation_error_summary(text)[:limit]


def public_task_blocking(session: Session, task_id: str, status: TaskStatus) -> TaskBlocking | None:
    pending = PendingInterruptRepository(session).get_active(task_id)
    if pending is not None and pending.status in _OPEN:
        boundary = session.get(ExecutionBoundaryTable, pending.id)
        return TaskBlocking(
            kind=pending.kind.value,
            reason_code=boundary.failure_code if boundary is not None else None,
            reason=_safe(pending.reason),
            node=pending.node,
            since=pending.created_at,
            required_action=_safe(pending.required_action, 200),
        )
    if status is TaskStatus.FAILED:
        events = EventRepository(session).list_since(task_id, 0)
        for event in reversed(events):
            if event.status is NodeStatus.FAILED:
                return TaskBlocking(
                    kind="failure",
                    reason_code=None,
                    reason=_safe(event.error_message),
                    node=event.node,
                    since=event.created_at,
                )
        return TaskBlocking(kind="failure")
    return None
```

   注意：先确认 `NodeStatus` 实际所在模块（`rg -n "class NodeStatus" apps/api/mo_api/models`），以及 `PendingInterruptRepository(session)` 的构造参数（`storage/repositories.py:489-497`）；如果构造需要额外参数，照现有调用方式传。

3. `routers/tasks.py` `get_task`：

```python
    from ..services.execution_start_intent import public_execution_context
    from ..services.task_blocking import public_task_blocking

    update: dict[str, object] = {}
    context = public_execution_context(session, task_id)
    if context is not None:
        update["execution_context"] = context
    blocking = public_task_blocking(session, task_id, task.status)
    if blocking is not None:
        update["blocking"] = blocking
    return task.model_copy(update=update) if update else task
```

4. `apps/web/src/types/task.ts`：

```ts
export interface TaskBlocking {
  kind: 'step_approval' | 'replan' | 'report_recovery' | 'failure'
  reason_code?: string | null
  reason?: string | null
  node?: string | null
  since?: string | null
  required_action?: string | null
}
// TaskResponse 内增加
  blocking?: TaskBlocking | null
```

   本任务不做前端展示（另起小任务），只保证类型与契约测试通过。

## 5. 不要改动

- `_fail_task` 与任何状态流转、事件写入逻辑。
- `public_execution_context` 的返回内容（兼容现有前端）。
- 任务列表接口 `/tasks`、`/tasks/page`（避免 N+1 查询，后续再做）。
- 数据库表结构。

## 6. 测试

`test_task_blocking.py`（参照 `apps/api/mo_api/tests/integration/test_plan_flow.py` 的 `client`、`engine` fixture 与建任务方式）：

1. 新建任务后 `GET /api/tasks/{id}`：`blocking` 为 `null`。
2. 直接用仓储写一条 `STEP_APPROVAL`、`WAITING_USER` 的中断（参照现有测试中创建中断的方式，`rg -n "PendingInterruptRepository\(" apps/api/mo_api/tests | head`）：`blocking.kind == "step_approval"`，`node` 正确。
3. 把任务置为 `FAILED` 并追加一条 `FAILED` 事件，`error_message` 含 `/home/user/secret/path` 与 `api_key=abc123`：`blocking.kind == "failure"`，`reason` 不含 `/home/user` 与 `abc123`。
4. 前端：`npm run test:contracts` 通过（如契约测试校验 `TaskResponse` 字段，按其方式补 `blocking`）。

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/integration/test_task_blocking.py apps/api/mo_api/tests/integration/test_tasks_api.py apps/api/mo_api/tests/integration/test_plan_flow.py
```

然后全量后端离线回归与前端 4 项检查。

## 7. 验收清单

- [ ] 等待中的三类中断与失败任务都返回 `blocking`；正常运行中的任务不返回。
- [ ] `reason` 经过脱敏（测试 3 证明）。
- [ ] 无表结构变化，无状态流转变化。
- [ ] 后端全量离线回归、前端 4 项检查通过。

## 8. 回滚

单提交回退；字段可选，旧客户端不受影响。

## 9. Grok Build 提示词

```text
你在仓库 MO（后端 apps/api/mo_api，前端 apps/web）。任务 P0-05：GET /api/tasks/{task_id} 增加只读字段 blocking，说明任务为何暂停或失败。不新增数据库列，不改状态流转。

步骤：
1. apps/api/mo_api/models/task.py 新增 TaskBlocking(BaseModel)：kind: Literal["step_approval","replan","report_recovery","failure"]；reason_code、reason、node、required_action: str | None = None；since: datetime | None = None。TaskResponse 增加 blocking: TaskBlocking | None = None。
2. 新建 apps/api/mo_api/services/task_blocking.py，实现 public_task_blocking(session, task_id, status)：
   - 用 PendingInterruptRepository(session).get_active(task_id) 取活动中断；状态为 requested/waiting_user/resume_pending 时返回 kind=中断 kind，reason_code=ExecutionBoundaryTable（主键为中断 id）的 failure_code，reason/required_action 经 models/research_generation.py 的 sanitize_generation_error_summary 脱敏并截断（300/200 字），node、since=created_at。
   - 否则若任务状态为 FAILED：倒序遍历 EventRepository(session).list_since(task_id, 0)，取第一条 status 为 FAILED 的事件，返回 kind="failure"、reason=脱敏后的 error_message、node、since=created_at；找不到则返回 TaskBlocking(kind="failure")。
   - 其余返回 None。先用 rg 确认 NodeStatus、InterruptStatus 的导入路径与仓储构造参数。
3. apps/api/mo_api/routers/tasks.py 的 get_task：保留 execution_context 的现有逻辑，同时调用 public_task_blocking，把非空结果一起通过 model_copy(update=...) 写入响应。
4. apps/web/src/types/task.ts 增加 TaskBlocking 接口与 TaskResponse.blocking?: TaskBlocking | null。不做前端展示。
5. 新建 apps/api/mo_api/tests/integration/test_task_blocking.py，参照 test_plan_flow.py 的 fixture：新任务无 blocking；写入 step_approval 中断后 kind 正确；FAILED 任务 + FAILED 事件（error_message 含 /home/user/secret 与 api_key=abc123）时 reason 不含这两个字符串。
6. 不要修改 _fail_task、状态机、public_execution_context 的返回内容、任务列表接口和表结构。
7. 运行后端全量离线测试与前端 npm run test:contracts / test:unit / lint / build，通过后给出改动摘要。
```
