# MO 技术上下文：当前实现总览

> 2026-10-21 按 master 代码核对。给本地编码智能体用的入口文档，产品要求以 `MO_PRD.md` 为准。这里只写代码里已有的东西，不代表真实供应商或整链验收已通过。API 与报告细则在 `MO_Backend.md`，前端细则在 `MO_Frontend.md`，未完成事项在 `../MO_待办清单.md`。

> 2026-11-11 局部校准：本地复现实验、内核开关与迁移链已按当前分支核对，见 [MO_Repro](MO_Repro.md)。其余章节保留各自核对日期，不应把整份文档视作最新验收记录。当前 `kernel/flags.py` 的 `MO_AGENT_KERNEL` 默认 `on`；笔记本旧 `agents/runtime.py` 是可回退路径。

## 1. 产品与两条主流程

MO 帮研究者学懂代码仓库，有两条共享领域服务的产品路径。

### 1.1 固定研究任务（`/tasks/*`）

```text
POST /api/tasks（PLANNING）
  → 计划生成：task_intake → repo_discovery → plan_builder → approval_gate（PlanMode 图）
  → WAITING_USER_CLARIFICATION：POST /clarifications
  → 候选仓库确认：GET/POST /repo-candidates（发现阶段只读 GitHub 元数据，不克隆）
  → WAITING_USER_APPROVAL：POST /approve-plan → PLAN_APPROVED（不会自动执行）
  → POST /execute → EXECUTING：repo_ingest → code_understanding → paper_research
       → reproducibility_analysis → comparison_builder → sandbox_runner → report_writer
  → REPORT_DRAFT → POST /generate-report → REVIEW_REQUIRED → POST /confirm-report → DONE
  （SSE：GET /events?since=N；报告进度：GET /report/progress；可随时 /replan）
```

状态枚举见 `models/enums.py::TaskStatus`。执行中的步骤审批走 `POST /steps/{step_id}/approve`。报告失败后的恢复走 `POST /report/recovery`，然后显式调用 `/execute`。定向重写先 `POST /report/regeneration-plans` 生成计划，再 `…/{plan_id}/approve`。

**计划生成的触发**（`services/plan_generation.py`、`PlanService.generate` / `ensure_generation`）：

- 表单新建任务后，前端调用 `POST /api/tasks/{id}/plan`，同步跑计划图。
- Agent 的 `task_manage.create_task` 被批准后，facade 调用 `ensure_generation(origin="agent")`，在后台启动计划图。
- 计划页先读 `GET /plan`；读到 404 时再读 `GET /plan-generation`，状态有 `ready | running | failed | idle` 四种。状态为 `idle` 时，计划页会调用一次 `POST /plan-generation`（幂等）。超过 30 秒显示“比平时慢”，120 秒后停止转圈，让用户选择重试或继续等（`features/plan/planLoadState.ts`）。
- 每个任务在进程内只有一个 registry 条目。并发调用者会 join 同一次运行（`run_or_join`），已有计划不会被 ensure 重新生成。registry 只在内存里，API 重启后没有计划的任务读作 `idle`。

### 1.2 笔记本 Agent（`/agent/*`）

一个笔记本就是一个 Agent conversation（`notebook_id == conversation_id`），旧会话可以直接当作没有来源的笔记本，不需要迁移。

- **来源**（`notebook_sources` / `notebook_source_chunks`）：类型有 `task | repo | url | text | file | note`，可以按来源勾选是否参与。仓库来源（`services/notebook_repo.py`）优先复用已有研究任务对该仓的分析，没有时做有界的 GitHub 只读抓取。网页和文件来源由 `services/notebook_ingest.py` 抓取和解析，带 SSRF 防护、大小上限和超时。笔记可以转成来源（`/notes/{id}/to-source`）。
- **对话**：`POST /api/conversations/{id}/messages` 启动一轮 Agent，SSE 走 `GET …/events?since=N`。回答用 `[S#.#]` 引用来源，服务端只保留能在被引分块中找到原文的引用。
- **关注视角**：只有 `engineering | balanced | implementation`。全局默认在 `learning_preferences`（没有记录时读作 engineering、revision 0，GET 不写）。新建笔记本在同一次创建事务里复制当时的全局默认。笔记本设置缺 `lens` 时读作 balanced、revision 0。对话在接收消息时把快照写入该轮 continuation；Studio 写在笔记 `meta.preference_snapshot`；引导学习写在 `notebook_learning_sessions.preference_snapshot`。之后改设置只影响新的一轮、新的 Studio 笔记或重新规划。视角说明只加在本轮请求尾部，不进入共享 system、`settings_prompt`、检索 query 或排序权重。空快照按 balanced 生成，历史读取仍是 null；非空但无法识别的快照使该次生成零模型调用并返回 `PREFERENCE_SNAPSHOT_UNSUPPORTED`。已经批准的工具在领取前若该轮快照非空且无法识别，恢复同样失败，不执行工具、不改批准决定。尾句只按来源支持的对象和范围表述保证，不再无条件禁止原子性。
- **Studio 产出**（`services/notebook_studio.py`，`POST /notebooks/{id}/studio`）：共 6 种，分别是 `study_guide` 学习指南、`principles` 核心原理、`call_paths` 调用路径、`glossary` 术语卡片、`faq` 常见问题、`quiz` 代码自测。每种产出存为一条 `origin=studio` 的笔记，经过 collecting → generating → checking 三个阶段，最后变成 `ready` 或 `failed`。删除这条笔记就会停止生成。调用路径由 `services/notebook_callgraph.py` 生成结构化图，每个节点都按被引源码核对，代码片段由服务端从真实行截取，核对不上的节点标成 inferred。
- **术语卡与掌握度**：术语卡可以翻面、只看「再看看」。闪卡、自测和引导学习共用 `notebook_concept_mastery`（`services/notebook_mastery.py`）。
- **引导学习**（`services/notebook_guided.py`）：由代码控制的阶段机，流程为 planning → ready → teaching → checking → answered / revealed → … → done。模型只填当前阶段的内容（JSON，每条讲解都要带 `[S#.#]`）。数据存在 `notebook_learning_sessions` / `notebook_learning_events`。
- **导出**：单条笔记或全部笔记可导出 docx（`services/docx_writer.py`）。
- **从笔记本发起研究任务**：Agent 调 `task_manage.create_task`，经审批卡批准后建任务并自动开始计划生成，之后在 `/tasks/*` 继续。
- **论文来源**（`services/notebook_paper.py`，`kind=paper`）：arXiv / DOI / PDF 链接经 SSRF 防护下载，按页解析；每个分块带 `page`、`heading`、`paper_key`，引用 chip 显示 `S1.63·p8`。分块 0 是 ≤1.5k 字的导读（标题、作者、摘要、带页码的章节目录），放在前缀的稳定部分。召回为词法 `rank_chunks` 与 multilingual-e5 向量 RRF 融合，论文与代码分配额。拿不到全文的 arXiv 论文只加摘要并标「仅摘要」（Q10 A）。不写入任务台账（Q11 A）。PaperQA 不进对话主路径，以后作为深读工具再接（Q9 C）。
- **目录树检索（可选，`MO_PAPER_TREE=1`，默认关）**：每篇论文存一棵章节树（PageIndex 式：标题、页码范围、分块范围、要点）。开启后每轮先用一次快模型调用（配方 `notebook.papertree`）选章节，再在选中章节里按混合排序轮流取块，最多 8 块。2026-10-23 实测（HNSW + Faiss 两篇，16 道人工标注章节的问题）：命中 RAG 12/16 vs 树 16/16；上下文中的金标分块 33 vs 65（上下文总块数 217 vs 220）。代价：每问中位数多 996 ms、约 2060 输入 token。默认仍为 RAG，长论文、跨章节问题建议开启。
- **发现来源**（`services/notebook_discover.py`，`POST /notebooks/{id}/discover`，表 `notebook_discovery_runs`，迁移 0012）：输入学习目标，并行搜 GitHub 仓库与论文库（arXiv / Semantic Scholar / OpenAlex / Crossref），快模型重排并给出角色标签和理由。结果只留在弹窗里，不写进对话前缀；勾选后经 `POST /{id}/sources/batch` 一次加入。不出审批卡（Q12 A，只读元数据）。「已在笔记本」在读取时按当前来源重新计算。入口有两个：来源栏按钮，以及最新回答下的「打开发现来源」（Q13 B，用问题预填，不新增工具）。未分析过的 GitHub 仓库直接在线读取（Q14 A）。论文库限流时弹窗显示「部分论文库暂时不可用」。
- **引用可信度（P1）**：P1-1 待核实的说法在气泡里可见（`conversation_messages.meta`，迁移 0011）；P1-2 删除来源后 S 序号不复用，旧引用冻结标题、页码，显示「来源已删除」（`GET /{id}/deleted-sources`）；P1-3 长对话只带最新的历史窗口；P1-4 Studio 产出对被引句子做一次语义核对（`services/citation_faithfulness.py`，配方 `notebook.faithcheck`，`MO_FAITH_CHECK=0` 可关），不支持的句子标「待核实」并在笔记顶部提示。
- 设置页的关注视角可以保存，并且只作为之后新建笔记本的默认；全局水平、回答长度和导师模式仍只读。

### 1.3 本地复现实验（`/repro`）

来源预览与快照导入 → 静态环境预检 → `awaiting_approval` → 批准变为 `approved` → 显式执行。目标绑定来源、解释器、命令与验证条件；额外安装/下载仍单独审批。`repro/service.py` 编排现有 kernel，`repro/persistence.py` 保存详情、报告与执行权。历史 GET 不补生成，不能确认命令状态时拒绝自动重跑。README 成功仅表示“示例已验证”。接口、支持范围与已知边界见 [MO_Repro](MO_Repro.md)。

结构化实验设计由 `services/experiment_design.py` 检查，复用开题 state JSON、ResearchArtifact 负载和 Repro 计划。设计检查与固定命令验收分别保存。执行规模、失败重试和恢复尝试沿用 Repro checkpoint 与 lease。恢复计划保留来源和前一尝试链接，重新批准并显式执行。

### 1.4 交互式研究开题（`/proposals`）

自由讨论从已有题目进入，复用对话、来源和引用校验。当前研究摘要保存在开题 JSON 状态。人工编辑、字段固定、AI 建议和撤销按修订号处理，旧五阶段模式继续读写。入口为 `routers/proposals.py`、`services/proposal_service.py` 与 `services/research_draft.py`。

提案由 `services/research_experiments.py` 关联研究版本，使用受审阅的老虎机和置信区间覆盖率实验。准备固定源与评估协议，复用 Repro 计划、批准、执行权、恢复和证据。已核查测量回到原讨论。`memory/research.py` 从现有记忆和概念记录提供本项目的辅导偏好和学习线索。详见 [后端接口](MO_Backend.md#44-交互式研究开题ir-01ir-08) 与 [执行边界](MO_Repro.md)。

开题还可组合 `reproduction-workbench@1` 技能调用通用仓库复现。`services/proposal_repro.py` 校验会话归属并复用 Repro 的准备、查询、开始和恢复；计划仍在工作台批准，开始独立审批。结果以重新核查日志的 `repro-run:` 引用返回讨论。详见 [MO_Repro](MO_Repro.md)。

2026-11-16：通用复现的自动目标发现扩展到 README 带参数脚本/模块、输出段落和仓库 pytest/unittest 断言；静态依赖未知改为环境准备条件。`repro/source_analysis.py` 负责有界导入追踪，`test_validation.py` 负责最小测试选择；验收和历史读取同时保护测试摘要所用 stderr 证据。没有新增执行器或安装器。

## 2. 技术栈

研究简报由 `services/research_brief.py` 汇集既有资料和实验记录，复用开题 JSON/事件存储。`ResearchBriefPanel` 在开题内提供编辑、更新和 Markdown 导出，自动内容与人工修改分别保留，无新增数据库表。

| 层 | 当前实现 | 入口 |
|---|---|---|
| 后端 | Python 3.13、FastAPI、Pydantic 2 / SQLModel；依赖锁在 `apps/api/constraints.txt` | `apps/api/requirements.txt`、`mo_api/main.py` |
| 工作流 | LangGraph + SQLite checkpoint | `workflows/graph.py`、`execute_graph.py` |
| 存储 | SQLite（WAL）主库 + Alembic 迁移，Chroma 仓库索引，PaperQA 论文索引 | `storage/` |
| 模型 | ModelGateway + LiteLLM：角色槽 → profile → 配方 → 供应商翻译 | `adapters/model_gateway/` |
| 上游 | gitingest、paper-qa、gpt-researcher（可选）、论文源（arXiv / Crossref / OpenAlex / Semantic Scholar）、受控 subprocess | `adapters/` |
| 前端 | React 19、TypeScript、Vite 8、React Router 7、TanStack Query 5、Zustand、Tailwind 4、Radix、`@xyflow/react` + elkjs、mermaid、motion | `apps/web/package.json` |
| 视觉 | Material 3 + NotebookLM（钴蓝 `#2F4FD0`），欢迎页单独使用 Three/R3F | `src/styles/m3.css`、`features/welcome` |

## 3. 目录地图

后端路径相对 `apps/api/mo_api/`，前端路径相对 `apps/web/src/`。

| 目录 | 内容 |
|---|---|
| `routers/` | HTTP 层：`tasks`、`plans`（含 plan-generation、repo-candidates、approve/replan/execute）、`events`、`artifacts`、`report`、`decisions`、`comparison`、`repos_evidence`、`research`、`conversations`、`notebooks`、`settings`（API Key）、`models`、`meta`、`demo` |
| `services/` | 业务编排。任务：`task_service`、`plan_service`、`plan_generation`、`execution_service`、`state_machine`。Agent：`conversation_service`、`agent_research_facade`、`agent_approval_details`。笔记本：`notebook_service` / `_ingest` / `_repo` / `_studio` / `_callgraph` / `_guided` / `_mastery` / `notebook_lens` / `learning_preferences`。报告：`slot_report`、`write_first`、`reader_report_*`、`report_*`、`report_regeneration_plan`。论文：`papers/`。机制解释：`mechanism/`。密钥：`api_key_store`、`api_key_probe` |
| `agents/` | `runtime.py`（AgentTurnRuntime）、`skills/catalog.py`（7 个 skill）、`tools/domain_tools.py`（28 个工具）+ `registry.py` + `result_budget.py`、`policy.py`（审批判定）、`guards.py`（每轮 6 次有效调用预算、重复/失误防护） |
| `workflows/` | 计划图 `graph.py`、执行图 `execute_graph.py`、节点在 `nodes/` |
| `adapters/` | `model_gateway/`、`repo_discovery/`、`repo_ingest/`（worker 子进程）、`embeddings/`、`paper_research/`（PaperQA、gpt-researcher、research worker）、`paper_sources/`、`sandbox/` |
| `storage/` | `tables.py`、`agent_tables.py`、`repo_ingest_tables.py`、`repro_memory_tables.py`、各 repository、`alembic/versions/0001…0023`、`migrate.py` |
| `repro/` | 来源 `sources`、环境 `planner/probe/profiles/environment`、目标 `contracts`、执行 `service/tools/lifecycle`、证据 `verification/compare`、历史 `persistence`、资料包 `bundle`；内置研究实验 `research_examples/`、`research_execution.py` |
| `models/` | Pydantic API / 领域模型与枚举 |
| `prompts/` | 模型提示词文件 |
| `tests/` | `unit/`、`integration/`、`evals/`（真实模型 Agent 评测，不被 pytest 收集）、`slow_tests.txt` |
| 前端 `app/` | `router.tsx`、`routePaths.ts`、`layouts/`（GlobalShell 导航栏、AgentLayout、TaskLayout）、`routes/`（薄路由） |
| 前端 `features/` | `notebook`（笔记本三栏、来源、Studio、侧栏、术语卡、自测、引导学习、调用路径 `callpath/`）、`agent`（会话视图、输入框、审批卡、流式输出）、`tasks`、`plan`、`workflow`、`research-artifacts`、`evidence`、`basis`、`comparison`、`report`、`settings`（含 `ApiKeySettings`）、`welcome` |
| 前端 `api/`、`types/`、`stores/`、`components/` | typed API 客户端、类型、Zustand UI store、共享组件（`components/ui/*`，其中 `menu.tsx` 的菜单通过 portal 渲染） |

## 4. 关键数据表

| 领域 | 表 |
|---|---|
| 任务 | `tasks`、`plans`、`repo_cards`、`evidence_items`、`comparisons`、`reproducibility_reports`、`node_events` |
| 执行控制 | `execution_leases`、`pending_interrupts`、`execution_boundaries`、`execution_start_intents` |
| 报告 | `research_artifacts`、`report_snapshots`、`reports`、`report_generation_operations` / `_stages`、`research_generation_operations`、`report_budget_grants`、`report_call_reservations`、`report_transport_ledger`、`report_recovery_requests`、`report_regeneration_plans`、`report_quality_evaluations`、`report_feedback`、`report_ledger_claims` / `_links`、`report_section_seeds`（旧兼容） |
| 仓库摄取 / 论文 / 机制 | `repo_ingest_records`、`paper_records`、`paper_cards`、`paper_scout_results`、`mechanism_explainers` |
| Agent | `conversations`、`conversation_messages`、`conversation_events`、`agent_turns`、`agent_tool_calls`、`agent_approvals` |
| 笔记本 | `notebook_sources`、`notebook_source_chunks`、`notebook_notes`、`notebook_settings`（含 `revision`）、`learning_preferences`、`notebook_concept_mastery`、`notebook_learning_sessions`（含 `preference_snapshot`）、`notebook_learning_events` |
| 开题 | `proposal_projects`（研究摘要）、`proposal_events`（编辑及执行预算记录）、`research_experiments`（提案版本，迁移 `0023_research_experiments`） |
| 本地复现实验 | `repro_projects`、`repro_runs`、`repro_steps`、`repro_artifacts`、`repro_checkpoints`（公开快照、追加报告与执行权）、`repro_requests`（请求输入指纹与接受关联） |

`pending_interrupts.approval_scope`（`0022_step_approval_scope`）保存步骤审批时的完整公开对象与指纹。GET 不生成对象，批准绑定中断与指纹，恢复执行重新核对实际对象。历史缺失、不可安全展示或对象变化时不能直接批准新动作；完整契约与旧聊天工具的引导行为见 [后端上下文](MO_Backend.md)。

常规运行时文件在 `runtime/` 下，不入库；内核工作区由 `MO_KERNEL_WORKSPACE_ROOT` 决定，Windows 可使用用户目录回退，详见 [MO_Repro](MO_Repro.md)：

- `mo.db`、`mo_checkpoints.db`、`mo_execute_checkpoints.db`
- `indexes/`（Chroma 与 `indexes/paper`）
- `repos/`
- `secrets/`

## 5. 模型、Agent 与密钥

- **网关**：调用链是 recipe → role → profile → vendor request。`MODEL_ROLE_THINKING` 和 `MODEL_ROLE_FAST` 默认都是 `deepseek-flash`，`MODEL_ROLE_VISION` 是 `deepseek-vision`，`MODEL_ROLE_EMBEDDING` 是 `qwen-embedding-vision-flash`。profile 定义在 `apps/api/model_profiles.json`。业务只调用 `complete_recipe` / `complete_recipe_with_tools`，配方在 `recipes.py`，例如 `agent.*`、`notebook.studio`、`notebook.tutor*`、`notebook.callgraph*`、`notebook.citecheck`、`report.*`。账户类错误（余额不足 / HTTP 402、key 无效）是单独的一类，不可重试。
- **Agent 运行时**：`ConversationService → AgentTurnRuntime → SkillCatalog → AgentToolRegistry → AgentDomainServiceFacade`。
  - 7 个 skill：`task-workflow`、`evidence-qa`、`literature-scout`、`research-design`、`report-critic`、`notebook-qa`、`guided-tutor`。模型可以用 `agent.switch_skill` 切换 skill。
  - 28 个工具，分属 `task_manage.*`、`plan_manage.*`、`execution_manage.*`、`research_read.*`、`report_manage.*`、`source_read.*`、`learning.*`。
  - `risk="high"` 的工具先持久化审批再进入 `waiting_user`。拒绝会结束本轮，带评论的拒绝让模型据此调整。审批暂停之后的调用会得到 NOT_EXECUTED 结果。
  - 每轮最多 6 次有效工具调用。工具结果放进模型上下文前会截断（`result_budget.py`），每个工具有自己的超时。
  - 对话里改报告只允许重写单章（`target_kind='section'`）。批准后的单章重写会记录自己的重生成计划。
  - `research_read.scout_papers` 经批准后执行，执行时强制开启论文侦察，不受 `PAPER_SCOUT` 默认值限制。
- **API Key 设置页**（`/settings`，`routers/settings.py` 前缀 `/api/settings/api-keys`）：
  - 支持 4 个供应商：DeepSeek（`DEEPSEEK_API_KEY`）、通义千问（`QWEN_API_KEY`）、Kimi（`KIMI_API_KEY`）、Tavily（`TAVILY_API_KEY`）。
  - 保存的 key 用 Fernet 加密，存在 `<RUNTIME_DIR>/secrets/api_keys.enc`，密钥文件是同目录的 `store.key`（目录 0700，文件 0600）。可以用 `MO_SECRETS_DIR` 改目录。
  - 设置页保存的值优先于 `.env`，写入 `os.environ` 后立即生效，不用重启。清除后回落到 `.env` 或启动环境里的值。
  - 接口只接受本机 loopback 和允许来源的请求，否则返回 403。响应只带是否已配置、来源和末 4 位。
  - 「测试连接」（`POST …/{provider}/test`，见 `api_key_probe.py`）返回连接成功、余额不足、Key 无效或连接失败。
  - GitHub、Semantic Scholar、OpenAlex 的 key 还没放进设置页，修改后要重启才生效。

## 6. 提示缓存（DeepSeek 前缀缓存）

DeepSeek 按“第一条 system 消息 → 被强制的工具 schema → 其余消息”拼出缓存键，前缀必须逐字节相同才能命中。用户把命中率放在首位，改 prompt 时要遵守下面的规则。

- **报告共享前缀**（`services/reader_report_prompts.py`）：同一次报告生成的所有阶段（大纲、章节、立场判定、润色等）共用第一条 system 消息，内容是固定前言加研究档案 JSON（键序稳定，证据按创建顺序排列）。阶段自己的提示放在第二条 system 消息，大纲最先调用，为后面的阶段预热缓存。档案超过 `MAX_SHARED_DOSSIER_CHARS = 180_000` 字符时退回旧布局。`REPORT_SHARED_PREFIX` 默认 true，设为 false 时整体恢复旧布局。阶段缓存身份（`sent_prompt_text`）只按阶段请求本身计算，不受共享前缀影响。
- **Agent 与笔记本**（`agents/runtime.py`、`notebook_service.build_context_parts`）：请求只追加不改写。开头是稳定段（system、笔记本稳定上下文、设置），后面是历史。每轮按问题检索的片段、绑定的任务和引导状态冻结在该轮的 `turn.continuation.model_context` 中，下一轮原样重放。Studio、引导学习和调用路径都先放来源，后放任务说明。Studio 前 `STUDIO_SHARED_CHARS = 64_000` 字符的上下文与产出种类无关。
- 实验回答的本轮规则和已完成进度追加到动态尾部，默认 kernel 与回退路径共用。回答前按来源核对已知量与条件，涉及比率时逐项代入分子与分母，区间解释写清固定对象和抽样单位。回复长度随该轮设置冻结，简短模式的 150–400 可见字符是提示目标，较长结果记录原因。笔记本引用仍由服务端校验，普通自由回答的推理准确性通过真实样本复核。
- 笔记本问答、证据问答和开题在自动思考模式下，可按本轮问题及来源选用推理模式。选择随本轮上下文冻结，工具回合沿用。手动设置优先，公共提示和工具定义保持原有顺序。
- **规则**：
  - 共享前缀里不要放时间戳、id、计数、随机顺序或本轮才有的内容。
  - 新的可变指令（视角、偏好、预算提示）追加在末尾。
  - 不要重排已有消息。
  - 改动后跑 `tests/unit/test_prompt_cache_layout.py` 和 `test_report_prompt_cache_layout.py`。
- **观测**：设置 `MO_CACHE_LOG=<path.jsonl>`，每次供应商响应记一行（调用点、命中和未命中 token 数、结构指纹，不含正文）。`MO_PROMPT_TRACE=<dir>` 额外导出请求正文，只在本机调试用。两者都默认关闭，实现在 `adapters/model_gateway/cache_telemetry.py`。

## 7. 报告流程与预算

- `REPORT_FLOW` 默认 `slot`（`services/slot_report.py`）：服务端决定内容，模型只负责措辞。另外还有 `write_first`、`legacy` 两种可选。证据门禁 `REPORT_EVIDENCE_GATE_MODE=enforce`，立场判定 `REPORT_CLAIM_STANCE_JUDGE=llm`，方法对比表 `REPORT_METHOD_COMPARISON_TABLE=on`。slot 流程每份报告的付费调用硬上限是 `REPORT_SLOT_MAX_CALLS`（默认 18）。
- 付费发送受 `report_budget_grants` 约束，没有 grant 就不发送。重生成预算由 `report_regeneration_plan.regeneration_budget` 计算：
  - 逻辑调用数：整份重生成是 8 + 2 × 章节数，单章重生成是 5 + 2 × 章节数，上限 48。整份按报告的全部章节计，所以整份计划是 24 次。
  - 传输次数是逻辑调用数的 2 倍，上限 96。
  - 墙钟时间是 240 + 120 × 章节数秒，上限 1800 秒。
- 报告恢复的付费重试只批 2 次逻辑调用（见待办清单“恢复额度偏小”）。
- 细则（operation、阶段缓存、恢复分类、进度投影等）见 `MO_Backend.md` §6.3–6.4。

## 8. 关键开关（默认值以 `config.py` 为准）

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATABASE_URL` 等存储路径 | `./runtime/...` | 相对仓库根解析，各路径独立，不随 `RUNTIME_DIR` 移动 |
| `DB_AUTO_UPGRADE` | true | 启动时自动迁移；设为 false 且版本落后时拒绝启动，需手动 `python -m mo_api.storage.migrate upgrade` |
| `MODEL_ROLE_*` | 见 §5 | 填 profile id，不是模型名 |
| `REPORT_FLOW` | `slot` | `slot \| write_first \| legacy` |
| `MO_PAPER_TREE` | 0 | 1 = 论文来源先按章节树选节，再召回（多一次快模型调用） |
| `MO_PAPER_SEMANTIC` | 1 | 0 = 论文召回只用词法 |
| `MO_FAITH_CHECK` | 1 | 0 = 关闭 Studio 引用语义核对 |
| `REPORT_SHARED_PREFIX` | true | 报告共享缓存前缀 |
| `REPORT_SLOT_MAX_CALLS` | 18 | slot 报告的付费调用上限 |
| `MODEL_STRICT_TOOLS` | true | DeepSeek strict 工具调用 JSON |
| `REPO_RETRIEVAL_MODE` | `search_first` | 仓库检索先词法再稠密重排 |
| `REPO_EMBEDDING_PROVIDER` | `local` | `cloud` 时用 DashScope `text-embedding-v4`，key 取自 `QWEN_API_KEY` |
| `EMBEDDING_CACHE_SCOPE` | `global` | 跨任务共享 embedding 缓存 |
| `PAPER_SCOUT` | false | 执行图里的论文侦察总开关 |
| `PAPERQA_GAP_DEEP_READ` | true | 「补论文证据」时用 PaperQA 精读排名靠前的全文论文 |
| `MECHANISM_EXPLAINER` | false | 研究任务的机制解释（调用路径）阶段 |
| `NOTEBOOK_URL_TRUST_FAKE_IP` | false | 只在 fake-ip DNS 代理环境下放行 198.18.0.0/15 |
| `WEB_RESEARCH_ALLOW_PRIVATE_URLS` | false | 关闭 gpt-researcher 私有地址防护，仅限可信网络 |
| `DEMO_MODE` / `SANDBOX_ENABLED` | false | 演示种子 / 沙箱 |
| `MO_RUN_LIVE_MODEL_TESTS` 等 `MO_RUN_*` | 0 | 真实模型测试，需要授权 |
| `MO_CACHE_LOG` / `MO_PROMPT_TRACE` | 未设置 | 缓存观测，见 §6 |

`DEFAULT_ALLOW_*` 是新建任务的默认权限，经 `GET /api/meta/defaults` 提供给表单。`APP_ENV` 和 `API_BASE_URL` 不控制认证或监听地址。当前是本地单用户工具，没有登录或多租户隔离，CORS 也不是认证。

## 9. 常见坑

- **404 不等于“还在生成”**：计划页和 Agent 都要看 `GET /plan-generation` 的状态，不要再把 `GET /plan` 的 404 当成进行中。
- **长等待时不要占着 DB 会话**：等模型、网络时持有池化会话，会在并发下卡住其他请求。SQLite 已开 WAL（`storage/db.py::enable_sqlite_wal`），但这不能代替尽早释放会话。
- **notebook_id 就是 conversation_id**：`DELETE /api/conversations/{id}` 归档的就是这个笔记本。笔记本接口全部挂在 `/api/notebooks/{id}`，消息和 SSE 仍走 `/api/conversations/{id}`。
- **Studio 停止 = 删除那条 generating 笔记**：生成任务发现笔记已删除会干净退出，不会抛 StaleDataError。
- **引用校验**：只有被引分块里能找到引文原文，`[S#.#]` 才会保留。新的输出格式也要走同一套校验，不要直接展示模型给的引用。
- **Key 生效时机**：设置页保存的 key 会写进进程环境。gpt-researcher 调用期间会临时替换环境变量，此时保存 key，可能在调用结束时被写回旧值（待办清单第 17 项）。
- **gpt-researcher 是可选依赖**：本地没装时有 2 处存量测试失败（见 AGENTS.md §4），生产代码要能在缺这个依赖时降级。
- **历史文档**：`docs/maintenance/` 和 `MO_Process.md` 的测试数、截图都是当时的证据。`MO_Process.md` 只记录到 2026-10-17，之后的工作以 git log 和本文为准。
- **前端孤立组件**：`features/agent/AgentNewView.tsx`、`features/agent/components/ConversationSidebar.tsx`、`features/agent/components/AgentAtlasField.tsx` 已不在路由里（`/agent/new` 用的是 `NotebookCreateView`），不要在它们上面开发新功能。

## 关注视角与工程实践拆解（2026-10-23，UTC+8）

- **关注视角**：`LensSnapshot{schema_version, lens}` 每轮对话、每条 Studio 笔记、每次引导学习会话各冻结一份。`render_lens_instruction` 只追加在请求末尾（对话每轮块、Studio「定制」、引导学习 `_ask` 尾部），系统提示和来源片段字节不变，前缀缓存不受影响。
- **按档位的 Studio 任务**：`kind_instruction(kind, lens)` 给核心原理、学习指南和工程实践拆解按档位生成任务文本。`_LOC` 规定定位粒度：工程思路只给文件路径；均衡给路径加一个关键函数；实现细节给路径、函数和行号范围。任务文本在来源片段之后，所以系统提示加来源（约 2.7 万 token）仍可共享缓存。
- **工程实践拆解**（kind `practices`）分四部分：
  - 解决什么工程问题。
  - N 个实践，每个都写问题 / 做法（先打比方）/ 为什么有效 / 什么时候不适用 / 去哪看。
  - 怎么用到自己项目。
  - 同类比较（仅在有来源时写）。
  - 每节末尾一行「依据：[S…]」，不做逐句 citecheck。`practices_sections_without_citation` 检查每节是否有依据，缺失时写进报告警告。
- **缓存基准**：`_NEUTRAL_PRIORITY` 固定为原 6 个 kind，新增 kind 不移动共享前缀。
- **实测**（hnswlib 笔记本，DeepSeek）：
  - 工程档函数名密度（每千字）：核心原理 10.34 → 1.04，学习指南 12.17 → 0.98，工程实践拆解 0.43。实现细节档保持 8.6–11.7。
  - 缓存：同一笔记本第 2 次及之后的 Studio 调用命中 27,392–27,648 token（约 97%）；`agent.turn_fast` 第 2 轮起命中 98%–99%。
