# MO 前端规范与 M16 重构上下文 v0.6

> 本文是 M16 前端实现的当前上下文。它与 `MO_PRD.md`、`MO_Tech.md`、`MO_Backend.md` 和 `MO_DevPlan.md` 共同约束实现。

> 2026-09-21 核对：M16-A/B/C/D 已有代码；下文带日期的测试数、包体积、截图及阶段范围是历史证据，不是当前验收。当前安装/构建见根 README，测试审计见 `../maintenance/2026-09-21-test-suite-audit.md`。

## 0. 不可违反

- 后端任务、会话、审批、证据、产物版本与报告状态是唯一真相源。
- `waiting_user` 必须阻断执行并清楚显示下一步；前端不得乐观伪造审批或完成状态。
- `fact | inference | recommendation | pending`、weak/missing evidence 与 evidence 关系不得隐藏。
- Markdown 必须 sanitize；不得渲染不可信 raw HTML、raw tool arguments/result、stack、secret 或绝对路径。
- API 地址只来自 `VITE_API_BASE_URL`；UI 不显示其实际值。
- TanStack Query 保存服务端资源；Zustand 只保存草稿、选择、drawer 与 UI/motion preferences。工作流事件订阅依赖稳定的 `refetch`，不把整个查询对象放进 effect；连接错误按 2、4、8、16、30 秒退避，成功事件后回到 2 秒。
- Agent 与 Task 使用独立 layout、事件控制器与状态边界，只共享 primitives、typed paths 和 typed API。

## 1. 技术与路由基线

- React 19 + Vite 8 + TypeScript
- React Router 对象路由与集中式 `routePaths`
- TanStack Query v5 + Zustand
- Tailwind CSS v4 + Radix/shadcn-style primitives
- `@xyflow/react` 用于固定研究 workflow
- `react-markdown` + `remark-gfm` + `rehype-sanitize`

配置：`apps/web/.env` 的 `VITE_API_BASE_URL` 为浏览器可访问的 API origin，不带 `/api` 或尾斜杠；现 Vite config 没有 API proxy，生产构建后改环境文件不会更新浏览器包。`api/client.ts` REST 超时默认 10 秒，SSE 独立处理。任务初始权限来自 `types` 中的 `DEFAULT_PERMISSIONS`，并未从后端 `DEFAULT_ALLOW_*` 环境变量读取。

Canonical routes:

```text
/                         -> /agent/new
/welcome                  -> 产品展示（可选，不拦截工作台）
/agent/new
/agent/:conversationId
/tasks
/tasks/new
/tasks/:taskId            -> 状态驱动 canonical redirect
/tasks/:taskId/plan
/tasks/:taskId/workflow
/tasks/:taskId/artifacts
/tasks/:taskId/evidence
/tasks/:taskId/comparison
/tasks/:taskId/report
/tasks/:taskId/report/:sectionKey
/settings                 -> /settings/learning
/settings/:section        -> learning | keys | models | routes | permissions | data | about
```

路由页只绑定参数、loader 和 feature container；复杂表单、时间线、图、reader 与多资源编排放在 `features/*`。

## 2. 视觉方向：动态研究图谱

视觉参考的核心不是深色科技 UI，而是：

- 高明度白/浅灰工作场；
- 钴蓝结构线、坐标、编号、节点与局部填充；
- 墨黑只用于舞台边界、章节或短转场；
- 手绘/扫描质感与精密制图标记并置；
- 非对称编辑排版、裁切字形和大尺度留白；
- 从线稿、局部填充到完整内容的状态动效。

不得复制参考角色、Logo、字体、音频或专有插画。

### A/B 强度

- **A 可读工作台**：对话时间线、计划、工作流详情、证据、产物、对比、报告、设置、表格、表单和审批。
- **B 产品表现层**：`/welcome`、`/agent/new`、有意义的空态/加载态、短路由转场与完成瞬间。
- A/B 共用同一套颜色、结构线、编号和 motion grammar；B 只提高尺度、对比、深度和裁切。
- 阅读面进入后停止持续运动；Canvas/WebGL 不承载必需文本或控件。

## 3. Agent 工作台（M16-B）

桌面为“会话索引 + 时间线/输入器”，上下文 drawer 按需覆盖；移动端会话列表和上下文从两侧 overlay 进入。

会话列表不是占位功能，使用持久化分页 API。视觉上采用纵向坐标脊柱：

- 当前页用 `C-01` 等展示序号，但不得把它当 API ID；
- 行内展示标题、安全状态、更新时间及可用 activity metadata；
- selected 行使用不规则钴蓝填充、白字和轻微横向位移；
- hover/focus 绘制短连接线，不改变列宽；
- loading 是线稿骨架，empty 引导新建会话；
- error 区分配置缺失、服务不可达和 typed API error，统一使用安全可操作文案，不显示 URL 值、路径或堆栈。

`/agent/new` 使用非对称标题、编号 prompt slices 与研究终端式 composer。提交后表现层收束为稳定对话工作台，不能丢失或重复首条消息。

Tool/approval/error card 必须保留 typed 语义。高风险审批、`waiting_user` 和失败恢复不能因视觉装饰弱化。

## 4. Research Task 工作台（M16-C）

M16-C 使用 A 强度：

- stage rail 是 Plan → Workflow → Artifacts → Evidence → Comparison → Report 的编号坐标脊柱；可用性严格来自后端状态；
- 顶部状态 guide 只给一个主要动作，并显示 blocking reason；
- Plan/Workflow 使用稳定网格与一次性线条进入；审批节点和 `waiting_user` 显式可操作；
- Artifacts 是索引化研究图版，优先展示版本、provenance、evidence coverage、contradiction 和 pending；
- Evidence/claim 跳转用瞬时连接和目标高亮，不能隐藏标签和 weak/missing evidence；
- Comparison 使用编辑式列排，不回到等宽 SaaS 卡片墙；
- Report V3 是安静阅读面，提供版本/质量脊柱、section 导航、缺口/矛盾、定向再生成与反馈历史；
- 定向再生成明确说明会创建新版本，不覆盖旧版本。报告恢复按钮来自后端 `allowed_actions`。「批准本次重试」和「改为有限报告」只提交恢复决定，不调用执行接口；后端要求时，「改为有限报告」带上未知费用确认。历史报告缺少冻结摘录时，证据页显示无法核实，不改用当前证据。

M16-C 不引入全屏 WebGL、持续视差或移动正文。

完成状态（2026-07-14）：M16-C 已交付。`/tasks`、`/tasks/new` 与任务内
Plan、Workflow、Artifacts、Evidence、Comparison、Report/section routes 均已迁移到
canonical thin routes + feature views；M14 ResearchArtifact/Report V3 的版本、provenance、
quality、feedback 与 targeted regeneration 已接入。旧巨型 task pages、pathname report
view modes 和不可达旧 layout 已删除，工作页面按路由 lazy loading。

## 5. Welcome 与最终统一（M16-D）

完成状态（2026-07-15）：M16-D 已交付。

- `/welcome` 已形成四章节 DOM artwork + 透明 WebGL/Canvas 叙事，解释问题定义、证据追溯、受控执行和版本化结论；正常桌面模式会按滚动进度使用四张交付图，而不是只在 fallback 展示素材。
- 画面使用 MO 自有研究线、节点、碎片、平面切面和交付素材；仅借鉴高对比、非对称裁切和前后景速差的动效语法，不复制参考角色、Logo、字体、音频或构图。
- 每章保留语义 HTML；DOM artwork 在 normal/loading/error/static paths 只挂载一次，Canvas 保持透明且不加载 raster texture，静态 CSS fallback 不重复渲染图片。
- WebGL route-split；页面隐藏暂停 frameloop，离开 Welcome 后卸载 Canvas，Agent/Task 工作台不加载 Three。低能力宽度自适应粒子/DPR/深度层，`prefers-reduced-motion` 跳过 Canvas、位移、旋转和长动画。
- M16-D 已统一 loader leaf fallback、单一 `main` landmark、responsive/focus/reduced-motion/performance 约束，并修复 Evidence 双栏最小宽度和旧 redirect 初始空白边界。

## 6. Motion 与可访问性

进入顺序：网格 → 结构线 → 编号/标题 → 内容。线只绘制一次；selected 区域局部填充；内容完成后稳定。hover/focus 只允许小幅视差或扫描感。

`prefers-reduced-motion` 将绘制、视差和位移替换为静态构图或短 opacity。动画不能是状态变化的唯一提示。装饰层必须 `aria-hidden`、`pointer-events: none`，不能遮挡 focus ring、文本选择、dialog 或 scrollbar。

## 7. 页面状态与错误

所有页面覆盖 loading/error/empty/success；相关页面还要覆盖 streaming、waiting_user、blocked、archived 与 retry。

连接错误必须诚实区分：

1. 前端未配置 API；
2. 已配置但服务不可达；
3. 服务返回 typed error。

UI 可以给重试和启动/配置提示，但不能展示实际 base URL、绝对路径、stack、token 或 raw response，也不能把网络错误解释成业务状态。

## 8. 前端 DoD

- typed route/deep link/redirect/back-forward 正确；无 pathname substring page mode。
- TanStack Query/Zustand 边界未破坏；Agent/Task SSE 独立且最终与持久 API 对账。
- loading/error/empty/streaming/waiting_user/blocked/archived 状态可见并可恢复。
- claim/evidence、version/quality 和 approval 语义完整。
- desktop/mobile 无横向溢出，键盘 focus/dialog/drawer 正确。
- reduced-motion 与 Canvas/WebGL fallback 可用。
- `npm run test`、typecheck、`npm run lint`、`npm run build` 通过。
- 浏览器 QA 至少覆盖 Agent 新建、会话恢复/列表、服务未连接、Task 关键阶段和 `/welcome` fallback。

## 9. M16-B 已交付视觉组件（2026-07-14）

- `connectionPresentation.ts`：纯函数分类配置缺失、transport offline 与 typed API error；只输出安全、可操作文案。
- `ConversationSidebar`：`.mo-conversation-*` 坐标脊柱、展示索引、active fill、activity metadata、线稿 skeleton、连接诊断与原有分页/归档行为。
- `AgentAtlasField`：非交互 SVG 研究图谱背景，使用有限 stroke-draw/wash 动效，不承载业务信息。
- `AgentNewView`：`.mo-agent-entry-*` 非对称标题、`.mo-prompt-slice` 编号研究切片与 composer focus line。
- 全局 reduced-motion 继续把动效压缩到近似静态；窄屏按功能优先降级，桌面端承担完整 B 强度构图。
- M16-C A 强度 Research Task 工作台后续已按 §10 交付；M16-D `/welcome` WebGL/Canvas 与跨路由最终统一其后已按 §11 交付。

### M16-B 交互可靠性补强（2026-07-14）

- 会话列表 loading 不再绘制 `C-01` 等假会话行；普通 API 请求具有 10 秒 transport timeout，超时进入可重试诊断，SSE 继续使用独立重连策略。
- `/agent/new` 创建 conversation 后立即写入短生命周期 handoff、切换到对象路由，再以同一幂等键提交首条消息；持久 user message 按 `idempotency_key` 精确对账，失败重试不创建重复 conversation/message。
- 创建 conversation 的等待阶段显示“正在创建会话”和旋转发送图标；进入 conversation 后，首条问题、提交/接收状态和首个 Assistant delta 前的处理状态都可见。
- handoff 只保存在 Zustand 内存中，不持久化 Assistant/tool/approval/task 状态；TanStack Query、REST 与 SSE 仍是服务端数据真相源。
- 对话阅读面使用最大 `52rem` 的居中正文列：用户消息为紧凑浅钴蓝消息块，Assistant 回复为无外层卡片的正文流，失败为列内紧凑提示；“编辑后再次发送”只恢复最近问题到草稿，不伪造服务端重试成功。
- 原 M16-B 独立门禁为 64 contract tests、28 个 Vitest files 中 278 tests；TypeScript、ESLint 与 Vite 8.0.16 production build 均通过。合并后的真实结果以当前发布运维记录为准。
- 隔离 SQLite/FastAPI/Vite 验证曾覆盖空历史、对象路由跳转、handoff、消息对账、安全失败恢复、移动端 overflow 与 reduced-motion；完整 live Agent tool/approval lane 仍需按 R-004 单独审批。

## 10. M16-C 已交付任务工作台（2026-07-14）

- Task list/create 已迁移到 feature 边界；`updated_at` 是 task 与最新 NodeEvent 的只读投影，不新增可变状态时钟。
- Plan readiness 始终只有一个主操作；批准计划不会自动启动执行。Workflow 按单调 SSE sequence 对账，`waiting_user` 打开对应 drawer，审批 mutation 不乐观完成节点。
- 六类 ResearchArtifact 使用 discriminated structured renderer；版本 query string、版本比较、provenance、evidence coverage、contradiction、gap、unknown、limitation 与 falsification criteria 均保持可见。
- Evidence 支持 source/strength/text/claim/artifact 组合过滤，`?evidence=` 与 `?claim=` 可刷新深链；目标即使被过滤条件排除也保持可见。关系断链显示可恢复警告，不静默丢弃。
- Comparison 保留权重总和门禁、claim label、evidence 与 limitations。Report V3 提供 snapshot/quality/version/section review；blocking issue 先于总分，历史或 blocked snapshot 不能确认。
- Artifact/section regeneration 要求非空 feedback，失败重试复用 idempotency key，成功后新请求使用新 key；历史版本只读，UI 明示会创建新版本而非覆盖。
- Settings 只读取 `/api/models/capabilities` 的安全白名单字段，不显示 secret、env 值、base URL 或 token，也不伪造后端不存在的持久化 mutation。
- canonical Agent/Task/Settings work surfaces 已 route-split；production main chunk 为 462.13 kB，原 500 kB warning 已消除。legacy task pages、pathname report components 与 orphan `AppLayout` 已删除；旧书签只保留显式 redirect。
- 验证：Node contract 62/62、Vitest 343/343，合计 405/405；独立 TypeScript build、ESLint、Vite production build 均通过。默认后端全量回归为 541 passed、3 skipped。
- Playwright 离线 Demo QA 覆盖 Task list、Plan、Workflow、六类 Artifacts、Evidence deep-link/reload、Comparison、Report/section regeneration dialog、Settings、back/forward 与 legacy redirects；1440×900、390×844 和 reduced-motion 均无 body overflow，console/page/network error 为 0，reduced-motion 下无长动画运行。
- 当时范围边界：M16-C 验收不包含 M16-D；M16-D 后续完成记录见 §11。

## 11. M16-D 已交付 Welcome 与最终统一（2026-07-15）

- Welcome 由 `WelcomeArtworkStage -> transparent WelcomeScene -> semantic DOM` 三层组成。四张章节图按纯 presentation model 切换，纸张纹理和 fragment mask 分别作为低透明度底层/前景注册层；活动图 opacity 为 0.88，相邻图只保留低透明度切片。
- 六张 WebP 已跟踪并进入生产构建，总计 478,406 bytes。paper grain 为 1024x1024 opaque；四张章节图和 fragment mask 为 1254x1254 且具有 alpha。原计划的 native 2048x2048 仍是后续可同名替换的美术缺口，不阻塞当前功能与字节预算。
- Welcome/Three 保持 route-local lazy chunks，normal mode 只有一个 Canvas；透明 framebuffer 让 DOM 主图保持视觉主导。Camera pose、roll 和 bounded drift 随章节重构，reduced motion 使用离散静态图层且不挂载 Canvas。
- 完整前端门禁为 62 个 Node contract tests + 435 个 Vitest tests，共 497/497；独立 TypeScript、ESLint 和 Vite production build 均通过。生产 main chunk 为 466.65 kB，无 500 kB warning，Welcome/Three 保持独立分块。
- 生产预览 QA 覆盖 390x844、768x1024、1280x800、1440x900、1600x1000：每个视口均为一个 `main`、一个 normal Canvas、零 body/main 横向溢出，六张素材加载成功，双 CTA 与下一章信号可见。四章滚动依次激活四张章节图；Canvas 像素非空且 350 ms 后变化。
- `/welcome -> /agent/new -> back/forward -> /tasks` 验证离开后 Canvas 为 0、返回后恢复为 1；Agent/Task API 均返回 200。真实 `prefers-reduced-motion` 浏览器上下文验证 Canvas 为 0、static fallback 为 1、装饰动画为 `none`。
- 已知限制：固定 `@react-three/fiber`/Three 版本在 normal Canvas 初始化时输出一个上游 `THREE.Clock` deprecation warning；强制 WebGL context failure 的真实浏览器截图未保留，但 error boundary、pending/rejected lazy scene 和 static fallback 有组件/生命周期测试覆盖。

## 12. 读者报告与证据导航

- 工作流进入 `report_writer` 后显示独立报告进度卡：轮询只读 progress API，展示真实阶段、当前章节、已持久化完成数、已耗时和动态剩余区间。百分比要标明是阶段估算；质量复审触发定向修订时允许延长，不能伪装成线性精确进度。进度卡同时展示只读的摄取覆盖、零来源资料缺口和批准仓库未到齐。任务 `b56d6c99ad3c4c8b98158758901df50c` 在 2026-09-27 的两次只读检查里都没有可打开的报告快照，T10B 没有打开读者页，也不能声称该任务的报告已经打开过。
- 模型响应超过阈值且没有恢复审批时，显示“仍在等待模型/受控重试”，并明确页面可安全离开、后台继续、返回后按服务端状态恢复。存在报告恢复审批时，进度卡改为暂停文案，冻结已用时，不显示后台继续。进度卡按钮来自后端 `allowed_actions`，不在前端再按失败码做第二套策略。`allowed_actions` 缺省时才沿用旧的失败码兼容：`EVIDENCE_INSUFFICIENT`、`RESEARCH_QUESTION_UNSATISFIED`、`APPROVED_OBJECT_COVERAGE_GAP` 和 `OPERATOR_REVIEW` 不提供「批准本次重试」。选择 `choose_bounded_report` 时，若 `requires_unknown_charge_ack` 为真，请求带上 `acknowledge_possible_duplicate_charge`；后端仍检查这份确认。`approve_retry` 在未知费用时同样带上确认。这些动作只提交恢复决定，不调用执行接口。付费动作附带 `approved_budget`：`max_logical_calls` 2、`max_transport_attempts` 2、`max_wall_seconds` 240。`request_replan` 与 `reject` 不带预算，确认字段为假。幂等键是 `recovery-${interrupt_id}`。重复问题同时展示 `required_input`，并展示后端 `next_action`。没有本次 operation 引用的已提交快照，或仍有阻断中的报告恢复时，进度不是完成，百分比低于 100。当前候选带 `blocker_reason` 时，进度卡最高显示 99%。progress API 暂时失败时只降级细粒度展示，不得宣称任务失败或停止。
- `/tasks/:taskId/report?version=:version` 以八章学习型文章为主要阅读面；标题区显示研究范围、版本、结论状态与预计阅读时间。质量和确认操作置于正文之后，详细数据不抢占文章主线。
- 文章证据入口携带 `reportVersion`、`section`，需要时再携带 `evidence`、`claim` 与 `relationship`。`/tasks/:taskId/evidence` 在历史模式只请求该版本的 evidence-index，不得把最新 Evidence API 或最新 claim 关系混入旧报告。
- 读者可见标签使用 `E01` 等稳定编号与来源标题，不显示原始 evidence/claim UUID；技术详情由显式 disclosure 控制，切换证据时默认收起。
- schema 1.0 或缺少 reader-ready 字段的快照显示兼容提示并保持可读，但属于 fallback draft，不能确认；完整读者报告可以按 `supported | conditional | insufficient` 展示。诚实且边界清楚的 `insufficient` 可以确认，兼容/不完整叙事不能。
- Markdown 一律经 `SafeMarkdown` sanitize；正文限制可读行宽并允许长文本换行，桌面使用 sticky 章节导航，移动端使用折叠菜单且不得产生横向溢出。
- loading/error/empty/fallback 都必须显式呈现；GET 查询不触发生成或迁移写入，生成、定向再生成和确认只走对应 POST。
