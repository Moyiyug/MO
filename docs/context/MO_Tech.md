# MO 技术栈参考 v0.3 - Cursor/Codex 开发上下文版

本文件是 MO 项目的技术栈上下文。开发智能体在生成代码前必须读取本文件，并遵守其中的架构边界。

## 0. 技术目标

- 单人开发优先。
- Python 后端 + React/Vite 前端。
- P2 继续复用上游开源项目，不从零造科研智能体全部能力。
- 自研重点: 固定研究 workflow、独立 Agent 对话与 skill/tool 编排、ModelGateway、证据链、结构化科研产物、报告质量门禁和双工作台前端。

## 1. 技术栈总表

| 层 | 选择 | 用途 |
|---|---|---|
| Frontend | React + TypeScript + Vite | MO 工作台 |
| UI | Radix/shadcn-style components + Tailwind CSS v4 | 工作台 UI |
| Workflow UI | @xyflow/react | agent 节点图和状态展示 |
| Server state | TanStack Query | API 请求和缓存 |
| Local state | Zustand | 选中节点、侧栏、草稿状态 |
| Report | Markdown + Mermaid + sanitized renderer | 报告和图表 |
| Backend | FastAPI | HTTP API、SSE、文件上传 |
| Agent orchestration | LangGraph | PlanMode、interrupt、workflow state |
| Schema | Pydantic | API schema、LLM structured output |
| Model Gateway | custom first, LiteLLM optional | DeepSeek/Kimi/其他模型统一路由 |
| DB MVP | SQLite + SQLModel | task/plan/evidence/report metadata |
| Vector MVP | Chroma | repo/paper chunks retrieval |
| Sandbox | Docker/subprocess wrapper | approved smoke test only |
| Upstream repo digest | Gitingest | Git repo to LLM-friendly digest |
| Repo wiki reference | DeepWiki-Open | code wiki/diagram inspiration |
| Web research | GPT Researcher | web/local research with citations（按权限启用） |
| Paper RAG | PaperQA2 | scientific literature QA/RAG |
| Report pipeline reference | STORM | outline/research/write inspiration |

## 2. Required project structure

```text
mo/
  apps/
    api/
      mo_api/
        main.py
        config.py
        models/
        routers/
        workflows/
        agents/
          skills/          # Agent 对话流程定义，不直接访问 storage/adapter
          tools/           # typed tool contracts，调用 service 层
        adapters/
          model_gateway/
          repo_ingest/
          paper_research/
          sandbox/
        services/
        storage/
        tests/
    web/
      src/
        pages/
        components/
        features/
          agent/
          research-artifacts/
          task-create/
          plan-review/
          workflow/
          evidence/
          report/
        api/
        stores/
        types/
  docs/
    context/
      MO_PRD.md
      MO_Tech.md
      MO_Backend.md
      MO_Frontend.md
      MO_Backend_Testing.md
  external/
    gitingest/
    deepwiki-open/
    gpt-researcher/
    paper-qa/
  runtime/
    repos/
    reports/
    indexes/
```

## 2.1 当前实现快照

- 后端已具备：任务创建/列表/详情/重开/删除、PlanMode、RepoDiscovery、ExecuteMode、SSE、ModelGateway、RepoIngest、EvidenceStore、Comparison、Reproducibility、Report、DemoMode、Sandbox guard。
- 前端已具备：TaskCreate、History、PlanReview、Workflow、Comparison、Report 六个主要页面。
- 当前优化重点：前端信息架构、展示密度、组件拆分、Evidence/Claim/Report 交互体验。
- 当前文档真相源：`.env.example`、`README.md`、`docs/context/MO_Backend.md`、`docs/context/MO_Frontend.md`、`docs/context/MO_Backend_Testing.md`。

## 2.2 P2 目标架构（尚未实现）

P2 保留两个并行入口，共享同一领域服务、存储、模型网关、adapter 与证据规则：

```text
Agent Conversation UI                         Fixed Research Task UI
          |                                             |
Conversation API + SSE                         Task/Plan/Workflow API + SSE
          |                                             |
Skill Runtime -> Typed Tool Registry           LangGraph Plan/Execute Runtime
          |                    \               /        |
          +--------------------- Domain Services --------+
                                   |
                  Research Artifacts / Evidence / Reports
                                   |
                 Repositories / ModelGateway / Adapters
```

边界：

- Agent skill 是可读、可版本化的对话流程；tool 是窄而类型化的能力接口。
- Agent tool 只调用 Service/API，不直接调用 Repository、Adapter、原始 shell 或任意 URL。
- 固定研究任务继续使用 LangGraph 的 plan/execute/checkpoint/interrupt；Agent 不把聊天历史当作任务图状态。
- 两条路径共享 `Task`, `Plan`, `EvidenceItem`, `ResearchArtifact`, `ReportSnapshot` 等领域对象。
- TanStack Query 保存服务端真相；Zustand 只保存对话输入草稿、面板选择等本地 UI 状态。

推荐的 Agent 初始能力面：

```text
skills: task-workflow | evidence-qa | literature-scout | research-design | report-critic
tools:  task_manage | plan_manage | execution_manage | research_read | report_manage
```

所有 tool 结果统一返回 `ok/data/task_id/evidence_ids/requires_approval/next_action/error`，其中错误必须包含可操作的 `resolution` 与 `retryable`，详见 PRD F-017。

## 2.3 当前架构审计与修复优先级

以下是当前实现事实与剩余目标，实施顺序见 `MO_DevPlan.md` M13-M16：

1. **重规划契约已对齐（M13）**：`EXECUTING` 可在 durable 节点边界暂停，持久化 replan interrupt，生成/批准新计划后从 checkpoint 恢复；已完成节点不重复执行。
2. **执行控制已持久化（M13）**：`execution_leases` 原子 CAS 保证 owner/expiry 约束，未过期 lease 不被 startup 抢占，heartbeat 丢失会取消旧 runner；`pending_interrupts` 的步骤决策使用条件更新保证 approve/reject 唯一赢家。reconciliation 修复 waiting event、审批 saga 中间态并恢复可执行任务；进程内 registry 仅为缓存。
3. **报告节点已成为真实完成边界（M13）**：`report_writer` 在图内生成并持久化报告，报告存在是进入 `REPORT_DRAFT` 的门禁；GET 只读，未跟踪 background report 已移除。
4. **报告服务职责过大**：报告组装、模型润色、验证、渲染、缓存和状态推进应拆分为 artifact builders、validators、renderers、quality gate 和 persistence services。
5. **报告存在双契约**：固定 13 段与深度报告结构同时存在。P2 以 ResearchArtifact 为真相源；旧 section key 只作为迁移兼容视图。
6. **需求 ID 已对齐（M13）**：代码、测试和注释只使用 PRD F-001~F-020 的规范编号；新增改动不得恢复 `F1/F2/...` 或复用无关 F-ID。
7. **前端路由与页面耦合**：URL 散落、ReportPage 依 pathname 多路复用、AppLayout 依字符串判断、多个页面体积过大。目标路由与拆分方案以 `MO_Frontend.md` v0.4 为准。

## 2.4 Research Artifact 与报告流水线

领域真相从“一个 Markdown 报告”迁移为版本化结构化产物：

```text
ResearchContext
  -> ResearchBrief / ResearchLandscape / EvidenceMap
  -> MethodAssessment / ExperimentPlan / DecisionMemo
  -> deterministic schema + claim/evidence validation
  -> narrative renderer
  -> multidimensional quality gate
  -> versioned ReportSnapshot
```

规则：

- Repository、paper、web 和 run log 都是证据来源，不预设 repository 是报告中心。
- 非 pending 关键结论必须关联 evidence；矛盾和缺口作为一等对象保留。
- 报告模板可以改变表达重点，不能改变 workflow 审批、安全和证据规则。
- 定向再生成写新 artifact/report version，保留上一版本、反馈与 evaluator 结果。
- 总分不能掩盖关键证据缺失；确定性 gate 先于模型评分。

## 3. Backend rules

### 3.1 FastAPI

MUST:

- Use Pydantic request/response models.
- Expose typed endpoints.
- Return correct HTTP status codes.
- Use SSE for task events in MVP.
- Validate repo URLs and file uploads.
- Never expose API keys, local paths, stack traces, or secrets.

SHOULD expose:

```text
POST /api/tasks
GET  /api/tasks
GET  /api/tasks/{task_id}
POST /api/tasks/{task_id}/rerun
DELETE /api/tasks/{task_id}
POST /api/tasks/{task_id}/plan
GET  /api/tasks/{task_id}/plan
POST /api/tasks/{task_id}/clarifications
POST /api/tasks/{task_id}/approve-plan
POST /api/tasks/{task_id}/execute
POST /api/tasks/{task_id}/steps/{step_id}/approve
POST /api/tasks/{task_id}/replan
GET  /api/tasks/{task_id}/repo-candidates
POST /api/tasks/{task_id}/repo-candidates
GET  /api/tasks/{task_id}/events
GET  /api/tasks/{task_id}/repos
GET  /api/tasks/{task_id}/evidence
GET  /api/tasks/{task_id}/comparison
POST /api/tasks/{task_id}/comparison
GET  /api/tasks/{task_id}/reproducibility
GET  /api/tasks/{task_id}/report
POST /api/tasks/{task_id}/generate-report
POST /api/tasks/{task_id}/regenerate-report
POST /api/tasks/{task_id}/confirm-report
POST /api/tasks/{task_id}/export
POST /api/demo/seed
GET  /api/models/capabilities
POST /api/models/test
```

### 3.2 LangGraph

MUST:

- Implement PlanMode as graph state, not as plain chat text.
- Use interrupt before high-risk actions.
- Persist workflow state/checkpoint.
- Emit node status events.
- Make node functions idempotent where possible.

Logical nodes:

```text
task_intake
plan_builder
user_clarification
repo_ingest
code_understanding
paper_research
reproducibility_analysis
comparison_builder
critic_review
report_writer
```

### 3.3 ModelGateway

MUST:

- Use config-driven provider/model/base_url/api_key.
- Bind four roles via env (`MODEL_ROLE_THINKING` / `FAST` / `VISION` / `EMBEDDING`); values are profile ids, not upstream model names. No frontend or config API.
- Route production calls by recipe id → role slot, not a capability priority queue over JSON `default_routes`.
- Translate vendor fields in the gateway (DeepSeek `extra_body.thinking` + `reasoning_effort`; Kimi k2.6 temperature 1.0); business code never writes them.
- Support DeepSeek V4.1 Flash as the default thinking/fast slot; keep the Pro card (`deepseek-reasoning`) for an env switch.
- Support Kimi K2.6 for image/video/vision tasks (vision slot; not merged into Flash this round).
- Never hardcode secrets.
- Return structured errors.
- Echo current `roles` on `GET /api/models/capabilities` (read-only).

Capability schema:

```ts
type ModelCapability = {
  text: boolean;
  reasoning: boolean;
  vision: boolean;
  video: boolean;
  tool_calling: boolean;
  json_mode: boolean;
  long_context: boolean;
};
```

### 3.4 EvidenceStore

MUST store:

```ts
interface EvidenceItem {
  id: string;
  task_id: string;
  source_type: "repo_file" | "paper" | "web" | "run_log" | "user_confirmation";
  source_uri: string;
  locator?: string;
  quote_or_summary: string;
  strength: "strong" | "medium" | "weak" | "missing";
  used_by: string[];
}
```

### 3.5 Sandbox

MUST:

- Be disabled by default.
- Require explicit user approval.
- Use command whitelist.
- Enforce timeout.
- Restrict working directory.
- Store logs as EvidenceItem.

MUST NOT:

- Execute raw user shell input.
- Install dependencies silently.
- Download model/data silently.
- Claim reproduction success without run logs.

## 4. Frontend rules

### 4.1 Pages

Current P1 baseline:

```text
TaskCreatePage
HistoryPage
PlanReviewPage
WorkflowPage
ComparisonPage
ReportPage
```

P2 target adds/restructures:

```text
AgentConversationPage
TaskListPage / TaskCreatePage
ResearchArtifactsPage
EvidencePage
ReportPage (artifact-first)
SettingsPage
```

Canonical paths and layouts are defined only in `MO_Frontend.md`; this file does not maintain a second route table.

### 4.2 Workflow UI

Use `@xyflow/react` (React Flow).

Node statuses:

```text
pending
running
waiting_user
completed
failed
skipped
```

MUST:

- Render waiting_user nodes distinctly.
- Open node detail drawer on click.
- Show node input/output/evidence/error.
- Use backend event state as source of truth.

### 4.3 Plan Review UI

MUST allow editing:

- Task goal.
- Repo URL list.
- Plan steps enable/disable.
- Approval flags.
- Scoring rubric weights.
- Permission switches.

### 4.4 Markdown report

MUST:

- Render Markdown safely.
- Render Mermaid safely or show diagram errors.
- Link claims to evidence_ids.
- Export Markdown.

MUST NOT:

- Render untrusted raw HTML.
- Hide pending/weak evidence labels.

P2 additionally requires Markdown to be a sanitized renderer/exporter over `ResearchArtifact` and `ReportSnapshot`; editing or regenerating Markdown must create a versioned domain change rather than silently overwriting the truth source.

## 5. Upstream repositories

### 5.1 Clone commands

```bash
mkdir -p external

git clone https://github.com/coderamp-labs/gitingest external/gitingest
git clone https://github.com/AsyncFuncAI/deepwiki-open external/deepwiki-open
git clone https://github.com/assafelovic/gpt-researcher external/gpt-researcher
git clone https://github.com/Future-House/paper-qa external/paper-qa
git clone https://github.com/stanford-oval/storm external/storm
```

### 5.2 Integration policy

MUST:

- Treat upstream repos as replaceable adapters.
- Pin versions/commits when used.
- Keep MO data schema independent.
- Convert upstream citations into EvidenceItem.
- Check upstream LICENSE before copying code.

SHOULD:

- Call upstream via CLI/library/subprocess first.
- Avoid deep modification of upstream internals.
- Wrap all upstream failures in MO error objects.

### 5.3 Repo roles

- Gitingest: repo -> LLM-friendly digest.
- DeepWiki-Open: reference for code wiki, docs, diagrams, repo visualization.
- GPT Researcher: web/local research and cited reports.
- PaperQA2: scientific literature RAG and PDF QA.
- STORM: report pipeline inspiration; not mandatory direct dependency.

### 5.4 P2 调研参考与采用边界

| 项目/资料 | 可借鉴点 | MO 采用边界 |
|---|---|---|
| [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) / [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) | thread/checkpoint、HITL、fault tolerance | 继续作为固定任务的 durable runtime；Agent 会话单独建模 |
| [Open Deep Research](https://github.com/langchain-ai/open_deep_research) | messages 输入、研究/压缩/总结分阶段、评估 | 借鉴阶段分工与 evaluation，不复制其自由编排替代固定流程 |
| [STORM / Co-STORM](https://github.com/stanford-oval/storm) | 协作式研究对话、用户 steering、知识结构可视化 | 借鉴 Agent 探索体验；输出仍需 MO 证据门禁与人工确认 |
| [PaperQA2](https://github.com/Future-House/paper-qa) | 科学文献检索、问答与引文关联 | 只作为 literature tool/adapter，不作为总编排器 |
| [AI-Scientist-v2](https://github.com/SakanaAI/AI-Scientist-v2) | 假设、实验分析、研究循环 | 仅作为未来实验设计参考；不引入无人审批的自动实验/投稿 |
| [DeepResearchBench](https://arxiv.org/abs/2506.11763) | 深度研究报告质量与引用准确性评估 | 借鉴评估维度并建立 MO 自有回归集 |

## 6. Vibecoding review checklist

Before accepting AI-generated code, verify:

### FastAPI

- response_model exists.
- request validation exists.
- no blocking long task in request handler.
- SSE emits status transitions.
- errors do not leak secrets.

### LangGraph

- interrupt before side effect.
- checkpoint/resume works.
- state is serializable.
- repeated resume does not duplicate side effects.

### ModelGateway

- role bindings in env only; vendor cards in `model_profiles.json`.
- API keys from env only.
- production callers use `complete_recipe(recipe_id)`; no `select(need_*)`.
- vision tasks route to the vision role.
- JSON output validates with Pydantic.
- timeout/retry/fallback implemented; long recipes may override timeout to 120s.

### Repo ingest

- excludes .git, .env, node_modules, venv, binaries, large files.
- enforces repo size limits.
- preserves file path for evidence.
- never logs PAT/token.

### Report

- fact/inference/recommendation/pending labels preserved.
- each key claim has evidence_ids or pending label.
- no claim of reproduction success without logs.

### Frontend

- backend task state is source of truth.
- waiting_user blocks execution.
- loading/error/empty states exist.
- Markdown rendering is sanitized.
- API base URL is configurable.

### Sandbox

- approval required.
- command whitelist exists.
- timeout exists.
- logs stored as evidence.

## 7. P1 MVP historical implementation order

This order records the delivered baseline. New work follows `MO_DevPlan.md` M13-M16 and MUST NOT restart this sequence.

1. FastAPI skeleton + Pydantic schemas.
2. React/Vite skeleton + routing.
3. PlanMode mock API.
4. PlanReviewPage.
5. WorkflowPage with `@xyflow/react`.
6. SSE events.
7. ModelGateway.
8. Gitingest adapter or lightweight repo digest.
9. EvidenceStore.
10. Markdown report generator.
11. Multi-repo comparison.
12. PaperQA2/GPT Researcher adapter.
13. Optional sandbox smoke test.

## 8. Context usage rule for coding agents

When coding, the agent MUST read:

1. `docs/context/MO_PRD.md`
2. `docs/context/MO_Tech.md`
3. `docs/context/MO_Backend.md`
4. `docs/context/MO_Frontend.md`
5. `docs/context/MO_Backend_Testing.md`

Then the agent MUST answer:

```text
I have checked MO context. The relevant PRD constraints are: ...
The relevant technical constraints are: ...
I will not bypass PlanMode or approval gates.
```

before implementing a feature.
