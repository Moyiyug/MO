# 开题 Hub 打磨 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 开题首页淡色四色轮换背景 + MoMark + 对话框下浮卡；全部历史进 `/proposals/history` 并用右下→左上掀布过渡；知识地图小地图默认收起、可展开成带标题面板。

**Architecture:** 在现有 Gemini hub（`ProposalListView` + `.mo-pr-gemini*`）上改视觉与入口；抽出共享 `proposalDisplay` 与 `ProposalCard`；新增 `ProposalHistoryView` + 路由；掀布用 CSS `clip-path` 覆盖层；`KnowledgeMap` 用本地 state 控制 MiniMap 显隐。

**Tech Stack:** React 18、React Router、Vitest + Testing Library、CSS（`@keyframes` / `clip-path`）、现有 `MoMark`、`@xyflow/react` MiniMap。

**Spec:** `docs/superpowers/specs/2026-10-24-proposal-hub-polish-design.md`

## Global Constraints

- 背景：谷歌蓝 `#4285F4` / 红 `#EA4335` / 黄 `#FBBC05` / 绿 `#34A853`，很淡中心轮换约 12–16s；`prefers-reduced-motion: reduce` → 静态淡蓝
- 品牌：问候区必须用 `MoMark`，禁止 Lucide `Compass`
- 最近浮卡最多 4 张；无数据不硬塞空卡
- 删除右上角「历史」弹层；「展开全部」→ `/proposals/history`
- 进历史动画：**布从右下往左上掀开**（非翻页、非 book curl）；减动效 300ms 淡入
- 历史页：卡片网格，明显异于笔记表/文档库
- 小地图：默认不展示；按钮「小地图」；展开面板约 200×140 + 标题；节点数 ≤3 不显示按钮
- 不改开题五阶段 API / 业务逻辑；不改笔记列表大结构
- 分支：`feature/proposal`；提交信息用中文或约定 `feat(proposal): …`

---

## File map

| File | Responsibility |
|------|----------------|
| Create: `apps/web/src/features/proposal/proposalDisplay.ts` | `STAGE_ZH`、`RECENT_N`、`displayTitle()` |
| Create: `apps/web/src/features/proposal/ProposalCard.tsx` | 开题卡片（hub 浮卡 + history 网格共用变体） |
| Create: `apps/web/src/features/proposal/ProposalHistoryView.tsx` | `/proposals/history` 页 |
| Create: `apps/web/src/app/routes/ProposalHistoryRoute.tsx` | lazy route 壳 |
| Create: `apps/web/src/features/proposal/ProposalListView.test.tsx` | hub 单测 |
| Create: `apps/web/src/features/proposal/ProposalHistoryView.test.tsx` | history 单测 |
| Create: `apps/web/src/features/proposal/KnowledgeMap.minimap.test.tsx` | 小地图显隐单测 |
| Modify: `apps/web/src/features/proposal/ProposalListView.tsx` | MoMark、浮卡、去弹层、链到 history |
| Modify: `apps/web/src/features/proposal/KnowledgeMap.tsx` | MiniMap 收起/展开 |
| Modify: `apps/web/src/styles/proposal.css` | 渐变、浮卡、history、掀布、minimap panel |
| Modify: `apps/web/src/app/routePaths.ts` | `proposalsHistory` |
| Modify: `apps/web/src/app/router.tsx` | `proposals/history` 子路由 |

---

### Task 1: Shared display helpers + ProposalCard

**Files:**
- Create: `apps/web/src/features/proposal/proposalDisplay.ts`
- Create: `apps/web/src/features/proposal/ProposalCard.tsx`
- Create: `apps/web/src/features/proposal/proposalDisplay.test.ts`
- Modify: (none yet — ListView 在 Task 2 改用)

**Interfaces:**
- Produces: `STAGE_ZH`, `RECENT_N = 4`, `displayTitle(p: ProposalSummary): string`, `ProposalCard` props below

- [ ] **Step 1: Write failing unit test for `displayTitle`**

```ts
// apps/web/src/features/proposal/proposalDisplay.test.ts
import { describe, expect, it } from 'vitest'
import { displayTitle, RECENT_N, STAGE_ZH } from './proposalDisplay'
import type { ProposalSummary } from '@/types/proposal'

const base = (over: Partial<ProposalSummary> = {}): ProposalSummary => ({
  id: '1', conversation_id: 'c', title: '', seed: '', stage: 'intake',
  depth: 'fast', status: 'active', updated_at: '2026-10-24T00:00:00Z', ...over,
})

describe('proposalDisplay', () => {
  it('RECENT_N is 4', () => expect(RECENT_N).toBe(4))
  it('maps intake stage', () => expect(STAGE_ZH.intake).toBe('起点'))
  it('prefers non-开题 title', () => {
    expect(displayTitle(base({ title: '检索增强', seed: 'seed' }))).toBe('检索增强')
  })
  it('falls back to truncated seed when title is 开题前缀', () => {
    const seed = '小模型靠检索能否追上大模型的问答效果以及更多说明文字'
    expect(displayTitle(base({ title: '开题：x', seed })).startsWith('小模型')).toBe(true)
    expect(displayTitle(base({ title: '开题：x', seed })).endsWith('…')).toBe(true)
  })
})
```

- [ ] **Step 2: Run test — expect FAIL (module missing)**

Run: `cd apps/web && npm run test:unit -- src/features/proposal/proposalDisplay.test.ts`
Expected: FAIL cannot find module `./proposalDisplay`

- [ ] **Step 3: Implement `proposalDisplay.ts`**

```ts
import type { ProposalStage, ProposalSummary } from '@/types/proposal'

export const STAGE_ZH = {
  intake: '起点', landscape: '全景', converge: '收敛', vet: '质询', contract: '契约',
} as const satisfies Record<ProposalStage, string>

export const RECENT_N = 4

export function displayTitle(p: ProposalSummary): string {
  const t = (p.title || '').trim()
  if (t && !t.startsWith('开题：') && !t.startsWith('开题:')) return t
  const seed = (p.seed || '').trim()
  if (seed) return seed.length > 42 ? `${seed.slice(0, 42)}…` : seed
  return t || '未命名开题'
}
```

- [ ] **Step 4: Implement `ProposalCard.tsx`**

```tsx
import { relativeTime } from '@/features/notebook/notebookText'
import type { ProposalStage, ProposalSummary } from '@/types/proposal'
import { STAGE_ZH, displayTitle } from './proposalDisplay'

type Variant = 'float' | 'grid'

export function ProposalCard({
  proposal: p, variant, onOpen,
}: {
  proposal: ProposalSummary
  variant: Variant
  onOpen: (p: ProposalSummary) => void
}) {
  const title = displayTitle(p)
  const summary = p.seed && p.seed !== title ? p.seed : (p.direction || '')
  return (
    <button
      type="button"
      className={variant === 'float' ? 'mo-pr-float-card' : 'mo-pr-grid-card'}
      onClick={() => onOpen(p)}
    >
      <strong>{title}</strong>
      {variant === 'grid' && summary ? <small className="mo-pr-card-summary">{summary}</small> : null}
      <span className="mo-pr-card-meta">
        <span className="mo-pr-tag">{STAGE_ZH[p.stage as ProposalStage]}</span>
        <time dateTime={String(p.updated_at)}>{relativeTime(p.updated_at)}</time>
      </span>
    </button>
  )
}
```

（若 `ProposalSummary` 字段名与类型文件不一致，以 `apps/web/src/types/proposal.ts` 为准对齐测试 fixture。）

- [ ] **Step 5: Re-run display tests — expect PASS**

Run: `cd apps/web && npm run test:unit -- src/features/proposal/proposalDisplay.test.ts`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/web/src/features/proposal/proposalDisplay.ts \
  apps/web/src/features/proposal/proposalDisplay.test.ts \
  apps/web/src/features/proposal/ProposalCard.tsx
git commit -m "feat(proposal): 共享开题标题与卡片组件"
```

---

### Task 2: Hub — MoMark、渐变、浮卡、去历史弹层

**Files:**
- Modify: `apps/web/src/features/proposal/ProposalListView.tsx`
- Modify: `apps/web/src/styles/proposal.css` (`.mo-pr-gemini*` block)
- Create: `apps/web/src/features/proposal/ProposalListView.test.tsx`
- Consumes: `displayTitle`, `RECENT_N`, `ProposalCard`, `STAGE_ZH` from Task 1

**Interfaces:**
- Produces: Hub 无 `historyOpen`；「展开全部」`navigate(routePaths.proposalsHistory())`（Task 3 加 path；本任务可先写字符串 `/proposals/history` 或先加 path 常量——**本任务 Step 0 先加 routePaths，router 在 Task 3**）

- [ ] **Step 0: Add route path helper (router wiring in Task 3)**

In `apps/web/src/app/routePaths.ts` add:

```ts
proposalsHistory: () => '/proposals/history',
```

next to `proposals: () => '/proposals',`.

- [ ] **Step 1: Write failing hub tests**

```tsx
// apps/web/src/features/proposal/ProposalListView.test.tsx
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { ProposalListView } from './ProposalListView'

vi.mock('@/api/proposals', () => ({
  useProposals: () => ({
    isLoading: false, isError: false,
    data: [
      { id: '1', conversation_id: 'c1', title: '图谱验证', seed: 's', stage: 'landscape',
        depth: 'fast', status: 'active', updated_at: '2026-10-24T12:00:00Z' },
    ],
  }),
  useCreateProposal: () => ({ isPending: false, mutateAsync: vi.fn() }),
}))

function renderHub() {
  const qc = new QueryClient()
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ProposalListView />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ProposalListView hub', () => {
  it('uses MoMark and has no 历史 popover button', () => {
    renderHub()
    expect(screen.getByRole('img', { name: 'MO' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /历史/ })).toBeNull()
  })
  it('shows float recent card and 展开全部 when needed', () => {
    renderHub()
    expect(screen.getByRole('button', { name: /图谱验证/ })).toBeTruthy()
  })
})
```

（单条数据时「展开全部」可不出现；另加一条 mock 使 `length > RECENT_N` 时断言「展开全部」链接/`to` 为 `/proposals/history`。）

- [ ] **Step 2: Run — expect FAIL (仍有历史按钮 / Compass)**

Run: `cd apps/web && npm run test:unit -- src/features/proposal/ProposalListView.test.tsx`
Expected: FAIL

- [ ] **Step 3: Rewrite `ProposalListView.tsx` hub**

要点：
- `import { MoMark } from '@/components/brand/MoLogo'`
- 删除 `Clock3`/`X`/`Search` 历史弹层 state、`historyOpen`、`historyPanel`、top bar
- Hero：`<span className="mo-pr-gemini-mark"><MoMark title="MO" /></span>`
- Recent：`ProposalCard variant="float"`；label 行放「最近」+ 当 `sorted.length > RECENT_N` 时：

```tsx
<button type="button" onClick={() => navigate(routePaths.proposalsHistory())}>
  展开全部（{sorted.length}）
</button>
```

- 根节点：`className="mo-pr-gemini"` 保持

- [ ] **Step 4: CSS — soft-rotate background + float cards**

在 `proposal.css` 的 `.mo-pr-gemini` 上增加伪元素或背景层：

```css
.mo-pr-gemini {
  position: relative;
  isolation: isolate;
  /* existing layout… */
  background-color: #fff;
}
.mo-pr-gemini::before {
  content: "";
  position: absolute; inset: 0; z-index: -1; pointer-events: none;
  background:
    radial-gradient(ellipse 80% 55% at 50% 42%, color-mix(in srgb, #4285F4 18%, transparent), transparent 70%);
  animation: mo-pr-google-glow 14s ease-in-out infinite;
}
@keyframes mo-pr-google-glow {
  0%, 100% { background: radial-gradient(ellipse 80% 55% at 50% 42%, color-mix(in srgb, #4285F4 18%, transparent), transparent 70%); }
  25% { background: radial-gradient(ellipse 80% 55% at 50% 42%, color-mix(in srgb, #EA4335 16%, transparent), transparent 70%); }
  50% { background: radial-gradient(ellipse 80% 55% at 50% 42%, color-mix(in srgb, #FBBC05 18%, transparent), transparent 70%); }
  75% { background: radial-gradient(ellipse 80% 55% at 50% 42%, color-mix(in srgb, #34A853 16%, transparent), transparent 70%); }
}
@media (prefers-reduced-motion: reduce) {
  .mo-pr-gemini::before { animation: none; background: radial-gradient(ellipse 80% 55% at 50% 42%, color-mix(in srgb, #4285F4 14%, transparent), transparent 70%); }
}
```

浮卡：

```css
.mo-pr-gemini-recent-list {
  list-style: none; margin: 0; padding: 0;
  display: grid; gap: 10px;
}
.mo-pr-float-card {
  display: grid; gap: 8px; width: 100%;
  padding: 14px 16px; text-align: left; cursor: pointer;
  border: 1px solid color-mix(in srgb, var(--ui-line) 70%, transparent);
  border-radius: 18px; background: color-mix(in srgb, var(--ui-surface) 92%, transparent);
  box-shadow: 0 8px 28px rgba(32, 33, 36, .08);
  backdrop-filter: blur(8px);
}
.mo-pr-float-card:hover { box-shadow: 0 10px 32px rgba(32, 33, 36, .12); border-color: var(--ui-line); }
.mo-pr-float-card strong { font-size: .9375rem; font-weight: 500; }
.mo-pr-card-meta { display: flex; align-items: center; gap: 10px; }
.mo-pr-card-meta time { font-size: .75rem; color: var(--ui-ink-3); }
```

删除或停用 `.mo-pr-gemini-top` / `.mo-pr-gemini-history*` 规则（可留注释标明废弃）。

- [ ] **Step 5: Run hub tests — PASS**

Run: `cd apps/web && npm run test:unit -- src/features/proposal/ProposalListView.test.tsx`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/web/src/app/routePaths.ts \
  apps/web/src/features/proposal/ProposalListView.tsx \
  apps/web/src/features/proposal/ProposalListView.test.tsx \
  apps/web/src/styles/proposal.css
git commit -m "feat(proposal): hub 渐变、MoMark、浮卡并去掉历史弹层"
```

---

### Task 3: History 路由 + 卡片页

**Files:**
- Create: `apps/web/src/features/proposal/ProposalHistoryView.tsx`
- Create: `apps/web/src/app/routes/ProposalHistoryRoute.tsx`
- Create: `apps/web/src/features/proposal/ProposalHistoryView.test.tsx`
- Modify: `apps/web/src/app/router.tsx`
- Modify: `apps/web/src/styles/proposal.css`

**Interfaces:**
- Consumes: `routePaths.proposalsHistory()`, `ProposalCard`, `displayTitle`, `useProposals`
- Produces: 可直达 `/proposals/history` 的页面

- [ ] **Step 1: Write failing history tests**

```tsx
// ProposalHistoryView.test.tsx — mock useProposals with 2 items; assert
// - heading 全部开题
// - link/button 返回 navigates conceptually (getByRole link name /返回/)
// - both titles visible as grid cards
// - search filters to one
```

- [ ] **Step 2: Run — FAIL missing module**

- [ ] **Step 3: Implement `ProposalHistoryView.tsx`**

```tsx
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Search } from 'lucide-react'
import { useProposals } from '@/api/proposals'
import { routePaths } from '@/app/routePaths'
import { LoaderBlock } from '@/components/ui/loading'
import { ProposalCard } from './ProposalCard'
import { STAGE_ZH, displayTitle } from './proposalDisplay'
import type { ProposalSummary } from '@/types/proposal'

export function ProposalHistoryView() {
  const list = useProposals()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const sorted = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data])
  const items = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return sorted
    return sorted.filter((p) =>
      `${displayTitle(p)} ${p.seed} ${p.direction ?? ''} ${STAGE_ZH[p.stage]}`.toLowerCase().includes(needle),
    )
  }, [sorted, q])
  const open = (p: ProposalSummary) => navigate(routePaths.agent.conversation(p.conversation_id))

  return (
    <div className="mo-pr-history">
      <header className="mo-pr-history-bar">
        <Link to={routePaths.proposals()} className="mo-pr-history-back">
          <ArrowLeft aria-hidden="true" /> 返回
        </Link>
        <h1>全部开题</h1>
        <label className="mo-pr-history-search">
          <Search aria-hidden="true" />
          <input aria-label="搜索开题" placeholder="搜索标题或想法" value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
      </header>
      <main className="mo-pr-history-grid" aria-label="开题列表">
        {list.isLoading ? <LoaderBlock /> : null}
        {!list.isLoading && items.length === 0 ? (
          <p className="mo-pr-gemini-muted">{q ? '没有匹配的开题。' : '还没有开题。'}</p>
        ) : null}
        <ul>
          {items.map((p) => (
            <li key={p.id}><ProposalCard proposal={p} variant="grid" onOpen={open} /></li>
          ))}
        </ul>
      </main>
    </div>
  )
}
```

- [ ] **Step 4: Route shell + router**

`ProposalHistoryRoute.tsx`:

```tsx
import { ProposalHistoryView } from '@/features/proposal/ProposalHistoryView'
export function ProposalHistoryRoute() {
  return <ProposalHistoryView />
}
```

In `router.tsx`，把单个 `path: 'proposals'` 改成带 children（或并列 sibling）：

```tsx
{
  path: 'proposals',
  children: [
    { index: true, lazy: lazyProposalListRoute },
    { path: 'history', lazy: lazyProposalHistoryRoute },
  ],
},
```

并增加：

```tsx
const lazyProposalHistoryRoute = async () => ({
  Component: (await import('./routes/ProposalHistoryRoute')).ProposalHistoryRoute,
})
```

注意：若 `proposals` 需要 layout 壳，可用 fragment outlet：

```tsx
{ path: 'proposals', Component: () => <Outlet />, children: [ ... ] }
```

或保持两个平级 path：`proposals` 与 `proposals/history`（React Router 6 支持完整 path 字符串）。**推荐平级：**

```tsx
{ path: 'proposals', lazy: lazyProposalListRoute },
{ path: 'proposals/history', lazy: lazyProposalHistoryRoute },
```

- [ ] **Step 5: CSS for history grid（与笔记区分）**

```css
.mo-pr-history {
  min-height: calc(100svh - 48px); padding: 20px 24px 64px;
  background: radial-gradient(ellipse 70% 50% at 50% 0%, color-mix(in srgb, #4285F4 10%, transparent), #fff 60%);
}
.mo-pr-history-bar {
  display: grid; grid-template-columns: auto 1fr minmax(180px, 280px);
  gap: 16px; align-items: center; margin-bottom: 24px;
}
.mo-pr-history-bar h1 { margin: 0; font-size: 1.25rem; font-weight: 500; }
.mo-pr-history-back {
  display: inline-flex; align-items: center; gap: 6px; color: var(--ui-ink-2); text-decoration: none;
}
.mo-pr-history-search { display: flex; align-items: center; gap: 8px; height: 40px; padding: 0 14px; border-radius: 999px; background: var(--ui-surface-2, #f1f3f4); }
.mo-pr-history-search input { flex: 1; border: 0; background: transparent; outline: none; }
.mo-pr-history-grid ul {
  list-style: none; margin: 0; padding: 0;
  display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 14px;
}
.mo-pr-grid-card {
  display: grid; gap: 8px; width: 100%; min-height: 120px; padding: 16px;
  border: 1px solid var(--ui-line); border-radius: 20px; background: var(--ui-surface);
  box-shadow: var(--ui-sh-1); text-align: left; cursor: pointer;
}
.mo-pr-grid-card:hover { border-color: color-mix(in srgb, var(--ui-brand) 35%, var(--ui-line)); }
.mo-pr-card-summary {
  font-size: .8125rem; color: var(--ui-ink-3);
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
}
```

- [ ] **Step 6: Tests PASS + commit**

```bash
cd apps/web && npm run test:unit -- src/features/proposal/ProposalHistoryView.test.tsx src/features/proposal/ProposalListView.test.tsx
git add apps/web/src/features/proposal/ProposalHistoryView.tsx \
  apps/web/src/features/proposal/ProposalHistoryView.test.tsx \
  apps/web/src/app/routes/ProposalHistoryRoute.tsx \
  apps/web/src/app/router.tsx \
  apps/web/src/styles/proposal.css
git commit -m "feat(proposal): /proposals/history 卡片历史页"
```

---

### Task 4: 右下→左上掀布过渡

**Files:**
- Create: `apps/web/src/features/proposal/ProposalClothReveal.tsx`
- Modify: `ProposalHistoryView.tsx`（挂载掀布）
- Modify: `proposal.css`
- Optional test: 断言根节点带 `mo-pr-cloth` / `data-reveal="cloth"`；减动效类存在于 CSS（可用静态文件断言或跳过动画帧测）

**Interfaces:**
- Produces: 进入 history 时播放一次掀布；返回 hub 默认反向（同一组件 `direction="enter"|"exit"`，返回时可不播或短淡出——**本任务实现 enter 掀开 + 返回短淡出**，与 spec 默认一致的简化版）

- [ ] **Step 1: Implement cloth overlay component**

```tsx
import { useEffect, useState } from 'react'

/** 右下→左上掀布一次；prefers-reduced-motion 时仅淡入内容。 */
export function ProposalClothReveal({ children }: { children: React.ReactNode }) {
  const [phase, setPhase] = useState<'cover' | 'open' | 'done'>('cover')
  useEffect(() => {
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (reduce) { setPhase('done'); return }
    const id = requestAnimationFrame(() => setPhase('open'))
    const t = window.setTimeout(() => setPhase('done'), 600)
    return () => { cancelAnimationFrame(id); clearTimeout(t) }
  }, [])
  return (
    <div className="mo-pr-cloth-root" data-phase={phase}>
      {children}
      {phase !== 'done' ? <div className="mo-pr-cloth" aria-hidden="true" /> : null}
    </div>
  )
}
```

Wrap `ProposalHistoryView` return with `<ProposalClothReveal>…</ProposalClothReveal>`.

- [ ] **Step 2: CSS clip-path peel（锚点右下 → 左上）**

```css
.mo-pr-cloth-root { position: relative; min-height: inherit; }
.mo-pr-cloth {
  position: fixed; inset: 0; z-index: 50; pointer-events: none;
  background: linear-gradient(145deg, #e8f0fe, #fff 40%, #fce8f3);
  clip-path: polygon(0 0, 100% 0, 100% 100%, 0 100%);
  transition: clip-path 560ms cubic-bezier(.22, 1, .36, 1);
}
.mo-pr-cloth-root[data-phase="open"] .mo-pr-cloth,
.mo-pr-cloth-root[data-phase="done"] .mo-pr-cloth {
  /* 从右下掀向左上：最终只留右下角一点或全透明不可见 */
  clip-path: polygon(100% 100%, 100% 100%, 100% 100%, 100% 100%);
}
@media (prefers-reduced-motion: reduce) {
  .mo-pr-cloth { display: none; }
  .mo-pr-cloth-root { animation: mo-pr-fade-in 300ms ease; }
}
@keyframes mo-pr-fade-in { from { opacity: 0 } to { opacity: 1 } }
```

调参：若视觉不像「掀布」，可改用两段 polygon（保留对角线折痕）：

```css
/* cover */ clip-path: polygon(0 0, 100% 0, 100% 100%, 0 100%);
/* mid  */ clip-path: polygon(0 0, 100% 0, 100% 0, 0 100%); /* 示例：按真机微调 */
```

真机以截图/录屏验收为准，允许在本任务内微调 polygon 关键帧，**不得改成左右翻页或 book curl**。

- [ ] **Step 3: Manual check notes in commit body**

浏览器：从 hub 点「展开全部」→ 应见右下往左上掀开。系统「减少动态效果」开启时应无帷幕、仅淡入。

- [ ] **Step 4: Commit**

```bash
git add apps/web/src/features/proposal/ProposalClothReveal.tsx \
  apps/web/src/features/proposal/ProposalHistoryView.tsx \
  apps/web/src/styles/proposal.css
git commit -m "feat(proposal): 历史页右下到左上掀布过渡"
```

---

### Task 5: KnowledgeMap 小地图默认收起

**Files:**
- Modify: `apps/web/src/features/proposal/KnowledgeMap.tsx`
- Modify: `apps/web/src/styles/proposal.css`
- Create: `apps/web/src/features/proposal/KnowledgeMap.minimap.test.tsx`

**Interfaces:**
- Consumes: existing MiniMap props / nodeColor
- Produces: `minimapOpen` state；节点 `nodes.length <= 3` 时不渲染 toggle

- [ ] **Step 1: Write failing test**

Mock `@xyflow/react` 类似 `ProposalPanel.test.tsx`，但 `MiniMap` 渲染为 `<div data-testid="km-minimap" />`。

```tsx
it('hides minimap by default and shows labeled toggle when nodes > 3', async () => {
  // render KnowledgeMap with 4 nodes
  expect(screen.queryByTestId('km-minimap')).toBeNull()
  expect(screen.getByRole('button', { name: '小地图' })).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: '小地图' }))
  expect(screen.getByTestId('km-minimap')).toBeTruthy()
  expect(screen.getByText('小地图')).toBeTruthy() // panel title
})
it('hides toggle when nodes <= 3', () => {
  // 2 nodes
  expect(screen.queryByRole('button', { name: '小地图' })).toBeNull()
})
```

- [ ] **Step 2: Run — FAIL（仍常驻 MiniMap）**

- [ ] **Step 3: Implement toggle in `KnowledgeMapInner`**

```tsx
const [minimapOpen, setMinimapOpen] = useState(false)
const showMinimapToggle = nodes.length > 3
// inside ReactFlow children:
{showMinimapToggle && minimapOpen ? (
  <MiniMap /* existing props */ className="mo-km-minimap" style={{ width: 200, height: 140 }} />
) : null}
// outside ReactFlow, bottom-right chrome:
{showMinimapToggle ? (
  <div className="mo-km-minimap-chrome">
    {minimapOpen ? (
      <div className="mo-km-minimap-panel" role="group" aria-label="小地图">
        <header>
          <strong>小地图</strong>
          <button type="button" aria-label="关闭小地图" onClick={() => setMinimapOpen(false)}>×</button>
        </header>
        {/* MiniMap must stay inside ReactFlow — keep MiniMap as RF child; panel is CSS positioned frame around it */}
      </div>
    ) : (
      <button type="button" className="mo-km-minimap-btn" aria-expanded={false} onClick={() => setMinimapOpen(true)}>
        小地图
      </button>
    )}
  </div>
) : null}
```

**实现注意：** `@xyflow/react` 的 `MiniMap` 必须是 `ReactFlow` 子节点。推荐结构：

1. RF 内：条件渲染 `<MiniMap className="mo-km-minimap" … />`
2. RF 外：绝对定位 chrome——收起时只显示按钮；展开时显示标题栏条叠在 MiniMap 上方（CSS `bottom/right` 对齐 200×140 区域）

```css
.mo-km-minimap-btn {
  position: absolute; right: 12px; bottom: 12px; z-index: 5;
  height: 36px; padding: 0 12px; border-radius: 999px;
  border: 1px solid var(--ui-line); background: var(--ui-surface); box-shadow: var(--ui-sh-1);
  font-size: .8125rem; font-weight: 600; cursor: pointer;
}
.mo-km-minimap-panel-head {
  position: absolute; right: 12px; bottom: calc(12px + 140px); z-index: 6;
  width: 200px; display: flex; justify-content: space-between; align-items: center;
  padding: 6px 10px; border: 1px solid var(--ui-line); border-bottom: 0;
  border-radius: 12px 12px 0 0; background: var(--ui-surface); font-size: .75rem;
}
.mo-km-minimap {
  width: 200px !important; height: 140px !important;
  border-radius: 0 0 12px 12px !important;
}
```

- [ ] **Step 4: Tests PASS + commit**

```bash
cd apps/web && npm run test:unit -- src/features/proposal/KnowledgeMap.minimap.test.tsx
git add apps/web/src/features/proposal/KnowledgeMap.tsx \
  apps/web/src/features/proposal/KnowledgeMap.minimap.test.tsx \
  apps/web/src/styles/proposal.css
git commit -m "feat(proposal): 知识地图小地图默认收起可展开"
```

---

### Task 6: 真机验收截图 + 推送

**Files:** shots under `/workspace/p5/proposal/shots/`（不强制入库）

- [ ] **Step 1: Run full related unit suite**

```bash
cd apps/web && npm run test:unit -- src/features/proposal/
```

Expected: all PASS（含既有 `ProposalPanel.test.tsx` / `knowledgeLayout.test.ts`）

- [ ] **Step 2: Manual UI shots**

1. Hub：渐变 + MoMark + 浮卡，无右上「历史」
2. 点「展开全部」：掀布进 history
3. History：卡片网格 + 搜索
4. KM：默认无缩略；点「小地图」出现带标题面板

- [ ] **Step 3: Push `feature/proposal`（或用户指定合入 master 的流程）**

```bash
git status -sb
git push origin HEAD
```

若用户惯例是验证后直接 master：按其既有 GIT_ASKPASS / GitHub MCP 流程，**先确认当前应推的分支**再推。

- [ ] **Step 4: Report to user with shot paths**

---

## Spec coverage checklist

| Spec item | Task |
|-----------|------|
| soft-rotate 四色背景 + reduced motion | T2 |
| MoMark | T2 |
| 浮卡 ≤4、无空卡 | T1–T2 |
| 去历史弹层、「展开全部」 | T2 |
| `/proposals/history` | T3 |
| 右下→左上掀布 | T4 |
| 历史卡片网格 ≠ 笔记 | T3 |
| MiniMap 默认收起 / 标题面板 / ≤3 隐藏 | T5 |
| 截图验收 | T6 |

## Self-review notes

- 无 TBD 占位；掀布 polygon 允许 Task 4 内真机微调
- `ProposalSummary` 字段以 `types/proposal.ts` 为准（Task 1 fixture 需对齐）
- MiniMap 必须留在 `ReactFlow` 子树（Task 5 已写明）
