# P3-01 执行器与 API 进程分离（租约 + SSE 持久化轮询）

> 阶段：P3（按需）。对应：主文档 ARCH-017。前置：P2-04（读切换完成，避免在将被替换的表上做分布式化）、P1-07。P1 新增的报告阶段（`claim_stance_check`、`method_comparison_table_fill`）都经 `_stage` 执行，随报告流水线一起进入 worker，无需单独处理。规模：L（3 个提交）。
> 默认 `EXECUTION_MODE=inline`，行为不变。提交 1 可以独立提前做；提交 2、3 需要评审。

## 1. 目标

1. **SSE 不再只依赖进程内队列**：事件流在等待期间按固定间隔从 `node_events` 表补读，使其它进程写入的事件也能推送给前端。
2. **执行模式开关** `EXECUTION_MODE=inline|worker`：`worker` 模式下 API 只完成“开始执行”的持久化部分（状态、开始意图、授权激活），不在 API 进程内创建执行任务。
3. **独立 worker 进程** `python -m mo_api.worker`：循环领取“需要执行且没有存活租约”的任务并运行，复用现有租约与启动对账逻辑。

## 2. 背景

- 进程内执行：`services/execution_service.py:150-162`（`_LEASE_TTL_SECONDS=60`、`_LEASE_HEARTBEAT_SECONDS=20`、`_background_tasks`、`_pause_events` 等内存字典），`:169` `start()`，`:511` `_run_owned`（运行 + 租约心跳，心跳丢失则取消），`:552` `_heartbeat_lease`，`:566` `reconcile_startup()`（扫描 `EXECUTING/PLAN_APPROVED/WAITING_USER_APPROVAL` 任务；他人租约未过期则延后，`:651-657`）。
- 租约仓储：`storage/repositories.py:388` `ExecutionLeaseRepository.acquire`、`:437` `renew`、`:461` `release`。
- 开始意图：`services/execution_start_intent.py`（状态 `requested` → `claimed`）。
- 事件：`services/event_bus.py:18-40`（内存订阅 + `EventRepository.append` 持久化，`list_since` 读历史）；SSE：`routers/events.py:45-68` `_event_stream`（先发历史，再等内存队列，30 秒无事件发 `ping`）。
- 启动：`main.py:60-74` lifespan 调用 `execution_service.reconcile_startup()`。

## 3. 要改的文件

| 提交 | 文件 | 改动 |
|---|---|---|
| 1 | `routers/events.py`、`config.py` | 轮询补读 |
| 2 | `services/execution_service.py`、`config.py` | `worker` 模式下不调度 |
| 3 | 新建 `apps/api/mo_api/worker.py` | worker 循环 |
| 全部 | 新建测试 | 见 §6 |

## 4. 逐步修改

### 提交 1：SSE 持久化轮询（可独立做）

`config.py`：`sse_poll_interval_seconds: float = Field(default=1.0, ge=0.2, le=30.0)`。

`_event_stream` 改为：

```python
async def _event_stream(task_id: str, since: int, bus: EventBus) -> AsyncIterator[dict[str, str]]:
    queue = bus.subscribe(task_id)
    last_seq = since
    poll = float(getattr(get_settings(), "sse_poll_interval_seconds", 1.0))
    idle = 0.0
    try:
        for event in await asyncio.to_thread(bus.list_since, task_id, last_seq):
            if event.seq > last_seq:
                last_seq = event.seq
                yield {"event": "node", "data": event.model_dump_json()}
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=poll)
                events = [event]
            except asyncio.TimeoutError:
                events = await asyncio.to_thread(bus.list_since, task_id, last_seq)
            sent = False
            for event in sorted(events, key=lambda item: item.seq):
                if event.seq > last_seq:
                    last_seq = event.seq
                    sent = True
                    yield {"event": "node", "data": event.model_dump_json()}
            idle = 0.0 if sent else idle + poll
            if idle >= 30.0:
                idle = 0.0
                yield {"event": "ping", "data": "{}"}
    finally:
        bus.unsubscribe(task_id, queue)
```

要点：按 `seq` 去重保证有序不重复；ping 仍是约 30 秒一次。确认 `list_since(task_id, since)` 返回的是 `seq > since` 的事件（`rg -n "def list_since" -A10 apps/api/mo_api/storage/repositories.py`）。

### 提交 2：执行模式开关

`config.py`：`execution_mode: Literal["inline", "worker"] = "inline"`。

在 `ExecutionService` 中找到所有 `asyncio.create_task(self._run_owned(...))` 或等价的调度点（`rg -n "create_task\(" apps/api/mo_api/services/execution_service.py`）。在“开始新执行/恢复执行”的调度点前加：

```python
        if get_settings().execution_mode == "worker":
            logger.info("EXECUTION_DEFERRED_TO_WORKER task=%s", task_id)
            return
```

**只拦截“启动执行图”的调度**；与租约无关的内部调度（如 `_deferred_reconciliations`）逐个判断，拿不准时停下来报告。`start()` 的持久化部分（状态转换、开始意图、授权激活）不变，所以 API 返回值不变。

`reconcile_startup()` 在 `worker` 模式下由 API 进程调用时，也不能启动执行：在其中启动执行的位置使用同一判断（或在 `main.py` lifespan 中 `worker` 模式下跳过 `execution_service.reconcile_startup()`，但保留会话服务的对账）。

### 提交 3：worker 进程

先写一个**验证测试**（不改代码）确认假设：一个处于 `EXECUTING`、没有租约的任务，调用 `ExecutionService.reconcile_startup()` 会被领取并运行（用 `tests/unit/test_execute_graph.py` 或 `tests/integration` 中已有的离线执行图桩）。假设不成立就停下来报告。

`mo_api/worker.py`：

```python
"""python -m mo_api.worker — claims executable tasks via SQL leases and runs them."""

from __future__ import annotations

import asyncio
import logging
import signal

from .config import get_settings
from .services.event_bus import EventBus
from .services.execution_service import ExecutionService
from .storage.db import init_db

logger = logging.getLogger("mo_api.worker")


async def run_worker(*, interval_seconds: float = 5.0, stop: asyncio.Event | None = None) -> None:
    init_db()
    service = ExecutionService(EventBus())
    stop = stop or asyncio.Event()
    while not stop.is_set():
        try:
            claimed = await service.reconcile_startup()
            if claimed:
                logger.info("WORKER_CLAIMED tasks=%d", len(claimed))
        except Exception:  # keep the loop alive; each task has its own failure path
            logger.exception("WORKER_RECONCILE_FAILED")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            pass


def main() -> None:
    if get_settings().execution_mode != "worker":
        raise SystemExit("EXECUTION_MODE must be 'worker' to run mo_api.worker")
    logging.basicConfig(level=logging.INFO)
    stop = asyncio.Event()

    async def _main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop.set)
            except NotImplementedError:  # Windows
                pass
        await run_worker(stop=stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
```

注意：worker 内部 `ExecutionService` 必须**无视** `execution_mode` 的拦截（它就是执行者）。做法：给 `ExecutionService.__init__` 加关键字参数 `executor: bool = False`，拦截条件改为 `execution_mode == "worker" and not self._executor`；worker 中用 `ExecutionService(EventBus(), executor=True)`。`reconcile_startup` 的返回值是否表示“已领取的任务”需核对（`:566` 返回 `list[str]`）。

暂停/审批：`_pause_events` 是内存态；`worker` 模式下审批由 API 写库，worker 需要从库中感知。先用 `rg -n "_pause_events" apps/api/mo_api/services/execution_service.py` 列出用法；若审批恢复依赖内存事件，`worker` 模式下改为由 worker 循环的下一轮对账领取（`WAITING_USER_APPROVAL` 已在对账扫描范围内）。这部分改动较大，**先写设计说明给评审，再实现**。

## 5. 不要改动

- `inline` 模式下的任何行为（默认值）。
- 租约 TTL/心跳参数、`ExecutionLeaseRepository` 的语义。
- 事件持久化格式与 `seq` 生成。

## 6. 测试

1. SSE：不经过 `EventBus.publish`，直接用 `EventRepository.append` 写入事件，断言 `_event_stream` 在 `poll` 间隔内产出该事件；内存队列与轮询同时拿到同一事件时只产出一次；`seq` 递增。
2. 开关：`execution_mode="worker"` 时 `start()` 返回原状态，且 `_background_tasks` 为空。
3. worker：`run_worker(interval_seconds=0.1, stop=...)` 领取一个 `EXECUTING` 无租约任务并运行完成（离线执行图桩），然后设置 `stop` 退出；两个 worker 并发时同一任务只被一个领取（租约冲突）。
4. 全量：

```bash
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
EXECUTION_MODE=worker apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider apps/api/mo_api/tests/unit/test_worker_mode.py
```

## 7. 验收清单

- [ ] 提交 1：跨进程写入的事件可经 SSE 推送；无重复、有序。
- [ ] `inline` 模式全量测试不变。
- [ ] `worker` 模式下 API 重启不影响 worker 中正在执行的任务（手工演练记录到 `MO_Process.md`）。
- [ ] 两个 API 进程 + 一个 worker 时 SSE 事件完整有序（手工演练）。

## 8. 回滚

`EXECUTION_MODE=inline`（默认）；提交 1 可单独保留（只是多了轮询）。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P3-01：执行器与 API 进程分离。默认 EXECUTION_MODE=inline，行为不能变。详细内容见 docs/maintenance/refactor-tasks/P3-01-worker-process-separation.md。

第 1 步：config.py 加 sse_poll_interval_seconds=1.0；照抄文档中的 _event_stream（内存队列 + 超时后从 node_events 补读，按 seq 去重，约 30 秒一次 ping）。写 SSE 测试。提交。
第 2 步：config.py 加 execution_mode: Literal["inline","worker"]="inline"；ExecutionService 加 executor 参数；worker 模式且非 executor 时，只拦截“启动执行图”的 create_task 调度。拿不准的调度点停下来报告。写开关测试。提交。
第 3 步：先写验证测试确认“EXECUTING 且无租约的任务会被 reconcile_startup 领取”，不成立就停下来报告。成立则新建 mo_api/worker.py（照抄），写 worker 测试。暂停/审批相关改动只写设计说明，不实现。提交。

约束：不改租约参数与语义、事件格式；inline 模式全量测试必须不变。
每步运行：apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```
