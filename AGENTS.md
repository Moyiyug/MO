# AGENTS.md — MO 协作开发入口

> 核对日期：2026-10-21，对应 master `023773f` 之后。MO 是帮助研究者学懂代码仓库的科研工作台，Python（FastAPI）后端 + React/Vite 前端，有两条产品路径：
> - **固定研究任务**：创建 → 计划 → 澄清/候选确认/批准 → 执行 → 报告。
> - **笔记本 Agent**：参考 NotebookLM，提供来源、对话、Studio 学习产出、笔记和引导学习。
>
> 下文只描述代码里已有的东西。代码已实现不等于真实模型验收通过；未完成和已知问题见 [`docs/MO_待办清单.md`](docs/MO_待办清单.md)。

## 0. 改动前必读

按顺序阅读：

1. `docs/context/MO_Tech.md`：**当前架构总览**，包括主流程、目录地图、关键表、开关、缓存与幂等规则、常见坑。新会话先读它。
2. `docs/context/MO_PRD.md`：产品需求与 F/P/R 编号。
3. `docs/context/MO_Backend.md`：API 契约、存储、workflow、报告与 adapter 细则。
4. `docs/context/MO_Frontend.md`：路由、M3 视觉规范、笔记本与任务页面结构。
5. `docs/context/MO_Backend_Testing.md`：测试分级、离线隔离、live lane 授权。
6. `docs/MO_待办清单.md`：未完成与未修复事项。

部署和配置读 `README.md`、`.env.example`，文档职责见 `docs/README.md`。`docs/maintenance/`、`docs/prompt/`、`docs/superpowers/` 是历史设计与调查，不能当作当前状态的证据。文档和代码冲突时，以生产调用链和测试为准；不要凭旧文档重写代码，也不要擅自降低 PRD 约束。

动手前先看工作区状态（`git status`）。用户已有的改动、截图和计划文档不得删除或回滚，只改本次任务相关的文件。

## 1. 产品铁律（代码里落实，不能用聊天承诺代替）

- **R-001 先计划后执行**：默认 PlanMode。计划批准后才能执行，批准计划不会自动开始执行，`/execute` 需要显式调用。
- **R-002 不确定就提问**：目标、评价标准、资源或证据冲突不清楚时，进入澄清、replan 或等待用户。
- **R-003 无证据不下结论**：claim 分 `fact | inference | recommendation | pending` 四类，非 pending 的关键 claim 必须带有效 `evidence_ids`。没有 run log 就不能声称复现成功。笔记本回答和 Studio 产出用 `[S#.#]` 引用来源，引用由服务端校验。
- **R-004 高风险动作必须审批**：依赖安装、仓库 shell、下载、私有访问、付费 API、长任务和最终强推荐都要设 `requires_approval`，先进入等待状态。Agent 里 `risk="high"` 的工具（建任务、replan、执行、报告重写或确认、论文补证等）先出审批卡，用户批准后才执行。

开发时同样不得静默安装依赖、启用付费真实测试、访问未授权的私有仓库或执行原始 shell。默认验证用已有依赖和离线 mock/fixture。

## 2. 代码导航（详见 MO_Tech §3）

| 范围 | 入口 |
|---|---|
| 配置/启动 | `apps/api/mo_api/config.py`、`main.py`；根 `.env`（模板 `.env.example`） |
| 模型网关 | `adapters/model_gateway/{profiles,recipes,vendor,gateway,cache_telemetry}.py`、`apps/api/model_profiles.json` |
| 固定任务 | `routers/{tasks,plans,events,…}.py` → `services/{task,plan,execution}_service.py`、`services/plan_generation.py` → `workflows/graph.py`、`execute_graph.py` |
| Agent / 笔记本 | `services/conversation_service.py` → `agents/runtime.py` → `agents/skills/catalog.py` + `agents/tools/domain_tools.py` → `services/agent_research_facade.py`；笔记本在 `routers/notebooks.py`、`services/notebook_*.py` |
| 报告 | `services/slot_report.py`（默认流程）、`reader_report_*`、`report_*`、`report_regeneration_plan.py` |
| 论文 / 机制 | `services/papers/`、`adapters/paper_research/`、`adapters/paper_sources/`、`services/mechanism/` |
| 笔记本论文来源 / 发现来源 | `services/notebook_paper.py`（`MO_PAPER_TREE` 目录树检索）、`services/notebook_discover.py`、`services/citation_faithfulness.py`；前端 `features/notebook/DiscoverSourcesDialog.tsx` |
| API Key 设置 | `routers/settings.py`、`services/api_key_store.py`、`services/api_key_probe.py` |
| 前端 | `apps/web/src/app`（router、routePaths、layouts）、`features/*`、`api/*`、`stores/*`、`styles/m3.css` |

硬边界：

- 生产模型调用只传 recipe ID（`complete_recipe` / `complete_recipe_with_tools`）。四个 `MODEL_ROLE_*` 填 profile ID。业务代码不得选择供应商，也不得硬编码 key、base URL 或模型名。
- Agent 工具只能经 `AgentDomainServiceFacade` 调用 service，不得直接碰 Repository、Adapter 或 shell，也不得绕过 Task 状态机。笔记本类工具的 `notebook_id` 来自可信上下文（等于 conversation id），不由模型传入。
- LangGraph state 和 SQLite 里的 lease、interrupt、checkpoint 是执行真相，进程内 registry 只做缓存。唯一例外是计划生成 registry（`services/plan_generation.py`）：它刻意只存在内存，重启后读作 `idle`。
- `ResearchArtifact` 和 `ReportSnapshot` 追加版本，Markdown 是单向投影。GET 不生成、不修复、不改状态。
- 前端服务端数据用 TanStack Query，Zustand 只存 UI 草稿和选择，不引入第二套请求或状态体系。
- 不渲染不可信 raw HTML，Markdown 一律经 `SafeMarkdown` sanitize。公开错误不泄露 secret、绝对路径、堆栈或供应商原文。
- 联网抓取（笔记本网页来源、GitHub 仓库来源）必须经过 `services/notebook_ingest.py` 的 SSRF 防护，每一跳重定向都要检查，不得绕开。

## 3. 必守约定

- **不入库**：`.env`、key/token、`runtime/`（数据库、checkpoint、索引、仓库快照、`runtime/secrets/`）、`*.db*`、`.testmondata`、日志。CI 的 `hygiene` job 也会检查。
- **测试在本地跑**：提交前按 §4 选择能满足本次验收的后端回归范围，结果写进交接说明。
- **UI 风格**：除 `/welcome` 外，全站统一使用 Google Material 3 + NotebookLM 风格，品牌主色是钴蓝 `#2F4FD0`。只用 `styles/m3.css` 的 `--m3-*` 令牌和 `index.css` 的 `m3-*` Tailwind 工具类，不再新增旧 `--mo-*`/`--ui-*` 令牌、左侧色条、蓝图装饰或深色卡片。规则见 MO_Frontend §2。
- **缓存前缀稳定**：DeepSeek 前缀缓存要求请求开头逐字节相同。改 prompt 前先读 MO_Tech §6，新增的可变内容（视角、偏好、本轮检索片段）追加在末尾，不插到共享前缀里。`REPORT_SHARED_PREFIX` 默认开启，用户明确要求优先保证命中率。
- **计划生成幂等**：任何新入口都通过 `PlanService.generate`（同步）或 `ensure_generation`（后台、幂等）触发，不要直接跑计划图。同一任务同时只能有一次运行，已有计划不会被 ensure 重新生成。
- **DB 会话不跨模型等待**：在 `await` 模型、网络或长任务期间，不要持有池化的 SQLite 会话（笔记本、Studio、引导学习已按此修复，报告等路由仍有风险，见待办清单）。
- **迁移**：改表一律新增 Alembic 迁移（`storage/alembic/versions/`，当前最新为 `0008_guided_learning`），不要往 `db.py` 加 `ALTER TABLE`。
- 配置变更同步 `.env.example`、README 和相应 context；API 变更同步后端 schema、前端 `types/` 和 `api/` 以及测试。

## 4. 本地运行与验证

Python 3.13，虚拟环境在 `apps/api/.venv`。Windows 用 `Scripts/python.exe`，Linux/macOS 用 `bin/python`。以下命令在仓库根目录运行，依赖锁在 `apps/api/constraints.txt`。

```bash
# API（:8000）
apps/api/.venv/bin/python -m uvicorn mo_api.main:app --reload --reload-dir apps/api/mo_api --host 127.0.0.1 --port 8000 --app-dir apps/api
# 前端（:5173，apps/web/.env 里设 VITE_API_BASE_URL）
cd apps/web && npm ci && npm run dev
```

后端按改动和验收要求选择一个足够的回归范围。相同受测代码、测试输入和相关环境已有通过记录，且覆盖本次所需用例时，提交或合并时直接引用记录。需要扩大范围时补跑缺少的用例，包括受影响的慢用例。详细规则见 `MO_Backend_Testing.md` §1。

```bash
# 第 0 级：改动范围明确时跑对应文件或用例（少量用例时串行）
apps/api/.venv/bin/python -m pytest -q -m "not live_model" -p no:cacheprovider apps/api/mo_api/tests/unit/test_xxx.py
# 第 1 级：改动影响分散且已有 testmon 数据时，选受影响用例（仓库根运行、不带路径）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 2 级：改了共享基础设施、预计影响超过 300 例或任务要求时，直接选快速层
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4
# 全量（含 slow）：合并到 master 前或负责人要求时，需要有全量通过记录
apps/api/.venv/bin/python -m pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto
```

前端在 `apps/web` 目录下运行（Windows PowerShell 用 `npm.cmd`）：

```bash
npm run test:contracts   # node --test tests/*.test.mjs
npm run test:unit        # vitest run
npm run lint
npm run build            # tsc -b && vite build
```

**已知存量失败**（2026-10-22 在 master `6ffa94f` 和本分支上对照过，不是关注视角引入的。交接时只允许下面这些，多出来的才算回归）：

- `apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions`：Windows 上文件模式是 `438`，断言要 `0o600`。master 与本分支都失败。
- `apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only`：Windows 的 `os` 没有 `setpriority`。master 与本分支都失败。
- `apps/api/mo_api/tests/unit/test_research_worker.py::test_isolated_switch_calls_the_client_and_skips_the_env_swap`：部分环境会失败。这次 Windows 对照里它通过，只留下 langchain-community 弃用警告。
- `apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py` 无法导入：本地没装 gpt-researcher，缺 `langchain_classic`。全量运行时加 `--ignore` 或按需安装。
- `npm run lint` 退出码 1，5 个 error、2 个 warning。master 与本分支规则相同：`AgentComposer.tsx` 卡片高度 effect 里的 `setMultiline(false)`（master 第 286 行，本分支第 294 行）、`router.tsx` 的 react-refresh 只导出组件、`SettingsView.tsx` 的两处同样报错、`useElapsed.ts:45` 的 effect setState，以及 `TaskListView.tsx` 的 2 个 warning。

`live_model` 用例与 `MO_RUN_*` 开关默认关闭，真实付费调用需要负责人授权。Agent 工具调用评测见 `apps/api/mo_api/tests/evals/README.md`，它不被 pytest 收集，只在数据库副本上跑。

## 5. 完成说明与交接

- 列出改动及对应的 PRD ID，不改无关文件，不回滚用户的改动。
- 写明实际执行的命令，以及通过、失败、跳过的范围（存量失败单列）。复用验证时给出与本次受测内容和环境一致的原始记录。
- 当前架构或行为的变化写进对应 context；历史设计、prompt 保持原样。
- 不向上游仓库提 PR；不 force push；合并到 master 前先征得负责人同意。
