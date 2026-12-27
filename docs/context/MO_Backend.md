# MO 后端规范与实现参考 v0.5

> 本文件描述当前后端实现形态与后续改动规范。它必须与 `MO_PRD.md`、`MO_Tech.md` 保持一致；改后端前必须先读这三份文档。

2026-10-21 按 master 代码核对。M13 durable workflow、M14 ResearchArtifact/Report V3、M15 Agent runtime 已实现，之后又加入了笔记本模式（§4.2、§6.5）、计划生成状态（§6.6）、API Key 设置（§3.1）以及报告共享缓存前缀和重生成预算（§6.7）。架构总览、目录地图和常见坑见 `MO_Tech.md`。文中带日期的补丁说明是当时的记录，历史测试数只对应当时的版本，当前测试方法见 `MO_Backend_Testing.md`。完整的真实模型链路仍需单独验收。

## 0. Context Check

2026-11-16 自动复现目标补充：`VerificationTarget` 增加可选 `test_framework: pytest | unittest`，限 `test_suite`、退出码 0 和对应 `python -m` 命令，可替代 stdout 正则/数值指标。`propose_minimum` 可自动提出带文档输出的 Python 示例或含断言的仓库测试；返回的 `minimum_validation.inputs/warnings` 说明尚待准备的环境，不能作为依赖已安装的证明。接口无需迁移，旧目标仍按原有断言验证。完整范围见 [MO_Repro](MO_Repro.md)。

2026-11-11 复现实验补充：当前 `/repro` API 与固定任务 `/api/tasks` 分开。来源快照、版本审批、显式执行、日志读取、环境计划修订、历史和资料包的契约集中在 [MO_Repro](MO_Repro.md)。新增迁移为 `0020_repro_checkpoints`，不在 `db.py` 追加 ALTER。该局部校准不代表旧章节全部重新验收。

2026-11-13 S4 接口补充：新增 `0021_repro_requests`，设计修订和带请求 ID 的续接保存持久接受回执；同 ID 同输入重放，同 ID 不同输入409。历史支持全范围查询与稳定游标分页。详情返回类型化允许动作和缺失输入，执行入口仍独立核验。具体请求、响应及兼容边界见 [MO_Repro](MO_Repro.md)。验证使用临时数据库与离线样本，不代表真实模型或大规模性能验收。

2026-11-13 S5 步骤审批补充：`0022_step_approval_scope` 在 `pending_interrupts` 增加可空的不可变审批对象 JSON。GET 只校验并投影已保存对象，不为历史记录补造授权。任务详情的 `blocking` 返回 `interrupt_id`、`approval_scope` 或 `approval_unavailable_reason`；范围含动作、完整仓库/命令或限定额度、后果和指纹。批准必须带同一 `interrupt_id` 与 `approval_fingerprint`，缺失或过期返回409；拒绝兼容旧请求，显式传入旧中断 ID 时同样拒绝。对象需要脱敏、缺失或不可完整展示时不允许批准，不能把修改后的命令当作原批准对象。当前阶段验证进度见 [S4/S5记录](../testing/2026-11-13-frontend-s4-s5.md)。

2026-11-13 S5 计划批准补充：`ApprovePlanRequest.expected_plan_id` 为可选非空字符串，新前端必传当前审阅计划 ID。服务检查该 ID，并在写入批准结果时通过单条条件更新同时核对最新计划 ID 与任务 `WAITING_USER_APPROVAL` 状态；批准计划、任务 `PLAN_APPROVED` 和重规划恢复边界在同一业务事务提交，冲突返回409且不执行。计划图离开 approval gate 与业务库不是跨库事务：冲突时旧 gate 可能已离开，但业务计划不获批准。旧请求省略或传 null 仍保留未绑定语义；该 ID 也不是同 ID 内容或所有任务输入的指纹，不能外推为完整内容版本协议。

后端改动前，智能体 MUST 回答：

```text
I have checked MO context.
Relevant PRD constraints: ...
Relevant technical constraints: ...
This change implements PRD IDs: ...
I will not bypass PlanMode or approval gates.
```

不可违反：

- `R-001` PlanMode 先于 ExecuteMode；计划批准前不得执行副作用。
- `R-003` 关键 claim 必须保留 `fact | inference | recommendation | pending`，非 pending 要有 `evidence_ids`。
- `R-004` 依赖安装、shell、下载、私有仓库、付费 API、长任务、最终强推荐必须审批。
- 模型、base URL、API key 只来自 config/env/profile，不写死在业务代码。
- 对外错误不泄露 key、token、绝对路径、堆栈。

## 1. 当前技术栈

| 层 | 当前实现 |
|---|---|
| Web API | FastAPI（requirements 未锁小版本） |
| Schema | Pydantic 2.x, SQLModel |
| Workflow | LangGraph + SQLite checkpointer（requirements 未锁小版本） |
| Storage | SQLite 主库（WAL，`storage/db.py::enable_sqlite_wal`）+ Alembic 迁移 `0001`–`0008` + Chroma 仓库索引（embedding 本地 ONNX MiniLM 或 DashScope，见 `REPO_EMBEDDING_PROVIDER`）|
| Events | `sse-starlette` SSE |
| Model | `ModelGateway` + env 角色槽 + `recipes.py` + `apps/api/model_profiles.json` |
| Upstream | gitingest、paper-qa、gpt-researcher（可选依赖）、论文源（arXiv/Crossref/OpenAlex/Semantic Scholar）、sandbox adapter |
| Runtime | `runtime/mo.db`、checkpoints、`runtime/indexes`、`runtime/repos`、`runtime/secrets`（加密 API Key） |

`main.py` 启动时加载根 `.env`，已设置的进程变量优先；`get_settings()` 将 `./` 开头的路径和 `sqlite:///./` 解析到仓库根。直接实例化 Settings 的 `env_file` 相对 CWD，脚本应从根运行或显式注入。各路径独立，改 `RUNTIME_DIR` 不会连带修改 DB/checkpoint/index。配置缓存需重启进程生效。

主库 schema 由 Alembic 管理（`storage/alembic`，基线 `0001_baseline`，当前最新 `0012_notebook_discovery`，链为 0008_guided_learning → 0009_lens_preferences → 0010_learning_preference_defaults → 0011_message_meta → 0012_notebook_discovery）。空库启动时迁移建表。没有 `alembic_version` 的旧库先走 `storage/db.py` 里保留的就地升级，再 stamp 到基线。`DB_AUTO_UPGRADE` 默认 true。设为 false 且版本落后时启动失败，并提示 `python -m mo_api.storage.migrate upgrade`。新增或修改表用 `command.revision(..., autogenerate=True)` 增加迁移，不要再往 `db.py` 加 `ALTER TABLE`。

## 2. 代码边界

```text
apps/api/mo_api/
  main.py                 # app 创建、CORS、异常处理、路由注册
  config.py               # Settings，env 驱动
  models/                 # Pydantic API/领域模型与枚举
  routers/                # HTTP I/O，只做校验、状态码、异常映射
  services/               # 业务编排与跨 repository 协调
  storage/                # SQLite repository、SQLModel table、Chroma store
  workflows/              # LangGraph plan/execute 图与节点
  adapters/               # 上游和外部能力适配层
  agents/                 # 独立 Agent runtime、skill catalog、typed tool registry
  tests/                  # unit / integration
```

规则：

- Router 不直接写复杂业务，不直接操作多个表。
- Service 负责状态机、事务边界、跨存储清理、审批门控。
- Repository 负责表行与 Pydantic 模型映射；不要把 ORM 行泄露到 router。
- Workflow node 必须可重复 resume，避免重复克隆、重复扣费、重复写同类产物。
- Adapter 只暴露 MO 领域对象或错误对象，上游异常必须脱敏。

## 3. 配置规范

`Settings` 当前主要字段：

- 应用：`APP_ENV`, `API_BASE_URL`, `CORS_ALLOW_ORIGINS`, `CORS_ALLOW_ORIGIN_REGEX`
- 存储：`DATABASE_URL`, `CHECKPOINT_DB_PATH`, `EXECUTE_CHECKPOINT_DB_PATH`, `CHROMA_INDEX_DIR`, `PAPER_INDEX_DIR`, `RUNTIME_DIR`
- 模型：`MODEL_PROFILES_PATH`, `MODEL_ROLE_THINKING`, `MODEL_ROLE_FAST`, `MODEL_ROLE_VISION`, `MODEL_ROLE_EMBEDDING`, `MODEL_CALL_TIMEOUT_SECONDS`, `MODEL_CALL_MAX_RETRIES`
- RepoDiscovery：`REPO_DISCOVERY_ENABLED`, `GITHUB_API_BASE_URL`, `GITHUB_TOKEN`, `REPO_DISCOVERY_*`（含 `REPO_DISCOVERY_MIN_STARS`，自动发现硬门槛，用户 seed URL 豁免）
- RepoIngest：`REPO_INGEST_MAX_BYTES`, `REPO_INGEST_EXCLUDE_PATTERNS`, `REPO_INGEST_INCLUDE_PATTERNS`
- 论文元数据：`PAPERQA_USE_DOC_DETAILS`（默认 false）。为 true 时 paper-qa 才联网查询 Semantic Scholar/Crossref。
- 新建任务权限默认：`DEFAULT_ALLOW_WEB_SEARCH`, `DEFAULT_ALLOW_REPO_CLONE`, `DEFAULT_ALLOW_SMOKE_TEST`, `DEFAULT_ALLOW_DEPENDENCY_INSTALL`。请求未带 `permissions` 时使用这些值；请求带了则以请求为准。`GET /api/meta/defaults` 只读返回同一组默认。前端表单初值来自该接口，失败时回退 `DEFAULT_PERMISSIONS`。已创建任务不改写。
- Demo/Sandbox：`DEMO_MODE`, `SANDBOX_ENABLED`, `SANDBOX_COMMAND_WHITELIST`, `SANDBOX_TIMEOUT_SECONDS`, `SANDBOX_WORKDIR_BASE`
- 报告：`REPORT_FLOW`（默认 `slot`）、`REPORT_SHARED_PREFIX`（默认 true）、`REPORT_SLOT_MAX_CALLS`（默认 18）、`REPORT_EVIDENCE_GATE_MODE`、`REPORT_CLAIM_STANCE_JUDGE`、`REPORT_METHOD_COMPARISON_TABLE` 等，完整列表见 `config.py`。
- 仓库检索：`REPO_RETRIEVAL_MODE`（默认 `search_first`）、`REPO_EMBEDDING_PROVIDER`（`local` | `cloud`）、`REPO_CLOUD_EMBEDDING_*`、`EMBEDDING_CACHE_SCOPE`（默认 `global`）、`EMBEDDING_CACHE_MAX_MB`。
- 论文：`PAPER_SCOUT`（默认 false）、`PAPER_SCOUT_*`、`PAPERQA_*`（DashScope `text-embedding-v4`、精读开关 `PAPERQA_GAP_DEEP_READ`）、`SEMANTIC_SCHOLAR_API_KEY`、`OPENALEX_API_KEY`；机制解释 `MECHANISM_EXPLAINER`（默认 false）与 `MECHANISM_*`。
- 笔记本：`NOTEBOOK_URL_TRUST_FAKE_IP`（默认 false）。
- 观测：`MO_CACHE_LOG`、`MO_PROMPT_TRACE`（直接读环境变量，不在 Settings 里，默认关闭，见 `MO_Tech.md` §6）。

配置限制：`APP_ENV` 不切换安全策略，`API_BASE_URL` 不设置监听或前端地址；`WEB_SEARCH_RETRIEVER` 在研究调用期间作为 `RETRIEVER` 传给 gpt-researcher，空值沿用上游默认或进程已有的 `RETRIEVER`。`WEB_RESEARCH_ALLOW_PRIVATE_URLS` 默认 false；为 true 时只在研究调用期间设置 `ALLOW_PRIVATE_URLS`，并关闭 gpt-researcher 的私有地址防护，仅用于可信网络。`DEMO_MODE` 只做 startup seed 与 Discovery fixture，不 mock 所有模型/网络。后端无内置登录/多租户隔离，部署边界见根 README。配置逐项解释以 `.env.example` 为入口。

模型调用边界（F-012）：

- 角色绑定入口只有仓库根 `.env` 的四个 `MODEL_ROLE_*`，前端和 API 都不能改角色绑定；API Key 可以在设置页配置（§3.1）。值为 `model_profiles.json` 的 **profile id**，不是上游模型名。默认 thinking/fast 均为 `deepseek-flash`；vision=`deepseek-vision`（DeepSeek Flash 图像输入；视频仍需 `kimi-vision`）；embedding=`qwen-embedding-vision-flash`。切回 Pro 只改 `MODEL_ROLE_THINKING=deepseek-reasoning`。
- `model_profiles.json` 只存供应商名片（provider / model_name / capabilities / 温度 / `api_key_env` / `base_url_env`）。JSON 里的 `default_routes` 不再是绑定真相源；`ProfileStore.default_routes` 一律由角色槽派生（thinking → planning/reasoning/report/report_editor；fast → summarize/classify 与读者报告 outline/section/grounding/pedagogy；vision/embedding 各一槽）。
- `api_key_env` / `base_url_env` 只存变量名，真实值在调用时从进程环境读取。环境来自 `.env`、启动环境，或者设置页保存后写入的值（设置页优先）。
- 业务节点只报配方 ID 和 messages：`gateway.complete_recipe("discovery.brief", messages)`；工具拍用 `complete_recipe_with_tools`。不选模型、不写供应商 `thinking` 字段。配方目录在 `adapters/model_gateway/recipes.py`（角色、思考档、json_mode、max_tokens、timeout）。
- 供应商翻译在 `vendor.py`：DeepSeek 必须同时发 `extra_body.thinking` 与 `reasoning_effort`；Kimi k2.6 温度强制 1.0。网关只把 `content` / tool_calls 传回；JSON 且 `finish_reason` 为 length 视为截断失败。
- 角色指向的 profile id 不存在 → `ModelConfigError`，禁止改打另一个角色。
- 全局 `MODEL_CALL_TIMEOUT_SECONDS` 默认 30s（短调用）。长文配方（读者报告、润色、研究综合、`agent.turn_thinking`）自带 120s，不提高全局默认。
- `GET /api/models/capabilities` 只读回显 `roles` 与派生 `default_routes`；`POST /api/models/test` 走 `ops.ping`（thinking off，`max_tokens=32`）。
- `PreflightService` 检查 thinking + fast 角色有 profile 且有 key（同一把 DeepSeek key 绑两个 Flash 槽合法）；vision/embedding 不是硬门。
- 低层 `complete()` / `select(need_*)` 仅保留给单测与配方实现；生产路径不得再 `select(need_*)`。

### 3.1 API Key 设置（`routers/settings.py`、`services/api_key_store.py`、`services/api_key_probe.py`）

- 路由前缀 `/api/settings/api-keys`：`GET ""` 列出状态，`PUT /{provider_id}` 保存，`DELETE /{provider_id}` 清除，`POST /{provider_id}/test` 测试连接。供应商有 `deepseek`（`DEEPSEEK_API_KEY`）、`qwen`（`QWEN_API_KEY`）、`kimi`（`KIMI_API_KEY`）、`tavily`（`TAVILY_API_KEY`）。
- `require_local` 只放行 loopback 客户端和允许的来源，其他请求返回 403。响应只含是否已配置、来源（settings / env）和末 4 位，不回传 key。
- 存储用 Fernet 加密，文件是 `<RUNTIME_DIR>/secrets/api_keys.enc`，数据密钥在同目录的 `store.key`（目录 0700、文件 0600）。可用 `MO_SECRETS_DIR` 覆盖目录。数据密钥和密文放在一起，所以只能防止密文文件被单独拷走，挡不住能读整个 runtime 目录的人。
- 保存时写入 `os.environ`，下一次调用即生效，不需要重启。清除后恢复首次接管时记录的环境值；当时没有值就 unset。设置页的值优先于 `.env`。
- 测试连接把结果分成连接成功、余额不足、Key 无效、连接失败，不透传供应商原文。
- GitHub token、Semantic Scholar、OpenAlex 的 key 仍只在启动时读取，未纳入本页。

### 3.2 学习偏好（`routers/learning_preferences.py`）

- `GET/PATCH /api/settings/learning-preferences` 只保存关注视角，同样只接受本机请求。没有记录时返回 `engineering`、revision 0，且 GET 不插入行。
- PATCH 带 `expected_revision`。值没变不写、不增加 revision。revision 过期返回 409 `SETTINGS_CONFLICT`，不会自动重试。未知字段、空 patch 或非法视角返回 422。
- 这个默认值只在创建笔记本时复制。之后修改全局默认不改已有笔记本。

## 4. API 契约现状

所有路径以 `/api` 开头，router 必须声明 `response_model`，204 除外。

| Method | Path | 说明 |
|---|---|---|
| POST | `/tasks` | 创建任务，返回 `task_id + PLANNING` |
| GET | `/tasks` | 历史任务列表 |
| GET | `/tasks/page` | 分页任务列表，返回 items/total/limit/offset |
| DELETE | `/tasks` | 批量删除允许删除的任务，返回 deleted/skipped task IDs |
| GET | `/tasks/{task_id}` | 任务详情 |
| POST | `/tasks/{task_id}/rerun` | 克隆输入为新任务 |
| DELETE | `/tasks/{task_id}` | 删除历史任务及 task 级本地存储；`EXECUTING` 返回 409 |
| POST | `/tasks/{task_id}/plan` | 同步生成或重新生成计划；同一任务已有运行时 join 那次运行（§6.6） |
| GET | `/tasks/{task_id}/plan` | 最新计划；不存在返回 404，**不代表正在生成** |
| GET | `/tasks/{task_id}/plan-generation` | 计划生成状态 `ready \| running \| failed \| idle`，附 origin、开始/结束时间、耗时、错误 |
| POST | `/tasks/{task_id}/plan-generation` | 幂等：PLANNING/REPLANNING 且无计划、无运行时在后台启动一次；不重新生成已有计划 |
| POST | `/tasks/{task_id}/clarifications` | 提交澄清答案 |
| POST | `/tasks/{task_id}/approve-plan` | 批准计划；新前端传 expected_plan_id，写入时原子核对最新 ID 与待审批状态，冲突409；不开始执行 |
| POST | `/tasks/{task_id}/replan` | 触发 ReplanMode |
| GET | `/tasks/{task_id}/repo-candidates` | 查看候选仓库 |
| POST | `/tasks/{task_id}/repo-candidates` | 选择候选并写回 `task.repo_urls` |
| GET | `/tasks/{task_id}/events?since=N` | SSE 节点事件。任务存在性检查使用 function scope，开流前释放数据库连接；连接池耗尽时返回 503 `event_service_busy`，不把内部超时原文返回给浏览器 |
| POST | `/tasks/{task_id}/execute` | 执行前置检查并启动 ExecuteMode |
| POST | `/tasks/{task_id}/steps/{step_id}/approve` | 审批执行中断点；批准绑定 interrupt_id 与 approval_fingerprint，旧无对象记录只能拒绝或重新规划 |
| GET | `/tasks/{task_id}/repos` | RepoCard 列表 |
| GET | `/tasks/{task_id}/evidence` | EvidenceItem 列表 |
| GET | `/tasks/{task_id}/comparison` | 对比矩阵 |
| POST | `/tasks/{task_id}/comparison` | 重算对比权重 |
| GET | `/tasks/{task_id}/reproducibility` | 复现评估 |
| GET | `/tasks/{task_id}/report` | 获取缓存报告，GET 无副作用 |
| GET | `/tasks/{task_id}/report/versions` | ReportSnapshot 版本摘要，GET 无副作用 |
| GET | `/tasks/{task_id}/report/versions/{version}` | 指定 ReportSnapshot，GET 无副作用 |
| GET | `/tasks/{task_id}/report/versions/{version}/evidence-index` | 指定快照精确证据索引，GET 无副作用 |
| GET | `/tasks/{task_id}/report/quality` | 最新持久化质量评估，GET 无副作用 |
| GET | `/tasks/{task_id}/report/progress` | 从 durable operation/stage 只读投影报告进度、耗时与动态估时区间；本次 operation 没有已提交快照、仍有报告恢复，或当前候选有阻断、快照未 reader_ready 时，完成态不超过 99，并返回 blocker_reason / next_action；不得触发生成、修复或重试 |
| GET | `/tasks/{task_id}/artifacts` | 六类 artifact 索引；包含最新/可用版本、provenance、evidence coverage、blocker count 和当前 snapshot 引用，GET 无副作用 |
| GET | `/tasks/{task_id}/artifacts/{artifact_type}` | 最新或 `?version=N` 的 typed artifact，GET 无副作用 |
| GET | `/tasks/{task_id}/artifacts/{artifact_type}/versions` | artifact 版本历史，GET 无副作用 |
| GET | `/tasks/{task_id}/artifacts/{artifact_type}/compare` | `from_version/to_version` 结构化字段差异，GET 无副作用 |
| POST | `/tasks/{task_id}/generate-report` | 获取/复用 workflow 报告并推进审阅 |
| POST | `/tasks/{task_id}/regenerate-report` | 强制重新生成报告 |
| POST | `/tasks/{task_id}/artifacts/{artifact_type}/regenerate` | 反馈优先的 artifact 定向再生成；返回新 artifact、snapshot/quality summary 与 feedback ID |
| POST | `/tasks/{task_id}/report/sections/{section_key}/regenerate` | 按 section owner 定向再生成；返回新 artifact、snapshot/quality summary 与 feedback ID |
| POST | `/tasks/{task_id}/report/recovery` | 提交报告恢复决定（approve_retry / choose_bounded_report / request_replan / reject），不启动执行 |
| POST | `/tasks/{task_id}/report/regeneration-plans` | 按反馈生成重生成计划（章节范围 + 提议预算，见 §6.3 末） |
| POST | `/tasks/{task_id}/report/regeneration-plans/{plan_id}/approve` | 批准再生成计划与额度，不执行；后续显式再生成请求绑定计划 ID 和指纹 |
| POST | `/tasks/{task_id}/report/recheck-quality` | 重新评估质量 |
| POST | `/tasks/{task_id}/decisions` | 提交用户决定（`decision_service`）；`start_execution` 为真且需要显式执行时，同一请求内带幂等键启动执行 |
| POST | `/tasks/{task_id}/confirm-report` | 确认报告并推进状态 |
| POST | `/tasks/{task_id}/export` | 导出 Markdown |
| GET | `/meta/defaults` | 新建任务的服务端默认权限，只读 |
| GET/PUT/DELETE/POST | `/settings/api-keys[/{provider_id}[/test]]` | API Key 设置，仅本机（§3.1） |
| GET | `/models/capabilities` | 模型能力与 key 配置状态 |
| POST | `/models/test` | 测试指定模型 profile |
| POST | `/demo/seed` | 写入离线 demo 任务 |

时间约定：所有 API 时间字段都是 UTC 的 ISO 8601，带 `Z`（例如 `2026-06-01T12:00:00Z`）。SQLite 里仍存无后缀的 UTC，读出时补上 UTC 时区。

错误约定：

- 404：任务/计划/报告等不存在。
- 409：状态冲突、前置检查失败、模型能力缺失、执行中不可删除。
- 422：请求体校验失败。
- 502：模型调用失败。
- 500：只返回通用 `internal server error`，详细堆栈只进服务端日志。

Report V3 写路径统一映射稳定错误码：`ARTIFACT_NOT_FOUND`、
`REPORT_SNAPSHOT_NOT_FOUND`、`ARTIFACT_VALIDATION_FAILED`、`VERSION_CONFLICT`、`IDEMPOTENCY_CONFLICT`、
`FULL_REGENERATION_REQUIRED`、`QUALITY_GATE_BLOCKED`、`REPORT_NOT_READY`、
`GENERATION_NEEDS_REVIEW`。错误响应只包含可操作摘要，不泄露 key、profile 内容、
base URL、绝对路径或堆栈；每个 V3 error envelope 都包含稳定 `next_action`。

### 4.1 Agent API（M15 已实现）

Agent conversation:

| Method | Path | 说明 |
|---|---|---|
| POST | `/conversations` | 创建持久化会话 |
| GET | `/conversations` | 会话列表 |
| GET | `/conversations/{conversation_id}` | 会话详情 |
| DELETE | `/conversations/{conversation_id}` | 归档/删除允许删除的会话 |
| GET | `/conversations/{conversation_id}/messages` | 分页读取消息与 tool-call 摘要 |
| POST | `/conversations/{conversation_id}/messages` | 提交消息并启动 Agent turn；要求幂等键 |
| GET | `/conversations/{conversation_id}/events?since=N` | Agent SSE 事件流与断线续传 |
| POST | `/conversations/{conversation_id}/approvals/{approval_id}` | 提交审批/澄清并恢复 turn |

### 4.2 Notebook API（`routers/notebooks.py`，前缀 `/api/notebooks`）

`notebook_id` 就是 conversation id。创建、列出详情、发消息和 SSE 仍走 `/api/conversations`。

| Method | Path | 说明 |
|---|---|---|
| GET | `""` | 笔记本列表（会话 + 来源/笔记计数） |
| GET | `/repo-options`、`/task-options` | 可添加为来源的仓库和研究任务 |
| PATCH | `/{id}` | 重命名 |
| GET/POST | `/{id}/sources` | 来源列表；添加 `task \| repo \| url \| text \| paper` 来源（paper 接 arXiv/DOI/PDF 链接） |
| POST | `/{id}/sources/batch` | 发现弹窗一次加入多个仓库/论文，逐项返回成败 |
| POST | `/{id}/discover`；GET `/{id}/discover/latest`、`/{id}/discover/{run_id}` | 发现来源：启动后台运行（202），轮询结果；`in_notebook` 读取时按当前来源计算 |
| GET | `/{id}/deleted-sources` | 已删来源的墓碑，供旧引用显示「来源已删除」 |
| POST | `/{id}/sources/upload` | 上传文件来源（PDF/DOCX/文本） |
| GET/PATCH/DELETE | `/{id}/sources/{source_id}` | 来源详情（分块）；启用/停用、改名；删除 |
| GET/PUT | `/{id}/sources/{source_id}/tree` | 仓库来源文件树与勾选 |
| GET | `/{id}/sources/{source_id}/file` | 仓库来源单个文件内容 |
| GET/PATCH/PUT | `/{id}/settings` | 笔记本设置。GET 带 `lens` 与 `revision`。PATCH 只改提交的字段并带 `expected_revision`。旧 PUT 不带 `lens` 时保留当前视角；PUT 带 `lens` 却没有 `expected_revision` 返回 422。归档笔记本写入 409 `NOTEBOOK_ARCHIVED`，读取仍返回已保存的视角 |
| GET | `/{id}/guide` | 笔记本概览：摘要、先读文件、建议问题 |
| POST | `/{id}/studio` | 启动一项 Studio 产出，返回 generating 状态的笔记 |
| GET/POST | `/{id}/notes`；PATCH/DELETE `/{id}/notes/{note_id}` | 笔记增删改；删除 generating 笔记会停止生成 |
| GET | `/{id}/notes/{note_id}/callgraph` | 调用路径产出的结构化图（经源码核对） |
| POST | `/{id}/notes/{note_id}/to-source` | 笔记转为来源 |
| POST | `/{id}/notes/export`、`/{id}/notes/{note_id}/export` | 导出，`?format=md`（默认）或 `docx` |
| GET | `/{id}/guided`；POST `/{id}/guided/start`、`/{id}/guided/action` | 引导学习状态、开始、动作（begin/retry/next/skip/hint/reveal/answer/restart） |
| GET/PUT | `/{id}/mastery`；POST `/{id}/mastery/reset` | 概念掌握度（闪卡、自测、引导学习共用） |

M14 research artifact/report API 已在上表固化为 typed routes；不得复用一个无类型的 generic action endpoint。Agent tools 是内部 service contract，不暴露“任意 tool 名 + 任意 JSON”公共执行接口。

前端展示契约：会话（笔记本）列表由 `GET /conversations` 或 `GET /notebooks` 提供持久化数据。前端可以根据客户端配置状态、网络不可达和 typed API error 呈现不同的连接诊断，但不得把 transport error 推断为会话不存在、已归档或任务失败。诊断文案只使用安全错误码、`next_action` 和脱敏摘要，不显示 base URL 值、绝对路径、stack、token 或 raw response。

### 4.3 实验条件检查（F-018、R-002/R-003）

- 开题 `PATCH /api/proposals/{id}/contract` 和 `proposal.draft_contract` 接受可选的 `experiment_design`。明确要设计实验但条件仍不足时，可用 `experiment_design_required` 保存待确认草稿。原契约文本字段继续按字符串或字符串数组保存。服务端按当前启用的笔记本来源解析 `[S#.#]`，生成 `experiment_review` 并随契约版本派生给任务。编辑相关契约文本或改变绑定来源会使检查失效。条件冲突和影响下一步的缺项会阻止强制推进及派生。
- `DELETE /api/proposals/{conversation_id}` 归档开题，重复删除返回 `204`，活动对话返回 `409 PROPOSAL_BUSY`。归档开题可读，开题操作返回 `409 PROPOSAL_ARCHIVED`。`GET /api/proposals/by-project/{project_id}` 允许派生任务定位来源开题，保留对归档来源的只读访问。
- `proposal.draft_contract` 向模型提供实际的设计字段类型，包括布尔条件与按字段记录的引用列表。候选仍在 facade 核对，格式错误进入已有的单次修正流程。
- 同轮已尝试提交实验草稿时，正文发布核对服务端当前检查。草稿仍存在冲突、缺项或失效时，返回检查问题与下一步。该轮也会拒绝生成可能写回为假设的默认澄清答案。普通讨论和未经提交的草稿仍可在契约中编辑。
- `ExperimentPlanPayload` 保存可选的候选设计和服务端检查。`experiment_planning` 没有结构化条件时显示待确认，启用模型增强时从任务已有证据提取候选，最多修正一次格式。已冻结的契约设计沿用原版。产物按当前任务的强仓库文件证据 ID 识别数据文件，同一路径的不同未固定版本摘录继续显示待确认。产物校验重算设计问题并映射至 `ValidationIssue`，既有产物无字段时仍可读取。
- Repro 创建已导入快照的运行时可提交 `experiment_design`。计划哈希绑定设计和检查，审批与执行都核对快照和检查。固定命令的运行结果另由原有 `VerificationTarget` 核对。引用定位成功只说明来源可查，检查范围限于已声明条件的确定性核对。引用中的指标分母未核实时，开题与复现要求先澄清。

### 4.4 交互式研究开题（IR-01～IR-08）

`POST /api/proposals` 支持 `mode: "discussion" | "guided"`。旧客户端省略时默认 `guided`，历史记录兼容该默认值。`GET /api/proposals/{cid}` 返回 `mode` 和 `research`；`cid` 仍是对话 ID。

| 接口 | 契约 |
|---|---|
| `PATCH /api/proposals/{cid}/research` | 提交 `base_version`、局部 `values` 或 `pins`。七个字段为 `question`、`context`、`hypothesis`、`comparison`、`metric`、`constraints`、`open_questions`。响应含当前摘要、建议、变更历史与冲突字段。 |
| `POST /api/proposals/{cid}/research/undo` | `{base_version, change_id}` 撤销已保存的 AI 变更中仍处于原修订号的字段。 |
| `GET /api/proposals/{cid}/research/guide/{topic}` | 返回内置方法的定义、例子和实现依据，限研究讨论。真实运行证据仍独立核对。 |
| `GET /api/proposals/{cid}/experiments` | 返回实验预设、提案及版本、研究条件差异、关联尝试、可核查结果与项目执行预算。 |
| `POST /api/proposals/{cid}/experiments` | 以 `request_id` 和 `spec` 或 `example` 创建待审阅提案。 |
| `PATCH /api/proposals/{cid}/experiments/{id}` | `{base_revision, spec}` 追加新提案版本，历史版本继续可读。 |
| `POST /api/proposals/{cid}/experiments/{id}/prepare` | `{revision}` 导入经核对的内置源快照，生成对应的 Repro 待审批计划。 |
| `POST /api/proposals/{cid}/experiments/{id}/{approve\|start\|recover\|cancel}` | `{revision, run_id, plan_version, plan_hash}` 绑定当前操作的尝试、提案和计划。批准只保存授权。 |
| `GET` / `POST /api/memory/research/{cid}` | 查看项目学习记录及近期参考项，或保存讲解偏好 `content`。 |
| `PATCH` / `DELETE /api/memory/research/{cid}/{item_id}` | 修改提交 `content` 与 `revision`；忘记通过查询参数提交 `revision`。均沿用本机记忆接口限制。 |

- `ProposalService` 在 `proposal_projects.state.research` 保存字段修订号、固定状态及来源。SQLite 条件更新和 `proposal_events` 同事务提交；旧阶段写入保留并发研究摘要。AI 同步以当前轮冻结的研究版本、同对话的用户消息为依据。用户原话可自动整理为字段，推测和与已固定字段冲突的内容作为建议。
- `AgentDomainServiceFacade` 的研究工具处理摘要同步、提案草拟、学习信号和结果读取。研究记忆复用 `MemoryService` 与概念记录，标注来源和适用范围。更正及忘记影响后续召回，同一来源有持久删除记录，原消息按聊天历史保留。动态研究资料、运行证据和召回内容追加在本轮上下文。
- 设计讨论区分决定比较意义的条件和可交给 AI 建议的运行参数。用户委托时可以补齐重复次数、重采样次数和种子，`spec.rationale` 记录建议值的取舍。用户明确要求保存时才草拟提案。模型建议值不能写成已确认事实。条件齐全但未通过参数检查的模型提案在持久化前返回具体问题，可在当前轮修正。卡片发起的「讨论这份方案」沿用只读对话的工具限制。
- 结果卡发起的只读讨论在消息首行标明「本轮只讨论已有结果。」并在第二行指定一到两次运行。模型读取选中运行的已核对汇总。在图上明确选点时，第三行指定横轴位置，服务端只提供该点按方法标明的读数。当前轮禁用工具调用和自动记录学习记忆，保留原模型工具列表以维持前缀。普通讨论按用户意图继续使用现有提案和审批流程。
- `0023_research_experiments` 新增 `research_experiments` 保存提案版本，执行绑定现有 Repro 计划及审批，结果来自经协议和日志哈希核对的测量。受控执行的支持范围见 [本地复现实验](MO_Repro.md)。

- 开题两种模式均组合 `reproduction-workbench@1`。`repro.prepare/list_runs/inspect/start/recover` 经 facade 调用 `ProposalReproService`，归属从可信对话上下文注入，模型不得传 `notebook_id`。准备使用持久调用 ID 去重；开始/恢复绑定 `plan_version` 与 `plan_hash`。三项写操作先出 Agent 审批卡，计划批准仍使用原 Repro 接口。工具展示投影增加可空 `repro_run_id`，只从成功的 `repro.*` 结果中提取合法运行 ID。`repro-run:` 证据在生成回答时重新核查日志，详见 [MO_Repro](MO_Repro.md)。

## 5. 数据与状态

2026-11-16：`GET /api/proposals/{cid}/brief` 读取研究简报；`POST /brief/refresh` 从已有摘要、资料、用户笔记及可核查运行整理六节，不调用模型、不执行实验；`PATCH /brief` 提交 `{base_version, sections}`，节内容为 null 时恢复自动内容。`ResearchBriefService` 复用开题 JSON 的 `brief` 与追加事件保存版本，原开题写入保留该字段。刷新保留人工编辑，读取时重新核对已关联的运行证据，失效则提示并撤下自动实测结论。结果含 Markdown 导出文本，暂无 PDF 导出。

主业务 SQLite 表：

- `tasks`
- `plans`
- `repo_cards`
- `evidence_items`
- `comparisons`
- `reproducibility_reports`
- `reports`
- `node_events`
- `research_artifacts`
- `report_snapshots`
- `report_ledger_claims` / `report_ledger_links`：证据账本只存论断和链接的哈希与 id，链接带立场和判定来源，不存句子原文或证据原文。
- `report_quality_evaluations`
- `report_feedback`
- `research_generation_operations`

当前 durable control 与 Agent 表（已实现，见 `storage/tables.py`、`agent_tables.py`）：

- `conversations`
- `conversation_messages`
- `conversation_events`
- `agent_turns`
- `agent_tool_calls`
- `agent_approvals`
- `execution_leases` / `pending_interrupts`
- `report_generation_operations` / `report_generation_stages`
- `report_section_seeds`（旧报告兼容）
- `execution_boundaries`、`execution_start_intents`、`report_budget_grants`、`report_call_reservations`、`report_transport_ledger`、`report_recovery_requests`、`report_regeneration_plans`、`report_operation_reconciliation_audits`
- 仓库摄取与论文：`repo_ingest_records`、`paper_records`、`paper_cards`、`paper_scout_results`、`mechanism_explainers`
- 笔记本（`agent_tables.py`，迁移 `0006`–`0009`）：`notebook_sources`、`notebook_source_chunks`、`notebook_notes`、`notebook_settings`、`learning_preferences`（全局单行默认视角）、`notebook_concept_mastery`、`notebook_learning_sessions`、`notebook_learning_events`。`0009_lens_preferences` 给 `notebook_settings` 增加 `revision`，给引导学习会话增加 `preference_snapshot`，并新建 `learning_preferences`。升级不改写已有 settings JSON、消息、笔记或掌握度。

运行时存储：

- PlanMode checkpoint：`CHECKPOINT_DB_PATH`，thread id 形如 `{task_id}:v{version}`。
- ExecuteMode checkpoint：`EXECUTE_CHECKPOINT_DB_PATH`，thread id 形如 `exec:{task_id}`。
- Chroma：`CHROMA_INDEX_DIR/{task_id}`。
- paper-qa：`PAPER_INDEX_DIR/{task_id}`。
- sandbox：`SANDBOX_WORKDIR_BASE/{task_id}/{repo_slug}`。

P2 durability requirements:

- 进程内 `_running`、`_pending_interrupt` 或 ExecuteContext registry 只能作为缓存，不得作为状态真相源。
- pending approval、resume token、run ownership/lease、last event sequence 和 tool call idempotency 必须持久化。
- 应用启动时执行 reconciliation：识别失效 lease、恢复可恢复任务、保留等待用户状态，并避免重复副作用。
- conversation message/tool call/event 顺序必须由服务端 sequence 保证，SSE 支持 `since` 断线续传。

历史删除必须：

- 显式删除所有主业务表中对应 `task_id` 行。
- 删除 Plan/Execute checkpoint thread。
- 清理 task 级索引/沙箱目录，并做路径边界校验。
- 禁止删除 `EXECUTING` 任务，直到未来实现取消执行。

## 6. Workflow 规范

Plan graph 当前路径：

```text
task_intake -> repo_discovery -> plan_builder -> approval_gate(interrupt)
```

`repo_discovery` 六拍（只读 GitHub 公开元数据，不克隆）：

```text
goal + repo_urls
  → 正则抽取 GitHub URL / owner/repo
  → LLM DiscoveryBrief（意图 + 著名仓召回 + 最多 3 条补漏查询）
  → resolve_repo / search_by_name 落实召回（解析失败丢弃；自动发现仍受 min stars）
  → adapter.search(fill_in_queries)（stars:>=REPO_DISCOVERY_MIN_STARS，默认 200）
  → URL 去重、同名去镜像、丢掉名为 .github 的仓
  → 结构过滤（contents + languages；user_seed 豁免；API 失败则保留）
  → LLM keep/drop 重排（user_seed 与 RAG builtins 不删）
  → 合并 seed / builtins，截断 max_candidates
  → PlanMode 用户勾选后才克隆（R-001）
```

Execute graph 当前核心节点：

```text
repo_ingest -> code_understanding -> paper_research -> reproducibility_analysis -> comparison_builder -> sandbox_runner -> report_writer
```

实现要求：

- PlanMode 中 RepoDiscovery 只取 GitHub 元数据，不克隆；流程为点名抽取 → DiscoveryBrief → 召回解析 → 补漏搜索 → 去镜像/结构过滤 → keep/drop 重排，再由用户勾选。
- 执行前必须检查模型 key、profile 能力、git 可用性。
- 节点开始、运行、等待用户、完成、失败都要通过 `EventBus`/`NodeEvent` 留痕。
- `repo_ingest` 与 `code_understanding` 之间没有固定边。摄取节点返回 `Command` 时按该命令前进或自跳转；返回普通字典时才进入代码理解。自跳转期间不把摄取发布成整段已完成。执行图在流式更新后如果读不到检查点，只记一次失败，不再无保护地读第二次。
- `waiting_user` 必须提供 `next_action`，让前端能解释为什么暂停。
- 节点重复执行时优先从 DB 重建 state 或检查既有产物，避免重复副作用。

### 6.1 M13 durable workflow 当前实现（已完成）

- `execution_leases` 是运行归属真相源；获取/续租使用 SQLite 原子 CAS，只允许当前 owner 或已过期 lease 成功。启动 reconciliation 不抢未过期 owner，而是在 expiry 后延迟重试；heartbeat 丢失会取消旧 runner。
- `pending_interrupts` 持久化 `reason`, `required_action`, `risk`, `task_id`, `node`, `kind`, `status`, `idempotency_key`, `created_at`, `resolved_at` 和可空的 `approval_scope`。对象在等待状态发布前与中断一起保存；状态为 `requested -> waiting_user -> resume_pending -> resolved`。步骤 approve/reject 用 `WHERE status=waiting_user` 条件更新选出唯一赢家，拒绝、后继重规划边界与 task `FAILED` 同事务提交。执行恢复前再核对实际对象，变化时停止并要求重新规划，不执行未审阅的新对象。
- 旧聊天工具 `execution_manage.resolve_step_approval` 的参数不包含可审阅的完整对象与指纹，因此批准返回 `STEP_APPROVAL_SCOPE_REQUIRED`，引导用户到工作流审阅；不自动替用户填入最新授权身份。拒绝仍兼容。新计划批准之后仍须单独执行，新高风险对象另行审批。
- 进程内 `_running` / `_pending_interrupt` 仅保留为本地缓存；审批、恢复和重启判断不得依赖它们。
- 执行中 replan 在当前节点完成后 cooperative pause，写入 durable `replan_gate` interrupt，再进入 `REPLANNING -> WAITING_USER_APPROVAL`；批准新计划显式经过 `PLAN_APPROVED` 后恢复 `EXECUTING`，从 checkpoint 继续且不重跑已完成节点。
- startup reconciliation 会修复 `REQUESTED` interrupt/缺失 waiting event，以及 replan approval 多次持久化之间留下的 `WAITING_USER_APPROVAL`/`PLAN_APPROVED + RESUME_PENDING` 中间态。
- `report_writer` 在图内同步完成报告持久化并写入 `report_id`；只有报告存在才允许 `EXECUTING -> REPORT_DRAFT`。原图外 background report 不再承担完成语义。
- report node 使用按 `task_id + plan_version` 唯一的 durable generation operation；旧进程留下的模糊 RUNNING/NEEDS_REVIEW 且无最终 report 时禁止自动重调付费模型，需通过显式 replan 产生新版本恢复。已落库报告可对账 operation 并复用，GET 保持只读；模型逐阶段结果缓存、ReportSnapshot 版本和 artifact-first pipeline 仍归 M14。
- M14 在同一 durable `report_writer` 边界内 claim operation，内存构建/校验/渲染/评估，再以单事务提交六个 artifacts、snapshot、evaluation 和 completed operation；失败 rollback 后以短事务标记 `needs_review`，模糊付费重试继续阻断。
- 根目录 `pytest.ini` 只收集 MO 测试并启用 asyncio auto mode，注册 `unit`/`integration`/`slow`/`live_model` 标记（前三者由 conftest 按目录和 `tests/slow_tests.txt` 自动标记）。全量离线回归默认在 GitHub CI 运行，本地只跑受影响的用例和必要的 Windows 专项，详见 [测试上下文](MO_Backend_Testing.md) §1。默认测试保持离线；当前 reader-ready live-model lane 仅在显式批准后运行，完整中文报告、定向 depth 再生成与幂等复用的真实验收仍待成功跑通，不得沿用旧版 `2 passed` 记录。

### 6.2 P2 Agent runtime 边界

```text
ConversationService
  -> SkillRouter / SkillRuntime
  -> AgentToolRegistry
  -> Task/Plan/Execution/Research/Report Services
```

规则：

- Skill 文件只描述意图识别、步骤、允许工具、成功/失败/停止条件和回复组织；不得包含 secret 或直接数据库代码。
- Tool schema 使用 Pydantic，输入和 `AgentToolResult` 输出都校验；工具粒度围绕领域动作，不暴露底层 CRUD。
- read-only tool 可以直接返回；mutating/high-risk tool 先经过当前任务状态机和 R-004 gate。
- Tool call 保存 skill/version/tool/version、sanitized arguments、result summary、evidence_ids、latency、approval 和 error code。
- Agent assistant claim 仍遵守 R-003；纯导航/澄清性文本可不创建研究 claim，但不得伪造事实。
- Agent 只通过服务层创建/推进固定任务；PlanMode 与任务 graph 继续是任务执行真相源。
- 前端动效与欢迎页 Canvas/WebGL 均为纯展示层，不得改变 conversation/task 状态、代替 SSE/API 确认，或根据动画完成时机乐观推进审批与工作流。

当前实现（2026-10-21）：`ConversationService -> AgentTurnRuntime -> SkillCatalog ->
AgentToolRegistry -> AgentDomainServiceFacade` 是唯一调用链。
- 7 个 skill（`agents/skills/catalog.py`）和 28 个 tool（`agents/tools/domain_tools.py`）都是 version `1`。另有一个中性工具 `agent.switch_skill`，用于切换 skill。
- 每 turn 有 6 次有效调用预算（`agents/guards.py`）。重复调用和失误不占这 6 次，但有单独的防护。
- 工具结果进入模型上下文前按 `result_budget.py` 截断，每个工具有自己的超时。
- `risk="high"` 的工具（以及最终强推荐）先持久化 approval 并进入 `waiting_user`。批准后用 tool-call CAS 领取执行权，重复相同的决策不会重复产生副作用。领取前若该轮持久化的关注视角非空且无法识别，恢复直接失败为 `PREFERENCE_SNAPSHOT_UNSUPPORTED`，不执行工具、不调用模型，批准或拒绝决定保持原样。缺失或空快照仍按旧的 balanced 兼容，不回填。已经在执行且结果未知的调用不会被改写成未执行。无意见的拒绝仍直接结束，不解析视角。
- 助手正文只保留唯一一份响应信封解开后的 content 和 claims。嵌套或围栏包住的那一份一起恢复；互相冲突、内外元数据不一致，或无法归类的信封变成安全澄清，不走长文本放行，也不挑最后一份。答案里的 JSON 示例原样保留。工具调用只来自供应商回合，不从正文 JSON 导入。声明复现成功却没有 `source_type=run_log` 的证据时，在把 claim 改成 pending 之前失败为 `RUN_LOG_REQUIRED`，最终回复和中途草稿都不保存这句成功正文，也不继续执行附带工具。没有复现标志的 pending 缺口仍可展示。
- 拒绝会结束本 turn，带评论的拒绝会让下一步据此调整。审批暂停之后的其余调用得到 NOT_EXECUTED 结果。
- `source_read.*`、`learning.*` 的 `notebook_id` 从可信上下文注入。
- `task_manage.create_task` 成功后，facade 调用 `PlanService.ensure_generation(origin="agent")`。`plan_manage.get_plan` 在没有计划时返回 `plan_generation` 状态，不报错。模型由 ModelGateway 按配方 ID
（`agent.select_skill` / `agent.turn_fast` / `agent.turn_thinking`）调用，Agent 层不声明
provider、profile、model name、base URL 或 key。

M16-B 交互可靠性补强（2026-07-14）：ModelGateway 只按异常类型生成稳定安全码，不读取或持久化供应商异常文本。`MODEL_CONFIG_INVALID`、`MODEL_AUTH_FAILED`、`MODEL_REQUEST_INVALID`、`MODEL_NOT_FOUND` 为不可自动重试类别；`MODEL_TIMEOUT`、`MODEL_UPSTREAM_UNAVAILABLE` 与通用瞬态失败沿用有界重试；畸形文本、tool call 或 skill selection 返回 `MODEL_RESPONSE_INVALID`。日志只记录安全码、attempt 与 profile ID。`AgentTurnRuntime` 持久化安全码并生成白名单 failure presentation；配置缺失不再让 turn 留在 `running`。`GatewayAgentModelClient.select_skill` 必须校验模型返回的 skill/version 确实存在于本次目录，live integration lane 不得覆写该生产选择路径。经 R-004 批准的单次生产 selection probe 已在无重试、无 tool 条件下返回目录内 `evidence-qa@1`；完整 live tool/approval lane 仍需独立验收。

### 6.3 M14 研究产物与报告服务（已完成）

Report V3 已按下列职责拆分；`report_service` 只保留 workflow/legacy 兼容与任务状态推进入口：

```text
ResearchContextService
ArtifactBuilderRegistry
ClaimEvidenceValidator
ReportNarrativeRenderer
ReportQualityGate
ReportSnapshotRepository
ResearchReportOrchestrationService
ResearchReportRegenerationService
ReportV3CompatibilityMapper
```

当前契约：

- `ResearchArtifact` 至少包含 `id/task_id/type/version/payload/evidence_ids/provenance/created_at/supersedes_id`。
- deterministic validator 先于 narrative render/LLM judge；关键 gate 失败时保持 `REVIEW_REQUIRED` 或等价阻塞态。
- legacy `REPORT_SECTION_KEYS`/`ReportSectionSeed` 仅作迁移读取或兼容渲染，禁止继续扩展为第二套领域模型。
- 重生成默认针对单 artifact/section；只有研究上下文根本变化才全量重建。
- 报告 GET 仍严格无副作用，生成/再生成/确认均用显式 POST 和版本化写入。
- 六类 typed payload 为 `ResearchBrief`、`ResearchLandscape`、`EvidenceMap`、`MethodAssessment`、`ExperimentPlan`、`DecisionMemo`；artifact 版本 append-only，并保存 authoring source、source fingerprint、模型 profile provenance、evidence、时间和 supersedes 链。
- `ClaimEvidenceValidator` 先检查完整 artifact set、claim/evidence、task 归属、模型 inference 标签、run log、实验 falsification criteria 与 snapshot 引用；blocking issue 不能被 aggregate score 覆盖。
- `ReportQualityGate("deterministic-v1")` 持久化问题覆盖、claim/evidence、跨源综合、矛盾/不确定性、行动性、source/provenance 六个维度及原因和 issue codes。
- Model enhancement fallback 除 provenance warning 外还写入非阻塞 `MODEL_ENHANCEMENT_FAILED` quality issue；deterministic artifact 仍可审阅。
- `ReportNarrativeRenderer` 纯函数渲染八个规范 section；Markdown/legacy `Report` 是 snapshot/evaluation 的单向投影，不回写 artifact。
- artifact/section regeneration 先保存 feedback 和 idempotency operation，只新增目标 artifact 版本。目标、对象或根约束变化返回 `RESEARCH_REPLAN_REQUIRED` 并回到 PlanMode，不直接重写报告。`FULL_REGENERATION_REQUIRED` 只表示研究契约不变时需要整份报告重建。风格类 `repetition` 只重写目标章节，其余章节保持上一版原文；比较主张的 `accuracy` 会重建方法评估并重查方法比较、结论和决策路径。
- 新 operation 的读者契约由 `REPORT_READER_CONTRACT_MODE` 控制，默认 `legacy`。模式写在 `report_generation_operations.reader_contract_version`，恢复读这条记录，不改读当前设置。还没有绑定的历史行按 legacy 读取，恢复不会把当前环境写进该行，也不会把旧的 `needs_review` 改成已解决。`shadow` 和 `v2` 在同一次生成里编译支持目录并调用共享解析器；`shadow` 不因此多调模型，也不把快照标成 `reader-support-v2`，快照只记录脱敏的支持差异计数。句子检查按绑定位置核对本句，不把同章其他句子的数字算进结构句。生产草稿的 claim id 在 `claim_anchors` 上，按位置连到该章 packet 里的 `support_id` 后再校验；没有连上的非结构句记为 `ASSERTION_KIND_MISMATCH`。标题和教学示例上的 `TEACHING` 句是结构标题，生产绑定和句子契约都不要求证据锚点；标题里的数字、比较，以及“已经验证”“已复现”这类完成措辞仍会被拦住。V2 写作包把 `selected_support_entries` 投影成章节锚点目录，grounding 使用同一套写作包。`v2` 在结构无效或需要用户决定时不调用大纲，成功的快照写入 `support_manifest` 与 `reader-support-v2`。确认读取这份冻结目录。数值由 `extract_numeric_observations` 提取一次，V1 与 V2 共用；V2 只追加 `NumericSupportBinding`。规范身份是 `canonical_support_id`：唯一 claim 别名可解析，重复别名、目录外或任务外引用、以及内容哈希变化都拒绝。发布门禁只看当前候选；字段以 `drafts.` 开头的旧稿问题仍可审计，不再阻断。`v2` 在大纲之前建齐八章 packet；缺包时大纲和章节调用都是 0，不回落到 V1 packet。空的 v2 packet（没有选中支持，或锚点目录为空，或 `write_disposition` 为 `block`）在大纲和章节发送前被同一谓词拒绝，公开结果是补资料或 replan，不向模型索要 claim。方法比较的 owner claim 由确定性 builder 按已校验比较单元生成：claim id 稳定于 task、已批准规范仓库 URL 和 criterion，内容哈希另随评估文本变化。静态评估是需复核的 inference，不是实测胜负；无有效分数证据、错仓证据、重复维度、把静态分数说成准确率或胜者、以及 run_log 都不会套用这条静态规则，而是显式 pending。条件选型来自 DecisionMemo proposal，用途是 planned_action，并引用比较支持与决策条件，不会给每条比较 claim 加 selection。空的 v2 packet 仍在发送前被拒绝。八章可写性共用同一 requirement registry：`write` 只在必要用途被实际满足时给出，`bounded_gap` 必须带可引用的冻结缺口（缺失、影响、下一步）和非空锚点目录，否则仍是 `block`。没有 run log 时 EvidenceMap 写入 `RUN_LOG_MISSING`，这不等于资料全部缺失；真正的 run log 会清掉该 code。方法选择模板的 `method_comparison.selection` 用途是 `planned_action`。执行时限只算 scope，不能单独满足问题章；仓库名出现在无关来源里不算对象覆盖，批准对象未按结构化 URL 和 criterion 覆盖时记 `APPROVED_OBJECT_COVERAGE_GAP`。
- 普通执行、报告恢复和启动对账共用同一套上下文登记和清理。报告失败后的批准停在 `PLAN_APPROVED`，显式 execute 才恢复该阶段；同一次批准只消费一次。再次失败保持 `WAITING_USER_APPROVAL`。已经完成的同一次 operation 不追加第二份快照。读不到的检查点副本不会自动恢复，也不改原任务状态。
- 报告收尾由 `close_report_operations` 在一次提交里同时更新 `research_generation_operations` 与 `report_generation_operations`，不另建第三张可变 operation 表。终态是 `completed`、`needs_review` 或 `failed`，并写下 `completed_at`。`completed` 要求这次 operation 引用本任务已提交的 snapshot，且没有 `waiting_user` 或 `requested` 的报告恢复；同一次提交只把仍是 `resume_pending` 的报告恢复标成已消费。`needs_review` 与 `failed` 不挂 snapshot，也不消费 `resume_pending`。缺读者行时插入 `owner_id=reader-pipeline`，`reader_contract_version` 保持空，不把当前 `REPORT_READER_CONTRACT_MODE` 写进历史行。错误摘要只留安全码或经脱敏的短句。已完成且快照仍在的行不能降级，也不能换成另一份 snapshot。已完成但引用的 snapshot 读不到时，研究行不再保持 `completed`：读者已是 `failed` 则两行记 `failed`，否则记 `needs_review`，且不新开恢复中断。`generate_for_workflow` 在复用产物或构建前对这条 operation 抛 `GenerationOperationAmbiguous`；指纹仍匹配且快照行仍在时仍返回该快照。`needs_review` 与 `failed` 不走这条例外，已批准的重试仍可领取新的 running operation。启动看到该终态后不把该 `EXECUTING` 任务再排进执行，并经 `REPLANNING` 放到 `WAITING_USER_APPROVAL`。`report_writer` 的完成或等待事件只从这次持久结果推导：没有被引用的 snapshot 不能记完成，也不能把任务收成报告草稿；等待事件写安全原因和下一步，不写 operation key。仍在 `running` 且没有恢复中断时，事件保持进行中，不把任务标成失败或完成。启动对账只修有证据的历史 `running` 投影，并追加 `report_operation_reconciliation_audits`；别的进程仍持有未过期 lease 时不修。已批准但尚未执行的恢复保持 `PLAN_APPROVED` 与 `resume_pending`，重启不调度执行。最新报告 operation 已是 `needs_review` 或 `failed`、且没有恢复中断时，重启不把该 `EXECUTING` 任务再排进执行，也不进入 `generate_for_workflow`。它补上缺失的等待事件，并经 `REPLANNING` 把任务放到 `WAITING_USER_APPROVAL`。另一次执行仍要新的批准。别的进程持有未过期 lease 时不改这个任务。`GET /api/tasks/{task_id}/report/progress` 只读，不迁移、不修库、不发模型；进度上的 `allowed_actions` 与 `requires_unknown_charge_ack` 来自同一恢复分类。空支持、证据不足、格式失败、未知结果和额度用尽保持不同动作。
- 执行中的 Replan 批准停在 `PLAN_APPROVED`。`/execute` 写入 start intent 后才调度；没有 start intent 的重启只保持等待。范围变化后的恢复会按最新计划重算目标、仓库和禁用节点，并从最早失效节点重跑；没有已批准计划时继续等待。`report_writer` 在可恢复的生成失败上打开 `REPORT_RECOVERY`。启动对账只在任务已是 `EXECUTING` 且存在 start intent 时续跑该边界；没有检查点时留下可恢复中断，不把它当成成功。`REPORT_RECOVERY` 用带 kind 的中断恢复报告边界，不复用步骤批准的 `approved: true`。
- 付费阶段在调用前占用 `report_call_reservations`。未知结果不自动重发。已经证明请求未发出时记为 `MODEL_RETRYABLE_FAILURE`，下一次生成可以再调用；预检或契约失败打开恢复时不记成 `MODEL_OUTCOME_UNKNOWN`，因此不要求确认重复扣费。阶段身份不含事件时间、重试日志和密钥。收到的非法正文记为 `response_recorded`；超时这种已发送但没有正文的结果记为 `unknown`，网关不再自动重发，版本变化也不授权新的付费调用。每次真实传输写入 `report_transport_ledger`，同一问题指纹和修复策略只允许一次局部修复。旧阶段行的 `output_validation_status` 升级后保持 NULL。
- 研究指纹默认是 `ReportContext.source_fingerprint()` 的第 2 版消费者白名单，结果仍是 `sha256:`。白名单包含目标、已批准计划的研究内容、证据的内容/归属/强度、RepoCard 研究内容、comparison 与 reproducibility 的研究内容，以及实际参与写作的 seed 内容。seed 的 id 和写入时间不单独构成指纹；来源日期这类研究内容仍参与哈希。`execution_summary` 排除事件数量、完成/失败节点、状态播报和写入时间，去重后的报告节点噪声也不进入这份 seed。显式 `version=1` 才读取旧的时间戳载荷；未知版本拒绝。生产重试不调用 `source_fingerprint(version=1)`。最新六类产物只有同一个已存 provenance 指纹，且该复合 `artifact_source_fingerprint` 下已有完成的 `section_write` 时，已存指纹等于当前第 2 版时直接复用。不一致时，若构建时记下的第 2 版 `research_consumer_payload` 仍在，则只有它等于当前 `research_consumer_payload(version=2)` 才复用，并用 `find_by_input_fingerprint` 接回原 operation。这份载荷就是第 2 版哈希的白名单：任务目标与对象、已批准计划里除 `created_at` 和步骤状态以外的研究内容、证据的归属与强度、RepoCard 研究内容、comparison 与 reproducibility 里除 `generated_at` 以外的内容，以及写作 seed 的研究内容。上述任一字段变化都会新建产物，不复用已完成章节，也不接回旧 operation。seed 或 execution summary 写入时间变化而白名单字段不变时仍复用。没有记下这份载荷的旧行不回填，也不改旧快照；简报问题仍等于 `task.goal`、计划存在时目标仍等于 `[plan.task_summary]`、证据 id 仍一致、且每条 `source-{id}` 论断仍等于当前 `quote_or_summary` 时，只改写入时间仍复用完成章节。这些已记录字段变化则不复用。当前第 2 版指纹只盖新 operation 和新产物。已有快照和原 stage key 保持原值。`needs_review` 与 unknown 行保留。模块级 `source_fingerprint(payload)` 仍只哈希调用方给出的对象，供 start intent 使用。已存的 `sha256:`、快照和原 stage key 不回写。
- 阶段缓存只有 `stage_identity` 一个算法。`stage_cache_key` 哈希实际发送的 prompt 文本，外加 mode、schema、builder、policy、validator、prompt、recipe、profile 的非秘密语义配置。Grounding 按实际发送拆开：每批最多 4 章，单章 anchor 超过 12 再切开；每一批和每一个 anchor slice 的缓存输入就是该次 `sent_prompt_text`。大纲修复每次只带一个 blocking code，缓存输入使用这一次发送所用的大纲；同一轮里前一个 code 已应用的大纲进入下一次发送。只有一批或一个 code 时仍是一次阶段。没有 `grounding_send_payloads` 的调用仍按整份 payload 记一次。只改同一个 profile id 的温度或模型名会使该阶段失效。输入缩成当前章大纲时，发出的 prompt 也是这段文本。`attempt` 不进入内容键。命中完成行不申请 grant，也不释放 unknown。
- 内容身份和 `attempt_number` 分开。`uq_report_generation_stage_input` 含 `attempt_number`，同一稳定输入可以追加一次已批准尝试；失败或 `needs_review` 行保留。已经证明未发出的同一尝试重新打开该行再调用，不删除 `needs_review` 或 unknown 行。历史 stage 按发送前的输入指纹读取，不回写原 key。成功复用按内容身份读取已完成行。同一批准尝试并发只有一个赢家。`upgrade_sqlite_stage_attempt_identity` 在副本上重建唯一约束，不改历史指纹。`read_stored_input_fingerprint` 按显式版本 1 或 2 读已存值。新发送前，该 operation 上尚未绑定的 unknown 预约和传输行记到上一条 start intent 的 grant，不记到当前 grant，也不改变 request state。后一份 grant 要占同一个逻辑调用时追加自己的 logical reservation，不覆盖旧 grant 的行。失败章只消耗新批准的额度。
- 已批准的报告发送额度是 `report_budget_grants` 里的一行，不是新的任务状态。它保存 task、plan version、research fingerprint、interrupt、唯一的 `source_request_id`、mode，以及 `max_logical_calls`、`max_transport_attempts`、`max_wall_seconds`、`activated_at`、`deadline_at`、`acknowledge_unknown` 和 status。批准内容写在 grant 和恢复决定里，不能只剩 `payload_hash`。同一 `source_request_id` 即使清单指纹变了也继续原来的额度，不会再发一份满额；新的显式批准可以再增加一份有界 grant。重复的幂等键返回原决定，不增加调用；同一个键配不同正文是冲突。批准只落库，不启动墙钟，也不发模型。只有 execute 真正被接受时才把 grant 标成 active，并写入绝对 deadline；拒绝的 execute 不写 `activated_at` / `deadline_at`，也不启动模型。之后被接受的 execute 从那次接受开始算 deadline。已经 active 的 deadline 不会被同一次幂等执行延长。`execution_start_intents.approved_budget_id` 绑定这份 grant。`generate()` 按这次执行最新 start intent 上的这份 id 占位，不取该任务最新的 `status='active'` 行。再生成绑定在退出前改用计划上的 grant；更紧的恢复额度在它仍是绑定 grant 时继续当上限。别的 grant 过期不会挡住一份仍有时间的绑定 grant。绑定的 grant 自己过期则不发送。表缺失、查询失败，或最新 intent 没有 grant，都不发送。没有已批准计划的 full 再生成不发送，也不用新的 operation key 把计数清掉。没有 grant 就不发送。之后每次发送，包括新进程，都从 SQLite 读取 deadline。`reserve_transport` 在 provider 发送前用 `BEGIN IMMEDIATE` 占位；拒绝时记 `not_sent` 并抛 `ReportBudgetExceeded`，这是 `BUDGET_EXHAUSTED`，不是 `MODEL_OUTCOME_UNKNOWN`。零预算不发送。两个线程不能同时拿走最后一个名额。未知结果不释放名额；已经证实的 `not_sent` 返还且重复返还不再多还一次。模型失败、取消和落库失败保留额度。网关每次真正发出前先执行既有 guard，再占 grant；observer 只记录这次尝试，不能提前 return 跳过 guard。没有进入报告 grant 范围的 Agent 或其它非报告调用不会被强行套上这份许可。章节写作里，空响应、输出上限、schema 无效和 anchor repair 共用一个问题指纹和 `section-local-repair`，并写入传输账本；anchor 修复失败后不再另发一次 rewrite。同一问题最多一次本地修复。恢复批准和 section、artifact、full 再生成使用同一套 grant。新的 operation key 不会把该 grant 的计数清零。
- 同一次失败保存为一个 `GenerationFailure`：公开码、类别、阶段、章节、attempt、`request_state`、`retry_action`，以及安全子码、schema 位置、问题指纹、`logical_call_id`、transport attempt 和是否已用过本地修复。`ReaderReportStageError`、批量写作结果和 `ReaderReportPipelineError` 携带同一对象。没有对象时按该逻辑调用的全部传输账本重建；账本不能判断则是 `UNKNOWN_LEGACY`，不从异常文本推断。阶段表和 `execution_boundaries` 各有可空 `failure_data` JSON。边界是审批快照，并记录 `stage_id`，不是第二套分类器。快照可以包含响应是否到达、`finish_reason` 和 token 用量，不包含原始正文、供应商原文、密钥或绝对路径。后一次 `unknown` 不能被更早的 `response_recorded` 盖住。收到响应后的存储或内部不变量失败保持 `response_recorded` 和 `operator_review`，不伪装成格式错误。`retryable=True` 不能单独写成 `not_sent`。`approve_retry` 和 `choose_bounded_report` 在未知费用时都必须确认可能的重复扣费。恢复清单指纹包含阶段、章节、输入、问题指纹和策略；新的失败替换中断后，旧指纹不能批准。报告恢复读取该逻辑调用的传输账本；显式的发送前失败码保持 `not_sent` 且不付费重试，不会变成 `UNKNOWN_LEGACY`。收到的 HTTP 错误（含 rate limit 和 provider 错误）在传输行、预约和 `failure_data` 上都是 `response_recorded`；只有无法确定是否发出或是否返回时才是 `unknown`。后一次 `ReportBudgetExceeded` 跟着该逻辑调用的账本：已经记成 `unknown` 或 `response_recorded` 的调用不会被改写成 `not_sent`；任何一次 `unknown` 都让这次调用保持 `unknown`，再次发送仍要确认；收到的响应保持 `response_recorded`；更晚的 `unknown` 不会被更早的 `response_recorded` 盖住。发送前的拒绝仍是 `not_sent`。真实预算拒绝的子码保持 `BUDGET_EXHAUSTED`，`boundary_failure_code` 保留这个子码；公开 `GenerationFailure.code` 仍可以是 `GENERATION_INTERNAL_ERROR`。传输行、失败对象和 operation 预约使用同一个 request state。anchor repair 与章节写作一样，空正文只再试一次本地修复；真实 HTTP 重试仍各算一次传输。
- v2 章节写作使用共享证据包。模型写出的真实句子，包括标成 structural 的数字句，交给 `validate_bindings`；大纲里除覆盖缺口以外的支持问题会在写作前拦住。
- confirm 会按指定 snapshot 重载其精确 artifact 引用并重新运行 deterministic gate。未知 `reader_contract_version`、legacy fallback 和 blocked snapshot 不可确认。没有冻结摘录的历史证据进入 `unresolved_references`，不回填当前正文。
- generation error summary 在持久化前脱敏并限制为 1000 字符，避免错误处理本身破坏 `needs_review` durable 状态。
- M16 已接入 ResearchArtifacts、版本/质量/定向再生成 UI；继续复用既有 API，不创建第二套前端状态。

#### S5 T14 产物再生成计划的独立版本绑定

- 前端产物入口依次调用创建计划、批准计划、产物再生成；预览与批准均不执行模型。计划创建的 `base_version` 是报告快照版本，产物目标另传 `artifact_base_version`，响应保留 `base_snapshot_version` 与 `base_artifact_version`。执行请求的 `base_version` 仍是产物版本，两者不能因数字恰好相同而混用。
- 产物计划记录明确的 owner 与重建产物，并按实际全报告渲染范围列出八个改写章节及服务端预算。执行核对目标、两个基础版本、反馈与分类、计划指纹、owner 和影响范围。带入缺少产物版本绑定的旧产物计划会被拒绝，需重新预览和批准；其余目标类型保持原有可选字段兼容。
- 成功的幂等重放先复用原结果，再考虑最新版本与新领取；因此响应丢失后，用户使用原 key 和原正文核对不会因版本已推进而创建另一版。批准请求重放不能把已领取或完成计划重置为 approved。原有额度、未知费用确认和历史不可变规则继续有效。T15章节入口同样先复用成功回执，再检查最新版本；首次执行核对章节、反馈/分类、基础版本与批准计划的完整范围。V2完成回执仍核对原基础快照和原批准身份，缺失或更换身份会被拒绝；只读重放不领取新额度、不调用生成器。旧非产物计划仅兼容新增可选artifact_base_version字段缺省时的原始payload hash，不放宽其他字段绑定。

### 6.4 读者报告工作流与精确证据索引

- 2026-10-04 最终门禁补丁：`ReaderReportValidator.validate` 接收按章 `support_packets`；V2 锚点通过同一唯一身份解析与 catalog 投影，逐项核对当前任务、证据内容 hash、label/relationship、章节选择范围；语义检查读取完整 support 文本，legacy/shadow 路径保持旧接口。数字提取区分 `family-1` 与数量，并识别紧邻中文的数字；V2 数值可由当前句绑定的计划限制或评分支持，但必须满足值/单位一致及当前草稿完整逐绑定 grounding，不能用全章节的任意同值数字放行。跨语言新增否定仍阻断；已存在否定的翻译只对精确单个 V2 支持行开放复审，不能借其他来源片段的否定词。
- 最终阻断后有单次 `section_final_validation_regeneration` / `grounding_review_final_repair`；修改后的版本重新做真实确定性验证，未通过不生成 reader-ready 快照。旧必需限制段不得删除，历史 UNIT_NOT_AUTHORIZED / 用途失败反馈在恢复时前置。最终本地校验失败携带 evidence 分类且无在途请求；旧 UNKNOWN_LEGACY 仅在显式恢复 POST 中按完成校验、完整已解决传输及预占记录对账，保留原失败，GET 不对账、不改状态。
- 2026-10-05：上述 V2 最终修复后复审采用内部 `indexed-bindings-v1`。每个审查项包含服务器编号、精确句子/kind、当前绑定及同句所有绑定；模型结果按 `review_index` 核对并重排，禁止通过数组位置猜测归属。缺失、重复或未知编号不形成支持证明，unsupported 或不完整结果不得标 pass/消除问题。按完整句子证据组分批，超大单组在发送前拒绝；prompt 只包含实际引用的完整支持行及证据，保留用途/标签/来源。附加系统指令经 prompt loader 后仍保留，缓存文本与实际发送一致。此前付费阶段与 legacy/shadow 协议维持兼容；新协议指纹变化必须重新审查，不复用旧最终判断冒充验证。
- 追加纠正依次为 `section_final_feedback_regeneration` → `grounding_review_final_feedback` → `deterministic_validation_final_feedback`，仍阻断才进入单次 `section_final_precise_regeneration` → `grounding_review_final_precise` → `deterministic_validation_final_precise`；每级均有持久输入指纹与预算记录，禁止无限自动重试。feedback 去除冗长证据 ID 串，保留坐标和具体理由；语义复审允许忠实翻译但不允许新增实体、数量、否定、范围或因果。
- precise 使用内部 `PreciseRevisionDirective` 携带逐句纠正和冻结 research_landscape 的 ID/name 映射。写作去重 evidence 正文、保留完整 SupportEntry 与引用身份，后续复审仍取完整绑定证据；公共用户修订契约不变。`report.section_repair` / `report.grounding_precise` 为 THINKING/HIGH 配方，通过现有角色配置选模型。确定性门禁继续要求精确当前绑定复审；“非常”和 -based/less ideal 的语言归一化不能放行新增主张。
- precise 恢复遇到持久 `UNIT_NOT_AUTHORIZED` 时，根据现有可选单元规则逐项标注 required，显式保留 project_implication / misconception_correction 等已有坐标；不扩大允许删除范围。旧阶段预占的 128 上限在绑定审批 grant 后按当前 grant 计数，无 grant 仍按 operation 总计；实际付费额度仍由发送前的持久预算门禁跨 operation 统一约束，历史 usage 与未知请求防重发规则保留。
- precise 后仍有阻断时，最多三轮 `final_sentence_correction`：选当前逐绑定驳回和最终门禁位置，每轮最多 16 句，仅允许既有 `sentence_edits` 文本补丁，保留 kind、锚点及句子边界。驳回须匹配当前句和绑定，缓存包含全部当前章节指纹。真实支持策略通过后，只对改动章节执行 `grounding_review_final_sentences`，合并未改章节的精确复审，最后执行 `deterministic_validation_final_sentences`；后续轮用于修复新复审暴露的位置，三轮后仍失败则保留中断，不降级为发布。对应 prompt 为 `sentence_correction.v1.md`，复用现有两条精确修复配方。
- 最终关系语义检查可读取该 SupportEntry 对应的冻结版图实体名，须核对任务、artifact id/version、关系 pointer、原文/value_hash 与实体 ID 唯一性；只展开当前关系两端。已批准范围的否定分句须原样来自自身 constraint，不能借用无关证据的否定；数值/实体/完成断言和当前逐绑定复审约束保留。
- 最后文本复审的 `frozen-plan-v1` 输入把本句授权的计划文本、origin、allowed_uses 和待审限制放到对应句旁；原始引用和完整证据保留。proposal 审查计划条件的忠实性，不能把待检验条件视为已完成事实，也不能删除条件或升级成无条件推荐。
- 历史证据索引兼容既有顶层 `evidence` 摘录，并直接读取生产 V2 `support_manifest.packets` 中的完整冻结证据。逐项核对 task 与 evidence ref hash，跨包冲突拒绝；历史 URI、强度、时间和摘要来自冻结内容，当前证据改动或删除不覆盖历史。缺失来源保留 unresolved，GET 不修写快照。烟测成功必须额外检查同任务、同版本、同快照的证据索引：items 非空且 unresolved 为空，不能仅凭任务 evidence 列表非空通过。

- 2026-10-03 恢复补丁：V2 章节 catalog 的 prompt 投影含 `allowed_uses`。写作后及编辑后的普通支持用途冲突，分别进入 `section_support_regeneration` / `section_post_edit_support_regeneration`，仅修复错误的 typed sentence locations 一次，仍受持久预算约束；伪造完成实验、静态证据冒充运行结果、结构句隐藏事实仍直接阻断。候选先按冻结 packet / catalog 校验，再将授权位置的正文、kind 和全部 anchors 原子合并并重绑 hash，未授权位置不变。句子门禁按当前句而非整段检查，全部锚点都参与；明确的未来成功标准不等于已完成实验。失败保存准确章节、坐标与输出契约分类。
- 2026-10-03 历史 END 检查点：仅在已有报告恢复批准与显式执行意图的路径中，若 checkpoint 有任务数据但 `next=()`，通过 `aupdate_state(..., as_node="comparison_builder")` 新建持久 report_writer 待执行节点再续跑；不重做上游节点。单纯对 END 发送 resume 会无动作，临时 goto 也不能保证新中断留存。正常的 report_writer 中断仍使用原 resume 路径。
- V2 compact JSON 物化保留非标题字段的语义类型，不能按 limitation / project_implication 等字段名覆盖模型的合法来源归因；legacy 转换保持兼容。恢复执行只在 SQL 审批与匹配的显式执行意图同时成立时重开两张 operation；进度隐藏已消费的旧恢复审批。修订反馈区分 source-only 与 assertion / planned_action 等用途；source-only 反馈附被拒文本及原引用来源主题，仍由冻结证据包校验，不能靠换类型扩张证据结论。
- 标题同样是可授权的修订单元，参与坐标映射、指纹及文本/元数据原子更新。生产适配允许删除全部旧坐标均获授权的可选教学示例或后续问题字段；必需内容删除、坐标有歧义的部分删除仍拒绝，不能靠丢失正文通过修订。
- 2026-10-04 预算兼容计数：旧操作级阶段上限不再把 `logical:*` 元数据与同一请求的阶段预占重复计算，也不计 `not_sent`；grant 的逻辑/传输额度仍在请求前独立检查。若预算在预占之前拒绝，只能凭持久化的发送前预算失败和无已收费/未知传输的双重证据重开 stage，随后仍重走预算门禁。
- 2026-10-03 烟测补丁：恢复执行成功后重新读状态。独立读取 `/artifacts` 的六类 type/id/version，与 snapshot 引用集合规范化比较；恢复审批指纹、叙事内容指纹不是相同口径，不能直接比较，也不能用快照指纹与自己比较代替版本核对。生成通过且有授权时，草稿先显式 POST `generate-report` 进入审阅，再按 snapshot version POST `confirm-report`，最后 POST `export` 保存会话目录的 `report.md`。确认/导出失败非零退出。一个会话成功恢复后再遇新中断停止，后续须调查并核定剩余额度；重启不会自动发放另一份完整预算。离线通过不代表 live 整链通过，见 `docs/maintenance/2026-10-03-report-smoke-repair.md`。

- `ResearchArtifact`/`ReportSnapshot` 仍是唯一持久化真相源；读者文章、Markdown 与 schema 1.0 兼容报告是单向投影。渲染或编辑不得反向改写 artifact、claim、evidence 或任务状态。
- 长耗时报告通过 `GET /api/tasks/{task_id}/report/progress` 暴露安全进度投影。阶段、当前章节和百分比只能来自已持久化的 `ResearchGenerationOperation` / `ReportGenerationStage`；动态剩余时间必须返回区间，样本不足时返回空，不得伪造精确倒计时。最新质量评估仍有阻断问题，或最新快照 `reader_ready` 为假时，完成态百分比最高为 99，并写入 `blocker_reason`。本次 operation 没有引用已提交 snapshot，或仍有未解决的报告恢复时，进度不是完成，百分比低于 100。`needs_review` 与 `failed` 同样低于 100。这次 GET 不修两张操作表，也不补事件。实验计划的再生成阶段显示“正在修复实验计划”。恢复等待返回 `next_action`：证据类失败是补研究或有限报告，`OPERATOR_REVIEW` 要求新输入，未知费用要求确认后批准，且批准本身不开始执行。重复的证据或人工复核问题带上 `required_input`。响应不得暴露 operation key、profile ID、提示词、绝对路径或密钥。GET 不写快照、评估或任务状态。烟测会话不是任务真相：`SmokeSession` 把事件追加到调用方指定的 `output/smoke-remediation/<smoke_session_id>/events.jsonl`，再原子替换 `session.json`；中部损坏、任务不一致或未知付费结果停止自动续记，不把恢复额度清零。脚本 `scripts/smoke_live_image_framework.py` 在没有已有授权时拒绝真实运行。`--authorize-live` 的普通字符串也不发请求、不自动同意未知费用。`run_smoke_driver` 只在结构化 `SmokeAuthorization` 下走任务 API。已有 `task_id` 的续跑不重新生成计划，不重复创建，也不再 POST `/plan`、`/approve-plan` 或第一次空 JSON execute。第一次 `task_id` 为空时仍创建、计划、批准并 execute 一次。计划批准不是 200 时不调用第一次 execute；该次 execute 仍可以是空 JSON。随后在 `PLANNING`、`PLAN_APPROVED` 或 `EXECUTING` 且报告未通过、限额未触发时继续跟随。同一观察在时钟不动时最多两次，不睡眠。一次断线不立刻退出码 3；API 连续失败满 60 分钟或任务预算用尽才是退出码 3。本轮计时从这次调用的起点累计，不从 `last_substantive_at` 补记空闲。授权字段和已批准仓库写入 `SmokeSessionState`，旧文件缺字段时保持默认。`report_recovery` 只在已授权且中断未见过时 POST；非 200 不记恢复，422 非 0 退出。200 且带 `execution_context` 时再 POST execute，正文包含 `idempotency_key`、`interrupt_id`、`expected_plan_version` 和 `expected_input_fingerprint`。只有这次 execute 返回 200 才 `record_recovery`。缺上下文、execute 不是 200 或调用返回 None 时不记录，该中断可以再试，并以非 0 退出。同一组澄清不重复提交。含 `unknown` 的错误指纹对账后退出码 4，不降低计数。完成判据来自任务、卡片、比较、快照、证据、进度和质量，不读业务库。节点事件游标是 `task_event_seq`，请求 `GET /api/tasks/{id}/events?since=<task_event_seq>`，超时 1 秒；它和烟测日志 `last_seq` 分开。只有 JSON `events` 里更高的 `seq` 推进 `task_event_seq`，SSE、超时或没有 `json()` 不改游标并继续。不读 SQLite。本地 ledger ref 仍指向 issues 账本。CLI 用 `authorize --issued-by <name>` 逐项确认后，以环境变量 `MO_SMOKE_AUTH_KEY` 签名写入 `<root>/authorizations/<nonce>.json`（密钥不入库、不进文件、不打印）。`run --authorization <file>` 先校验签名、时限和一次性 nonce，失败打印错误码并退出 2，且不发请求；通过后先把 nonce 写入 `<root>/used-nonces.txt`，再用 `httpx.AsyncClient` 调用 `run_smoke_driver`。驱动入口不接收指定任务，所以 `task_scope` 不是 `new` 时退出 2 且不消费 nonce。`--authorize-live` 的普通字符串仍拒绝。第一次真实运行需要用户另行批准。RPT-016 仍是 open。
- durable 流程按“研究包准备 → 大纲 → 章节证据包 → 章节叙事 → grounding 复审 → pedagogy 复审 → editor 定稿 → deterministic gate → snapshot 持久化”推进。大纲、章节和复审结果按输入指纹记录完成状态；重启、resume 和定向再生成复用已完成付费阶段，只有变更的依赖边界重新运行。跨来源 factual 句按同一 typed location 的 evidence group 逐子句核验；有界修复只合并服务器授权的句子坐标，最终 grounding 只重审变更章节并复用未变章节的精确判断。
- 七条读者报告配方为 `report.outline`、`report.section`、`report.grounding`、`report.pedagogy`、`report.editor`，以及最终精确纠正专用的 `report.section_repair`、`report.grounding_precise`。业务只报配方 ID；角色槽决定实际 profile id（provenance 仍记 profile id，不记角色名）。长配方 timeout 120s、`max_tokens` 16k～32k。
- `REPORT_NARRATIVE_CONCURRENCY` 控制章节叙事最大并发，默认 `3`（1–8）；`REPORT_OUTLINE_MAX_ATTEMPTS` 控制大纲候选总尝试数（含第一次），默认 `3`（1–3）。短调用超时仍用 `MODEL_CALL_TIMEOUT_SECONDS`（默认 30s）；长配方自带 120s。
- `REPORT_EVIDENCE_GATE_MODE` 默认 `enforce`（P1-19）：账本裁决发布档位，坐标类问题不再阻断，真实性硬阻断不变；enforce 下 grounding 重写格式不合格时逐章回退到评审前草稿（`GROUNDING_REGENERATION_SKIPPED`）。`shadow` 为调试/回滚：旧门禁裁决，叙事快照写入后在同一事务记录证据账本，并记一行 `REPORT_EVIDENCE_LEDGER` 日志（只有计数、档位和 id）；`legacy` 不写。失败只记 `REPORT_EVIDENCE_LEDGER_SKIPPED`，快照照常。
- `REPORT_CLAIM_STANCE_JUDGE` 默认 `llm`（P1-18 提交 4，2026-10-11 真实验证后启用；`grounding` 为零费用回退）：在快照写入前多跑一次付费阶段 `claim_stance_check`（配方 `report.claim_stance`，最多 `REPORT_CLAIM_STANCE_MAX_PAIRS` 对，默认 64）；失败只记 `CLAIM_STANCE_SKIPPED` 并保留 grounding 结论。`REPORT_METHOD_COMPARISON_TABLE` 默认 `on`（P1-22 提交 4）。
- `GET /api/tasks/{task_id}/report/versions/{version}/evidence-index` 只读取指定 snapshot 的精确 artifact/evidence 引用，返回稳定读者编号、来源摘要、claim/section、`support | contradiction | gap` 关系和后续版本提示。它和指定版本 report GET 都不得创建 artifact、snapshot、quality evaluation、operation、feedback 或修改 task。
- reader validation/quality gate 的稳定关键 code 包括 `RESEARCH_OBJECT_MISMATCH`、`NARRATIVE_SECTION_MISSING`、`NARRATIVE_CLAIM_ANCHOR_INVALID`、`NUMERIC_SOURCE_CONTEXT_MISSING`、`STATIC_EVIDENCE_PRESENTED_AS_RUNTIME`、`PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED`、`CONCLUSION_STATUS_MISMATCH`、`INTERNAL_ID_LEAKED`、`REPORT_LANGUAGE_MISMATCH`、`GROUNDING_CRITICAL_UNRESOLVED`、`NARRATIVE_GENERATION_INCOMPLETE`、`EDITOR_UNAPPROVED_CLAIM`；教学复审另使用 `CORE_TERM_UNEXPLAINED`、`MECHANISM_EXPLANATION_SHALLOW`、`REPEATED_BOILERPLATE` 等非阻塞 code。
- V2 有已授权句子坐标时，章节修订只调用一次 `apply_v2_production_revision`，再进入 `apply_section_revision`，返回前重新绑定 `sentence_content_hash` 与 `section_draft_fingerprint`。legacy 与 shadow 仍用 `_apply_bounded_section_revision`。V2 没有支持目录时拒绝为 `UNIT_NOT_AUTHORIZED`，不改走旧合并。教学示例和后续问题是可选单位，删除后用 `split_narrative_sentence_spans` 重排下一句的位置；导语、段落和局限不能删，拒绝时草稿保持原样。示例、局限和问题句可以改写。正文、绑定和注释一起提交。教学修订只授权点名的段落；缺少段落锚点时保留上一稿，空坐标集合不打开付费阶段。未判断或 `unsupported` 的中文主体置换仍阻断；匹配的 `supported` 判断仍可放行没有数字、拉丁专名、否定或完成冲突的跨语言词面未覆盖。
- 中文语义门禁仍发出 `NARRATIVE_CLAIM_ANCHOR_INVALID`。`_semantic_source_covered` 不会因为句子是中文就判覆盖。来源里没有的数字或数量、来源里没有的专名、否定反转，以及 `已经验证`、`优于`、`复现成功` 和既有完成措辞，即使已有 `supported` 判断也阻断。只有对非中文来源的词面落空、且没有这些确定冲突时，才是跨语言不确定；它仍是阻断复核，除非 `validate()` 收到的 `GroundingReview` 同时满足：`draft_fingerprint` 等于正在校验的这份草稿指纹，且某条 `GroundingBindingAssessment.status` 为 `supported`、`sentence_hash` 等于该句的 `narrative_sentence_hash`。判断缺失、`unsupported` 或指纹不符时维持阻断。不新增模型、翻译词典或表。`RPT-015` 与 `SMOKE-CROSS-LANG` 仍是 open。
- `MO_RUN_LIVE_MODEL_TESTS=1` 仅在用户批准后启用有界真实模型验收。默认回归、夹具评估和离线复审不联网、不扣费；离线复审与真实调用互补，不能把 mock/fixture 通过描述成真实模型通过。

### 6.5 笔记本模式（NotebookLM 式工作区）

- **身份**：笔记本就是 Agent 会话（`services/notebook_service.py`），所有笔记本表都按 `conversation_id` 关联，旧会话不需要迁移。
- **来源摄取**：
  - `services/notebook_ingest.py` 负责网页、PDF、DOCX 和文本的抓取、解析与分块。每一跳重定向都做 SSRF 检查，只放行公网 IP；`NOTEBOOK_URL_TRUST_FAKE_IP` 只在 fake-ip 代理下放行 198.18.0.0/15。另有大小上限和超时。
  - `services/notebook_repo.py` 构建仓库来源：优先复用已有研究任务对该仓的分析（RepoCard、机制解释调用路径、快照文件、论文证据），这条路离线也能用；没有时有界、只读地抓取 GitHub 公开仓库，同样经过 SSRF 防护。分块的 `meta` 带代码位置。
- **上下文与引用**：`build_context_parts` 把上下文拆成稳定部分和每轮检索部分，后者与已展示内容去重。回答和产出用 `[S#.#]` 引用。`notebook.citecheck` 补引用时，引文原文必须出现在被引分块里，否则不挂引用。
- **Studio**（`services/notebook_studio.py`，配方 `notebook.studio`）：
  - 只用当前勾选的来源和仓库树节点生成。笔记状态 `generating` 依次经过 collecting / generating / checking 三个阶段，结束时为 `ready` 或 `failed`。
  - 未知引用标签会被丢掉，没有引用的输出会被标记。
  - 删除生成中的笔记即停止生成，生成任务会干净退出。
  - 术语表和自测由服务端解析成结构化条目（`parse_glossary` / `parse_quiz`）。
- **调用路径**（`services/notebook_callgraph.py`，配方 `notebook.callgraph*`）：
  - 模型为每条路径提出节点和边，服务端逐个节点核对：symbol 要出现在锚定的分块里，行号要落在真实行窗口内。
  - 代码片段由服务端从真实源码截取。核对不上的节点保留为 `inferred`（虚线），不编造位置。
  - 旧笔记（线性 steps 或纯 Markdown）经过同一个校验器转换成链。
  - 已知问题：同一仓库多次生成时，路径条数会在 2 和 3 之间波动。
- **引导学习**（`services/notebook_guided.py`，配方 `notebook.tutor*`）：阶段由代码控制，模型只填当前阶段的 JSON 内容。开始时冻结 `preference_snapshot`，PLAN、TEACH、CHECK、GRADE、HINT、REVEAL、ASIDE 都用这一份。`restart` 只放弃当前会话，不自动开新会话；下一次 `start` 才复制当时的笔记本视角。掌握度不随视角或放弃会话而删除。第三次答错，或用户点「直接告诉我」，进入 revealed 并给出补救讲解；「我懂了，跳过」直接前进。掌握度写入 `notebook_concept_mastery`（`services/notebook_mastery.py`），与闪卡、自测共用。真实先修关系优先于视角，视角不重排步骤。
- **论文来源**（`services/notebook_paper.py`）：下载走共享缓存与 SSRF 防护（`fetch_bytes`），`parse_pdf_pages` 保留页码；标题识别会拒绝公式行、页眉页脚（≥3 页重复的行）和乱序编号。向量在 `<paper_index_dir>/nbvec/<source_id>.npy`（`adapters/embeddings/paper_embedder.py`）。`MO_PAPER_TREE=1` 时 `runtime._paper_focus` 先调 `notebook.papertree` 选章节，`focus_groups` 按章节返回分块，`build_context_parts(focus=list[list[str]])` 在各章节间轮流取最优块。评测脚本与结果见 MO_Tech §1.2。
- **发现来源**（`services/notebook_discover.py`）：`DiscoverService.start/run`，仓库与论文并行，失败的源写入 `notes`；后台任务不持有 DB 连接等待模型。
- **Agent 回答信封**（`agents/model_protocol.py`）：模型先写正文再附 ```json 信封时也能解析（`{"content":` 候选 + `raw_decode` 兜底），不会把原始 JSON 漏给用户。没有运行日志证据却带 `claims_reproduction_success` 时直接清掉该标记，不把整条回答降为待核实。
- **引用语义核对**（`services/citation_faithfulness.py`）：抽取带 `[S#.#]` 的句子（句号后的标签归前一句），按风险排序最多核对 16 句；结果写 `meta.faithfulness`。
- **会话与等待**：笔记本路由和引导学习任务在 `await` 模型时不持有池化的 DB 连接。新增路由也要遵守这一点。

### 6.6 计划生成状态与幂等（`services/plan_generation.py`）

- 每个任务在进程内只有一个 `PlanGenerationRun`：
  - `run_or_join`：`PlanService.generate` 的同步路径，用于 `POST /plan`。已有运行时等它结束并返回同一份计划，最多等 300 秒，超时抛 `PlanGenerationTimeout`。
  - `start_in_background`：供 Agent 建任务后和 `POST /plan-generation` 使用，每个任务最多启动一次。
  - `snapshot`：返回 running / succeeded / failed / idle。
- `PlanService.generation_status` 把 registry 状态和 plans 表合起来，返回 `ready | running | failed | idle`。`ensure_generation` 只在任务处于 PLANNING/REPLANNING、没有计划且没有运行时才启动，进入运行后会再检查一次。Agent 调用时传 `retry_failed=False`，不会自动重试失败的运行。
- registry 刻意只放在内存里：API 重启后不会出现假的 running，没有计划的任务读作 `idle`，由计划页触发一次 ensure。
- 新增任何会建任务的入口时，要么同步调用 `generate`，要么调用 `ensure_generation`，不要直接调用计划图。测试见 `tests/integration/test_plan_generation_start.py`、`test_agent_task_bridge.py`。

### 6.7 报告提示缓存与重生成预算

- **共享前缀**：`reader_report_prompts.shared_report_prefix` / `with_shared_prefix`。同一次报告生成的所有阶段，第一条 system 消息都相同：`SHARED_PREAMBLE` 加 `<research_dossier>`，档案是大纲上下文的 JSON，键序稳定，证据按创建顺序排列。阶段自己的提示放在第二条 system 消息。阶段输入里出现完整档案时，替换成 `@research_dossier` 引用。
  - 档案超过 `MAX_SHARED_DOSSIER_CHARS`（180 000 字符）或序列化失败时，退回旧布局。
  - `REPORT_SHARED_PREFIX=false` 时整体退回旧布局。
  - 阶段缓存身份只按阶段请求本身计算，不受前缀影响。
  - 测试：`tests/unit/test_report_prompt_cache_layout.py`。
- **重生成预算**：`report_regeneration_plan.regeneration_budget(rewrite_sections, full=...)` 计算逻辑调用数 = 固定次数 + 2 × 章节数，上限 48。固定次数整份为 8，单章为 5；整份按报告的全部章节数计。传输次数为 2 × 逻辑调用数，上限 96。墙钟时间为 240 + 120 × 章节数秒，上限 1800 秒。对话中批准的单章重写同样会落一条重生成计划和预算（`tests/unit/test_chat_regeneration_plan.py`）。
- **账户错误**：余额不足（HTTP 402）和 key 无效属于单独的一类不可重试失败：直接失败并给出中文的下一步提示，不自动重试。

## 7. Adapter 规范

### RepoDiscovery

- 联网调研的控制台输出走适配器里的编码隔离。日志写失败会留下脱敏诊断，不会把已经返回的研究再调用一次。抓到 0 个可引用页面时，证据是缺口，结论上限是证据不足，不把摘要写成充分文献。有来源的页面仍按原来的可引用证据保存。报告进度 GET 只读这些状态：早期摄取子阶段被后续索引覆盖、没有可引用页面、批准仓库还没到齐。它不改摄取记录、证据或比较。2026-09-27 的框架离线验收确认了这三项，但没有把离线结果写成真实三仓报告通过。
- 批准了两个及以上仓库时，比较只在这些仓库都有卡片后继续。少一仓时节点停在等待，返回 `needs_replan`，不把比较标成跳过。只批准一个仓库时仍跳过比较。
- 克隆截止时间是 worker 超时和可选 `REPO_INGEST_APPROVED_CLONE_SECONDS` 里更小的一个。不设置后者时只用 worker 超时。索引批准秒数单独计算，不缩短克隆额度。已完成的 index/card/publish 不会把没有完成记录的 ingest/select/split/embed 改成 completed；读取时把它们显示为被后续输出覆盖。坏索引查询返回 `REPO_INDEX_DAMAGED`，旧发布指针保留。
- `GitHubSearchAdapter` 只读 GitHub 公开元数据（Search / repos / contents / languages），不克隆、不 gitingest。
- 发现编排为六拍：抽取用户点名 → 一次 LLM 产出 `DiscoveryBrief`（意图/召回/最多 3 条补漏查询）→ `resolve_repo` / `search_by_name` 落实召回 → 关键词补漏搜索（`stars:>=REPO_DISCOVERY_MIN_STARS`，默认 200）→ 同名去镜像与根目录结构过滤 → LLM keep/drop 重排。
- `DiscoveredBy`：`github_search` | `user_seed` | `model_recall`。模型不得编造 `owner/repo`；GitHub 解析失败的召回项丢弃。
- 用户 seed URL 豁免星级门槛与结构过滤；keep/drop 不得删除 seed / RAG 内置三件套 URL。
- 结构 API 失败保留该仓；Brief JSON 失败回退为 goal 截断当查询；重排非法 JSON 或 `keep=true` 全 1.0 回退 stars 且不删除。
- `GITHUB_TOKEN` 可选，必须脱敏。
- `REPO_DISCOVERY_ENABLED=false` 只关闭外部自动发现；当前 RAG 主题仍会合并内置候选，其 stars 为静态样例值，不是实时 API 证据。显式种子并不关闭补漏搜索，任务 `allow_web_search` 不控制此 PlanMode 分支。
- `max_candidates` 会保留所有 selected/user_seed 项，可超过上限；最终任务选择仍限制为 1–5。内置 RAG 候选的业务特例不能推广为通用检索事实。
- 失败应降级为候选为空/提示，不硬中断 PlanMode。候选仍须 PlanMode 用户勾选后才克隆（R-001 / F-015）。

### RepoIngest

- `GitingestAdapter` 返回 `RepoDigest(summary, tree, content, source_uri)`。
- 必须支持 exclude/include pattern、体积上限、token 脱敏。
- `REPO_INGEST_MAX_BYTES` 控制 digest 内容字节，不是 Git clone 总下载量的硬限制；失败可能降级为轻量内容，报告应保留证据不足的边界。
- A timeout or a size limit does not start a second ingest, and a transient error retries at most once inside the same deadline.
- `REPO_INGEST_CLONE_TIMEOUT_SECONDS` 默认 150，范围 30～600。摄取前用它替换 gitingest 导入时写死的 60 秒克隆等待，同一次 Git 命令也使用这个上限。它应小于 `REPO_INGEST_WORKER_TIMEOUT_SECONDS`（默认 180）。父进程仍按 worker 预算结束子进程。克隆超时不会自动再克隆。
- Windows 下临时设置 `GIT_SSL_BACKEND=openssl`、`GIT_LFS_SKIP_SMUDGE=1` 后必须恢复环境。
- 未确认字段在 RepoCard/报告中标 `inference` 或 `pending`。
- v2 记录在 `repo_ingest_records`。完成标记是同一事务里的 `published_collection` 和 `card_id`，不是“有一行 RepoCard”。快照在任务 Chroma 目录的 `repo_ingest/snapshots/`。同一 task 和 plan version 上已完成的快照会直接装载，不再次 ingest。`tiered` 只把 `select_index_content` 选中的路径写入索引。`tiered` is the quota selector, `tiered-v1` is the previous selector, and `full` is still the default. `full`、成功的 `tiered` 选择和完整回退共用 `repo_ingest_records.budget` 上的每仓 `BudgetGrant`（schema_version 1，范围是 task、plan、canonical source 与 attempt）：传给选择器的 `approved_seconds` 是该仓基础额度加本仓批准增量，`elapsed_seconds` 只累加单调时钟差值。一次批准只补本仓重新算出的缺口，不会变成节点级无限布尔值；拒绝不加额度也不发布。建卡 `needs_review` 在批准后调用 `approve_card_retry` 再请求一次，未批准不会自动重试。生产节点始终把 Git 摄取交给 worker 客户端，不在父进程改 Git 环境。The worker child receives a whitelist environment, not a copy of the parent, and this is not evidence that a secret was exposed. `ISOLATED_WORKER_ENABLED` 仍是 false，只表示没有额外的环境开关；它不表示生产走进程内摄取。执行中断后由新的 ExecutionService 从 SQLite checkpointer 继续；未过期的 lease 不会被另一个 runner 抢走。缺本地 ONNX 缓存时报 `EMBEDDING_MODEL_CACHE_MISSING`，不下载。模型请求已发出但输出未落库时为 `needs_review`，批准前不自动再扣费。`build_repo_card` 仍是旧调用的兼容包装；新路径是 `prepare_repo_card` / `infer_repo_card` / `commit_repo_result`。隔离 worker 默认关闭。摄取管道在 clone 返回 `RepoSnapshotHandle` 后按可信 `utf8_bytes` 申请一份所有者 ticket，不再按调用方估计先占 1 字节再扩容；超预算对象独占且不会等自己的 ticket。v2 `build_candidate` 必须带 `ExecutionGuard`，缺 guard、lease 所有者不匹配、租约过期或协作取消时记 `INGEST_EXECUTION_LOST`，缺检查不再当成允许计算。计算批为 32，Chroma 写入批不超过 `min(512, client max)`。已落库的 SelectionManifest 是索引与建卡共用的执行记录，建卡读取该清单而不再重算索引选择。摄取计时按 task、plan、repo 和 attempt 区分，并保存在该记录上。基准的 pipeline 变体调用 v2 candidate 路径，缓存总数不守恒时会被拒绝。a snapshot is saved once per digest, identical cache keys in a batch are embedded once, and leftover files are removed only after a preview that keeps published refs and live leases.

### ModelGateway

- 业务只调用 `complete_recipe` / `complete_recipe_with_tools`，配方 ID 见 `recipes.py`。网关不写 prompt、不解析业务 JSON、不出现「仓库发现」等产品词。
- 供应商翻译在 `vendor.py`：DeepSeek thinking 必须 `extra_body` + `reasoning_effort` 同时发；Kimi k2.6 温度 1.0。JSON 配方若 `finish_reason` 为 length，即使有半截 content 也视为 `output_limit`；json 且 thinking≠off 时网关可再打一次 off。
- PaperQA / gpt-researcher 不走 `complete_recipe`（上游库自己打网），但模型字符串必须从角色槽解析。embedding 不走 `complete()`。PaperQA 仍走 DashScope 多模态 REST。gpt-researcher 的 `EMBEDDING` 由适配器从同一 EMBEDDING 角色槽映射，业务节点不选 provider、模型名或 base URL。

### Paper/Web Research

- `PaperQAAdapter` 从 THINKING 角色槽解析 LLM 字符串、从 EMBEDDING 角色槽（经派生 `default_routes.embedding`）解析向量名片。
- `RepoCard.docs_paths` 是远端仓库内的证据定位符，不是本地文件路径，不得直接传给 PaperQA。PaperQA 只读三类已物化、带来源归属的全文：
  - 用户提供的论文；
  - 论文侦察（`services/papers/`）选出的论文，包括仓库自己的论文（`PAPERQA_SCOUT_ORIGINAL_READ`）；
  - 「补论文证据」时精读的排名靠前的全文（`services/papers/deep_read.py`，开关 `PAPERQA_GAP_DEEP_READ`，篇数 `PAPERQA_GAP_TOP_N`）。
  每段召回写一条证据，包含中文摘要、原文摘录和页码/章节定位。LLM 走 DeepSeek，embedding 走 DashScope `PAPERQA_EMBEDDING_MODEL`。
- 每条 paper/web context 转为 `EvidenceItem`，保留 source/locator。
- `GPTResearcherAdapter` 仅在 `allow_web_search` 允许时使用；`FAST_LLM` 来自 FAST 角色，`SMART_LLM` / `STRATEGIC_LLM` 来自 THINKING 角色。`EMBEDDING` 来自 EMBEDDING 角色槽，写成 gpt-researcher 所读的 `<provider>:<model>`（适配器按 0.15.1 的构造器编写；`requirements.txt` / `constraints.txt` 固定为 0.16.1，本地可能未安装，见 `MO_Backend_Testing.md`）。provider 必须在该安装版 `memory/embeddings.py` 的支持集合里。需要端点却没有 profile base URL 的协议（custom、ollama、azure_openai）在 `conduct_research` 之前返回 `EMBEDDING_PROTOCOL_UNSUPPORTED`，不改用安装包默认模型。业务节点不写 provider、模型名或 base URL。
- 安装版没有结构化失败状态；子查询异常会被上游吞掉。适配器把 `memory.get_embeddings()` 换成 `langchain_core.embeddings.Embeddings` 子类，安装版 `EmbeddingsFilter` 接受该对象。只有这个观察器看到嵌入调用失败时，诊断码才是 `EMBEDDING_REQUEST_FAILED`：已有来源则为 `partial`，来源保留，不调用 `write_report`；零来源是 `failed`，不是 `partial`，也不是 `complete`。来源已返回、`get_research_context()` 为空、且观察器没有失败时，状态是 `partial`，诊断码是 `WEB_RESEARCH_CONTEXT_UNVERIFIED`，这不是嵌入失败。来源和正文都在且观察器没有失败时才是 `complete`，然后调用一次 `write_report`。研究调用不重发。日志编码失败不重发，已完成且有来源的结果仍是 `complete`，并记下 `LOG_ENCODING_FAILED`。角色槽写入的环境变量从 `_swap_env` 到 `_restore_env` 由一把锁串行持有，覆盖 `conduct_research` 与 `write_report`。调用前若 `dashscope` 已在 `sys.modules` 中，则恢复其 `api_key`；仅在调用期间出现的模块把 `api_key` 置为 `None`；从未出现则不动。不记录密钥。
- `paper_research` 对 `partial` 保留页面证据，不把调研正文当成超出这些页面的结论。嵌入失败文案只用于 `EMBEDDING_REQUEST_FAILED`（locator `web_research_embedding_failed`）：“已保留返回的来源，但嵌入未完成，结论不能超过这些来源。”未核实正文使用 locator `web_research_context_unverified` 和“已返回来源，但检索正文未能核实。结论不能超过这些已返回来源。”进度 `literature_note` 同样只在嵌入失败 locator 上使用前一句；`web_research_partial` 来源、旧 locator 或未核实 locator 使用后一句。零页面缺口文案不变，且缺口行优先于两种部分文案。不是每一个 partial 都是嵌入未完成。
- 上游库默认模型配置若需覆盖，必须最终回到 env/profile 驱动；不得把真实 key 写入代码。MO 先前未设置 `EMBEDDING`。安装包默认配置里的模型字符串不是这次 404 的结论。
- 仓库 `TaskVectorStore` 的 embedding 由 `REPO_EMBEDDING_PROVIDER` 决定：`local` 用本地 ONNX MiniLM 缓存（`adapters/embeddings/local_repo_embedding.py`，缺缓存时报 `EMBEDDING_MODEL_CACHE_MISSING`，不会下载）；`cloud` 用 DashScope `REPO_CLOUD_EMBEDDING_MODEL`。检索默认 `search_first`：先做词法召回，再稠密重排。embedding 缓存默认跨任务共享。`MODEL_ROLE_EMBEDDING` 不驱动仓库 Chroma。切换 provider 后维度会变，旧索引要重建，不能直接复用。

### Sandbox

- 默认关闭。
- 命令白名单、限定工作目录、超时、非 shell subprocess。
- 运行日志写入 `EvidenceItem(source_type=run_log)`。
- 无 run log 时只能称 `static_reproducibility_assessment`。

## 8. 后端 DoD

提交后端改动前检查：

- API 有 typed request/response model、正确状态码、错误不泄密。
- 状态迁移走 `ensure_transition` 或明确的冲突错误。
- PlanMode/ExecuteMode 没有绕过审批门控。
- 新增副作用有幂等策略和测试。
- 新增 claim 保留 label 与 evidence 约束。
- 新增上游调用用 mock/fixture 测试，不真实联网/扣费。
- 新增/修改 env 同步 `.env.example`、README 和本文档。
- 新 Agent tool 不直接访问 Repository/Adapter，且记录审计与幂等键。
- 新 ResearchArtifact/ReportSnapshot 有版本、provenance、evidence 与确定性质量 gate。
- 进程重启测试证明 pending approval、任务恢复和 Agent tool call 不会丢失或重复执行。
- 新代码/测试注释只使用 PRD 中定义且语义一致的 F/P/R ID。

## 学习偏好、审批与 Key（2026-10-23，UTC+8）

- `learning_preferences` 单例表（id `global`，revision CAS），字段：lens、level、response_length、chat_mode。迁移 `0010_learning_preference_defaults` 依赖 `0009_lens_preferences`。
  - `0011_message_meta`（原并行分支的 0009）依赖 0010；`0012_notebook_discovery`（原 0010）依赖 0011。integration/1023 合并时改号，保持单一 head。
- `GET/PATCH /api/settings/learning-preferences`（仅本机）。PATCH 至少要有一个字段，不能显式传 null，需带 `expected_revision`。
- 新建笔记本时由 `conversation_service.create` 复制四项全局偏好，已有笔记本不受影响。
- 对话详情返回 `pending_approvals`（全部待审批），`pending_approval` 仍是最后一项，保持兼容。
- GitHub、Semantic Scholar、OpenAlex Key 存在加密 key store 中，优先级高于 .env，调用时读取，提供连接测试。


### 2026-11-14 开题视角与回答排版

开题会话（`kind=proposal`）接受新消息时不冻结笔记本关注视角；Agent 的开题状态上下文也不附加 lens 指令。普通笔记本保留原冻结与重放行为。回答排版指导放在动态尾部：长回答按必要的小标题、并列要点与步骤组织，短回答及用户指定格式优先。复现同样在本轮输入末尾附加此指导；共享 system 前缀不变，历史回复不改写。
