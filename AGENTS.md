# AGENTS.md — MO 协作开发入口

> 核对日期：2026-09-21。MO 是科研调研工作流与独立 Agent 对话工作台（Python 后端 + React/Vite 前端）。M0–M16 基线、读者报告、仓库发现与角色/配方网关均已有代码；不得再把 M14/M15/M16 当作空白模块重建。实现不等于真实模型验收通过。

## 0. 改动前必读

按顺序阅读：

1. `docs/context/MO_PRD.md` — 产品需求及 F/P/R 编号。
2. `docs/context/MO_Tech.md` — 当前架构、代码入口、配置限制。
3. `docs/context/MO_Backend.md` — API、存储、workflow、adapter。
4. `docs/context/MO_Frontend.md` — 双工作台路由、状态与展示。
5. `docs/context/MO_DevPlan.md` — 当前待办与历史里程碑。
6. `docs/context/MO_Backend_Testing.md` — 离线回归、live lane、测试边界。

部署读 `README.md` / `.env.example`；全体文档的职责与历史资料边界见 `docs/README.md`。历史计划、prompt、旧验收数不是当前状态的证据。出现冲突先核对生产调用链和测试；不要仅凭旧文档重写代码，也不要擅自降低 PRD 约束。

实现功能或改架构前，先给出切片范围、验证方式，并回答：

```text
I have checked MO context.
Relevant PRD constraints: ...
Relevant technical constraints: ...
This change implements PRD IDs: ...
I will not bypass PlanMode or approval gates.
```

先检查工作区状态。用户已有 `.gitignore`、运行时文件、截图、计划文档等修改不得删除或回滚；本次任务仅触碰相关文件。

## 1. 产品铁律

以下约束指 **MO 产品的任务/Agent 执行行为**，必须在代码中落实，不能用聊天承诺代替图状态和审批：

- **R-001 先计划后执行**：默认 PlanMode；计划获批后才可 ExecuteMode，批准计划不自动开始执行。
- **R-002 不确定就提问**：目标、评价标准、资源限制或证据冲突不清楚时进入澄清/replan/等待用户。
- **R-003 无证据不下结论**：claim 为 `fact | inference | recommendation | pending`；非 pending 关键 claim 有有效 `evidence_ids`；无 run log 不声称复现成功。
- **R-004 高风险动作必须审批**：依赖安装、仓库 shell、模型/数据下载、私有访问、付费 API、长任务、最终强推荐设 `requires_approval=true` 并 interrupt。

开发活动也不得静默安装依赖、启用真实付费测试、访问未授权私有仓库或执行原始用户 shell。默认验证使用已有依赖与离线 mock/fixture。

## 2. 当前代码导航与边界

| 范围 | 入口/约束 |
|---|---|
| 后端配置/启动 | `apps/api/mo_api/config.py`、`main.py`；根 `.env` |
| 模型网关 | `adapters/model_gateway/{profiles,recipes,vendor,gateway}.py`；`apps/api/model_profiles.json` |
| 仓库发现 | `workflows/nodes/repo_discovery*.py`、`adapters/repo_discovery/` |
| 固定任务 | `routers/` → `services/` → `storage/`；`workflows/graph.py` / `execute_graph.py` |
| Agent | `ConversationService` → `AgentTurnRuntime` → skill catalog / typed tools → domain service facade |
| 报告 | `services/report_v3_*`、`reader_report_*`、artifact builders/validation/quality gate |
| 前端 | `apps/web/src/app`（router/routePaths/layouts）、`features`、`api`、`stores` |
| 数据 | `runtime/`；SQLite、checkpoint、索引、仓库。各路径独立配置 |

硬边界：

- 模型生产调用用 recipe ID；四个 `MODEL_ROLE_*` 是 profile ID 绑定入口，JSON `default_routes` 不再决定路由。禁止业务代码选供应商或硬编码 key/base URL/model name。
- Discovery 只读元数据，不克隆；点名提取、Brief/召回解析、补漏搜索、结构过滤、keep/drop 后仍须候选确认。seed、内置候选、失败降级的例外以现代码和后端上下文为准。
- LangGraph state、SQLite lease/interrupt/checkpoint 是任务执行真相；进程内 registry 仅为缓存。副作用前审批，节点恢复需幂等。
- Agent tool 通过 Service/API，不得直接调用 Repository/Adapter/shell 或绕过 Task 状态机。
- `ResearchArtifact` 与 `ReportSnapshot` 追加版本；Markdown/legacy report 是单向投影。GET 不生成报告、不修改状态。
- 前端已经采用 `/agent/*`、`/tasks/*`、集中 `routePaths` 和 Global/Agent/Task layouts；TanStack Query 管服务端资源，Zustand 只存 UI 草稿/选择。不得引入第二套请求或状态体系。
- 不渲染不可信 raw HTML；Markdown sanitize，公开错误不泄露 secret、绝对路径、堆栈或供应商原文。

## 3. 配置与现实限制

- 所有密钥只填本地 `.env`；前端 `VITE_*` 会进入浏览器包，不能放密钥。
- `DEFAULT_ALLOW_*`、`WEB_SEARCH_RETRIEVER` 目前只是 Settings 字段，未接入业务消费。不能靠这些变量宣称权限/检索器已改变。
- `DEMO_MODE` 不是全局禁联网开关；`MODEL_ROLE_EMBEDDING` 也不控制仓库 Chroma 的默认 embedding。
- `API_BASE_URL` 不设监听地址，`APP_ENV` 不启用认证；当前为本地/受控单用户工具。
- Python requirements 多数未锁版本；`external/` 非必需部署依赖。
- runtime 不应入库，但已有少量历史文件仍被跟踪。不要在功能切片中顺手清理，先报告具体范围。

## 4. 开发和验证命令

仓库根启动 API（不需激活 venv）：

```powershell
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --host 127.0.0.1 --port 8000 --app-dir apps/api
```

后端测试**本地尽量少跑**（2026-10-10 负责人决定）：本地只跑快且必要的，范围按需逐级扩大；快速层与全量由 CI 负责。仓库根执行，不需激活 venv；Linux/macOS 把 `Scripts/python.exe` 换成 `bin/python`。

```powershell
# 第 0 级（每一步）：只跑任务点名的测试文件/用例；少于约 50 个用例时串行（不加 -n），避免拉起进程和反复建库
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_xxx.py
# 第 1 级（每次提交前）：testmon 选出受影响用例；从仓库根运行、不带路径；最多 -n 2（或串行）
apps/api/.venv/Scripts/python.exe -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 2 级（只在触发条件满足时，每个任务最多一次）：快速层，限制 worker
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
# 全量（含 slow）：本地不跑，除非负责人明确要求；由 CI backend-full 负责
```

第 2 级触发条件（满足任一）：改了共享基础设施（`tests/conftest.py`、`pytest.ini`、`models/` 中的持久化模型或 `storage/tables.py`、数据库/迁移、`adapters/model_gateway/`、`services/execution_service.py`、`services/state_machine.py`、`config.py` 设置）；第 1 级 testmon 选中超过 300 个用例；任务验收清单明确要求。`-n` 最多 4。

推送后由 CI（`backend-fast`、`backend-full`、`frontend`）把关：每个任务完成即推送；CI 失败就在同一分支追加修复提交（不改历史）。注意 `ci.yml` 只在 push 到 master 和 pull_request 时运行，功能分支需要一个指向 master 的（草稿）PR，CI 才会对每次推送运行。

本地慢、磁盘写入多的主要原因：`tests/conftest.py:46-56` 的 `engine` fixture 是函数级的，**每个用例都在 `tmp_path` 新建 SQLite 文件并 `SQLModel.metadata.create_all` 建全部表**；xdist 每个 worker 还各自重复一遍。优化方案（会话级模板库 + 每用例复制文件）见 [P1-25 提议](docs/maintenance/refactor-tasks/P1-25-test-db-template-proposal.md)，尚未实施。

`unit`/`integration` 按目录、`slow` 按 `apps/api/mo_api/tests/slow_tests.txt` 由 conftest 自动标记，不要在测试文件里手写这些标记。新增用例单个 call 超过 1 秒时把节点 id 加进该清单。`live_model` 永远不在上述命令里，需单独授权。

前端在 `apps/web`。PowerShell 用 `npm.cmd`，避免执行被策略拦住的 `npm.ps1`：

```powershell
npm.cmd run dev
npm.cmd run test:contracts
npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism
npm.cmd run lint
npm.cmd run build
```

聚焦验证按改动选择；后端新增行为覆盖成功、失败与相关审批/幂等路径。前端改动至少 build，交互修改补相关行为测试。文档/注释改动做链接、命令、变量和代码一致性检查，不为改文案新增同构测试。完整门禁与 live lane 见测试上下文。

## 5. 当前维护重点

1. 仓库发现/网关最近已改造：后续沿用角色槽、配方、DiscoveryBrief；不要按旧关键词搜索或 capability 路由文档倒退实现。
2. 对已有声明但未接线的配置、大仓库摄取质量、embedding 边界分别开小切片；详见 `MO_DevPlan.md` 当前待办。
3. 测试审计 §3/§4 已落地（对照 `docs/maintenance/2026-09-21-test-suite-audit.md` §8）；审批/重启/证据门禁分层覆盖保留。缩短耗时需另开性能审计。
4. 真实模型与端到端发布验收仍独立记录；不得将离线回归扩大为整链已验收。

## 6. 完成说明与协作交接

- 列出改动及映射的 PRD ID，不修改无关文件，不回滚用户改动。
- 说明实际执行的命令、通过/失败/跳过范围及剩余限制，不复制旧测试数充当本次证据。
- 配置变更同步 `.env.example`、README、相关上下文；契约变更同步后端 schema、前端 types/API 和测试。
- 当前架构/行为写入相应 context；完成记录带日期写入 `MO_Process.md`；历史设计和 prompt 保持历史身份。
- 禁止向上游仓库直接提 PR，或提交 key/token、真实 `.env`、业务数据库、索引和运行日志。
