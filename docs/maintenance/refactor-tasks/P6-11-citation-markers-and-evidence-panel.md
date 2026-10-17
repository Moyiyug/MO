# P6-11 报告阅读（3/3）：句末 [n] 角标 + 右侧依据面板，取代"查看本节证据"按钮墙

> 对应建议 3、4。前置：P6-10（EvidenceCard）、P6-09（三栏占位）。规模：M～L（1 个提交；如果超过 12 个文件，拆成 11a 面板组件 / 11b 接入两个提交）。

## 1. 目标
1. 正文里的 `[n]` 角标（已有）点击后**不跳锚点**，而是在右侧"依据"面板里打开对应证据卡并高亮；窄屏（<1360px）用现有 `SupportingDrawer` 抽屉显示同样内容。
2. 每章末尾的"本节依据（N 条）"展开列表和"本节相关证据"按钮墙（就是 94 个"查看本节证据 N"）一律换成**一行**：`本节 N 条依据 ›`，点击在面板里打开本章全部依据。
3. 证据卡用 P6-10 的 `EvidenceCard`；查不到证据详情时退回 `ReportEvidenceLink`（保留原链接与文案）。

## 2. 背景（已核对）
- 角标产生：`features/report/components/reportCitations.ts`：`sectionCitations(section, evidenceById)` 返回 `SectionCitation { ref, number, evidenceId, anchor: 'cite-<sectionKey>-<ref>', evidence? }`；`markdownWithCitations()` 把 `[E03]` 换成 `[n](#cite-…)`；`citationTitles()` 生成悬停标题。
- 角标渲染：`components/common/SafeMarkdown.tsx` 的 `a:` 组件里：`href?.startsWith('#cite-')` → `<sup className="mo-cite"><a href title aria-label>`。
- 章节底部：`ReportArticle.tsx`：有 `citations` 时是 `<details className="mo-report-citations">…<ol>…</ol></details>`；否则（`!section.cited_evidence && section.evidence_ids.length > 0`）是第二个 `<details>` 里的 `section.evidence_ids.map(... <ReportEvidenceLink .../>)` ——**这就是按钮墙**（文案 `查看本节证据 N` 来自 `ReportEvidenceLink` 的默认 label）。
- `ReportEvidenceLink` 还被 `ReportSectionReviewView.tsx`（章节评审页）和 `mechanism/StepCard.tsx` 使用，**这两处本任务不动**。
- 现有测试依赖旧行为：`ReportOverviewView.test.tsx` 约 194 行和 228 行（`getAllByRole('link', { name: '查看本节证据 1' })`）；`ReportArticle.test.tsx`（先 `rg -n "依据|citation|cite" src/features/report/components/ReportArticle.test.tsx` 看哪些用例涉及）。
- 路径函数：`reportEvidencePath(taskId, reportVersion, section, evidenceId, claimId?, relationship?)`（`components/reportEvidencePath.ts`）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/components/common/SafeMarkdown.tsx` | 新增可选 `onCitationClick(href)` |
| `apps/web/src/features/report/useMediaQuery.ts` | 新建（带 jsdom 保护） |
| `apps/web/src/features/report/components/ReportEvidencePanel.tsx` | 新建 |
| `apps/web/src/features/report/components/ReportEvidencePanel.test.tsx` | 新建 |
| `apps/web/src/features/report/components/ReportArticle.tsx` | 去掉两处 `<details>`，加"本节 N 条依据"行与点击回调 |
| `apps/web/src/features/report/ReportOverviewView.tsx` | 持有选中状态，渲染面板/抽屉 |
| `apps/web/src/features/report/components/ReportArticle.test.tsx`、`ReportOverviewView.test.tsx` | 更新相关用例 |
| `apps/web/src/index.css` | 角标、依据行样式 |

## 4. 步骤
1. `SafeMarkdown.tsx`：`SafeMarkdownProps` 加 `onCitationClick?: (href: string) => void`。在 `#cite-` 分支里，若传了回调：`<a href={href} onClick={(event) => { event.preventDefault(); onCitationClick(href) }}>`；没传保持原样（其它页面还在用）。
2. 定义共享类型（放 `ReportEvidencePanel.tsx` 顶部并导出）：
```ts
export interface PanelEvidenceRow { evidenceId: string; number?: number; anchor?: string; evidence?: ReportEvidenceIndexItem; claimId?: string }
export interface PanelSelection { sectionKey: CanonicalReportSectionKey; sectionTitle: string; rows: PanelEvidenceRow[]; activeAnchor?: string }
```
3. `ReportEvidencePanel.tsx`：
```tsx
interface ReportEvidencePanelProps {
  taskId: string
  reportVersion: number
  selection: PanelSelection | null
  onClose: () => void
}
```
   `null` 时显示 `.mo-report-evidence-empty` 提示 `点击正文里的 [n]，在这里查看依据。`。有选择时：标题 `{sectionTitle} · {rows.length} 条依据`，关闭按钮（`X`，`aria-label="关闭依据面板"`），下面是 `rows.map`：`row.evidence` 存在 → `<EvidenceCard item={row.evidence} active={row.anchor === selection.activeAnchor} onOpen=... />`，`onOpen` 用 `useNavigate()` 跳 `reportEvidencePath(taskId, reportVersion, sectionKey, row.evidenceId, row.claimId, row.evidence.relationship)`；不存在 → `<ReportEvidenceLink ... ordinal={index + 1} />`（保留原默认 label `查看本节证据 N`）。`activeAnchor` 变化时用 `ref.scrollIntoView?.({block:'nearest'})` 滚到该卡。每行前面如果有 `number`，显示 `[number]`。
4. `useMediaQuery.ts`：
```ts
export function useMediaQuery(query: string): boolean  // typeof window.matchMedia !== 'function' 时恒为 false
```
   用 `useSyncExternalStore` 或 `useEffect` 监听 `change` 事件均可。
5. `ReportArticle.tsx`：
   a. props 新增 `onOpenEvidence?: (selection: PanelSelection) => void`。
   b. 把 `<SafeMarkdown ... />` 加上 `onCitationClick={(href) => onOpenEvidence?.({ sectionKey: section.key, sectionTitle: section.title, rows: panelRows, activeAnchor: href.slice(1) })}`。`panelRows` = 本章 `citations.map(item => ({ evidenceId: item.evidenceId, number: item.number, anchor: item.anchor, evidence: item.evidence, claimId: evidenceClaimIds.get(item.evidenceId) }))`；没有 `citations` 但有 `section.evidence_ids` 时 = `section.evidence_ids.map(id => ({ evidenceId: id, evidence: evidenceById.get(id), claimId: evidenceClaimIds.get(id) }))`。
   c. 删除两处 `<details className="mo-report-citations">…</details>`，换成一行：
```tsx
{panelRows.length > 0 && <p className="mo-report-evidence-row"><button type="button" onClick={() => onOpenEvidence?.({ sectionKey: section.key, sectionTitle: section.title, rows: panelRows })}>本节 {panelRows.length} 条依据 ›</button></p>}
```
   d. 删除不再使用的 import（`ReportEvidenceLink`）；`id={item.anchor}` 的 `<li>` 随列表一起删除了，所以正文角标不再有跳转目标——这是预期的（点击由 `onCitationClick` 接管）。
6. `ReportOverviewView.tsx`：
   a. `const [selection, setSelection] = useState<PanelSelection | null>(null)`；切换版本（`selectedVersion` 变化）时清空（`useEffect`）。
   b. `const wide = useMediaQuery('(min-width: 1360px)')`。
   c. `<ReportArticle ... onOpenEvidence={setSelection} />`。
   d. 右栏：把 P6-09 的占位替换成 `<aside className="mo-report-evidence-rail" aria-label="依据"><ReportEvidencePanel taskId reportVersion={snapshot.version} selection={selection} onClose={() => setSelection(null)} /></aside>`。
   e. 窄屏：`!wide && selection` 时额外渲染 `<SupportingDrawer open onClose={() => setSelection(null)} title="本节依据"><ReportEvidencePanel ... /></SupportingDrawer>`（`components/common/SupportingDrawer.tsx` 已有）。注意宽屏时不要同时渲染抽屉。
7. `index.css`：
```css
  .mo-cite a { cursor: pointer; }
  .mo-report-evidence-row { margin: var(--mo-space-4) 0 0; font-size: var(--mo-text-sm); }
  .mo-report-evidence-row button { color: var(--mo-blue); font-weight: 600; }
  .mo-report-evidence-row button:hover { text-decoration: underline; }
  .mo-report-evidence-rail .mo-evidence-card + .mo-evidence-card { margin-top: var(--mo-space-3); }
```
8. 更新测试：
   - `ReportOverviewView.test.tsx` 第 ~194 行：把 `getAllByRole('link', { name: '查看本节证据 1' })` 改成先 `await userEvent.click(screen.getAllByRole('button', { name: /本节 1 条依据/ })[0])`，再在面板（`screen.getByLabelText('依据')` 或抽屉）里找链接/按钮，断言 href 仍是 `/tasks/task-1/evidence?reportVersion=2&section=conclusion&evidence=ev-1&claim=claim-1`（有证据详情时是 `EvidenceCard` 的"在证据页查看"，需要用 `userEvent.click` + 路由断言，或在测试里提供 `useReportEvidenceIndex` 返回的 items 让卡片渲染；**优先选"没有索引→退回 `ReportEvidenceLink`"的路径，因为它是 `<a href>`，断言最简单**）。
   - 第 ~228 行同理：索引不可用时，点"本节 1 条依据"后出现链接 `查看本节证据 1`。
   - `ReportArticle.test.tsx`：删除/改写针对"本节依据（N 条）`<details>`"的断言；新增：渲染后页面上**没有**任何名为 `查看本节证据 N` 的元素（面板未打开时）；点击正文 `[1]` 触发 `onOpenEvidence`，参数里 `activeAnchor` 以 `cite-` 开头且 `rows` 长度正确；有 N 条依据时只出现一个 `本节 N 条依据 ›` 按钮。
   - `ReportEvidencePanel.test.tsx`：`selection=null` 显示提示；有选择时渲染 N 张卡；`activeAnchor` 对应的卡有 `data-active`；缺证据详情的行渲染为 `查看本节证据 N` 链接；点关闭调用 `onClose`。

## 5. 不要碰
`reportCitations.ts`（编号规则不变）、`ReportSectionReviewView.tsx`、`ReportEvidenceLink.tsx`、`mechanism/**`（`StepCard` 在 P6-10 已处理）、后端引用格式。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/report src/components/common/EvidenceCard.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/report src/components/common/SafeMarkdown.tsx
```
手动（报告页，宽 1500px 与 1200px）：
- [ ] 正文里的 [n] 点一下，右栏（宽屏）/抽屉（窄屏）出现该章依据，被点的那条高亮。
- [ ] 每章末尾只有一行 `本节 N 条依据 ›`，不再有成排的"查看本节证据"。
- [ ] 证据卡没有 40 位哈希；复制 ID 图标可用。
- [ ] 卡片上的"在证据页查看"能跳到证据页并定位。
- [ ] 切换报告版本后面板被清空。

## 7. 验收
§6 通过；`rg -n "查看本节证据" src/features/report/components/ReportArticle.tsx` 无结果。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-11：按 docs/maintenance/refactor-tasks/P6-11-citation-markers-and-evidence-panel.md 实现 [n] 点击打开右侧依据面板、章末一行依据入口，并更新相关测试。只跑 §6。提交 "P6-11: citation markers open an evidence panel; replace evidence button wall".
```
