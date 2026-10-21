# MO 开发计划 v0.2 - Cursor/Codex 开发上下文版

## 当前维护入口（2026-10-21 更新）

> **当前待办以 [`../MO_待办清单.md`](../MO_待办清单.md) 为准**，当前架构见 `MO_Tech.md`。下面 2026-09-21 的维护入口和各里程碑都是历史记录。2026-10-17 之后完成的工作有：笔记本模式、Agent 工具调用、PaperQA 与向量化、报告缓存前缀、API Key 设置、全站 M3 改版、计划生成状态。这些不在本文件里，以 `MO_Tech.md`、`MO_Backend.md`、`MO_Frontend.md` 和 git log 为准。

M0–M16 均已有代码基线，M12 遗留路由/页面工作已并入 M16 完成。近期 DiscoveryBrief/结构过滤/keep-drop 与角色槽/recipe 网关已落地。下文里程碑和阶段性“待完成”、测试数、分支/文档跟踪说明均保留为**当时记录**；不得按旧检查点重新实现已存在模块。

本轮完成部署与配置注释、AGENTS/context 对齐，并按测试审计落地弱断言修正与同层重复整合；没有修改业务代码或配置默认值。2026-09-21 离线验证：后端 `1232 passed, 3 deselected`，前端 contract `55 passed`、Vitest `73 files / 474 passed`，lint/build 退出 0；未执行 live lane。详细范围见 [测试审计](../maintenance/2026-09-21-test-suite-audit.md) §8。

2026-09-24 已落地报告支持契约 V2 的默认 `legacy` 切片：预检、冻结证据读取、范围变化回 PlanMode，以及批准与 `/execute` 分离。未跑 live lane。细节见 `MO_Process.md` 同日条目和 `MO_Backend.md` §6.3。

2026-09-27 报告主链和随后的框架治理离线验收都记在 `docs/maintenance/2026-09-27-three-repo-remediation-acceptance.md`。默认仍是 `legacy`。真实 Keras/Detectron2/CVNets 运行和大仓容量还没有验收。`SMOKE-CROSS-LANG` 与 `SMOKE-RUN-LOG-GAP` 仍是 open。

后续小切片（建议顺序，尚未实施，不视为额外授权）：

1. 决定 `DEFAULT_ALLOW_*`、`WEB_SEARCH_RETRIEVER` 等未接线配置的保留/接线方案，同步 API/前端默认值和测试，不能只改注释宣称生效。
2. 大仓库摄取的离线正确性已在 `feat/repo-ingest-performance` 开工（身份、快照、分层、来源、有界调度）。性能目标未测完，不能当成加速已验收。GPU / 远端 embedding 仍不在本切片。Chroma 与 PaperQA embedding 仍然分开。
3. 固定 Python 依赖与可复现部署；单独处理仍被跟踪的 runtime 产物，不混入功能切片。
4. 经明确授权后做真实 Agent/报告/全链黄金任务验收；代码、离线 fixture、单次 probe 均不能代替完整 live 结论。如要缩短测试耗时，另开 `--durations` 性能审计。

当前实现导航以 `MO_Tech.md`、`MO_Backend.md`、`MO_Frontend.md` 为准。新的功能/架构切片仍须计划与契约边界；文档维护不改变 R-001～R-004。

> 本文件是 MO 项目的**详细开发计划**，是 `MO_PRD.md`、`MO_Tech.md`、`MO_Backend.md`、`MO_Frontend.md` 的执行编排文档。
> 计划中的每个里程碑/任务都映射到 PRD 的需求 ID（F-xxx / P-xxx / R-xxx），并标注验收标准。
> 本文件遵守产品铁律：先计划后执行、不确定就提问、无证据不下结论、高风险动作必须审批、模型配置不硬编码。

## 0. 总体策略

- 单人 + vibe coding 为主，按"可演示闭环"切片推进，每个里程碑产出可运行/可验收的增量。
- **后端先行于前端一个节拍**：先有 mock API/契约，前端即可并行开发。
- **上游能力延后接入**：先用 fixture/mock 跑通闭环，再逐个接 gitingest → paper-qa → gpt-researcher。
- 每个里程碑结束 MUST 有：可运行 demo + 对应测试/fixture + PRD ID 映射。

### 闭环目标（PRD §0）

`TaskCreate -> PlanMode -> ExecuteMode -> Repo/Paper/Repro/Comparison -> Evidence -> Report -> Review/Export`

## 1. 里程碑总览

| 里程碑 | 名称 | 目标 | 关键 PRD ID | 状态 |
|---|---|---|---|---|
| M0 | 环境与脚手架 | venv/前端/上游克隆/文档 | - | ✅ 已完成 |
| M1 | 后端骨架与契约 | FastAPI + Pydantic + 任务状态机 | F-001, §5 | ✅ |
| M2 | PlanMode（mock） | LangGraph 计划图 + 计划生成（P1 baseline；durable executing replan 归 M13） | F-002, F-003, R-001 | ✅ |
| M3 | 前端骨架与四页 | 路由 + TaskCreate/PlanReview/Workflow/Report | P-001~P-003, P-007 | ✅ |
| M4 | SSE 与工作流可视化 | 事件流 + React Flow 状态 | F-010, P-003 | ✅ |
| M5 | ModelGateway | 角色槽 + 配方 + LiteLLM 接入 | F-012 | ✅ |
| M6 | RepoIngest + 证据链 | gitingest adapter + EvidenceStore | F-004, F-005, F-009 | ✅ |
| M7 | 报告生成与导出 | legacy Markdown/13-section baseline；artifact-first V3 归 M14 | F-011 | ✅ |
| M8 | 多仓库对比 | 对比矩阵 + 权重 | F-008, P-005 | ✅ |
| M9 | 论文/网络调研 | paper-qa / gpt-researcher adapter | F-006, F-007 | ✅ |
| M10 | 项目历史 + Demo + 可选沙箱 | 历史记录 + DemoMode + smoke test | F-013, F-014, R-004 | ✅ |
| M11 | RepoDiscovery 仓库自动发现 | 研究目标驱动的热门仓库发现 + 候选确认 | F-001, F-015, R-001/R-002 | ✅ |
| M12 | 前端体验基线 | 信息层级、术语降噪、状态引导和公共组件（遗留已并入 M16） | P-001~P-009, F-009~F-013 | ✅ 并入 M16 |
| M13 | 架构与持久化加固 | durable execution/approval、replan 对齐、真实 report node、需求 ID 清理 | F-003, F-010, F-019, R-001~R-004 | ✅ |
| M14 | 科研产物与报告 V3 | ResearchArtifacts、artifact-first 报告、质量门禁、版本化定向再生成 | F-018~F-020, P-007, P-011 | ✅ |
| M15 | Agent 对话与 skill/tool runtime | 持久会话、SSE、skills、typed tools、审批审计、任务对接 | F-016~F-017, P-010 | ✅ |
| M16 | 前端与路由全量重构 | 双工作台、对象路由、三层 layout、feature 拆分、旧路由迁移 | P-001~P-011, F-016~F-020 | ✅ M16-A/B/C/D |

## 2. 历史里程碑详细计划与验收记录

### M0 环境与脚手架 ✅

- 已完成：Python 3.13 venv（`apps/api/.venv`）、依赖安装、Vite/React 前端（`apps/web`）、5 个上游克隆到 `external/`、`.gitignore`、四份上下文文档。
- 交付物：可运行的空壳前后端环境。

### M1 后端骨架与契约（F-001, PRD §5）

任务：

1. `config.py`：`Settings`(pydantic-settings)，env 驱动。
2. `models/`：落地 PRD schema（Task/Plan/PlanStep/RepoCard/Evidence/ReportClaim/Comparison/枚举）。
3. `main.py`：FastAPI app、CORS、统一异常处理器（不泄密）。
4. `routers/tasks.py`：`POST /api/tasks`、`GET /api/tasks`、`GET /api/tasks/{id}`，含 repo URL 校验。
5. `storage/db.py` + `repositories.py`：SQLite 持久化任务元数据。
6. 任务状态机（PRD §4）：`CREATED→PLANNING`。

验收：

- 创建任务返回 `task_id` + `status=PLANNING`，且 MUST NOT 执行脚本（F-001）。
- repo URL 非法/超过 5 个被拒。
- 对应测试见 `MO_Backend_Testing.md`：`test_tasks_api.py`、`test_repo_url_validation.py`。

### M2 PlanMode（mock）（F-002, F-003, R-001）

任务：

1. `workflows/state.py`：`MOState`（可序列化）。
2. `workflows/graph.py`：`task_intake → plan_builder` + SQLite checkpointer。
3. `workflows/nodes/plan_builder.py`：先用 mock/规则生成 `Plan`（不接真模型）。
4. `routers/plans.py`：`/plan`、`/clarifications`、`/approve-plan`、`/replan`。
5. interrupt：`plan_builder` 后进入 `WAITING_USER_APPROVAL`。

验收：

- 返回结构化 `Plan`（含 confirmed_context/unknowns/questions/steps/risk/rubric）。
- 未批准不得进入 ExecuteMode（R-001）。
- ReplanMode 触发条件可达（F-003）。
- 测试：`test_plan_flow.py`、`test_state_machine.py`、`test_interrupt_resume.py`。

### M3 前端骨架与四页（P-001~P-003, P-007）

任务：

1. 安装路由/Query/Zustand/`@xyflow/react`/Markdown 依赖（见 `MO_Frontend.md` §2）。
2. `types/` 镜像后端枚举。
3. `api/client.ts`（base URL 可配置）+ TanStack Query hooks。
4. 四页骨架：TaskCreate / PlanReview / Workflow / Report。
5. loading/error/empty 三态。

验收：

- 能创建任务、查看并批准计划、查看工作流与报告（接 mock 后端）。
- 后端状态为唯一真相源；`waiting_user` 阻断并高亮。

### M4 SSE 与工作流可视化（F-010, P-003）

任务：

1. 后端 `routers/events.py`：`sse-starlette` 推节点事件。
2. 节点状态事件（pending/running/waiting_user/completed/failed/skipped）。
3. 前端 `EventSource` 订阅 + React Flow 状态着色 + 节点详情抽屉。

验收：

- 用户能看到工作流为何暂停、等待审批节点视觉区分（F-010）。
- 测试：`test_sse_events.py`。

### M5 ModelGateway（F-012）

任务：

1. `model_profiles.json` + `adapters/model_gateway/profiles.py`。
2. `gateway.py`：四个 env 角色槽 + 配方目录 + 供应商翻译 + litellm 调用 + 超时/重试。
3. `routers/models.py`：`/api/models/capabilities` 只读回显 `roles`；`/api/models/test` 走 `ops.ping`。

验收：

- 角色槽 + 配方：业务只报配方 ID；绑定只改 `MODEL_ROLE_*`（F-012）。
- 模型名只在 `model_profiles.json`，key 只从 env。
- 需要 vision 而无 vision 模型 → 返回可操作 config error。
- 测试：`test_model_gateway.py`、`test_model_recipes.py`、`test_vendor_request.py`。

### M6 RepoIngest + 证据链（F-004, F-005, F-009）

任务：

1. `adapters/repo_ingest/gitingest_adapter.py`：`ingest_async` → `RepoDigest`。
2. `nodes/repo_ingest.py`（受 `allow_repo_clone` 门控 + interrupt）+ `code_understanding.py`。
3. `RepoCard` 生成，未确证字段标 `inference`。
4. `storage/vector_store.py`：content 切块入 Chroma，保留路径作 locator。
5. `services/evidence_service.py`：统一写 `EvidenceItem`。

验收：

- ≥2 个 repo 生成 RepoCard，关键字段有 evidence_ids（F-004）。
- 推断入口不得标 fact（F-005）。
- 测试：`test_repo_ingest_adapter.py`、`test_evidence_store.py`。

### M7 报告生成与导出（F-011，P1 legacy baseline）

状态说明：本节记录已完成的旧报告基线，不代表 P2 F-011/F-018~F-020 已完成；artifact-first Report V3 以 M14 为准。

任务：

1. `services/report_service.py`：组装 13 段报告（PRD F-011）。
2. claim 标签保留；关键 pending 项警告。
3. `POST /api/tasks/{id}/export`：导出 Markdown。
4. 前端 ReportPage：安全渲染 + claim 标签 + evidence 跳转 + 导出。

验收：

- Markdown 导出可用，标签不丢失，pending 警告生效（F-011）。
- 测试：`test_report_generation.py`。

### M8 多仓库对比（F-008, P-005）

任务：

1. `nodes/comparison_builder.py`：2-5 仓库、默认维度与权重。
2. 权重可在出报告前编辑。
3. 前端 ComparisonPage。

验收：

- 推荐含局限与证据（F-008）。
- 测试：`test_comparison.py`。

### M9 论文/网络调研（F-006, F-007）

任务：

1. `adapters/paper_research/paperqa_adapter.py`（隔离接入，见 `MO_Backend.md` §7.3）。
2. `adapters/paper_research/gpt_researcher_adapter.py`（受 `allow_web_search` 门控）。
3. `nodes/paper_research.py`、`nodes/reproducibility.py`。
4. 资料分类（official_repo_paper/official_doc/background_reference/...）。

验收：

- 区分官方论文与背景引用；关系不明标 pending（F-006）。
- 复现评估输出维度分；无 run log 称 static_reproducibility_assessment（F-007）。
- 测试：`test_paperqa_adapter.py`、`test_reproducibility.py`（上游用 mock/fixture）。

### M10 历史 + Demo + 可选沙箱（F-013, F-014, R-004）

任务：

1. ProjectHistory：列任务、重开、replan。
2. DemoMode：稳定 demo 任务 + fixture（不依赖上游在线）。
3. 可选 Sandbox：默认关、需审批、白名单、超时、限目录、日志存证据。

验收：

- 可重开完成任务看报告/证据（F-013）。
- Demo 可离线运行（F-014）。
- 测试：`test_sandbox_guard.py`、`test_demo_fixtures.py`。

### M11 RepoDiscovery 仓库自动发现（F-001, F-015, R-001/R-002）

任务：

1. `models/repo_discovery.py`：`RepoCandidate` 等；放宽 `models/task.py`、`validators.py` 的 `repo_urls` 至 0-5（可选）。
2. `adapters/repo_discovery/github_search_adapter.py`：GitHub Search API（sort=stars），`GITHUB_TOKEN` 仅从 env，失败降级脱敏。
3. `workflows/nodes/repo_discovery.py`：LLM 关键词 → 搜索 → LLM 相关性重排 → 合并用户种子；插入 PlanMode 图 `task_intake → repo_discovery → plan_builder`。
4. 候选随 Plan 持久化；`GET/POST /api/tasks/{id}/repo-candidates`（列出/选中写回 `task.repo_urls`）；approve 前必须至少选 1 个仓库。
5. 前端：TaskCreate `repo_urls` 改可选；PlanReview 候选选择面板（stars/简介/相关度，选 1-5）。

验收：

- 仅给研究目标即可创建任务并在 PlanReview 选择候选仓库（F-015）。
- 发现仅取元数据、不克隆；克隆仍受 `allow_repo_clone` 审批（R-004）。
- 上游全 mock；离线/DemoMode 用预烤候选可跑。
- 测试：`test_github_search_adapter.py`、`test_repo_discovery_node.py`、`test_repo_candidates_flow.py`、`test_repo_url_validation.py`（空列表合法）。

### M12 前端体验基线（P-001~P-009, F-009~F-013）

状态说明：M12 已产生部分信息层级、文案和状态引导基线，但未完成“全量重构”。已落地组件继续保留；剩余页面拆分、双工作台和路由重构统一进入 M16，避免在旧路由结构上重复施工。

目标：在不改后端契约、不弱化证据链/审批门控的前提下，系统性解决当前前端的三个主要问题：

- 页面排布冗杂：信息并列堆叠，缺少主次和页面级任务焦点。
- 术语对齐过多：`PlanMode`、`ExecuteMode`、node id、PRD ID、tool/risk 等内部术语暴露过多。
- UI 引导不明显：用户不清楚当前状态、阻塞原因、下一步行动和结果入口。

#### Step 1：信息架构与设计规则统一

任务：

1. 建立全站 UI 文案映射表：内部术语 → 用户可理解中文文案，例如 `PlanMode → 调研计划`、`waiting_user → 等待你确认`、`repo_ingest → 读取仓库资料`。
2. 定义页面统一信息层级：`PageHeader / StatusGuide / PrimaryWorkArea / SupportingPanel / SecondaryNavigation`。
3. 定义状态引导规范：每页顶部必须回答“现在在做什么、为什么不能继续或建议下一步、点击哪里推进”。
4. 定义复杂信息展示规则：默认展示摘要和待办，技术细节、日志、证据 ID、node id 放 tooltip / drawer / collapsible / advanced tab。
5. 将 `.claude/skills/figma-create-design-system-rules` 中适合 MO 的设计系统规则沉淀到 `MO_Frontend.md` 和 `.claude/rules/mo-frontend.md`。

验收：

- `MO_Frontend.md` 有明确的信息层级、术语映射、页面引导规则。
- 后续页面不再在首屏直接暴露 PRD ID、node id、tool name 等内部术语。
- 不新增运行时功能，不改 API 契约。

#### Step 2：全局布局与可复用引导组件

任务：

1. 抽象全局页面骨架组件，建议包括：`PageHeader`、`StatusGuide`、`NextActionBar`、`SectionTabs`、`SupportingDrawer`、`EvidenceSummary`。
2. 统一 loading / error / empty / blocked / success 状态展示，保留现有 `QueryState` 并按需要增强。
3. 统一操作区：主 CTA 只保留一个，次要动作使用 outline/ghost，危险动作使用 destructive + 二次确认。
4. 建立状态颜色与图标规则：amber=等待用户、blue=运行中、emerald=完成、red=失败、slate=待定/跳过。
5. 保持 TanStack Query 为服务端状态真相源，Zustand 只保留 UI 草稿和选中状态。

验收：

- 新公共组件能服务 TaskCreate / PlanReview / Workflow / Report / History。
- `waiting_user` 有统一高亮与下一步引导。
- `npm run build` 通过；移动端与宽屏不出现明显重叠或溢出。

#### Step 3：核心页面逐页重构

任务：

1. `TaskCreatePage`：首屏聚焦“你想调研什么”；repo URL 明确可留空；权限/模板改为辅助或高级设置。
2. `PlanReviewPage`：首屏显示计划是否可批准；候选仓库、澄清问题、计划步骤、权重拆成清晰分区/tabs；步骤默认用业务文案。
3. `WorkflowPage`：顶部显示执行状态摘要；React Flow 节点只显示短标题和状态；日志、证据、错误放右侧 drawer；有待确认节点时主 CTA 直达审批。
4. `ReportPage`：默认展示摘要、关键结论、风险提醒和证据入口；完整 Markdown 放预览/编辑 tab；pending/weak evidence 用 warning 区块呈现。
5. `HistoryPage`：每条历史优先展示目标、状态、时间和下一步入口；技术 metadata 次级展示；保留打开/重开/删除能力。
6. `ComparisonPage`：突出权重总和、排名、局限和证据入口，避免把所有维度解释同屏堆叠。

验收：

- 每个页面都有清晰主行动和下一步提示。
- 内部术语默认不出现在主 UI；必要时在详情区保留。
- 证据、claim label、pending/weak 状态仍清晰可见。
- 不绕过 PlanMode、审批门控或后端状态真相源。

#### Step 4：视觉 polish、可访问性与验收

任务：

1. 统一间距、标题层级、按钮密度、卡片/section 使用方式，避免卡套卡和无意义装饰。
2. 检查移动端、窄屏、宽屏下文本不溢出、不遮挡，长目标/长仓库名可换行或截断。
3. 检查 keyboard focus、dialog 可关闭、危险操作二次确认、状态不只靠颜色表达。
4. 使用 demo task 跑完整前端浏览路径：创建/计划/工作流/对比/报告/历史。
5. 只在交互复杂处补前端测试；核心契约继续依赖后端测试和 `npm run build`。

验收：

- `npm run build` 通过。
- 关键页面 loading/error/empty/blocked/success 状态完整。
- Demo 任务在当前 legacy 路由 `/history` 与 task report/comparison/workflow 页的展示可用于演示；M16 迁移后按 canonical routes 验收。
- 前端没有硬编码模型/key/base URL；API 地址仍来自 `VITE_API_BASE_URL`。

### M13 架构与持久化加固 ✅（F-003, F-010, F-019, R-001~R-004）

完成时间：2026-07-10。实现证据：CAS durable lease、单赢家 interrupt decision、startup reconciliation、执行中 cooperative replan、checkpoint resume、真实 `report_writer`、plan-version report operation 与 report existence gate；根目录后端回归 `351 passed`。

目标：先修复当前 workflow 的真实性、重启恢复和需求契约问题，为 Research Report V3 与 Agent tool 调用提供可靠底座。

任务：

1. 建立 durable execution lease/pending interrupt（或等价表），将进程内 registry 降为缓存；实现启动 reconciliation。
2. 使 `EXECUTING -> REPLANNING -> WAITING_USER_APPROVAL -> EXECUTING` 真实可达并支持 pause/resume 幂等。
3. 将真实报告编排移入 `report_writer` workflow node；移除图外未跟踪 background report 作为完成条件。
4. 为 node/tool/report 写入幂等键与版本边界，保证重启/重试不重复副作用或模型扣费。
5. 盘点并修正代码、测试和注释中的非规范/误用 PRD ID（如 `F1`、未定义或一号多义）。
6. 拆出 report orchestration 的接口边界，但不在本里程碑一次完成所有报告 V3 UI。

验收：

- kill/restart fixture 后 waiting approval 和可恢复 execution 不丢失、不重复执行。
- execution 中 replan 的 API、状态、event 和 resume 测试通过。
- workflow 的 report node 完成后才可进入 report draft/review 状态。
- GET report 保持无副作用；所有既有后端测试和新增 durability 测试通过。

### M14 科研产物与报告 V3 ✅（F-018~F-020, P-007, P-011）

完成时间：2026-07-11。实现证据：六类 append-only typed artifacts、五张 V3 表、operation-first 单事务 report orchestration、八 section snapshot renderer、六维 deterministic quality gate、富 artifact 索引/版本/结构化 diff API、typed feedback/idempotent artifact/section/full regeneration 与确认时 gate 复查。旧版 M14 曾记录默认全量后端回归 `462 passed, 2 skipped`；reader-ready 工作流已替换原有真实模型验收语义，当前完整中文报告、定向 depth 再生成与幂等复用的 live lane 仍待成功跑通。

目标：让输出从仓库参数说明升级为可审阅的科研问题、证据地图、方法评估、实验计划与决策建议。

任务：

1. 定义并迁移 `ResearchArtifact`、`ReportSnapshot`、`ReportQualityEvaluation` schema/table/repository。
2. 实现 ResearchBrief、ResearchLandscape、EvidenceMap、MethodAssessment、ExperimentPlan、DecisionMemo builders。
3. 实现 deterministic schema/claim/evidence/critical-gap validators。
4. 拆分 narrative renderer、quality gate、snapshot persistence 和 orchestration；legacy 13 sections 只保留兼容读取。
5. 实现 artifact/section 定向再生成、反馈保留、版本比较和报告确认阻塞规则。
6. 建立 20-30 个 representative fixture regression cases，覆盖四类报告模板与失败情形。

验收：

- 任一非 pending 关键 claim 缺 evidence 时无法确认报告。
- 矛盾、覆盖缺口、限制和 falsification criteria 可被结构化读取并出现在报告中。
- 定向再生成只创建目标新版本，上一版本与反馈仍可读取。
- 质量评估按维度保存；critical gate 不能被总分覆盖。
- 24 个离线 fixture 构成四模板 x 六条件完整矩阵；默认 pytest 不联网、不扣费。
- M14 只交付后端 schema/service/storage/API；ResearchArtifacts/Report V3 UI 与 canonical routes 仍由 M16 完成。

#### M14 读者报告升级补充（2026-07-29）
- 2026-08-10 增加 durable report progress 只读投影与工作流进度卡：覆盖证据/产物、大纲、证据包、八章撰写、grounding/pedagogy、编辑、最终校验；显示耗时、动态估时区间、长响应、后台继续与恢复提示，不建立第二套前端状态真相源。
- 2026-08-11 收紧报告修复边界并降低重复审阅：跨来源句按 evidence group 逐子句核验，确定性失败坐标并入首次 grounding 修复；模型仍返回完整候选章，但服务器只合并被点名句子并冻结其余 prose/kind/binding；最终 grounding 只调用变更章节，未变章节复用精确句子哈希与绑定判断。

- 在 artifact-first 真相源之上增加读者大纲、章节证据包、长文叙事、grounding/pedagogy/editor 复审和 reader-ready 投影；最终文章本身教授概念、机制、差异、权衡与开放问题，数据细节退到精确版本证据页。
- 五条模型逻辑路由为 `report_outline`、`report_section`、`report_grounding`、`report_pedagogy`、`report_editor`；章节并发与大纲尝试分别由 `REPORT_NARRATIVE_CONCURRENCY`、`REPORT_OUTLINE_MAX_ATTEMPTS` 控制。
- generation stage 按输入指纹持久化，服务重启和定向再生成复用已完成付费阶段；版本追加而不覆盖，旧 schema 1.0 与 cached legacy report 保持兼容读取。
- 新增指定版本 evidence-index 零写 GET 与前端报告/证据双向导航；文章不泄露 raw UUID，支持/矛盾/缺口关系在证据页溯源。
- 新增 12 个具名 reader-ready 离线回归场景，与既有 24 个四模板质量矩阵互补。真实模型 lane 继续默认关闭，只能在用户批准后显式启用。

### M15 Agent 对话与 skill/tool runtime（F-016~F-017, P-010）

目标：提供独立持久化对话入口，让 Agent 通过 skills/tools 复用已有后端能力，同时保持固定任务 workflow 的严格性。

任务：

1. 实现 conversation/message/tool-call/approval/event 持久模型、repository、service 和 SSE 续传。
2. 实现 SkillRouter/SkillRuntime 与首批五个 skills；skill 只允许调用 registry 中声明的 typed tools。
3. 实现 `task_manage`, `plan_manage`, `execution_manage`, `research_read`, `report_manage` 领域工具组和统一结果 envelope。
4. 复用既有 Service、状态机、ModelGateway 和 evidence/report/artifact 能力；禁止 Agent 直连 Repository/Adapter/shell。
5. 实现 mutating tool 审批、幂等、审计、错误恢复、task/evidence link 与 turn resume。
6. 建立 deterministic routing/tool contract 测试与对话质量评估，模型/上游默认 mock。

验收：

- 对话可创建/查询/推进固定任务，且不绕过 PlanMode 或 R-004。
- 进程重启和 SSE 断线后消息/tool call 顺序可恢复，不重复执行。
- 每个 mutating tool call 可追溯 skill/tool version、参数摘要、结果、审批和 evidence。
- 无权限/能力/证据时 Agent 明确返回 next action，不伪造成功或结论。

完成状态（2026-07-12）：M15 后端已落地。当前实现包含 6 张 Agent
持久化表、8 个 conversation HTTP/SSE 操作、5 个版本化 skill、18 个 typed
domain tools、最多 6 次 tool proposal 的有界 runtime、二级 skill routing、
approval CAS/exactly-once resume、startup reconciliation 与 task/evidence link。
模型调用统一走 ModelGateway capability routing；业务代码没有 Agent 专用 provider/profile
硬编码。生产工具契约由离线真实 FastAPI/SQLite/Service 测试覆盖；外部 live lane
只发送合成 fixture schema，并已通过配置的 DeepSeek API 验证。

### M16 前端与路由全量重构 ✅（P-001~P-011, F-016~F-020）

目标：形成 Agent 与 Research Tasks 两个平行工作台，消除 pathname 多路复用和巨型路由页，并接入科研产物/报告 V3。

分阶段状态（2026-07-14）：

- ✅ **M16-A Route and design foundations 已完成**：集中式 typed path builders、覆盖全部 `TaskStatus` 的 canonical route mapping、`createBrowserRouter` 对象路由、Global/Agent/Task layouts、独立 error boundaries、旧书签 redirects 与基础路由测试已经落地。
- ✅ **M16-B Agent workspace 已完成**：conversation API/types、可续传 SSE controller、服务端顺序消息时间线、typed tool/approval/error cards、context drawer、Agent integration tests 与移动端会话抽屉已经落地；“动态研究图谱”会话索引、Agent 新建入口、安全连接诊断、有限动效与 reduced-motion/mobile 降级也已关闭视觉检查点。
- ✅ **M16-C Research Task workspace 已完成**：任务页已拆为 canonical thin routes + feature views；坐标脊柱式 stage rail、Plan/Workflow、六类 ResearchArtifacts、Evidence 关系与深链、编辑式 Comparison、Report V3 版本/质量/反馈/定向再生成、只读 Settings、route-level lazy loading 和 legacy cleanup 均已落地；工作页面保持 A 强度，不运行常驻 WebGL。
- ✅ **M16-D Welcome and completion 已完成**：route-split `/welcome` 已交付四章节 DOM artwork + 透明 WebGL/Canvas、语义/静态 fallback、全局 motion、responsive/accessibility/performance polish、跨路由视觉统一、loader/landmark cleanup 与全量回归。

任务：

1. 建立 `createBrowserRouter` 对象路由、`routePaths`、status loaders 和 Global/Agent/Task layouts。
2. 将 `/` 重定向到 `/agent/new`；建立 `/agent/*`, `/tasks/*`, `/settings` canonical routes 和旧路径 redirects。
3. 将当前大页面拆为 thin route + feature containers/components；移除 pathname substring layout/page 模式判断。
4. 实现 Agent conversation 专用窗口、streaming/tool/approval/error 卡片及 task/artifact/evidence 深链。
5. 实现 ResearchArtifacts 和 Report V3 version/quality/targeted-regeneration 体验。
6. 保持 TanStack Query/Zustand 边界，补 route/status mapping 单测与关键 UI integration tests。
7. 逐路由迁移并验证深链、刷新、前进后退、loading/error/empty/waiting_user 和响应式布局。
8. 统一采用“动态研究图谱”视觉语法：白灰阅读面、钴蓝结构线、坐标/编号系统、有限黑色转场与线稿到填充的状态动效；B 强度仅用于欢迎、入口、空态和短转场。

验收：

- `App.tsx` 不再是散落 URL 与页面模式判断中心；所有导航使用 typed path builders。
- Agent 与 Task 工作台可独立加载，且服务端状态仍是唯一真相源。
- 旧书签正确 redirect，无双实现或循环重定向。
- `npm run build` 和路由/关键交互测试通过；移动端不溢出。

#### M16-A 完成检查点（2026-07-13）

在 `apps/web` 执行：

```powershell
npm.cmd run test
npm.cmd run lint
npm.cmd run build
rg -n "pathname\.includes|endsWith\('/report|to=\{?`?/tasks/|href: '/history'" src
```

验证证据：

- `npm.cmd run test`：64 个 contract tests + 57 个 Vitest tests，共 121 个测试通过。
- `npm.cmd run lint`：退出码 0，0 warnings。
- `npm.cmd run build`：退出码 0，Vite 成功转换 2764 modules。
- 精确禁用模式扫描确认 active route graph 与 active Report chain 无 pathname page-mode routing 或散落的迁移内导航字符串。扫描仅保留 6 个已审阅命中：orphan `components/layout/AppLayout.tsx` 中 5 个命中，以及 `NextActionBar.tsx` 文档注释中 1 个命中；二者不在 active route graph 中，按计划留给 M16-C Task 9 清理。
- M16-A 只关闭路由/设计基础检查点；Agent UI、ResearchArtifacts/Report V3 UI 与 `/welcome` 仍分别归 M16-B、M16-C、M16-D，未标记完成。
- `docs/context/MO_Frontend.md` 在根工作区仅存在为被 `docs/` ignore 的用户本地镜像，且从未被 Git 跟踪；本检查点未复制、修改或 force-add 该文件，提交只更新已跟踪的 `MO_DevPlan.md`。

#### M16-B 完成检查点（2026-07-13）

实现范围与需求映射：

- F-016：`/agent/new` 与 `/agent/:conversationId` 已接入持久会话创建、恢复、归档、分页消息和按服务端 sequence 续传的独立 Agent SSE；长会话按 `last_message_seq` 直接打开尾页并向前加载历史，`assistant.completed.message_seq` 精确定位持久化尾页，完成事件只在精确消息对账后清理流式草稿。
- F-017：消息时间线提供 typed tool、approval 与 error presentation；后端 read model 只投影脱敏 tool audit、当前 approval 和安全 failure envelope，不返回 raw arguments/result，未知失败默认不可重试，歧义恢复要求刷新审计/人工确认；审批和消息 mutation 均使用幂等键，审批状态只由服务端响应/事件推进，不乐观伪造成功；task/evidence 结果统一链接到 canonical Task routes。
- P-010：Agent layout、会话侧栏、composer、消息时间线与本地 context drawer 已形成独立对话工作台；TanStack Query 保存服务端资源，Zustand 只保存草稿、侧栏/抽屉开关等 UI 状态。
- R-001~R-004 保持不变：Agent 创建的固定研究任务仍进入 `PLANNING` 并复用既有 PlanMode/ExecuteMode 与审批门禁；`waiting_user` 必须显式处理；科研 claim/evidence 约束不在前端旁路；高风险动作只能通过 typed approval 恢复。

在 `apps/web` fresh 执行：

```powershell
npm.cmd run test
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

验证证据：

- `npm.cmd run test`：7 个 contract suites 中 64 个 contract tests 通过；26 个 Vitest files 中 257 个 tests 通过；合计 321 个测试，0 failed、0 skipped。
- `npm.cmd exec -- tsc -b --pretty false`：退出码 0。
- `npm.cmd run lint`：退出码 0，0 errors/warnings。
- `npm.cmd run build`：退出码 0，Vite 8.0.16 成功转换 2785 modules。
- 后端全量回归：529 passed、3 skipped；最终 Agent focused 回归（conversation API、真实 task bridge、tool sanitizer）：26 passed，覆盖 typed audit read projection、审批风险、失败恢复语义、真实工具摘要/下一步与 SSE failure envelope。
- production/test 分层安全审计确认：Agent production code 无 `dangerouslySetInnerHTML`、无 unrestricted `/api/tools` endpoint、无 `Repository`/`Adapter` coupling；`token/path/base_url/stack` 等 production 命中仅存在于脱敏规则与安全展示调用，tests 中的命中均为验证不泄漏的对抗性 fixtures。原始 tool arguments、secret、绝对路径和 stack 不作为业务展示内容。
- active router 已将 `/agent/new` 与 `/agent/:conversationId` 挂载到真实 Agent views；Agent 路由不再使用 `PlannedRoutePage`，Agent workspace 不渲染 Task `WorkflowPage`/workflow graph。Agent 生成的 task/evidence action 使用集中式 `routePaths.tasks.*`；`PlannedRoutePage` 仅保留在 M16-C/D 或其他未交付路由。
- 完成门禁覆盖：新建与恢复会话、sequence 去重与续传、分页持久消息对账、typed tool/approval audit presentation、非乐观审批恢复、canonical task/evidence links、archived/failed/waiting-user states，以及移动端 overlay drawer；侧栏/上下文抽屉不参与消息时间线列宽计算，并保留 focus/overflow guard。
- `docs/context/MO_Frontend.md` 仍是根工作区中被 `docs/` ignore 的用户本地镜像且未被 Git 跟踪；本检查点没有复制、修改或 force-add 该文件，只更新已跟踪的 `MO_DevPlan.md`。
- **范围边界**：M16-B 仅关闭 Agent workspace。M16-C ResearchArtifacts/Report V3 UI 与 M16-D `/welcome` WebGL/最终视觉和清理仍为 pending，未标记完成。

#### M16-B 动态研究图谱视觉检查点（2026-07-14）

- 会话列表保留真实持久化分页/归档行为，并增加 `C-01` 展示索引、active route、消息活动量、线稿 loading、empty 与安全连接诊断；展示序号不进入 API/cache/persistence。
- 连接诊断区分未配置、服务不可达和 typed API error，只使用安全恢复字段，不展示 base URL 值、raw detail、stack、token 或绝对路径。
- `/agent/new` 已改为白灰场、钴蓝结构线、非对称编辑标题、编号 prompt slices 与线稿到填充的有限动效；装饰 SVG 全部 `aria-hidden`/non-interactive，工作区不运行 WebGL。
- 安卓/窄屏采用功能优先降级：保留核心导航、会话 drawer、建议项和 composer，减少导航标签与视觉密度；桌面端为主要视觉验收面。
- fresh 前端门禁：64 contract tests + 267 Vitest tests，共 331 tests passed；TypeScript、ESLint 退出码 0；Vite 8.0.16 production build 成功转换 2787 modules。
- 合并前审查补强：typed resolution/next_action 再经过 `safeBusinessText`；窄屏保留 Agent/任务/设置全部全局入口；短屏 `/agent/new` 提供纵向滚动路径；sidebar 单独覆盖未配置且无 retry 的诊断状态。
- QA 截图：`docs/superpowers/qa/m16-b-agent-atlas-desktop.png` 与 `m16-b-agent-atlas-mobile.png`。该检查点之后 M16-C 已由下一节关闭；M16-D 仍为未完成状态。

#### M16-C 完成检查点（2026-07-14）

实现范围与需求映射：

- P-001~P-006、P-008~P-009：Task list/create、Plan、Workflow、Artifacts、Evidence、Comparison 与只读 Settings 已迁移到独立 feature views；TaskLayout 以服务端状态决定 stage availability，`REPORT_DRAFT`、`REVIEW_REQUIRED`、`DONE` 开放全部研究输出阶段。
- P-007、P-011、F-018~F-020：六类版本化 ResearchArtifact、provenance/evidence coverage、snapshot/section deep links、quality dimensions/blockers、feedback 与 artifact/section targeted regeneration 已接入；历史版本只读，新版本后果与幂等重试语义明确。
- R-001~R-004 保持不变：Plan readiness 不自动执行；Workflow 的 `waiting_user`、审批与 SSE 对账仍由服务端推进；claim label、weak/missing evidence、contradiction、pending 与 blocker 不被 UI 隐藏；Settings 不泄露模型配置值。
- 所有 canonical work surfaces 已采用 React Router lazy modules；旧六个巨型 task pages、legacy pathname report component chain 和 orphan `AppLayout` 已删除。`/history` 与旧 report bookmarks 仅保留集中式 redirect。

验证证据：

- `npm.cmd run test`：62 个 Node contract tests + 343 个 Vitest tests，共 405 个测试通过，0 failed、0 skipped。
- `npm.cmd exec -- tsc -b --pretty false`：退出码 0。
- `npm.cmd run lint`：退出码 0，0 errors/warnings。
- `npm.cmd run build`：退出码 0，Vite 8.0.16 成功转换 2826 modules；main chunk 462.13 kB，各 Agent/Task/Settings route 独立分块，无 500 kB warning。
- 默认后端全量回归：541 passed、3 skipped，默认测试未联网、未调用付费模型。
- forbidden scan 仅在集中式 `legacyRoutePaths`、显式 redirect route 与 redirect tests 中保留 `/history`、`report/full`、`report/data`、`report/evidence`；active production code 无 `pathname.includes` 或 `getReportViewMode`。
- Playwright 离线 Demo QA 覆盖 Task list、Plan 四个 tabs/六个步骤、Workflow、六类 Artifacts、Evidence target deep-link/reload、Comparison、Report overview/section/new-version dialog、Settings、back/forward 和 legacy redirects；1440×900、390×844 均无 body overflow，移动端内部滚动可达页面底部，console/page/network errors 均为 0；reduced-motion 匹配且无长动画运行。
- **范围边界**：M16-D `/welcome` WebGL/Canvas、semantic/static fallback 与最终跨路由视觉/性能统一仍为 pending；M16-C 不将其提前标记完成。

#### M16-D 完成检查点（2026-07-15）

实现范围与需求映射：

- P-001~P-011、F-016~F-020：Global/Agent/Task canonical surfaces 的最终 landmark、loader fallback、responsive 与 route transition 边界已统一；Agent/Task 仍以 typed API 和服务端状态为真相源，Welcome 纯展示层不推进业务状态。
- F-010：Welcome 四章解释问题边界、证据追溯、受控执行和版本化结论；WebGL 只提供研究结构与深度，不承载必需文本或控件。
- R-001~R-004 保持不变：Welcome/动效不绕过 PlanMode、审批、claim/evidence 或 `waiting_user`；Canvas 生命周期不参与状态确认。
- 六张交付 WebP 已固定同名路径并进入 production bundle，总计 478,406 bytes。paper grain 为 1024x1024 opaque；四张章节图和 fragment mask 为 1254x1254 alpha。native 2048x2048 分辨率缺口记录为可后续同名替换的美术项。
- Welcome 使用 DOM artwork stage + transparent lazy Canvas + semantic DOM；normal/loading/error/static paths 只挂载一套 raster artwork。四张章节图由纯 presentation model 驱动，reduced motion 显示离散静态姿态且跳过 Canvas。

Fresh 前端门禁：

```powershell
npm.cmd run test
npm.cmd exec -- tsc -b --pretty false
npm.cmd run lint
npm.cmd run build
```

验证证据：

- `npm.cmd run test`：62 个 Node contract tests + 435 个 Vitest tests，共 497/497，0 failed、0 skipped。
- TypeScript 与 ESLint 退出码 0；Vite 8.0.16 production build 转换 3400 modules。main chunk 466.65 kB，无 500 kB warning；Welcome route、R3F 和 Three 保持 lazy chunks。
- architecture/safety scan：legacy strings 仅在集中式 redirect/path 定义和测试；production 无 `dangerouslySetInnerHTML`；Three/R3F/Drei production imports 仅位于 `features/welcome`；obsolete component 名称只存在于负向架构测试。
- 生产预览 `http://127.0.0.1:4180` 覆盖 390x844、768x1024、1280x800、1440x900、1600x1000。每个视口均为一个 `main`、一个 normal Canvas、零 body/main 横向溢出，六张素材加载成功，活动图 opacity 0.88，双 CTA 与下一章标记可见。
- 四个 scroll sample 依次激活 problem/evidence/control/version 图；1440 Canvas 约 14.7 万非零像素，350 ms 后 frame hash 改变。`/welcome -> /agent/new -> back/forward -> /tasks` 验证 Canvas 1→0→1→0，Agent/Task API 均返回 200。
- 真实 reduced-motion 浏览器上下文匹配成功：Canvas 0、static fallback 1、stage `data-reduced-motion=true`，装饰 animation 为 `none`，零横向溢出。页面错误和请求失败为 0。
- 已审阅 390/768/1280/1440/1600 normal screenshots 与 1440 reduced-motion screenshot；截图保留在未跟踪的 `output/playwright/m16-d/`，不进入提交。
- 已知限制：固定 `three@0.185.1`、`@react-three/fiber@9.6.1` 初始化会输出一个上游 `THREE.Clock` deprecation warning；ReadPixels QA 会触发 Chromium GPU stall instrumentation warning；强制 WebGL context failure 未保留真实浏览器截图，但组件/生命周期/error-boundary tests 覆盖 fallback。

#### M16-B Agent 交互可靠性补强（2026-07-14）

- 空会话 loading 已移除四条伪 conversation skeleton，改为单一可访问连接状态；普通 REST 请求有 10 秒安全 timeout 和可重试诊断，SSE 仍独立续传。
- 首次发送在 conversation 创建后立即写入内存 handoff 并跳转对象路由，再使用同一幂等键提交消息；持久 user message 按 `idempotency_key` 精确替换 handoff，传输失败复用原 identity，不重复创建会话或消息。
- 创建阶段、提交/接收阶段和首个 Assistant delta 前均有可见状态；对话 UI 收束为 `52rem` 居中阅读列、紧凑浅色 user message、无外层卡片的 Assistant 正文和列内 failure recovery，替换旧版全宽红色错误面板与深色横幅消息。
- ModelGateway 新增安全失败分类和 `ModelCallError.code`；runtime 持久化具体安全码，模型配置缺失也会结束 turn；provider 文本、key、base URL、模型名和 stack 不进入事件或前端。生产 `select_skill` 现在校验返回值属于传入目录，opt-in live lane 不再覆写该路径。
- fresh 前端门禁：64 contract tests + 278 Vitest tests，TypeScript、ESLint、Vite build 全绿，Vite 8.0.16 转换 2787 modules。后端 Agent focused suite `63 passed`；默认离线全量 `551 passed, 3 skipped`。
- 本轮已用隔离 SQLite、真实 FastAPI/Vite、仅指向本机失败端点的 ModelGateway 配置和 Playwright 完成 desktop/mobile/reduced-motion 复验：空历史、创建中、即时路由、handoff、单次持久消息、安全 failure recovery 与 Assistant Markdown 全部通过；desktop 阅读列 832px、failure 784px、user message 382px，390px mobile 无横向溢出，reduced-motion 无限动画为 0，page/console errors 均为空。证据截图位于 `output/playwright/m16b-*.png`。经 R-004 批准的一次生产 `select_skill` live probe 在无重试、无工具调用条件下真实返回目录内 `evidence-qa@1`；完整 3-call live Agent tool/approval lane 仍未运行，不将单次 selection 扩大解释为整链验收。
- 范围边界不变：M16-C Research Task workspace 与 M16-D `/welcome`/最终统一仍为 pending。

## 3. 依赖关系图

```text
M1 ──> M2 ──> M4 ──> M6 ──> M7 ──> M8 ──> M9 ──> M10
       │              ▲       ▲
M3 ────┘              │       │
M5 ───────────────────┴───────┘
M1-M11 ───────────────────────────────────────────────> M12
M1-M12 ──> M13 ──> M14 ──> M15 ──> M16
```

- M3 依赖 M1 的契约（可用 mock 并行）。
- M5 (ModelGateway) 是 M6/M7/M9 真实智能的前置。
- M9 上游接入放最后，前期用 fixture。
- M12 的已完成公共 UI 基线被 M16 复用；停止继续扩大旧路由结构。
- M13 先提供 durable service/workflow 底座；M14/M15 不应绕过它自行保存控制状态。
- M14 先固化 ResearchArtifact/Report V3 契约，M15 Agent 才能以 tools 稳定读取/推进这些产物。
- M15 后端/API 可与 M16 的路由骨架和 Agent 静态 UI 并行，但契约集成按 M15 完成状态验收。

## 4. 跨里程碑的恒定约束（每个 PR 都要守）

- 不绕过 PlanMode；高风险动作 interrupt 审批（R-001/R-004）。
- 关键 claim 有 evidence_ids 或 pending（R-003）。
- 模型名/base_url/key 不硬编码（F-012）。
- 上游当可替换 adapter，产出转 EvidenceItem（Tech §5）。
- 每个 feature ≥1 happy-path 测试或 fixture（DoD）。
- PR 描述标注实现的 PRD 需求 ID（DoD）。

## 5. 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 上游依赖与主 venv 冲突 | 后端装不起来 | 隔离 venv + subprocess / HTTP 服务（Backend §7.1） |
| Python 3.13 个别 wheel 不兼容 | 安装失败 | 必要时为上游单建 3.11 venv |
| 模型 API 成本/限流 | 演示中断 | 低成本档 + DemoMode fixture + 限流配置 |
| LangGraph 副作用重复 | 二次克隆/扣费 | 节点幂等 + checkpoint（Backend §6.3） |
| 联网/PDF 不稳定 | 调研失败 | adapter 失败包成 MO 错误 + 降级 pending |
| Agent 绕过固定工作流 | 审批/证据失效 | tool 仅调 Service；状态机与审批在服务端重复校验 |
| 进程内运行状态丢失 | 卡死或重复副作用 | durable lease/interrupt + startup reconciliation + idempotency |
| 报告总分掩盖证据缺失 | 科研结论不可信 | deterministic critical gates 先于维度评分 |
| 前端路由一次性重写回归 | 深链/状态跳转失效 | canonical paths + redirects + 分路由迁移与测试 |

## 6. Definition of Done（汇总 PRD §6）

一个 feature/PR 完成当且仅当：映射到 PRD ID、不绕过 PlanMode、存证据、保留标签、不硬编码模型、校验 URL/命令边界、有类型化请求/响应、≥1 测试或 fixture、无 run log 不声称复现成功、需审批时不静默继续。

## 7. M16 完成时的下一步建议（历史，当前见文首）

1. 基线已跑通：M1-M11 均有当前实现，后续改动应优先小步复查，不大范围重写后端。
2. M13 durable execution/replan/report node 与需求 ID 对齐已经完成；后续能力复用该控制面，不另建旁路状态机。
3. M14 已把科研价值落到结构化 ResearchArtifacts、报告 V3 和质量门禁；后续能力必须复用该版本/反馈/质量契约。
4. M15 Agent 后端能力循环和 M16-A/B/C/D 全部检查点已经通过；双工作台、ResearchArtifact/Report V3 UI 与 Welcome completion 现在形成完整前端基线。
5. 后续新增里程碑必须另建逐文件、TDD、可勾选计划。1254x1254 alpha 美术可在不改代码契约的前提下同名替换为 native 2048x2048；替换后仍需重跑 asset manifest、byte budget、production build 与多视口截图验收。

实施入口约束：M13、M14、M15、M16 是四个可独立评审的子项目。开始对应代码前 MUST 分别创建逐文件、TDD、可勾选的实施计划（默认 `docs/superpowers/plans/YYYY-MM-DD-<milestone>.md`），不得用本里程碑摘要直接授权一次性大改。M15 后端与 M16 路由骨架可并行，但共享 schema/path/API 变更必须先冻结版本化接口并设置集成检查点。

M15 最终验收证据（2026-07-13）：durability hardening 后的 focused suite
`88 passed`；默认完整后端回归 `527 passed, 3 skipped`；应用级 synthetic
DeepSeek live lane `1 passed`。live lane 真实经过 FastAPI、SQLite、runtime、
approval/exactly-once resume 与 event persistence，最多 2 次模型调用；默认回归
不联网、不扣费且无 warning。
