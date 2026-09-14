你是 Codex，工作目录是 MO 仓库根目录。本轮目标是“页面级产品化 polish 与最终验收”。前两轮应该已经修复布局问题并建立视觉系统；本轮将每个页面整理到可演示状态。

不要改后端，不要新增依赖，除非我明确批准。可以小幅重构前端组件和目录，但不要破坏路由/API/状态真相源。

## 0. 必读上下文

先读取：

1. AGENTS.md
2. docs/context/MO_PRD.md
3. docs/context/MO_Tech.md
4. docs/context/MO_Frontend.md
5. apps/web/src/pages/*
6. apps/web/src/components/common/*
7. apps/web/src/components/common/visual/*
8. apps/web/src/features/*
9. apps/web/src/api/*
10. apps/web/src/lib/uiCopy.ts

正式改代码前，先回复：

I have checked MO context.
This pass focuses on page-level polish and final acceptance.
I will preserve PlanMode, approval gates, waiting_user blocking, evidence labels, Markdown sanitize, and VITE_API_BASE_URL.

## 1. 总体目标

让 MO 作为一个产品可以完整演示：

TaskCreate → PlanReview → Workflow → Comparison → Report → History

每个页面首屏都要让用户知道：
- 我现在在哪一步？
- 为什么不能继续或下一步是什么？
- 我应该点击哪里？
- 当前结果可信吗？证据/风险在哪里？

## 2. 信息架构要求

所有页面必须遵守：

1. StatusGuide 是页面首屏第一个核心模块。
2. 主内容只展示用户现在最需要处理的信息。
3. 证据、日志、内部 id、原始细节放 SupportingPanel / Drawer / Appendix。
4. 每页只有一个主 CTA。
5. 危险动作二次确认。
6. loading / error / empty / success 状态完整。
7. 移动端不出现横向溢出。
8. 所有 UI 文案优先走 lib/uiCopy.ts。

## 3. 页面逐项 polish

### 3.1 TaskCreatePage

目标：像“创建调研档案”，不是配置表单。

要求：
- 首屏标题聚焦“你想调研什么？”
- goal textarea 是视觉中心。
- repo URL 明确可留空，并说明系统会发现候选仓库。
- paper/doc URL 保留但不抢主视觉。
- 模板、语言、权限放高级设置。
- 权限摘要在侧栏，以“默认保守”表达。
- 加载示例是次要按钮。
- 创建后只生成计划，不让用户误以为会直接执行。

验收：
- 空 goal 有表单错误。
- repo URL 0~5 校验仍有效。
- create + generate plan 仍按原流程跳转 plan。

### 3.2 HistoryPage

目标：像“调研档案柜”。

要求：
- 历史项改成紧凑任务卡或列表卡。
- 优先展示 goal、状态、创建时间、下一步。
- 仓库数、语言、技术 metadata 次级展示。
- 打开按钮按状态跳转 plan/workflow/report。
- 重开保留。
- 删除和删除全部不能成为主 CTA。
- 执行中任务删除禁用，并说明原因。
- 空状态有“新建任务”和“加载示例任务”。

验收：
- 分页可用。
- delete/rerun/demo seed 仍可用。
- 执行中不可删。

### 3.3 PlanReviewPage

目标：让用户快速判断“计划能不能批准”。

要求：
- 首屏展示批准检查清单：
  - 是否已选仓库
  - 必答澄清是否完成
  - 权重是否为 1.00
  - 是否包含高风险步骤
- 默认 tab 优先展示需要用户处理的内容：
  - 如果有未答澄清，先显示澄清。
  - 如果没有选仓库，先显示候选仓库。
  - 否则显示计划步骤。
- 候选仓库卡片紧凑：
  - repo_name、stars、language、relevance、reason 两行
  - 长描述截断
  - 详情进 drawer 或展开
- 计划步骤用业务语言，不暴露 tool enum；tool 原文只放 title/tooltip/技术详情。
- 高风险步骤有 amber 标识，并说明执行时仍会再次审批。
- 评分权重有进度条或总和状态，错误时明确指出。
- 批准前如果未写回候选仓库选择，必须先提示用户确认仓库。

验收：
- 选择 1~5 个候选仓库后调用 repo-candidates API 写回。
- 未选仓库不能批准。
- 必填澄清未完成不能提交。
- 权重不为 1 不能批准。
- 批准后进入 workflow。

### 3.4 WorkflowPage

目标：像“调研执行控制台”。

要求：
- 顶部有 WorkflowStatusStrip：
  - 总节点数
  - completed
  - running
  - waiting_user
  - failed
  - skipped
- 桌面端显示 React Flow 图 + 右侧步骤状态。
- 移动端提供时间线视图，避免 graph 难用。
- waiting_user 节点强提示，CTA 打开审批 drawer。
- failed 节点显示错误摘要。
- drawer 分区：
  - 该步骤在做什么
  - 当前状态
  - 输入摘要
  - 输出摘要
  - 证据
  - 日志
  - 错误
  - 下一步
  - 审批按钮
- 日志区域 max-height + overflow auto。
- 审批后等待 SSE/query 更新，不伪造状态。

验收：
- start execution 可用。
- SSE 订阅逻辑不破坏。
- waiting_user 审批可用。
- failed 任务可读。
- graph 和 timeline 都不溢出。

### 3.5 ComparisonPage

目标：先给结论，再给矩阵。

要求：
- 首屏先展示：
  - 加权排名
  - 一句话对比结论
  - 推荐查看报告
- 矩阵放下方，可横向滚动。
- 权重编辑在侧栏或可折叠区域。
- 权重总和实时提示，必须 1.00 才能应用。
- 局限必须可见。
- recommendation_evidence_ids 显示为证据入口。
- 不把无证据 recommendation 做成强结论。

验收：
- useComparison / useRecomputeWeights 不破坏。
- 404 empty state 正常。
- 重算成功后刷新展示。
- 矩阵移动端可滚动。

### 3.6 ReportPage

目标：默认像“面向人的调研报告”，不是证据 dump。

前端层面要求：
- 默认 /report 显示报告概要：
  - 任务目标
  - 仓库数 / 章节数 / 证据数 / 结论数
  - 关键结论分组：事实、推断、建议、待确认
  - 风险提醒
  - 阅读入口：完整报告、章节阅读、证据附录
- /report/full 显示完整 Markdown，但顶部保留风险提醒。
- /report/sections/:sectionKey 显示单章节 + 章节 claim/evidence。
- 证据索引侧栏默认紧凑，不压过正文。
- EvidenceSummary 能跳转到对应证据。
- pending/weak evidence warning 不藏在底部。
- 报告未生成时有“生成报告”按钮。
- 导出、重新生成、确认报告放统一操作区。

注意：后端报告内容本身如果仍偏 evidence dump，不在本轮彻底修；本轮只优化展示结构。

验收：
- GET /report 只读。
- generate-report 显式按钮可用。
- regenerate/export/confirm 可用。
- SafeMarkdown 不破坏。
- claim label 可见。
- evidence jump 可用。
- pending/weak warning 可见。

## 4. 轻量目录整理

如果页面文件过长，可以拆组件，但不要过度重构。

建议：
- features/task-create/components/*
- features/history/components/*
- features/plan-review/components/*
- features/workflow/components/*
- features/comparison/components/*
- features/report/components/*
- features/evidence/components/*

页面文件保持薄：
- 取 params
- 调 API hook
- 组合 feature 组件

不要移动 API hooks 到组件里。
不要把服务端数据复制到 Zustand。

## 5. 最终验收命令

运行：

cd apps/web
npm run build
npm run test
npm run lint

同时检查：

- 360px
- 768px
- 1440px
- prefers-reduced-motion
- 普通任务
- waiting_user 任务
- failed 任务
- report 未生成
- report 已生成
- evidence weak/missing

## 6. 最终回复格式

最终回复必须包含：

1. 每个页面 polish 结果。
2. 拆分/新增组件列表。
3. 关键交互是否仍可用。
4. build/test/lint 结果。
5. 仍需后端 Report v2 解决的问题。
6. 明确说明：
   - 没有绕过 PlanMode
   - 没有伪造 workflow 状态
   - 没有隐藏 waiting_user
   - 没有隐藏 pending/weak/missing evidence
   - Markdown 仍 sanitize
   - API base URL 仍来自 VITE_API_BASE_URL