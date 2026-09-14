# MO 前端插画式背景点缀、工作流视觉旅程与等待体验开发计划（V2）

> 面向：前端实现 / DeepSeek / Codex 任务执行  
> 仓库：`https://github.com/Moyiyug/MO`  
> 范围：`apps/web`  
> 目标：根据用户参考图，增加页面四周线稿插画、工作流背景插画、节点状态视觉变化、等待交互引导，并修复桌面端节点详情突脸问题。  
> 不改后端，不改报告生成。

---

## 0. 当前代码问题判断

基于当前代码和截图，本轮要解决的不是“有没有 OrnamentLayer”，而是：**装饰系统已经有雏形，但没有形成页面级布局、工作流语义和状态转化。**

当前主要问题：

1. `index.css` 已有 `mo-ornament-host / mo-ornament-layer / mo-ornament-content`，但页面级背景没有系统使用，导致大面积背景空。
2. `OrnamentLayer.tsx` 只支持少量图案，但 `WorkflowPage.tsx` 和 `StepNode.tsx` 已经在使用 `research-flow`、`halo`、`motion`、`size` 等能力，类型和实现需要统一。
3. `buildGraph.ts` 用 `x = depth * H_GAP`、`y = layerIndex * V_GAP`，多数流程会变成一条横线，视觉单调。
4. `WorkflowPage.tsx` 的 ReactFlow 仅使用 `<Background />` 和 `<Controls />`，没有工作流专属背景插画层。
5. `StepNode.tsx` running / waiting_user 有装饰尝试，但 completed 没有“线稿变填充/真实图案”的变化。
6. 桌面端点击节点仍然打开遮罩 Drawer，导致主流程图被灰色遮罩挡住，交互显得突兀。
7. `QueryState.tsx` loading 仍然主要是 Skeleton，不足以表达等待过程中的“系统正在做什么”。

---

## 1. 总体架构设计

### 1.1 新的视觉层级

```text
AppLayout / Page
├─ PageOrnamentField              页面四周背景插画，低层级，不挡内容
├─ StatusGuide                    顶部状态引导，保留轻量装饰
├─ PrimaryWorkArea
│  └─ WorkflowCanvasCard
│     ├─ FlowOrnamentBackdrop     流程图内部背景插画
│     ├─ ReactFlow Background     点阵/网格
│     ├─ ReactFlow Edges          曲线路径
│     └─ StepNode                 状态化节点卡片
└─ SupportingPanel
   └─ WorkflowNodeDetailPanel     桌面端非模态节点详情

Mobile
└─ SupportingDrawer               移动端节点详情抽屉
```

### 1.2 代码分层

| 层 | 文件 | 职责 |
|---|---|---|
| CSS contract | `apps/web/src/index.css` | 装饰层级、动画、reduced motion、页面边缘容器 |
| Ornament types | `components/common/visual/ornamentTypes.ts` | 图案、动效、尺寸、场景类型 |
| Glyph renderer | `components/common/visual/OrnamentLayer.tsx` | 统一渲染手、halo、飞鸟、星星、羽翼等 SVG |
| Page background | `components/common/visual/PageOrnamentField.tsx` | 页面四周背景装饰布局 |
| Flow background | `components/common/visual/FlowOrnamentBackdrop.tsx` | ReactFlow 画布插画背景 |
| Waiting guide | `components/common/visual/InteractiveWaitingGuide.tsx` | 等待/执行中视觉引导 |
| Workflow layout | `features/workflow/buildGraph.ts` | journey/serpentine 节点布局与边样式 |
| Workflow node | `features/workflow/StepNode.tsx` | 节点状态视觉、完成图案 |
| Node detail | `features/workflow/WorkflowNodeDetailPanel.tsx` | 节点详情内容复用，桌面 inline / 移动 drawer |
| Page integration | `pages/WorkflowPage.tsx` | 接入背景、详情面板、等待引导 |
| App integration | `components/layout/AppLayout.tsx` | 可选全局 page background |

---

## 2. 代码规范

### 2.1 Ornament 组件规范

1. 所有装饰必须使用 `aria-hidden="true"`。
2. 所有装饰层必须 `pointer-events: none`。
3. SVG 不允许包含业务文字，不允许包含可读文本。
4. SVG stroke 使用 `currentColor`，颜色由 tone class 控制。
5. 不在页面 JSX 中直接写复杂 SVG；新增图案必须放进 `OrnamentLayer.tsx` 或拆分到 `glyphs.tsx`。
6. 图案位置默认靠边，不默认居中。
7. 动画必须尊重 `prefers-reduced-motion`。
8. 不允许装饰覆盖输入框、按钮、标题、报告正文。

### 2.2 Tailwind / CSS 规范

1. 优先使用已有 CSS variables：`--mo-line`、`--mo-blue`、`--mo-ornament-*`。
2. 全局动画写在 `index.css`，组件只添加 class。
3. 页面级装饰使用固定少量 class，不散落复杂 Tailwind。
4. 不使用昂贵滤镜叠加，最多使用轻量 `blur` / `opacity` / `transform`。

### 2.3 React 规范

1. 视觉组件 props 保持纯声明式。
2. 状态到视觉的映射集中在 workflow feature，不在每个页面重复判断。
3. `StepNode` 保持 `memo`。
4. ReactFlow 背景装饰不要阻塞节点交互。
5. Drawer 和 inline panel 共用同一个详情内容组件，避免两份逻辑。

### 2.4 前后端边界规范

本轮不要求后端新增字段。

前端只消费已有字段：

```ts
PlanStep.title
PlanStep.description
PlanStep.tool
PlanStep.risk_level
PlanStep.requires_approval
NodeStatus
NodeEvent
```

状态视觉由前端映射完成，不向后端写入设计状态。

---

## 3. 具体开发任务

## Task 1：统一 Ornament 类型

### 文件

```text
apps/web/src/components/common/visual/ornamentTypes.ts
```

### 修改目标

当前类型应扩展为：

```ts
export type OrnamentVariant =
  | 'blueprint'
  | 'constellation'
  | 'manuscript'
  | 'handoff'
  | 'route'
  | 'hand'
  | 'halo'
  | 'wing'
  | 'bird'
  | 'star'
  | 'spark'
  | 'moon'
  | 'research-flow'
  | 'completion-bloom'
  | 'none'

export type OrnamentPlacement =
  | 'top-right'
  | 'top-left'
  | 'bottom-right'
  | 'bottom-left'
  | 'center'
  | 'edge-left'
  | 'edge-right'

export type OrnamentDensity = 'low' | 'medium' | 'high'
export type OrnamentTone = 'blue' | 'slate' | 'amber' | 'green' | 'red' | 'violet'
export type OrnamentMotion = 'none' | 'float' | 'pulse' | 'draw' | 'orbit' | 'settle'
export type OrnamentSize = 'sm' | 'md' | 'lg' | 'xl' | 'page'
export type OrnamentScene = 'task-create' | 'plan-review' | 'workflow' | 'comparison' | 'report' | 'history'
```

### 验收

- `StepNode.tsx` 当前 `variant="research-flow"`、`variant="halo"`、`motion="draw"`、`size="sm"` 不再 TypeScript 报错。

---

## Task 2：扩展 OrnamentLayer 图案和动效

### 文件

```text
apps/web/src/components/common/visual/OrnamentLayer.tsx
```

### 新 props

```ts
interface OrnamentLayerProps {
  variant?: OrnamentVariant
  placement?: OrnamentPlacement
  density?: OrnamentDensity
  tone?: OrnamentTone
  motion?: OrnamentMotion
  size?: OrnamentSize
  className?: string
}
```

### 参考实现

```tsx
const MOTION_CLASS: Record<OrnamentMotion, string> = {
  none: '',
  float: 'mo-ornament-float',
  pulse: 'mo-ornament-pulse',
  draw: 'mo-ornament-draw',
  orbit: 'mo-ornament-orbit',
  settle: 'mo-ornament-settle',
}

const SIZE_CLASS: Record<OrnamentSize, string> = {
  sm: 'h-16 w-24',
  md: 'h-28 w-48',
  lg: 'h-40 w-72',
  xl: 'h-56 w-[28rem]',
  page: 'h-72 w-[34rem]',
}
```

### 新增 glyph

至少实现以下图案：

```tsx
function HandGlyph() {
  return (
    <>
      <path d="M42 96 C44 72 58 62 72 70 C80 74 78 88 76 100" stroke="currentColor" strokeWidth="1.25" />
      <path d="M72 70 C80 52 94 54 96 74" stroke="currentColor" strokeWidth="1.15" />
      <path d="M96 74 C104 56 118 62 116 82" stroke="currentColor" strokeWidth="1.1" />
      <path d="M116 82 C126 68 140 76 132 96 C124 118 102 126 78 120 C58 116 44 108 42 96" stroke="currentColor" strokeWidth="1.2" />
      <path d="M34 128 C68 140 114 142 150 116" stroke="currentColor" strokeWidth="0.85" opacity="0.35" />
    </>
  )
}

function HaloGlyph() {
  return (
    <>
      <ellipse cx="120" cy="48" rx="42" ry="14" stroke="currentColor" strokeWidth="1.2" />
      <path d="M86 52 C96 72 144 72 154 52" stroke="currentColor" strokeWidth="0.85" opacity="0.45" />
      <circle cx="78" cy="96" r="4" stroke="currentColor" strokeWidth="1" opacity="0.45" />
      <circle cx="166" cy="88" r="3" stroke="currentColor" strokeWidth="1" opacity="0.45" />
    </>
  )
}

function BirdGlyph() {
  return (
    <>
      <path d="M40 78 C68 48 96 56 118 86" stroke="currentColor" strokeWidth="1.2" />
      <path d="M118 86 C146 50 184 48 210 72" stroke="currentColor" strokeWidth="1.2" />
      <path d="M80 104 C104 92 132 94 160 110" stroke="currentColor" strokeWidth="0.8" opacity="0.4" />
    </>
  )
}

function WingGlyph() {
  return (
    <>
      <path d="M48 112 C76 56 128 42 194 58" stroke="currentColor" strokeWidth="1.2" />
      <path d="M68 112 C96 78 128 68 176 72" stroke="currentColor" strokeWidth="0.9" opacity="0.55" />
      <path d="M88 116 C112 94 136 88 166 92" stroke="currentColor" strokeWidth="0.8" opacity="0.4" />
    </>
  )
}

function CompletionBloomGlyph() {
  return (
    <>
      <circle cx="120" cy="76" r="18" fill="currentColor" opacity="0.08" />
      <path d="M120 44 V22 M120 130 V108 M88 76 H64 M176 76 H152" stroke="currentColor" strokeWidth="1.1" />
      <path d="M98 54 L82 38 M142 54 L158 38 M98 98 L82 114 M142 98 L158 114" stroke="currentColor" strokeWidth="0.9" opacity="0.65" />
      <circle cx="120" cy="76" r="6" fill="currentColor" opacity="0.22" />
    </>
  )
}
```

### 注意

- 图案只是参考，可微调，但必须是线稿风格。
- completed 状态可以使用 `fill="currentColor" opacity="0.08~0.18"` 形成“从线稿变真实”的感觉。

---

## Task 3：补充全局 CSS 动画和安全区域

### 文件

```text
apps/web/src/index.css
```

### 添加或完善

```css
.mo-page-ornament-field {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  overflow: hidden;
}

.mo-page-ornament-edge {
  position: absolute;
  pointer-events: none;
  user-select: none;
}

.mo-page-content-layer {
  position: relative;
  z-index: 1;
}

.mo-ornament-float {
  animation: mo-ornament-float 7s ease-in-out infinite;
}

.mo-ornament-pulse {
  animation: mo-ornament-pulse 2.4s ease-in-out infinite;
}

.mo-ornament-draw path,
.mo-ornament-draw circle,
.mo-ornament-draw ellipse {
  stroke-dasharray: 220;
  stroke-dashoffset: 220;
  animation: mo-ornament-draw 2.8s ease-in-out infinite alternate;
}

.mo-ornament-settle {
  animation: mo-ornament-settle 420ms ease-out both;
}

@keyframes mo-ornament-float {
  0%, 100% { transform: translate3d(0, 0, 0) rotate(0deg); }
  50% { transform: translate3d(0, -8px, 0) rotate(1.6deg); }
}

@keyframes mo-ornament-pulse {
  0%, 100% { opacity: 0.38; transform: scale(1); }
  50% { opacity: 0.68; transform: scale(1.035); }
}

@keyframes mo-ornament-draw {
  to { stroke-dashoffset: 0; }
}

@keyframes mo-ornament-settle {
  from { opacity: 0; transform: translateY(8px) scale(0.96); }
  to { opacity: 1; transform: translateY(0) scale(1); }
}

@media (prefers-reduced-motion: reduce) {
  .mo-ornament-float,
  .mo-ornament-pulse,
  .mo-ornament-draw,
  .mo-ornament-settle {
    animation: none !important;
  }
}
```

### 关键要求

- 页面级装饰必须 z-index 低于内容。
- 中心区域避免大型图案。
- 低透明度，不能造成文字识别困难。

---

## Task 4：新增 PageOrnamentField

### 文件

```text
apps/web/src/components/common/visual/PageOrnamentField.tsx
```

### 目标

页面背景四周统一点缀，不要每个页面手写绝对定位。

### 参考代码

```tsx
import { OrnamentLayer } from './OrnamentLayer'
import type { OrnamentScene, OrnamentVariant } from './ornamentTypes'

interface PageOrnamentItem {
  variant: OrnamentVariant
  className: string
  tone?: 'blue' | 'slate' | 'amber' | 'green' | 'violet'
  motion?: 'none' | 'float' | 'pulse' | 'draw' | 'settle'
  size?: 'sm' | 'md' | 'lg' | 'xl' | 'page'
}

const SCENE_ORNAMENTS: Record<OrnamentScene, PageOrnamentItem[]> = {
  workflow: [
    { variant: 'hand', size: 'xl', tone: 'blue', motion: 'float', className: 'left-[-9rem] top-[8rem] opacity-45' },
    { variant: 'halo', size: 'lg', tone: 'amber', motion: 'pulse', className: 'right-[-5rem] top-[10rem] opacity-35' },
    { variant: 'bird', size: 'lg', tone: 'slate', motion: 'float', className: 'left-[6%] bottom-[8rem] opacity-30' },
    { variant: 'star', size: 'md', tone: 'blue', motion: 'pulse', className: 'right-[8%] bottom-[5rem] opacity-32' },
  ],
  report: [
    { variant: 'wing', size: 'xl', tone: 'blue', motion: 'float', className: 'right-[-7rem] top-[8rem] opacity-38' },
    { variant: 'completion-bloom', size: 'lg', tone: 'green', motion: 'settle', className: 'left-[-4rem] bottom-[9rem] opacity-34' },
  ],
  task-create: [
    { variant: 'hand', size: 'xl', tone: 'blue', motion: 'float', className: 'left-[-8rem] bottom-[10rem] opacity-36' },
    { variant: 'halo', size: 'lg', tone: 'amber', motion: 'pulse', className: 'right-[-4rem] top-[7rem] opacity-30' },
    { variant: 'bird', size: 'md', tone: 'slate', motion: 'float', className: 'right-[10%] bottom-[6rem] opacity-30' },
  ],
  plan-review: [
    { variant: 'route', size: 'xl', tone: 'blue', motion: 'draw', className: 'right-[-6rem] top-[9rem] opacity-30' },
    { variant: 'halo', size: 'md', tone: 'amber', motion: 'pulse', className: 'left-[-3rem] bottom-[8rem] opacity-28' },
  ],
  comparison: [
    { variant: 'constellation', size: 'xl', tone: 'blue', motion: 'float', className: 'right-[-5rem] top-[8rem] opacity-30' },
    { variant: 'star', size: 'lg', tone: 'violet', motion: 'pulse', className: 'left-[-4rem] bottom-[7rem] opacity-28' },
  ],
  history: [
    { variant: 'manuscript', size: 'xl', tone: 'slate', motion: 'float', className: 'right-[-6rem] top-[8rem] opacity-28' },
  ],
}

export function PageOrnamentField({ scene }: { scene: OrnamentScene }) {
  const items = SCENE_ORNAMENTS[scene] ?? []

  return (
    <div className="mo-page-ornament-field hidden lg:block" aria-hidden="true">
      {items.map((item, index) => (
        <div key={`${item.variant}-${index}`} className={`mo-page-ornament-edge ${item.className}`}>
          <OrnamentLayer
            variant={item.variant}
            tone={item.tone ?? 'blue'}
            motion={item.motion ?? 'none'}
            size={item.size ?? 'lg'}
            density="low"
            className="relative"
          />
        </div>
      ))}
    </div>
  )
}
```

### 接入方式

优先在页面根部接入，而不是 AppLayout 一次性全局接入。

示例：

```tsx
<div className="relative">
  <PageOrnamentField scene="workflow" />
  <div className="mo-page-content-layer mo-page-shell">
    ...
  </div>
</div>
```

这样不同页面可以用不同场景图案。

---

## Task 5：新增 FlowOrnamentBackdrop

### 文件

```text
apps/web/src/components/common/visual/FlowOrnamentBackdrop.tsx
```

### props

```ts
interface FlowOrnamentBackdropProps {
  total: number
  completed: number
  running: number
  waitingUser: number
}
```

### 参考代码

```tsx
export function FlowOrnamentBackdrop({ total, completed, running, waitingUser }: FlowOrnamentBackdropProps) {
  const progress = total > 0 ? completed / total : 0

  return (
    <div className="pointer-events-none absolute inset-0 z-0 overflow-hidden" aria-hidden="true">
      <div className="absolute left-[-3rem] top-8 opacity-25">
        <OrnamentLayer variant="hand" size="lg" tone="blue" motion={running > 0 ? 'float' : 'none'} />
      </div>
      <div className="absolute right-[-2rem] top-10 opacity-25">
        <OrnamentLayer variant="halo" size="md" tone={waitingUser > 0 ? 'amber' : 'slate'} motion={waitingUser > 0 ? 'pulse' : 'none'} />
      </div>
      <div className="absolute left-[8%] bottom-6 opacity-20">
        <OrnamentLayer variant="wing" size="lg" tone="slate" motion="float" />
      </div>
      <div className="absolute right-[8%] bottom-6 opacity-25">
        <OrnamentLayer
          variant={progress >= 0.8 ? 'completion-bloom' : 'bird'}
          size="lg"
          tone={progress >= 0.8 ? 'green' : 'blue'}
          motion={progress > 0 ? 'settle' : 'none'}
        />
      </div>
    </div>
  )
}
```

### 接入 WorkflowPage

将当前：

```tsx
<CardContent className="h-[480px] p-0">
  <ReactFlow ...>
    <Background />
    <Controls />
  </ReactFlow>
</CardContent>
```

改为：

```tsx
<CardContent className="relative h-[560px] overflow-hidden p-0">
  <FlowOrnamentBackdrop
    total={workflowStatusCounts.total}
    completed={workflowStatusCounts.completed}
    running={workflowStatusCounts.running}
    waitingUser={workflowStatusCounts.waiting_user}
  />
  <ReactFlow
    className="relative z-10 bg-transparent"
    nodes={nodes}
    edges={edges}
    ...
    fitView
    fitViewOptions={{ padding: 0.24 }}
    minZoom={0.55}
    maxZoom={1.35}
  >
    <Background gap={18} size={1} />
    <Controls />
  </ReactFlow>
</CardContent>
```

---

## Task 6：重做 workflow graph layout

### 文件

```text
apps/web/src/features/workflow/buildGraph.ts
```

### 当前问题

当前位置计算：

```ts
position: { x: d * H_GAP, y: i * V_GAP }
```

在单链路任务里会变成一条横线。

### 目标布局

实现 journey / serpentine layout。

### 参考代码

```ts
const CARD_W = 240
const COLUMN_GAP = 290
const ROW_GAP = 170
const WAVE_OFFSET = 42

function orderedStepsByDependency(steps: PlanStep[]): PlanStep[] {
  // 简化：先保留原顺序，后续可按 depends_on 拓扑排序
  return steps
}

function getJourneyPosition(index: number, total: number) {
  const perRow = total <= 6 ? 3 : 4
  const row = Math.floor(index / perRow)
  const colRaw = index % perRow
  const col = row % 2 === 0 ? colRaw : perRow - 1 - colRaw
  return {
    x: col * COLUMN_GAP,
    y: row * ROW_GAP + (col % 2 === 1 ? WAVE_OFFSET : 0),
  }
}
```

构建节点：

```ts
const ordered = orderedStepsByDependency(steps)
ordered.forEach((step, index) => {
  nodes.push({
    id: step.node_id,
    type: 'stepNode',
    position: getJourneyPosition(index, ordered.length),
    data: { ... },
  })
})
```

边：

```ts
edges.push({
  id: `${dep}->${step.id}`,
  source: sourceNodeId,
  target: step.node_id,
  animated: targetStatus === 'running',
  type: 'smoothstep',
  style: {
    strokeWidth: targetStatus === 'running' ? 2 : 1.2,
  },
})
```

### 注意

- 不要伪造 completed / running，只改变布局。
- 原有 `stepStatusToDisplayStatus` 保留。
- 若 depends_on 是复杂 DAG，先保证可读，再考虑精确拓扑。

---

## Task 7：升级 StepNode 状态视觉

### 文件

```text
apps/web/src/features/workflow/StepNode.tsx
```

### 修改目标

1. running：显示 draw 动画。
2. waiting_user：显示 halo pulse。
3. completed：显示 completion-bloom / star / bird，带少量 fill。
4. pending：低对比线稿。
5. failed：警示，不使用可爱图案。

### 参考逻辑

```tsx
const ornament =
  displayStatus === 'running' ? (
    <OrnamentLayer variant="research-flow" motion="draw" density="low" tone="blue" size="sm" />
  ) : displayStatus === 'waiting_user' ? (
    <OrnamentLayer variant="halo" motion="pulse" density="low" tone="amber" size="sm" />
  ) : displayStatus === 'completed' ? (
    <OrnamentLayer variant="completion-bloom" motion="settle" density="medium" tone="green" size="sm" />
  ) : null
```

### 样式调整

```tsx
<div
  className={cn(
    'mo-ornament-host mo-blueprint-panel min-w-[220px] max-w-[260px] rounded-xl border-2 px-4 py-3 shadow-sm transition-transform duration-200',
    displayStatus === 'running' && 'scale-[1.02] shadow-blue-200/60',
    displayStatus === 'completed' && 'bg-emerald-50/35',
    NODE_STYLE[displayStatus],
  )}
>
```

### 避免突脸

- 节点卡片不要过大。
- 图案只在右上角或背景低透明度。
- 标题保持最高层级 `mo-ornament-content`。

---

## Task 8：桌面端节点详情改为 inline panel

### 文件

```text
apps/web/src/features/workflow/WorkflowNodeDetailPanel.tsx
apps/web/src/pages/WorkflowPage.tsx
apps/web/src/stores/workflowStore.ts
```

### 8.1 新增 WorkflowNodeDetailPanel

把当前 Drawer 里的详情内容抽出来复用。

```tsx
interface WorkflowNodeDetailPanelProps {
  step: PlanStep | null
  event?: NodeEvent
  status?: NodeStatus
  onApprove?: (approved: boolean) => void
  approving?: boolean
}
```

无选中节点时显示轻量引导：

```tsx
<VisualGuideCard
  eyebrow="node detail"
  title="选择一个节点查看进展"
  description="点击流程图中的节点，可以查看当前步骤在做什么、输出、证据和日志。"
  ornament="hand"
  steps={['点击节点', '查看状态与日志', '需要审批时在这里操作']}
/>
```

### 8.2 WorkflowPage 桌面点击只 select，不 open drawer

当前：

```tsx
if (step) openDrawer(step)
```

改为：

```tsx
if (step) selectStep(step)
```

需要从 store 取出 `selectStep`：

```tsx
const { selectStep, openDrawer, ... } = useWorkflowStore()
```

### 8.3 SupportingPanel 内容替换

当前右侧面板主要显示 `SectionRail`。调整为：

```tsx
<SupportingPanel title="执行状态" className="hidden lg:block">
  <SectionRail ... />
  <div className="mt-4 border-t pt-4">
    <WorkflowNodeDetailPanel
      step={selectedStep}
      event={selectedEvent}
      status={selectedStep ? nodeStatuses[selectedStep.node_id] ?? ... : undefined}
      onApprove={handleStepApprove}
      approving={approveStep.isPending}
    />
  </div>
</SupportingPanel>
```

### 8.4 移动端保留 Drawer

移动端时间线仍然使用：

```tsx
onClick: () => openDrawer(s)
```

桌面 ReactFlow 使用 `selectStep`。

### 验收

- 桌面点击节点不出现全屏灰色遮罩。
- 右侧面板显示详情。
- 移动端仍可打开 Drawer。

---

## Task 9：等待过程增加 InteractiveWaitingGuide

### 文件

```text
apps/web/src/components/common/visual/InteractiveWaitingGuide.tsx
apps/web/src/components/common/QueryState.tsx
apps/web/src/pages/WorkflowPage.tsx
```

### 组件 props

```ts
interface InteractiveWaitingGuideProps {
  title: string
  description?: string
  currentStep?: string
  nextStep?: string
  tone?: 'blue' | 'amber' | 'green'
  ornament?: OrnamentVariant
}
```

### 参考实现

```tsx
export function InteractiveWaitingGuide({
  title,
  description,
  currentStep,
  nextStep,
  tone = 'blue',
  ornament = 'hand',
}: InteractiveWaitingGuideProps) {
  return (
    <div className="mo-ornament-host mo-blueprint-panel rounded-xl border p-4">
      <OrnamentLayer
        variant={ornament}
        placement="top-right"
        size="md"
        tone={tone}
        motion={tone === 'amber' ? 'pulse' : 'float'}
        density="low"
      />
      <div className="mo-ornament-content space-y-3">
        <div>
          <p className="text-sm font-semibold">{title}</p>
          {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
        </div>
        {currentStep && (
          <div className="rounded-md border bg-blue-50/50 px-3 py-2 text-sm text-blue-900">
            正在处理：{currentStep}
          </div>
        )}
        {nextStep && (
          <p className="text-xs text-muted-foreground">下一步：{nextStep}</p>
        )}
      </div>
    </div>
  )
}
```

### WorkflowPage 接入

在 running 状态时，在右侧面板或节点图上方显示：

```tsx
const runningStep = plan.proposed_steps.find((s) => nodeStatuses[s.node_id] === 'running')
const nextPendingStep = plan.proposed_steps.find((s) => !nodeStatuses[s.node_id] || nodeStatuses[s.node_id] === 'pending')

{runningStep && (
  <InteractiveWaitingGuide
    title="MO 正在推进调研"
    description="当前节点完成后，工作流会自动进入下一步。"
    currentStep={runningStep.title}
    nextStep={nextPendingStep?.title}
    ornament="hand"
  />
)}
```

### QueryState loading 替换

当前：

```tsx
return <BlueprintSkeleton className="my-12" lines={5} />
```

可改为：

```tsx
return (
  <InteractiveWaitingGuide
    title="正在加载调研数据"
    description="MO 正在读取任务状态和页面数据。"
    ornament="halo"
  />
)
```

也可以保留 Skeleton 作为内部内容。

---

## Task 10：WorkflowPage 接入页面级背景

### 文件

```text
apps/web/src/pages/WorkflowPage.tsx
```

### 当前根结构

```tsx
<div className="mo-page-shell">
  <StatusGuide ... />
  ...
</div>
```

### 修改后

```tsx
<div className="relative">
  <PageOrnamentField scene="workflow" />
  <div className="mo-page-content-layer mo-page-shell">
    <StatusGuide ... />
    ...
  </div>
</div>
```

### 注意

- 不要把 PageOrnamentField 放在卡片里面。
- 不要把大图案放页面中间。
- 对于截图中右侧空白区域，可以在右边缘放 halo / bird，但透明度低。

---

## Task 11：其他页面逐步接入

优先级：

1. `WorkflowPage.tsx`
2. `TaskCreatePage.tsx`
3. `PlanReviewPage.tsx`
4. `ReportPage.tsx`
5. `ComparisonPage.tsx`
6. `HistoryPage.tsx`

统一模式：

```tsx
<div className="relative">
  <PageOrnamentField scene="xxx" />
  <div className="mo-page-content-layer mo-page-shell ...">
    ...
  </div>
</div>
```

如果页面已有 `mo-page-shell`，不要嵌套两个 `mo-page-shell`。

---

## 4. 测试规范

### 4.1 自动测试

执行：

```bash
cd apps/web
npm run build
npm run lint
npm run test
```

### 4.2 建议新增单元测试

由于 `package.json` 已使用 `node --test tests/*.test.mjs`，可以新增纯函数测试。

#### 新增测试：workflow layout

```text
apps/web/tests/workflowLayout.test.mjs
```

测试点：

1. 6 个节点不会全部同一 y 坐标。
2. 所有节点都有位置。
3. edges 使用 `smoothstep`。
4. running target edge animated 为 true。

#### 新增测试：ornament plan

如果抽出 `resolvePageOrnaments(scene)` 纯函数，可测试：

1. workflow 至少有 hand / halo / bird。
2. 所有 ornament class 不包含 `left-[50%]` 这类强居中定位。
3. mobile 下不会渲染过多图案。

### 4.3 手动验收

#### 页面背景

- 打开 Workflow 页。
- 在 1440px 宽度下，页面左边缘、右边缘、底部空白区域可以看到线稿元素。
- 顶部卡片之外也有装饰。
- 正文和按钮不被遮挡。

#### 工作流画布

- 6 个节点不再一条横线。
- 节点分布有上下错落。
- running 节点有轻微描线动画。
- completed 节点出现更实的完成图案。
- waiting_user 节点有 halo 提示。

#### 节点详情

- 桌面点击节点，右侧面板显示详情，不弹全屏遮罩。
- 移动端点击节点，Drawer 正常打开。

#### 等待过程

- 任务执行中，页面明确显示当前正在处理哪个节点。
- 用户能看到下一步预告。
- 动效不晃眼。

#### 可访问性

- Tab 导航不进入装饰元素。
- 点击背景装饰不会阻止 ReactFlow 拖拽/缩放/节点点击。
- reduced motion 下动画关闭。

---

## 5. 开发顺序

### Phase 1：修类型和 OrnamentLayer 能力

1. 扩展 `ornamentTypes.ts`。
2. 扩展 `OrnamentLayer.tsx` props。
3. 增加 hand / halo / wing / bird / star / completion-bloom / research-flow glyph。
4. 增加 motion / size class。
5. 跑 `npm run build`，先消灭类型错误。

### Phase 2：页面级背景

1. 新增 `PageOrnamentField.tsx`。
2. 新增 CSS：page ornament field、edge、content layer。
3. 先接入 `WorkflowPage.tsx`。
4. 验证图案是否靠边，不在中心。
5. 再接入 TaskCreate / PlanReview / Report / Comparison。

### Phase 3：工作流画布升级

1. 新增 `FlowOrnamentBackdrop.tsx`。
2. 修改 `WorkflowPage.tsx` 的 ReactFlow 容器高度、relative/z-index。
3. 修改 `buildGraph.ts` 为 journey layout。
4. 优化 edge style 和 fitView。
5. 检查 6 个节点布局效果。

### Phase 4：节点状态视觉

1. 修改 `StepNode.tsx` 状态 ornament。
2. completed 增加 completion-bloom / star。
3. running 保持 draw 动画。
4. waiting_user 使用 halo pulse。
5. failed 保持清晰警示。

### Phase 5：节点详情交互改造

1. 新增 `WorkflowNodeDetailPanel.tsx`。
2. 抽出 Drawer 内详情内容复用。
3. 桌面 ReactFlow 点击使用 `selectStep`。
4. 右侧 `SupportingPanel` 显示节点详情。
5. 移动端保留 Drawer。

### Phase 6：等待体验

1. 新增 `InteractiveWaitingGuide.tsx`。
2. Workflow running 时接入。
3. QueryState loading 可替换或组合 skeleton。
4. PlanReview / Report 生成等待态后续可复用。

### Phase 7：测试和视觉验收

1. build / lint / test。
2. 检查截图场景。
3. 检查 reduced motion。
4. 检查移动端。
5. 检查点击、拖拽、缩放。

---

## 6. 关键验收清单

### 必须满足

- [ ] 页面四周可见手、halo、飞鸟、星星、羽翼等线稿点缀。
- [ ] 图案不集中在页面正中间。
- [ ] 顶部卡片之外也能看到装饰元素。
- [ ] 工作流节点不是单行横排。
- [ ] 工作流背景有插画元素，但不遮挡节点。
- [ ] completed 节点有从线稿到更实图案的状态变化。
- [ ] running 节点有轻量动画。
- [ ] waiting_user 节点有 halo / 手势提示。
- [ ] 桌面端点击节点不弹遮罩 Drawer。
- [ ] 移动端节点详情仍可用 Drawer。
- [ ] `npm run build` 通过。
- [ ] `npm run lint` 通过。

### 不允许出现

- [ ] 大图案压住正文。
- [ ] 图案阻止按钮点击或 ReactFlow 交互。
- [ ] 页面中心出现大面积装饰导致内容散乱。
- [ ] 动画高频闪烁。
- [ ] 新增后端字段或 API 依赖。
- [ ] 使用大体积图片资源。

---

## 7. 最终交付说明

本轮最终交付应让截图里的 Workflow 页明显变成：

```text
边缘有线稿手 / halo / 鸟 / 星星
流程图不再是一排盒子，而是上下错落的研究路径
流程图背景里有淡淡的插画轨迹
节点执行中有描线动画
节点完成后出现更实的完成图案
节点详情在右侧面板里展示，不再突脸遮挡主流程
等待时告诉用户当前在做什么和下一步是什么
```

实现上必须沿用当前仓库已有的视觉基础：

```text
index.css ornament contract
OrnamentLayer
VisualGuideCard
BlueprintPanel
SectionRail
StatusGuide
ReactFlow + StepNode + buildGraph
```

不要重做系统，不要引入重资源，只做一次有组织的视觉体验升级。
