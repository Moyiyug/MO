# P6-16 导航合并（2/2）：左侧阶段栏改为 计划 / 进度 / 报告 / 依据

> 对应建议 10。前置：P6-15。规模：M（1 个提交，主要是改测试）。

## 1. 目标
1. `TaskStageRail` 从 6 项收成 4 项：计划、进度、报告、依据（"工作流"改名"进度"，路由仍是 `/workflow`；"依据"指向 `/basis`）。
2. 当前 URL 在 `/artifacts`、`/evidence`、`/comparison`、`/basis` 任一页时，"依据"高亮。
3. 字号放大到 `--mo-text-base`，已完成步骤带对勾图标。

## 2. 背景（已核对）
- `features/tasks/taskStageState.ts`：`TaskStageId`（6 个）、`TASK_STAGES`（6 项含 label：计划/工作流/科研产物/证据/对比/报告）、`TaskStageAvailability { artifacts, evidence, comparison, report }`、`getTaskStageState(task, availability, currentPathname?)`：用 `getTaskPrimaryRoute(task)` 找 `activeIndex`，用 `currentPathname` 找 `viewedIndex`（`pathname === href || startsWith(href + '/')`），`blocked` 仅 plan 项；`gatedByPlan = activeIndex === 0 && index > activeIndex`。
- `app/taskPrimaryRoute.ts`：只会返回 `plan|workflow|report` 三种路径（**不要改**）。
- `app/layouts/TaskLayout.tsx`：`getDefaultAvailability(task)` 在报告阶段后返回 `artifacts/evidence/comparison/report: reportAvailable`；`TaskLayout` 把 `getTaskStageState(task, availability ?? default, pathname)` 传给 `TaskStageRail`。`TaskLayout.test.tsx` 用 `TaskLayout.tsx?raw` 断言：用了 `useLocation`、**不得**出现字符串 `'/tasks/` 之类手写前缀。
- 现有测试：`features/tasks/taskStageState.test.ts`（断言 6 项顺序、href、progress）、`app/layouts/TaskLayout.test.tsx`（断言 `工作流，当前阶段`、`科研产物` 被禁用、阶段栏 aria-label `任务阶段`）。`rg -n "科研产物|工作流" src --glob '*.test.*'` 确认全部受影响的断言。
- `features/tasks/components/TaskStageRail.tsx`：每项 `aria-label={`${stage.label}，${progressLabel[stage.progress]}${stage.blocked ? '，等待确认' : ''}`}`，`progressLabel` = 已完成/当前阶段/后续阶段/暂不可用；CSS 类 `mo-task-stage-*`（`index.css` 约 379–500 行）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/tasks/taskStageState.ts` | 4 项、`basis` 合并 |
| `apps/web/src/features/tasks/taskStageState.test.ts` | 按新结构重写断言 |
| `apps/web/src/features/tasks/components/TaskStageRail.tsx` | 对勾图标 |
| `apps/web/src/app/layouts/TaskLayout.test.tsx` | 更新文案断言 |
| `apps/web/src/index.css` | 字号 |

## 4. 步骤
1. `taskStageState.ts`：
   - `TaskStageId = 'plan' | 'workflow' | 'report' | 'basis'`。
   - `TASK_STAGES = [{id:'plan',label:'计划'},{id:'workflow',label:'进度'},{id:'report',label:'报告'},{id:'basis',label:'依据'}]`。
   - 新增常量 `BASIS_PATHS = ['basis', 'artifacts', 'evidence', 'comparison'] as const`。
   - `isResourceAvailable(id, availability)`：`plan/workflow` → true；`report` → `availability.report`；`basis` → `availability.evidence || availability.comparison || availability.artifacts`。
   - `viewedIndex`：对 `basis` 项，`BASIS_PATHS.some(seg => matches(routePaths.tasks.section(task.task_id, seg)))`（`matches` = 相等或 `startsWith(href + '/')`）；其它项保持原逻辑。**路径一律用 `routePaths.tasks.section(...)` 生成。**
   - `activeIndex`：仍由 `getTaskPrimaryRoute(task)` 与每项 `href` 比较得到；`basis` 的 href 是 `/basis`，永远不会等于 primary route，所以 `activeIndex` 只会是 0/1/2，符合预期。
   - `TaskStageAvailability` 接口**保持不变**（不要改 `TaskLayout.getDefaultAvailability`）。
2. `TaskStageRail.tsx`：`stage.progress === 'completed'` 时在编号前渲染 `<CheckCircle2 aria-hidden className="h-4 w-4 text-emerald-600" />` 取代数字（`lucide-react`）；`aria-label` 逻辑不变。
3. `index.css`：`.mo-task-stage-link { font-size: var(--mo-text-base) }`（在现有规则里加属性，不要新开规则）；`.mo-task-stage-status` 字号 `var(--mo-text-xs)`。
4. 更新 `taskStageState.test.ts`：
   - 顺序断言改为 `['plan','workflow','report','basis']`，href 为 `routePaths.tasks.section('task/1', id)` 的结果（`/tasks/task%2F1/plan` 等）。
   - 新增：`currentPathname` 为 `/tasks/task%2F1/evidence` / `/comparison` / `/artifacts` / `/basis` 时，`basis` 项 `active === true`，其余为 false。
   - 新增：任务状态 `PLANNING` 时 `report`、`basis` 都 `available === false`（被计划阶段拦住）；`DONE` 且 availability 全 true 时 4 项都 available。
   - 原来的 `blocked`（仅 plan 项，`WAITING_USER_CLARIFICATION`/`WAITING_USER_APPROVAL` 且 `blocking.kind !== 'report_recovery'`）用例保留。
5. 更新 `TaskLayout.test.tsx`：把 `工作流，当前阶段` 改为 `进度，当前阶段`；`科研产物` 禁用的断言改为 `依据` 禁用（`within(stageRail).getByText('依据').closest('[aria-disabled="true"]')`）；`getByRole('link', { name: /工作流/ })` 同步改为 `/进度/`。**不要改 `?raw` 源码断言。**
6. 全局检查：`rg -n "'artifacts'|'evidence'|'comparison'" src/features/tasks src/app/layouts` 里如果还有对已删除阶段 id 的类型引用（编译会报），逐个修；`rg -n "TaskStageId" src` 看其它使用方。

## 5. 不要碰
`taskPrimaryRoute.ts`、`routePaths.ts`、旧路由、`routeLoaders.ts`；不要把阶段栏文案写到 `TaskLayout.tsx` 里（它被 `?raw` 测试检查）。

## 6. 本地验证
```bash
cd apps/web
npx vitest run src/features/tasks src/app src/features/basis
npx tsc -p tsconfig.app.json --noEmit
npx eslint src/features/tasks src/app/layouts
node --test tests/ornament-contract.test.mjs tests/visual-ornament-contract.test.mjs
```
手动：
- [ ] 任务页左侧只有 4 项：计划/进度/报告/依据；已完成的项是绿色对勾。
- [ ] 在证据页、对比页、产物页时，"依据"高亮；点"依据"到 `/basis`。
- [ ] 报告未生成时，"报告"和"依据"是灰色不可点。

## 7. 验收
§6 通过；`rg -n "科研产物" src/features/tasks src/app/layouts` 无结果（标签只保留在 `BasisView`）。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-16：按 docs/maintenance/refactor-tasks/P6-16-stage-rail-four-steps.md 把阶段栏改成 计划/进度/报告/依据，并更新相关测试。只跑 §6。提交 "P6-16: four-step task navigation".
```
