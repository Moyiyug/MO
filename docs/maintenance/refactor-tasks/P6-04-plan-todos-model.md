# P6-04 计划页（1/2）：待办模型与待办行组件

> 对应建议 1。前置：P6-03。规模：S（1 个提交）。
> **只新增纯函数和两个新组件，不改 `PlanReviewView.tsx`**（下一任务 P6-05 才接入）。

## 1. 目标
把"还差什么才能开始调研"做成一个有序的待办列表：澄清问题 → 调研仓库 → 评分权重（高级）。每条待办有状态（待处理/已完成/可选）、一句话说明、点一下就地展开的内容槽。

## 2. 背景（已核对）
- 现状：`features/plan/PlanReviewView.tsx` 用 `SectionTabs`（`clarifications | repositories | steps | weights`）切换四块内容，`PlanReadiness` 显示四宫格检查，`StatusGuide` 显示黄色提示条和主按钮。
- 已有可复用的判定：`features/plan/planReadiness.ts` 的 `derivePlanReadiness(...)` 返回 `{ blocker, primaryAction }`，`primaryAction` 取值 `confirm_repositories | answer_clarifications | fix_rubric | approve_plan | open_workflow | null`。**本任务不改它。**
- 澄清/仓库/权重的数据与校验已在 `PlanReviewView` 里：`missingClarifications`、`selectedRepoUrls`、`isRubricValid(rubricWeights)`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/plan/planTodos.ts` | 新建：纯函数 `buildPlanTodos` |
| `apps/web/src/features/plan/planTodos.test.ts` | 新建 |
| `apps/web/src/features/plan/components/PlanTodoRow.tsx` | 新建：一行待办（可展开） |
| `apps/web/src/features/plan/components/PlanTodoRow.test.tsx` | 新建 |

## 4. 步骤（提交 1）
1. `planTodos.ts`：
```ts
export type PlanTodoId = 'clarifications' | 'repositories' | 'weights'
export type PlanTodoState = 'todo' | 'done' | 'optional'
export interface PlanTodo {
  id: PlanTodoId
  title: string        // 例："回答澄清问题"
  summary: string      // 例："还有 2 个必答问题"
  state: PlanTodoState
  required: boolean
}
export interface PlanTodoInput {
  questionCount: number
  missingRequiredClarifications: number
  persistedRepoCount: number
  locallySelectedRepoCount: number
  candidateCount: number
  rubricValid: boolean
}
export function buildPlanTodos(input: PlanTodoInput): PlanTodo[]
```
规则（按这个顺序返回，**永远返回 3 项**；没有澄清问题时第一项也返回，state 为 `done`，summary 为"没有需要回答的问题"）：
- `clarifications`：`questionCount === 0` → done；`missing > 0` → todo，summary `还有 ${missing} 个必答问题`；否则 done，summary `已回答`。`required: true`。
- `repositories`：`persistedRepoCount > 0` → done，summary `已确认 ${persistedRepoCount} 个仓库`；否则 todo，summary `locallySelected > 0 ? '已选 N 个，点击确认' : candidateCount > 0 ? '从 N 个候选里选 1–5 个' : '没有候选仓库，请回到上一步粘贴链接'`。`required: true`。
- `weights`：`rubricValid` → optional，summary `使用默认权重，可在高级设置里调整`；否则 todo，summary `权重之和必须等于 1.00`。`required: false`，但不合法时 `state: 'todo'`。
2. `PlanTodoRow.tsx`：
```tsx
interface PlanTodoRowProps {
  todo: PlanTodo
  open: boolean
  onToggle: () => void
  children: ReactNode   // 展开内容
}
```
   - 外层 `<section className="mo-plan-todo" data-state={todo.state}>`。
   - 头部是一个 `<button type="button" aria-expanded={open} aria-controls={`todo-${todo.id}`}>`，左边图标（done → `CheckCircle2` 绿；todo → `Circle` 琥珀；optional → `Circle` 灰，均来自 `lucide-react`），中间标题（`text-base font-medium`）与说明（`text-sm text-[var(--mo-ink-muted)]`），右边 `ChevronDown`（open 时旋转 180°，`transition-transform`）。
   - 内容区 `<div id={`todo-${todo.id}`} hidden={!open} className="mo-plan-todo-body">{children}</div>`。
   - `done` 默认不展开由调用方控制，组件本身不管。
3. `src/index.css` 的 `@layer components` 末尾加：
```css
  .mo-plan-todo { border: var(--mo-card-border); border-radius: var(--mo-card-radius); background: var(--mo-paper-strong); }
  .mo-plan-todo + .mo-plan-todo { margin-top: var(--mo-space-3); }
  .mo-plan-todo[data-state='todo'] { border-color: var(--mo-amber-line); background: var(--mo-amber-bg); }
  .mo-plan-todo > button { display: flex; width: 100%; align-items: center; gap: var(--mo-space-3); padding: var(--mo-space-4); text-align: left; }
  .mo-plan-todo-body { padding: 0 var(--mo-space-4) var(--mo-space-4); }
```
4. 测试 `planTodos.test.ts`（每条一个 `it`）：无问题→done；缺 2 个必答→todo 且 summary 含 `2`；已写回 1 仓库→done；未写回但本地选 2 个→summary 含 `已选 2 个`；权重不合法→todo；返回长度恒为 3、顺序固定。
   `PlanTodoRow.test.tsx`：渲染 `open=false` 时内容 `hidden`；点击头部调用 `onToggle`；`aria-expanded` 随 `open` 变化；`data-state` 反映 state。

## 5. 不要碰
`PlanReviewView.tsx`、`planReadiness.ts`、`PlanReadiness.tsx`、`RepoCandidatePanel.tsx`、`RubricEditor.tsx`、`planDraftStore.ts`。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/plan/planTodos.test.ts src/features/plan/components/PlanTodoRow.test.tsx src/features/plan/PlanReadiness.test.tsx
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/plan
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
```

## 7. 验收
§6 通过；新增文件都被测试覆盖；`git diff --stat` 里没有 `PlanReviewView.tsx`。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-04：按 docs/maintenance/refactor-tasks/P6-04-plan-todos-model.md 新增 planTodos.ts、PlanTodoRow.tsx 及测试和少量 css。不要改 PlanReviewView。只跑 §6。提交 "P6-04: plan todo model and expandable todo row".
```
