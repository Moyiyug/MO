# MO 项目真实轮次不可行点与修复路线全量复查报告

> 交付对象：`Moyiyug/MO` 当前代码与 `docs.zip` 上下文。  
> 复查目标：解释“架构看似完整，但真实轮次跑不通、前端交互异常”的具体原因，并给出可执行修复顺序、示例代码与模块规范。  
> 结论等级：**当前项目属于“Demo/Mock 流程可展示，真实 ExecuteMode 全链路不可稳定跑通”的状态。**

---

## 1. 最高优先级结论

### 1.1 当前真实链路最大断点不是架构，而是“契约不一致”

项目后端执行图使用的真实节点名是：

```text
repo_ingest -> code_understanding -> paper_research -> reproducibility -> sandbox_runner -> comparison_builder
```

但 PlanMode 生成给前端的步骤 ID 是：

```text
step_repo_ingest
step_code_understanding
step_paper_research
step_repro_eval
step_comparison
step_sandbox
step_critic
step_report
```

前端工作流图以 `step.id` 建节点，而 SSE 事件以真实节点名作为 `event.node`。因此：

- 工作流图节点状态不会正确更新。
- 前端找不到 `waiting_user` 节点。
- 用户点“批准步骤”时，前端发送 `step_sandbox` 或 `step_report`，后端等待的是 `sandbox_runner` 等真实节点名。
- Plan 中显示的 `critic_review`、`report_writer` 在执行图中根本不存在，永远不会收到 completed 事件。
- Plan 中禁用步骤只是把 PlanStep 标成 `skipped`，执行图仍按固定链路跑。

**这一个问题足以解释大量“前端页面意外错误”和“真实轮次卡住/审批失败/状态错乱”。**

### 1.2 真实 LLM 链路没有 preflight，缺 key 会晚失败

PlanMode 中 RepoDiscovery 对模型失败做了降级，所以创建任务和生成计划可能成功；但 ExecuteMode 的 `code_understanding`、`reproducibility`、`comparison_builder` 会直接调用 ModelGateway。`DEEPSEEK_API_KEY` 缺失时，真实执行会在中途失败，前端只看到执行失败，而不是在创建任务前被明确拦截。

### 1.3 Smoke test 当前设计不可实际运行

RepoCard 里 `test_commands` 当前填的是测试文件路径，例如 `tests/test_x.py`，而 SandboxRunner 只允许白名单命令前缀，例如 `pytest`、`python -m pytest`。结果是：即使用户开启 smoke test，sandbox 节点也大概率全部 guard rejected。

### 1.4 报告、审批、重规划存在“产品承诺与代码实际不一致”

- Plan 里 `report_writer` 标为需要审批，但真实代码是在执行完成后后台预生成报告，没有 report writer 节点审批。
- Plan 允许禁用步骤，但执行图不读取禁用结果。
- Plan 允许执行中重规划，但没有取消正在运行的执行任务。
- `GET /report` 有生成和状态推进副作用。

---

## 2. 真实轮次期望链路 vs 当前实际链路

### 2.1 期望链路

```mermaid
flowchart TD
  A[创建任务] --> B[生成计划]
  B --> C[用户选择仓库/回答澄清]
  C --> D[批准计划]
  D --> E[启动执行]
  E --> F[repo_ingest]
  F --> G[code_understanding]
  G --> H[paper_research]
  H --> I[reproducibility]
  I --> J{是否 smoke test?}
  J -->|是| K[等待审批并执行 sandbox]
  J -->|否| L[comparison_builder]
  K --> L
  L --> M[报告生成]
  M --> N[用户审阅/确认/导出]
```

### 2.2 当前代码实际链路

```mermaid
flowchart TD
  A[创建任务] --> B[PlanMode 生成 step_* 步骤]
  B --> C[前端用 step.id 建图]
  C --> D[执行图固定跑真实节点名]
  D --> E[SSE event.node = repo_ingest 等真实节点名]
  E --> F{前端是否能映射到 step.id?}
  F -->|不能| G[状态不刷新/审批节点找不到]
  D --> H[固定执行所有图节点]
  H --> I[忽略 Plan 禁用步骤]
  H --> J[后台预生成报告]
  J --> K[无 report_writer 审批]
```

---

## 3. 不可行点与修复点总表

| 编号 | 等级 | 不可行点 | 影响 | 证据位置 | 修复方向 |
|---|---|---|---|---|---|
| F-001 | P0 | 根 `requirements.txt` 混入启动命令 | `pip install -r requirements.txt` 直接失败 | `requirements.txt:13-22` | 只保留 requirements 语法，启动命令移到 scripts |
| F-002 | P0 | PlanStep ID 与 Execute node ID 不一致 | 工作流状态不更新、审批失败 | `plan_builder.py:125-201`、`execute_graph.py:30-45`、`workflowStore.ts:46-57` | 引入统一 `node_id` 契约 |
| F-003 | P0 | 前端审批发送 `selectedStep.id` | 后端 pending 是真实 node，审批 409 | `WorkflowPage.tsx:194-201`、`execution_service.py:78-85` | 前端发送 `selectedStep.node_id` |
| F-004 | P0 | 禁用步骤不影响执行图 | 用户以为禁用了，后端仍执行 | `plan_service.py approve()`、`execute_graph.py:30-45` | 执行状态加入 `disabled_node_ids` 并条件跳过 |
| F-005 | P0 | 缺模型 key 没有 preflight | Plan 可过，Execute 晚失败 | `profiles.py:59-64`、`code_understanding.py` | 创建/批准/执行前强制能力检查 |
| F-006 | P1 | Plan 的 `report_writer` 不存在于执行图 | 报告审批承诺落空 | `plan_builder.py:184-201`、`execute_graph.py:30-45` | 要么加节点，要么从计划移除审批承诺 |
| F-007 | P1 | PaperResearch 使用 repo 内相对路径喂给 paper-qa | README/docs 大概率无法 aadd | `paper_research.py:107-123`、`paperqa_adapter.py:67-75` | repo docs 走已摄取文本，不走 paper-qa 文件路径 |
| F-008 | P1 | RepoCard `test_commands` 是测试文件路径 | sandbox guard 拒绝 | `repo_card.py:260-325`、`sandbox_runner.py:108-145` | 从 package/README 解析命令，或生成 `pytest <path>` |
| F-009 | P1 | `_running` / `_pending_interrupt` 只在内存 | reload/多 worker 后丢失 | `execution_service.py:47-51` | PendingApproval/ExecutionRun 持久化 |
| F-010 | P1 | 执行失败事件重复发布 | 前端看到多条 failed，难定位 | `execution_service.py` 异常分支 | 统一失败发布入口 |
| F-011 | P1 | `_fail_task` 日志固定写 rejected by user | 误导排障 | `_fail_task()` | 按真实原因写日志 |
| F-012 | P1 | 执行中允许重规划但不取消执行 | 状态和后台执行互相踩踏 | `PlanService.replan()` | replan 前 cancel run 或禁止 EXECUTING replan |
| F-013 | P1 | `GET /report` 有生成/推进副作用 | REST 语义混乱、前端重试可能变更状态 | `routers/report.py` | POST 生成，GET 只读 |
| F-014 | P1 | 每次 regenerate report 新增用户输入 evidence | 证据重复膨胀 | `report_service.py:_section_task_background` | user confirmation evidence upsert |
| F-015 | P2 | Python 依赖未锁版本 | 环境不可复现 | `apps/api/requirements.txt` | lockfile + audit |
| F-016 | P2 | 测试大量 mock，未覆盖真实 adapter 组合 | CI 绿不代表真实轮次可跑 | `tests/conftest.py:86-218` | 新增 smoke-realistic E2E |
| F-017 | P2 | docs 被 `.gitignore` 忽略但 README 引用 | 用户拿仓库缺文档 | `.gitignore:38-43` | 用户文档入库，agent 私有文档继续忽略 |

---

## 4. P0 修复：先让项目能启动、能跑、能显示真实状态

### 4.1 修复根 requirements.txt

当前文件中混入了：

```text
cd /d D:\MyProject\MO
apps\api\.venv\Scripts\activate.bat
uvicorn mo_api.main:app --reload --port 8000 --app-dir apps/api
...
npm run dev
```

这不是合法 requirements 语法。应改为：

```txt
# requirements.txt
-r apps/api/requirements.txt
```

把启动命令移到脚本：

```powershell
# scripts/dev-api.ps1
Set-Location $PSScriptRoot\..
.\apps\api\.venv\Scripts\activate.ps1
uvicorn mo_api.main:app --port 8000 --app-dir apps/api
```

真实执行调试阶段建议先**不要使用 `--reload`**，因为 reload 会中断后台执行任务。

---

### 4.2 建立统一 WorkflowNode 契约

#### 后端新增：`apps/api/mo_api/workflows/node_contract.py`

```python
from __future__ import annotations

from enum import StrEnum


class WorkflowNode(StrEnum):
    REPO_INGEST = "repo_ingest"
    CODE_UNDERSTANDING = "code_understanding"
    PAPER_RESEARCH = "paper_research"
    REPRODUCIBILITY = "reproducibility"
    SANDBOX_RUNNER = "sandbox_runner"
    COMPARISON_BUILDER = "comparison_builder"
    REPORT_WRITER = "report_writer"


PLAN_STEP_TO_NODE: dict[str, WorkflowNode] = {
    "step_repo_ingest": WorkflowNode.REPO_INGEST,
    "step_code_understanding": WorkflowNode.CODE_UNDERSTANDING,
    "step_paper_research": WorkflowNode.PAPER_RESEARCH,
    "step_repro_eval": WorkflowNode.REPRODUCIBILITY,
    "step_comparison": WorkflowNode.COMPARISON_BUILDER,
    "step_sandbox": WorkflowNode.SANDBOX_RUNNER,
    "step_report": WorkflowNode.REPORT_WRITER,
}
```

#### 后端 PlanStep 模型增加字段

```python
class PlanStep(BaseModel):
    id: str
    node_id: str
    title: str
    description: str
    tool: PlanStepTool
    risk_level: RiskLevel
    requires_approval: bool
    expected_outputs: list[str]
    depends_on: list[str]
    user_editable: bool = True
    status: PlanStepStatus = PlanStepStatus.PENDING
```

#### `plan_builder.py` 生成步骤时写入 node_id

```python
from ...workflows.node_contract import WorkflowNode


def _step(
    step_id: str,
    node_id: WorkflowNode,
    title: str,
    description: str,
    tool: PlanStepTool,
    risk_level: RiskLevel,
    requires_approval: bool,
    expected_outputs: list[str],
    depends_on: list[str],
) -> PlanStep:
    return PlanStep(
        id=step_id,
        node_id=node_id.value,
        title=title,
        description=description,
        tool=tool,
        risk_level=risk_level,
        requires_approval=requires_approval,
        expected_outputs=expected_outputs,
        depends_on=depends_on,
        user_editable=True,
        status=PlanStepStatus.PENDING,
    )
```

#### 前端类型同步

```ts
export interface PlanStep {
  id: string
  node_id: string
  title: string
  description: string
  tool: PlanStepTool
  risk_level: RiskLevel
  requires_approval: boolean
  expected_outputs: string[]
  depends_on: string[]
  user_editable: boolean
  status: PlanStepStatus
}
```

---

### 4.3 修复前端工作流状态映射

当前 `workflowStore.applyEvent()` 用 `event.node` 存状态，但 `buildStepGraph()` 用 `statusMap[step.id]` 读状态。应该统一为 `step.node_id`。

#### 修改 `buildGraph.ts`

```ts
export function buildStepGraph(
  steps: PlanStep[],
  statusMap: Record<string, NodeStatus> = {},
) {
  // ...
  nodes.push({
    id: step.node_id, // ReactFlow node id 使用真实执行节点 ID
    type: 'stepNode',
    position: { x: d * H_GAP, y: i * V_GAP },
    data: {
      step,
      displayStatus: statusMap[step.node_id] ?? stepStatusToDisplayStatus(step),
      label: step.title,
    },
  })

  // edge 仍可按 step depends_on 计算，但 source/target 要映射为 node_id
}
```

如果仍希望保留 step.id 做 UI key，可增加映射：

```ts
const nodeIdByStepId = new Map(steps.map((s) => [s.id, s.node_id]))

edges.push({
  id: `${dep}->${step.id}`,
  source: nodeIdByStepId.get(dep) ?? dep,
  target: step.node_id,
  animated: statusMap[step.node_id] === 'running',
})
```

#### 修改 `WorkflowPage.tsx` 查找等待节点

```ts
const waitingStep = plan?.proposed_steps.find(
  (s) => nodeStatuses[s.node_id] === 'waiting_user',
)
```

#### 修改审批接口调用

```ts
await approveStep.mutateAsync({
  taskId,
  stepId: selectedStep.node_id, // 不再传 selectedStep.id
  approved,
})
```

---

### 4.4 让禁用步骤真正生效

当前批准计划时只是把 PlanStep 标记为 skipped，但执行图仍固定执行所有节点。建议在 `ExecutionService._build_initial_state()` 中读取最新 approved plan，并下发 disabled nodes。

```python
from ..storage.repositories import PlanRepository

@staticmethod
def _build_initial_state(session: Session, task_id: str) -> MOState:
    task = TaskRepository(session).get(task_id)
    if task is None:
        raise TaskNotFoundError(task_id)

    latest_plan = PlanRepository(session).get_latest_by_task(task_id)
    disabled_node_ids: list[str] = []
    if latest_plan:
        for step in latest_plan.proposed_steps:
            if step.status.value == "skipped":
                disabled_node_ids.append(getattr(step, "node_id", step.id))

    return {
        "task_id": task_id,
        "goal": task.goal,
        "repo_urls": list(task.repo_urls),
        "paper_urls": list(task.paper_urls),
        "output_language": task.output_language.value,
        "template": task.template,
        "permissions": task.permissions.model_dump(),
        "disabled_node_ids": disabled_node_ids,
        "repo_cards": [],
        "evidence_items": [],
        "ingested_repos": [],
        "code_insights": [],
        "comparison": None,
        "paper_materials": [],
        "reproducibility": None,
        "errors": [],
    }
```

然后每个节点开头统一判断：

```python
async def maybe_skip_node(state: MOState, node_id: str, ctx) -> bool:
    disabled = set(state.get("disabled_node_ids") or [])
    if node_id in disabled:
        await publish_node_event(
            ctx,
            node_id,
            NodeStatus.SKIPPED,
            input_summary="用户在计划中禁用了该步骤",
            logs=[f"{node_id} skipped by approved plan"],
        )
        return True
    return False
```

节点使用：

```python
async def paper_research(state: MOState) -> MOState:
    task_id = state.get("task_id", "")
    ctx = get_context(task_id)
    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}
    # 原逻辑
```

---

## 5. P1 修复：让真实 ExecuteMode 稳定可恢复

### 5.1 执行状态持久化

当前：

```python
self._running: set[str] = set()
self._pending_interrupt: dict[str, str] = {}
```

这在开发 reload、多 worker、进程崩溃后都会丢失。建议新增表：

```python
class ExecutionRunTable(SQLModel, table=True):
    __tablename__ = "execution_runs"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    status: str = Field(index=True)  # running|waiting_user|completed|failed|cancelled
    current_node: str | None = Field(default=None, index=True)
    last_error: str | None = None
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class PendingApprovalTable(SQLModel, table=True):
    __tablename__ = "pending_approvals"

    id: str = Field(primary_key=True)
    task_id: str = Field(index=True)
    node_id: str = Field(index=True)
    action: str
    payload: dict = Field(default_factory=dict, sa_column=Column(JSON))
    status: str = Field(default="pending", index=True)  # pending|approved|rejected|expired
    created_at: datetime = Field(default_factory=_utcnow)
    resolved_at: datetime | None = None
```

审批时不再依赖内存：

```python
def get_pending_approval(session: Session, task_id: str, node_id: str):
    return session.exec(
        select(PendingApprovalTable)
        .where(PendingApprovalTable.task_id == task_id)
        .where(PendingApprovalTable.node_id == node_id)
        .where(PendingApprovalTable.status == "pending")
    ).first()
```

### 5.2 统一失败事件发布

当前异常分支容易重复 FAILED。建议只有一个失败入口：

```python
async def fail_task_once(
    self,
    task_id: str,
    node: str,
    message: str,
    *,
    logs: list[str] | None = None,
) -> None:
    await self._publish_node(
        task_id,
        node,
        NodeStatus.FAILED,
        error_message=message[:500],
        logs=logs or [f"node {node} failed: {message[:300]}"],
    )
    with Session(get_engine()) as session:
        repo = TaskRepository(session)
        task = repo.get(task_id)
        if task and task.status is not TaskStatus.FAILED:
            repo.update_status(task_id, TaskStatus.FAILED)
```

`_stream_graph` 中：

```python
except Exception as exc:
    snapshot = await graph.aget_state(config)
    failed_node = snapshot.next[0] if snapshot.next else "execute_graph"
    await self.fail_task_once(task_id, failed_node, str(exc))
```

不要先 `_publish_node()` 再 `_fail_task()`。

---

### 5.3 禁止或显式取消执行中的重规划

当前 `replan()` 允许 `EXECUTING`，但没有停止后台任务。两种修法选一种。

#### 保守方案：禁止执行中重规划

```python
if current is TaskStatus.EXECUTING:
    raise InvalidTransitionError("cannot replan while executing; stop execution first")
```

#### 完整方案：引入取消执行

```python
async def cancel(self, task_id: str, reason: str) -> None:
    # 1. 标记 execution_run.cancel_requested = true
    # 2. 发布取消事件
    # 3. graph 节点之间检查 cancel flag
    # 4. 状态迁移 EXECUTING -> REPLANNING
```

在没有取消机制前，建议先用保守方案。

---

## 6. P1 修复：外部 adapter 真实可用性

### 6.1 增加模型 preflight

新增服务：`services/preflight_service.py`

```python
class PreflightError(Exception):
    pass


class PreflightService:
    def __init__(self, gateway: ModelGateway, store: ProfileStore):
        self.gateway = gateway
        self.store = store

    def check_required_model_profiles(self) -> list[str]:
        errors: list[str] = []
        checks = [
            {"need_reasoning": True, "need_json": True},
            {"need_json": True},
        ]
        for req in checks:
            try:
                profile = self.gateway.select(**req)
            except Exception as exc:
                errors.append(f"missing profile for {req}: {exc}")
                continue
            if not self.store.has_api_key(profile):
                errors.append(f"missing API key env: {profile.api_key_env}")
        return errors
```

在执行前检查：

```python
errors = PreflightService(get_model_gateway(), get_profile_store()).check_required_model_profiles()
if errors:
    raise HTTPException(status_code=409, detail={"preflight_errors": errors})
```

前端创建/批准计划页也应调用 `/api/models/capabilities`，在缺 key 时展示红色阻断提示。

---

### 6.2 修复 RepoCard 的 test_commands

当前 `test_commands = test_paths[:10]`，这是文件路径，不是命令。建议：

```python
def _derive_test_commands(content: dict[str, str], test_paths: list[str]) -> list[str]:
    commands: list[str] = []

    if "package.json" in {p.lower(): p for p in content}:
        pkg_path, pkg_text = _find_content(content, "package.json")
        if pkg_text:
            try:
                scripts = json.loads(pkg_text).get("scripts") or {}
                if "test" in scripts:
                    commands.append("npm test")
            except Exception:
                pass

    if _find_content(content, "pyproject.toml")[1] or _find_content(content, "requirements.txt")[1]:
        if test_paths:
            commands.append("python -m pytest")

    if not commands and test_paths:
        commands.append("python -m pytest")

    return commands[:5]
```

然后：

```python
return RepoCard(
    ...,
    test_commands=_derive_test_commands(content, test_paths),
)
```

Sandbox whitelist 同步增加：

```env
SANDBOX_COMMAND_WHITELIST=pytest,python -m pytest,python --version,pip --version,npm test,node --version,npm --version
```

注意：即使这样，**真正安全的 smoke test 仍需要容器隔离**，不能只靠命令白名单。

---

### 6.3 修复 PaperResearch 输入来源

当前逻辑把 repo docs 的相对路径加入 `doc_paths`，再调用 `docs.aadd(path)`。这在真实运行中没有对应本地文件。

建议拆成两类：

```python
user_paper_urls = list(state.get("paper_urls") or [])
repo_doc_evidence = [
    e for e in ctx.evidence_service.list_by_task(task_id)
    if e.source_type is SourceType.REPO_FILE and e.locator and (
        e.locator.lower().startswith("docs/") or e.locator.lower().startswith("readme")
    )
]
```

- 用户提供的 URL/PDF 文件：走 paper-qa。
- 仓库 README/docs：已经在 RepoIngest content/evidence 中，直接作为 evidence/material，不要伪装成本地 paper file。

示例：

```python
for e in repo_doc_evidence:
    materials.append(
        PaperMaterial(
            source_uri=e.source_uri,
            material_type=MaterialType.OFFICIAL_DOC,
            evidence_id=e.id,
            related_repo_url=e.source_uri,
            relationship_clear=True,
            summary=e.quote_or_summary[:300],
        )
    )
```

---

## 7. P1 修复：报告与证据链一致性

### 7.1 GET /report 去副作用

建议 API 改成：

```text
GET  /api/tasks/{task_id}/report          # 只读缓存
POST /api/tasks/{task_id}/report          # 显式生成
POST /api/tasks/{task_id}/report/export   # 显式导出
POST /api/tasks/{task_id}/confirm-report  # 确认
```

后端：

```python
@router.get("/{task_id}/report", response_model=Report)
def get_report(...):
    cached = service.get_cached_report(task_id)
    if cached is None:
        raise HTTPException(status_code=404, detail="report not generated")
    return cached

@router.post("/{task_id}/report", response_model=Report)
async def generate_report(...):
    return await service.generate_async(task_id)
```

### 7.2 用户确认类证据改为 upsert

当前报告生成时会每次创建新的 task.goal evidence。改为：

```python
def get_or_create_user_confirmation(
    self,
    task_id: str,
    locator: str,
    summary: str,
) -> EvidenceItem:
    existing = self.evidence_repo.find_by_locator(
        task_id,
        f"task:{task_id}",
        locator,
    )
    if existing:
        return existing
    return self.evidence_repo.create(
        EvidenceItem(
            id=uuid.uuid4().hex,
            task_id=task_id,
            source_type=SourceType.USER_CONFIRMATION,
            source_uri=f"task:{task_id}",
            locator=locator,
            quote_or_summary=summary[:2000],
            strength=EvidenceStrength.STRONG,
            created_at=datetime.now(timezone.utc),
        )
    )
```

---

## 8. P1 修复：前端交互与错误可见性

### 8.1 全局失败摘要组件

新增 API：

```python
@router.get("/{task_id}/events/latest-error", response_model=NodeEvent | None)
def get_latest_error(task_id: str, session: Session = Depends(get_session)):
    events = EventRepository(session).list_since(task_id, 0)
    failed = [e for e in events if e.status is NodeStatus.FAILED]
    return failed[-1] if failed else None
```

前端组件：

```tsx
function TaskFailureBanner({ event }: { event?: NodeEvent | null }) {
  if (!event) return null
  return (
    <Card className="border-destructive bg-red-50">
      <CardContent className="pt-4 text-sm text-red-900">
        <p className="font-medium">执行失败：{event.node}</p>
        <p>{event.error_message ?? '未提供错误详情'}</p>
        {event.logs?.length ? (
          <pre className="mt-2 whitespace-pre-wrap text-xs">{event.logs.join('\n')}</pre>
        ) : null}
      </CardContent>
    </Card>
  )
}
```

放到 `PlanReviewPage`、`WorkflowPage` 顶部。

### 8.2 QueryState 展示结构化错误

当前很多错误只显示 `Error.message`。建议：

```ts
export function humanizeMOError(err: unknown): string {
  if (err instanceof MOError) {
    if (typeof err.detail === 'string') return err.detail
    return JSON.stringify(err.detail, null, 2)
  }
  if (err instanceof Error) return err.message
  return '未知错误'
}
```

所有 toast 和 QueryState 用这个函数。

---

## 9. 实例模块规范

### 9.1 后端节点模块规范

每个工作流节点必须满足：

1. **唯一节点 ID**：使用 `WorkflowNode` 枚举，禁止字符串散落。
2. **幂等性**：重复运行不能重复写核心数据；可重复事件需有 sequence，但业务表要 upsert。
3. **跳过协议**：必须尊重 `disabled_node_ids`。
4. **错误协议**：节点内部可记录细粒度 RUNNING，但 FAILED 由执行层统一发布。
5. **证据协议**：所有模型推断必须标 `MODEL_INFERENCE`，不能标事实。
6. **外部调用协议**：adapter 抛领域错误，禁止把原始 token、路径、堆栈返回前端。

模板：

```python
NODE_ID = WorkflowNode.CODE_UNDERSTANDING.value


async def code_understanding(state: MOState) -> MOState:
    task_id = state.get("task_id", "")
    ctx = get_context(task_id)

    if await maybe_skip_node(state, NODE_ID, ctx):
        return {}

    await publish_node_event(
        ctx,
        NODE_ID,
        NodeStatus.RUNNING,
        input_summary="分析代码结构与执行路径",
        logs=[f"{NODE_ID} started"],
    )

    # do work

    return {
        "code_insights": code_insights,
        "evidence_items": evidence_items,
    }
```

### 9.2 Adapter 模块规范

```python
class ExternalAdapterError(Exception):
    """对外部库/HTTP/模型失败的统一脱敏错误。"""


class SomeAdapter:
    async def run(self, payload: Input) -> Output:
        try:
            return await self._run(payload)
        except KnownExternalError as exc:
            raise ExternalAdapterError(sanitize(str(exc))) from exc
```

规范：

- adapter 只负责外部系统边界，不写 DB。
- service/node 负责把 adapter 输出转为 Evidence/Report。
- adapter 必须有 mock 测试 + 一个可手动运行的 smoke 脚本。

### 9.3 前端模块规范

1. API client 只负责请求与错误标准化。
2. 页面只做编排，不写复杂状态转换。
3. Workflow 状态以 `node_id` 为主键。
4. 所有后端枚举从单一 schema 生成，禁止手工双写。

示例：

```ts
export type WorkflowNodeId =
  | 'repo_ingest'
  | 'code_understanding'
  | 'paper_research'
  | 'reproducibility'
  | 'sandbox_runner'
  | 'comparison_builder'
  | 'report_writer'

export interface PlanStep {
  id: string
  node_id: WorkflowNodeId
  title: string
  // ...
}
```

---

## 10. 推荐修复顺序

### 第一轮：解除硬阻断

目标：项目能安装、能启动、能在 UI 里看到真实后端状态。

1. 修根 `requirements.txt`。
2. 增加 `scripts/dev-api.ps1`、`scripts/dev-web.ps1`。
3. 关闭真实执行调试时的 `--reload`。
4. 引入 `WorkflowNode` / `node_id` 契约。
5. 前端工作流图、等待节点、审批接口全部改用 `node_id`。
6. 增加 FAILED 横幅，直接展示最新失败原因。

验收：

- 创建任务成功。
- 批准计划成功。
- 启动执行后，Workflow 页面节点能随 SSE 变成 running/completed/failed。
- 如果节点等待审批，前端能正确显示并审批。

### 第二轮：执行链路真实可控

目标：用户配置错误不会晚失败，禁用步骤不会偷偷执行。

1. 执行前 preflight 检查模型 key 和必需 profile。
2. `disabled_node_ids` 下发到 Execute state。
3. 所有节点实现 `maybe_skip_node()`。
4. 去掉重复 FAILED 事件。
5. `_fail_task` 按真实原因写日志。

验收：

- 缺 key 时，批准/执行前明确提示，不进入半执行状态。
- 禁用 paper/repro/comparison 时，事件显示 skipped，且不会写对应业务数据。
- 单个失败只有一条关键 FAILED 事件。

### 第三轮：真实外部能力修复

目标：repo ingest、paper research、sandbox 不再只是“接口形状正确”。

1. RepoCard 生成真实 `test_commands`。
2. PaperResearch 不再把 repo 相对路径当作本地文件。
3. sandbox 增加容器隔离或至少明确“仅可信仓库可用”。
4. Gitingest 增加小仓库真实 smoke test。
5. GPTResearcher / PaperQA 缺依赖、缺 key 时降级为 pending，不让主流程硬崩。

验收：

- `https://github.com/pallets/click` 这类小仓库可完成 repo_ingest。
- 无 paper URL 时 paper_research 不失败，只产生 pending/skip 说明。
- smoke test 开启时至少能执行 `python -m pytest` 或明确 guard reason。

### 第四轮：报告与数据一致性

目标：报告可重复生成但证据不膨胀，API 语义清晰。

1. `GET /report` 改只读。
2. `POST /report` 显式生成。
3. user confirmation evidence 改 upsert。
4. 报告章节 claims 与 evidence anchors 做一致性测试。
5. 增加 evidence 列表页或报告内完整 evidence section。

验收：

- 连续刷新报告不会新增重复 task.goal evidence。
- 点击 evidence id 能滚到对应证据。
- regenerate report 后 pending_warnings 与 sections 仍一致。

### 第五轮：工程化兜底

目标：以后不会再出现“测试都过但真实跑不通”。

1. Python 依赖锁定。
2. 前端依赖审计。
3. GitHub Actions：backend unit、frontend lint/build/test。
4. 新增 realistic E2E：mock LLM，但使用真实 ExecuteGraph、真实 SSE、真实前端节点映射契约。
5. 新增 adapter smoke 测试：可手动启用真实网络和真实 key。

验收：

- CI 能阻止 node_id 不一致回归。
- CI 能阻止 Plan step 与 Execute graph 节点脱节。
- CI 能阻止 root requirements 再次混入命令。

---

## 11. 建议新增测试用例

### 11.1 节点契约一致性测试

```python
def test_plan_steps_have_valid_execute_node_ids(plan):
    execute_nodes = {
        "repo_ingest",
        "code_understanding",
        "paper_research",
        "reproducibility",
        "sandbox_runner",
        "comparison_builder",
        "report_writer",
    }
    for step in plan.proposed_steps:
        assert step.node_id in execute_nodes
```

### 11.2 前端事件映射测试

```ts
import { buildStepGraph } from '@/features/workflow/buildGraph'

test('workflow event status maps by node_id', () => {
  const steps = [{
    id: 'step_repo_ingest',
    node_id: 'repo_ingest',
    title: '仓库调研',
    status: 'pending',
    depends_on: [],
  }] as any

  const graph = buildStepGraph(steps, { repo_ingest: 'running' })
  expect(graph.nodes[0].data.displayStatus).toBe('running')
})
```

### 11.3 审批 ID 测试

```python
async def test_step_approval_uses_node_id(client):
    # pending approval node is sandbox_runner
    resp = await client.post(
        f"/api/tasks/{task_id}/steps/sandbox_runner/approve",
        json={"approved": True},
    )
    assert resp.status_code == 200
```

### 11.4 requirements 文件格式测试

```python
def test_root_requirements_contains_only_pip_syntax():
    bad_prefixes = ("cd ", "uvicorn ", "npm ", "apps\\")
    lines = Path("requirements.txt").read_text(encoding="utf-8").splitlines()
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        assert not stripped.lower().startswith(bad_prefixes)
```

---

## 12. 最小可跑通版本定义

建议先把“真实轮次”定义得更小：

```text
输入：一个公开小型 GitHub 仓库，例如 pallets/click
权限：allow_repo_clone=true, allow_web_search=false, allow_smoke_test=false
模型：DEEPSEEK_API_KEY 已配置
目标：完成 repo_ingest -> code_understanding -> reproducibility -> comparison skipped -> report draft
前端：Workflow 能正确显示所有事件，Report 能打开
```

不要一开始就要求：

- 多仓库对比。
- 联网调研。
- paper-qa 真实 PDF RAG。
- sandbox smoke test。
- 私有仓库。

这些能力应作为后续增强逐项打开。

---

## 13. 最终判断

MO 当前的问题不是“目录结构不合理”，而是**多个层之间的契约断裂**：

- Plan step 契约与 Execute node 契约断裂。
- 前端 Workflow 契约与后端 SSE 契约断裂。
- 用户禁用/审批承诺与执行图真实行为断裂。
- Demo/mock 测试与真实 adapter 行为断裂。
- 报告生成 API 语义与用户交互预期断裂。

因此修复策略不能继续堆功能，而应先做“契约收敛”：

1. **统一 node_id。**
2. **执行前 preflight。**
3. **执行状态持久化。**
4. **前端错误可见。**
5. **真实 adapter 分层降级。**

完成这些后，项目才具备继续扩展 PaperResearch、Sandbox、Comparison 等高级能力的基础。
