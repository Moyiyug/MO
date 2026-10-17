# P6-10 证据卡：统一版式，哈希藏在复制图标后，置信度用高/中/低

> 对应建议 4。前置：P6-09。规模：M（1 个提交）。

## 1. 目标
新建一个统一的 `EvidenceCard`：来源名 → 类型/角色标签 → 2–3 行摘录（可展开）→ "摘要/全文"标记（有数据才显示）→ 置信度（高/中/低 + 文字）→ 复制引用 ID 的小图标。哈希（`evidence_id`）不再作为可见文字出现。

## 2. 背景（已核对）
- 数据：`ReportEvidenceIndexItem`（`types/reportEvidenceIndex.ts`）：`reader_ref, evidence_id, source_title, source_type, source_uri, locator, strength, relationship, excerpt`。`EvidenceItem`（`types/evidence.ts`）是证据页用的另一种形状（`id, quote_or_summary, source_uri, ...`）。**本任务只适配 `ReportEvidenceIndexItem`**。
- 现有可见哈希的地方（已核对）：
  - `features/report/mechanism/StepCard.tsx:51`：`text={evidence ? `[${evidence.reader_ref}]` : `[${evidenceId}]`}`——查不到证据时会把完整 id 显示出来。
  - `features/report/components/ReportEvidenceLink.tsx`：`text ?? (evidence ? ... : `查看本节证据 ${ordinal}`)`（不是哈希，但是那 94 个按钮的来源，P6-11 处理）。
  - `features/evidence/EvidenceView.tsx` 的 `TechnicalDetails` 已折叠在"技术详情"里，**保持不变**。
  - 对比页 `features/comparison/ComparisonView.tsx` 的 `evidenceTitle` 是 `source_uri · locator · 证据强度`，不含哈希，P6-12 处理。
  - 开工前先跑 `rg -n "evidence_id|evidenceId" src --glob '!**/*.test.*' --glob '!**/api/**' --glob '!**/types/**'`，再确认还有没有把 id 当文字渲染的地方，有就一并改。
- 文案：`SOURCE_TYPE_COPY`、`EVIDENCE_STRENGTH_COPY`（`lib/uiCopy.ts`，强/中/弱/缺失，当前文案是"强证据/中等证据/弱证据/缺失证据"）。
- 关系：`relationship: 'support' | 'contradiction' | 'gap'`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/lib/confidence.ts` | 新建：strength → 高/中/低 |
| `apps/web/src/lib/confidence.test.ts` | 新建 |
| `apps/web/src/components/common/EvidenceCard.tsx` | 新建 |
| `apps/web/src/components/common/EvidenceCard.test.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/StepCard.tsx` | 查不到证据时不显示 id |
| `apps/web/src/features/report/mechanism/StepCard.test.tsx` | 加断言 |
| `apps/web/src/index.css` | `.mo-evidence-card*` |

## 4. 步骤（提交 1）
1. `confidence.ts`：
```ts
export type ConfidenceLevel = 'high' | 'medium' | 'low'
export const CONFIDENCE_LABEL: Record<ConfidenceLevel, string> = { high: '高', medium: '中', low: '低' }
export function confidenceOf(strength: string): ConfidenceLevel  // strong→high, medium→medium, 其余（weak/missing/未知）→low
export function confidenceDots(level: ConfidenceLevel): 1 | 2 | 3  // low 1, medium 2, high 3
```
2. `EvidenceCard.tsx`：
```tsx
interface EvidenceCardProps {
  item: ReportEvidenceIndexItem
  roleLabel?: string                 // 例：论文角色 “原始论文”；没有就不显示
  coverage?: 'abstract' | 'fulltext' // 有值才显示“仅摘要/全文”小标
  active?: boolean                   // 在右栏里被选中
  maxExcerptChars?: number           // 默认 200
  onOpen?: () => void                // “查看全部依据”（跳证据页）
}
```
   结构（`<article className="mo-evidence-card" data-active={active || undefined}>`）：
   - 第一行：`[reader_ref]`（`font-mono text-xs`）、`source_title`（`font-medium`，外链时 `<a target="_blank" rel="noreferrer">`，用 `isExternalEvidenceSource(item.source_uri)`，该函数在 `lib/evidenceIndex.ts`）。
   - 第二行标签：`SOURCE_TYPE_COPY[source_type]?.label`、`roleLabel`、`coverage` 标签（`仅摘要` / `已读全文`）、关系标签（`support` 不显示；`contradiction` 显示"与结论冲突"；`gap` 显示"证据缺口"）。
   - 摘录：`excerpt` 前 `maxExcerptChars` 字符，`line-clamp-3`；超长有"展开/收起"按钮（`aria-expanded`）。`locator` 在摘录后以 `text-xs` 灰字显示。
   - 置信度：三个小圆点（`confidenceDots`）+ 文字 `置信度：高/中/低`（`aria-label` 同文）。
   - 复制图标：`<button type="button" aria-label="复制引用 ID" title="复制引用 ID" onClick={() => navigator.clipboard?.writeText(item.evidence_id)}>`（`Copy` 图标，`lucide-react`），复制成功后图标换成 `Check` 1.5 秒。**页面上不出现 `evidence_id` 文本。**
   - `onOpen` 存在时右下角文字按钮 `在证据页查看`。
3. `StepCard.tsx`：`text={evidence ? `[${evidence.reader_ref}]` : `[${evidenceId}]`}` 改成 `text={evidence ? `[${evidence.reader_ref}]` : '查看证据'}`。
4. `index.css`：
```css
  .mo-evidence-card { padding: var(--mo-space-3) var(--mo-space-4); border: var(--mo-card-border); border-radius: var(--mo-card-radius); background: var(--mo-paper-strong); box-shadow: var(--mo-card-shadow); }
  .mo-evidence-card[data-active] { border-color: var(--mo-blue); box-shadow: 0 0 0 2px color-mix(in oklch, var(--mo-blue) 18%, transparent); }
  .mo-evidence-dots { display: inline-flex; gap: 3px; vertical-align: middle; }
  .mo-evidence-dots i { width: 6px; height: 6px; border-radius: 50%; background: var(--mo-line); }
  .mo-evidence-dots i[data-on] { background: var(--mo-blue); }
```
5. 测试：
   - `confidence.test.ts`：四种 strength 的映射与点数。
   - `EvidenceCard.test.tsx`：`screen.queryByText(item.evidence_id)` 为空；点复制按钮时 `navigator.clipboard.writeText` 以 `evidence_id` 调用（`vi.stubGlobal('navigator', { clipboard: { writeText } })`）；`strength: 'medium'` → 文字 `置信度：中`；`roleLabel`、`coverage` 有值才出现；摘录超长有"展开"，点击后全文可见；`relationship: 'contradiction'` 显示"与结论冲突"。
   - `StepCard.test.tsx`：传入不存在的 evidenceId 时，页面上不含该 id 字符串。

## 5. 不要碰
`EvidenceList.tsx`、`EvidenceView.tsx`、`EvidenceSummary.tsx`（证据页本期不重做，见 P6-15 的"依据"页只做容器）；`uiCopy.ts` 里已有的强度文案（不要改，避免连带改测试）。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/lib/confidence.test.ts src/components/common/EvidenceCard.test.tsx src/features/report/mechanism/StepCard.test.tsx src/features/evidence/EvidenceView.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/lib/confidence.ts src/components/common/EvidenceCard.tsx src/features/report/mechanism/StepCard.tsx
```
手动：此组件在 P6-11 才接入页面；本任务用 `npm run dev` 临时在 `ReportArticle` 引用列表里渲染一个看效果即可（**看完必须撤销，不要提交**）。
- [ ] 卡片没有 40 位字符串；复制按钮能复制；置信度显示"高/中/低"。

## 7. 验收
§6 通过；`git diff --stat` 里没有 `ReportArticle.tsx`。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-10：按 docs/maintenance/refactor-tasks/P6-10-evidence-card.md 新增 confidence.ts 与 EvidenceCard 组件，并修 StepCard 的 id 外露。只跑 §6。提交 "P6-10: unified evidence card with confidence levels and copy-id".
```
