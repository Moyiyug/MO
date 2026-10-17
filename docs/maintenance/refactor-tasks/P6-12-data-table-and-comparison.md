# P6-12 统一表格：DataTable，对比页"一眼读出结论"

> 对应建议 5。前置：P6-11。规模：M（1 个提交）。**阶段 B 结束，跑前端全套。**

## 1. 目标
1. 新建通用 `DataTable`：首列固定、数字右对齐（`tabular-nums`）、领先项淡底色（不用红绿）、每格 = 一句短中文结论 + 评分徽标 + 折叠的"原文"。
2. 对比页（`ComparisonView`）：维度对比表改用 `DataTable`；顶部加一条"结论条"；"场景与取舍"用 `SafeMarkdown` 渲染（`**…**` 不再外露）；证据来源链接保持。

## 2. 背景（已核对）
- `features/comparison/ComparisonView.tsx`：已有 `Rationale`（中文直接显示 3 行，英文折叠为"评分理由（英文原文）"）、`EvidenceLinks`（`来源 n` 小链接）、`plainRecommendation()`（只去 `**` 和括号 URL）、`.mo-dim-table*` 样式（`index.css` 约 793–805 行）。
- 数据：`DimensionScore { dimension, repo_url, score (0–1，后端 `Field(ge=0.0, le=1.0)`), rationale, evidence_ids, label }`；`ComparisonMatrix { repo_urls, dimensions, scores, rankings, recommendation, limitations, ... }`（`types/comparison.ts`）。
- **后端没有"一句话中文结论"字段**。本任务不改后端，所以"短中文结论"由前端按分数推导：`≥0.75 表现好`、`0.5–0.75 一般`、`<0.5 偏弱`（常量集中在一个函数，便于以后换成后端字段）。**这是推导结果，不是模型写的结论；界面上不要把它说成"AI 结论"。**
- 现有测试 `ComparisonView.test.tsx`：断言 `加权排名`、`Repository A`、推荐文本 `Use Repository A for quality-sensitive prototypes.`、`No bounded runtime benchmark`、`Strong evidence`、权重总和校验。
- `components/common/SafeMarkdown.tsx` 提供 `SafeMarkdown({ markdown, className })`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/components/common/DataTable.tsx` | 新建 |
| `apps/web/src/components/common/DataTable.test.tsx` | 新建 |
| `apps/web/src/features/comparison/comparisonModel.ts` | 新建：分数 → 结论、领先判断 |
| `apps/web/src/features/comparison/comparisonModel.test.ts` | 新建 |
| `apps/web/src/features/comparison/ComparisonView.tsx` | 用 DataTable，加结论条，Markdown 渲染 |
| `apps/web/src/features/comparison/ComparisonView.test.tsx` | 更新/新增用例 |
| `apps/web/src/index.css` | `.mo-data-table*`；保留 `.mo-dim-table*` 到 P6-19 再删（本任务不删） |

## 4. 步骤
1. `comparisonModel.ts`：
```ts
export type ScoreBand = 'good' | 'fair' | 'weak'
export const BAND_TEXT: Record<ScoreBand, string> = { good: '表现好', fair: '表现一般', weak: '偏弱' }
export function bandOf(score: number): ScoreBand            // >=0.75 good；>=0.5 fair；否则 weak
export function leaders(scores: number[]): Set<number>       // 返回最高分所在的下标集合；全部相同返回空集合（不标领先）
export function verdictSentence(rankings: RepoRanking[]): string
```
   `verdictSentence`：`rankings` 为空 → `''`；只有一个 → `仅有一个方案：${name}`；否则按 `weighted_total` 降序，若第一名与第二名相差 `< 0.03` 返回 `${第一} 与 ${第二} 总分接近，请结合场景选择`；否则 `当前权重下 ${第一} 得分最高（${total.toFixed(2)}）`。
2. `DataTable.tsx`：
```tsx
export interface DataTableCellModel {
  conclusion: string            // 一句话
  badge?: ReactNode             // 如评分 <strong className="mo-num">0.90</strong>
  highlight?: boolean           // 领先项淡底色
  detail?: ReactNode            // 折叠的原文
  detailLabel?: string          // 默认 “原文”
  extra?: ReactNode             // 例如证据来源链接
}
export interface DataTableRowModel { id: string; header: ReactNode; headerTitle?: string; cells: Array<DataTableCellModel | null> }
export interface DataTableProps {
  caption: string               // 视觉隐藏的表格标题（sr-only）
  columns: Array<{ id: string; header: ReactNode }>
  rows: DataTableRowModel[]
  emptyCellText?: string        // 默认 “待补充”
}
```
   渲染：外层 `<div className="mo-data-table-wrap" tabIndex={0} role="region" aria-label={caption}>`（可键盘滚动）；`<table className="mo-data-table"><caption className="sr-only">`；`thead th scope="col"`；每行首格 `th scope="row"`（`position: sticky; left: 0`）；单元格：`conclusion` 第一行，`badge` 同行右侧，`extra` 下一行，`detail` 存在时 `<details><summary>{detailLabel ?? '原文'}</summary>{detail}</details>`；`null` 单元格显示 `emptyCellText`（琥珀色小字）。`highlight` → `data-highlight`。
3. `index.css`：
```css
  .mo-data-table-wrap { overflow-x: auto; border: var(--mo-card-border); border-radius: var(--mo-card-radius); background: var(--mo-paper-strong); }
  .mo-data-table { width: 100%; min-width: 36rem; border-collapse: separate; border-spacing: 0; font-size: var(--mo-text-sm); }
  .mo-data-table th, .mo-data-table td { padding: 0.7rem 0.9rem; vertical-align: top; text-align: left; border-bottom: 1px solid var(--mo-line); }
  .mo-data-table thead th { position: sticky; top: 0; background: color-mix(in oklch, var(--mo-blue-faint) 55%, white); font-weight: 650; white-space: normal; }
  .mo-data-table tbody th { position: sticky; left: 0; z-index: 1; min-width: 7rem; background: var(--mo-paper-strong); font-weight: 600; }
  .mo-data-table td[data-highlight] { background: color-mix(in oklch, var(--mo-blue-faint) 70%, white); }
  .mo-data-table-cell { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: var(--mo-space-2); }
  .mo-data-table-empty { color: oklch(0.5 0.1 70); font-size: var(--mo-text-xs); }
  .mo-data-table details { margin-top: var(--mo-space-2); font-size: var(--mo-text-xs); color: var(--mo-ink-muted); }
```
   （`.sr-only` 是 Tailwind 内置，不用自己写。）
4. `ComparisonView.tsx`：
   a. 在排名区域之前加"结论条"：`<p className="mo-verdict" role="note">{verdictSentence(matrix.rankings)}</p>`（空串不渲染）。样式 `.mo-verdict { margin: var(--mo-space-4) 0 0; padding: var(--mo-space-3) var(--mo-space-4); border-left: 3px solid var(--mo-blue); background: var(--mo-blue-faint); font-size: var(--mo-text-base); }`。
   b. "场景与取舍"：`<p>{plainRecommendation(...)}</p>` 改为 `<SafeMarkdown markdown={matrix.recommendation.replace(/[（(]\s*https?:\/\/[^)）]+[)）]/g, '')} className="mo-reading" />`（保留去括号 URL，**不再**去掉 `**`，由 Markdown 渲染成粗体）。删除不再使用的 `plainRecommendation`。
   c. "维度对比"：删除手写 `<table className="mo-dim-table">`，改用 `DataTable`：`columns = matrix.repo_urls.map(url => ({ id: url, header: url.split('/').pop() }))`；每个维度一行，`header = COMPARISON_DIMENSION_COPY[dimension]?.label ?? dimension`，`headerTitle = ...description`；每格：`score` 存在时 `{ conclusion: BAND_TEXT[bandOf(score.score)], badge: <strong className="mo-num mo-score">{score.score.toFixed(2)}</strong>, highlight: leaderSet.has(repoIndex), extra: <><ClaimLabel label={score.label} /><EvidenceLinks .../></>, detail: <Rationale... 原文改为直接 <p>{score.rationale}</p> /> }`；`leaderSet = leaders(该维度所有仓库的 score 数组)`；缺失 → `null`。
   d. `Rationale` 组件：中文理由仍可在 `detail` 里直接显示（不再折叠成"英文原文"，因为外层已经有"原文"折叠）；删除 `mostlyChinese`/`Rationale`，并把 `detailLabel` 设为：`mostlyChinese(text) ? '评分理由' : '评分理由（英文原文）'`（保留 `mostlyChinese` 函数用于此处）。
   e. 测试里断言的文本（`Strong evidence`、`No bounded runtime benchmark`）仍在页面（在折叠的 `<details>` 内，`getByText` 能找到，因为 DOM 里存在）。
5. 测试：
   - `comparisonModel.test.ts`：`bandOf` 边界（0.75、0.5、0.49）；`leaders([0.9,0.6])` = {0}；`leaders([0.7,0.7])` = 空；`verdictSentence`：空、单个、接近、明显领先。
   - `DataTable.test.tsx`：`caption` 作为 region 名称；首列是 `th scope="row"`；`highlight` 单元格有 `data-highlight`；`null` 显示 `待补充`；`detail` 在 `<details>` 里；数字徽标有 `mo-num`。
   - `ComparisonView.test.tsx` 新增：页面有结论条；"场景与取舍"里 `**x**` 渲染为 `<strong>`（构造 recommendation 含 `**Repository A**`，断言 `screen.getByText('Repository A', { selector: 'strong' })`）；每个维度行里分数高的一格 `data-highlight`。保持原有断言全部通过。

## 5. 不要碰
后端；`MethodComparisonTable`（报告里的方法对比表是 Markdown 由后端渲染，P6 不动）；权重编辑区；`COMPARISON_DIMENSION_COPY`。不要删除 `.mo-dim-table*` 旧样式（P6-19 清理）。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/components/common/DataTable.test.tsx src/features/comparison
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/components/common/DataTable.tsx src/features/comparison
```
**阶段 B 结束，额外跑全套：**
```bash
npm run test:unit && npm run test:contracts && npm run lint && npm run build
```
手动（对比页，宽 1400 / 800px）：
- [ ] 顶部有一句结论条；"场景与取舍"没有星号。
- [ ] 表格首列横向滚动时固定；每格先看到"表现好/一般/偏弱 + 分数"，点"评分理由"才展开原文。
- [ ] 各维度得分最高的格子是淡蓝底，没有红绿色。
- [ ] 数字列对齐。

## 7. 验收
§6 全部通过（含全套）。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-12：按 docs/maintenance/refactor-tasks/P6-12-data-table-and-comparison.md 新增 DataTable 与 comparisonModel，并改造 ComparisonView。跑 §6（含阶段 B 全套）。提交 "P6-12: shared DataTable and readable comparison page".
```
