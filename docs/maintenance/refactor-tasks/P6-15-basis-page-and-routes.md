# P6-15 导航合并（1/2）：新增"依据"页，把证据 / 对比 / 科研产物收进去

> 对应建议 10。前置：P6-14。规模：M（1 个提交）。
> **不删除旧路由、不改任何旧链接。** 本任务只新增 `basis` 路由，让它作为"依据"的落地页；旧的 `/evidence`、`/comparison`、`/artifacts` 地址继续可用（很多代码和测试里的链接指向它们）。

## 1. 目标
新增 `/tasks/:taskId/basis`：一个带三个标签的页面（证据｜对比｜科研产物），内容直接复用现有三个视图；标签用 `?tab=evidence|comparison|artifacts` 记住，默认 `evidence`。

## 2. 背景（已核对）
- 路由：`app/router.tsx` 里 `:taskId` 子路由已有 `plan, workflow, artifacts, evidence, comparison, report, report/:sectionKey` 与若干 `report/*` 旧地址重定向；每个页面是 `lazy: lazyTaskXxxRoute`，对应 `app/routes/TaskXxxRoute.tsx`（例如 `TaskEvidenceRoute` 取 `useParams().taskId` 后渲染 `<EvidenceView taskId />`）。
- `app/routePaths.ts`：`TaskSectionKey = 'plan'|'workflow'|'artifacts'|'evidence'|'comparison'|'report'`，`routePaths.tasks.section(taskId, section)`。
- 三个视图：`features/evidence/EvidenceView.tsx`（`{taskId}`）、`features/comparison/ComparisonView.tsx`（`{taskId}`）、`features/research-artifacts/ResearchArtifactsView.tsx`（先 `rg -n "export function ResearchArtifactsView" src/features/research-artifacts` 确认 props）。
- 证据页读取 URL 参数（`parseEvidenceRouteState(searchParams)`：`evidence, claim, relationship, reportVersion, section`），所以 basis 页的 `?tab=` 参数**不能**与它们冲突：用 `tab` 这个键，其它键原样透传给内部视图（内部视图自己读 `useSearchParams`，同一个 URL，天然可用）。
- 标签组件：`components/common/SectionTabs.tsx`（`tabs: {id,label,count?}[]`、`activeTab`、`onTabChange`）。
- `routePaths.test.ts`、`router.test.tsx` 现有；新增路径需要补测试。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/app/routePaths.ts` | `TaskSectionKey` 加 `'basis'` |
| `apps/web/src/app/routePaths.test.ts` | 加断言 |
| `apps/web/src/features/basis/BasisView.tsx` | 新建 |
| `apps/web/src/features/basis/BasisView.test.tsx` | 新建 |
| `apps/web/src/app/routes/TaskBasisRoute.tsx` | 新建 |
| `apps/web/src/app/router.tsx` | 加 `basis` 路由（lazy） |
| `apps/web/src/app/router.test.tsx` | 加断言 |

## 4. 步骤（提交 1）
1. `routePaths.ts`：`TaskSectionKey` 联合类型末尾加 `| 'basis'`。**不要**改 `routePaths.tasks.section` 的实现。
2. `BasisView.tsx`：
```tsx
export type BasisTab = 'evidence' | 'comparison' | 'artifacts'
export const BASIS_TABS: Array<{ id: BasisTab; label: string }> = [
  { id: 'evidence', label: '证据' },
  { id: 'comparison', label: '对比' },
  { id: 'artifacts', label: '科研产物' },
]
export function parseBasisTab(value: string | null): BasisTab   // 非法/空 → 'evidence'
export function BasisView({ taskId }: { taskId: string })
```
   - `const [params, setParams] = useSearchParams()`；`tab = parseBasisTab(params.get('tab'))`。
   - 标签点击：`setParams(prev => { const next = new URLSearchParams(prev); next.set('tab', id); return next }, { replace: true })`（保留其它参数）。
   - 渲染：`<div className="mo-page-shell"><header><h1 className="text-xl font-semibold">依据</h1><p className="text-sm text-[var(--mo-ink-muted)]">报告里每个说法背后的证据、方案对比和中间产物。</p></header><SectionTabs .../>{tab === 'evidence' && <EvidenceView taskId={taskId} />}{tab === 'comparison' && <ComparisonView taskId={taskId} />}{tab === 'artifacts' && <ResearchArtifactsView ... />}</div>`。
   - 内部三个视图各自有 `mo-page-shell` 外壳，会出现双层外壳；给 `BasisView` 外层**不要**加 `mo-page-shell`，改用普通 `div className="min-w-0"`，标题区加 `className="mx-auto max-w-7xl px-0 pt-6"`。
3. `TaskBasisRoute.tsx`：照 `TaskEvidenceRoute.tsx` 写：取 `taskId`，缺失抛 404 Response，渲染 `<BasisView taskId={taskId} />`。
4. `router.tsx`：照 `lazyTaskEvidenceRoute` 写 `const lazyTaskBasisRoute = async () => ({ Component: (await import('./routes/TaskBasisRoute')).TaskBasisRoute })`，并在 `children` 里 `{ path: 'basis', lazy: lazyTaskBasisRoute }`（放在 `comparison` 之后）。
5. 测试：
   - `routePaths.test.ts`：`routePaths.tasks.section('t/1', 'basis') === '/tasks/t%2F1/basis'`。
   - `router.test.tsx`：先看现有用例如何断言路由表（`rg -n "evidence" src/app/router.test.tsx`），照样加一条 `basis` 存在。
   - `BasisView.test.tsx`（mock 三个子视图：`vi.mock('@/features/evidence/EvidenceView', () => ({ EvidenceView: () => <p>EVIDENCE</p> }))`，另两个同理）：默认显示证据；`?tab=comparison` 显示对比；非法 tab 回退证据；点"科研产物"后 URL 带 `tab=artifacts` 且保留已有的 `claim=c1` 参数。

## 5. 不要碰
`EvidenceView`、`ComparisonView`、`ResearchArtifactsView` 内部；旧路由与重定向；`taskStageState.ts`（下个任务）；不要把旧路由改成重定向（会破坏 `reportEvidencePath` 生成的链接和多个测试）。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/basis src/app/routePaths.test.ts src/app/router.test.tsx src/app/taskPrimaryRoute.test.ts
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/basis src/app
```
手动：
- [ ] 浏览器访问 `/tasks/<id>/basis`，看到三个标签；切换标签时 URL 的 `tab` 变化。
- [ ] `/tasks/<id>/evidence?evidence=...`（旧地址）仍然能打开证据页。

## 7. 验收
§6 通过；旧路由行为不变（`router.test.tsx` 旧用例未改）。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-15：按 docs/maintenance/refactor-tasks/P6-15-basis-page-and-routes.md 新增 basis 路由与 BasisView（三个标签复用现有视图）。不要改旧路由。只跑 §6。提交 "P6-15: add basis page grouping evidence, comparison and artifacts".
```
