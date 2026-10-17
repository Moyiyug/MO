# P6-09 报告阅读（1/3）：三栏布局、浅色可收起目录、正文限宽

> 对应建议 3。前置：P6-08。规模：M（1 个提交）。**阶段 B 前半，不动引用机制（P6-11）。**

## 1. 目标
1. 报告总览页变成三栏：左目录（浅色、可收起、当前章节高亮）｜中正文（限宽 40rem）｜右"依据"栏（本任务只放占位，P6-11 填内容）。
2. 窄屏（<1360px）退化为两栏，右栏不显示（P6-11 用抽屉代替）；<1024px 仍保持现有的单栏 + 折叠目录。
3. 目录当前项随滚动高亮（`IntersectionObserver`）。

## 2. 背景（已核对）
- `features/report/ReportOverviewView.tsx`：`<div className="mo-page-shell mo-report-workspace ..."><div className="mo-report-reader-layout"><aside className="mo-report-reader-nav"><ReportSectionNav article .../></aside><div className="min-w-0">…正文…</div></div></div>`。
- `src/index.css`：`.mo-report-reader-layout { display: grid; grid-template-columns: minmax(0, 15rem) minmax(0, 46rem); justify-content: center; gap: clamp(1.5rem, 4vw, 4rem) }`；`@media (min-width:1024px) .mo-report-reader-nav { position: sticky; top: 6rem }`；`@media (max-width:1023px) .mo-report-reader-layout { display:block }`。`.mo-report-article { max-width: 46rem }`。
- `features/report/components/ReportSectionNav.tsx`：`article` 模式下每项 `<a href="#report-section-xxx">`，`current` 在 article 模式恒为 false（所以没有高亮）。专题条目 id：`papers`、`mechanism`（`#report-section-papers`、`#report-section-mechanism`）。
- 页面宽度：`TaskLayout` 里 `.mo-task-frame` 已占 `13rem` 阶段栏，`.mo-page-shell` 是 `max-w-7xl`（80rem）。三栏总宽 ≈ 12 + 40 + 18 + 间距 3 = 73rem，所以只在视口 ≥ 1360px 时放三栏。（这个宽度是估算，以手动检查为准；必要时微调 `1360px`。）
- 测试：`ReportOverviewView.test.tsx`、`ReportArticle.test.tsx`、`TaskLayout.test.tsx` 现有；没有测试断言 `.mo-report-reader-layout` 的列宽。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/report/components/ReportSectionNav.tsx` | 增加 `activeKey` / `collapsed` 属性 |
| `apps/web/src/features/report/useActiveSection.ts` | 新建：滚动高亮 hook |
| `apps/web/src/features/report/useActiveSection.test.ts` | 新建 |
| `apps/web/src/features/report/ReportOverviewView.tsx` | 三栏结构、收起按钮、右栏占位 |
| `apps/web/src/features/report/ReportOverviewView.test.tsx` | 加用例 |
| `apps/web/src/index.css` | 三栏样式 |

## 4. 步骤
1. `useActiveSection.ts`：
```ts
export function useActiveSection(ids: string[]): string | null
```
   实现：`useState<string|null>(ids[0] ?? null)`；`useEffect` 里如果 `typeof IntersectionObserver === 'undefined'` 直接返回（jsdom 没有）；否则对每个 `document.getElementById(id)` 建 `IntersectionObserver({ rootMargin: '-96px 0px -60% 0px', threshold: 0 })`，进入视口的元素 id 设为 active；卸载时 `disconnect()`。`ids` 用 `ids.join('|')` 做依赖，避免每次渲染重建。
2. `ReportSectionNav.tsx`：新增可选 props `activeKey?: string`、`collapsed?: boolean`。`article` 模式下 `current = item.key === activeKey` 或（hash 项）``${item.key}`===activeKey`；渲染 `<a aria-current={current ? 'location' : undefined}>`（注意：现有 CSS 选择器用的是 `[aria-current='page']`，**同步把 CSS 里 `.mo-report-reader-nav .mo-report-section-index a[aria-current='page']` 改成 `a[aria-current='location'], a[aria-current='page']`**）。`collapsed` 时只渲染章节编号（隐藏标题 `span`，`title` 属性保留标题）。
3. `ReportOverviewView.tsx`：
   a. `const [navCollapsed, setNavCollapsed] = useState(false)`；`const sectionIds = [...snapshot.sections 的 key 映射为 `report-section-${key}`, 以及有专题时的 'report-section-papers'、'report-section-mechanism']`；`const activeId = useActiveSection(sectionIds)`，传 `activeKey={activeId?.replace('report-section-', '') ?? undefined}`。
   b. 目录容器加收起按钮：`<button type="button" aria-expanded={!navCollapsed} aria-label={navCollapsed ? '展开目录' : '收起目录'} onClick={() => setNavCollapsed(v => !v)}>`，图标 `PanelLeftClose` / `PanelLeftOpen`（`lucide-react`）。
   c. 在正文列后面加：`<aside className="mo-report-evidence-rail" aria-label="依据"><p className="mo-report-evidence-empty">点击正文里的 [n]，在这里查看依据。</p></aside>`。
   d. 外层 `div` 加 `data-nav={navCollapsed ? 'collapsed' : 'open'}`。
4. `index.css`（替换 `.mo-report-reader-layout` 两处定义，并追加）：
```css
  .mo-report-reader-layout { display: grid; grid-template-columns: minmax(0, 12rem) minmax(0, 40rem); justify-content: center; gap: var(--mo-space-6) clamp(1.5rem, 3vw, 3rem); min-width: 0; }
  .mo-report-reader-layout[data-nav='collapsed'] { grid-template-columns: 3rem minmax(0, 40rem); }
  .mo-report-evidence-rail { display: none; }
  @media (min-width: 1360px) {
    .mo-report-reader-layout { grid-template-columns: minmax(0, 12rem) minmax(0, 40rem) minmax(0, 18rem); }
    .mo-report-reader-layout[data-nav='collapsed'] { grid-template-columns: 3rem minmax(0, 40rem) minmax(0, 18rem); }
    .mo-report-evidence-rail { display: block; position: sticky; top: 6rem; align-self: start; max-height: calc(100vh - 7rem); overflow-y: auto; }
  }
  .mo-report-evidence-empty { color: var(--mo-ink-muted); font-size: var(--mo-text-sm); }
  .mo-report-article { max-width: 40rem; }
  .mo-report-reader-nav[data-collapsed='true'] .mo-report-section-index a span:last-child { display: none; }
```
   并把旧的 `max-width: 46rem` 都改成 `40rem`（`.mo-report-article` 的两处定义）。`@media (max-width:1023px) .mo-report-reader-layout { display:block }` 保持不变（单栏时右栏本来就 `display:none`）。
5. 测试：
   - `useActiveSection.test.ts`：stub `globalThis.IntersectionObserver`（用 `vi.stubGlobal` 记录 callback），创建两个 DOM 元素，触发回调后返回对应 id；没有 `IntersectionObserver` 时返回 `ids[0]`。
   - `ReportOverviewView.test.tsx` 加：点"收起目录"后外层 `data-nav="collapsed"`，再点恢复；页面里存在 `aria-label="依据"` 的 `aside`。

## 5. 不要碰
`ReportArticle.tsx`（引用在 P6-11）、`QualityGatePanel`、`ReportConfirmBar`、`ReportSectionReviewView`（章节评审页的布局不在本任务）。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/report/useActiveSection.test.ts src/features/report/ReportOverviewView.test.tsx src/features/report/components/ReportArticle.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/report
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
```
手动（报告页，浏览器宽度分别 1500 / 1200 / 800 px）：
- [ ] 1500px：三栏，右栏显示提示；目录浅色，滚动时当前章节高亮。
- [ ] 1200px：两栏，没有右栏。
- [ ] 800px：单栏，目录折叠在"章节目录"里。
- [ ] 点"收起目录"，只剩编号；刷新后恢复展开（不要求记忆状态）。
- [ ] 正文宽度约 40rem，读起来不再拉得很长。

## 7. 验收
§6 全部通过。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-09：按 docs/maintenance/refactor-tasks/P6-09-report-three-column-layout.md 做报告页三栏布局、目录高亮与收起、右栏占位。只跑 §6。提交 "P6-09: report three-column reader layout with active TOC".
```
