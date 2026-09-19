# MO - 科研仓库调研与方案辅助智能体

MO 是一个本地优先的科研仓库调研工作台。用户创建调研任务后，系统先进入 **PlanMode** 生成结构化计划；用户批准后进入 **ExecuteMode**，执行仓库摄取、代码理解、论文/资料补充、复现评估、多仓库对比，最后生成带证据链的 Markdown 报告。

当前状态：M0–M16 与 Reader-Ready 报告流水线已合入 `master`，本地发布门禁（后端 1083 passed、
前端契约 62 + 单元 472 passed）全绿。代码集成已具备发布条件；对外邀请发布仍需先完成真实模型
黄金任务验收、生产数据备份与部署环境预检，详见 [发布修复与运维手册](docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md)。

## 功能概览

- 任务创建：研究目标、0-5 个 GitHub 仓库、论文/资料 URL、权限开关。
- RepoDiscovery：未提供仓库时，可在 PlanMode 自动发现候选 GitHub 仓库。
- PlanMode：计划、风险、澄清问题、候选仓库确认、步骤开关与 rubric 权重。
- ExecuteMode：LangGraph 节点执行，SSE 推送工作流事件，`waiting_user` 节点等待审批。
- Evidence/Report：证据链、claim 标签、报告生成/重新生成/确认/导出。
- History/Demo：任务列表页（`/tasks`）支持打开、重开与删除；`/history` 仅为兼容旧书签的重定向。
  离线 demo 目前只有后端 `POST /api/demo/seed`（或启动时设置 `DEMO_MODE=true` 自动写入），前端尚无入口。
- Optional Sandbox：默认关闭；启用后仍需任务权限与节点审批。
- Agent 工作台后端（M15）：持久会话、SSE 续传、5 个 versioned skills、18 个 typed
  tools、审批恢复和 Task bridge；所有模型调用继续统一走 ModelGateway。

## 技术栈

| 层 | 技术 |
|---|---|
| 后端 | Python 3.13, FastAPI, Pydantic, SQLModel, LangGraph |
| 存储 | SQLite, LangGraph SQLite checkpoint, Chroma |
| 模型 | 自研 ModelGateway + LiteLLM 兼容模型配置 |
| 前端 | React 19, Vite 8, TypeScript, TanStack Query, Zustand |
| 展示 | Tailwind CSS v4, Radix/shadcn-style components, React Flow, Markdown/Mermaid |

## 快速开始

### 1. 环境要求

| 组件 | 推荐 |
|---|---|
| Python | 3.13 |
| Node.js | 24.x（18+ 通常也可） |
| npm | 11.x（9+ 通常也可） |
| Git | 用于仓库摄取与执行前检查 |

### 2. 配置环境变量

```powershell
cd D:\MyProject\MO
copy .env.example .env
copy apps\web\.env.example apps\web\.env
```

后端读取仓库根目录 `.env`；前端读取 `apps/web/.env`。

最小可启动配置：

```env
DEEPSEEK_API_KEY=
DEEPSEEK_BASE_URL=https://api.deepseek.com
```

常用可选配置：

| 变量 | 用途 |
|---|---|
| `KIMI_API_KEY` / `KIMI_BASE_URL` | vision/video 能力 |
| `QWEN_API_KEY` / `QWEN_BASE_URL` | DashScope embedding |
| `GITHUB_TOKEN` | GitHub Search 提额、私有仓库授权 |
| `REPO_DISCOVERY_MIN_STARS` | 自动发现候选的最低 star 数，默认 `200`；用户手动填写的仓库 URL 不受此限制 |
| `TAVILY_API_KEY` | gpt-researcher 联网检索 |
| `DEMO_MODE=true` | 后端启动时自动写入离线 demo |
| `SANDBOX_ENABLED=true` | 允许沙箱模块工作，仍需任务权限与审批 |
| `MO_RUN_AGENT_LIVE_MODEL_TESTS=1` | 显式启用有界 Agent 真实模型测试（默认关闭） |
| `MO_RUN_LIVE_MODEL_TESTS=1` | 经审批后显式启用读者报告真实模型验收（默认关闭；离线复审不需要） |
| `MO_RUN_LIVE_TASK_FLOW_TESTS=1` | 经审批后显式启用 MO 原生任务创建、GitHub 调研到中文报告的产品级真实全链验收（默认关闭；RAG 仅作稳定验收样例） |
| `REPORT_NARRATIVE_CONCURRENCY` | 读者报告章节叙事的最大并发数，默认 `3` |
| `REPORT_OUTLINE_MAX_ATTEMPTS` | 大纲候选的最大尝试次数（含有界重试），默认 `2` |
| `VITE_API_BASE_URL` | 前端请求的后端地址，默认 `http://localhost:8000` |

完整说明见 [`.env.example`](.env.example)。

### 3. 安装依赖

```powershell
# 后端
python -m venv apps\api\.venv
apps\api\.venv\Scripts\activate
pip install -r requirements.txt

# 前端
cd apps\web
npm install
cd ..\..
```

### 4. 启动服务

后端（仓库根目录）：

```powershell
cd D:\MyProject\MO
apps\api\.venv\Scripts\activate
uvicorn mo_api.main:app --reload --port 8000 --app-dir apps/api
```

前端：

```powershell
cd D:\MyProject\MO\apps\web
npm run dev
```

访问：

- 前端：http://localhost:5173
- 后端健康检查：http://localhost:8000/health
- 后端 API 文档：http://localhost:8000/docs

## 使用流程

```text
创建任务 -> 审阅计划 -> 选择候选仓库 -> 批准计划 -> 执行工作流 -> 查看对比/报告 -> 任务列表管理
```

- `/`：重定向到 `/agent/new`（Agent 对话工作台）。
- `/tasks`：任务列表，支持打开、重开与删除。
- `/tasks/new`：创建任务；仓库 URL 可留空以触发 RepoDiscovery。
- `/tasks/{task_id}/plan`：审阅计划、回答澄清、确认候选仓库、批准计划。
- `/tasks/{task_id}/workflow`：开始执行并查看节点状态；审批暂停点在这里处理。
- `/tasks/{task_id}/comparison`：查看多仓库对比与权重。
- `/tasks/{task_id}/report`：生成/查看/确认/导出报告。
- `/tasks/{task_id}/report?version={version}`：阅读指定版本的学习型文章；旧 schema 1.0 快照继续以兼容视图读取。
- `/tasks/{task_id}/evidence?reportVersion={version}&section={section}`：从文章进入该版本的证据索引。历史模式只读取精确快照，不混用最新证据。
- `/history`：仅为兼容旧书签的重定向，指向 `/tasks`。

### 读者报告与证据

六类版本化 `ResearchArtifact` 是报告的领域真相源；读者文章、Markdown 和旧版报告仅是单向投影，不得把编辑后的正文回写成科研事实。生成流程依次完成研究包、读者大纲、章节证据包、章节叙事、事实落地复审、教学复审、编辑定稿、确定性门禁和版本化持久化。已完成的付费阶段按输入指纹持久化，进程重启或定向再生成时复用，不重复扣费。

五条逻辑模型路由是 `report_outline`、`report_section`、`report_grounding`、`report_pedagogy`、`report_editor`；它们只在 `model_profiles.json` 映射到配置 profile，业务代码不声明供应商、模型名、地址或密钥。默认测试和夹具复审完全离线；真实模型验收是经审批后的显式 opt-in 补充，两者不能互相替代。

指定版本证据索引接口为 `GET /api/tasks/{task_id}/report/versions/{version}/evidence-index`。它与指定版本报告 GET 都严格零写入，只解析该快照引用的 artifact/evidence，返回稳定的读者编号、来源摘要、support/contradiction/gap 关系和后续版本提示。正文不显示原始 evidence UUID；需要细节时再进入证据页。

## 配置原则

- `.env` 和 `apps/web/.env` 不入库；示例值只放 `.env.example`。
- 模型名称、base URL、API key 变量名由 `apps/api/model_profiles.json` 管理；业务代码不得硬编码。
- 付费 API、联网调研、仓库克隆、沙箱命令等高风险动作必须经过权限开关和工作流审批。
- `runtime/` 存放 SQLite、checkpoint、Chroma 索引、沙箱目录等运行时产物，不提交。

## 常用命令

```powershell
# 后端测试
apps\api\.venv\Scripts\python.exe -m pytest -q

# 经明确审批后运行最多 2 次合成 Agent/DeepSeek 应用级 tool-calling 测试
$env:MO_RUN_AGENT_LIVE_MODEL_TESTS='1'
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_agent_live_model.py -m live_model -q

# 前端检查/构建
cd apps\web
npm run build
```

## 项目结构

```text
MO/
├── apps/api/          # FastAPI 后端与 mo_api 包
├── apps/web/          # React/Vite 前端
├── docs/context/      # PRD、技术、前后端与测试上下文
├── docs/operations/   # 发布与运维手册
├── docs/superpowers/  # 里程碑设计与逐文件实施计划
├── external/          # 上游参考仓库（可选，不入库）
├── runtime/           # 运行时数据（不入库）
├── .env.example       # 后端环境变量模板
├── requirements.txt   # 后端依赖入口
└── AGENTS.md          # Codex/Cursor 开发智能体约定
```

## 文档索引

| 文档 | 说明 |
|---|---|
| [docs/context/MO_PRD.md](docs/context/MO_PRD.md) | 产品需求与铁律 |
| [docs/context/MO_Tech.md](docs/context/MO_Tech.md) | 技术栈与架构边界 |
| [docs/context/MO_Backend.md](docs/context/MO_Backend.md) | 后端规范、API、存储、上游集成 |
| [docs/context/MO_Frontend.md](docs/context/MO_Frontend.md) | 前端架构、展示规范、重构约束 |
| [docs/context/MO_Backend_Testing.md](docs/context/MO_Backend_Testing.md) | 后端测试规范 |
| [docs/context/MO_DevPlan.md](docs/context/MO_DevPlan.md) | 里程碑开发计划与完成证据 |
| [docs/context/MO_BUGS.md](docs/context/MO_BUGS.md) | 已知问题与修复记录 |
| [docs/context/MO_Process.md](docs/context/MO_Process.md) | 开发流程约定 |
| [docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md](docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md) | 发布预检、冒烟、故障处置、回滚与签字 |
| [docs/MO_操作指南.md](docs/MO_操作指南.md) | 本地启动与操作指南 |
| [AGENTS.md](AGENTS.md) | 智能体/贡献者开发约定 |

> 说明：`docs/` 下的 Markdown 均已入库；体积较大的二进制验收件（`.pdf` / `.docx` / 素材图片）
> 按 `.gitignore` 保留在本地，需要时另行提供。

## 安全提醒

- 不提交 `.env`、API key、token、绝对路径、堆栈和运行日志。
- 没有证据的结论必须保留 `pending` 或 `inference` 标签。
- 无 run log 不声称复现成功。
