# P6-03 视觉：去黑色大块与切角、英文装饰标签改中文、最小字号 12px

> 对应建议 6（后半）。前置：P6-02。规模：M（1 个提交，改动文件多但每处很小；如果超过 15 个文件，拆成 03a css / 03b tsx 两个提交）。

## 1. 目标
1. 应用页里不再出现纯黑（`var(--mo-ink)`）的大块：报告章节目录（非 article 模式）、任务顶栏的黑色边线与黑色色块。
2. 应用页的面板不再用切角 `clip-path`（欢迎页除外）。
3. 英文装饰小标签（`TASK / RESEARCH FIELD`、`W / NODE INDEX`、`QUALITY GATE`、`PLAN CONTEXT`、`EVIDENCE CONTEXT`、`RESEARCH REPORT / READER EDITION`）改成中文或删除。
4. 应用页最小字号 12px（`text-xs`）；不再出现 `text-[10px]`、`text-[11px]`、`text-[0.65rem]`、`text-[0.68rem]`。

## 2. 背景（已核对）
- 黑色目录：`src/index.css` 约 589 行 `.mo-report-section-index { color: ...; background: var(--mo-ink); border-color: var(--mo-ink) }`。报告总览页（article 模式）已被后面 `UI v2` 段（约 2160 行 `.mo-report-reader-nav .mo-report-section-index`）盖成透明；**章节评审页**（`ReportSectionReviewView` 里的 `ReportSectionNav`，没有 article 属性）仍是黑色。
- 任务顶栏：`.mo-task-context { border-bottom: 1px solid var(--mo-ink); box-shadow: 0 0.35rem 0 ...}`，`::before` 是 0.45rem 蓝条，`::after` 是 0.42rem 黑条（约 304–331 行）。
- 切角：`--mo-clip-cut-sm/lg` 变量和 `clip-path: var(--mo-clip-cut-sm)`（约 171、231、239 行）、`.mo-report-section-index a[aria-current='page']` 的箭头形 clip-path（约 611 行）。
- 英文标签位置（已用 `rg` 核对）：`app/layouts/TaskLayout.tsx:60`、`features/workflow/WorkflowView.tsx:296`、`features/report/components/QualityGatePanel.tsx:36`、`features/plan/PlanReviewView.tsx:373`、`features/report/ReportSectionReviewView.tsx:73`、`features/report/components/ReportArticleHeader.tsx:23`。没有测试断言这些英文串。
- 小字号位置：`features/tasks/components/TaskListItem.tsx:41`（`text-[11px]`）、`features/tasks/TaskCreateView.tsx:134`（`text-[10px]`）、`components/common/visual/MetricChip.tsx:44`（`text-[11px]`）、`components/common/visual/SectionRail.tsx:51`、`VisualGuideCard.tsx:40,56`、`WaitingGuide.tsx:90`、`BlueprintPanel.tsx:58`、`StatusGuide.tsx:212`、`InfoHierarchy.tsx:261`、`SupportingDrawer.tsx:155`。（Agent 页 `features/agent/**` 不在本任务范围。）

## 3. 涉及文件
`apps/web/src/index.css`；上面 §2 列出的 6 个英文标签文件与 10 个小字号文件（只改 className / 文案）；新建 `apps/web/src/lib/surfaces.test.ts`。

## 4. 步骤
**A. CSS（`src/index.css`）**
1. `.mo-report-section-index`：`background: var(--mo-ink)` → `background: transparent`；`border-color: var(--mo-ink)` → `border-color: var(--mo-line)`；`color: color-mix(in oklch, white 82%, ...)` → `color: var(--mo-ink-muted)`。
2. 同一块里 `a:hover`：`color: white; background: color-mix(in oklch, white 9%, transparent)` → `color: var(--mo-blue); background: var(--mo-blue-faint)`。
3. `a[aria-current='page']`：`color: var(--mo-blue); background: transparent; clip-path: none; box-shadow: inset 2px 0 0 var(--mo-blue); font-weight: 650`。
4. `.mo-report-section-number { color: var(--mo-ink-muted) }`（原来是青色，在浅底上看不清）。
5. `.mo-task-context`：`border-bottom: 1px solid var(--mo-line)`；`box-shadow: none`；删掉 `::after` 整块（黑条）；`::before` 蓝条宽度改为 `0.25rem`。
6. `.mo-task-context-kicker`：`font: 600 0.75rem/1.2 var(--mo-font-sans); letter-spacing: 0;`。
7. 在 `@layer components` 末尾加一块"应用页去切角"：
```css
  .mo-task-workspace [class*="mo-"] { clip-path: none; }
```
   如果这条会影响 `.mo-ornament-layer`（装饰层），改成逐个类覆盖：`.mo-task-workspace .mo-blueprint-panel, .mo-task-workspace .mo-report-section-index a, .mo-task-workspace .mo-task-stage-link { clip-path: none; }`。**先用后一种**，更安全。
8. 搜索 `rg -n "font-size: *(0\.[5-6][0-9]*rem|9px|10px|11px)" src/index.css`，把属于应用页类（`mo-task-*`、`mo-report-*`、`mo-dim-*`、`mo-mech-*`、`mo-paper-*`）的字号改成 `var(--mo-text-xs)`；`mo-welcome-*`、`mo-agent-*` 不改。

**B. 文案与字号（tsx）**
1. 英文标签替换（只改 `<p>` 里的文字，其余不动）：
   - `TaskLayout.tsx` `TASK / RESEARCH FIELD` → `研究任务`
   - `WorkflowView.tsx` `W / NODE INDEX` → `步骤列表`（P6-08 会整块删除，这里先改）
   - `QualityGatePanel.tsx` `QUALITY GATE` → 删除这一行 `<p>`
   - `PlanReviewView.tsx` `PLAN CONTEXT` → `计划背景`
   - `ReportSectionReviewView.tsx` `EVIDENCE CONTEXT` → `本节依据`
   - `ReportArticleHeader.tsx` `RESEARCH REPORT / READER EDITION` → `研究报告`；同时去掉该 `<p>` 的 `font-mono uppercase` 类。
2. 以上几处如果带 `font-mono uppercase`，改成 `text-xs font-medium text-[var(--mo-ink-muted)]`。
3. 小字号：`text-[10px]`、`text-[11px]` → `text-xs`；`text-[0.65rem]`、`text-[0.68rem]` → `text-xs`；`tracking-[0.2xem]` 之类的宽字距一并删掉；`uppercase` 对中文无意义，也删掉。
4. `StatusGuide.tsx:212` 和 `BlueprintPanel.tsx:58` 是装饰文字（默认不显示）：只改字号，不改逻辑。

**C. 测试（新建 `src/lib/surfaces.test.ts`）**
```ts
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
const read = (p: string) => readFileSync(new URL(`../${p}`, import.meta.url), 'utf8')
const css = read('index.css')
describe('calm surfaces', () => {
  it('report section index is not a black block', () => {
    const block = css.match(/\.mo-report-section-index\s*\{[^}]*\}/s)?.[0] ?? ''
    expect(block).not.toMatch(/background:\s*var\(--mo-ink\)/)
  })
  it('task context has no black corner bar', () => {
    expect(css).not.toMatch(/\.mo-task-context::after/)
  })
  it.each([
    'app/layouts/TaskLayout.tsx',
    'features/plan/PlanReviewView.tsx',
    'features/report/components/QualityGatePanel.tsx',
    'features/report/components/ReportArticleHeader.tsx',
    'features/report/ReportSectionReviewView.tsx',
    'features/workflow/WorkflowView.tsx',
  ])('%s has no English decorative kicker', (file) => {
    expect(read(file)).not.toMatch(/TASK \/ RESEARCH FIELD|NODE INDEX|QUALITY GATE|PLAN CONTEXT|EVIDENCE CONTEXT|READER EDITION/)
  })
  it.each([
    'features/tasks/components/TaskListItem.tsx',
    'components/common/visual/MetricChip.tsx',
    'components/common/SupportingDrawer.tsx',
    'components/common/visual/SectionRail.tsx',
  ])('%s has no sub-12px text', (file) => {
    expect(read(file)).not.toMatch(/text-\[(9|10|11)px\]|text-\[0\.6\d*rem\]/)
  })
})
```

## 5. 不要碰
欢迎页和 `features/agent/**`；`.mo-ornament-*`；不删 `--mo-clip-cut-*` 变量（欢迎页还在用）；不改任何逻辑和 props。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/lib/surfaces.test.ts src/app/layouts/TaskLayout.test.tsx src/features/report/QualityGatePanel.test.tsx src/features/report/ReportOverviewView.test.tsx src/features/report/ReportSectionReviewView.test.tsx src/features/plan/PlanReadiness.test.tsx src/features/workflow/WorkflowView.test.tsx src/features/tasks/components/TaskListItem.utc.test.tsx
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/app/layouts/TaskLayout.tsx src/features/plan/PlanReviewView.tsx src/features/report/components/QualityGatePanel.tsx src/features/report/components/ReportArticleHeader.tsx src/features/report/ReportSectionReviewView.tsx src/features/workflow/WorkflowView.tsx
```
手动：
- [ ] 任意章节评审页（`/tasks/<id>/report/<sectionKey>`）左侧目录是浅色，当前项蓝字加左侧细线。
- [ ] 任务顶栏没有黑色小条，只有细线。
- [ ] 页面里找不到全大写英文小标签；最小的文字也能读清。

## 7. 验收
§6 全部通过；`rg -n "text-\[(9|10|11)px\]" src/features src/components --glob '!**/agent/**' --glob '!**/welcome/**'` 无结果。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-03：按 docs/maintenance/refactor-tasks/P6-03-calm-surfaces-and-min-font.md 改 css、文案和字号，并新建 src/lib/surfaces.test.ts。只跑 §6。提交 "P6-03: calm surfaces, Chinese kickers, 12px minimum text"。
```
