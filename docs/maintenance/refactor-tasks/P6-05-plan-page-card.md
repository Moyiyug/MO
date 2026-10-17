# P6-05 计划页（2/2）：一张计划卡 + 一个主按钮

> 对应建议 1。前置：P6-04。规模：M（1 个提交）。**本任务结束时跑一次前端全套（阶段 A 结束）。**

## 1. 目标
计划页只显示：
1. 顶部一句话目标（`plan.task_summary`）；
2. 计划卡：4–6 行可折叠的步骤；
3. 待办行（P6-04 的三行，点击就地展开，不跳标签）；
4. 底部固定一个大按钮：当前该做的事（来自 `derivePlanReadiness().primaryAction`）。
去掉：`SectionTabs`、`PlanReadiness` 四宫格、`StatusGuide` 黄色大提示条。权重放进"高级设置"（即 `weights` 待办行）。

## 2. 背景（已核对）
- `PlanReviewView.tsx`（438 行）现有：`activeSection` state（`'clarifications'|'repositories'|'steps'|'weights'`）、`primaryAction` 的 switch、`approve/confirmRepositories/sendClarifications` 等处理函数、两个 `Dialog`（批准、重规划）、右侧 `<aside>`（已确认上下文/未知项/风险摘要/重新生成/请求重规划）。
- 澄清下拉框的 JSX 在 `activeSection === 'clarifications'` 分支里（含 `clarification-wait-note` 的 `data-testid`），要原样搬进新待办行的展开内容里。
- `RepoCandidatePanel`、`PlanStepList`、`RubricEditor` 保持原样复用。
- `Button` 在 `components/ui/button.tsx`，`size` 取值请先 `rg -n "size:" components/ui/button.tsx` 确认有哪些（不要凭记忆）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/plan/PlanReviewView.tsx` | 用待办行和计划卡替换标签页与提示条 |
| `apps/web/src/features/plan/components/PlanCard.tsx` | 新建：目标 + 步骤折叠列表 + 主按钮 |
| `apps/web/src/features/plan/components/PlanCard.test.tsx` | 新建 |
| `apps/web/src/features/plan/PlanReviewView.test.tsx` | 新建（目前没有该文件） |
| `apps/web/src/index.css` | 加 `.mo-plan-card`、`.mo-plan-primary` |

## 4. 步骤
1. 新建 `PlanCard.tsx`：
```tsx
interface PlanCardProps {
  summary: string                      // plan.task_summary
  steps: PlanStep[]
  disabledStepIds: Set<string>
  editable: boolean
  onToggleStep: (stepId: string) => void
  blocker: string | null               // derivePlanReadiness().blocker
  primary?: { label: string; onClick?: () => void; href?: string; disabled?: boolean }
  statusBadge: ReactNode               // <TaskStatusBadge .../>
  children: ReactNode                  // 待办行放这里
}
```
   结构：`<section className="mo-plan-card">` →（`h1`：`审阅调研计划`，旁边 statusBadge）→ 目标段 `<p className="mo-reading">`（`summary`）→ `children`（待办行）→ 步骤 `<details>`（summary 文案 `计划步骤（共 N 步，默认折叠）`，内容复用 `PlanStepList`）→ 底部 `<footer className="mo-plan-primary">`：`blocker` 为 `p.text-sm`，主按钮 `Button` 用大号（`size="lg"` 若不存在则 `className="h-11 px-6 text-base"`）。`href` 存在时用 `Button asChild` + `Link`。
2. `index.css`：
```css
  .mo-plan-card { max-width: 46rem; margin: 0 auto; }
  .mo-plan-card h1 { font-size: var(--mo-text-xl); font-weight: 650; }
  .mo-plan-primary { position: sticky; bottom: 0; z-index: 10; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--mo-space-3); margin-top: var(--mo-space-6); padding: var(--mo-space-4); border-top: var(--mo-card-border); background: var(--mo-paper-strong); }
```
3. `PlanReviewView.tsx`：
   a. 删除 `SectionTabs`、`PlanReadiness`、`StatusGuide` 的 import 与使用（`TaskStatusBadge` 保留，传给 `PlanCard`）。
   b. 把 `activeSection` 改名为 `openTodo`，类型 `PlanTodoId | null`，初始值 `null`；`primaryAction` switch 里所有 `setActiveSection('x')` 改为 `setOpenTodo('x')`（`'steps'` 的地方已经没有，删掉）。`confirmRepositories` 和 `sendClarifications` 里的 `setActiveSection('repositories' / 'clarifications')` 同样替换。
   c. 用 `buildPlanTodos({ questionCount: plan.clarifying_questions.length, missingRequiredClarifications: missingClarifications.length, persistedRepoCount: task.repo_urls.length, locallySelectedRepoCount: selectedRepoUrls.length, candidateCount: candidates.length, rubricValid: isRubricValid(rubricWeights) })` 得到 todos。
   d. 渲染 `PlanCard`，里面 `todos.map(...)` 渲染 `PlanTodoRow`：`open={openTodo === todo.id}`，点击切换；`clarifications` 行的 children 是原来的澄清块（去掉里面的 `<h2>澄清问题</h2>`），`repositories` 行是 `RepoCandidatePanel`（props 不变），`weights` 行是 `RubricEditor`（props 不变）。
   e. 首次进入时，第一个 `state==='todo'` 的待办自动展开：`useEffect`，仅在 `plan?.id` 变化时执行一次，用 `useRef` 记录已执行过，**不要**在用户折叠后再次展开。
   f. 主按钮：`primary={primaryAction}`；`blocker={readiness?.blocker ?? null}`。批准按钮仍打开原来的批准 `Dialog`，两个 `Dialog` 原样保留。
   g. 右侧 `<aside>`（已确认上下文等）改为页面底部 `<details className="mo-plan-card">`，summary 文案 `背景、未知项与风险`；两个按钮（重新生成、请求重规划）放进去，原有处理函数不变。
   h. `grid xl:grid-cols-[minmax(0,1fr)_18rem]` 去掉，整页单列。
4. 测试：
   - `PlanCard.test.tsx`：步骤区默认折叠；`primary.disabled` 时按钮 disabled；`href` 时渲染为链接；`blocker` 文案出现。
   - `PlanReviewView.test.tsx`（用 `renderWithProviders` + `MemoryRouter`，mock `@/api/tasks`、`@/api/repoDiscovery` 的 hooks，写法参考 `features/workflow/WorkflowView.test.tsx` 顶部的 `vi.mock`）：
     a. 状态 `WAITING_USER_CLARIFICATION` 且有必答题 → 主按钮文案 `回答澄清问题`，点击后澄清待办展开（出现下拉框）；
     b. 计划生成中（`TaskStatus 'PLANNING'`）→ 澄清下拉框 **不是 disabled**，且出现 `clarification-wait-note`；
     c. `WAITING_USER_APPROVAL` 且条件齐全 → 主按钮文案为 `CTA_COPY.approve`，点击打开批准对话框；
     d. 页面里不再有 `role="tablist"`。

## 5. 不要碰
`derivePlanReadiness`、`planDraftStore`、API hooks、`RepoCandidatePanel`/`RubricEditor`/`PlanStepList` 内部。不要删除批准/重规划对话框。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/plan src/components/common/StatusGuide.test.tsx src/app/router.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/plan
```
**阶段 A 结束，额外跑全套：**
```bash
npm run test:unit && npm run test:contracts && npm run lint && npm run build
```
手动（`npm run dev` + 本地后端，或用测试夹具）：
- [ ] 计划页只有一张卡 + 待办行 + 底部大按钮，没有标签页。
- [ ] 计划还在生成时可以选澄清答案。
- [ ] 点"回答澄清问题"展开澄清；回答完按钮变成下一步。
- [ ] 步骤列表默认折叠，展开后可以启用/停用（仅在待批准状态）。

## 7. 验收
§6 全部通过（含全套）；`rg -n "SectionTabs|PlanReadiness|StatusGuide" src/features/plan/PlanReviewView.tsx` 无结果。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-05：按 docs/maintenance/refactor-tasks/P6-05-plan-page-card.md 把计划页改成计划卡 + 待办行 + 主按钮，新增 PlanCard 与两个测试文件。跑 §6（含阶段 A 全套）。提交 "P6-05: plan page as one card with inline todos and a single primary action".
```
