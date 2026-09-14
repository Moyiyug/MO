# AGENTS.md - MO 项目开发智能体上下文

> MO 是科研调研工作流与独立 Agent 对话工作台（Python 后端 + React/Vite 前端）。  
> 每次改动前必须读取本文件和 `docs/context/` 中的上下文。当前 M0-M11 后端基线基本跑通；P2 将依次加固 durable workflow、升级科研产物/报告、增加 Agent skills/tools，并重构前端与路由。

## 0. 改动前必读（按顺序）

1. `docs/context/MO_PRD.md` — 产品需求与铁律（F-xxx / P-xxx / R-xxx）
2. `docs/context/MO_Tech.md` — 技术栈、当前实现快照、架构边界
3. `docs/context/MO_Backend.md` — 后端 API、服务、存储、workflow、adapter 规范
4. `docs/context/MO_Frontend.md` — 前端规范、展示效果、后续重构边界
5. `docs/context/MO_DevPlan.md` — 已完成基线与下一阶段计划
6. `docs/context/MO_Backend_Testing.md` — 后端测试需求上下文

实现功能或改架构前，智能体 MUST 先回答：

```text
I have checked MO context.
Relevant PRD constraints: ...
Relevant technical constraints: ...
This change implements PRD IDs: ...
I will not bypass PlanMode or approval gates.
```

## 1. 产品铁律（不可违反）

- **R-001 先计划后执行**：默认进入 PlanMode；用户批准后才进入 ExecuteMode。
- **R-002 不确定就提问**：目标、标准、资源、证据冲突不清楚时等待确认。
- **R-003 无证据不下结论**：claim 用 `fact | inference | recommendation | pending`；非 pending 必须有 `evidence_ids`。
- **R-004 高风险动作必须审批**：依赖安装、shell、模型/数据下载、私有仓库、付费 API、长任务、最终强推荐都要 `requires_approval=true` 并 interrupt。

## 2. 当前架构边界

```text
apps/api/        FastAPI + LangGraph + Pydantic/SQLModel（Python 3.13, venv: apps/api/.venv）
apps/web/        React 19 + Vite 8 + TypeScript + TanStack Query + Zustand
runtime/         SQLite / checkpoints / indexes / repos（运行时产物，不入库）
external/        上游参考仓库（可选，不直接深改）
docs/context/    PRD、技术、前后端、测试上下文
```

- 后端编排用 LangGraph：PlanMode 是图状态，不是聊天文本；副作用前 interrupt；checkpoint 可 resume；节点幂等。
- 模型走 ModelGateway：`apps/api/model_profiles.json` + env；业务代码不硬编码模型名/base_url/key。
- 上游能力一律包成 adapter，产出统一转 MO schema / `EvidenceItem`。
- 前端以后端状态为唯一真相源；服务端数据走 TanStack Query，本地 UI 草稿走 Zustand。
- 固定研究任务与 Agent 对话是两个并行入口：任务继续走 PlanMode/ExecuteMode；Agent 通过 typed tools 调用 Service/API，不得直连 Repository/Adapter/shell 或绕过状态机。
- P2 报告以版本化 ResearchArtifact 为真相源，Markdown 是渲染/导出视图；非 pending 关键 claim 仍必须有 evidence。
- 前端后续重构为 `/agent/*` 与 `/tasks/*` 双工作台、对象路由和 Global/Agent/Task layouts；不要引入第二套状态/请求体系。

## 3. 硬性禁止

- 硬编码模型名、base_url、API key 或 token。
- 绕过 PlanMode、审批门控或 `waiting_user`。
- 写 fact/recommendation 却没有 evidence。
- 静默装依赖、静默下载模型/数据、执行原始用户 shell。
- 对外泄露 key、绝对路径、堆栈、token。
- 前端渲染不可信原始 HTML；Markdown 必须 sanitize。
- 向上游仓库直接提 PR 或访问未授权私有仓库。
- 删除/回滚用户已有未相关改动。

## 4. 常用命令

后端（推荐在仓库根目录执行）：

```powershell
apps\api\.venv\Scripts\activate
uvicorn mo_api.main:app --reload --port 8000 --app-dir apps/api
apps\api\.venv\Scripts\python.exe -m pytest -q
```

前端：

```powershell
cd apps\web
npm run dev
npm run build
```

配置：

- 后端 `.env` 位于仓库根目录，模板是 `.env.example`。
- 前端 env 位于 `apps/web/.env`，模板是 `apps/web/.env.example`。
- 真实密钥永远不入库。

## 5. 当前进度

- ✅ M0-M11 基线已跑通：TaskCreate、PlanMode、RepoDiscovery、ExecuteMode、SSE、ModelGateway、RepoIngest、Evidence、Comparison、Report、History/Demo/Sandbox guard。
- 🚧 M12 前端体验基线已有部分公共组件与文案整理，剩余全量路由/页面重构并入 M16。
- ✅ M13：durable execution/approval、执行中 replan、真实 report workflow node、PRD ID 对齐已完成（后端全量 351 tests）。
- 🔜 M14：ResearchArtifacts、报告 V3、质量门禁与版本化定向再生成。
- 🔜 M15/M16：独立 Agent 对话 + skills/tools；前端与路由双工作台重构。二者可按稳定 API 契约并行开发。

## 6. 提交前自检

- 映射到 PRD ID，并在说明中标注。
- 不绕过 PlanMode；高风险动作有审批。
- Claim 标签和 evidence 约束保留。
- 新 env 同步 `.env.example`、README、上下文文档。
- 后端新增功能有测试；上游/模型用 mock，不真实联网/扣费。
- 前端改动至少跑 `npm run build`；注意 loading/error/empty、移动端不溢出、状态文案清楚。
- 不修改无关文件；如果工作区已有他人改动，只在最终说明中指出。

## 7. 工作方式提示

- 不确定就问，不要猜需求或编造证据。
- 一次聚焦一个小切片。
- 后端改动优先小步可测；前端重构优先保持 API/state 边界稳定。
- 引用上游能力前，先看 `MO_Backend.md` 的 adapter 与隔离策略。
