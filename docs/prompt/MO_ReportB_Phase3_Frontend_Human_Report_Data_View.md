# MO Report B Phase 3 — 前端人读报告默认展示与可选数据事实层计划

> 目标：前端默认只展示“给人看的润色报告”，不把数据事实层、raw evidence、metadata、结构化拼接内容直接塞进正文。用户可以通过可选入口查看数据事实层、结构化章节、证据索引、claim 列表和 seed 调试信息。

---

## 0. 执行约束

你在 MO 仓库根目录工作。请先阅读：

- `AGENTS.md`
- `docs/context/MO_PRD.md`
- `docs/context/MO_Frontend.md`
- `apps/web/src/types/report.ts`
- `apps/web/src/pages/ReportPage.tsx`
- `apps/web/src/api/report.ts`
- `apps/web/src/api/evidence.ts`
- `apps/web/src/components/common/EvidenceSummary.tsx`
- `apps/web/src/components/common/SafeMarkdown.tsx`
- `apps/web/src/components/common/InfoHierarchy.tsx`
- `apps/web/src/components/common/PageCommandBar.tsx`
- `apps/web/src/components/common/SupportingDrawer.tsx`
- `apps/web/src/components/common/visual/*`
- `apps/web/src/lib/evidenceIndex.ts`
- `apps/web/src/lib/uiCopy.ts`

正式改代码前输出：

```text
I have checked MO frontend context.
This phase changes report presentation only.
Default report view will be reader-first.
Data facts, structured markdown, evidence, claims, and metadata will be optional views.
I will preserve SafeMarkdown sanitize, evidence labels, pending/weak visibility, and VITE_API_BASE_URL.
```

禁止：

- 不改后端 API 路由。
- 不绕过 `SafeMarkdown`。
- 不隐藏 pending / weak / missing / requires_user_review。
- 不删除证据索引能力；只把它移到可选视图。
- 不把 metadata 直接 JSON.stringify 在默认报告页。
- 不新增依赖，除非明确批准。

---

## 1. 当前前端报告页事实

当前 `ReportPage.tsx` 已经具备：

- `summary / full / section` 三种视图。
- `ReportResponse` 已经包含 v2 可选字段：`executive_summary / key_findings / recommendation_summary / evidence_appendix_groups / report_version`。
- `ReportSection` 已经包含：`summary / evidence_ids / metadata`。
- `ReportPage` 默认概要页仍显示大量 claim 分组；右侧默认展开 `EvidenceSummary`。
- section 页默认在正文下面直接展示“结论与证据”。
- full 页直接渲染 `report.markdown`。

这说明前端已有基础，但还没有严格区分“人读版”和“数据事实层”。

---

## 2. 新的前端信息架构

报告页分为三类视图：

### 2.1 阅读视图 Reader View（默认）

默认 `/tasks/:taskId/report` 和 `/tasks/:taskId/report/full` 只展示：

- executive summary
- key findings 的人读摘要
- scenario recommendations
- pending warning 摘要
- 阅读入口
- 润色后的 section.markdown 或 report.markdown

不默认展示：

- raw evidence 列表
- claim 全量列表
- metadata
- structured_markdown
- seed_narratives
- source_uri / locator
- raw evidence id

### 2.2 数据视图 Data View（可选）

新增路由或 query 模式，展示结构化数据：

推荐路由：

```text
/tasks/:taskId/report/data
/tasks/:taskId/report/sections/:sectionKey/data
```

如果不想改路由，也可用 query：

```text
/tasks/:taskId/report?mode=data
/tasks/:taskId/report/sections/:sectionKey?mode=data
```

更推荐路由，因为当前 `ReportPage` 已经靠 pathname 判断 `full`，可以继续扩展。

数据视图展示：

- section.metadata.structured_markdown
- section.claims
- section.evidence_ids
- section.metadata.seed_narratives
- section.metadata.seed_structured_data
- section.metadata.polish_status / polish_warnings
- evidence appendix groups
- EvidenceSummary

### 2.3 证据附录 Evidence View（可选）

新增路由：

```text
/tasks/:taskId/report/evidence
```

展示：

- `report.evidence_appendix_groups`
- `EvidenceSummary`
- evidence source type / strength / source_uri / locator / quote_or_summary
- claim -> evidence 映射

---

## 3. 路由改造

修改：

```text
apps/web/src/App.tsx
```

在现有 report 路由旁增加：

```tsx
<Route path="/tasks/:taskId/report/data" element={<ReportPage />} />
<Route path="/tasks/:taskId/report/evidence" element={<ReportPage />} />
<Route path="/tasks/:taskId/report/sections/:sectionKey/data" element={<ReportPage />} />
```

如果当前 App 已有类似嵌套路由，请按现有写法补齐，不要重复 path。

---

## 4. 类型更新

修改：

```text
apps/web/src/types/report.ts
```

在保持兼容的前提下，增加更明确的 metadata 类型，不要删除现有 `Record<string, unknown>`。

建议：

```ts
export interface ReportSectionMetadata {
  structured_markdown?: string
  seed_narratives?: string[]
  seed_structured_data?: unknown[]
  seed_nodes?: string[]
  seed_warnings?: string[]
  polish_status?: 'polished' | 'fallback' | 'failed' | 'not_polished' | string
  polish_warnings?: string[]
  node_events?: unknown[]
  plan_steps?: unknown[]
  [key: string]: unknown
}

export interface ReportSection {
  key: string
  title: string
  markdown: string
  claims: ReportClaim[]
  is_pending?: boolean
  summary?: string
  evidence_ids?: string[]
  metadata?: ReportSectionMetadata
}
```

如果 Phase 2 后端新增了显式字段 `structured_markdown` 或 `polish_status`，也加上：

```ts
structured_markdown?: string
polish_status?: string
```

读取时优先级：

```ts
const structured = section.structured_markdown ?? section.metadata?.structured_markdown
const polishStatus = section.polish_status ?? section.metadata?.polish_status
```

---

## 5. 拆分 ReportPage，降低幻觉风险

当前 `ReportPage.tsx` 已经较长。请拆成 feature 组件，但保持路由页薄。

新增目录：

```text
apps/web/src/features/report/components/
```

建议文件：

```text
ReportReaderOverview.tsx
ReportReaderFull.tsx
ReportReaderSection.tsx
ReportDataOverview.tsx
ReportSectionDataView.tsx
ReportEvidenceView.tsx
ReportNavigationPanel.tsx
ReportActionBar.tsx
ReportWarningsCard.tsx
ReportClaimList.tsx
ReportEvidenceRefs.tsx
ReportStructuredMarkdown.tsx
ReportSeedDataPanel.tsx
```

`pages/ReportPage.tsx` 只保留：

- 路由解析
- API hooks
- mutations
- viewMode 计算
- layout 组合

---

## 6. viewMode 计算逻辑

在 `ReportPage.tsx` 中替换现有 viewMode 计算。

建议：

```ts
type ReportViewMode =
  | 'reader-summary'
  | 'reader-full'
  | 'reader-section'
  | 'data-overview'
  | 'data-section'
  | 'evidence'

function getReportViewMode(pathname: string, sectionKey?: string): ReportViewMode {
  if (pathname.endsWith('/report/evidence')) return 'evidence'
  if (pathname.endsWith('/report/data')) return 'data-overview'
  if (pathname.endsWith('/data') && sectionKey) return 'data-section'
  if (pathname.endsWith('/report/full')) return 'reader-full'
  if (sectionKey) return 'reader-section'
  return 'reader-summary'
}
```

注意 `/tasks/:taskId/report/sections/:sectionKey/data` 中 `sectionKey` 仍应由 `useParams` 获得。

---

## 7. 默认阅读视图设计

### 7.1 ReportReaderOverview

用途：替代当前概要页中过重的 claim 列表。

输入：

```ts
interface ReportReaderOverviewProps {
  taskId: string
  taskGoal?: string
  report: ReportResponse
  repoCount: number
  pendingCount: number
}
```

展示顺序：

1. 执行摘要：`report.executive_summary`，没有则展示 `taskGoal` + report metadata。
2. 关键发现：`report.key_findings?.slice(0, 6)`，只展示 summary、label、requires_user_review 提示，不展示 evidence 详情。
3. 场景化建议：`report.recommendation_summary`。
4. 风险提醒：pending warnings 的摘要卡。
5. 阅读入口：完整报告、按章节阅读、数据视图、证据附录。

代码示例：

```tsx
export function ReportReaderOverview({ taskId, taskGoal, report, repoCount, pendingCount }: ReportReaderOverviewProps) {
  const findings = report.key_findings ?? []
  const recs = report.recommendation_summary ?? []

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="space-y-3 pt-6">
          <h2 className="text-lg font-semibold">报告摘要</h2>
          <SafeMarkdown markdown={report.executive_summary || `本次调研围绕「${taskGoal ?? '未命名任务'}」展开。`} />
          <div className="flex flex-wrap gap-2">
            <MetricChip label="仓库" value={repoCount} />
            <MetricChip label="章节" value={report.sections.length} tone="slate" />
            {pendingCount > 0 && <MetricChip label="待确认" value={pendingCount} tone="amber" />}
          </div>
        </CardContent>
      </Card>

      {findings.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h2 className="text-lg font-semibold">关键发现</h2>
            <div className="grid gap-3 md:grid-cols-2">
              {findings.slice(0, 6).map((finding, index) => (
                <div key={`${finding.title}-${index}`} className="rounded-lg border p-3">
                  <div className="mb-2 flex items-center gap-2">
                    <ClaimLabel label={finding.label} />
                    {finding.requires_user_review && <span className="text-xs text-amber-700">需审阅</span>}
                  </div>
                  <p className="text-sm font-medium">{finding.title}</p>
                  <p className="mt-1 text-sm text-muted-foreground">{finding.summary}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}

      {recs.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h2 className="text-lg font-semibold">场景化建议</h2>
            <div className="space-y-3">
              {recs.map((rec) => (
                <div key={rec.scenario} className="rounded-lg border p-3">
                  <p className="font-medium">{rec.scenario}</p>
                  <p className="mt-1 text-sm">{rec.recommendation}</p>
                  <p className="mt-1 text-xs text-muted-foreground">{rec.rationale}</p>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
```

### 7.2 ReportReaderFull

默认只渲染 `report.markdown`。不要自动展示 EvidenceSummary。

```tsx
export function ReportReaderFull({ report }: { report: ReportResponse }) {
  return (
    <div className="space-y-4">
      <ReportWarningsCard warnings={report.pending_warnings} />
      <Card>
        <CardContent className="pt-6">
          <SafeMarkdown markdown={report.markdown} />
        </CardContent>
      </Card>
    </div>
  )
}
```

### 7.3 ReportReaderSection

默认只展示润色后的 `section.markdown`，claim/evidence 改成可折叠或入口。

```tsx
export function ReportReaderSection({ taskId, section, prev, next }: Props) {
  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="space-y-4 pt-6">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-xl font-semibold">{section.title}</h2>
            {section.is_pending && <ClaimLabel label="pending" />}
          </div>
          {section.summary && <p className="text-sm text-muted-foreground">{section.summary}</p>}
          <SafeMarkdown markdown={section.markdown} />
          <div className="border-t pt-3">
            <Link
              to={`/tasks/${taskId}/report/sections/${section.key}/data`}
              className="text-sm text-primary hover:underline"
            >
              查看本章数据、结论与证据
            </Link>
          </div>
        </CardContent>
      </Card>
      {/* prev / next 保留 */}
    </div>
  )
}
```

---

## 8. 数据视图设计

### 8.1 ReportDataOverview

用途：展示全局数据事实层入口。

显示：

- report id / version / generated_at
- section list，每章的 polish_status、claim count、evidence count
- pending warning
- evidence appendix groups
- link 到每章 data view

示例：

```tsx
export function ReportDataOverview({ taskId, report }: { taskId: string; report: ReportResponse }) {
  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="space-y-2 pt-6">
          <h2 className="text-lg font-semibold">数据事实层</h2>
          <p className="text-sm text-muted-foreground">
            这里展示报告生成时保留的结构化数据、结论与证据。默认阅读视图不会直接展示这些内容。
          </p>
          <div className="grid gap-2 text-sm md:grid-cols-2">
            <div>报告版本：{report.report_version ?? 'unknown'}</div>
            <div>生成时间：{new Date(report.generated_at).toLocaleString()}</div>
            <div>章节数：{report.sections.length}</div>
            <div>待确认：{report.pending_warnings.length}</div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardContent className="space-y-3 pt-6">
          <h2 className="text-lg font-semibold">章节数据</h2>
          <div className="space-y-2">
            {report.sections.map((section) => (
              <Link
                key={section.key}
                to={`/tasks/${taskId}/report/sections/${section.key}/data`}
                className="block rounded-lg border p-3 transition-colors hover:border-blue-300"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium">{section.title}</span>
                  <span className="text-xs text-muted-foreground">
                    {section.claims.length} 条结论 / {(section.evidence_ids ?? []).length} 条章节证据
                  </span>
                </div>
                <div className="mt-1 text-xs text-muted-foreground">
                  polish: {String(section.metadata?.polish_status ?? 'unknown')}
                </div>
              </Link>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}
```

### 8.2 ReportSectionDataView

显示单章数据：

1. 润色状态。
2. structured_markdown。
3. claims。
4. evidence refs。
5. seed narratives。
6. seed structured data，以折叠 `<details>` 或受控 Collapsible 显示。

不要直接在默认阅读视图显示这些。

示例：

```tsx
function getStructuredMarkdown(section: ReportSection): string | undefined {
  return section.structured_markdown ?? section.metadata?.structured_markdown
}

export function ReportSectionDataView({ section, renderClaims }: Props) {
  const structured = getStructuredMarkdown(section)
  const seedNarratives = section.metadata?.seed_narratives
  const seedData = section.metadata?.seed_structured_data
  const polishWarnings = section.metadata?.polish_warnings

  return (
    <div className="space-y-4">
      <Card>
        <CardContent className="space-y-2 pt-6">
          <h2 className="text-xl font-semibold">{section.title}：数据视图</h2>
          <p className="text-sm text-muted-foreground">
            本页展示报告生成时保留的结构化草稿、章节种子、结论与证据。
          </p>
          <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
            <span>polish: {String(section.metadata?.polish_status ?? 'unknown')}</span>
            <span>claims: {section.claims.length}</span>
            <span>evidence: {(section.evidence_ids ?? []).length}</span>
          </div>
        </CardContent>
      </Card>

      {polishWarnings && polishWarnings.length > 0 && (
        <Card className="border-amber-300 bg-amber-50">
          <CardContent className="pt-4 text-sm text-amber-900">
            <p className="font-medium">润色警告</p>
            <ul className="mt-2 list-inside list-disc">
              {polishWarnings.map((w, i) => <li key={`${w}-${i}`}>{String(w)}</li>)}
            </ul>
          </CardContent>
        </Card>
      )}

      {structured && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h3 className="font-semibold">结构化章节草稿</h3>
            <SafeMarkdown markdown={structured} />
          </CardContent>
        </Card>
      )}

      {section.claims.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h3 className="font-semibold">结论与证据</h3>
            {renderClaims(section.claims)}
          </CardContent>
        </Card>
      )}

      {Array.isArray(seedNarratives) && seedNarratives.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h3 className="font-semibold">节点章节种子</h3>
            {seedNarratives.map((seed, i) => (
              <blockquote key={i} className="rounded-md border-l-2 pl-3 text-sm text-muted-foreground">
                {String(seed)}
              </blockquote>
            ))}
          </CardContent>
        </Card>
      )}

      {Array.isArray(seedData) && seedData.length > 0 && (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <h3 className="font-semibold">结构化数据快照</h3>
            {seedData.map((item, i) => (
              <details key={i} className="rounded-md border p-3">
                <summary className="cursor-pointer text-sm font-medium">数据快照 {i + 1}</summary>
                <pre className="mt-3 max-h-96 overflow-auto rounded-md bg-muted p-3 text-xs">
                  {JSON.stringify(item, null, 2)}
                </pre>
              </details>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
```

### 8.3 ReportEvidenceView

展示证据附录，不再塞在默认侧栏。

输入：

```ts
interface Props {
  report: ReportResponse
  evidenceItems?: EvidenceItem[]
  allEvidenceIds: string[]
  onViewDetail: (id: string) => void
}
```

逻辑：

- 如果 `report.evidence_appendix_groups` 存在，按 group 展示。
- 否则降级展示 `allEvidenceIds`。
- `EvidenceSummary` 默认可展开，但只有在 evidence view 中默认展开。

---

## 9. ReportPage 主体改造

### 9.1 viewMode 渲染

替换 `renderMain`：

```tsx
const renderMain = () => {
  switch (viewMode) {
    case 'reader-full':
      return <ReportReaderFull report={report!} />
    case 'reader-section':
      return <ReportReaderSection taskId={taskId!} section={selectedSection} prev={prev} next={next} />
    case 'data-overview':
      return <ReportDataOverview taskId={taskId!} report={report!} />
    case 'data-section':
      return <ReportSectionDataView section={selectedSection} renderClaims={renderClaims} />
    case 'evidence':
      return <ReportEvidenceView report={report!} evidenceItems={evidence} allEvidenceIds={summaryData?.uniqueEvidenceIds ?? []} onViewDetail={scrollToEvidence} />
    case 'reader-summary':
    default:
      return <ReportReaderOverview taskId={taskId!} taskGoal={task?.goal} report={report!} repoCount={summaryData?.repoCount ?? 0} pendingCount={summaryData?.pendingCount ?? 0} />
  }
}
```

### 9.2 侧栏导航改造

当前侧栏直接有“证据索引”且 defaultExpanded。改为：

- 默认侧栏只显示报告导航和报告信息。
- 增加显式入口：数据视图、证据附录。
- EvidenceSummary 不在默认 reader view 展示；只有 data/evidence view 展示。

示例：

```tsx
<SupportingPanel title="报告导航">
  <div className="space-y-2">
    <Link to={`/tasks/${taskId}/report`} className={navClass('reader-summary')}>阅读概要</Link>
    <Link to={`/tasks/${taskId}/report/full`} className={navClass('reader-full')}>完整阅读</Link>
    <Link to={`/tasks/${taskId}/report/data`} className={navClass('data-overview')}>数据视图</Link>
    <Link to={`/tasks/${taskId}/report/evidence`} className={navClass('evidence')}>证据附录</Link>
    <div className="border-t pt-2">
      {report.sections.map((section, index) => (
        <div key={section.key} className="space-y-1">
          <Link to={sectionPath(taskId, section.key)} className={...}>{index + 1}. {section.title}</Link>
          {viewMode.startsWith('data') && (
            <Link to={`/tasks/${taskId}/report/sections/${section.key}/data`} className="ml-4 block text-xs text-muted-foreground hover:text-primary">
              数据
            </Link>
          )}
        </div>
      ))}
    </div>
  </div>
</SupportingPanel>
```

### 9.3 PageCommandBar 改造

在 PageCommandBar 增加当前视图切换按钮：

```tsx
secondary={[
  { label: '阅读概要', href: `/tasks/${taskId}/report` },
  { label: '完整阅读', href: `/tasks/${taskId}/report/full` },
  { label: '数据视图', href: `/tasks/${taskId}/report/data` },
  { label: '证据附录', href: `/tasks/${taskId}/report/evidence` },
  { label: CTA_COPY.regenerate, onClick: handleRegenerate, ... },
]}
```

如果 `PageCommandBar` 已支持 `to` 字段，优先使用 `to`，不要用 `href` 触发整页刷新。

---

## 10. 文案更新

修改：

```text
apps/web/src/lib/uiCopy.ts
```

新增报告视图相关文案：

```ts
export const REPORT_VIEW_COPY = {
  readerSummary: {
    label: '阅读概要',
    description: '面向人阅读的报告摘要，不直接展示原始数据。',
  },
  readerFull: {
    label: '完整阅读',
    description: '连续阅读润色后的完整报告。',
  },
  dataOverview: {
    label: '数据视图',
    description: '查看结构化草稿、章节种子、结论与证据。',
  },
  evidence: {
    label: '证据附录',
    description: '查看完整证据链和来源定位。',
  },
  structuredDraft: '结构化章节草稿',
  seedNarratives: '节点章节种子',
  seedStructuredData: '结构化数据快照',
  polishWarnings: '润色警告',
} as const
```

---

## 11. 测试计划

当前项目可能用 `apps/web/tests/*.mjs` 做轻量测试。请先查看现有 `apps/web/tests` 的风格，再新增或修改。

新增建议：

```text
apps/web/tests/report-view.test.mjs
```

测试目标：

1. `ReportPage.tsx` 包含新路由/视图模式关键词。
2. 默认 reader view 不直接渲染 `EvidenceSummary defaultExpanded`。
3. data view 能读取 `metadata.structured_markdown`。
4. section reader view 有“查看本章数据、结论与证据”的入口。
5. `SafeMarkdown` 仍用于渲染 reader markdown 和 structured markdown。
6. `types/report.ts` 包含 `ReportSectionMetadata`。
7. App 路由包含 `/report/data`、`/report/evidence`、`/sections/:sectionKey/data`。

如果测试项目使用字符串扫描，示例：

```js
import fs from 'node:fs'
import path from 'node:path'
import assert from 'node:assert/strict'

const root = process.cwd()
const reportPage = fs.readFileSync(path.join(root, 'src/pages/ReportPage.tsx'), 'utf8')
const reportTypes = fs.readFileSync(path.join(root, 'src/types/report.ts'), 'utf8')
const app = fs.readFileSync(path.join(root, 'src/App.tsx'), 'utf8')

assert.match(app, /report\/data/)
assert.match(app, /report\/evidence/)
assert.match(app, /sections\/:sectionKey\/data/)
assert.match(reportTypes, /ReportSectionMetadata/)
assert.match(reportPage, /data-overview|ReportDataOverview/)
assert.match(reportPage, /data-section|ReportSectionDataView/)
assert.match(reportPage, /evidence|ReportEvidenceView/)
assert.match(reportPage, /structured_markdown/)
assert.match(reportPage, /SafeMarkdown/)
```

### 11.1 手工验收

检查路径：

```text
/tasks/:taskId/report
/tasks/:taskId/report/full
/tasks/:taskId/report/data
/tasks/:taskId/report/evidence
/tasks/:taskId/report/sections/:sectionKey
/tasks/:taskId/report/sections/:sectionKey/data
```

手工验收标准：

- `/report` 默认是人读报告概要，不直接展开证据索引。
- `/report/full` 是完整润色报告。
- `/report/sections/:sectionKey` 默认只展示人读章节和“查看数据”入口。
- `/report/data` 展示全局数据事实层。
- `/report/sections/:sectionKey/data` 展示 structured markdown、claims、seed、metadata。
- `/report/evidence` 展示证据附录。
- pending warning 在阅读视图仍可见，但不铺满报告正文。
- SafeMarkdown 仍然用于所有 Markdown 渲染。
- 移动端不横向溢出。

---

## 12. 构建与回归命令

运行：

```bash
cd apps/web
npm run build
npm run test
npm run lint
```

如果 `npm run lint` 不存在或失败是历史问题，说明具体原因；否则必须修到通过。

---

## 13. 最终回复格式

最终回复必须包含：

1. 新增了哪些 report 视图。
2. 默认阅读视图现在隐藏了哪些数据事实层内容。
3. 数据事实层从哪里进入。
4. 哪些组件被拆分。
5. 类型和路由改了什么。
6. 测试命令和结果。
7. 明确说明：
   - 没有隐藏 pending/weak/missing，只是移动到风险提醒和数据视图。
   - 没有删除证据索引，只是移动到 evidence view。
   - SafeMarkdown 仍然使用。
   - API base URL 没有改。
   - 没有改后端 API contract。
