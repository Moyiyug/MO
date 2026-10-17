# P6-17 空态、加载态、完成态

> 对应建议 9。前置：P6-16。规模：M（1 个提交；如果测试改动多，拆成 17a 骨架屏 / 17b 完成通知与结论摘要）。

## 1. 目标
1. **加载**：报告页、进度页用"与最终布局同形"的骨架屏，而不是通用的"正在准备页面"提示；
2. **完成**：任务从执行中变为"报告草稿"时，弹出带"查看报告"按钮的提示（toast），并且（用户主动开启后）发浏览器通知；
3. **报告首屏**：在报告页头部加"三条要点 + 导出"。

## 2. 背景（已核对）
- `components/common/QueryState.tsx`：`isLoading` 时渲染 `WaitingGuide`（标题默认 `正在准备页面`），多个测试断言了这段文字（`ReportOverviewView.test.tsx` 的 `正在准备页面`），**默认行为不能变**；只能新增可选 prop。
- 骨架组件：`components/common/visual/BlueprintSkeleton.tsx`（`lines`、带装饰层），不够"同形"，所以本任务新建 `components/common/PageSkeleton.tsx`。
- 进度页：`WorkflowView.tsx` 的完成状态来自 `task.status`（`REPORT_DRAFT | REVIEW_REQUIRED | DONE` 即 `reportReady`）；已有 `toast`（`sonner`）。
- 报告头：`features/report/components/ReportArticleHeader.tsx`（已有"预计阅读 N 分钟"、`MetricChip`、结论状态块）；`ReportOverviewView.tsx` 里已有 `exportMarkdown`。
- 数据形状：`ReportSnapshot.sections[]`（`CANONICAL_REPORT_SECTION_KEYS`，第一个是 `conclusion`），`section.markdown`（含 `[E03]` 形式的引用标记，由 `reportCitations.ts` 的 `REF_PATTERN = /\[E(\d{1,3})\]/g` 处理）。**注意**：`ReportOverviewView.test.tsx` 断言 `queryByText('Claim 1')` 不在页面（论断文字被有意藏起来了），所以要点**不要**来自 `section.claims`。
- `lib/utils.ts` 有 `cn`；没有现成的 Notification 封装（已 `rg -n "Notification" src` 确认）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/components/common/PageSkeleton.tsx` | 新建 |
| `apps/web/src/components/common/PageSkeleton.test.tsx` | 新建 |
| `apps/web/src/components/common/QueryState.tsx` | 新增可选 `loadingSkeleton` |
| `apps/web/src/features/report/ReportOverviewView.tsx` | 传骨架；头部要点 |
| `apps/web/src/features/report/reportHighlights.ts` | 新建：抽要点的纯函数 |
| `apps/web/src/features/report/reportHighlights.test.ts` | 新建 |
| `apps/web/src/features/report/components/ReportArticleHeader.tsx` | 显示要点 |
| `apps/web/src/features/tasks/useReportReadyNotice.ts` | 新建 |
| `apps/web/src/features/tasks/useReportReadyNotice.test.tsx` | 新建 |
| `apps/web/src/features/workflow/WorkflowView.tsx` | 挂 hook、"完成时通知我"按钮 |
| `apps/web/src/index.css` | `.mo-skeleton*` |

## 4. 步骤
1. `PageSkeleton.tsx`：
```tsx
export type PageSkeletonVariant = 'report' | 'timeline'
export function PageSkeleton({ variant }: { variant: PageSkeletonVariant })
```
   - 外层 `<div role="status" aria-live="polite" className="mo-skeleton mo-skeleton--{variant}">`，里面 `<span className="sr-only">正在加载</span>`。
   - `report`：三列（左目录 6 条短条、中间 1 个标题条 + 8 条正文条、右栏 1 张卡），复用 `.mo-report-reader-layout` 的网格；`timeline`：5 行（圆点 + 两条条纹）。
   - 条纹用 `<i className="mo-skeleton-bar" style={{ width: '…%' }} />`；动画 `@keyframes mo-skeleton-shimmer`（背景位移），并在 `@media (prefers-reduced-motion: reduce)` 里关闭动画。
2. `QueryState.tsx`：`QueryStateProps` 加 `loadingSkeleton?: ReactNode`；`if (isLoading) { if (loadingSkeleton) return <>{loadingSkeleton}</>; …原逻辑… }`。
3. `ReportOverviewView.tsx` 给 `QueryState` 传 `loadingSkeleton={<PageSkeleton variant="report" />}`。**注意：**`ReportOverviewView.test.tsx` 里 `正在准备页面` 的断言会失败，改成 `screen.getByText('正在加载')`（sr-only 文案）；这是本任务**唯一允许**改的既有断言。`WorkflowView` 同理传 `variant="timeline"`（先 `rg -n "正在准备页面|正在加载工作区" src --glob '*.test.*'` 确认需要改哪些）。
4. `reportHighlights.ts`：
```ts
export function reportHighlights(snapshot: Pick<ReportSnapshot, 'sections'>, max = 3): string[]
```
   规则：取 `key === 'conclusion'` 的章节；`markdown` 先去掉开头 `## 标题` 行与 `[E\d+]`、`**`、行内反引号；若存在以 `- ` / `* ` / `1. ` 开头的列表行，取前 `max` 条（去掉前缀）；否则按 `。！？.!?` 切句，取前 `max` 个非空句；每条截断 80 字加 `…`；没有该章节或没有内容返回 `[]`。
   > **不确定**：结论章实际是列表还是段落取决于后端模板，先按上面两种兜底；做完用真实任务看效果，不理想就只改这个纯函数。
5. `ReportArticleHeader.tsx`：新增可选 prop `highlights?: string[]` 与 `onExport?: () => void`、`exporting?: boolean`；`highlights` 非空时在结论状态块前渲染：
```tsx
<section className="mo-report-highlights" aria-label="三条要点"><h2>先看三条</h2><ol>{highlights.map(...)}</ol>{onExport && <Button variant="outline" size="sm" disabled={exporting} onClick={onExport}>导出 Markdown</Button>}</section>
```
   **注意**：页面顶部已有 `.mo-report-export-top` 的"导出 Markdown"按钮和 `ReportConfirmBar` 里的"导出 Markdown"（`aria-label="导出 Markdown"`），多个同名按钮会让测试里的 `getByRole('button', { name: '导出 Markdown' })` 失败。所以头部这个按钮的 `aria-label` 写成 `导出本报告（Markdown）`，可见文字不变。`ReportOverviewView.tsx` 传 `highlights={reportHighlights(snapshot)}`、`onExport={() => void exportMarkdown()}`、`exporting={exporting}`。
6. `useReportReadyNotice.ts`：
```ts
export function useReportReadyNotice(taskId: string, status: TaskStatus | undefined, reportPath: string): void
```
   - `useRef<TaskStatus|undefined>` 记住上一个状态；当 `prev` 是 `EXECUTING` 且当前是 `REPORT_DRAFT` 时触发一次（页面刷新后 `prev` 为空，不会误触发）。
   - 触发：`toast.success('报告草稿已生成', { description: '可以开始阅读了', action: { label: '查看报告', onClick: () => navigate(reportPath) } })`（`useNavigate`）。
   - 浏览器通知：仅当 `typeof Notification !== 'undefined' && Notification.permission === 'granted'` 时 `new Notification('MO：报告草稿已生成', { body: '回到页面查看报告' })`；**绝不主动请求权限**。
   - 导出 `requestReportNotifyPermission(): Promise<NotificationPermission | 'unsupported'>`，由按钮点击（用户手势）调用。
7. `WorkflowView.tsx`：调用 `useReportReadyNotice(taskId, task?.status, reportPath)`（注意 hook 必须在 `QueryState` 之前、不在条件里）；执行中且 `Notification.permission === 'default'` 时，在 `MetricChip` 行旁显示一个文字按钮 `完成时通知我`，点击调用 `requestReportNotifyPermission()`。
8. 测试：
   - `PageSkeleton.test.tsx`：两个 variant 都有 `role="status"` 与 `正在加载`；`report` 变体有 3 个区块。
   - `reportHighlights.test.ts`：列表型 → 取前 3 条并去掉前缀与 `[E01]`；段落型按句切；超长截断；无结论章 → `[]`。
   - `useReportReadyNotice.test.tsx`（用 `renderHook` + `MemoryRouter` wrapper，`vi.mock('sonner')`）：`EXECUTING → REPORT_DRAFT` 调用一次 `toast.success`；首次渲染就是 `REPORT_DRAFT` 不触发；`Notification.permission !== 'granted'` 时不创建 `Notification`（`vi.stubGlobal('Notification', ...)`）。
   - `ReportOverviewView.test.tsx`：构造 `conclusion` 章节 markdown 为 `- 要点一\n- 要点二\n- 要点三`，断言出现 `先看三条` 与三条文字。

## 5. 不要碰
`QueryState` 的默认加载文案与其它 prop；`sonner` 配置；后端；不要在页面加载时自动弹出通知权限请求。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/components/common src/features/report src/features/tasks src/features/workflow
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/components/common src/features/report src/features/tasks src/features/workflow
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
```
手动：
- [ ] 刷新报告页：先看到与最终布局一致的骨架（三栏），再变成内容；没有"正在加载工作区"闪一下。
- [ ] 执行中点"完成时通知我"，浏览器弹权限请求；任务完成时弹 toast（带"查看报告"），授权了还有系统通知。
- [ ] 报告页头部有"先看三条"和导出按钮；条目内容读得通顺（不理想记录下来，改 `reportHighlights`）。

## 7. 验收
§6 通过；被改动的既有断言只有 `正在准备页面`（报告页/进度页）相关的几条。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-17：按 docs/maintenance/refactor-tasks/P6-17-empty-loading-done-states.md 增加页面骨架、完成通知与报告要点。只跑 §6。提交 "P6-17: page skeletons, report-ready notice and report highlights".
```
