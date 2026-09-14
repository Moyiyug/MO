# 开发计划：MO 前端背景线稿点缀、动画引导与等待体验升级

> 版本：v1.0  
> 仓库：`https://github.com/Moyiyug/MO`  
> 范围：`apps/web`  
> 目标：在现有视觉系统上加入参考图风格的背景线稿、手部/天使环/羽翼等点缀，并优化等待过程交互感。

---

## 1. 当前代码基础

本计划基于当前 `apps/web` 前端代码，不重写现有 UI 框架。

### 1.1 已有视觉基础

当前已有：

```text
apps/web/src/index.css
apps/web/src/components/common/StatusGuide.tsx
apps/web/src/components/common/InfoHierarchy.tsx
apps/web/src/components/common/QueryState.tsx
apps/web/src/components/common/visual/
```

其中：

- `index.css` 已定义 `--mo-ornament-blue`、`--mo-ornament-amber`、`--mo-ornament-green` 等 ornament 色彩变量。
- `index.css` 已存在 `.mo-ornament-host`、`.mo-ornament-layer`、`.mo-ornament-content`、`.mo-ornament-safe-tr` 等装饰层 CSS contract。
- `StatusGuide.tsx` 已使用 `OrnamentLayer`，并支持 `ornament`、`ornamentLabel` 参数。
- `OrnamentLayer.tsx` 已实现 `blueprint`、`constellation`、`manuscript`、`handoff`、`route` 五种线稿图案。
- `VisualGuideCard.tsx` 已可在侧栏展示带图案的引导卡片。
- `QueryState.tsx` 当前 loading 只返回 `BlueprintSkeleton`。
- `BlueprintSkeleton.tsx` 当前只是几条渐变骨架线，缺少阶段引导。

### 1.2 当前不足

当前代码已经有 ornament 雏形，但不满足本轮业务诉求：

1. 缺少页面背景级装饰层。图案主要在卡片内部，不在整个页面空白区域。
2. 缺少参考图里的关键元素：手、天使环、翅膀、漂浮线条。
3. `OrnamentLayer` 没有 motion 参数，无法统一控制动画。
4. `QueryState` loading 过于简单，没有解释系统正在做什么。
5. `BlueprintSkeleton` 没有动效语义，只是视觉占位。
6. 页面级接入不统一，`TaskCreatePage` 有局部接入，但 `AppLayout` 下其他页面没有统一背景装饰。

---

## 2. 总体架构设计

### 2.1 架构原则

```text
页面背景装饰：PageOrnamentFrame
卡片内点缀：OrnamentLayer / VisualGuideCard / BlueprintPanel
等待引导：WaitingGuide / BlueprintSkeleton
全局样式：index.css ornament contract + motion keyframes
```

原则：

- 背景装饰放在页面 frame，不放进正文流。
- 卡片装饰继续用 `OrnamentLayer`。
- 等待状态用新的 `WaitingGuide`，不要让每个页面自己写 loading。
- 所有装饰都是 SVG line art，不使用外部图片资源。
- 所有装饰默认 `aria-hidden`、`pointer-events: none`。

---

## 3. 文件级改动清单

### 3.1 新增文件

```text
apps/web/src/components/common/visual/ornamentGlyphs.tsx
apps/web/src/components/common/visual/PageOrnamentFrame.tsx
apps/web/src/components/common/visual/WaitingGuide.tsx
apps/web/src/components/common/visual/OrnamentSurface.tsx   # 可选
```

### 3.2 修改文件

```text
apps/web/src/components/common/visual/ornamentTypes.ts
apps/web/src/components/common/visual/OrnamentLayer.tsx
apps/web/src/components/common/visual/index.ts
apps/web/src/components/common/visual/BlueprintSkeleton.tsx
apps/web/src/components/common/QueryState.tsx
apps/web/src/components/common/StatusGuide.tsx
apps/web/src/components/layout/AppLayout.tsx
apps/web/src/pages/TaskCreatePage.tsx
apps/web/src/pages/PlanReviewPage.tsx
apps/web/src/pages/WorkflowPage.tsx
apps/web/src/pages/ReportPage.tsx
apps/web/src/index.css
```

### 3.3 不应修改

```text
apps/api/**
apps/web/src/api/**
apps/web/src/types/task.ts
apps/web/src/types/report.ts
```

本轮不需要后端改动。

---

## 4. 视觉组件设计

## 4.1 扩展 ornamentTypes

修改：

```text
apps/web/src/components/common/visual/ornamentTypes.ts
```

当前：

```ts
export type OrnamentVariant =
  | 'blueprint'
  | 'constellation'
  | 'manuscript'
  | 'handoff'
  | 'route'
  | 'none'
```

改为：

```ts
export type OrnamentVariant =
  | 'blueprint'
  | 'constellation'
  | 'manuscript'
  | 'handoff'
  | 'route'
  | 'hand-left'
  | 'hand-right'
  | 'halo'
  | 'wing'
  | 'angel'
  | 'spark-field'
  | 'research-flow'
  | 'none'

export type OrnamentPlacement =
  | 'top-right'
  | 'top-left'
  | 'bottom-right'
  | 'bottom-left'
  | 'center'

export type OrnamentDensity = 'low' | 'medium' | 'high'
export type OrnamentTone = 'blue' | 'slate' | 'amber' | 'green' | 'violet'

export type OrnamentMotion =
  | 'none'
  | 'float'
  | 'draw'
  | 'pulse'
  | 'drift'
```

说明：

- `hand-left` / `hand-right` 对应参考图中的手部线稿。
- `halo` 表示天使环、重点、灵感。
- `wing` 表示轻盈、辅助、探索。
- `angel` 只做抽象光环 + 羽翼，不画具象人物。
- `spark-field` 用于背景漂浮点阵。
- `research-flow` 用于研究链路、任务推进。

---

## 4.2 新增 ornamentGlyphs.tsx

新增：

```text
apps/web/src/components/common/visual/ornamentGlyphs.tsx
```

目的：把 `OrnamentLayer.tsx` 里的 SVG path 拆出去，避免组件过长。

代码参考：

```tsx
import type { OrnamentVariant } from './ornamentTypes'

function HandLeftGlyph() {
  return (
    <>
      <path
        d="M24 92 C44 70 62 68 82 78 C96 84 110 82 126 70"
        stroke="currentColor"
        strokeWidth="1.2"
        strokeLinecap="round"
      />
      <path
        d="M80 78 C76 62 78 48 86 34 M94 78 C94 58 100 42 112 28 M108 78 C116 60 126 48 140 38"
        stroke="currentColor"
        strokeWidth="0.9"
        strokeLinecap="round"
        opacity="0.65"
      />
      <path
        d="M126 70 C144 58 158 48 178 42"
        stroke="currentColor"
        strokeWidth="1"
        strokeLinecap="round"
        opacity="0.45"
      />
    </>
  )
}

function HaloGlyph() {
  return (
    <>
      <ellipse
        cx="120"
        cy="58"
        rx="52"
        ry="14"
        stroke="currentColor"
        strokeWidth="1.1"
      />
      <ellipse
        cx="120"
        cy="58"
        rx="38"
        ry="8"
        stroke="currentColor"
        strokeWidth="0.7"
        opacity="0.42"
      />
      <path
        d="M74 94 C102 78 138 78 166 94"
        stroke="currentColor"
        strokeWidth="0.9"
        opacity="0.35"
        strokeLinecap="round"
      />
    </>
  )
}

function WingGlyph() {
  return (
    <>
      <path
        d="M42 92 C76 42 122 44 150 86 C128 76 104 82 86 110"
        stroke="currentColor"
        strokeWidth="1.1"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M72 82 C92 62 112 58 134 72 M78 98 C104 82 122 82 142 92"
        stroke="currentColor"
        strokeWidth="0.8"
        opacity="0.5"
        strokeLinecap="round"
      />
    </>
  )
}

function SparkFieldGlyph() {
  return (
    <>
      <circle cx="42" cy="44" r="2.5" stroke="currentColor" strokeWidth="0.9" />
      <circle cx="98" cy="28" r="1.8" stroke="currentColor" strokeWidth="0.8" />
      <circle cx="166" cy="70" r="2.8" stroke="currentColor" strokeWidth="0.9" />
      <path d="M42 44 C70 26 118 42 166 70" stroke="currentColor" strokeWidth="0.7" opacity="0.45" />
      <path d="M186 38 l8 0 M190 34 l0 8" stroke="currentColor" strokeWidth="0.8" opacity="0.6" />
    </>
  )
}

export function OrnamentGlyph({ variant }: { variant: OrnamentVariant }) {
  switch (variant) {
    case 'hand-left':
      return <HandLeftGlyph />
    case 'hand-right':
      return <g transform="translate(240 0) scale(-1 1)"><HandLeftGlyph /></g>
    case 'halo':
      return <HaloGlyph />
    case 'wing':
      return <WingGlyph />
    case 'angel':
      return <><HaloGlyph /><WingGlyph /></>
    case 'spark-field':
      return <SparkFieldGlyph />
    default:
      return null
  }
}
```

注意：实际实现中应把当前 `BlueprintGlyph`、`ConstellationGlyph`、`ManuscriptGlyph`、`HandoffGlyph`、`RouteGlyph` 也迁移到此文件，保证 `OrnamentLayer` 只负责布局和动画。

---

## 4.3 改造 OrnamentLayer

修改：

```text
apps/web/src/components/common/visual/OrnamentLayer.tsx
```

新增 props：

```tsx
interface OrnamentLayerProps {
  variant?: OrnamentVariant
  placement?: OrnamentPlacement
  density?: OrnamentDensity
  tone?: OrnamentTone
  motion?: OrnamentMotion
  size?: 'sm' | 'md' | 'lg' | 'xl'
  className?: string
}
```

建议实现：

```tsx
const MOTION_CLASS: Record<OrnamentMotion, string> = {
  none: '',
  float: 'mo-ornament-float',
  draw: 'mo-ornament-draw',
  pulse: 'mo-ornament-pulse',
  drift: 'mo-ornament-drift',
}

const SIZE_CLASS = {
  sm: 'h-20 w-36',
  md: 'h-28 w-48 sm:h-36 sm:w-64',
  lg: 'h-44 w-72 sm:h-56 sm:w-[28rem]',
  xl: 'h-64 w-[34rem] sm:h-80 sm:w-[42rem]',
}
```

`svg` 应添加：

```tsx
<svg
  viewBox="0 0 240 140"
  className={cn(SIZE_CLASS[size], MOTION_CLASS[motion])}
  fill="none"
  strokeLinecap="round"
  strokeLinejoin="round"
  focusable="false"
>
  <OrnamentGlyph variant={variant} />
</svg>
```

要求：

- `aria-hidden="true"` 保持。
- `pointer-events: none` 由 `.mo-ornament-layer` 保证。
- 小屏时通过 CSS 降低透明度和尺寸。
- `motion='draw'` 只建议用于等待/执行状态，不用于报告正文阅读区。

---

## 4.4 新增 PageOrnamentFrame

新增：

```text
apps/web/src/components/common/visual/PageOrnamentFrame.tsx
```

用途：给整个页面背景/gutter 加图案。

代码参考：

```tsx
import type { ReactNode } from 'react'
import { OrnamentLayer } from './OrnamentLayer'
import type { OrnamentVariant } from './ornamentTypes'
import { cn } from '@/lib/utils'

interface PageOrnamentFrameProps {
  children: ReactNode
  preset?: 'task' | 'plan' | 'workflow' | 'comparison' | 'report' | 'default'
  className?: string
}

const PRESET: Record<string, Array<{ variant: OrnamentVariant; className: string; motion?: 'none' | 'float' | 'drift' | 'pulse' }>> = {
  task: [
    { variant: 'hand-left', className: 'left-[-7rem] top-16 hidden xl:flex', motion: 'float' },
    { variant: 'halo', className: 'right-[-5rem] top-24 hidden lg:flex', motion: 'pulse' },
    { variant: 'spark-field', className: 'right-8 bottom-10 hidden xl:flex', motion: 'drift' },
  ],
  plan: [
    { variant: 'research-flow', className: 'right-[-6rem] top-20 hidden xl:flex', motion: 'drift' },
    { variant: 'spark-field', className: 'left-[-5rem] bottom-20 hidden lg:flex', motion: 'float' },
  ],
  workflow: [
    { variant: 'constellation', className: 'right-[-7rem] top-16 hidden xl:flex', motion: 'drift' },
    { variant: 'research-flow', className: 'left-[-6rem] bottom-20 hidden xl:flex', motion: 'draw' },
  ],
  report: [
    { variant: 'manuscript', className: 'right-[-6rem] top-20 hidden xl:flex', motion: 'float' },
    { variant: 'wing', className: 'left-[-7rem] bottom-16 hidden xl:flex', motion: 'float' },
    { variant: 'halo', className: 'right-6 bottom-12 hidden lg:flex', motion: 'pulse' },
  ],
  comparison: [
    { variant: 'blueprint', className: 'right-[-6rem] top-20 hidden xl:flex', motion: 'drift' },
    { variant: 'hand-right', className: 'left-[-7rem] bottom-20 hidden xl:flex', motion: 'float' },
  ],
  default: [
    { variant: 'spark-field', className: 'right-[-5rem] top-24 hidden xl:flex', motion: 'float' },
  ],
}

export function PageOrnamentFrame({ children, preset = 'default', className }: PageOrnamentFrameProps) {
  const ornaments = PRESET[preset] ?? PRESET.default

  return (
    <div className={cn('relative isolate min-h-full', className)}>
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 z-0 overflow-hidden">
        {ornaments.map((item, index) => (
          <OrnamentLayer
            key={`${item.variant}-${index}`}
            variant={item.variant}
            placement="center"
            density="low"
            tone="blue"
            size="xl"
            motion={item.motion ?? 'none'}
            className={cn('absolute opacity-25', item.className)}
          />
        ))}
      </div>
      <div className="relative z-10 min-w-0">{children}</div>
    </div>
  )
}
```

说明：

- 页面背景图案只在 `lg/xl` 以上完整展示。
- 移动端默认隐藏背景大图，保留卡片内部小装饰。
- 所有图案都在 `z-0`，内容在 `z-10`。

---

## 4.5 新增 WaitingGuide

新增：

```text
apps/web/src/components/common/visual/WaitingGuide.tsx
```

用途：替换单调 skeleton，让等待过程更有“正在研究”的引导感。

接口：

```tsx
interface WaitingGuideProps {
  title?: string
  description?: string
  steps?: string[]
  variant?: 'planning' | 'executing' | 'reporting' | 'loading'
  className?: string
}
```

代码参考：

```tsx
import { Brain, FileSearch, Route, Sparkles } from 'lucide-react'
import { OrnamentLayer } from './OrnamentLayer'
import { BlueprintPanel } from './BlueprintPanel'
import { cn } from '@/lib/utils'

const DEFAULT_STEPS = {
  planning: ['理解研究目标', '拆解调研步骤', '准备候选范围'],
  executing: ['读取仓库资料', '分析代码结构', '整理证据链'],
  reporting: ['汇总研究发现', '组织报告结构', '检查待确认项'],
  loading: ['读取数据', '整理页面', '准备展示'],
}

export function WaitingGuide({
  title = '正在处理',
  description = '系统正在推进当前步骤，请稍候。',
  steps,
  variant = 'loading',
  className,
}: WaitingGuideProps) {
  const items = steps ?? DEFAULT_STEPS[variant]

  return (
    <BlueprintPanel
      label="working"
      className={cn('mx-auto my-12 max-w-2xl overflow-hidden', className)}
      contentClassName="relative px-6 py-8"
    >
      <OrnamentLayer
        variant={variant === 'reporting' ? 'halo' : variant === 'executing' ? 'research-flow' : 'spark-field'}
        placement="top-right"
        density="medium"
        tone={variant === 'executing' ? 'amber' : 'blue'}
        motion={variant === 'executing' ? 'draw' : 'float'}
        size="lg"
      />

      <div className="relative z-10 max-w-lg space-y-4">
        <div className="flex items-start gap-3">
          <div className="rounded-md border bg-background/80 p-2 text-blue-700 shadow-sm">
            {variant === 'planning' ? <Route className="h-5 w-5" aria-hidden /> :
             variant === 'executing' ? <Brain className="h-5 w-5" aria-hidden /> :
             variant === 'reporting' ? <FileSearch className="h-5 w-5" aria-hidden /> :
             <Sparkles className="h-5 w-5" aria-hidden />}
          </div>
          <div>
            <h2 className="text-base font-semibold text-foreground">{title}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{description}</p>
          </div>
        </div>

        <ol className="space-y-2 text-sm text-muted-foreground">
          {items.map((step, index) => (
            <li key={step} className="flex items-center gap-2">
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full border bg-background/80 font-mono text-[10px] text-blue-700">
                {index + 1}
              </span>
              <span>{step}</span>
            </li>
          ))}
        </ol>
      </div>
    </BlueprintPanel>
  )
}
```

---

## 5. CSS 动效规范

修改：

```text
apps/web/src/index.css
```

在 `@layer components` 中补充：

```css
.mo-ornament-float {
  animation: mo-ornament-float 7s ease-in-out infinite;
}

.mo-ornament-drift {
  animation: mo-ornament-drift 10s ease-in-out infinite;
}

.mo-ornament-pulse {
  animation: mo-ornament-pulse 4.8s ease-in-out infinite;
}

.mo-ornament-draw path,
.mo-ornament-draw circle,
.mo-ornament-draw ellipse {
  stroke-dasharray: 280;
  stroke-dashoffset: 280;
  animation: mo-ornament-draw 3.6s ease-in-out infinite;
}
```

新增 keyframes：

```css
@keyframes mo-ornament-float {
  0%, 100% { transform: translate3d(0, 0, 0) rotate(0deg); }
  50% { transform: translate3d(0, -8px, 0) rotate(-0.6deg); }
}

@keyframes mo-ornament-drift {
  0%, 100% { transform: translate3d(0, 0, 0); opacity: 0.22; }
  50% { transform: translate3d(10px, -6px, 0); opacity: 0.34; }
}

@keyframes mo-ornament-pulse {
  0%, 100% { opacity: 0.20; transform: scale(0.985); }
  50% { opacity: 0.38; transform: scale(1.015); }
}

@keyframes mo-ornament-draw {
  0% { stroke-dashoffset: 280; opacity: 0.16; }
  45% { stroke-dashoffset: 0; opacity: 0.42; }
  100% { stroke-dashoffset: -280; opacity: 0.18; }
}
```

在已有 `prefers-reduced-motion` 中增加：

```css
@media (prefers-reduced-motion: reduce) {
  .mo-ornament-float,
  .mo-ornament-drift,
  .mo-ornament-pulse,
  .mo-ornament-draw path,
  .mo-ornament-draw circle,
  .mo-ornament-draw ellipse {
    animation: none !important;
  }
}
```

遮挡安全增强：

```css
.mo-page-ornament-frame {
  position: relative;
  isolation: isolate;
}

.mo-page-ornament-bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  overflow: hidden;
}

.mo-page-ornament-content {
  position: relative;
  z-index: 10;
  min-width: 0;
}
```

---

## 6. 页面接入方案

## 6.1 AppLayout 接入页面背景

修改：

```text
apps/web/src/components/layout/AppLayout.tsx
```

当前 `AppLayout` 的 `main` 直接渲染 `<Outlet />`。

目标：根据当前路径选择页面 preset，并包裹 `PageOrnamentFrame`。

参考实现：

```tsx
import { useLocation } from 'react-router-dom'
import { PageOrnamentFrame } from '@/components/common/visual'

function getPagePreset(pathname: string) {
  if (pathname.includes('/plan')) return 'plan'
  if (pathname.includes('/workflow')) return 'workflow'
  if (pathname.includes('/comparison')) return 'comparison'
  if (pathname.includes('/report')) return 'report'
  return 'default'
}
```

在组件内：

```tsx
const location = useLocation()
const preset = getPagePreset(location.pathname)
```

替换：

```tsx
<main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 pb-24">
  <Outlet />
</main>
```

为：

```tsx
<main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 pb-24">
  <PageOrnamentFrame preset={preset}>
    <Outlet />
  </PageOrnamentFrame>
</main>
```

注意：`TaskCreatePage` 不在 `AppLayout` 下，需要单独接入。

---

## 6.2 TaskCreatePage 接入背景装饰

修改：

```text
apps/web/src/pages/TaskCreatePage.tsx
```

当前页面根节点：

```tsx
<div className="mo-page-shell max-w-6xl pt-8 lg:pt-12">
```

替换为：

```tsx
<PageOrnamentFrame preset="task" className="min-h-[calc(100svh-3rem)]">
  <div className="mo-page-shell max-w-6xl pt-8 lg:pt-12">
    ...
  </div>
</PageOrnamentFrame>
```

并保留已有：

```tsx
<StatusGuide ornament="handoff" ... />
<VisualGuideCard ornament="handoff" ... />
```

但建议把首页 `StatusGuide ornament` 改为更符合参考图的：

```tsx
<StatusGuide ornament="hand-left" ornamentLabel={false} ... />
```

右侧 `VisualGuideCard` 可使用：

```tsx
<VisualGuideCard ornament="halo" ... />
```

---

## 6.3 PlanReviewPage 接入

修改：

```text
apps/web/src/pages/PlanReviewPage.tsx
```

要求：

- `StatusGuide` 使用 `ornament="route"` 或 `ornament="research-flow"`。
- 候选仓库确认区不要放大图案。
- 空白侧栏可放 `VisualGuideCard`，提示“确认范围 → 批准执行”。
- 等待计划生成时使用 `WaitingGuide variant="planning"`。

示例：

```tsx
<StatusGuide
  title={guide.title}
  whatNow={guide.whatNow}
  ornament="research-flow"
  ornamentLabel={false}
  ...
/>
```

---

## 6.4 WorkflowPage 接入

修改：

```text
apps/web/src/pages/WorkflowPage.tsx
```

要求：

- 页面背景 preset 使用 `workflow`。
- 正在运行节点使用 `research-flow` 或 `constellation` 风格。
- 节点运行时只做轻微 `draw` 动画，不让整个节点卡片跳动。
- 如果已有 `mo-node-running`，保留，但避免多个动画叠加造成噪音。

建议：

- 对 running 节点加 `OrnamentLayer variant="research-flow" motion="draw" density="low"`。
- 对 waiting_user 状态加 `halo motion="pulse" tone="amber"`。
- 对 completed 状态不持续动画，只显示稳定图标。

---

## 6.5 ReportPage 接入

修改：

```text
apps/web/src/pages/ReportPage.tsx
```

要求：

- 页面背景 preset 使用 `report`。
- 报告正文卡片内部尽量不放装饰，避免干扰阅读。
- 报告页装饰主要放在页面 gutter、顶部留白、右侧辅助面板空白区域。
- `reader-full` 和 `reader-section` 不在 Markdown 容器内部加 ornament。
- 数据视图、证据视图可以使用 `manuscript` 或 `spark-field` 做轻装饰。

---

## 7. 等待体验接入

## 7.1 修改 QueryState

修改：

```text
apps/web/src/components/common/QueryState.tsx
```

当前：

```tsx
if (isLoading) {
  return <BlueprintSkeleton className="my-12" lines={5} />
}
```

改为：

```tsx
if (isLoading) {
  return (
    <WaitingGuide
      className="my-12"
      variant="loading"
      title="正在准备页面"
      description="MO 正在读取数据并整理展示内容。"
    />
  )
}
```

如果希望更精确，可给 `QueryState` 新增 props：

```tsx
loadingTitle?: string
loadingDescription?: string
loadingVariant?: 'planning' | 'executing' | 'reporting' | 'loading'
loadingSteps?: string[]
```

接口：

```tsx
interface QueryStateProps {
  ...
  loadingTitle?: string
  loadingDescription?: string
  loadingVariant?: WaitingGuideVariant
  loadingSteps?: string[]
}
```

这样各页面可传：

```tsx
<QueryState
  isLoading={isLoading}
  loadingVariant="reporting"
  loadingTitle="正在整理报告"
  loadingDescription="正在读取报告章节、证据索引和审阅状态。"
>
```

---

## 7.2 改造 BlueprintSkeleton

`BlueprintSkeleton` 不应被删除，仍用于小组件内部加载。但建议增加 ornament：

```tsx
<div className="mo-ornament-host mo-blueprint-panel space-y-3 p-5" ...>
  <OrnamentLayer
    variant="spark-field"
    placement="top-right"
    density="low"
    tone="slate"
    motion="float"
  />
  <div className="mo-ornament-content space-y-3">
    ...lines
  </div>
</div>
```

---

## 8. 代码规范

### 8.1 SVG 规范

- SVG 统一 `viewBox="0 0 240 140"`，除非有明确理由。
- 不在 SVG 中写文字。
- 不使用 `id`，避免多实例冲突。
- 默认 `fill="none"`。
- 使用 `stroke="currentColor"`。
- 使用 `strokeLinecap="round"`、`strokeLinejoin="round"`。
- 复杂图案 path 数量控制在 12 条以内。

### 8.2 CSS 规范

- 使用现有 `--mo-*` 变量。
- 新增变量统一放在 `:root`。
- 动效 class 命名使用 `mo-ornament-*`。
- 所有持续动画必须纳入 `prefers-reduced-motion`。
- 不使用硬编码大面积颜色。

### 8.3 React 规范

- 所有新组件使用函数组件。
- 组件 props 显式定义 interface。
- 不在页面内手写大型 SVG，统一放入 `ornamentGlyphs.tsx`。
- 页面只选择 preset 或 variant，不直接关心 path。
- 装饰组件必须默认 `aria-hidden`。

### 8.4 Tailwind 规范

- 页面布局继续使用 Tailwind class。
- 复杂背景和动画放在 `index.css`，不要把大量 arbitrary value 写在页面组件里。
- `z-index` 统一：背景装饰 `z-0`，正文 `z-10`。

---

## 9. 前后端边界规范

本轮为纯前端体验升级。

### 后端不变

- 不新增 API。
- 不修改任务状态。
- 不修改报告模型。
- 不修改 evidence / report / plan 类型。

### 前端可使用现有状态

- `task.status` 用于判断等待/执行/报告状态。
- `QueryState.isLoading` 用于通用 loading。
- `NodeStatus` 用于工作流节点视觉反馈。

### 禁止

- 禁止为了动画新增后端轮询字段。
- 禁止用假进度条表达真实进度百分比。
- 禁止让装饰图案表达唯一的业务状态。

---

## 10. 测试规范

### 10.1 自动测试

运行：

```bash
cd apps/web
npm run lint
npm run build
npm run test
```

当前 `package.json` 中已有：

```json
{
  "build": "tsc -b && vite build",
  "lint": "eslint .",
  "test": "node --test tests/*.test.mjs"
}
```

### 10.2 建议新增 contract test

新增：

```text
apps/web/tests/ornament-contract.test.mjs
```

检查内容：

1. `ornamentTypes.ts` 包含 `hand-left`、`hand-right`、`halo`、`wing`、`angel`。
2. `visual/index.ts` 导出 `OrnamentLayer`、`PageOrnamentFrame`、`WaitingGuide`。
3. `index.css` 包含 `.mo-ornament-layer`、`.mo-ornament-content`、`prefers-reduced-motion`。
4. `OrnamentLayer.tsx` 中存在 `aria-hidden="true"`。

测试参考：

```js
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

function read(path) {
  return readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')
}

test('ornament variants include reference glyphs', () => {
  const text = read('src/components/common/visual/ornamentTypes.ts')
  for (const key of ['hand-left', 'hand-right', 'halo', 'wing', 'angel']) {
    assert.match(text, new RegExp(`'${key}'`))
  }
})

test('ornament css contract is present', () => {
  const css = read('src/index.css')
  assert.match(css, /\.mo-ornament-layer/)
  assert.match(css, /\.mo-ornament-content/)
  assert.match(css, /prefers-reduced-motion/)
})
```

### 10.3 人工验收视口

必须人工检查：

```text
375 x 812   手机
768 x 1024  平板
1280 x 800  笔记本
1440 x 900  桌面
```

页面：

```text
/
/history
/tasks/:taskId/plan
/tasks/:taskId/workflow
/tasks/:taskId/comparison
/tasks/:taskId/report
/tasks/:taskId/report/full
/tasks/:taskId/report/data
/tasks/:taskId/report/evidence
```

检查：

- 图案不遮挡文字。
- 图案不遮挡按钮。
- 表单输入时没有图案盖住输入框。
- Markdown 报告正文无背景图干扰。
- loading 状态有引导，不假装真实进度。
- 低性能设备没有明显卡顿。

---

## 11. 开发步骤

### Phase 1：整理基础图案系统

1. 修改 `ornamentTypes.ts`，新增 variant、motion、placement。
2. 新增 `ornamentGlyphs.tsx`。
3. 将当前 `OrnamentLayer.tsx` 内部 glyph 迁移到 `ornamentGlyphs.tsx`。
4. 给 `OrnamentLayer` 增加 `motion`、`size`。
5. 更新 `visual/index.ts` 导出。
6. 运行 `npm run build`。

验收：

- 原有 `StatusGuide ornament="handoff"` 正常显示。
- 新增 `hand-left`、`halo`、`wing` 可显示。
- 没有 TypeScript 错误。

---

### Phase 2：新增全局页面背景装饰

1. 新增 `PageOrnamentFrame.tsx`。
2. 修改 `AppLayout.tsx`，根据路径选择 preset。
3. 修改 `TaskCreatePage.tsx`，单独包裹 `PageOrnamentFrame preset="task"`。
4. 在 `index.css` 补充 `.mo-page-ornament-*` 样式。
5. 检查移动端隐藏策略。

验收：

- 计划、工作流、报告页面背景有低透明图案。
- 页面主体内容仍在 `max-w-7xl` 内正常布局。
- 背景图案不影响点击和滚动。

---

### Phase 3：等待体验升级

1. 新增 `WaitingGuide.tsx`。
2. 修改 `QueryState.tsx`，支持 loading props。
3. 修改 `BlueprintSkeleton.tsx`，加入轻量装饰但保留原用途。
4. 在报告页、计划页、工作流页传入更具体的 loading 文案。

示例：

```tsx
<QueryState
  isLoading={isLoading}
  loadingVariant="reporting"
  loadingTitle="正在整理报告"
  loadingDescription="MO 正在读取报告章节、待确认项和证据索引。"
>
```

验收：

- 通用 loading 不再只是骨架线。
- 用户能看到当前等待阶段。
- 无真实进度时不显示百分比。

---

### Phase 4：页面局部接入与微调

1. `TaskCreatePage`：首页背景手部线稿 + 光环；右侧卡片使用 `halo`。
2. `PlanReviewPage`：使用 `research-flow`，引导确认计划。
3. `WorkflowPage`：running 节点轻微 draw 动效。
4. `ReportPage`：只在页面背景和辅助面板空白加装饰，不进入报告正文。
5. `ComparisonPage`：可用 `blueprint` 或 `hand-right`，表达对比判断。

验收：

- 每个核心页面都有对应场景图案。
- 报告阅读区保持干净。
- 卡片空白区点缀不影响信息密度。

---

### Phase 5：遮挡与可访问性回归

1. 检查所有 `absolute` 装饰是否 `pointer-events-none`。
2. 检查所有装饰是否 `aria-hidden`。
3. 检查移动端透明度/隐藏规则。
4. 检查 `prefers-reduced-motion`。
5. 跑完整命令：

```bash
cd apps/web
npm run lint
npm run build
npm run test
```

---

## 12. 验收清单

### 功能验收

- [ ] 新增手部线稿图案。
- [ ] 新增天使环图案。
- [ ] 新增羽翼/angel 抽象图案。
- [ ] 页面背景有低透明装饰。
- [ ] 卡片空白区域有低干扰点缀。
- [ ] loading 状态使用 `WaitingGuide`。
- [ ] 工作流执行中有轻量动态反馈。

### 遮挡验收

- [ ] 375px 下无文字遮挡。
- [ ] 768px 下无按钮遮挡。
- [ ] 1280px 下背景图案位于页面空白区。
- [ ] 报告 Markdown 正文无图案覆盖。
- [ ] 表单 textarea/input 无图案覆盖。

### 可访问性验收

- [ ] 装饰元素不进入 Tab 顺序。
- [ ] 装饰元素均 `aria-hidden`。
- [ ] 减少动态效果时动画停止。
- [ ] 颜色对比不影响正文阅读。

### 工程验收

- [ ] `npm run lint` 通过。
- [ ] `npm run build` 通过。
- [ ] `npm run test` 通过。
- [ ] 没有新增后端依赖。
- [ ] 没有引入大图片资源。

---

## 13. 风险与规避

### 风险一：装饰再次遮挡正文

规避：

- 页面背景图案放 gutter。
- 卡片内图案使用 `.mo-ornament-content`。
- 小屏隐藏复杂图案。

### 风险二：动画过多导致页面廉价或干扰

规避：

- 背景只使用慢速 float/drift。
- draw 动效只用于等待/执行。
- 报告正文区禁用动效装饰。

### 风险三：SVG 代码过长难维护

规避：

- glyph 拆到 `ornamentGlyphs.tsx`。
- `OrnamentLayer` 只处理布局、尺寸、颜色、动效。
- 页面只能选择 variant，不写 path。

### 风险四：视觉元素变成“噪音”

规避：

- 页面最多 2-3 个背景元素。
- 卡片内部默认最多 1 个装饰元素。
- 信息密度高的区域不加装饰。

---

## 14. 最终交付物

```text
apps/web/src/components/common/visual/ornamentTypes.ts
apps/web/src/components/common/visual/ornamentGlyphs.tsx
apps/web/src/components/common/visual/OrnamentLayer.tsx
apps/web/src/components/common/visual/PageOrnamentFrame.tsx
apps/web/src/components/common/visual/WaitingGuide.tsx
apps/web/src/components/common/visual/index.ts
apps/web/src/components/common/visual/BlueprintSkeleton.tsx
apps/web/src/components/common/QueryState.tsx
apps/web/src/components/layout/AppLayout.tsx
apps/web/src/pages/TaskCreatePage.tsx
apps/web/src/pages/PlanReviewPage.tsx
apps/web/src/pages/WorkflowPage.tsx
apps/web/src/pages/ReportPage.tsx
apps/web/src/pages/ComparisonPage.tsx
apps/web/src/index.css
apps/web/tests/ornament-contract.test.mjs
```

---

## 15. 给实现模型的关键提醒

1. 不要重写整个前端。
2. 不要引入后端变更。
3. 不要引入外部图片作为主方案。
4. 不要把图案放进 Markdown 报告正文。
5. 不要让动画表达真实进度。
6. 不要让装饰图案可点击或被读屏朗读。
7. 优先复用已有 `OrnamentLayer`、`VisualGuideCard`、`BlueprintPanel`。
8. 所有新增设计必须服务于“研究感、引导感、等待反馈”，而不是装饰堆叠。

