# P6-08 进度页（2/2）：时间线成为主视图，审批卡内嵌，流程图改成可选

> 对应建议 2。前置：P6-07。规模：M（1 个提交；如果测试改动太多可拆成 08a 接入 / 08b 流程图懒加载两个提交）。

## 1. 目标
1. `WorkflowView` 主区域改为 `StepTimeline`；删除右侧重复的"步骤列表"（`SectionRail`）。
2. 需要审批时，审批卡直接出现在时间线里（`InlineApprovalCard`），带人话理由；节点进入 `waiting_user` 时**不再自动弹出抽屉**，改为滚动到审批卡。
3. 流程图变成"查看依赖关系"开关，默认关闭；打开时才加载（`React.lazy`），关闭时不渲染 `ReactFlow`。
4. 抽屉（`SupportingDrawer` + `WorkflowNodeDetailPanel`）保留，只由"详情"按钮打开。

## 2. 背景（已核对）
- `WorkflowView.tsx` 现在：上方 `WorkflowStatusGuide` → 报告进度卡 → `MetricChip` 行 → `grid lg:grid-cols-[minmax(0,1fr)_18rem]`（左：`<ReactFlow>`，右：`<aside>` + `SectionRail`）→ 导航按钮 → `SupportingDrawer`。
- 收到 `waiting_user` 事件时：`openDrawer(matchingStep)` 并 `refetchTask()`（"task.blocking 到 waiting 才有，必须 refetch"，**这段 refetch 必须保留**）。
- 审批：`handleApproval(approved)` 用 `selectedStep`；批准按钮条件 `task.blocking?.kind === 'step_approval' && (task.blocking.node == null || task.blocking.node === selectedStep?.node_id)`。
- 后端 `blocking` 形如 `{ kind: 'step_approval', node: 'repo_ingest', reason: 'INDEX_EXPANSION_APPROVAL_REQUIRED', required_action? }`（`apps/api/mo_api/services/repo_index_policy.py:193`；`types/task.ts` 的 `TaskBlocking`）。`reason_code` 在 step_approval 里可能为空，所以文案要同时看 `reason_code ?? reason`。
- `WorkflowView.test.tsx`（527 行）：整体 mock 了 `@xyflow/react`；有 3 条依赖旧行为的用例：`opens the matching approval detail from authoritative waiting-user SSE`（点抽屉里的"批准步骤"）、`refits the workflow canvas once after the nodes are measured`、`keeps canonical replan and report links...`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/workflow/approvalCopy.ts` | 新建：审批原因 → 中文 |
| `apps/web/src/features/workflow/timeline/InlineApprovalCard.tsx` | 新建 |
| `apps/web/src/features/workflow/WorkflowFlowchart.tsx` | 新建：从 `WorkflowView` 抽出 ReactFlow 部分（含 `ReactFlowProvider`） |
| `apps/web/src/features/workflow/WorkflowView.tsx` | 接入时间线、去掉 aside、懒加载流程图 |
| `apps/web/src/features/workflow/WorkflowView.test.tsx` | 更新 3 条用例 |
| `apps/web/src/features/workflow/WorkflowFlowchart.test.tsx` | 新建（搬走 fitView 用例） |
| `apps/web/src/features/workflow/timeline/InlineApprovalCard.test.tsx` | 新建 |
| `apps/web/src/features/workflow/approvalCopy.test.ts` | 新建 |

## 4. 步骤
1. `approvalCopy.ts`：
```ts
export interface ApprovalCopy { title: string; why: string; approveLabel: string; rejectLabel: string }
const COPY: Record<string, ApprovalCopy> = {
  INDEX_EXPANSION_APPROVAL_REQUIRED: {
    title: '这个仓库比较大，需要你确认',
    why: '为它建立检索索引预计会超过单个仓库的时间预算。继续会多花几分钟；拒绝则只用已读取的部分内容，报告里会注明。',
    approveLabel: '继续建立索引',
    rejectLabel: '跳过建索引',
  },
}
export const DEFAULT_APPROVAL_COPY: ApprovalCopy = { title: '这一步需要你确认', why: '', approveLabel: '批准并继续', rejectLabel: '拒绝' }
export function approvalCopyFor(code: string | null | undefined, rawReason?: string | null): ApprovalCopy
```
   未知代码：返回 `DEFAULT_APPROVAL_COPY`，`why` 用 `rawReason`（如果它不是全大写下划线代码；是代码就留空）。
2. `InlineApprovalCard.tsx`：
```tsx
interface InlineApprovalCardProps {
  copy: ApprovalCopy
  pending: boolean
  onApprove: () => void
  onReject: () => void
  onOpenDetail: () => void
}
```
   `<section role="group" aria-label={copy.title}>`：标题 `h3`、`why` 段、按钮 `Button`(批准，用 `copy.approveLabel`)、`Button variant="outline"`(拒绝)、文字按钮"查看详情"。**按钮文案不要用"批准步骤"**——抽屉里还有同名按钮，会让测试里的 `getByRole` 重复命中。
3. `WorkflowFlowchart.tsx`：把 `WorkflowView.tsx` 里与 ReactFlow 相关的代码整体搬过来：`nodeTypes`、`useNodesState/useEdgesState`、P6-06 的 merge effect、`fitView` effect、`<ReactFlow>...</ReactFlow>`、`import '@xyflow/react/dist/style.css'`。
```tsx
interface WorkflowFlowchartProps {
  steps: PlanStep[]
  nodeStatuses: Record<string, NodeStatus>
  onSelectStep: (step: PlanStep) => void
}
export default function WorkflowFlowchart(props: WorkflowFlowchartProps)  // 内部用 <ReactFlowProvider> 包一层
```
   必须是 `export default`（`React.lazy` 要求）。`react-refresh/only-export-components` 规则允许只导出一个组件。
4. `WorkflowView.tsx`：
   a. 删除 `@xyflow/react` 的所有 import 与 `useReactFlow/useNodesInitialized/useNodesState/useEdgesState/fitView` 相关代码，以及外层 `ReactFlowProvider`（`WorkflowView` 直接导出 `WorkflowCanvas` 的实现即可；保留函数名 `WorkflowView` 和 `WorkflowViewProps`）。
   b. `const WorkflowFlowchart = lazy(() => import('./WorkflowFlowchart'))`；`const [showGraph, setShowGraph] = useState(false)`。
   c. 用 `buildTimelineItems(plan.proposed_steps, nodeStatuses, eventsByNode, executionFinished)`（`eventsByNode` 从 `useWorkflowStore()` 里取；`executionFinished` 复用现有 `counts` 里的同一个判断，抽成 `const executionFinished = ['REPORT_DRAFT','REVIEW_REQUIRED','DONE'].includes(task.status)`）。
   d. 渲染：`<StepTimeline items currentNodeId={currentTimelineNodeId(items)} onOpenDetail={(nodeId)=>{const step=plan.proposed_steps.find(s=>s.node_id===nodeId); if(step) openDrawer(step)}} renderApproval={(item)=>...}/>`。`renderApproval` 里：只有 `task.blocking?.kind === 'step_approval' && (task.blocking.node == null || task.blocking.node === item.nodeId)` 才返回 `InlineApprovalCard`，否则返回 `null`。`onApprove/onReject` 调用 `handleApproval`，**把 `handleApproval` 改成 `(approved: boolean, nodeId: string)`**，不再依赖 `selectedStep`。
   e. SSE 回调里去掉 `openDrawer(matchingStep)`；改为 `scrollRef`：`event.status === 'waiting_user'` 时 `document.getElementById(`timeline-${event.node}`)?.scrollIntoView?.({block:'center'})`（给 `StepTimeline` 的 `<li>` 加 `id={`timeline-${item.nodeId}`}`，在 P6-07 的组件里补这一行）。`refetchTask()` 逻辑原样保留。
   f. 删除右侧 `<aside>`（`SectionRail` 那块）；同时删掉对 `SectionRail`、`NodeStatusBadge` 不再使用的 import。
   g. 在 `MetricChip` 行右侧放一个开关按钮：`<Button variant="outline" size="sm" aria-pressed={showGraph} onClick={() => setShowGraph(v => !v)}>{showGraph ? '收起依赖关系图' : '查看依赖关系'}</Button>`。`showGraph` 为真时：`<Suspense fallback={<p className="text-sm">正在加载依赖关系图…</p>}><section aria-label="工作流节点图" className="mo-flowchart"><WorkflowFlowchart .../></section></Suspense>`；窄屏（`<lg`）也允许显示，不再 `hidden lg:block`。
   h. 抽屉里 `allowStepApproval` 逻辑保留，使抽屉里的"批准步骤"仍可用（备用入口）。
5. `index.css`：`.mo-flowchart { height: 34rem; border: var(--mo-card-border); border-radius: var(--mo-card-radius); margin-top: var(--mo-space-4); }`。
6. 更新 `WorkflowView.test.tsx`：
   - 用例 1：收到 `waitingEvent` 后，断言页面出现 `InlineApprovalCard`（按 `role="group"` 与名称 `这个仓库比较大，需要你确认` 查找），点击里面的 `继续建立索引` 按钮 → `approve` 被调用，参数里 `approved: true`、`stepId: 'repo_ingest'`；**不再**期望抽屉自动出现。
   - 用例 `refits...`：搬到 `WorkflowFlowchart.test.tsx`，直接渲染 `WorkflowFlowchart`，保留原 mock。
   - 新增：默认不渲染 `data-testid="workflow-graph"`；点击"查看依赖关系"后（`await screen.findByTestId('workflow-graph')`）出现。
   - 新增：不再有文字 `步骤列表`（旧的右侧 aside）。
   - 其余用例（报告进度卡、恢复面板、SSE 重连）不应该需要改；如果失败，先检查是不是 import 被误删，**不要改断言**。
7. `InlineApprovalCard.test.tsx`：按钮文案来自 `copy`；`pending` 时两个按钮 disabled；点击回调。`approvalCopy.test.ts`：已知代码、未知代码有 raw reason、未知代码且 raw 是全大写代码时 `why === ''`。

## 5. 不要碰
`WorkflowNodeDetailPanel.tsx`、`SupportingDrawer.tsx`、`ReportGenerationProgressCard`、`WorkflowStatusGuide`、`workflowStore.ts`、SSE `subscribeEvents` 与重连逻辑、`task.blocking` 的 refetch。不要改后端文案。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/workflow src/stores src/app/router.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/workflow
```
手动（真实后端；或在 `WorkflowView.test.tsx` 里用假事件）：
- [ ] 进入进度页，主区域是竖向时间线；当前步骤自动展开日志。
- [ ] 步骤进入"等待确认"时页面滚到审批卡，卡上有人话说明；点"继续建立索引"后审批卡消失，步骤继续。
- [ ] "查看依赖关系"按钮能打开/收起流程图；收起后再打开不会白屏。
- [ ] 点某一行的"详情"能打开抽屉；抽屉里的计时与时间线一致。
- [ ] 页面上没有重复的右侧步骤列表。

## 7. 验收
§6 全部通过；`rg -n "@xyflow" src/features/workflow/WorkflowView.tsx` 无结果；`npm run build` 后流程图代码在单独的 chunk 里（`dist/assets` 里能找到包含 `react-flow` 的独立文件，**可选检查**）。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-08：按 docs/maintenance/refactor-tasks/P6-08-workflow-timeline-integration.md 把进度页改为时间线主视图、内嵌审批卡、流程图懒加载可选。只跑 §6。提交 "P6-08: timeline as main workflow view with inline approval and optional flowchart".
```
