# 测试套件冗余审计（2026-09-21）

## 1. 结论与范围

基于工作区代码（基线 commit `ec17ed3`）做静态比较、生产入口核对与现有套件运行。**确认 10 个完整用例可在保留指定替代覆盖的前提下整合：后端 4 个、前端 6 个。没有证据支持删除整套后端报告、Agent 或审批测试。** 本轮仅报告，未修改或删除任何测试、业务代码。

还识别了弱断言、部分重复源码检查和重复 fixture；它们与“可以直接去掉的完整重复用例”分开列出。静态相似度仅用于筛选，最终判定比较输入、入口、断言及故障窗口。没有测覆盖率或 mutation score，也没有做删前/删后的性能对比，因此不承诺整合后显著提速。

盘点：后端 90 个 `test_*.py`、945 个顶层测试函数（参数化后实际用例更多）；前端 5 个 Node contract 文件、71 个 Vitest 文件。根/API 两个 pytest.ini 是不同工作目录的入口，不会自动把所有测试运行两遍。

## 2. 本轮验证

| 范围 | 命令/方式 | 结果 |
|---|---|---|
| 后端离线全量 | 根目录 `apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider --basetemp=<新临时目录>`；三个 live 环境开关均设 `0` | **1236 passed, 3 deselected**，890.31 秒，exit 0 |
| 前端源码契约 | `apps/web` 中 `npm run test:contracts` | **62 passed**，exit 0 |
| 前端 Vitest | `apps/web` 中 `npm run test:unit` | **71 files / 472 passed**，约 92 秒，exit 0 |
| 前端 lint | `npm run lint` | exit 0 |
| TypeScript + 生产构建 | `npm run build`（内部 `tsc -b && vite build`） | exit 0；有插件耗时提示，无构建失败 |

使用本机已有依赖，未安装依赖、未启用 live lane。后端模型/网络走既有离线 fixture；没有据此认定供应商、真实仓库摄取或完整报告 live chain 通过。未进行浏览器视觉复测。

文档维护另行核对：18 份新增/修改 Markdown/env 文档的本地链接与 UTF-8 检查通过；后端示例51项、前端示例1项有效赋值与原版本完全一致，未改配置默认值；`git diff --check` 通过。生产代码和测试文件无本轮 diff。

## 3. 确定可整合的 10 个完整用例

这些是低风险维护项（P3），均须保留右侧覆盖。行号指本轮未改动的测试文件。

### 后端：4 个

路径均位于 `apps/api/mo_api/tests/unit/`。

| ID | 重复方 | 保留方 | 判定证据 |
|---|---|---|---|
| B1 | [test_model_recipes.py](../../apps/api/mo_api/tests/unit/test_model_recipes.py):254 `test_select_need_reasoning_returns_flash_when_thinking_slot_is_flash` | [test_model_gateway.py](../../apps/api/mo_api/tests/unit/test_model_gateway.py):245 同名测试 | 去 docstring 后函数 AST 完全相同：相同 role map，调用 `select(need_reasoning=True)`，断言 Flash ID 与 reasoning=false。fixture 的额外配置不参与此路径 |
| B2 | test_model_recipes.py:246 `test_select_need_json_uses_fast` | test_model_gateway.py:772 `test_select_need_json_uses_fast_role` | 同角色 fixture、同 `select(need_json=True)`，都只断言返回 deepseek-flash；差异仅赋值写法 |
| B3 | test_model_recipes.py:250 `test_select_empty_uses_fast` | test_model_gateway.py:766 `test_select_empty_uses_fast_role` | 同 `select()` 入口与相同 profile ID 断言 |
| B4 | test_model_recipes.py:180 `test_discovery_brief_shape` | 同文件:161 `test_recipe_catalog_values` 中 discovery.brief 参数项 | catalog 已覆盖 role、thinking、json_mode、max_tokens、timeout、tool_calling 六个字段，并多检查 recipe ID |

职责建议：gateway 文件保留低层 select/路由规则，recipes 文件保留完整 catalog、配方执行和未知 recipe/role 错误；无需删除任何生产兼容入口。

### 前端：6 个

| ID | 重复方 | 保留方 | 判定证据 |
|---|---|---|---|
| F1 | [ornament-contract.test.mjs](../../apps/web/tests/ornament-contract.test.mjs):28 `visual/index.ts exports OrnamentLayer` | [visual-ornament-contract.test.mjs](../../apps/web/tests/visual-ornament-contract.test.mjs):28 `visual/index.ts exports OrnamentLayer and VisualGuideCard` | 前者只匹配名字，后者要求完整 export 语句，严格包含前者 |
| F2 | ornament-contract.test.mjs:45 `index.css contains ornament layer contract` | visual-ornament-contract.test.mjs:102、108 | 前者只查 layer/content 类名，后者检查同名 CSS block 内的 z-index/pointer-events/min-width |
| F3 | ornament-contract.test.mjs:51 `index.css contains prefers-reduced-motion` | [accessibility.test.tsx](../../apps/web/src/app/accessibility.test.tsx):128（145–147 行断言） | 同读 index.css；完整 reduce media query 与 duration 断言包含关键词存在检查 |
| F4 | ornament-contract.test.mjs:73 `OrnamentLayer.tsx contains aria-hidden` | visual-ornament-contract.test.mjs:61 `renders aria-hidden="true"` | 相同源文件与完全相同正则 |
| F5 | ornament-contract.test.mjs:78 `OrnamentLayer.tsx contains pointer-events protection` | visual-ornament-contract.test.mjs:66 `uses mo-ornament-layer CSS class`，同时保留:102 CSS 属性断言 | 两者实际都仅匹配 `/mo-ornament-layer/`，前者并未额外检验 pointer-events |
| F6 | visual-ornament-contract.test.mjs:88 `uses pointer-events-none via mo-ornament-layer CSS` | 同文件:102 `defines .mo-ornament-layer with z-index: 0 and pointer-events: none` | 同一 pointer-events 正则在综合测试中重复，后者另查层级与 user-select |

这些检查本身很快，收益主要是减少维护重复。两个 ornament 文件仍各有独立断言，不建议直接删除整个文件。

## 4. 弱断言：应修正保证，不能当作安全删减

优先级 P2。测试能通过，不代表它验证了名称所声称的行为。

| 位置 | 问题证据 | 处理建议/需保留覆盖 |
|---|---|---|
| [test_report_context.py](../../apps/api/mo_api/tests/unit/test_report_context.py):61 `test_report_context_includes_plan_when_present` | 未创建 Plan，72 行断言反而为 `ctx.plan is None` | 将现行为改名/并入空上下文；单独补有真实 Plan 的聚合断言 |
| [test_report_v2.py](../../apps/api/mo_api/tests/unit/test_report_v2.py):270 `test_risks_section_has_grouped_content` | 与179行的13章节测试相同生成准备；282行找 risks，284行只断言非空，没有分组检查 | 若仅守存在性可并入章节集合；若保留分组要求，增加不同影响风险 fixture 与分组断言 |
| test_report_v2.py:198 `test_evidence_appendix_groups_by_source_type` | 无多 source_type 证据输入；只查 pending/claims、evidence_ids 非 None | 构造两类来源检查组成员；保留 [test_report_evidence.py](../../apps/api/mo_api/tests/unit/test_report_evidence.py):69 底层 digest 分组测试，但它不替代报告组装层 |
| test_report_v2.py:244 `test_no_repro_success_without_run_log` | reproducibility 非 pending 分支直接 `pass`（258–260），恰可能放过需捕获的违规输出 | 显式确认 fixture 无 run_log，再无条件检查输出；保留 [test_artifact_validation.py](../../apps/api/mo_api/tests/unit/test_artifact_validation.py):194、203 的确定性 run-log 门禁 |
| [types/agent.test.ts](../../apps/web/src/types/agent.test.ts):268 `accepts fixtures matching every public M15 Agent schema` | 对本文件自建对象只断言 `toBeDefined()`，没有运行生产 validator | 移除运行时空断言前保留 `satisfies` 的编译检查 |
| types/agent.test.ts:295 `keeps required and nullable message and mutation boundaries` | 316–319 行只是确认刚赋的字面量 | 保留 `@ts-expect-error` 和类型边界；由 TypeScript build 验证，不把 Vitest 通过当 schema 验证 |
| [types/reportV3.test.ts](../../apps/web/src/types/reportV3.test.ts):62 `preserves blocking issue targets independently from aggregate score` | 仅检查本文件硬编码的72/false/claim-1，不调用质量逻辑 | 保留类型 fixture、同文件 canonical 常量测试，以及 [QualityGatePanel.test.tsx](../../apps/web/src/features/report/QualityGatePanel.test.tsx):24、36、62 的真实展示/阻断行为 |
| visual-ornament-contract.test.mjs:174 `supports ornamentLabel prop that defaults to false`；:201 `has decorativeLabel prop (default true)` | 只匹配可选 prop 类型，未验证默认值 | 增加未传 prop 的实际渲染检查；现无完整替代覆盖，不能直接算冗余 |

## 5. 部分重复、源码检查与准备代码

### 前端源码/行为重叠（P3，先迁移独有断言）

- [report-view.test.mjs](../../apps/web/tests/report-view.test.mjs):33 `Report V3 views render sanitized versioned snapshots and evidence` 只查 hook/组件名字。已有 [ReportOverviewView.test.tsx](../../apps/web/src/features/report/ReportOverviewView.test.tsx):95、119、130 验证渲染、选版、quality；[ReportSectionReviewView.test.tsx](../../apps/web/src/features/report/ReportSectionReviewView.test.tsx):65、95 验证 sanitize、claim/evidence 链接、再生成交互。可整合源码关键词层，保留实际安全策略测试。
- [m3.test.mjs](../../apps/web/tests/m3.test.mjs):72 的路径和两个 SafeMarkdown 正则与上述测试、[routePaths.test.ts](../../apps/web/src/app/routePaths.test.ts):5、[router.test.tsx](../../apps/web/src/app/router.test.tsx):60 重叠；**90 行禁止 pathname page-mode 是独立架构约束，必须保留**。
- report-view.test.mjs:11 的 artifacts/evidence URL 与 [taskStageState.test.ts](../../apps/web/src/features/tasks/taskStageState.test.ts):39 重叠（后者还测特殊字符编码）；legacy data/evidence 的目的地已有 router 重定向测试。合并时保留编码和实际 redirect。
- [motionArchitecture.test.ts](../../apps/web/src/components/common/motion/motionArchitecture.test.ts):27 与 [welcomeBundleBoundary.test.ts](../../apps/web/src/features/welcome/welcomeBundleBoundary.test.ts):28 重复禁止 Three imports/Canvas，后者扫描更多 layouts。可集中边界扫描，但必须带上前者独有的 requestAnimationFrame 禁令、后者独有的 WelcomeScene 禁令。
- report-view.test.mjs:20 只检查旧 V2 metadata 名字。当前页面不消费这些字段，但 [api/report.ts](../../apps/web/src/api/report.ts) 仍有 legacy projection；属于待确认兼容责任的历史候选，**尚不能据此删除**。

### 后端重复准备（P3，不减少业务保证）

- [test_research_synthesis.py](../../apps/api/mo_api/tests/unit/test_research_synthesis.py):374、386、398 的 `test_evaluate_quality_without_paperqa_adds_limitation`、`...without_web_report...`、`...without_run_log...` 构造相同空上下文并评估三次；可一次评估、保留三条独立 limitation 断言。
- 相同 `_seed_task` 准备位于 [test_report_context.py](../../apps/api/mo_api/tests/unit/test_report_context.py):24、[test_report_context_seed.py](../../apps/api/mo_api/tests/unit/test_report_context_seed.py):29、[test_report_service.py](../../apps/api/mo_api/tests/unit/test_report_service.py):27、[test_report_v2.py](../../apps/api/mo_api/tests/unit/test_report_v2.py):27；可抽 reportable-task factory，状态显式传参。
- 相同 `_approve_plan_flow` 位于 [integration/test_report_generation.py](../../apps/api/mo_api/tests/integration/test_report_generation.py):27 和 [test_sse_events.py](../../apps/api/mo_api/tests/integration/test_sse_events.py):18；可共享 helper，保留报告与 SSE 各自的边界测试。

## 6. 不应作为冗余删除的套件

| 看似相似 | 必须保留的差别 |
|---|---|
| execution control repository acquire / reclaim_orphaned | 普通 lease 竞争与 startup 恢复是不同入口 |
| ModelGateway 文本响应 / tool-call 响应 | 解析及供应商结构不同，错误分类不能互相替代 |
| plan_flow / interrupt_resume | HTTP/任务状态与真实 graph checkpoint/Command resume 各有责任 |
| Agent approval_flow / restart_recovery | 正常审批与“审批提交后、调度前重启”故障窗口不同 |
| 24 个 research quality / 12 个 reader-ready fixtures | 前者覆盖四模板 artifact/quality，后者覆盖叙事、关系、语言、confirmable |
| Report V2/seed/polish 与 V3/reader suites | legacy 生产兼容仍存在；名称旧不代表无生产消费者 |
| paperqa_real 与 mock adapter tests | 已安装库的 API 契约与 MO 映射逻辑不同，前者无真实 LLM 请求 |
| m3 安全 Markdown / m4 SSE cleanup/skipped 检查 | 不能只靠页面行为测试推断 raw HTML 策略、cleanup/skipped 已覆盖 |

## 7. 建议实施顺序

1. 先修 §4 的虚弱保证，给真正违规输入构造会失败的断言，尤其无 run log 和缺失 Plan 的场景。
2. 独立小提交整合 §3 的10个完整重复用例，保留本文指定替代方；运行受影响文件，再跑已有完整离线门禁。
3. 统一有限的 helper 与架构扫描，不将领域 fixture 过度泛化。前端类型检查显式依赖 TypeScript build，减少运行时自证式测试。
4. 如目标是缩短耗时，另开性能审计获取 `--durations` 和 fixture 成本数据。本轮后端用时较长，但没有逐项耗时证据，不能把总耗时归因于这10个重复用例。

任何删改都应记录“原测试守什么、替代方在哪里、独有断言如何保留”。本轮建议不构成已执行的删减，也不降低 PRD 的审批、持久化或证据约束。

## 8. 落地记录（2026-09-21 同日后续）

按 §7 顺序：先修 §4，再删 §3 的 10 个完整重复用例，再做有限 §5 合并。未抽跨文件 `_seed_task` / `_approve_plan_flow` factory，未删审批、interrupt、Agent、V3/reader 套件。生产代码未改。

### 删除/合并对照

| ID | 原测试守什么 | 替代方 | 独有断言如何保留 |
|---|---|---|---|
| B1 | thinking 槽绑 Flash 时 `select(need_reasoning=True)` 仍返回 Flash | `test_model_gateway.py::test_select_need_reasoning_returns_flash_when_thinking_slot_is_flash` | recipes 文件删除同名测试 |
| B2 | `select(need_json=True)` 走 fast/Flash | `test_model_gateway.py::test_select_need_json_uses_fast_role` | recipes 删除 `test_select_need_json_uses_fast` |
| B3 | 空 `select()` 走 fast | `test_model_gateway.py::test_select_empty_uses_fast_role` | recipes 删除 `test_select_empty_uses_fast` |
| B4 | `discovery.brief` 六个 catalog 字段 | 同文件 `test_recipe_catalog_values` 的 `discovery.brief` 参数项 | 删除 `test_discovery_brief_shape` |
| F1 | `visual/index.ts` 出现 OrnamentLayer 名字 | `visual-ornament-contract.test.mjs` 完整 export 语句 | ornament-contract 删除名字匹配 |
| F2 | CSS 出现 layer/content 类名 | 同 visual 文件 z-index/pointer-events/min-width block | ornament-contract 删除弱类名检查 |
| F3 | `index.css` 含 `prefers-reduced-motion` | `accessibility.test.tsx` 完整 reduce media query | ornament-contract 删除关键词检查 |
| F4 | OrnamentLayer 源码含 `aria-hidden="true"` | visual-ornament-contract 同正则 | ornament-contract 删除 |
| F5 | OrnamentLayer 含 `mo-ornament-layer` | visual-ornament-contract 同类名 + CSS pointer-events | ornament-contract 删除 |
| F6 | 单独再扫一次 pointer-events | 同文件 `.mo-ornament-layer` z-index/pointer-events/user-select | 删除重复 CSS 扫描 |
| §5 合成 | 空上下文三次 evaluate_quality | `test_evaluate_quality_empty_context_adds_core_limitations` | 一次评估，保留 PaperQA / 联网调研 / run_log 三条 limitation |
| §5 报告关键词 | Report V3 视图源码出现 hook/组件名 | `ReportOverviewView.test.tsx`、`ReportSectionReviewView.test.tsx` 真实渲染 | 删除 `report-view.test.mjs` 关键词测试；保留路径、legacy metadata、pathname 禁令、obsolete 文件 |
| §5 m3 重叠 | reportSection 路径 + SafeMarkdown 正则 | `routePaths.test.ts` 与 m3 独立 SafeMarkdown 测试 | m3 只留 `reportFull` 与视图源码 pathname page-mode 禁令 |
| §5 动效边界 | features 内禁 Three/Canvas/rAF | `welcomeBundleBoundary.test.ts` 扫描 layouts+features | 补 rAF 禁令与原有 WelcomeScene 禁令；motionArchitecture 保留 AgentAtlasField、StepNode、location.key |

### 弱断言修正

| 原测试 | 改动 |
|---|---|
| `test_report_context_includes_plan_when_present` | 拆成无 Plan 的 `test_report_context_omits_plan_when_absent`，并补真实 Plan 聚合（version/approved） |
| `test_evidence_appendix_groups_by_source_type` | 直接测组装层：repo_file + paper 两组标题与 evidence_ids |
| `test_risks_section_has_grouped_content` | 直接测组装层：五类影响分组标题 |
| `test_no_repro_success_without_run_log` | 确认无 RUN_LOG 后无条件扫描 markdown；另增执行摘要注入「复现成功」后必须被替换（免责声明中的「不代表…复现成功」允许保留） |
| `types/agent.test.ts` 空 `toBeDefined()` | 保留 `satisfies` / `@ts-expect-error`，运行时改为 `expectTypeOf().toMatchTypeOf`；由 `tsc -b` 验证 |
| `types/reportV3.test.ts` 硬编码 72/false | 删除自证 fixture 测试；canonical keys/dimensions 与 `QualityGatePanel.test.tsx` 保留 |
| ornamentLabel / decorativeLabel 默认值 | 源码契约只声明可选 prop；新增 `StatusGuide.test.tsx`、`BlueprintPanel.test.tsx` 渲染默认行为 |

### 本轮验证

| 范围 | 命令 | 结果 |
|---|---|---|
| 受影响后端文件 | `pytest` 上述 unit 文件 `-m "not live_model" -p no:cacheprovider` | 先因执行摘要免责声明含「复现成功」失败，收紧断言后 8 passed |
| 后端离线全量 | 根目录 `pytest -q -ra -m "not live_model" -p no:cacheprovider`；三个 live 开关为 `0` | **1232 passed, 3 deselected**，702.04 秒，exit 0 |
| 前端源码契约 | `apps/web` `npm.cmd run test:contracts` | **55 passed**，exit 0 |
| 前端 Vitest | `npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism` | **73 files / 474 passed**，exit 0 |
| 前端 lint | `npm.cmd run lint` | exit 0 |
| TypeScript + 生产构建 | `npm.cmd run build` | exit 0；仍有插件耗时提示 |

未安装依赖、未启用 live lane。未抽共享 reportable-task factory，未做 `--durations` 性能审计。后端净减少 4 个收集用例（删除 4 个 recipes select/catalog 重复、合成 3→1、context +1、执行摘要剥离 +1）。前端契约净减少 7 个；Vitest 因两个默认 prop 渲染文件净增 2 个用例。
