你是 Codex，工作目录是 MO 仓库根目录。本轮只做“前端布局与交互硬伤修复”，不要进行大规模视觉美化，不要改后端，不要新增依赖，不要重写业务逻辑。

## 0. 必读上下文

先读取并遵守：

1. AGENTS.md
2. docs/context/MO_PRD.md
3. docs/context/MO_Tech.md
4. docs/context/MO_Backend.md
5. docs/context/MO_Frontend.md
6. docs/context/MO_Backend_Testing.md

正式改代码前，先回复：

I have checked MO context.
Relevant PRD constraints: R-001 / R-003 / R-004 / F-009 / F-010 / F-011 / F-013 / F-015 / P-001~P-008.
Relevant technical constraints:
- 后端任务状态是唯一真相源，前端不得伪造 workflow completed 状态。
- waiting_user 必须阻断执行并视觉高亮。
- fact / inference / recommendation / pending 和 weak / missing evidence 不得隐藏。
- Markdown 必须 sanitize，不得渲染不可信 raw HTML。
- API base URL 只能来自 VITE_API_BASE_URL。
- 不硬编码模型名、base_url、API key 或 token。
I will not bypass PlanMode or approval gates.

## 1. 本轮目标

把当前前端先修到“不会因为长内容、错误布局、重复操作栏导致产品不可用”。

重点不是好看，而是：

- 桌面端主区/侧栏布局正确。
- 移动端不溢出、不重叠。
- 长卡片、长日志、长证据、长报告不会把底栏无限推远。
- 每页主 CTA 清晰，不重复、不冲突。
- 报告未生成时能显式触发生成。
- 站内导航不整页刷新。
- waiting_user、FAILED、pending/weak evidence 仍然可见。

## 2. 重点检查文件

重点检查并修改：

- apps/web/src/components/common/InfoHierarchy.tsx
- apps/web/src/components/common/StatusGuide.tsx
- apps/web/src/components/common/PageCommandBar.tsx
- apps/web/src/components/common/NextActionBar.tsx
- apps/web/src/components/common/SupportingDrawer.tsx
- apps/web/src/components/common/EvidenceSummary.tsx
- apps/web/src/components/layout/AppLayout.tsx
- apps/web/src/pages/TaskCreatePage.tsx
- apps/web/src/pages/HistoryPage.tsx
- apps/web/src/pages/PlanReviewPage.tsx
- apps/web/src/pages/WorkflowPage.tsx
- apps/web/src/pages/ComparisonPage.tsx
- apps/web/src/pages/ReportPage.tsx
- apps/web/src/api/report.ts
- apps/web/src/features/workflow/buildGraph.ts
- apps/web/src/features/workflow/StepNode.tsx
- apps/web/src/lib/uiCopy.ts
- apps/web/src/index.css

## 3. 必须修复的问题

### 3.1 修复 PageLayout children 模式

当前很多页面写法类似：

<PageLayout ratio="3:1">
  <PrimaryWorkArea>...</PrimaryWorkArea>
  <SupportingPanel>...</SupportingPanel>
</PageLayout>

但 PageLayout 在没有 supporting prop 时会把 children 直接当普通单列内容渲染，导致 SupportingPanel 不是侧栏，而是在主文档流里。这会造成长卡片、折叠内容、证据列表把底部导航推到很深的位置。

请优先增强 PageLayout：

- 自动识别 children 中的 PrimaryWorkArea 和 SupportingPanel。
- 桌面端渲染为主区 + 右侧辅助区 grid。
- 移动端渲染为上下堆叠。
- 主区和侧栏都必须 min-w-0。
- 支持现有 props 用法：primary / supporting。
- 不破坏 ReportPage 当前使用 supporting prop 的方式。

如果自动识别 children 太复杂，则统一把所有页面迁移为 props 用法：

<PageLayout
  ratio="3:1"
  primary={<PrimaryWorkArea>...</PrimaryWorkArea>}
  supporting={<SupportingPanel>...</SupportingPanel>}
/>

验收：
- PlanReview / Workflow / Comparison / Report 桌面端侧栏在右侧。
- 移动端不横向溢出。
- 长侧栏内容不会把主操作栏推到不可达位置。

### 3.2 处理长内容

检查所有可能过长的区域：

- 候选仓库列表
- 计划步骤列表
- 权重编辑
- workflow 节点详情
- event logs
- EvidenceSummary
- Report sections
- full Markdown report
- comparison matrix
- source_uri / evidence id / repo URL

要求：
- 长列表使用 max-h + overflow-y-auto，或放入 drawer / tabs。
- 长文本使用 break-words / min-w-0 / truncate / line-clamp。
- comparison table 保持 overflow-x-auto。
- drawer 内日志和证据分块展示，不要一整段无限延伸。
- 支持移动端滚动，不遮挡按钮。

不要隐藏 evidence label、weak/missing、pending，只改变展示容器。

### 3.3 统一 CTA 层级，避免重复按钮

每页只保留一个“真正主 CTA”。

规则：
- StatusGuide 负责当前状态和下一步。
- PageCommandBar 只负责页面级工具操作，或在长页面中作为 sticky 快捷操作。
- SecondaryNavigation 只做跨页面弱导航。
- NextActionBar 如果和 PageCommandBar 重复，要删除或合并。
- destructive 操作必须二次确认。

逐页检查：
- TaskCreatePage：主 CTA 是创建并开始规划。
- HistoryPage：主 CTA 是新建任务；加载示例是次要。
- PlanReviewPage：主 CTA 是提交澄清 / 批准执行 / 查看工作流。
- WorkflowPage：主 CTA 是开始执行 / 处理待审批节点 / 查看报告。
- ComparisonPage：主 CTA 是查看报告；应用权重是工具操作。
- ReportPage：主 CTA 是生成报告 / 确认报告 / 导出报告。

### 3.4 改造站内链接

如果 PageCommandBar、SecondaryNavigation、StatusGuide 内部对站内 href 使用 <a href>，改为支持 React Router Link/NavLink，避免整页刷新。

建议：
- 给 action 类型新增 to?: string。
- href 用于外链。
- to 用于站内路由。
- Button asChild + Link 实现。
- 兼容旧 href，不一次性破坏调用。

### 3.5 ReportPage：未生成报告时支持显式生成

后端已有：
POST /api/tasks/{task_id}/generate-report

请在 apps/web/src/api/report.ts 增加：

- generateReport(taskId)
- useGenerateReport()

要求：
- GET /report 仍只读，不能隐式生成。
- 生成成功后 invalidate task detail 和 report detail query。
- ReportPage 在报告未生成或 GET /report 404 时显示“生成报告”按钮。
- 生成失败展示 toast error。
- 不破坏 regenerate / export / confirm-report。

### 3.6 WorkflowPage：等待审批和失败态

要求：
- waiting_user 节点在图中、StatusGuide 中、步骤列表中都明显可见。
- 主 CTA 点击后打开对应节点 drawer。
- 节点 drawer 中的日志、证据、错误、next_action 分区显示。
- 审批 mutation 成功后依赖 SSE/query 刷新，不要本地强行改 completed。
- 如果任务或节点 FAILED，展示失败摘要；详细日志放折叠区或 drawer。
- 给出“重规划 / 返回计划 / 返回历史”的可操作入口。

### 3.7 AppLayout 与 sticky 区域

检查 header、PageCommandBar sticky top、drawer、main padding：

- sticky top 不要互相遮挡。
- 长页面底部要有足够 padding-bottom。
- 移动端 header/nav 可以换行或横向滚动，但不能遮挡主内容。
- 任务 id 可以弱化，不要挤占主导航。

## 4. 禁止事项

- 不改后端。
- 不新增依赖。
- 不绕过 PlanMode。
- 不隐藏 waiting_user。
- 不隐藏 pending / weak / missing evidence。
- 不把服务端状态复制进 Zustand。
- 不在页面里硬编码大量内部术语；新增文案放 lib/uiCopy.ts。
- 不渲染不可信 raw HTML。
- 不为了修样式删除业务功能。

## 5. 验收命令

完成后运行：

cd apps/web
npm run build
npm run test
npm run lint

如果某个命令失败，修复到通过；如果是历史问题，明确说明失败原因和涉及文件。

## 6. 最终回复格式

最终回复必须包含：

1. 修复了哪些布局问题。
2. 修复了哪些交互问题。
3. 改动文件列表。
4. build / test / lint 结果。
5. 尚未处理、留给下一阶段的视觉优化事项。
