# MO 操作指南

本文档说明如何在本地安装、配置、启动和使用 MO（P1 可演示版本）。

## 1. 项目是什么

MO 是**科研仓库调研与方案辅助智能体**，核心闭环为：

```text
TaskCreate → PlanMode → ExecuteMode → Repo/Paper/Repro/Comparison → Evidence → Report → Review/Export
```

主要能力包括：

- 结构化计划生成与用户批准（PlanMode）
- 多 GitHub 仓库摄取与代码理解
- 论文/资料补充与复现性评估
- 多仓库对比矩阵与 Markdown 报告
- 项目历史、离线 Demo、可选沙箱冒烟测试

## 2. 环境要求

| 组件 | 要求 | 说明 |
|------|------|------|
| Python | **3.13**（推荐） | 虚拟环境路径：`apps/api/.venv` |
| Node.js | 24.x 推荐（18+ 通常可用） | 前端构建与开发 |
| npm | 11.x 推荐（9+ 通常可用） | 安装 `apps/web` 依赖 |
| 操作系统 | Windows / macOS / Linux | 下文命令以 Windows PowerShell 为例 |

可选：

- **DeepSeek API Key**：计划、推理、报告、分类（必需才能跑真实 LLM 流程）
- **Kimi API Key**：需要 vision 能力时
- **TAVILY_API_KEY**：任务开启「联网调研」时
- **GITHUB_TOKEN**：私有仓库或 gitingest 限流时

## 3. 目录与运行时产物

```text
MO/
├── .env                 # 后端配置（本地，勿提交）
├── apps/api/            # 后端源码与 venv
├── apps/web/            # 前端源码
├── docs/                # 文档（含本文件）
├── external/            # 上游参考仓库克隆（可选）
└── runtime/             # 运行时数据（自动创建，勿提交）
    ├── mo.db            # 任务/报告等 SQLite
    ├── mo_checkpoints.db
    ├── mo_execute_checkpoints.db
    ├── indexes/         # Chroma 向量索引
    └── repos/           # 沙箱工作目录（启用沙箱时使用）
```

## 4. 首次安装

在**仓库根目录**执行。

### 4.1 克隆与配置文件

```powershell
cd D:\MyProject\MO

# 后端环境变量（根目录）
copy .env.example .env

# 前端环境变量
copy apps\web\.env.example apps\web\.env
```

编辑 `.env` 填入模型 API Key（见下一节）。  
编辑 `apps\web\.env`，确认：

```env
VITE_API_BASE_URL=http://localhost:8000
```

### 4.2 后端依赖

```powershell
python -m venv apps\api\.venv
apps\api\.venv\Scripts\activate
pip install -r requirements.txt
```

根目录 `requirements.txt` 会引用 `apps/api/requirements.txt`，二者等价。

### 4.3 前端依赖

```powershell
cd apps\web
npm install
cd ..\..
```

### 4.4 创建 runtime 目录（可选）

首次启动后端时会自动创建数据库；也可手动：

```powershell
mkdir runtime
```

## 5. 环境变量说明

后端从**仓库根目录**的 `.env` 读取配置（`pydantic-settings`）。请从根目录启动 `uvicorn`（见第 6 节）。

### 5.1 必配 / 强烈建议

| 变量 | 示例 | 说明 |
|------|------|------|
| `DEEPSEEK_API_KEY` | `sk-...` | DeepSeek 推理/报告（见 `model_profiles.json`） |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | OpenAI 兼容端点 |
| `KIMI_API_KEY` | `sk-...` | 可选；vision 任务需要 |
| `KIMI_BASE_URL` | `https://api.moonshot.cn/v1` | Kimi 端点 |

### 5.2 应用与存储（通常保持默认）

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `APP_ENV` | `dev` | 运行环境标识 |
| `API_BASE_URL` | `http://localhost:8000` | 后端对外 URL |
| `CORS_ALLOW_ORIGINS` | `http://localhost:5173` | 允许的前端来源，逗号分隔 |
| `DATABASE_URL` | `sqlite:///./runtime/mo.db` | 主数据库 |
| `RUNTIME_DIR` | `./runtime` | 运行时根目录 |
| `CHECKPOINT_DB_PATH` | `./runtime/mo_checkpoints.db` | Plan 图 checkpoint |
| `EXECUTE_CHECKPOINT_DB_PATH` | `./runtime/mo_execute_checkpoints.db` | Execute 图 checkpoint |
| `CHROMA_INDEX_DIR` | `./runtime/indexes` | 向量索引 |
| `PAPER_INDEX_DIR` | `./runtime/indexes/paper` | paper-qa 索引 |

### 5.3 模型网关

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `MODEL_PROFILES_PATH` | `./apps/api/model_profiles.json` | 模型能力表（勿在代码里硬编码模型名） |
| `MODEL_CALL_TIMEOUT_SECONDS` | `30` | 单次模型调用超时 |
| `MODEL_CALL_MAX_RETRIES` | `2` | 重试次数 |

### 5.4 权限默认值（创建任务时的保守默认）

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DEFAULT_ALLOW_WEB_SEARCH` | `false` | 联网调研 |
| `DEFAULT_ALLOW_REPO_CLONE` | `true` | 克隆/摄取仓库 |
| `DEFAULT_ALLOW_SMOKE_TEST` | `false` | 冒烟测试 |
| `DEFAULT_ALLOW_DEPENDENCY_INSTALL` | `false` | 安装依赖 |

任务创建页可逐项覆盖；高风险操作仍会触发工作流内 **interrupt 审批**。

### 5.5 Demo 与沙箱（M10）

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DEMO_MODE` | `false` | `true` 时后端启动自动写入离线 demo 任务 |
| `SANDBOX_ENABLED` | `false` | 沙箱总开关 |
| `SANDBOX_COMMAND_WHITELIST` | `pytest,python -m pytest,...` | 允许执行的命令前缀，逗号分隔 |
| `SANDBOX_TIMEOUT_SECONDS` | `120` | 单命令超时（秒） |
| `SANDBOX_WORKDIR_BASE` | `./runtime/repos` | 沙箱工作目录根路径 |

沙箱启用后，还需在创建任务时勾选 **「允许冒烟测试」**，并在工作流中批准对应节点。

### 5.6 上游能力（按需）

| 变量 | 说明 |
|------|------|
| `GITHUB_TOKEN` | 私有仓库或提高 gitingest 配额 |
| `TAVILY_API_KEY` | gpt-researcher 联网检索 |
| `WEB_SEARCH_RETRIEVER` | 如 `tavily` |
| `REPO_INGEST_MAX_BYTES` | 仓库摄取体积上限 |
| `REPO_INGEST_EXCLUDE_PATTERNS` | 摄取排除 glob |

完整模板见仓库根目录 [`.env.example`](../.env.example)。

## 6. 启动项目

### 6.1 启动后端

在**仓库根目录**执行（确保加载根目录 `.env`）：

```powershell
cd D:\MyProject\MO
apps\api\.venv\Scripts\activate
uvicorn mo_api.main:app --reload --port 8000 --app-dir apps/api
```

验证：

- 健康检查：http://localhost:8000/health → `{"status":"ok"}`
- API 文档：http://localhost:8000/docs

### 6.2 启动前端

```powershell
cd D:\MyProject\MO\apps\web
npm run dev
```

浏览器访问：http://localhost:5173

### 6.3 生产构建（可选）

```powershell
# 前端静态资源
cd apps\web
npm run build
# 产物在 apps/web/dist
```

P1 默认前后端分离开发部署；生产环境需自行配置反向代理与 `VITE_API_BASE_URL`。

## 7. 使用方案

### 7.1 方案 A：离线 Demo（推荐首次体验）

**不依赖**真实仓库克隆与模型调用，适合比赛演示或功能浏览。

**方式 1 — 启动时自动种子**

```env
DEMO_MODE=true
```

重启后端后，数据库中会有固定 demo 任务 `demo_mo_task_001`（状态 `DONE`）。

**方式 2 — 手动加载**

1. 打开 http://localhost:5173/history  
2. 点击 **「加载示例任务」**（调用 `POST /api/demo/seed`）  
3. 自动跳转到示例报告页  

可查看：报告、对比矩阵、证据链、历史工作流事件。

### 7.2 方案 B：完整调研流程

1. **创建任务**（首页 `/`）  
   - 填写研究目标  
   - 添加 0–5 个 `https://github.com/owner/repo` 仓库；留空时在 PlanMode 自动发现候选仓库  
   - 按需勾选权限（联网、克隆、冒烟测试等）  
   - 提交后进入计划审阅  

2. **计划审阅**（`/tasks/{id}/plan`）  
   - 查看步骤、风险、澄清问题  
   - **批准计划** 后任务进入 `PLAN_APPROVED`  
   - 未批准不会执行（R-001）  

3. **执行工作流**（`/tasks/{id}/workflow`）  
   - 点击 **「开始执行」**  
   - 节点状态由 SSE 推送；`waiting_user` 时需在工作流页审批  
   - 需要 `DEEPSEEK_API_KEY` 等配置才能跑通 LLM 节点  

4. **对比**（`/tasks/{id}/comparison`）  
   - 多仓库任务可查看/调整权重  

5. **报告**（`/tasks/{id}/report`）  
   - Markdown 预览、claim 标签、导出  

6. **项目历史**（`/history`）  
   - 列表查看所有任务  
   - **打开**：只读查看计划/报告/证据  
   - **重开**：克隆输入为新任务，重新进入 PlanMode  
   - **删除**：删除非执行中任务及本地 task 级存储；`EXECUTING` 任务暂不允许删除  

### 7.3 方案 C：启用沙箱冒烟测试

1. `.env` 设置：

   ```env
   SANDBOX_ENABLED=true
   ```

2. 创建任务时勾选 **「允许冒烟测试」**

3. 批准计划并执行；工作流在 `sandbox_runner` 节点会 **暂停等待审批**

4. 批准后，在 `SANDBOX_WORKDIR_BASE/{task_id}/{repo}/` 下对白名单命令执行 `subprocess`（非 shell）

5. 运行日志写入证据链（`source_type=run_log`）；无 run log 时复现结论仍为静态评估，不声称复现成功

### 7.4 任务状态一览

| 状态 | 含义 |
|------|------|
| `PLANNING` / `WAITING_USER_*` | 计划阶段 |
| `PLAN_APPROVED` | 可开始执行 |
| `EXECUTING` | 执行中 |
| `REPORT_DRAFT` / `REVIEW_REQUIRED` | 报告生成/待审阅 |
| `DONE` | 已完成 |
| `FAILED` | 失败 |

## 8. 常用 API（调试）

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/tasks` | 创建任务 |
| GET | `/api/tasks` | 任务列表 |
| DELETE | `/api/tasks/{id}` | 删除非执行中任务 |
| POST | `/api/tasks/{id}/plan` | 生成计划 |
| GET | `/api/tasks/{id}/repo-candidates` | 获取候选仓库 |
| POST | `/api/tasks/{id}/repo-candidates` | 选择候选仓库 |
| POST | `/api/tasks/{id}/approve-plan` | 批准计划 |
| POST | `/api/tasks/{id}/execute` | 开始执行 |
| GET | `/api/tasks/{id}/events` | SSE 事件流 |
| GET | `/api/tasks/{id}/report` | 获取报告 |
| POST | `/api/tasks/{id}/generate-report` | 显式生成报告 |
| POST | `/api/tasks/{id}/confirm-report` | 确认报告 |
| POST | `/api/demo/seed` | 种子 demo 任务 |
| POST | `/api/tasks/{id}/rerun` | 克隆重开任务 |

交互式文档：http://localhost:8000/docs

## 9. 运行测试

```powershell
cd D:\MyProject\MO\apps\api
.venv\Scripts\activate
python -m pytest -q
```

测试使用隔离 SQLite 与 mock 上游，不会真实联网扣费。

## 10. 常见问题

### 前端无法连接后端

- 确认后端已启动且 `/health` 正常  
- 检查 `apps/web/.env` 中 `VITE_API_BASE_URL=http://localhost:8000`  
- 修改前端 env 后需**重启** `npm run dev`  

### 模型报错 / 409 model_config_error

- 检查 `DEEPSEEK_API_KEY` 是否配置  
- 需要 vision 时配置 `KIMI_API_KEY`  
- 查看 `apps/api/model_profiles.json` 与 env 变量名是否一致  

### 后端读不到 `.env`

- `.env` 应放在**仓库根目录**  
- 从根目录启动：`uvicorn ... --app-dir apps/api`  
- 若必须在 `apps/api` 下启动，可复制一份 `.env` 到该目录  

### 仓库摄取失败

- 确认 URL 为合法 GitHub 公开仓库；也可留空触发 RepoDiscovery  
- 私有仓库需 `GITHUB_TOKEN`  
- 体积过大可调 `REPO_INGEST_MAX_BYTES`  

### Demo 任务看不到

- 设置 `DEMO_MODE=true` 并重启后端，或  
- 在历史页点击「加载示例任务」  

## 11. 进一步阅读

| 文档 | 内容 |
|------|------|
| [context/MO_PRD.md](context/MO_PRD.md) | 产品需求与铁律 |
| [context/MO_Tech.md](context/MO_Tech.md) | 技术架构 |
| [context/MO_DevPlan.md](context/MO_DevPlan.md) | 里程碑与验收 |
| [../README.md](../README.md) | 项目概览与快速开始 |
| [../AGENTS.md](../AGENTS.md) | 开发约定 |

---

*文档版本：与 P1 / M12 前端优化前基线对齐。环境变量以 `.env.example` 为准。*
