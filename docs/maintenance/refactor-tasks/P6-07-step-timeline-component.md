# P6-07 进度页（1/2）：时间线模型与组件

> 对应建议 2。前置：P6-06。规模：M（1 个提交）。**只新增，不接入 `WorkflowView`**（P6-08 接入）。

## 1. 目标
做一个竖向"步骤时间线"：每步一行（状态点、步骤名、耗时、一句话产出），当前步骤自动展开显示最近几行日志；等待审批的步骤展示一张内嵌审批卡槽位。

## 2. 背景（已核对）
- 数据来源（都已存在）：`PlanStep`（`types/plan.ts`：`id,node_id,title,description,tool,risk_level,requires_approval,...`）、`useWorkflowStore()` 的 `nodeStatuses: Record<string, NodeStatus>` 与 `eventsByNode: Record<string, NodeEvent>`（`stores/workflowStore.ts`）、`NodeEvent`（`types/events.ts`：`output_summary, logs, error_message, next_action, created_at`）。
- 状态枚举 `NodeStatus = pending | running | waiting_user | completed | failed | skipped`（`types/enums.ts`）。
- 文案：工具名 `STEP_TOOL_COPY[step.tool]?.label`（`lib/uiCopy.ts`）；状态徽章 `NodeStatusBadge`（`components/common/StatusBadge.tsx`）；颜色类 `NODE_STYLE`（`features/workflow/statusColor.ts`）。
- 计时：`features/workflow/useElapsed.ts` 的 `useElapsed(active, key)` 与 `formatElapsed(seconds)`；`StepNode` 和 `WorkflowNodeDetailPanel` 已共用同一个 `key = step.id`。时间线**必须用同一个 key（`step.id`）**，否则三处计时会不一致。
- 日志里有内部调试行（例如键值对、JSON、`[debug]` 之类）。本任务做一个**保守的**过滤函数，规则见 §4 步骤 2；不确定的行保留，不要过度删除。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/workflow/timeline/timelineModel.ts` | 新建：纯函数 |
| `apps/web/src/features/workflow/timeline/timelineModel.test.ts` | 新建 |
| `apps/web/src/features/workflow/timeline/StepTimeline.tsx` | 新建 |
| `apps/web/src/features/workflow/timeline/StepTimeline.test.tsx` | 新建 |
| `apps/web/src/index.css` | 加 `.mo-timeline*` 样式 |

## 4. 步骤（提交 1）
1. `timelineModel.ts`：
```ts
export interface TimelineItem {
  nodeId: string          // step.node_id
  stepId: string          // step.id，给 useElapsed 当 key
  index: number           // 从 1 开始
  title: string
  toolLabel: string
  status: NodeStatus
  summary: string | null  // 一句话产出
  logs: string[]          // 过滤后的最近 5 行
  errorMessage: string | null
  nextAction: string | null
  highRisk: boolean
}
export function buildTimelineItems(
  steps: PlanStep[],
  statuses: Record<string, NodeStatus>,
  events: Record<string, NodeEvent>,
  executionFinished: boolean,
): TimelineItem[]
export function friendlyLogs(logs: string[] | undefined, limit?: number): string[]
export function currentTimelineNodeId(items: TimelineItem[]): string | null
```
2. 规则：
   - 顺序：沿用 `steps` 原顺序（`buildGraph.ts` 里的 `orderedStepsByDependency` 现在是私有函数；**本任务先把它加上 `export`**，时间线用它排序，这是本任务对 `buildGraph.ts` 的唯一改动）。
   - `status`：`statuses[node_id] ?? (step.status === 'skipped' ? 'skipped' : 'pending')`；若 `executionFinished` 且结果是 `pending|running` 则改为 `completed`（与 `WorkflowView` 里 `counts` 的口径一致）。
   - `summary`：`event.output_summary`（trim 后非空）→ 否则 `event.input_summary` → 否则 `null`。
   - `friendlyLogs(logs, limit = 5)`：取最后 `limit` 行；丢弃以下行（正则）：`/^\s*[\[{]/`（JSON/列表）、`/^\s*(DEBUG|TRACE)\b/i`、`/\b[a-z_]+=\S+(\s+[a-z_]+=\S+){2,}/`（三个及以上 `key=value`）；每行截断 160 字符加 `…`。
   - `currentTimelineNodeId`：第一个 `waiting_user`，没有则第一个 `running`，再没有则最后一个 `failed`，否则 `null`。
3. `StepTimeline.tsx`：
```tsx
interface StepTimelineProps {
  items: TimelineItem[]
  currentNodeId: string | null
  renderApproval?: (item: TimelineItem) => ReactNode   // 仅 waiting_user 的行调用
  onOpenDetail: (nodeId: string) => void               // “详情”按钮（打开原抽屉）
}
```
   - `<ol className="mo-timeline" aria-label="执行步骤">`，每项 `<li data-status={status} data-current={current||undefined}>`。
   - 左侧状态点：圆形 14px；`completed` 绿 `CheckCircle2`、`running` 蓝 `Loader2 animate-spin`、`waiting_user` 琥珀 `AlertCircle`、`failed` 红 `XCircle`、`pending/skipped` 灰空心圆。图标都带 `aria-label`（复用 `NODE_STATUS_COPY[status].label`）。
   - 行头：`第 N 步 · {title}`、`toolLabel`（`text-xs`）、计时（只有 `running` 显示，`useElapsed(status === 'running', item.stepId)` + `formatElapsed`，`data-testid="timeline-elapsed"`）。**`useElapsed` 是 hook，必须放在子组件 `TimelineRow` 里调用，不能在 `map` 里直接调用。**
   - 行体：有 `summary` 就显示一行；`current` 行默认展开，显示 `logs`（`ul.mo-log-surface`，`text-xs`）、`errorMessage`（红色块）、`nextAction`（琥珀块）。非当前行用 `<details>` 折叠，summary 文案 `查看日志（N 行）`，没有日志就不渲染。
   - `status === 'waiting_user'` 且传入 `renderApproval` 时，在行体里渲染 `renderApproval(item)`，外层 `div.mo-timeline-approval`（琥珀底）。
   - 每行右侧一个 `Button variant="ghost" size="sm"`：`详情`，点击 `onOpenDetail(item.nodeId)`。
   - 当前行加 `ref`，`current` 变化时 `scrollIntoView({ block: 'nearest', behavior: 'smooth' })`；jsdom 没有该方法，写成 `el?.scrollIntoView?.(...)`。
4. `index.css`：
```css
  .mo-timeline { list-style: none; margin: 0; padding: 0; }
  .mo-timeline > li { position: relative; display: grid; grid-template-columns: 1.75rem minmax(0, 1fr) auto; gap: 0 var(--mo-space-3); padding: var(--mo-space-3) 0; }
  .mo-timeline > li:not(:last-child)::before { content: ''; position: absolute; left: 0.8rem; top: 2.1rem; bottom: -0.4rem; width: 1px; background: var(--mo-line); }
  .mo-timeline > li[data-current] { background: color-mix(in oklch, var(--mo-blue-faint) 55%, transparent); }
  .mo-timeline > li[data-status='waiting_user'] { background: var(--mo-amber-bg); }
  .mo-timeline-approval { margin-top: var(--mo-space-3); padding: var(--mo-space-4); border: 1px solid var(--mo-amber-line); border-radius: var(--mo-card-radius); background: var(--mo-paper-strong); }
```
5. 测试：
   - `timelineModel.test.ts`：顺序按依赖；`executionFinished` 把 `running` 变 `completed`；`friendlyLogs` 丢弃 `{"a":1}`、`DEBUG x`、`a=1 b=2 c=3` 并保留普通中文行、只留最后 5 行、超长截断；`currentTimelineNodeId` 优先级。
   - `StepTimeline.test.tsx`：当前行展开且显示日志；`waiting_user` 行调用 `renderApproval`；点"详情"触发 `onOpenDetail`；`running` 行有 `timeline-elapsed`；非当前行日志在 `<details>` 里。

## 5. 不要碰
`WorkflowView.tsx`、`StepNode.tsx`、`WorkflowNodeDetailPanel.tsx`、`useElapsed.ts`（原样复用）、`workflowStore.ts`。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/workflow/timeline src/features/workflow/WorkflowProgress.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/workflow
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
```

## 7. 验收
§6 通过；`buildGraph.ts` 的 diff 只有一个 `export` 关键字。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-07：按 docs/maintenance/refactor-tasks/P6-07-step-timeline-component.md 新增 features/workflow/timeline/ 下的模型、组件与测试，并导出 orderedStepsByDependency。不要改 WorkflowView。只跑 §6。提交 "P6-07: step timeline model and component".
```
