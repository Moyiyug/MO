# MO 产品功能清单

> 2026-10-29（UTC+8）按 `feature/agent-kernel` = `master` @ `6fa3d33` 的代码与现有文档整理。
> 这份清单只写代码或文档里能证实的内容。标 **【待核】** 的条目没能完全确认，使用前请再核对。
> 状态含义：**稳定**＝默认开启、有测试和真实验收；**Beta**＝默认开启但最近才合入或验收轮次少；**开关控制**＝需要环境变量或设置才生效；**部分**＝只实现了一部分。
> 当前待办以 [MO_待办清单](../MO_待办清单.md) 为准，架构细节见 [MO_Tech](../context/MO_Tech.md)、[MO_Frontend](../context/MO_Frontend.md)、[MO_Backend](../context/MO_Backend.md)。

## 目录

1. [总览](#1-总览)
2. [近期新增（2026-10-28/29）](#2-近期新增2026-102829)
3. [笔记本（Agent 工作区）](#3-笔记本agent-工作区)
4. [来源与发现来源](#4-来源与发现来源)
5. [对话：引用、思考档位、审批、关注视角](#5-对话引用思考档位审批关注视角)
6. [Studio 产出与笔记](#6-studio-产出与笔记)
7. [引导学习与掌握度](#7-引导学习与掌握度)
8. [开题（问题定义工作台）](#8-开题问题定义工作台)
9. [研究任务与报告流水线](#9-研究任务与报告流水线)
10. [复现智能体（repro）](#10-复现智能体repro)
11. [长期记忆与会话压缩](#11-长期记忆与会话压缩)
12. [Agent 内核（kernel）、沙箱与审批](#12-agent-内核kernel沙箱与审批)
13. [设置](#13-设置)
14. [数据与存储](#14-数据与存储)
15. [开关与默认值速查](#15-开关与默认值速查)
16. [已知限制汇总](#16-已知限制汇总)

---

## 1. 总览

MO 是面向科研学习者的研究助手：把论文、代码仓库、网页和文件放进**笔记本**，在带引用的对话里读懂它们，并生成学习材料；也可以**开题**（把模糊想法收敛成研究契约）、发起**研究任务**（计划 → 执行 → 带证据的八章报告），或者让**复现智能体**在沙箱里跑通一个仓库或论文的结果。

| 区域 | 入口（左侧导航 / 路由） | 一句话 | 状态 |
|---|---|---|---|
| 笔记本 | 「笔记本」`/agent`、`/agent/new`、`/agent/:conversationId` | 三栏：来源 / 对话 / Studio | 稳定 |
| 开题 | 「开题」`/proposals`、`/proposals/history` | 五阶段导师，产出研究契约，可派生任务 | 稳定（第一期）；第二期未开工 |
| 研究任务 | 「研究任务」`/tasks`、`/tasks/new`、`/tasks/:taskId/*` | 计划、工作流、产物、证据、对比、依据、报告 | 稳定（报告质量仍在打磨） |
| 复现 | 「复现」`/repro`、`/repro/:runId` | 沙箱里复现或诊断仓库/论文 | Beta（10-29 新增） |
| 设置 | 「设置」`/settings/:section` | 10 个分区 | 稳定；记忆、沙箱分区较新 |
| 欢迎页 | `/welcome` | 产品展示（唯一不用 M3 的页面） | 稳定 |

技术栈：后端 FastAPI + SQLModel/SQLite（`apps/api/mo_api`），前端 React 19 + Vite + TanStack Query + Tailwind v4，界面统一 Material 3 风格（`apps/web/src`）。根路径 `/` 重定向到 `/agent`。

## 2. 近期新增（2026-10-28/29）

| 日期 | 新增 | 要点 | 关键提交/文档 |
|---|---|---|---|
| 10-28 | **Agent 内核默认开启** | `MO_AGENT_KERNEL` 默认 `on`，各流程（proposal/guided/report/qa/repo）跟随总开关；`MO_AGENT_KERNEL=0` 退回旧路径。包括：子智能体（≤3 并发、深度 1）、审批代理与阻塞式审批框、网络白名单（按次回环出口代理）、平台沙箱层（Linux Landlock、Windows 受限令牌）、JSONL 轨迹与调用图、冻结工具数组以稳定前缀缓存、真实 PaperQA 检索 | [计划](../plans/2026-10-28-agent-kernel.md)、[dsh 对照](../plans/dsh-mapping.md) |
| 10-28 | 思考档位 | 每个对话可选 自动/关/低/高/最高；折叠的思考过程块 | 见 §5 |
| 10-29 | **复现智能体** | 8 阶段流程，复现 / 诊断两种模式，问题卡、规模缩减卡、审批卡；真实仓库 e2e 6 批 | [研究](../plans/2026-10-29-repro-agent-research.md)、[实测](../testing/repro-e2e-2026-10-29.md) |
| 10-29 | **数据库升级** | 把旧 SQLite 补丁冻结成迁移 0016；新增 0017（repro）、0018（记忆 + FTS5 trigram）、0019（会话索引）；`busy_timeout`；每日 `VACUUM INTO` 备份（默认保留 7 份）；报告生成等待模型时不再持有 DB 事务（待办 #10 的报告部分） | [计划](../plans/2026-10-29-repro-memory-db-plan.md) |
| 10-29 | **长期记忆 + 会话压缩** | Mem0 式记忆（去重/替代、密钥过滤、审计）、冻结快照、自动抽取；业务轮次摘要压缩（9 节结构化摘要）；手动 `/compact`、「查看摘要」、「已记住 · 撤销」、全局记忆先确认、对话中途 `[记忆更新]`；抽取器作用域规则与一次性值过滤 | [实测](../testing/memory-e2e-2026-10-29.md) |

## 3. 笔记本（Agent 工作区）

- **用户能做什么**：建笔记本、加来源、带引用地问答、生成学习材料、切到引导学习、改笔记本设置。
- **界面**：`/agent` 列表（`NotebookListView`），`/agent/new` 新建，`/agent/:conversationId` 三栏 `NotebookLayout`（左来源 / 中对话 / 右 Studio，两侧可收成 52px 图标栏）。对话上方有「对话 / 引导学习」切换，右上 ⋮ 菜单（含「压缩对话上下文（/compact）」）。
- **笔记本设置**（`NotebookSettingsDialog`）：学习目标、重点、关注视角、水平、对话模式（默认/导师）、回答长度；带 revision 的 PATCH，冲突（409）时由用户决定是否载入最新。
- **后端**：`/api/conversations`（创建、列表、消息、SSE 事件、审批、compact、memory-events），`/api/notebooks/{id}/settings|guide`；`services/conversation_service.py`、`notebook_service.py`、`agents/runtime.py`、`kernel/adapter.py`。
- **状态**：稳定。
- **限制**：待办 #19 记录用户认为笔记本模式的核心科研功能仍有缺失（待讨论）。

## 4. 来源与发现来源

- **添加来源**（`AddSourceDialog`）：任务、GitHub 仓库（可勾选文件树 `RepoTreeView`）、网页、文本、文件上传、论文（arXiv / DOI / PDF 链接）。阅读器 `SourceReader`。删除的来源单独列出，引用显示「来源已删除」。
- **发现来源**（`DiscoverSourcesDialog`）：输入目标，返回论文/仓库分组候选（角色标签、理由、原文链接），勾选后批量加入；回答下方「打开发现来源」会用该问题预填。
- **后端**：`/api/notebooks/{id}/sources`（增删改、upload、batch、tree、file、deleted-sources）、`/discover`、`/discover/latest|{run_id}`、`/repo-options`、`/task-options`；`services/notebook_ingest.py`、`notebook_repo.py`、`notebook_paper.py`、`notebook_discover.py`、`adapters/repo_ingest|repo_discovery|paper_sources`。
- **开关**：`REPO_DISCOVERY_ENABLED=true`、`REPO_DISCOVERY_MIN_STARS=200`、`REPO_INGEST_MAX_BYTES=50000000`、`REPO_EMBEDDING_PROVIDER=local`、`WEB_RESEARCH_ALLOW_PRIVATE_URLS=false`（SSRF 防护）。
- **状态**：稳定。待办清单写着论文来源与发现来源曾在并行分支 `feature/p1-papers-discover` 开发；当前代码里路由和对话框都已存在，合入状态以代码为准 **【待核：清单该条可能未更新】**。
- **限制**：来源编号复用问题（P1-2）已修。

## 5. 对话：引用、思考档位、审批、关注视角

- **引用**：回答里的 `[S#.#]` 渲染成可点的 chip，跳到原文或代码位置；论文引用带页码（如 `S1.63·p8`）。无证据的结论会被标成「待核实」（P1-1 已修）。
- **思考档位**：每个对话可选 auto/off/low/high/max，输入区有灯泡样式的档位 chip；思考过程在折叠块里实时显示，答案开始后自动收起（10-28）。
- **关注视角**：输入区上方「关注：… ▾」三档快切，与设置页同一套文案；消息显示「本次使用：…」。
- **审批**：高风险工具弹出阻塞式 `ApprovalModal`（不可用 Esc 关闭，多项排队「1 / N」，刷新后恢复）；内核路径下还有内核审批框（允许一次 / 拒绝，显示工具、原因、命令、主机）。
- **其他**：存为笔记、复制、重新回答；子智能体以 Codex 式可折叠行展示步骤流（`SubagentTimeline`）。
- **后端**：`/api/conversations/{id}/messages|events|approvals/{approval_id}`、`/kernel/approvals*`；`services/notebook_lens.py`、`citation_faithfulness.py`。
- **状态**：稳定。
- **限制**：P1-4 引用忠实度已修，但论文卡 `verified` 只证明引文可定位，查不出反向概括等语义错误（见待办 P1-4 原文）**【修复后能覆盖到哪一步待核】**。

## 6. Studio 产出与笔记

- **用户能做什么**：一键生成 7 种产出：学习指南、核心原理、调用路径、术语卡片、常见问题、代码自测、工程实践拆解。生成中显示阶段和停止按钮；失败的可「按当前设置重新生成」。
- **展示**：术语卡可翻面/乱序/列表；代码自测 `QuizView`；调用路径为步骤树 + 全屏流程图，可导出 Mermaid。
- **笔记**：添加/编辑/删除笔记，笔记「转为来源」，单条或批量导出（`format` 默认 `md`，支持 `docx`）。
- **后端**：`POST /api/notebooks/{id}/studio`、`/notes*`（含 `callgraph`、`to-source`、`export`）；`services/notebook_studio.py`、`notebook_callgraph.py`、`docx_writer.py`。开关 `MO_STUDIO_CONCURRENCY`（默认值未在 env 示例中列出 **【待核】**）。
- **状态**：稳定。
- **限制**：调用链在 yolov5/ultralytics 上路径数在 2–3 条之间波动（待办 #9，未修）。

## 7. 引导学习与掌握度

- **用户能做什么**：在笔记本里切到「引导学习」，系统按状态机规划学习路线、分步讲解（必须带引用），配合测验；记录掌握度，可重置。
- **界面**：`GuidedLearningView`（与对话共用模式切换）。
- **后端**：`/api/notebooks/{id}/guided`、`/guided/start`、`/guided/action`、`/mastery`、`/mastery/reset`；`services/notebook_guided.py`（模型调用点 `notebook.tutor_plan`、`notebook.tutor`）、`notebook_mastery.py`；学习偏好 `/api/settings/learning-preferences`。开关：内核流程 `MO_KERNEL_GUIDED`（跟随总开关）、`MO_GUIDED_CONCURRENCY`。
- **状态**：稳定。
- **限制**：「预测→改参→看轨迹→解释→换情境」式情境实验未做（待办 §一）。

## 8. 开题（问题定义工作台）

- **用户能做什么**：把模糊想法交给五阶段导师：intake（了解背景）→ landscape（文献/方向全景，可给条目打标签）→ converge（选方向）→ vet（批评与回应）→ contract（研究契约）。可前进/后退、调深度、存检查点；契约可编辑，并可「派生」研究任务。知识地图为 DAG 布局（带小地图）。
- **界面**：`/proposals`（`ProposalListView` / `ProposalPanel` / `ProposalStageRail` / `KnowledgeMap`），`/proposals/history`。
- **后端**：`/api/proposals`（answers、landscape label、advance、back、depth、checkpoint、guided-offer、directions choose、critiques resolve、contract PATCH、derive）；`services/proposal_service.py`（`STAGES = intake, landscape, converge, vet, contract`）。开关 `MO_KERNEL_PROPOSAL`（跟随总开关）。
- **状态**：第一期稳定（合入 `ed0fb0f`：五阶段导师、软就绪度 7 项、仅论文、DAG 知识地图）。
- **限制**：第二期 A–F（任务结果回流、ZPD 补课、DeepSeek 联网检索、次要入口、40 例评测等）均未开工。

## 9. 研究任务与报告流水线

- **用户能做什么**：新建任务 → 生成计划（可能先回答澄清问题、选仓库候选）→ 批准计划 → 执行工作流（遇 `waiting_user` 时审批步骤）→ 查看产物、证据、方法对比、依据 → 生成八章读者报告 → 定向重写章节、复查质量、确认、导出。
- **界面**：`/tasks`、`/tasks/new`，`/tasks/:taskId/plan | workflow | artifacts | evidence | comparison | basis | report | report/:sectionKey`；旧书签（`report/full`、`report/data` 等、`/history`）显式重定向。
- **后端**：`/api/tasks*`（plan、plan-generation、clarifications、approve-plan、repo-candidates、replan、execute、steps approve、events SSE、artifacts（versions/compare/regenerate）、repos、evidence、comparison、reproducibility、decisions、report（versions、evidence-index、quality、progress、generate、regenerate、section regenerate、regeneration-plans、recovery、recheck-quality、confirm、export））。工作流在 `workflows/`（LangGraph 风格节点，经 reproducibility_analysis → comparison_builder → sandbox_runner → report_writer），报告在 `services/reader_report_*`、`report_*`。
- **开关与默认**（`.env.example`）：`REPORT_EVIDENCE_GATE_MODE=enforce`、`REPORT_CLAIM_STANCE_JUDGE=llm`、`REPORT_METHOD_COMPARISON_TABLE=on`、`REPORT_READER_CONTRACT_MODE=legacy`、`REPORT_SECTION_WRITE_CONTRACT=prose_then_ids`、`REPORT_NARRATIVE_CONCURRENCY=3`；权限默认 `DEFAULT_ALLOW_WEB_SEARCH=false`、`DEFAULT_ALLOW_REPO_CLONE=true`、`DEFAULT_ALLOW_SMOKE_TEST=false`、`DEFAULT_ALLOW_DEPENDENCY_INSTALL=false`；旧沙箱 `SANDBOX_ENABLED=false`；内核流程 `MO_KERNEL_REPORT`、`MO_KERNEL_REPO`。
- **状态**：稳定；报告质量 **部分**。
- **限制**：报告「废话多、有效信息不足」（#22，部分）；报告填充三档未做完（#24）；大纲尾部「产出摘要」不命中缓存（#12）；调用链波动（#9）；认证与部署仍延后。

## 10. 复现智能体（repro）

- **用户能做什么**：给一个仓库/论文，选「复现」或「诊断」模式。智能体按 intake → plan → probe → setup → smoke → experiment → compare → report 推进，在沙箱里装依赖、跑命令、对比论文数字，最后给出诚实结论（reproduced / partially_reproduced / diagnosed 等，缩减规模的运行会如实降级）。过程中可能弹出问题卡（回答可记成项目事实或用户偏好）、规模缩减卡（预计 ≥900 秒的运行）、命令/网络审批卡。
- **界面**：`/repro`（`ReproHome`）、`/repro/:runId`（`ReproWorkbench`：时间线 / 日志 / 问题与审批卡）。
- **后端**：`/repro/runs`（创建、列表、详情、answers、continue、cancel、report）；`mo_api/repro/`（`flow.py` 阶段、`tools.py`、`planner.py`、`probe.py`、`compare.py`、`service.py`）；表结构为迁移 0017。开关 `MO_REPRO_LONG_RUN_S`（默认 900）。依赖内核沙箱与审批。
- **状态**：Beta。真实仓库 e2e 共 6 批，已修复：重复调用死循环、诊断预算、瞬时模型错误重试、cwd/相对路径、后台启动被拒并重问规模等。
- **限制**：诊断模式在大仓库上费用偏高（stable-diffusion 一次 ¥0.25–0.56）；需要 GPU 的项目只能缩减规模；后台启动的进程会被沙箱 pid 命名空间杀掉，所以已禁止后台运行（见实测文档）。

## 11. 长期记忆与会话压缩

- **用户能做什么**：
  - 记忆会自动从对话中抽取（每 3 轮用户消息一次，压缩前也会抽取一次）。项目/笔记本级的自动保存，下方显示「已记住 · 撤销」；**全局（用户级）记忆先弹卡片「要记住这条吗？」**，点「记住」才生效，点「不用」以后不再提。
  - 对话中途新确认的记忆，下一轮就会以 `[记忆更新]` 块生效，不改动之前的提示词前缀。
  - 输入 `/compact`（或 `/压缩`）或在 ⋮ 菜单里手动压缩；压缩处显示分隔线，点「查看摘要」可展开 9 节摘要（目标、约束与偏好、已确认决定、已完成、待办、关键事实、错误、已答问题、未解决问题）。上下文接近窗口时自动压缩。
  - 设置 › 记忆：按作用域分页、搜索、手动添加/编辑/删除（可撤销），开关「检索」「自动抽取」。看起来像密钥的内容会被拒绝。
- **后端**：`/api/memory`（list/search/create、PATCH/DELETE、restore、confirm、reject、revert、audit、settings/current）、`/api/conversations/{id}/compact`、`/memory-events`；`mo_api/memory/service.py`（MemoryService）、`memory/conversation.py`（冻结快照、抽取、增量块）、`kernel/context/history.py`、`compaction.py`；表结构为迁移 0018（含 FTS5 trigram）。
- **开关与默认**：`MO_KERNEL_MEMORY`、`MO_KERNEL_COMPACTION`（都跟随内核总开关，默认开）；记忆设置 `retrieval=true`、`auto_extract=true`、`confirm_user_scope=true`；压缩窗口默认 128,000 tokens（`MO_COMPACTION_WINDOW` 仅供测试覆盖）。
- **状态**：Beta（10-29 新增，真实前端 e2e 全部通过）。
- **缓存实测**：正常聊天 16 轮、到 24k tokens，第 2 轮起前缀命中 96.6%，记忆更新后 97.6%；每轮贴约 2k token 原文时约 90%（未命中部分就是新贴的内容）。
- **限制**：长篇笔记类对话里，抽取器会把较多论文细节存成笔记本级记忆（无需确认）；抽取质量依赖模型。

## 12. Agent 内核（kernel）、沙箱与审批

- **用户能感知到的**：审批弹窗、子智能体折叠行、网络白名单（同一会话里批准过的主机不再重复询问）、设置 › 沙箱状态（能力探测、网络白名单、内核运行列表 `KernelRunsPanel`）。
- **后端**：`/kernel/runs`（创建/列表/详情/cancel，仓库研究）、`/kernel/approvals`（列表、回答、SSE）、`/kernel/sandbox`、`/kernel/sessions/{id}/subagents|callgraph`；`mo_api/kernel/`（flags、context、权限规则：`rm -rf`、`sudo`、未列出主机需审批）。会话轨迹写 JSONL（`MO_KERNEL_SESSION_DIR`），可与 DB 对账（`scripts/kernel_reconcile.py`）。
- **开关**：`MO_AGENT_KERNEL`（默认 on）；`MO_KERNEL_PROPOSAL|GUIDED|REPORT|QA|REPO|COMPACTION|FROZEN_TOOLS|MEMORY` 不设置时跟随总开关，设成 `0/off/false/no` 单独关闭；`MO_KERNEL_WORKSPACE_ROOT`、`MO_SANDBOX_IMAGE`、`MO_CACHE_LOG`、`MO_PROMPT_TRACE`（调试）。
- **状态**：Beta（10-28 才改为默认开启；旧路径仍可用 `MO_AGENT_KERNEL=0`）。
- **限制**：网络白名单的出口代理在提交里写明是 partial；macOS 沙箱后端 **【待核】**（10-28 只看到 Linux Landlock 与 Windows 受限后端的提交）；工具按需加载与冻结工具数组冲突，暂不做。

## 13. 设置

路由 `/settings/:section`，10 个分区（`settingsSections.ts`）：

| 分区 | 内容 | 后端 |
|---|---|---|
| 学习偏好 | 新建笔记本的默认关注视角、水平、回复长度、导师模式（逐项 PATCH，带 revision） | `/api/settings/learning-preferences` |
| 记忆 | 见 §11 | `/api/memory*` |
| API 密钥 | 提供方列表由接口返回（DeepSeek / 通义千问 / Kimi / Tavily 等），保存、替换、清除、测试连接，只显示末 4 位；只接受本机请求 | `/api/settings/api-keys*` |
| 网络 | 网络检测与一键应用推荐配置 | `/api/settings/network*` |
| 模型 | 模型能力列表与测试 | `/api/models/capabilities`、`/api/models/test` |
| 模型分工 | 按用途（thinking / fast / vision / embedding）分组显示；默认 `MODEL_ROLE_*` 为 deepseek-flash、deepseek-vision、qwen-embedding-vision-flash | 同上 |
| 权限默认值 | 联网、克隆、冒烟测试、装依赖的默认权限 | `/api/meta/defaults` |
| 沙箱状态 | 沙箱能力、网络白名单、内核运行列表 | `/kernel/sandbox`、`/kernel/runs` |
| 数据与存储 | 由 `PermissionDefaults part="data"` 渲染 **【具体字段待核】** | `/api/meta/defaults` |
| 关于 MO | 版本与说明 | — |

## 14. 数据与存储

- SQLite（`DATABASE_URL=sqlite:///./runtime/mo.db`），启动时自动升级（`DB_AUTO_UPGRADE=true`），迁移链到 0019；`busy_timeout`。
- 每日备份：每 6 小时检查一次，每个 UTC 日最多一份 `VACUUM INTO` 快照，默认保留 7 份（`db_backup_keep`），目录默认在数据库旁边的 `backups/`（`db_backup_dir`）。
- 运行目录 `runtime/`：检查点库、Chroma/论文索引、记忆冻结快照 `runtime/memory_snapshots/`、密钥 `runtime/secrets/`，都不入库。
- 演示：`DEMO_MODE=false`，`POST /api/demo/seed` 可灌入演示数据。
- 限制：Postgres 选项随部署再做；认证与部署延后。

## 15. 开关与默认值速查

| 开关 | 默认 | 作用 |
|---|---|---|
| `MO_AGENT_KERNEL` | on | 内核总开关 |
| `MO_KERNEL_PROPOSAL / GUIDED / REPORT / QA / REPO` | 跟随总开关 | 各流程走内核 |
| `MO_KERNEL_COMPACTION` | 跟随总开关 | 业务轮次摘要压缩 |
| `MO_KERNEL_FROZEN_TOOLS` | 跟随总开关 | 冻结工具数组（稳定缓存） |
| `MO_KERNEL_MEMORY` | 跟随总开关 | 记忆快照与自动抽取 |
| 记忆设置 retrieval / auto_extract / confirm_user_scope | true / true / true | 设置 › 记忆 |
| `MO_COMPACTION_WINDOW` | 未设（128k） | 仅测试 |
| `MO_REPRO_LONG_RUN_S` | 900 | 超过即弹规模缩减卡 |
| `MO_ASK_PAPERS_TIMEOUT_S` | 60 | 论文深读工具超时 |
| `REPO_DISCOVERY_ENABLED` | true | 仓库发现 |
| `REPORT_EVIDENCE_GATE_MODE` | enforce | 报告证据门禁 |
| `REPORT_CLAIM_STANCE_JUDGE` | llm | 结论立场判断 |
| `REPORT_METHOD_COMPARISON_TABLE` | on | 方法对比表 |
| `DEFAULT_ALLOW_WEB_SEARCH / REPO_CLONE / SMOKE_TEST / DEPENDENCY_INSTALL` | false / true / false / false | 任务权限默认 |
| `SANDBOX_ENABLED` | false | 旧任务沙箱（与内核沙箱不同） |
| `DEMO_MODE` | false | 演示模式 |
| `WEB_RESEARCH_ALLOW_PRIVATE_URLS` | false | SSRF 防护 |

完整配置见根目录 `.env.example` 与 [README](../../README.md)。

## 16. 已知限制汇总

- 报告内容仍偏空泛（#22、#24），大纲尾部缓存未命中（#12）。
- 调用路径数不稳定（#9）。
- 开题第二期、情境式代码实验、结论验证工作台均未开工。
- PaperQA 深化（章节树、图表索引）未做；`ask_papers` 工具代码已存在（`services/notebook_ask_papers.py`），但待办 #18 仍列为未做 **【待核：以代码为准还是清单为准】**。
- 内核与复现、记忆都是 10-28/29 新增，真实验收轮次有限（Beta）。
- CI 暂停到 11 月 1 日；本地门禁 `scripts/kernel/gate.sh`。
- 认证、多用户与部署延后；当前按单机本地使用设计（API 密钥接口只接受本机请求）。
