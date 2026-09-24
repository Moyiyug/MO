# 真实任务页面失联：根因复核与快速修复开发计划

> **For agentic workers:** 使用 `executing-plans` 按任务实施和验证。本文件交付调查与计划，不代表已经实施修复，也不自动授权恢复真实模型调用。
> 核对日期：2026-09-24；代码基线：`9882c54`；调查任务：`d6780fb18e134fa2ae12045fa5ae163c`。

**Goal:** 修复任务事件流长期占用数据库连接及重连放大的问题，使页面和 API 保持可用，并让故障任务恢复到正确的待审批位置。

**Architecture:** 保留 FastAPI、同步 SQLModel、SQLite、现有 SSE 和 LangGraph。缩短事件流前置查询的会话寿命，稳定前端订阅；用现有持久中断记录与检查点进行恢复对账。无需迁移数据库、改造仓库索引架构或引入新服务。

**Tech Stack:** 当前环境 FastAPI 0.136.3、Starlette 1.2.1、SQLAlchemy 2.0.50、SQLModel 0.0.38、sse-starlette 3.4.4；React/TanStack Query。

## 1. 核心结论

**本次页面失联的直接原因是数据库连接池耗尽，并且等待连接的同步操作阻塞了 API 的事件循环。仓库全量 embedding 耗时不是这次故障的已证实根因。**

用户补充的控制台栈准确定位到了：

```text
routers/events.py:74 stream_events
  -> TaskRepository(session).get(task_id)
  -> SQLAlchemy connection checkout
sqlalchemy.exc.TimeoutError:
QueuePool limit of size 5 overflow 10 reached,
connection timed out, timeout 30.00
```

当前代码中存在以下相互关联的问题：

1. **确定的资源持有问题：**任务 SSE 路由只在开流前查询一次任务，却通过默认 request scope 的 `yield` 依赖持有 Session，直到整个长连接结束才关闭。查询取出的数据库连接随之长期占用。
2. **确定的阻塞放大问题：**`stream_events` 是 `async def`，内部直接执行同步 SQL。在连接池耗尽时，单次取连接等待可达 30 秒；这段等待不会把控制权交还事件循环，其他请求、断连清理、SSE 推送和执行心跳都会受到影响。
3. **确定的前端订阅缺陷：**订阅 effect 把整个 `taskQuery` 放入依赖数组。该对象每次渲染会产生新引用，造成订阅随普通渲染反复清理、重建；错误后还固定每 2 秒重试，增加故障期间压力。
4. **确定的恢复状态不一致：**本次检查点已经暂停在第二仓库的扩容审批，但业务库的活动审批仍是第一仓库建卡失败后的 `MODEL_RESPONSE_INVALID / resume_pending`。恢复时必须对账，不能把旧批准直接当成新扩容批准。

前两项已通过当前代码的隔离 ASGI 探针复现。第三项有代码与框架行为依据，但本轮没有录制原浏览器的完整连接时间线；不能断言现场 15 个连接全部由 SSE 持有。第四项有两套持久数据的直接证据；它不是连接池耗尽的起点，但关系到这次任务能否正确恢复。

## 2. 对原报告的修正与证据

原始附件保持不变：[现场报告](D:/MyProject/MO/docs/maintenance/2026-09-24-live-task-ingest-ui-hang.md)。其中“第二仓库持续做全量索引，把 API 堵住”的描述应降为当时的假设，不能继续作为实施依据。

| 本轮证据 | 结果 | 能得出的结论 |
|---|---|---|
| 用户补充 ASGI 栈 | `/tasks/{task_id}/events` 查询任务时发生 QueuePool 5 + 10、30 秒超时 | 确认连接池耗尽及具体调用位置 |
| `storage/db.py:get_engine` | 文件 SQLite 使用默认连接池，没有覆盖池参数 | 与报错中的默认容量一致；不是“SQLite database is locked”异常 |
| 第二仓库摄取记录 | snapshot completed；selection、budget 都为 JSON null；index/card/publish pending | 没有进入本次候选索引构建 |
| 第二仓库阶段指标 | ingest 26,245.985 ms；snapshot 180.951 ms；摄取节点本轮 wall 185.103 ms；没有 embed/index 指标 | 克隆后节点很快退出，不是持续执行第二仓库 embedding |
| Execute 检查点 `writes.__interrupt__` | `INDEX_EXPANSION_APPROVAL_REQUIRED`，repo 为 `huggingface/pytorch-image-models` | 图实际已经停在第二仓库扩容审批 |
| 活动 `pending_interrupts` | `MODEL_RESPONSE_INVALID / resume_pending`；任务 EXECUTING，lease 无记录 | 检查点与对外控制状态没有完成同步；EXECUTING 不代表仍有 runner 正常计算 |
| 留存第二仓库快照 | 379 个内容条目；按 chunker-v1 计算 7,263 块，预算估计 363.15 秒 | 超过初始 180 秒预算，扩容审批有合理触发条件；估计值不是实测计算时间 |
| 第一仓库指标 | embed 99,187.798 ms，index 7,963.856 ms | 原报告的“index 约 8 秒”不能代表向量化总耗时 |
| 有界 HTTP 探测 | API `/health` 3 秒超时；Vite `[::1]:5173` 返回 200 | 页面所依赖的后端不可用，前端开发服务仍在 |
| API 子进程采样 | 3 秒内 CPU 增量 0 | 不支持“当时仍持续高 CPU 向量计算”的判断；短采样不能解释完整历史 |

检查点线程标识为 `exec:d6780fb18e134fa2ae12045fa5ae163c`；业务库任务 ID 没有 `exec:` 前缀。调查均以只读连接完成，没有改真实任务状态。

### 2.1 故障机制

```mermaid
flowchart TD
  A[页面订阅任务进度] --> B[SSE 前置查询取得数据库连接]
  B --> C[Session 随长连接持续存活]
  D[普通渲染导致反复重订阅] --> A
  C --> E[连接池容量被占满]
  E --> F[异步路由同步等待连接 最长30秒]
  F --> G[其他请求 心跳 断连清理延迟]
  G --> H[页面超时 重连增多]
  H --> E
  G --> I[检查点暂停未及时同步到审批记录和页面]
```

这里是**连接占用时间过长及资源竞争**，不能简单称为“连接永远不会释放”。隔离探针中，断开长连接后连接数能回到 0；现场事件循环受阻会延迟这类清理。

### 2.2 关键代码入口

| 文件 / 函数 | 当前行为与修复关系 |
|---|---|
| [events.py](D:/MyProject/MO/apps/api/mo_api/routers/events.py:65) `stream_events` | 直接原因；会话寿命与长连接绑定，异步函数执行同步查询 |
| [db.py](D:/MyProject/MO/apps/api/mo_api/storage/db.py:299) `get_session` | `with Session: yield`；本身是正常依赖，问题在 SSE 使用了不合适的作用域 |
| [repositories.py](D:/MyProject/MO/apps/api/mo_api/storage/repositories.py:105) `TaskRepository._get_with_activity` | SELECT 会取得连接；返回 DTO 不会自动关闭 Session |
| [event_bus.py](D:/MyProject/MO/apps/api/mo_api/services/event_bus.py:33) `list_since/publish` | 使用短 Session，但同步 SQL 仍在异步路径执行；属于后续有限加固点 |
| [WorkflowView.tsx](D:/MyProject/MO/apps/web/src/features/workflow/WorkflowView.tsx:97) | effect 依赖包含不稳定的整个查询对象 |
| [events.ts](D:/MyProject/MO/apps/web/src/api/events.ts:32) | 错误时已调用 `es.close()`；不能误判为完全没有关闭逻辑 |
| [execution_service.py](D:/MyProject/MO/apps/api/mo_api/services/execution_service.py:872) `_persist_step_interrupt` | 仅按 node/kind 复用活动审批，没有核对新旧审批身份 |
| [execution_service.py](D:/MyProject/MO/apps/api/mo_api/services/execution_service.py:428) `reconcile_startup / _recover_approved_step` | 后者已经读取检查点，但仅判断 pending.node 是否仍在 snapshot.next；没有比较新旧中断身份 |

FastAPI 默认 request scope 在响应结束后退出 `yield` 依赖；`scope="function"` 可在发送响应前退出，当前安装版本已经支持：[官方依赖作用域说明](https://fastapi.tiangolo.com/advanced/advanced-dependencies/#dependencies-with-yield-and-scope)。SQLAlchemy 将此报错解释为池容量不足以满足当前未归还连接需求：[官方连接池错误说明](https://docs.sqlalchemy.org/en/20/errors.html#queuepool-limit-of-size-x-overflow-y-reached-connection-timed-out-timeout-z)。TanStack Query 明确说明顶层查询结果对象引用不稳定：[官方渲染说明](https://tanstack.com/query/latest/docs/framework/react/guides/render-optimizations#referential-identity)。

## 3. 本轮验证与边界

### 3.1 已运行的隔离实验

本地诊断脚本：[probe.py](D:/MyProject/MO/runtime/diagnostics/sse-pool-20260924/probe.py)；结果：[result.json](D:/MyProject/MO/runtime/diagnostics/sse-pool-20260924/result.json)。这是忽略入库的临时诊断产物；核心结果也在下表留档。

脚本使用真实 FastAPI 依赖生命周期、现有 SSE 路由和 TaskRepository，连接临时 SQLite；容量缩小为 2、overflow 为 0、pool timeout 为 150 ms，以便快速暴露机制。历史事件总线替换为空历史 stub，因此本实验隔离的是**开流查询的连接持有问题**，不代表完整事件重放或真实任务验收。

| 指标 | 当前路由 | 最小修复原型 |
|---|---:|---:|
| 保持打开的事件流 | 2 | 20 |
| 空闲流持续占用的数据库连接 | 2 | 0 |
| 人为耗尽连接后的额外请求 | 500 / TimeoutError | 503，可重试 |
| 计划 20 ms 后运行的事件循环探针实际耗时 | 158.4 ms | 28.4 ms |
| 全部断开后连接 / 订阅数 | 0 / 0 | 0 / 0 |

原型只存在于诊断脚本：同步前置检查作为 FastAPI dependency 执行，数据库依赖使用 function scope，并把取连接超时转为安全的 503。**生产文件尚未修改。**150 ms 和上述单次数字仅用来验证机制，不是上线响应时间承诺。

复查现有 SSE 集成测试：6 个用例通过，退出码 0。它们主要检查执行事件、总线重放和审批，`test_events_endpoint_replay_matches_db` 还明确用 bus 替代实际 HTTP 长流。因此“测试通过”和“真实长连接耗尽连接池”可以同时成立。用户提及的具体烟测脚本未给出路径，本结论不推定其全部覆盖范围。

实际执行命令（仓库根目录）：

```powershell
apps/api/.venv/Scripts/python.exe runtime/diagnostics/sse-pool-20260924/probe.py
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_sse_events.py -q -ra -m 'not live_model' -p no:cacheprovider --basetemp runtime/diagnostics/sse-pool-20260924/pytest
```

### 3.2 尚不能确定的部分

- 没有现场逐连接的 checkout/checkin 记录，不能精确分配当时 15 个连接的所有者，也不能重建每次前端重连与池耗尽的先后顺序。
- 新扩容 interrupt 已落检查点、业务审批仍旧的事实确定；具体哪一次 SQL 超时/取消造成投影中断，没有完整 runner 栈。心跳被拖延是可能的影响，不冒充已捕获的异常。
- 没有重新运行真实仓库任务，没有调用 ONNX/付费模型，没有重启或停止用户服务。本轮也没有执行前端测试或全量回归。

## 4. 修复范围、优先级与推荐顺序

```text
I have checked MO context.
Relevant PRD constraints: F-010 工作流节点状态与详情；R-001～R-004 的计划、证据及审批边界。
Relevant technical constraints: SQLite lease/interrupt/checkpoint 为真相；TanStack Query 管服务端资源。
This change implements PRD IDs: F-010（修复；摄取审批同时遵守 R-001～R-004）。
I will not bypass PlanMode or approval gates.
```

**推荐最小交付：任务 1 → 任务 2 → 任务 3 → 任务 4 验收。**任务 1、2 先恢复服务可用性；恢复本次真实任务前必须完成任务 3 的审批对账。任务 1、2 的代码改动小，预计半个工作日左右；连同审批恢复与完整验证，预留 1～2 个工作日。时间是排期估计，不是实测承诺。

全局约束：

- 不提高全局连接池容量来掩盖会话寿命问题；不使用无限 overflow；不通过延长超时解决卡死。
- 本切片不修改 full/tiered 默认值、embedding 模型、GPU、并行度、预算额度或仓库 worker；这些性能优化继续独立推进。
- 不把新扩容请求视作已批准，不因修复自动重做付费建卡；保留快照、缓存、已发布卡片与证据。
- 无需数据库 schema 迁移、依赖安装或新进程。若使用 function scope，将已有 FastAPI 依赖下限声明为 `>=0.121.0`，当前环境无需升级；部署说明同步这一最低兼容条件。
- 本轮只交付计划。后续实现应逐个提交通过验证的切片；不提交 runtime 诊断库、真实 .env 或日志，不改用户已有文档内容。

### 任务 1：释放 SSE 查询连接，隔离前置查询等待（P0）

**文件：**修改 [events.py](D:/MyProject/MO/apps/api/mo_api/routers/events.py)；新建 `D:/MyProject/MO/apps/api/mo_api/tests/integration/test_sse_connection_lifecycle.py`；按作用域方案更新 [后端依赖声明](D:/MyProject/MO/apps/api/requirements.txt) 和 [README](D:/MyProject/MO/README.md)。

**接口：**保持 GET `/api/tasks/{task_id}/events?since=N`、`node/ping` 事件和 `since` 语义。新增模块内 `require_stream_task(task_id, session) -> None` 同步依赖；Session 不进入流生成器。

- [x] 将现有 ASGI 探针中的 `Connection` 驱动提取到新测试模块：它直接调用 ASGI app、接收 response.start，并主动发送 http.disconnect，不用会等待流结束的普通 ASGITransport 请求。
- [x] 写失败用例：临时文件 SQLite、pool_size=2、max_overflow=0；启动两个真实 SSE 后检查空闲占用，再查询普通任务接口。要求无持续连接占用。当前代码应失败；不能仅检查路由注解。
- [x] 采用已经验证过的最小实现形状：

```python
from sqlalchemy.exc import TimeoutError as PoolTimeout


def require_stream_task(
    task_id: str,
    session: Session = Depends(get_session, scope="function"),
) -> None:
    try:
        task = TaskRepository(session).get(task_id)
    except PoolTimeout as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "event_service_busy",
                "message": "任务事件服务暂时繁忙，请稍后重试",
            },
            headers={"Retry-After": "2"},
        ) from exc
    if task is None:
        raise HTTPException(status_code=404, detail="task not found")


# stream_events 保留 async 和现有 generator；用下面参数替换 session 参数，
# 并删除原来的 TaskRepository(session).get / 404 检查。
# 同步依赖由 FastAPI 在线程池执行，function scope 在开流前释放连接。
_task_checked: None = Depends(require_stream_task)
```

- [x] 不更改全局 `get_session` 的默认行为；该 scope 仅用于这条不需要在流中访问 Session 的查询。generator 只持有 task_id、since、bus、request。
- [x] 覆盖正常/404/耗尽 503/客户端取消四条路径；对人为耗尽的前置查询并行运行 20 ms 定时探针，确认等待没有占住事件循环。503 必须在 response.start 前生成，不能在已经开始的流中尝试改 HTTP 状态码。
- [x] 完成该模块与原 SSE 集成测试后独立提交。恢复本次真实任务仍以任务 3 为前提。

### 任务 2：稳定前端事件订阅（P0）

**文件：**修改 [WorkflowView.tsx](D:/MyProject/MO/apps/web/src/features/workflow/WorkflowView.tsx)、[对应测试](D:/MyProject/MO/apps/web/src/features/workflow/WorkflowView.test.tsx)。第一版无需新增全局状态或另一套 SSE 客户端。

**接口：**继续使用 `subscribeEvents` 返回的 unsubscribe，以及 Zustand 的 `lastSeq`；只改变 effect 的依赖和重试间隔。

- [x] 新增行为测试，mock `useTask` 每次返回新的对象，但复用相同 data/refetch；连续推送事件、打开抽屉和 rerender 后，订阅建立次数不增加。这与当前 `mockReturnValue` 永远复用同一对象的测试不同。
- [x] 从查询结果取出稳定的函数，替换闭包和依赖：

```diff
 const taskQuery = useTask(taskId)
+const refetchTask = taskQuery.refetch
 ...
-void taskQuery.refetch()
+void refetchTask()
 ...
-}, [applyEvent, openDrawer, plan, shouldSubscribe, taskId, taskQuery])
+}, [applyEvent, openDrawer, plan, shouldSubscribe, taskId, refetchTask])
```

- [x] 保留 taskId/plan/订阅资格真正变化时的清理和重建；避免为减少重连而捕获过期的任务或计划。开发环境 StrictMode 的初次双执行不作为泄漏；稳定后最多一个有效订阅。
- [x] 将错误重试间隔改为 2、4、8、16、30 秒封顶；计数用 effect 内变量或 ref，成功接到有效事件后清零。沿用已有 timer 清理和 `disposed` 判断：卸载后不得重连，每次重连使用最新 lastSeq。无需把内部数据库错误显示给用户。
- [x] 用 fake timers 验证退避、一次错误只安排一个 timer、卸载清理、切任务关闭旧流，以及重复 sequence 不重新应用；相关前端测试、lint/build 通过后独立提交。

### 任务 3：正确交接审批，安全恢复本次任务（P1，本任务恢复前必做）

**文件：**修改 [ExecutionService](D:/MyProject/MO/apps/api/mo_api/services/execution_service.py)、[PendingInterruptRepository](D:/MyProject/MO/apps/api/mo_api/storage/repositories.py)；扩展 [执行服务测试](D:/MyProject/MO/apps/api/mo_api/tests/unit/test_execution_service.py)、[执行控制存储测试](D:/MyProject/MO/apps/api/mo_api/tests/unit/test_execution_control_repository.py)。

**问题：**当前 `_persist_step_interrupt` 遇到同 node/kind 就复用旧记录。本次旧记录是模型失败重试，新请求是第二仓库扩容；即使解决连接池问题，也不能继续沿用旧 reason/批准状态。`reconcile_startup → _recover_approved_step` 已经读取检查点，但只判断旧 pending.node 是否还在 snapshot.next；同为 repo_ingest 不能证明仍是同一审批，因此单纯重启不能代替修复。

**接口：**提取 `_step_interrupt_identity(task_id, node, snapshot) -> str`，沿用现有 checkpoint/node/kind/repo 生成幂等 key 的格式；新增仓储方法 `handoff_resumed(...) -> PendingInterrupt`，执行旧审批条件更新与新审批插入的一次事务。不要让业务层分别调用各自 commit 的 `resolve()` 和 `request()` 冒充原子操作。

- [x] 构造真实形状的失败用例：A 仓库卡片已发布、活动审批为 `MODEL_RESPONSE_INVALID/resume_pending`；检查点携带 B 仓库扩容 interrupt。调用持久化/启动恢复，期望 A 审批 resolved、B 审批 waiting_user，执行/embedding/model spy 调用次数均为 0。
- [x] 新旧身份相同：幂等复用，重复请求不创建第二个活动审批；身份不同且旧审批 resume_pending：先确认新检查点确实携带新中断，再原子交接为新 waiting_user。node/kind 相同本身不构成相同审批。
- [x] 事务规则：先校验旧 id、任务、状态和新 key；条件更新旧 resume_pending → resolved；插入新 waiting_user；一起 commit。条件更新影响行数不是 1 时 rollback 并重新读取，已有相同新 key 则幂等返回，其他冲突 fail closed。事务中任何异常不得留下“两条活动审批”或“旧已关闭、新未创建”的半成品。
- [x] 启动恢复和显式恢复在发送 `Command(resume={"approved": True})` 前共用身份校验。检查点存在不同的新 interrupt 时交接并等待，不自动 resume；旧批准仍对应同一 interrupt 时沿用原恢复行为。无新 interrupt 的已推进/已完成路径保持原有处理，不把所有恢复都改成重新审批。
- [x] 历史身份无法判定时停止自动执行并给出安全的人工恢复提示；不猜测授权。读取检查点的 await 不放在持有查询连接的 Session 内；先读 DTO 关闭 Session，再读检查点，再以短事务更新。
- [x] 验证故障窗口：新 interrupt 已进 checkpoint、业务更新尚未开始；旧/新审批事务中断；事务提交后 WAITING_USER 事件未发。重启后均得到同一个待批准的新审批，且不会重做第一仓库的 clone/index/card/publish。
- [x] 通过上述测试后，才在受控恢复演练中使用本次形状的数据库副本。真实任务启动前备份业务库、checkpoint 及必要索引；SQLite 使用一致性备份方式，不能只复制活跃 `.db` 而忽略 WAL。真实恢复是否触发后续联网/模型调用仍遵循原审批。2026-09-24 已用 SQLite backup 把 `runtime/mo.db` 和 `runtime/mo_execute_checkpoints.db` 复制到 `output/recovery-backup-20260924/`。没有在副本或正式库上启动恢复，因此没有触发联网或模型调用。

**本次预期恢复终点：**第二仓库显示 `INDEX_EXPANSION_APPROVAL_REQUIRED` 并等待用户批准；第一仓库成品保留。此状态就是正确恢复，不要求为了验证修复而立即完成全部五个真实仓库。

### 任务 4：长连接与事件处理验收（发布门禁）

**文件：**前述测试模块；必要时小改 [EventBus](D:/MyProject/MO/apps/api/mo_api/services/event_bus.py) 与 [events.py](D:/MyProject/MO/apps/api/mo_api/routers/events.py)；完成后同步 [Backend](D:/MyProject/MO/docs/context/MO_Backend.md)、[Frontend](D:/MyProject/MO/docs/context/MO_Frontend.md)、[Testing](D:/MyProject/MO/docs/context/MO_Backend_Testing.md)、[Process](D:/MyProject/MO/docs/context/MO_Process.md)。

- [x] 把任务 1 的空历史 stub 换成真实 EventBus/临时库：20 条长连接保持打开，持续发布事件，同时请求 health、任务详情和审批状态；正常断开、快速开关流、异常断开都必须覆盖。
- [x] 若真实总线用例暴露同步 SQL 等待阻塞，则只加固事件路径：历史读取用线程执行已有的短 Session 方法；publish 的 DB append 提取同步 helper 后在线程中执行，`asyncio.Lock` 与队列推送仍在事件循环中并保留“先持久化、后通知”的顺序。不得把活动 Session 或 asyncio.Queue 传给 DB 线程。

```python
# EventBus 内的同步 helper；Session 在同一线程内创建和关闭。
def _append_event(self, event: NodeEvent) -> NodeEvent:
    with Session(get_engine()) as session:
        return EventRepository(session).append(event)

# publish 的原有 async with self._lock 内，替换同步写入语句：
saved = await asyncio.to_thread(self._append_event, event)
```

- [x] 若给历史读取加入 await，必须同时处理历史/实时事件交接：先 subscribe，try 内读取历史，然后按 seq 去重消费 queue，finally unsubscribe；读取历史失败或取消也必须 unsubscribe。已发送响应头后的失败只结束流并安全记录原因，不能再返回 HTTP 503。
- [x] 执行下面的验收矩阵；慢仓库用确定性 fake 延迟模拟，覆盖第一仓库完成、第二仓库预算审批及恢复，不需要下载仓库或调用真实模型。
- [x] 分切片审阅/提交；文档明确修复后的实测结果，不能把本文原型数据直接写成生产验收。已有 Process 中“SQLite 下同步 DB 影响可忽略”的历史判断需用本次资源耗尽条件补充纠正。

## 5. 验收指标与运行命令

这些是**实施后的验收要求**，本轮没有宣称已通过。

| 编号 | 场景 | 通过条件 |
|---|---|---|
| A1 | 20 条真实 SSE 空闲长连接 | 前置/历史查询完成后，checkedout 回到其他工作负载基线；单独 SSE 测试基线为 0 |
| A2 | 至少 100 次开流/断流循环 | 连接数和订阅数不随轮次增长；全部结束后均归零 |
| A3 | 已有流存活时人为耗尽前置查询连接 | 新请求安全 503；线程等待期间事件循环仍能运行；不重复打印供应商或内部路径到公开响应 |
| A4 | 事件与 REST 并行，假慢仓库至少 30 秒 | 本地健康检查/任务详情 p95 < 500 ms、max < 2 s；记录样本数、机器和负载，超标查原因，不用放宽阈值掩盖阻塞 |
| A5 | 事件重放与发布交错 | seq 单调、不丢失，重复事件仅应用一次；读历史失败/取消不残留订阅 |
| A6 | 前端 100 次普通渲染/事件更新 | 稳定挂载期间仅一个有效 SSE；不因整个查询对象变化而重复建立 |
| A7 | 固定网络错误与切页 | 按 2/4/8/16/30 秒退避；只有一个 timer；卸载后零新请求 |
| A8 | 第一仓库建卡批准 → 第二仓库扩容暂停 | 新审批显示第二仓库扩容原因；未批准时新增 embedding/模型调用为 0 |
| A9 | 检查点/审批交接三个崩溃窗口 | 启动恢复幂等、无两条活动审批、无旧授权迁移；第一仓库已完成阶段不重做 |
| A10 | 无任务、拒绝审批、正常完成 | 原 404、拒绝后状态、事件语义和计划/执行边界继续成立 |

后端命令在仓库根执行；新模块在任务 1 创建后才能运行：

```powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_sse_connection_lifecycle.py apps/api/mo_api/tests/integration/test_sse_events.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/unit/test_event_repository.py -q -ra -m 'not live_model' -p no:cacheprovider --basetemp runtime/diagnostics/sse-fix-validation
```

前端命令在 `D:/MyProject/MO/apps/web` 执行：

```powershell
npm run test:unit -- src/features/workflow/WorkflowView.test.tsx --pool=threads --maxWorkers=2 --no-file-parallelism
npm run test:contracts
npm run lint
npm run build
```

实施后最终合并前按 Backend_Testing 的离线门禁运行；live lane 不混入这次快速修复。ASGI 探针无法完全替代浏览器连接生命周期，另用隔离 API/Vite 做一次页面持续观看和反复进出工作流的本机烟测。

## 6. 风险、回退与不采用的方向

| 事项 | 控制方式 |
|---|---|
| Session 提前关闭导致生成器访问失效对象 | 流中仅使用已分离的 DTO/原始 ID；真实历史与实时推送测试同时覆盖 |
| 前端依赖缩减造成旧 plan/task 闭包 | 保留 plan/taskId/订阅资格依赖，只去掉整个不稳定查询对象；切任务测试必过 |
| 审批交接错误扩大授权 | 按持久身份比较，事务 CAS，未知身份停下；模型调用 spy 验证未审批为 0 |
| DB 异步化带来事件交接竞态 | 如需 offload，仅小范围改总线；先订阅再读历史并按 seq 去重，保留写后发布顺序 |
| 回退 | 后端 SSE 修复、前端订阅、审批恢复分别提交；只撤销对应代码提交，不删除数据。若审批恢复切片需回退，停止自动恢复这类不一致任务并等待人工处理，不能恢复旧授权误用行为 |
| 临时恢复服务 | 关闭多余页面后受控重启可能释放池，但不是代码修复；当前任务已有审批不一致，不能把“重启后自动继续”当作安全验收 |

不采用 GPU、远端 embedding、扩大线程池、切 tiered、增加 uvicorn workers 或迁移 PostgreSQL 作为本次主修复。这些不能修正 SSE 的连接持有边界，且会扩大当前快速修复的范围。预期收益是**消除进度观看导致的持续连接占用、避免错误重连放大、恢复正确审批与页面响应**；不宣称仓库本体摄取速度提升。
