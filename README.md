# MO — 科研调研与 Agent 工作台

MO 是本地优先的科研调研工具，提供两个入口：

- **研究任务**：研究目标 → 仓库候选 → 计划审阅/批准 → 受控执行 → 证据、研究产物、版本化报告 → 人工确认/导出。
- **Agent 对话**：持久会话、技能选择、类型化工具、审批卡片和任务链接，复用研究任务的服务与状态机。

截至 2026-09-21，代码包含 M0–M16 基线、读者报告流水线，以及最近的仓库发现和模型网关改造。代码存在、离线测试通过与真实外部服务验收是不同状态；历史通过数不代表当前版本。现有发布记录仍要求真实模型黄金任务、数据备份和部署预检，见[运维手册](docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md)。

## 1. 环境与首次安装

| 组件 | 项目使用方式 |
|---|---|
| Python | 推荐 3.13，独立虚拟环境 `apps/api/.venv` |
| Node.js / npm | 推荐 Node 24.x / npm 11.x；锁文件中的 Vite 8 要求 Node `^20.19.0 或 >=22.12.0`，不支持 Node 18 |
| Git | 仓库摄取和执行前检查需要可执行的 Git |
| 数据 | 本地 SQLite、LangGraph checkpoint、Chroma / PaperQA 索引 |

以下 PowerShell 命令从**你的仓库根目录**执行。已有 `.env` 不要覆盖；升级时对照示例补充配置。

```powershell
python --version
node --version
git --version
Copy-Item .env.example .env
Copy-Item apps/web/.env.example apps/web/.env

python -m venv apps/api/.venv
apps/api/.venv/Scripts/python.exe -m pip install -r requirements.txt
Set-Location apps/web
npm ci
Set-Location ../..
```

Linux/macOS 对应使用 `python3 -m venv apps/api/.venv`、`apps/api/.venv/bin/python` 和 `cp`。这些命令会安装依赖；本文档列出部署步骤，不代表项目运行时可以静默安装依赖。

根 `requirements.txt` 转引 `apps/api/requirements.txt`，后者目前包含测试及 paper-qa/gpt-researcher 依赖，并非最小生产依赖集；多数 Python 依赖未锁版本，不能承诺全新环境完全复现历史环境。任务事件流使用 FastAPI 依赖的 `scope="function"`，因此 FastAPI 需要 `>=0.121.0`；当前环境已满足，不必为这项修复升级。前端提交了 `package-lock.json`，协作安装使用 `npm ci`。`external/` 是可选参考源码，不需要克隆上游仓库才能启动 MO。

## 2. 配置：先区分启动、演示与真实调研

后端入口 `mo_api.main` 加载根 `.env`，进程环境变量优先；前端由 Vite 读取 `apps/web/.env`。后端配置有进程缓存，修改后重启 API；前端变量在启动/构建时注入，修改后重启开发服务或重新构建。

| 场景 | 配置与限制 |
|---|---|
| 启动 API / 查看界面和历史 | 可先不填模型密钥；`/health` 成功仅说明 API 存活 |
| 查看离线样例 | 设置 `DEMO_MODE=true` 后启动，打开 `/tasks`；或显式调用 `POST /api/demo/seed`。样例使用确定性兼容叙事，不代表真实报告质量 |
| 真实 Agent / 仓库调研 | 默认 thinking/fast 槽均使用 DeepSeek profile，需填 `DEEPSEEK_API_KEY`；仓库读取需要 Git 和网络。GitHub token 可选 |
| 论文 / 网络补充 | 按所用能力配置 Qwen embedding、检索供应商及任务权限；上游库有自己的网络调用。`PAPERQA_USE_DOC_DETAILS` 默认 false，不联网查询 Semantic Scholar/Crossref；设为 true 时建议配置 `SEMANTIC_SCHOLAR_API_KEY`，否则容易 429 |
| 视觉 / 沙箱 | 视觉 profile 的配置不等于每条产品链路已支持视觉输入；沙箱默认关闭，启用后仍受任务权限、白名单及审批约束 |

`DEMO_MODE` 仅负责启动 seed 和仓库发现的 fixture 分支，**不是全局禁联网开关**；新建 Agent 对话或执行新任务仍可能调用真实服务。

### 模型网关

```text
业务调用 recipe ID
  → recipes.py（角色、思考档、输出上限、超时）
  → .env 的 MODEL_ROLE_*（profile ID）
  → model_profiles.json（供应商名片）
  → vendor.py / LiteLLM
```

| 角色变量 | 示例默认 profile ID | 主要用途 |
|---|---|---|
| `MODEL_ROLE_THINKING` | `deepseek-flash` | 深度 Agent turn、研究综合、报告编辑 |
| `MODEL_ROLE_FAST` | `deepseek-flash` | 仓库发现、分类、普通 Agent turn、报告大纲/章节/复审 |
| `MODEL_ROLE_VISION` | `deepseek-vision` | 视觉能力槽（DeepSeek Flash 图像输入，复用 `DEEPSEEK_API_KEY`；视频需改回 `kimi-vision`） |
| `MODEL_ROLE_EMBEDDING` | `qwen-embedding-vision-flash` | PaperQA 的 DashScope embedding |

值是 profile ID，**不是供应商模型名称**。例如切换 thinking 槽为已有 Pro 名片，只改 `MODEL_ROLE_THINKING=deepseek-reasoning`。新增供应商时先在 `apps/api/model_profiles.json` 定义名片，再绑定角色；key 与地址从名片的 `api_key_env` / `base_url_env` 指定的环境变量读取。

JSON 中历史 `default_routes` 已不控制生产绑定；运行时由四个角色槽派生。业务调用 `complete_recipe()` / `complete_recipe_with_tools()`，不要恢复 capability 优先队列选模。PaperQA/gpt-researcher 自行发送请求，但模型配置仍从角色槽解析。仓库检索默认 `REPO_RETRIEVAL_MODE=search_first`：摄取只算本地关键词哈希向量，查询时 BM25 + 符号/路径先选候选，再只对候选用本地 MiniLM 按需重排；`dense` 恢复旧的全量嵌入。嵌入缓存默认跨任务共享。云端嵌入（`REPO_EMBEDDING_PROVIDER=cloud`，OpenAI 兼容端点）默认关闭，开启后代码块文本会发往该服务；它不受 `MODEL_ROLE_EMBEDDING` 控制。`REPO_INGEST_MAX_BYTES` 不限制 Git 下载量。`DEMO_MODE` 不是禁网开关。新的 `REPO_INDEX_POLICY` 默认 `full`；`tiered` 只是显式试验。tiered 回退完整索引时用 `REPO_INDEX_APPROVED_SECONDS`，超时先审批。`REPO_INGEST_MAX_INFLIGHT` 默认 1。缺本地 ONNX 缓存时基准和预检报 `EMBEDDING_MODEL_CACHE_MISSING`，不会自动下载。

`GET /api/models/capabilities` 是只读配置检查，`has_api_key=true` 仅说明非空，不证明密钥有效。`POST /api/models/test` 会真实调用模型，可能计费；默认使用 fast 槽，也可指定 profile。

### 仓库发现

当前流程是点名提取 → `DiscoveryBrief`（意图、模型召回、最多 3 条补漏查询）→ GitHub 解析/搜索 → 去镜像与结构过滤 → keep/drop 重排 → 用户确认候选。只读取元数据，批准后的 ExecuteMode 才进入摄取。

- `REPO_DISCOVERY_MIN_STARS=200` 限制自动搜索/召回，设 `0` 关闭星数过滤；显式 `repo_urls` 种子豁免。
- `REPO_DISCOVERY_MAX_CANDIDATES=15` 是候选展示上限，受保护的选中/种子项可超出；任务最终选择仍为 1–5 个。
- `REPO_DISCOVERY_ENABLED=false` 关闭自动外部发现；当前 RAG 主题仍可能返回内置候选，其 stars 为静态样例值，不是实时数据。
- 提供种子并不自动关闭补充搜索。`allow_web_search` 控制执行中的网络资料研究，不控制 PlanMode 的 GitHub 发现。
- `GITHUB_TOKEN` 主要用于访问额度；填写 token 不等于获得私有仓库授权。失效 token 可能使公开查询也失败。

### 本地复现实验

`/repro` 支持预览本机目录或 HTTPS 仓库，导入快照后先生成计划；批准与开始执行是两个动作。可以固定 README 数值或测试断言，查看实测日志并导出资料包。Windows 工作区需要满足内核隔离权限；若配置目录不可用，界面会提示使用了用户目录工作区。接口、支持矩阵、历史恢复边界见 [MO_Repro](docs/context/MO_Repro.md)，本轮结果见 [验证记录](docs/testing/2026-11-11-repro-development.md)。

### 其他配置要点

完整逐项解释见[后端示例](.env.example)与[前端示例](apps/web/.env.example)。特别注意：

- `VITE_API_BASE_URL` 是**浏览器可访问的 API origin，不带 `/api`、不带尾斜杠**；例如 `http://localhost:8000`。不要填服务器内部地址或密钥。
- `API_BASE_URL` 不控制 Uvicorn 监听地址，也不配置前端。监听由启动参数决定。
- `REPORT_NARRATIVE_CONCURRENCY` 默认 3（1–8）；`REPORT_OUTLINE_MAX_ATTEMPTS` 默认 3（1–3）。全局短调用超时 30 秒，长配方通常独立设置 120 秒。
- `REPORT_READER_CONTRACT_MODE` 默认 `legacy`，只影响新的报告 operation。`shadow` 编译 V2 预检且不额外调用模型；`v2` 才按新的支持契约生成。进行中的 operation 仍按已保存的 manifest 恢复。
- `REPORT_EVIDENCE_GATE_MODE` 默认 `enforce`：证据账本裁决发布（`reader_ready` / `reader_ready_with_gaps` / 阻断），真实性硬阻断不变；`shadow` 仅作调试/回滚（旧门禁裁决，同时写账本）；`legacy` 完全退回旧门禁、不写账本。enforce 下 grounding 重写若格式不合格，该章保留评审前草稿，由账本判定缺口。
- `REPORT_CLAIM_STANCE_JUDGE` 默认 `llm`（2026-10-11 真实验证后启用）：每份报告一次 DeepSeek 批量立场判定（`REPORT_CLAIM_STANCE_MAX_PAIRS` 默认 64）；失败回退 grounding 结论。`grounding` 为零新增费用的回退选项。`REPORT_METHOD_COMPARISON_TABLE` 默认 `on`：每份报告一次 FAST 填表调用；`off` 只保留服务器预填列。
- `DEFAULT_ALLOW_*` 是新建任务且请求未带 `permissions` 时的服务端默认。前端表单初值来自 `GET /api/meta/defaults`，接口失败时回退到 `DEFAULT_PERMISSIONS`。请求体里的 `permissions` 优先；已创建任务不受影响。
- `WEB_SEARCH_RETRIEVER` 在研究调用期间作为 `RETRIEVER` 传给 gpt-researcher；空值沿用上游默认。`TAVILY_API_KEY` 按需配置。
- `WEB_RESEARCH_ALLOW_PRIVATE_URLS` 默认 false。本机代理把公网域名解析到 `198.18.0.0/15` 等保留段时，网页研究会跳过页面并只记警告，不阻断执行。仅在可信网络设为 true；开启后会关闭 gpt-researcher 对私有地址的 SSRF 防护。
- 改 `RUNTIME_DIR` 不会自动重定位数据库、checkpoint 和索引；隔离环境须一起修改各个路径。`./` 路径由 `get_settings()` 相对仓库根解析。

## 3. 启动与首次使用

终端 A（仓库根目录）：

```powershell
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --reload-dir apps/api/mo_api --host 127.0.0.1 --port 8000 --app-dir apps/api
```

`--reload-dir apps/api/mo_api` 只监视后端代码：不加时 `--reload` 监视整个仓库，复现克隆到 `runtime/kernel-workspaces` 的文件会触发重载，进行中的复现会被打断。Windows 上复现工作区默认放在 `%LOCALAPPDATA%\MO\kernel-workspaces`；`.env` 里的 `MO_KERNEL_WORKSPACE_ROOT` 若在当前用户没有「完全控制」权限的目录（例如 D: 盘的仓库里，未提升的管理员账户只有修改权限），沙箱无法打低完整性标签，后端会自动改用前者，并在复现首页提示。

终端 B：

```powershell
Set-Location apps/web
npm run dev
```

访问[前端](http://localhost:5173)、[健康检查](http://localhost:8000/health)、[API 文档](http://localhost:8000/docs)。Vite 端口被占用时会顺延，以终端输出为准。

`/` 打开 Agent；固定任务从 `/tasks/new` 开始，创建后审阅计划、确认候选和澄清项。**批准计划后还需显式开始执行**。遇到 `waiting_user` 按页面提示审批，执行后进入 artifacts/evidence/comparison/report。旧 `/history` 重定向到 `/tasks`。

六类 `ResearchArtifact` 与 `ReportSnapshot` 是领域真相源，Markdown 是安全渲染/导出视图。定向再生成新增版本并保留反馈；历史报告通过 `?version=N` 读取，其证据页通过 `?reportVersion=N` 读取精确版本索引。非 pending 关键 claim 必须有证据，静态分析不等于复现成功。

## 4. 部署到受控服务器

当前没有内置登录、多租户隔离或一键容器部署配置，适用范围是本地或受控单用户环境。团队协作开发建议各用独立 `.env`、数据库与 runtime；不要把裸 API 当作公共多人服务。

1. 安装依赖并配置服务器 `.env`，固定代码版本；启动前备份已有 SQLite、checkpoint 与索引。
2. 设置 `CORS_ALLOW_ORIGINS` 为实际前端 origin（逗号分隔），将 `CORS_ALLOW_ORIGIN_REGEX=` 置空。`APP_ENV=prod` 本身不会收紧 CORS 或启用认证。
3. 将前端 `VITE_API_BASE_URL` 配成用户浏览器能访问的 API origin，运行 `npm run build`，由 Web 服务器托管 `apps/web/dist`。对象路由需要 SPA fallback 到 `index.html`；`vite preview` 仅用于本地预览。
4. 用进程管理器从仓库根运行 API，去掉 `--reload`；初始使用单 worker。反向代理到 API 时保留 `/api/...` 路径，为 SSE 关闭缓冲并配置足够的读取超时；API 与前端使用匹配的 HTTPS 方案。
5. 外部访问控制由部署入口提供。验证 health、配置只读接口、对象路由刷新、SSE 和离线样例；真实仓库/模型验收另行授权并记录预算。

示例 API 进程（供反向代理访问）：

```powershell
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --host 127.0.0.1 --port 8000 --workers 1 --app-dir apps/api
```

升级/回滚须使代码、主库、Plan/Execute checkpoint 与索引保持配套。SQLite 仍有 WAL/SHM 时不要只复制 `.db`；按[运维手册](docs/operations/MO_RELEASE_REMEDIATION_RUNBOOK.md)停止写入后备份完整文件组。主库由 Alembic 管理：新库启动时自动建表；已有库首次启动沿用就地升级并 stamp 到基线 `0001_baseline`。`DB_AUTO_UPGRADE=false` 且版本落后时进程拒绝启动，需手动执行 `python -m mo_api.storage.migrate upgrade`（工作目录要能导入 `mo_api`，或设置 `PYTHONPATH=apps/api`）。新增或修改表必须新增迁移脚本（`command.revision(..., autogenerate=True)`），不要再往 `db.py` 加 `ALTER TABLE`。

## 5. 开发与验证

后端测试按级别在本地运行，范围按需逐级扩大。CI 分钟已用完，推送后不能依赖 CI 把关，合并到 master 之前要在本地跑全量。已知的存量失败见 [AGENTS.md](AGENTS.md) §4。仓库根执行，不需激活 venv；Linux/macOS 把 `Scripts/python.exe` 换成 `bin/python`。

```powershell
# 第 0 级（每一步）：只跑任务点名的测试文件/用例；少于约 50 个用例时串行（不加 -n），避免拉起进程和反复建库
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_xxx.py
# 第 1 级（每次提交前）：testmon 选出受影响用例；从仓库根运行、不带路径；最多 -n 2（或串行）
apps/api/.venv/Scripts/python.exe -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 2 级（只在触发条件满足时，每个任务最多一次）：快速层，限制 worker
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
# 全量（含 slow）：合并到 master 前跑
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider -n auto
```

第 2 级触发条件（满足任一）：改了共享基础设施（`tests/conftest.py`、`pytest.ini`、`models/` 中的持久化模型或 `storage/tables.py`、数据库/迁移、`adapters/model_gateway/`、`services/execution_service.py`、`services/state_machine.py`、`config.py` 设置）；第 1 级 testmon 选中超过 300 个用例；任务验收清单明确要求。`-n` 最多 4。

`.github/workflows/ci.yml`（`hygiene`、`backend-fast`、`backend-full`、`frontend`）仍然保留，但 CI 分钟已用完，目前不运行。它们的命令和本地命令相同。

本地慢、磁盘写入多的主要原因：`tests/conftest.py:46-56` 的 `engine` fixture 是函数级的，**每个用例都在 `tmp_path` 新建 SQLite 文件并 `SQLModel.metadata.create_all` 建全部表**；xdist 每个 worker 还各自重复一遍。优化方案（会话级模板库 + 每用例复制文件）见 [P1-25 提议](docs/maintenance/refactor-tasks/P1-25-test-db-template-proposal.md)，尚未实施。

`unit`/`integration` 按目录、`slow` 按 `apps/api/mo_api/tests/slow_tests.txt` 由 conftest 自动标记，不要在测试文件里手写这些标记。新增用例单个 call 超过 1 秒时把节点 id 加进该清单。`live_model` 永远不在上述命令里，需单独授权。

前端（`apps/web`）：

```powershell
npm.cmd run test:contracts
npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism
npm.cmd run lint
npm.cmd run build
```

前端本地也只跑与改动相关的那一个脚本：改 `src/types/` 或 API 契约跑 `test:contracts`；改组件/逻辑跑 `test:unit -- <相关测试文件>`；只改样式或文案跑 `lint`；改路由、构建配置或类型导出跑 `build`。四项全跑交给 CI `frontend` 作业。

`.github/workflows/ci.yml` 在 push 到 master 与 pull_request 时于 Linux 运行四个作业：`hygiene`、`backend-fast`（快速层）、`backend-full`（含 slow 的全量，xdist 并行）、`frontend`（contracts、unit、lint、build）。都不跑 `live_model`，不使用 secrets。

`npm.cmd test` 串行执行 contract 与 Vitest 两套测试；build 包含 TypeScript 检查。Windows 上限制 Vitest worker 可减少资源争用。真实测试的三个 `MO_RUN_*` 开关默认关闭，命令与授权边界见[测试上下文](docs/context/MO_Backend_Testing.md)。图像框架烟测脚本是 `scripts/smoke_live_image_framework.py`。生成授权：`python scripts/smoke_live_image_framework.py authorize --issued-by <name>`，逐项输入 `yes` 后把签名文件写到 `<root>/authorizations/<nonce>.json`。签名密钥只来自环境变量 `MO_SMOKE_AUTH_KEY`，不写入仓库、授权文件或输出。`run --authorization <file>` 校验签名、过期和一次性 nonce 后才调用 `run_smoke_driver`；失败退出码 2 且不发请求。已用 nonce 记在 `<root>/used-nonces.txt`。`task_scope` 不是 `new` 时拒绝，因为驱动入口不接收指定任务。没有授权文件，或 `--authorize-live` 只是普通非空字符串时，它仍拒绝真实运行，也不发请求。第一次真实运行需要用户另行批准。`--evaluate` 只读本地观察 JSON，`--status --session-id` 只读本地会话。结构化 `SmokeAuthorization` 交给 `run_smoke_driver` 后，离线驱动才走任务 API：没有已有 `task_id` 才创建，然后计划、候选确认、批准，批准成功后才 execute，并跟随到任务停下。一次断线不立刻失败。事件游标读 `GET /events?since=`，不读 SQLite。根 pytest 不收集 `scripts/`。不要用旧测试总数代替本次运行结果，也不要把这次离线驱动写成真实模型已跑。RPT-016 仍是 open。

协作前读 [AGENTS.md](AGENTS.md) 和 [docs 索引](docs/README.md)；想了解产品现有功能看[产品功能清单](docs/product/features.md)。改配置同步示例与上下文，改 API 同步前端 types/调用；小切片提交，不删除他人的改动。测试冗余的具体候选见[2026-09-21 审计](docs/maintenance/2026-09-21-test-suite-audit.md)，本轮未删除测试。

## 6. 目录与文档

```text
apps/api/mo_api/   FastAPI、领域模型、服务、存储、LangGraph、adapter、Agent、测试
apps/web/src/     app 路由/layout、features、typed API、UI stores、组件与测试
docs/context/     产品约束与当前协作上下文
docs/operations/  发布、备份、恢复与验收
docs/maintenance/ 有日期的代码/测试审计
docs/superpowers/ 历史设计与实施计划
external/         可选上游参考源码
runtime/          本地业务库、checkpoint、索引、报告与仓库
```

运行时数据不入库：`runtime/` 下只跟踪 `.gitkeep`，`*.db*`、`.env`、`runtime/secrets/`（设置页保存的加密 API Key）都在 `.gitignore` 里。提交前检查 `git status`。

| 入口 | 用途 |
|---|---|
| [操作指南](docs/MO_操作指南.md) | 首次体验、任务与报告操作、排障 |
| [技术上下文](docs/context/MO_Tech.md) | 当前架构总览：主流程、目录地图、关键表、开关、缓存与幂等规则、常见坑 |
| [待办清单](docs/MO_待办清单.md) | 未完成与未修复事项 |
| [开发计划](docs/context/MO_DevPlan.md) | 当前待办与历史里程碑 |
| [网关/发现核查](docs/MO_环境配置与网关核查.md) | 最近改造的问题编号与历史证据；非当前供应商可用性承诺 |
| [全部文档](docs/README.md) | 当前规范与历史资料的阅读优先级 |
