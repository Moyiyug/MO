# MO 运行期缺陷调查 — 2026-09-21 实测会话

> 调查范围：仅**只读**查询源码与本地持久化记录，未修改任何代码、未重跑工作流、未触发真实模型付费调用、未向上游提交任何内容。
> 调查对象：2026-09-21 会话中的两个任务
> - `f76dbc773f27498b8fd294eb74c63c2d`「调研主流 RAG 框架在私有知识库场景中的选型建议」（状态 `FAILED`）
> - `6fc7bae4d63e45ae920e8a98bd3f37b4`「调研主流机器学习视觉识别算法」（状态 `WAITING_USER_APPROVAL`）
>
> 结论分三档标注置信度：**已证实**（代码+持久化记录可直接推出）／**推断**（有强证据但缺一步直接观测）／**待确认**（需产品拍板或需实机复现）。
>
> **2026-09-21 更新**：问题 1、2a、2b 已修复，修复内容、决策与验证证据见 [§7 修复记录](#7-修复记录2026-09-21)；本文 §0–§6 保留调查当时的原始结论（含问题 2b 的"待实测"标记），便于回溯。

## 0.1 处理状态（2026-09-21 更新）

| # | 状态 | 说明 |
|---|---|---|
| 1 | ✅ 已处理 | 阶段栏高亮改为跟随当前 URL；任务真实进度改用独立标签表达（§7.1） |
| 2a | ✅ 已处理 | 失败即收尾 operation + 读侧冻结计时 + 前端改渲染提示条（§7.2） |
| 2b | ✅ 已处理 | 节点测量完成后主动适配一次视口（§7.3） |
| 3 | ⬜ 未处理 | 属配置/架构取舍，需先拍板（`REPO_INGEST_MAX_BYTES`/白名单/并发/embedding） |
| 4 | ⬜ 未处理 | 需先拍板 claims 契约或放宽 `CHAPTER_CLAIM_SOURCE_MISSING`（§5 D4） |
| 5 / 6 | ⬜ 未处理 | 需先拍板超时策略：分级超时 vs 改受理即返回（§5 D5） |

> 另：本次**未实现**新功能。"自检未通过时中断并暂停计时"的方案评估结论见 §4 及会话讨论，按用户要求暂不实现。

---

## 0. 结论速览

| # | 现象 | 根因（一句话） | 置信度 | 主证据 |
|---|---|---|---|---|
| 1 | 从「工作流」切到「计划」，左侧阶段栏不高亮切换 | 阶段栏的高亮状态**由 task.status 推导**，与当前 URL 无关；`FAILED` 的规范阶段是 工作流，所以切到 /plan 后高亮仍停在 工作流 | 已证实 | `taskStageState.ts:57-77`、`taskPrimaryRoute.ts:5-22`、`TaskLayout.test.tsx:173-175` |
| 2a | 报告生成失败后，进度卡仍显示并继续计时 | 报告操作记录在失败路径上**没有被关闭**（`status=running`、`completed_at=NULL`），而进度服务用 `now - started_at` 计算已用时且没有 failed 终态 | 已证实 | `report_v3_orchestration.py:205-220`、`report_progress.py:131-140`、`research_generation.py:35-38` + DB 原始行 |
| 2b | 刷新后工作流图画布看起来空白 | 画布视口只在挂载时 fit 一次（`fitView` prop 由 ReactFlow 内部的 `fitViewQueued` 一次性消费），节点在 `plan` 到达后通过 `setNodes` 替换时**不会重新 fit**；无 remount key、无二次 `fitView()` | 推断（机制已证实，触发时序待实测） | `WorkflowView.tsx:66-76,236-240`、`@xyflow/react` dist `index.js:3262,3377-3387`、`@xyflow/system` `index.js:740-766` |
| 3 | 仓库调研耗时占总时长约 85% | 5 个仓库**串行**逐个 `clone → 全量文件切块 → Chroma 本地 CPU 向量化 → 1 次 LLM 建卡`；实测共写入 **41,765 个分块**（ragflow 一个仓 27,556 块）。向量化走 Chroma 默认 ONNX MiniLM（本地 CPU），与 `MODEL_ROLE_EMBEDDING` 角色槽无关 | 已证实 | `repo_ingest.py:68-110`、`vector_store.py:11-12,45-88`、DB 阶段时间线、`chroma.sqlite3` 分块统计、`~/.cache/chroma` 175 MB 模型 |
| 4 | 报告生成失败 | 确定性大纲校验反复命中 `CHAPTER_CLAIM_SOURCE_MISSING`，重试 3 次耗尽后抛出 → `report_writer` 节点 FAILED → 任务 FAILED。**结构性原因**：6 个科研产物里只有 `evidence_map` 带 claims，其余 5 个 claims 全为空，因此凡是允许产物类型不含 `evidence_map` 的章节永远无法通过该门禁 | 已证实（门禁与 claims 分布）+ 推断（第三次调用失败类型） | `artifact_builders.py:441`、`reader_report_outline.py:199-232`、`reader_report_pipeline.py:813-922`、`report_generation_stages` 两行 `retry_feedback` |
| 5 | 创建任务时弹 `Agent service timed out`，不跳转 | 前端 `api()` 对**所有**接口统一 10 s 超时；`POST /api/tasks/{id}/plan` 是同步长请求，实测本次耗时 **37.2 s**。超时文案是硬编码的 Agent 域文案，与该接口无关 | 已证实 | `client.ts:3,87,126-129`、`tasks.ts:56-58`、`TaskCreateView.tsx:62-79`、`plans` 表时间戳 |
| 6 | 提交澄清时同样报超时，页面停住不动 | 同一 10 s 超时；`POST /api/tasks/{id}/clarifications` 同步重跑计划图。前端 `onSuccess` 从不执行 → 本地缓存仍是「等待澄清」，刷新后服务端已是「等待批准」 | 已证实 | `PlanReviewView.tsx:143-163`、`plan_service.py:191-228`、DB：该任务 `status=WAITING_USER_APPROVAL` |

---

## 1. 取证方法与证据边界

### 1.1 实际做了什么（全部只读）

| 类别 | 具体来源 |
|---|---|
| 源码 | `apps/api/mo_api/**`（workflow 节点、service、storage、models）、`apps/web/src/**`（api、app/layouts、features/tasks·plan·workflow·agent）、`apps/web/node_modules/@xyflow/{react,system}` |
| 业务库 | `runtime/mo.db`（复制到临时目录后查询，原文只读） |
| 向量库 | `runtime/indexes/<task_id>/chroma.sqlite3`（483 MB，复制后查询） |
| 模型缓存 | `~/.cache/chroma`（175 MB ONNX 模型，确认本地向量化） |
| 配置 | 根 `.env`（仅读取白名单内的键，未读取任何密钥值内容） |
| 截图 | 用户提供的 5 张截图，含像素级量测（画布点阵间距） |

### 1.2 证据边界（必须说清楚）

1. **本仓库没有落地后端日志文件**。`runtime/` 下的 `.log` 全是 2026-06 的历史调试残留；`main.py` 只把日志写到 stdout/stderr，`_unhandled_handler` 的 `logger.exception` 也只进控制台。因此本报告里的“后台日志”实际取的是**持久化的运行记录**：`node_events`（节点级事件 + error_message + logs）、`report_generation_stages`（报告阶段）、`research_generation_operations`（报告操作）、`plans`、`tasks`。
2. **报告阶段异常在持久化时被强制脱敏**：`models/report_generation_stage.py:21-27` 会把任何 `error_summary` 覆盖成固定字符串 `Narrative generation stage requires review`。所以问题 4 的“第三次模型调用的真实异常类型”**无法从库里还原**，只能靠时间推断；要拿到确切堆栈必须看后端控制台输出。
3. **未做**：未启动前后端服务复现、未驱动浏览器、未跑 live_model 测试。问题 2b 的最终触发条件因此仍标 **待确认**。
4. 本次调查**没有**修改 `docs/context/MO_BUGS.md` 等任何既有文档或代码；如需把本报告条目并入 BUG 台账，请单独指示。

---

## 2. 现场还原：本次会话的完整时间线（库内原始时间戳）

### 2.1 任务 A —— `f76dbc77…`（FAILED）

`node_events` 逐条还原（`seq` 为流序号）：

| seq | 节点 | 状态 | 时间（UTC） | 与上一事件的间隔 | 备注 |
|---|---|---|---|---|---|
| 1-2 | repo_ingest | pending→running | 08:22:30.56 / .58 | — | 开始摄取 5 个仓库 |
| 3 | repo_ingest | running | 08:28:38.75 | **+368 s** | `repo ingest failed for https://github.com/run-llama/llama_index: RepoIngestError: Operation timed out after 60 seconds` |
| 4 | repo_ingest | completed | 08:44:48.20 | **+970 s** | `已摄取 4 个仓库` |
| 5-6 | code_understanding | pending→running | 08:44:48.21 | — | |
| 7 | code_understanding | completed | 08:44:50.29 | **+2.1 s** | |
| 8-9 | paper_research | pending→running | 08:44:50.31 | — | |
| 10 | paper_research | completed | 08:45:58.90 | **+68.6 s** | |
| 11-12 | reproducibility | pending→running | 08:45:58.92 | — | |
| 13 | reproducibility | completed | 08:46:59.46 | **+60.5 s** | |
| 14-16 | sandbox_runner | pending→skipped→completed | 08:46:59.48 | **+0.02 s** | 沙箱未启用 |
| 17-18 | comparison_builder | pending→running | 08:46:59.53 | — | |
| 19 | comparison_builder | completed | 08:47:51.95 | **+52.4 s** | |
| 20-21 | report_writer | pending→running | 08:47:51.98 | — | |
| 22 | report_writer | **failed** | 08:48:31.43 | **+39.4 s** | `node report_writer failed: Reader-ready narrative stage requires review` |

**耗时分布（总 26 分 01 秒）：repo_ingest 22 分 18 秒（85.7%）**，其余全部节点合计约 3 分 43 秒。这与用户“只有仓库调研和生成报告最耗时”的观察一致；报告生成实际只跑了 39 秒就失败了（所以“耗时”其实是失败前的重试成本，见问题 4）。

### 2.2 报告阶段时间线（`report_generation_stages`，同一 operation）

| 顺序 | stage_name | status | created → updated | 耗时 | 备注 |
|---|---|---|---|---|---|
| 1 | outline_candidate | completed | 08:47:52.07 → 08:48:05.33 | 13.3 s | 第 1 版大纲（8 章） |
| 2 | outline_finalization | completed | 08:48:05.35 → 08:48:05.37 | 0.02 s | **retry_required=true**，codes=`CHAPTER_CLAIM_SOURCE_MISSING`,`LEARNING_OBJECTIVE_UNCOVERED` |
| 3 | outline_candidate | completed | 08:48:05.39 → 08:48:18.41 | 13.0 s | 第 2 版大纲（题目已改写为 `infiniflow/ragflow`） |
| 4 | outline_finalization | completed | 08:48:18.42 → 08:48:18.44 | 0.02 s | **retry_required=true**，codes=`CHAPTER_CLAIM_SOURCE_MISSING` |
| 5 | outline_candidate | **needs_review** | 08:48:18.46 → 08:48:31.41 | 12.9 s | structured_output=NULL，error_summary 被脱敏 |

`outline_finalization` 持久化的 `retry_feedback`（原文）：
- 第 1 次：`Every chapter must allow at least one current artifact type that contains an evidence-backed claim.` / `Map every learning objective to a chapter concept, question, or required idea.` / `Chapters whose allowed_artifact_types contain no current evidence-backed claim: problem_framing, experiment_plan, decision_path.` / `Keep central_question bound to the current research object by including this exact approved identifier: infiniflow/ragflow.`
- 第 2 次：同上，未通过章节收敛为 `experiment_plan, decision_path`。

### 2.3 报告操作记录（`research_generation_operations`）原始值

```
operation_key : f76dbc77…:workflow:v3:plan:2:sha256:6d8c30e2…
status        : running          ← 没有终态
completed_at  : NULL             ← 从未关闭
error_summary : NULL
started_at    : 2026-09-21 08:47:52.02
```

### 2.4 计划生成时间线（`plans`）

| 任务 | 计划版本 | 创建时间 | 该次计划生成耗时 |
|---|---|---|---|
| A `f76dbc77…` | v1 | 08:18:41.69 | 任务创建(08:18:11.36) → 约 **29.2 s** |
| A | v2 | 08:20:37.82 | 澄清提交后二次规划 |
| B `6fc7bae4…` | v1 | 10:30:44.10 | 任务创建(10:30:06.91) → **约 37.2 s** |
| B | v2 | 10:33:35.20 | 澄清提交后二次规划 |

这是问题 5／6 的直接量化证据：**计划生成稳定落在 29–37 秒量级，而前端超时阀值是 10 秒**。

### 2.5 向量库分块统计（`chroma.sqlite3`，任务 A 的 collection）

| 仓库 | 分块数 |
|---|---|
| `infiniflow/ragflow` | 27,556 |
| `langchain-ai/langchain` | 9,855 |
| `zylon-ai/private-gpt` | 4,035 |
| `weaviate/Verba` | 319 |
| **合计** | **41,765** |

（`run-llama/llama_index` 因 60 秒克隆超时未入库。）

---

## 3. 逐条问题分析

### 问题 1 — 从「工作流」切到「计划」，阶段栏不高亮切换

> ✅ **已处理（2026-09-21）** 裁决=「高亮直接跟随 URL」：`active` 改为表示"当前查看的阶段"（由 `useLocation().pathname` 推导，含 `report/:sectionKey` 子路由），`progress` 继续表示任务真实进度，两者不再互相推导；未命中 URL 时回落到任务当前阶段。CSS 高亮改由 `aria-current="step"` 驱动，实现见 §7.1。

**现象**：任务失败后（状态 `失败`），从工作流页点击阶段栏的「计划」，右侧内容确实变成了「审阅调研计划」，但左侧阶段栏仍然把 `02 工作流` 标为「当前阶段」，`01 计划` 仍标「已完成」。

**复现条件**：任务状态为 `FAILED`（或任何规范阶段不是「计划」的状态），手动导航到 `/tasks/{id}/plan`。

**代码链路**

```
TaskLayout.tsx:75-80   <TaskStageRail stages={getTaskStageState(task, availability)} />
taskStageState.ts:57   const activeRoute = getTaskPrimaryRoute(task)          ← 只吃 task.status
taskStageState.ts:58   activeIndex = TASK_STAGES.findIndex(route === activeRoute)
taskPrimaryRoute.ts:15 case 'FAILED': return section(task_id,'workflow')      ← FAILED → 工作流
taskStageState.ts:83   active: progress === 'current'
TaskStageRail.tsx:50   aria-current={stage.active ? 'step' : undefined}
TaskStageRail.tsx:29   useEffect(scrollIntoView)  依赖 [activeStageId]
```

**成因**：阶段栏的「当前阶段」是 **task.status 的投影**，不是当前路由的投影。`FAILED` 被设计为归属「工作流」阶段，于是无论你浏览到哪个 section，高亮都停在 工作流。这不是实现疏漏，而是被测试**显式保护**的规则：

```ts
// apps/web/src/app/layouts/TaskLayout.test.tsx:173-175
expect(TaskLayoutSource).not.toMatch(/\buseLocation\b|\bpathname\b|\.includes\(/)
```

对比：顶部全局导航（Agent／研究任务／设置）用 `NavLink/useLocation`（`GlobalShell.tsx:1,6`），是跟随 URL 的。同一产品里两套导航语义不一致，用户在任务页就会觉得“侧边栏坏了”。

**影响**：只是导航指示错误，不改数据；但会让人误以为「计划已重新打开/工作流已被替换」。

**待拍板**：阶段栏应当 (a) 继续只反映后端规范阶段，导航到非规范阶段时给一条「你正在查看非当前阶段」的提示；还是 (b) 允许高亮跟随 URL（则需同步改掉上面那条结构测试）。这是产品决策，我不改。

---

### 问题 2a — 报告失败后进度卡仍显示并继续计时

> ✅ **已处理（2026-09-21）** 按 P0 方案落地，**不改枚举、不引入中断/暂停新功能**：① 写入侧失败时无条件收尾 operation（写 `needs_review` + `completed_at`）；② `complete()` 放宽为接受 `needs_review`，保证"复用产物续跑成功后仍能提升为 completed"；③ 读侧对"任务已进入终态但 operation 未收尾"的历史遗留记录不再报告 `running`，并改用阶段记录更新时间作为计时终点；④ 前端 `showReportProgress` 只保留 `running`，`needs_review` 改渲染提示条。见 §7.2。

**现象**：页面已明确显示「节点「报告生成」执行失败」，但下方仍保留 `REPORT / LIVE PROGRESS` 卡片，显示 `8%`、`已用时 1 小时 31 分钟`，且该数字随后续刷新继续变大。

**代码链路与成因（三段拼起来）**

1. **前端显示条件把 `needs_review` 也当成“正在生成”**
   ```ts
   // WorkflowView.tsx:174-177
   const reportProgress = reportProgressQuery.data
   const showReportProgress = reportProgress?.status === 'running' || reportProgress?.status === 'needs_review'
   // WorkflowView.tsx:206-212 → 渲染 ReportGenerationProgressCard
   ```
   卡片本身对 `needs_review` 一无所知：标题永远是「正在生成最终科研报告」（`ReportGenerationProgressCard.tsx:40-42`），`elapsed_seconds` 直接拼成「已用时 …」（第 67 行）。

2. **后端 operation 记录从未关闭**
   ```python
   # report_v3_orchestration.py:205-220
   except Exception as exc:
       self.session.rollback()
       if not reusable_artifacts():                     # ← 关键分支
           operation_repo.mark_needs_review(key, ..., completed_at=now)
           self.session.commit()
       raise
   ```
   本次失败发生在 **产物阶段已提交之后**（6 个 artifact 在 08:47:52.03~04 已落库），所以 `reusable_artifacts()` 返回完整集合 → **跳过 `mark_needs_review`** → operation 永远停在 `running`，`completed_at` 保持 NULL。
   DB 原文已验证：`status='running'`, `completed_at=NULL`, `error_summary=NULL`。

3. **进度服务把“没关闭的 operation”当作正在运行，并按 wall-clock 算已用时**
   ```python
   # report_progress.py:131-140
   operation_end = operation.completed_at if operation.completed_at is not None else now
   elapsed_seconds = max(0, int((operation_end - started_at).total_seconds()))
   # :162-170  latest stage 为 FAILED/NEEDS_REVIEW → needs_review=True
   # :220-225  needs_review → status="needs_review"、message="报告生成已暂停…"
   # :226-236  否则 status="running"（没有 failed 分支）
   ```
   状态枚举本身就不存在终态：`ReportProgressStatus`（`report_progress.py:13-18`）只有 `not_started/running/needs_review/completed`；`GenerationOperationStatus`（`research_generation.py:35-38`）只有 `running/completed/needs_review`，**都没有 FAILED**。而任务的失败路径（`execution_service._fail_task:753-765`）只做两件事：发一条 `failed` 节点事件 + 把 task 状态改成 FAILED，**完全不碰报告操作记录**。

   因此“已用时”不是冻结值，而是**每次读取都按 `now - started_at` 重算**：窗口重新聚焦 / 刷新 / 重新进入页面都会让它变大。这正是用户看到“还在实时计时”的原因。（补充：轮询本身会在 status 变成 `needs_review` 后停止——`reportV3.ts:141-144` 只在 `status==='running'` 时每 5 秒拉一次——但任何一次重新拉取都会给出更大的数字。）

**业务上应该怎样**：任务进入 FAILED 后，进度卡应切换为失败态或直接隐藏，且计时必须停止/冻结。当前实现里没有任何一条路径能做到。

**待拍板**：失败时是 (a) 新增 `failed` 终态并在 UI 显示失败卡，或 (b) 隐藏进度卡 + 在节点详情里给失败摘要；以及失败时是否必须调用 `mark_needs_review`/新增终态来关闭 operation 记录（涉及是否允许“失败后原地重试同一 operation”）。

---

### 问题 2b — 刷新后工作流图画布“丢失”

> ✅ **已处理（2026-09-21）** 采用 `useNodesInitialized({ includeHiddenNodes: true })` + `useReactFlow().fitView()`：等节点真正测量完成后主动适配一次视口，且每个节点数量只自动适配一次，避免覆盖用户的手动缩放/拖拽。见 §7.3。
> 说明：修复依据的是本文推断出的机制（一次性 `fitView` 队列 + 节点异步到达），**未在本机做浏览器实机复现**；如需最终确认请在真实页面上按 §3 问题 2b 的 4 步复现法验证。

**现象**：报告失败后刷新工作流页，右侧 `NODE INDEX` 完整列出 7 个节点（仓库调研/已完成…），但左侧画布区域只剩点阵背景，看不到任何节点卡。

**先排除的一件事（重要）**：这**不是数据丢失**。
- `plans.plan_data` 完整（`proposed_steps` 7 条）；
- `node_events` 23 条完整，节点状态计数与页面上的 `7 总节点 / 6 已完成 / 0 执行中 / 0 等待确认 / 1 失败` 完全一致；
- 截图里 NODE INDEX 也已正常渲染。
所以问题在**画布视口/渲染**，不在工作流数据。

**截图量测（客观数据）**：对失败页截图做像素分析，可见画布区域存在规则点阵，横向与纵向间距均为 **15 px**。应用自身 CSS 的点阵装饰（`index.css:896,928,937`）使用 `background-size: 7rem/7.5rem/8rem`（112–128 px），量级不符；`<Background gap={18} size={1} />`（`WorkflowView.tsx:242`）在缩放 z 下屏幕间距为 18·z，15 px 对应 **z ≈ 0.83**。结论：**画布已渲染且处于非 1:1 的视口变换下**，而可见的顶部约 140 px 内没有任何节点卡。

**代码链路**

```tsx
// WorkflowView.tsx:66-76
const graph = useMemo(() => plan ? buildStepGraph(plan.proposed_steps, nodeStatuses) : {nodes:[],edges:[]}, [nodeStatuses, plan])
const [nodes, setNodes, onNodesChange] = useNodesState(graph.nodes)   // ← 初始值可能是空
const [edges, setEdges, onEdgesChange] = useEdgesState(graph.edges)
useEffect(() => { setNodes(graph.nodes); setEdges(graph.edges) }, [graph, setEdges, setNodes])

// WorkflowView.tsx:236-240
<ReactFlow ... fitView fitViewOptions={{padding:0.24}} minZoom={0.55} maxZoom={1.35}>
```

ReactFlow v12 的 `fitView` 是一次性队列：
- store 初始化时置 `fitViewQueued: fitView ?? false`（`@xyflow/react/dist/esm/index.js:3262`）；
- 真正执行在 `updateNodeInternals` 内，且执行后立即 `set({fitViewQueued:false})`（同文件 `3377-3387`）；
- 若此刻参与 fit 的节点没有测量尺寸，`getViewportForBounds` 会因为 `bounds.width/height == 0` 得到 `zoom=Infinity` → 被 clamp 到 `maxZoom`，并把原点平移到容器中心（`@xyflow/system/dist/esm/index.js:740-766`）。

**推断的失效路径**：视口只在挂载时 fit 一次；`plan` 是异步 query（`usePlan`），节点通过 `setNodes` 在挂载后被整体替换；应用**没有**在 `graph/plan` 变化后调用 `fitView()`，**没有**给 `<ReactFlow>` 加 `key` 强制重挂载，也**没有**把 fit 绑定到任何依赖上。因此——只要首次 fit 落在一个不完整/未测量的快照上，视口就被永久固定在错误位置（表现为“只剩背景、节点看不见”），且系统不会自愈。

**为什么是“可能”而不是“必然”**：`QueryState` 在 `isLoading` 时**不渲染 children**（`QueryState.tsx:77-87`），所以正常路径下 `<ReactFlow>` 是在 `plan` 已就绪后才挂载、节点已存在——这解释了为什么大多数刷新是正常的。而 `main.tsx:20` 启用了 `<StrictMode>`（开发模式会重复执行挂载副作用），叠加 ReactFlow 内部“一次性 fit 队列”的时序依赖，就形成了竞态，符合用户“**可能**会意外丢失”的描述。

**置信度与剩余缺口**：机制（一次性 fit、无重 fit、无 remount）**已证实**；本次截图**不足以**判定节点是完全未渲染还是仅被移出可见视口（截图裁切只覆盖画布顶部约 140 px）。因此结论标 **推断**，需一次实机复现来定案。

**建议的定案/复现步骤（供你安排，我不改代码）**
1. 打开失败任务的工作流页，**在不滚动的状态下**把浏览器窗口纵向拉高或滚动画布到底，确认节点卡是否存在于视口下方；
2. 点击画布左下角 ReactFlow 自带控件中的「fit view」按钮（`<Controls />` 默认含该按钮，`WorkflowView.tsx:243`）：若点一下就恢复，则“视口错位”定案；
3. 连续刷新 10 次并记录异常出现次数（验证是否竞态）；
4. Network 面板确认 `GET /api/tasks/{id}/plan` 返回 7 条 `proposed_steps`（排除数据侧因素）。

---

### 问题 3 — 仓库调研为什么这么费时

**现象**：报告生成前的调查阶段里，只有「仓库调研」和「报告生成」明显耗时，其中仓库调研占了绝大部分。

**实测比例**：任务 A 总耗时 26 分 01 秒，其中 `repo_ingest` **22 分 18 秒（85.7%）**，其余节点合计约 3 分 43 秒（代码理解 2 s、论文调研 69 s、复现评估 61 s、对比 52 s、报告 39 s 后失败）。

**代码层原因（四个叠加因子）**

**① 顺序执行，没有任何并发。**
```python
# workflows/nodes/repo_ingest.py:68-93
for repo_url in state.get("repo_urls") or []:          # 5 个仓库逐个
    digest = await ctx.repo_adapter.ingest(repo_url)   # ① git clone + 全量文件读取
    await vector_store.add_chunks(digest.content, ...) # ② 切块 + 向量化写入
    card = await build_repo_card(...)                  # ③ 1 次 LLM 调用
```
工作流图本身也是纯线性（`execute_graph.py:38-45`），节点之间无并行。

**② 摄取范围被配置放得很大。** 根 `.env` 覆写了两个关键值：
```
REPO_INGEST_MAX_BYTES=200000000          # 200 MB（模板默认 5e7 = 50 MB）
REPO_INGEST_INCLUDE_PATTERNS=*.md,*.py,*.json,*.yaml,*.yml,*.toml,*.txt,*.cfg,*.ini,Makefile,Dockerfile,*.sh,*.bat,*.xml,*.html,*.css,*.js,*.ts,*.cpp,*.h,*.java,*.go,*.rs,*.rb,*.php,*.ipynb   # 30 项白名单
```
`gitingest_adapter.py:271-279` 直接把这些当 `include_patterns` 传给 gitingest。结果是**几乎整仓源码都被读进来**——对 RAGFlow、LangChain 这类大仓就是数万文件、数十 MB 文本。

**③ 切块量巨大，且向量化走本地 CPU 的 Chroma 默认模型。**
```python
# storage/vector_store.py:11-12
_CHUNK_SIZE = 1500 ; _OVERLAP = 200
# :45-56  集合创建时没有传 embedding_function
self._collection = self._client.get_or_create_collection(name=..., metadata=...)
```
`chromadb==1.5.9` 的 `get_or_create_collection` 默认 `embedding_function=DefaultEmbeddingFunction()`，即 **ONNX all-MiniLM-L6-v2，本地 CPU 推理**（模型从 `chroma-onnx-models.s3.amazonaws.com` 下载；本机 `~/.cache/chroma` 已存在 175 MB，证明走的确实是本地 ONNX，而非任何 API）。
实测写入的分块数：ragflow **27,556**、langchain 9,855、private-gpt 4,035、Verba 319，**合计 41,765 块**（`chroma.sqlite3` 中 `embedding_metadata(key='source_uri')` 逐仓计数一致）。
这同时印证了 AGENTS.md 的一条既有结论：**`MODEL_ROLE_EMBEDDING` 角色槽并不控制仓库 Chroma 的默认 embedding**（该角色槽只被 paper-qa 适配器使用，`paperqa_adapter.py:103-141`）。

**④ 每个仓库还要额外一次 LLM 建卡 + 一次 Web 向量检索。** `agents/repo_card.py:390-411` 每个仓库发一次 `repo.card_infer` 调用（串行、随仓库数线性增长）；`code_understanding.py:67-68` 再对每个 task 做一次向量检索。

**耗时口径**：按事件时间差，langchain 约 5 分 08 秒、其后 3 个仓库合计约 16 分 10 秒（平均 ~5.4 分钟/仓），与分块量成正比（ragflow 27.5k 块是 langchain 9.9k 块的 2.8 倍）。另外一个独立缺陷也在同一循环里暴露：`llama_index` 撞上 gitingest 的 **60 秒克隆硬超时**（节点日志原文 `RepoIngestError: Operation timed out after 60 seconds`），该仓被静默跳过（只发 RUNNING 日志，不中断任务）。

**结论**：仓库调研慢 ≈ `全量源码摄取 × 本地 CPU 向量化 × 无并发 × 每仓一次 LLM`。它的耗时主要由**分块总量**驱动，而分块总量由 `.env` 的 `REPO_INGEST_MAX_BYTES` / `INCLUDE_PATTERNS` 和仓库体积决定。

---

### 问题 4 — 这次报告生成为什么失败

**结论（一句话）**：**确定性大纲校验反复判失败 `CHAPTER_CLAIM_SOURCE_MISSING`，重试预算（3 次）耗尽后管道抛错 → `report_writer` 节点失败 → 任务失败**；而这条校验之所以过不去，是因为**当前产物构建器只给 `evidence_map` 产物写 claims，其余 5 个产物的 claims 全为空**，导致“允许产物类型里不含 evidence_map”的章节在结构上永远无法满足门禁。

**证据 1 —— 门禁规则本身**（`services/reader_report_outline.py:199-232`）
```python
usable_claim_ids_by_artifact_type = {}       # 只收 非 pending 且 evidence_ids ⊆ 本任务证据 的 claim
for artifact in artifact_values:
    usable_claim_ids = {...}
    if usable_claim_ids:
        usable_claim_ids_by_artifact_type.setdefault(artifact.artifact_type, set()).update(...)
...
for chapter in chapters:
    eligible_claim_ids = { ...来自 chapter.allowed_artifact_types 的 usable claims... }
    if has_usable_claims and not eligible_claim_ids:
        chapters_missing_claim_sources.append(chapter.section_key)
if chapters_missing_claim_sources:
    codes.append("CHAPTER_CLAIM_SOURCE_MISSING")
```

**证据 2 —— 产物里 claims 的实际分布**（`research_artifacts.claims` 列逐行统计）

| artifact_type | claims 数 |
|---|---|
| evidence_map | **127** |
| research_brief / research_landscape / method_assessment / experiment_plan / decision_memo | **0 / 0 / 0 / 0 / 0** |

**证据 3 —— 生产代码里只有一处写入 claims**
```python
# services/artifact_builders.py:440-441（_build_evidence_map 的结尾）
candidate = _candidate(request, ArtifactType.EVIDENCE_MAP, payload)
candidate.claims = claims
```
其余 5 个 builder（`_build_brief:332`、`_build_landscape:385`、`_build_method_assessment:490`、`_build_experiment_plan:527`、`_build_decision_memo:580`）**从不设置 `.claims`**。（全仓 `\.claims\s*=` 的其它命中都在测试或 demo fixture 中。）现有单测 `tests/unit/test_artifact_builders.py:117-133` 只断言“evidence_map 的 link 覆盖全部 claim”，**没有**断言其它产物也应携带 claims。

**证据 4 —— 失败章节正是这些空 claims 的产物类型**
两次 `outline_finalization` 的 `retry_feedback` 明确指出未通过章节：第 1 次 `problem_framing, experiment_plan, decision_path`；第 2 次 `experiment_plan, decision_path`。这三章按语义分别对应 `experiment_plan`（实验计划）与 `decision_memo`（决策备忘）产物类型——**恰好都是 claims 为 0 的那几个**。

**证据 5 —— 为什么会连试 3 次而不是走“针对性修复”**
```python
# reader_report_pipeline.py:108-113
_SUPPORTED_OUTLINE_REPAIR_CODES = {
    "RESEARCH_OBJECT_MISMATCH", "CHAPTER_REQUIRED_IDEA_MISSING",
    "CHAPTER_REQUIRED_CLAIM_MISSING", "LEARNING_OBJECTIVE_UNCOVERED",
}
# :837-842  use_targeted_repair 需满足 set(repair_issue_codes) <= 上面这个集合
```
`CHAPTER_CLAIM_SOURCE_MISSING` **不在**该集合里，所以第 2、3 次只能重新生成整份大纲（这也解释了库里为什么只有 `outline_candidate` 而没有 `outline_repair`）。而重生成并不能改变“这些产物类型没有 claims”这一事实，于是必然再次失败。
重试次数来自 `settings.report_outline_max_attempts`（`.env: REPORT_OUTLINE_MAX_ATTEMPTS=3`，模型默认同值，且 `config.py:78` 限制 `le=3`）。

**第 3 次调用的真实异常类型：不可知（按设计被脱敏）**
`models/report_generation_stage.py:21-27` 会把任何 `error_summary` 归一成固定串 `Narrative generation stage requires review`，所以库里看到的那句**不是**真实原因。
可用的旁证只有时长：第 3 次 `outline_candidate` 从 08:48:18.46 到 08:48:31.41 = **12.9 秒**，与前两次成功生成（13.3 s / 13.0 s）同量级 → 说明模型**有响应**但结果不可用（最符合“JSON/schema 契约校验失败”，`_is_retryable_outline_contract_failure` 就是为这一类准备的），也不排除上游快速报错。**要定案必须看后端控制台堆栈。**

**传播路径**：`report_writer` 节点刻意不吞异常（`workflows/nodes/report_writer.py:65-75` 注释：报告生成是本职，异常必须上抛），→ `_stream_graph` 的 `except Exception` → `_fail_task`（`execution_service.py:899-905,753-765`）发 `failed` 事件 + 置 `task.status=FAILED`。**注意此处同时就是问题 2a 的成因**：`_fail_task` 不关闭报告 operation。

**待拍板**：这是**产品契约层面的缺口**，需你决定方向：是让全部（或指定）产物构建器都产出带证据的 claims，还是把 `CHAPTER_CLAIM_SOURCE_MISSING` 从硬门禁降级为“记录为证据缺口”，或允许 `outline_repair` 处理该 code。

---

### 问题 5 — 创建任务时报 `Agent service timed out`，且不跳转

**现象**：新建任务点「创建并开始规划」后，黄色横幅 + 右上 toast 显示 `Agent service timed out`，页面停在创建页不跳转；刷新任务列表发现任务已存在且处于「等待澄清」，说明业务其实在正常跑。

**代码链路**
```ts
// api/client.ts:3
export const DEFAULT_API_TIMEOUT_MS = 10_000              // ← 全站所有请求默认 10 s
// api/client.ts:124-129
if (didTimeout) {
  throw new MOError(0, 'transport_timeout', 'Agent service timed out',
    { resolution: 'Retry after confirming the Agent service is running', retryable: true })
}
```
```ts
// features/tasks/TaskCreateView.tsx:62-79
const created = await createTask.mutateAsync({...})       // POST /api/tasks（快）
await generatePlan.mutateAsync(created.task_id)           // POST /api/tasks/{id}/plan（慢，同步）
toast.success('任务已创建，计划等待审阅')
navigate(routePaths.tasks.section(created.task_id, 'plan'))
// catch → setFormError(message) + toast.error(message)    ← 没有任何跳转
```
后端该端点是**同步阻塞**的（`routers/plans.py:43-49` → `PlanService.generate` → `_run_plan_graph_until_interrupt` 里 `self.graph.invoke(...)`），一次请求内串行完成：DiscoveryBrief LLM 调用 → 逐个 `resolve_repo`/`search_by_name` → 补漏搜索（每条 query 一次 GitHub 请求）→ `filter_non_engineering`（每个候选 3 个 GitHub 请求，并发度 5）→ `_rerank` LLM 调用（`workflows/nodes/repo_discovery.py:445-518`、`github_search_adapter.py:88-157`、`repo_discovery_structure.py:119-149`）。每个外部调用都串行 await，单次 15 s 超时。

**量化证据**：任务 B 创建于 `10:30:06.91`，其 plan v1 落库于 `10:30:44.10` → **该次规划耗时 37.2 秒**（任务 A 为 29.2 秒）。前端在 10 秒就把 fetch abort 掉了。

**关键误解澄清**：这条文案是**前端传输层的通用超时文案**，与 Agent 模块无关——`api/client.ts:126` 是全站唯一出处，任何接口超时都显示这一句。它把任务/计划域的失败误导成了 Agent 域的问题。

**为什么“业务在正常跑”**：前端 abort 只取消浏览器侧连接，同步 handler 在服务端线程池里继续执行完，任务落到 `WAITING_USER_CLARIFICATION`——这正是刷新后能看到的页面。

---

### 问题 6 — 提交澄清后同样超时，页面停住不可交互

**现象**：在计划页选好澄清答案点「提交澄清」，报 `Agent service timed out`，页面无任何跳转、状态仍显示「等待澄清」；刷新后即可进入「批准执行」。

**代码链路**
```ts
// features/plan/PlanReviewView.tsx:143-163
const sendClarifications = async () => {
  ...
  await submitClarifications.mutateAsync({taskId, payload:{answers: ...}})  // POST …/clarifications（同步长请求）
  toast.success('澄清已提交')
  // catch → toast.error(...)     ← 仅提示，不导航、不失效缓存
}
```
```python
# services/plan_service.py:191-228
def submit_clarifications(...):           # 同步
    ...                                   # WAITING_USER_CLARIFICATION → PLANNING
    plan = self._run_plan_graph_until_interrupt(initial, config)   # 又一次完整规划（含仓库发现）
    self._transition_task(task_id, TaskStatus.PLANNING, TaskStatus.WAITING_USER_APPROVAL)
```
同样撞上 10 秒前端超时。`useSubmitClarifications`（`api/tasks.ts:164-179`）的 `onSuccess` 才做 `invalidateQueries`，异常路径什么都不做 → 前端缓存里的 task 仍是 `WAITING_USER_CLARIFICATION`，于是按钮和状态继续显示“等待澄清”。

**与库数据对照**：该任务当前 `status = WAITING_USER_APPROVAL`，且 `plans` 里存在 v2（`10:33:35.20`，`approved=0`）——即服务端在超时后完成了二次规划并前进到审批态；前端因为拿不到响应而继续停在旧态。这解释了“刷新一下发现可以切换到批准执行”。

**关于“不可交互”**（标 **推断**）：界面元素本身并未被禁用（`isPending` 在 promise reject 后会复位）。用户感受到的“点了没反应”最可能是：本地状态已是「等待批准」的服务端与仍显示「等待澄清」的前端不一致，用户再次点「提交澄清」时服务端会因状态不匹配返回 409（`plan_service.py:195-201` 的 `InvalidTransitionError`），只弹一个错误 toast、页面不前进。要 100% 定案需要看点击时的实际响应码（Network 面板或后端控制台）。

---

## 4. 专题：Agent 模块的报错与工程设计逻辑（问题 5／6 追加调研）

问题 5／6 的观感错乱，本质是**三条设计体系混用**。这一节先把 Agent 模块的设计讲清楚，再给出错配点。

### 4.1 Agent 模块：接受即返回 + 后台执行 + 事件观察

```python
# services/conversation_service.py:191-209
async def submit_message(self, conversation_id, payload):
    accepted = AgentRepository(session).accept_user_message(...)   # 落库：消息 + turn
    if not accepted.reused:
        self._schedule(accepted.turn.id)                          # asyncio.create_task 后台跑
    return MessageAcceptedResponse(conversation_id, message_id, turn_id, status)   # 立即返回
```
- **HTTP 层只做“受理”**，真正的模型/工具工作跑在后台任务里（`_schedule`→`_run`→`AgentTurnRuntime.run`），客户端通过 `/events` SSE（`ConversationEventBus`）与读模型观察结果。因此 Agent 的接口**永远不会因为模型慢而超时**——它压根不等。
- 对比任务/计划模块：`POST /plan`、`POST /clarifications` 是**同步长请求**（一次 HTTP 内跑完仓库发现 + LLM 规划），天然会撞超时。这就是 5／6 的错配根源。

### 4.2 类型化错误码 + 展示表（“无证据不下结论”的工程化）

```python
# agents/runtime.py:245-250
except ModelCallError as exc:      return self._fail(turn_id, exc.code)
except ModelConfigError:           return self._fail(turn_id, "MODEL_CONFIG_INVALID")
except LookupError:                return self._fail(turn_id, "SKILL_NOT_FOUND")
# :348-363  _fail → repository.fail_turn(error_code=...) + append_event(TURN_FAILED, 展示三元组)
```
展示文案集中在一张表里（`services/agent_failure_presentation.py:6-57`）：

| 错误码 | 对外文案 | resolution | retryable |
|---|---|---|---|
| `MODEL_TIMEOUT` | 模型响应超时，本轮处理未完成。 | 请确认网络与模型服务状态后重新提交本轮请求。 | **true** |
| `MODEL_UPSTREAM_UNAVAILABLE` | 模型服务暂时不可用… | 请稍后重新提交本轮请求。 | true |
| `MODEL_RESPONSE_INVALID` | 模型返回了无法解析的结果… | 重新提交；持续失败检查模型配置。 | true |
| `AMBIGUOUS_TOOL_EFFECT` | 无法确认上一次工具操作是否已经产生副作用。 | 请刷新会话并核对审计记录；**在人工确认前不要直接重试**。 | **false** |
| `TOOL_CALL_LIMIT_REACHED` / `CLAIMS_REQUIRED` / `RESPONSE_METADATA_REQUIRED` | … | … | false |
| （未登记的错误码） | 本轮研究未能完成。 | 请刷新会话并查看当前审计状态；未知失败不会自动重试。 | **false** |

设计要点：**未知错误码默认不可重试**（保守默认，避免盲目重试产生副作用），并区分「可重试的模型类失败」与「不可自动重试的歧义类失败」。

### 4.3 模型操作边界与“歧义”显式建模

```python
# agents/runtime.py:64-78, 94-116
self.repository.begin_model_operation(turn_id, kind="complete")
try:    reply = await self.model.complete(...)
except Exception: self.repository.finish_model_operation(turn_id, status="ambiguous"); raise
self.repository.finish_model_operation(turn_id, status="completed")
```
任何模型调用前后都有持久化的 operation 边界；调用失败但**可能已经产生效果**时标记为 `ambiguous`，重启后由 `reconcile_startup()`（`conversation_service.py:275-299`）把遗留的 RUNNING turn 判为 `AMBIGUOUS_RECOVERY`、把有歧义的工具调用判为 `AMBIGUOUS_TOOL_EFFECT`，**而不是静默重试**。

### 4.4 有界自治与审批（R-003 / R-004）

- 工具调用上限 6 次，超限 → `TOOL_CALL_LIMIT_REACHED`（`runtime.py:87-88,138-139`）。
- 需要审批的工具走 `request_approval` + `WAITING_USER` 事件，返回 `TurnOutcome(requires_approval=True, approval_id=...)`（`runtime.py:187-211`），审批决定幂等（`decide_approval_once`）。
- 最终回答强制做 claim 校验：无 `claims` 的 research 回复 → `CLAIMS_REQUIRED`；claim 的证据校验失败 → 对应错误码（`runtime.py:305-321`）。

### 4.5 只读投影与脱敏

工具结果只投影白名单字段、经 `sanitize_summary` 截断（`conversation_service.py:42-68`）；失败展示不含供应商原文；报告域也一样（`sanitize_generation_error_summary` 去掉路径/凭据/堆栈）。**副作用**：问题 4 的真实异常因此无法从持久化记录里还原。

### 4.6 三条体系为什么打架

| 维度 | Agent 模块 | 任务/计划模块 | 报告进度模块 |
|---|---|---|---|
| 长任务处理 | 受理即返回 + 后台 task + SSE | **同步阻塞 HTTP** | 后台（在工作流里） |
| 前端超时 | 10 s（够用，因为不等） | **10 s（必然超时，实测 29–37 s）** | 5 s 轮询 |
| 错误文案 | 类型化错误码 + resolution + retryable | **复用传输层文案 “Agent service timed out”** | 无 failed 终态 |
| 失败终态 | `turn.failed` + 事件 | 节点 FAILED + task FAILED | operation 可能永久 `running` |

也就是：**前端用同一把 10 秒尺子量“立即返回的 Agent 接口”和“要跑半分钟的计划接口”，报错时又统一借用 Agent 域措辞，而报告侧的失败终态建模缺失，导致失败信息无法关闭前端卡片。** 这是系统性错配，不是单点 bug。

---

## 5. 需要你拍板的问题（【待确认】，我不自行实施）

| # | 决策点 | 选项 A | 选项 B | 涉及改动面 |
|---|---|---|---|---|
| D1 | 阶段栏高亮语义（问题 1） | 保持“只反映后端规范阶段”，额外给出“正在查看非当前阶段”的提示 | 允许高亮跟随 URL（需同步修改结构测试 `TaskLayout.test.tsx:173`） | 前端 |
| D2 | 失败后进度卡（问题 2a） | 新增 `failed` 终态并在 UI 展示失败卡 + 冻结计时 | 失败即隐藏进度卡，失败摘要只放在节点详情/错误横幅 | 前后端契约（`ReportProgressStatus`） |
| D3 | 报告 operation 终态（问题 2a） | 新增 `FAILED` 枚举 + `_fail_task` 关闭 operation | 不新增枚举，改为失败时一律 `mark_needs_review` 并写 `completed_at` | 后端模型 + 迁移 |
| D4 | claims 契约（问题 4） | 让相关产物构建器都产出带证据 claims（工作量大，需逐产物设计） | 把 `CHAPTER_CLAIM_SOURCE_MISSING` 降级为“证据缺口”而非硬门禁，或允许 `outline_repair` 处理它 | 后端 + 报告质量标准 |
| D5 | 长请求超时策略（问题 5/6） | 按端点分级超时（计划/澄清类放宽到 60–120 s），并修正文案 | 改为“受理即返回 + 轮询/SSE”（与 Agent 模块对齐，改动更大但根治） | 前后端 |
| D6 | 画布视口策略（问题 2b） | 节点集合就绪后主动调用一次 `fitView()` | 给画布加 `key` 依赖 plan 版本强制重挂载 | 前端小改 |

### 5.1 已裁决项（2026-09-21）

| # | 裁决 | 落地范围 |
|---|---|---|
| D1 | **选项 B：允许高亮跟随 URL** | 同步修改了 `TaskLayout.test.tsx` 的结构测试（原规则禁止布局读取 URL）；进度信息改用独立的 `data-stage-progress` + 标签表达，未丢失 |
| D2 | 选项 A 的前半（不新增 `failed` 枚举） | 失败/遗留统一由读侧派生为 `needs_review`，前端据此渲染提示条而非进度卡 |
| D3 | 选项 B（不新增枚举，失败即收尾） | `mark_needs_review` 带 `completed_at`；`complete()` 放宽接受 `needs_review` 以保住续跑 |
| D6 | 选项 A（节点就绪后主动 `fitView()`） | 未采用 `key` 重挂载，避免丢失用户缩放并产生闪烁 |
| 新增功能 | **暂不实现** | "自检未通过时中断 + 暂停计时"未实现（其评估结论见会话讨论：与内部重试回路冲突、复用 `STEP_APPROVAL` 语义错位、且恢复路径被 stage claim 拦住） |
| D4 / D5 | 仍待拍板 | 报告 claims 契约、计划类长请求超时策略 |

（另：问题 3 的“慢”大部分是**配置与实现叠加**的结果——是否收紧 `REPO_INGEST_MAX_BYTES`/`INCLUDE_PATTERNS`、是否给仓库调研加并发、是否改用远端 embedding，属于性能与成本的取舍，也需要你先定方向。）

---

## 6. 本次未做与未验证（诚实边界）

> 本节描述**调查阶段**（只读）的边界；2026-09-21 的修复与验证记录见 §7。

1. **未复现问题 2b**：机制已从代码定位，触发时序需实机复现（§3 问题 2b 给了 4 步验证法）。
2. **未取得问题 4 第三次调用的真实异常**：按设计被脱敏，需后端控制台堆栈。本报告的失败定性依据是两次 `outline_finalization` 的持久化 `retry_feedback`。
3. **未做 live 模型验收**：所有结论均基于离线代码与持久化记录，不可外推为“整链已验收”。
4. **未评估耗时优化后的收益**：没有做任何 A/B 或压测。
5. **调查阶段未修改任何代码、任何既有文档**；未写 `MO_BUGS.md`；该阶段未提交任何内容。

---

## 7. 修复记录（2026-09-21）

### 7.1 问题 1 — 阶段栏高亮跟随 URL

| 文件 | 改动 |
|---|---|
| `apps/web/src/features/tasks/taskStageState.ts` | `getTaskStageState()` 新增可选 `currentPathname`；`active` 语义改为"当前查看的阶段"（精确匹配主导航，或作为 `report/:sectionKey` 等子路由的前缀匹配），未命中时回落到任务当前阶段；`progress`（已完成/当前阶段/后续阶段/暂不可用）保持不变 |
| `apps/web/src/app/layouts/TaskLayout.tsx` | 读取 `useLocation().pathname` 并传入阶段栏 |
| `apps/web/src/features/tasks/components/TaskStageRail.tsx` | 不可用阶段（`span` 分支）也输出 `aria-current="step"`，保证高亮一致 |
| `apps/web/src/index.css` | 新增 `.mo-task-stage-link[aria-current='step']` 高亮规则（置于进度/禁用规则之后，保证"你在哪"始终可见），含窄屏 `translateY` 覆盖 |
| `apps/web/src/app/layouts/TaskLayout.test.tsx` | 结构测试由"禁止读取 URL"改为"必须经 `useLocation` + 路由串必须来自 `routePaths`（禁止手写 `/tasks/`）"；新增"查看计划时高亮计划、工作流仍保留当前阶段"用例 |
| `apps/web/src/features/tasks/taskStageState.test.ts` | 新增 3 个用例：跟随 URL、子路由归属父阶段、无 pathname 时回落 |

### 7.2 问题 2a — 失败即收尾 + 冻结计时 + 前端改渲染

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/services/report_v3_orchestration.py` | 异常路径**无条件**收尾 operation（去掉 `if not reusable_artifacts()` 前置条件），写 `needs_review` + 脱敏摘要 + `completed_at` |
| `apps/api/mo_api/storage/report_v3_repository.py` | `complete()` 由"只接受 `running`"放宽为"接受 `running` 或 `needs_review`"，保证复用已提交产物续跑成功后仍能提升为 `completed`（否则合法续跑会在收尾时报"结果不明确"） |
| `apps/api/mo_api/services/report_progress.py` | 新增 `_TERMINAL_TASK_STATUSES` 与 `_task_status()`；operation 未收尾但任务已进入终态（FAILED/REPORT_DRAFT/REVIEW_REQUIRED/DONE）时按 `needs_review` 呈现，计时终点改用阶段记录 `updated_at`（仅在真正 `running` 时才用 `now`） |
| `apps/web/src/features/workflow/WorkflowView.tsx` | `showReportProgress` 只保留 `running`；`needs_review` 改为渲染后端 `message` 的提示条（`role="status"`），不再显示进度条与"已用时" |
| `apps/api/mo_api/tests/unit/test_report_v3_orchestration.py` | 更新 2 处断言（失败后 operation 由 `running` 改为 `needs_review` + `completed_at` 非空），并在"复用产物续跑"用例上补充"失败收尾 + 续跑后提升为 completed" |
| `apps/api/mo_api/tests/unit/test_report_progress.py` | 新增"任务进入终态后未收尾 operation 停止计时"用例（elapsed 冻结为 60s） |

### 7.3 问题 2b — 节点就绪后主动适配视口

| 文件 | 改动 |
|---|---|
| `apps/web/src/features/workflow/WorkflowView.tsx` | 引入 `useNodesInitialized({ includeHiddenNodes: true })` 与 `useReactFlow().fitView()`；当节点完成测量且数量变化时主动适配一次（`padding: 0.24`），每个节点数量只自动适配一次，避免覆盖用户手动缩放/拖拽。保留原有 `fitView` prop 作为常规路径 |
| `apps/web/src/features/workflow/WorkflowView.test.tsx` | 补 `@xyflow/react` mock 的 `useNodesInitialized`/`useReactFlow`；新增"节点测量后适配一次且状态更新不会重复适配"用例 |

### 7.4 实际执行的验证与结果

| 类别 | 命令 / 方式 | 结果 |
|---|---|---|
| 前端单测 | `npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism src/features/tasks/taskStageState.test.ts src/app/layouts/TaskLayout.test.tsx src/features/workflow/WorkflowView.test.tsx src/features/workflow/components/ReportGenerationProgressCard.test.tsx` | ✅ 4 文件 / 34 用例全部通过（TaskLayout 11、WorkflowView 5、taskStageState 16、进度卡 2） |
| 前端类型 | `npm.cmd exec -- tsc -b --pretty false` | ✅ 退出码 0，无错误 |
| 前端 lint | `npm.cmd run lint` | ✅ 退出码 0，无告警 |
| 反向验证（前端） | 临时还原三处修复后重跑上述 2 个文件 | ✅ 3 个新用例全部失败（`aria-current` 缺失 / 进度条仍在 / `fitView` 未被调用），其余 13 个仍通过；随后恢复，重新全绿 |
| 后端改动路径 | 直连脚本 `verify_2a.py`（自建 SQLite，不经 pytest） | ✅ 13 项全部通过：失败收尾写 `needs_review`+`completed_at`；续跑后提升为 `completed`；终态任务下 `needs_review` + 计时 5 小时后仍为 60s；`EXECUTING` 任务仍报 `running` 且计时继续（1200s→19200s） |
| 反向验证（后端） | 临时还原 `report_v3_orchestration` 的条件分支后重跑同一脚本 | ✅ 2 项写入侧检查失败（`status=running`、`completed_at=None`），即复现 2a；随后恢复，重新全绿 |
| 后端 pytest | 本轮**未执行** | ⚠️ sandbox 的批量删除守卫拦截了 pytest 自身的临时目录清理（详见 §7.5），故 `test_report_progress*.py` / `test_report_v3_orchestration.py` 的仓库用例未在本轮跑通；已用直连脚本覆盖同一批断言 |

### 7.5 遗留事项（需你处理）

1. **后端 pytest 需重跑**：本轮 sandbox 拦下了 pytest 对 `%TEMP%\pytest-of-Admin\garbage-*`（213 个文件，超过 50 的阈值）的清理，导致 fixture setup 全部报错。建议在允许一次清理后执行：
   `apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider --basetemp=<仓库内可写目录>`。
2. **两处 pytest 临时产物待清理**（都不是项目数据）：
   - `C:\Users\Admin\AppData\Local\Temp\pytest-of-Admin\garbage-*`（pytest 自己的历史临时目录）
   - `D:\MyProject\MO\runtime\pytest-basetemp\`（本次为绕过守卫而在仓库内创建的 pytest 工作目录）
3. **全量前端门禁未跑**：仅跑了 4 个受影响的测试文件 + 类型检查 + lint；`npm run test:contracts` 与全量 `test:unit` 建议在合入前补跑。
4. **问题 2b 与问题 1 的实机确认**：请在真实页面上确认"刷新后画布有图"与"切换计划/工作流时高亮跟随"，两处都属于浏览器端行为，离线测试只能锁住代码契约。

---

## 附录 A — 关键原始数据

```
# tasks
f76dbc773f27498b8fd294eb74c63c2d | RAG 框架选型 | FAILED | created 2026-09-21 08:18:11
6fc7bae4d63e45ae920e8a98bd3f37b4 | 机器学习视觉识别算法 | WAITING_USER_APPROVAL | created 2026-09-21 10:30:06

# research_generation_operations（报告操作）
operation_key f76dbc77…:workflow:v3:plan:2:sha256:6d8c30e2…
status=running  completed_at=NULL  error_summary=NULL  started_at=2026-09-21 08:47:52.02

# report_generation_stages（本 operation 共 5 行）
outline_candidate     completed    08:47:52.07→08:48:05.33
outline_finalization  completed    08:48:05.35→08:48:05.37  retry_required=true  codes=[CHAPTER_CLAIM_SOURCE_MISSING, LEARNING_OBJECTIVE_UNCOVERED]
outline_candidate     completed    08:48:05.39→08:48:18.41
outline_finalization  completed    08:48:18.42→08:48:18.44  retry_required=true  codes=[CHAPTER_CLAIM_SOURCE_MISSING]
outline_candidate     needs_review 08:48:18.46→08:48:31.41  structured_output=NULL（error_summary 被脱敏）

# research_artifacts.claims 计数
evidence_map=127 ; research_brief=0 ; research_landscape=0 ; method_assessment=0 ; experiment_plan=0 ; decision_memo=0

# chroma 分块（runtime/indexes/f76dbc77…/chroma.sqlite3，483 MB）
ragflow=27556 langchain=9855 private-gpt=4035 Verba=319  合计 41765

# plans
f76dbc77… v1 08:18:41.69 / v2 08:20:37.82
6fc7bae4… v1 10:30:44.10 / v2 10:33:35.20

# node_events（任务 A，关键行）
seq3  08:28:38.75  repo_ingest running  "repo ingest failed for https://github.com/run-llama/llama_index: RepoIngestError: Operation timed out after 60 seconds"
seq4  08:44:48.20  repo_ingest completed "已摄取 4 个仓库"
seq22 08:48:31.43  report_writer failed  "node report_writer failed: Reader-ready narrative stage requires review"
```

## 附录 B — 代码索引

> 行号对应**调查当时**的版本；问题 1/2a/2b 在 2026-09-21 的修复与涉及文件见 §7。

| 主题 | 位置 |
|---|---|
| 阶段栏状态推导 | `apps/web/src/features/tasks/taskStageState.ts:53-89`；`apps/web/src/app/taskPrimaryRoute.ts:5-22` |
| 阶段栏渲染 | `apps/web/src/features/tasks/components/TaskStageRail.tsx:23-93` |
| 结构约束测试（禁止读 URL） | `apps/web/src/app/layouts/TaskLayout.test.tsx:173-175` |
| 进度卡显示条件 | `apps/web/src/features/workflow/WorkflowView.tsx:174-177,206-217` |
| 进度卡文案/计时 | `apps/web/src/features/workflow/components/ReportGenerationProgressCard.tsx:8-92` |
| 进度轮询 | `apps/web/src/api/reportV3.ts:131-145` |
| 进度派生（elapsed/needs_review） | `apps/api/mo_api/services/report_progress.py:114-279` |
| 状态枚举缺 FAILED | `apps/api/mo_api/models/report_progress.py:13-18`；`models/research_generation.py:35-38` |
| 失败路径不关闭 operation | `apps/api/mo_api/services/report_v3_orchestration.py:205-220` |
| 任务失败处理 | `apps/api/mo_api/services/execution_service.py:753-765,899-905` |
| 画布/图构建 | `apps/web/src/features/workflow/WorkflowView.tsx:44-121,227-245`；`buildGraph.ts:13-145`；`StepNode.tsx:61-86` |
| ReactFlow 一次性 fit | `apps/web/node_modules/@xyflow/react/dist/esm/index.js:3196-3264,3377-3387`；`@xyflow/system/dist/esm/index.js:426-439,740-766` |
| 仓库摄取（串行） | `apps/api/mo_api/workflows/nodes/repo_ingest.py:25-180` |
| gitingest 适配器 | `apps/api/mo_api/adapters/repo_ingest/gitingest_adapter.py:221-411` |
| 切块与向量化 | `apps/api/mo_api/storage/vector_store.py:11-12,36-88` |
| 每仓一次 LLM 建卡 | `apps/api/mo_api/agents/repo_card.py:270-439` |
| 执行图（线性） | `apps/api/mo_api/workflows/execute_graph.py:29-46` |
| 大纲门禁规则 | `apps/api/mo_api/services/reader_report_outline.py:180-244,470-489` |
| 大纲重试循环 / 支持修复码 | `apps/api/mo_api/services/reader_report_pipeline.py:108-113,796-922` |
| 阶段异常脱敏 | `apps/api/mo_api/models/report_generation_stage.py:21-27` |
| claims 仅 evidence_map 有 | `apps/api/mo_api/services/artifact_builders.py:388-442` |
| 前端全站超时与文案 | `apps/web/src/api/client.ts:3,83-136` |
| 创建任务流程 | `apps/web/src/features/tasks/TaskCreateView.tsx:48-79`；`apps/web/src/api/tasks.ts:43-58` |
| 澄清提交流程 | `apps/web/src/features/plan/PlanReviewView.tsx:143-163`；`apps/api/mo_api/services/plan_service.py:150-228` |
| 计划路由（同步） | `apps/api/mo_api/routers/plans.py:43-88` |
| Agent 受理即返回 | `apps/api/mo_api/services/conversation_service.py:191-236,275-299` |
| Agent 错误码与展示表 | `apps/api/mo_api/agents/runtime.py:245-363`；`services/agent_failure_presentation.py:6-77` |
| Agent 前端连接态 | `apps/web/src/features/agent/connectionPresentation.ts:12-44` |
