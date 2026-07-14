# MO 前端规范与 M16 重构上下文 v0.6

> 本文是 M16 前端实现的当前上下文。它与 `MO_PRD.md`、`MO_Tech.md`、`MO_Backend.md` 和 `MO_DevPlan.md` 共同约束实现。

## 0. 不可违反

- 后端任务、会话、审批、证据、产物版本与报告状态是唯一真相源。
- `waiting_user` 必须阻断执行并清楚显示下一步；前端不得乐观伪造审批或完成状态。
- `fact | inference | recommendation | pending`、weak/missing evidence 与 evidence 关系不得隐藏。
- Markdown 必须 sanitize；不得渲染不可信 raw HTML、raw tool arguments/result、stack、secret 或绝对路径。
- API 地址只来自 `VITE_API_BASE_URL`；UI 不显示其实际值。
- TanStack Query 保存服务端资源；Zustand 只保存草稿、选择、drawer 与 UI/motion preferences。
- Agent 与 Task 使用独立 layout、事件控制器与状态边界，只共享 primitives、typed paths 和 typed API。

## 1. 技术与路由基线

- React 19 + Vite 8 + TypeScript
- React Router 对象路由与集中式 `routePaths`
- TanStack Query v5 + Zustand
- Tailwind CSS v4 + Radix/shadcn-style primitives
- `@xyflow/react` 用于固定研究 workflow
- `react-markdown` + `remark-gfm` + `rehype-sanitize`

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
/settings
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
- 定向再生成明确说明会创建新版本，不覆盖旧版本。

M16-C 不引入全屏 WebGL、持续视差或移动正文。

完成状态（2026-07-14）：M16-C 已交付。`/tasks`、`/tasks/new` 与任务内
Plan、Workflow、Artifacts、Evidence、Comparison、Report/section routes 均已迁移到
canonical thin routes + feature views；M14 ResearchArtifact/Report V3 的版本、provenance、
quality、feedback 与 targeted regeneration 已接入。旧巨型 task pages、pathname report
view modes 和不可达旧 layout 已删除，工作页面按路由 lazy loading。

## 5. Welcome 与最终统一（M16-D）

- `/welcome` 为可选四章节 WebGL/Canvas 叙事，解释问题定义、证据追溯、受控执行和版本化结论。
- 画面使用研究线、节点、碎片和半透明平面生成，不使用参考角色素材。
- 每章有语义 HTML 与静态 CSS fallback。
- WebGL route-split，页面隐藏或离开后停止渲染，低能力设备与 reduced-motion 自动降级，不能延迟工作台入口。
- M16-D 统一路由 transition、loading skeleton、responsive、focus、reduced motion、performance 和 obsolete component cleanup。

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
- M16-C A 强度 Research Task 工作台后续已按 §10 交付；M16-D 继续负责 `/welcome` WebGL/Canvas 与跨路由最终统一。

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
- 范围边界：M16-D `/welcome` WebGL/Canvas、语义/static fallback 与最终跨路由 motion/responsive/accessibility harmonization 仍未完成，不因 M16-C 关闭而提前标记。
