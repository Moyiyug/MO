# P4-13 机制解读前端：类型、章节骨架与流程图（@xyflow/react）

> 对应：设计 §9。前置：P4-12。规模：M（2 个提交：1 类型与骨架，2 流程图）。

## 1. 目标
1. 在 `types/reportV3.ts` 中加入 `MechanismExplainer` 及其子类型，与后端的 `models/mechanism.py` 一一对应。
2. 新建 `features/report/mechanism/MechanismChapter.tsx`：章节头、图例、阶段 Tab、仓库栏，插入在 `ReportArticle` 的第 3 章之后。
3. 新建 `MechanismFlow.tsx`：用 `@xyflow/react` 画单条路径的流程图，点击节点时滚动到对应的步骤卡。

## 2. 背景
- 报告页面是 `features/report/components/ReportArticle.tsx`，用 `sections.map(...)` 渲染各章，每章的 id 是 `report-section-${key}`。
- `@xyflow/react` 的用法可以参考 `features/workflow/buildGraph.ts` 和 `StepNode.tsx`。
- 样式：`src/index.css` 里有 `mo-report-*` 类和 Tailwind 4 的设计变量（`--color-primary/muted/accent/...`）。**不引入新的 UI 库。**
- 页面上不渲染 mermaid，`SafeMarkdown` 的占位逻辑保持不变（设计 §9）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/types/reportV3.ts` | 加类型；`ReportSnapshot` 加 `mechanism?: MechanismExplainer \| null` |
| `apps/web/src/features/report/mechanism/MechanismChapter.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/MechanismFlow.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/mechanismModel.ts` | 新建：纯函数（构建节点和边、阶段分组、状态文案） |
| `apps/web/src/features/report/mechanism/mechanismModel.test.ts` | 新建 |
| `apps/web/src/features/report/mechanism/MechanismChapter.test.tsx` | 新建 |
| `apps/web/src/features/report/components/ReportArticle.tsx` | 在 index===2 那一章之后渲染 `<MechanismChapter>`（snapshot.mechanism 有 repos 时） |
| `apps/web/src/features/report/components/ReportSectionNav.tsx` | 在第 3 项之后插入导航项"它内部怎么运作"，锚点 `report-section-mechanism` |
| `apps/web/src/index.css` | 新增 `mo-mech-*` 样式（见 §4） |

## 4. 步骤

### 提交 1：类型 + 骨架
```ts
export type MechanismPhase = 'build' | 'query' | 'train' | 'predict' | 'persist' | 'other'
export type MechanismStepStatus = 'confirmed' | 'unconfirmed' | 'template'
export interface CodeLocation { path: string; start_line: number; end_line: number; symbol: string | null; language: string }
export interface MechanismStep { step_id: string; order: number; phase: MechanismPhase; title: string; what: string;
  inputs: string[]; outputs: string[]; why: string; params: string[]; locations: CodeLocation[]; evidence_ids: string[];
  status: MechanismStepStatus; note: string | null }
// MechanismEdge / UncoveredItem / MechanismPath / ParamCard / Highlight / Misconception / Coverage / RepoMechanism /
// PhaseAlignment / MechanismExplainer —— 字段与 models/mechanism.py 完全一致
```
`mechanismModel.ts`：
```ts
export const PHASE_LABEL: Record<MechanismPhase, string> = { build: '建索引', query: '查询', train: '训练', predict: '预测', persist: '持久化', other: '其他' }
export const STATUS_LABEL = { confirmed: '已确认', unconfirmed: '未确认', template: '仅定位' } as const
export function phasesOf(m: MechanismExplainer): MechanismPhase[]          // 按 repos[*].paths 的出现顺序去重
export function pathFor(repo: RepoMechanism, phase: MechanismPhase): MechanismPath | undefined
export function locationLabel(loc: CodeLocation): string                     // "hnswlib/hnswalg.h:L245-L301"
export function stepAnchor(stepId: string): string                           // "mech-step-" + 安全化 id
```
骨架的结构：
```
<section id="report-section-mechanism" class="mo-report-article-section mo-mech">
  <p class="mo-report-chapter-number">专题</p>
  <h2>它内部怎么运作</h2>
  <p class="mo-mech-sub">由程序沿代码追踪核心路径，每一步都标出代码位置。</p>
  <ul class="mo-mech-legend">已确认 ● / 未确认 ◌（虚线） / 仅定位 ○（灰）</ul>
  <div role="tablist">（phasesOf → 按钮，aria-selected）</div>
  <div class="mo-mech-columns" data-cols={repos.length}>  每仓一栏：仓库名 + binding_kind 徽标 + one_line
     （提交 2 放流程图；P4-14 放步骤卡）
  </div>
</section>
```
CSS（追加到 `index.css`，只使用现有变量）：
```css
.mo-mech-columns { display: grid; gap: 1.5rem; grid-template-columns: 1fr; }
@media (min-width: 1024px) { .mo-mech-columns[data-cols="2"] { grid-template-columns: 1fr 1fr; } }
.mo-mech-badge { font: 500 12px/1.4 ui-monospace, monospace; padding: 2px 8px; border-radius: 999px;
  background: var(--color-muted); color: var(--color-muted-foreground); }
.mo-mech-phase-build, .mo-mech-phase-train { --mech-phase: var(--color-primary); }
.mo-mech-phase-query, .mo-mech-phase-predict { --mech-phase: var(--color-accent-foreground); }
```

### 提交 2：流程图
- `buildMechanismFlow(path: MechanismPath): { nodes: Node[]; edges: Edge[] }` 写在 `mechanismModel.ts` 里，并且要有单元测试：
  - 节点按 `order` 纵向排布，`x = 0`，`y = (order - 1) * 96`；
  - `edge.kind === 'loop'` 时设 `animated: false`、`style.strokeDasharray = '4 4'`，`label` 为"循环"；
  - `kind === 'call'` 的边 `label` 为"调用"；
  - `status === 'unconfirmed'` 的节点 `className = 'mo-mech-node--unconfirmed'`（虚线边框），`template` 的为 `mo-mech-node--template`（灰色）。
- `MechanismFlow.tsx`：设 `fitView`、`nodesDraggable={false}`、`panOnScroll={false}`、`zoomOnScroll={false}`，避免把页面滚动"吃掉"。容器高度取 `min(96 * 步数 + 48, 520)`px。`onNodeClick` 时用 `document.getElementById(stepAnchor(id))?.scrollIntoView({behavior:'smooth', block:'center'})`，并给目标加 1.5 秒的高亮 class。
- 节点组件：左边是圆形序号（背景色 `--mech-phase`），右边是标题，最多 2 行，超出部分省略。

## 5. 不要碰
不改 `SafeMarkdown.tsx`、`buildGraph.ts`、各章原有的渲染逻辑；不引入 mermaid 的渲染。

## 6. 测试
- `mechanismModel.test.ts`：`phasesOf` 的顺序、`locationLabel`、`buildMechanismFlow` 的节点和边（loop 为虚线、unconfirmed 有对应 class）。
- `MechanismChapter.test.tsx`：
  - 有 2 个仓库时渲染两栏，并显示 binding 徽标；
  - 切换 Tab 后显示的路径会变；
  - `mechanism` 为空时不渲染；
  - 导航中出现"它内部怎么运作"。
```bash
cd apps/web && npx vitest run src/features/report/mechanism && npm run lint && npm run test:contracts
```

## 7. 验收
- [ ] 测试、lint 和 contracts 都通过；`npm run build` 成功。
- [ ] 截图（`npm run dev`，并用夹具快照）：两栏布局下流程图正常显示，点击节点会滚动到对应位置（P4-14 完成后再复核）。

## 8. 回滚
删除 `mechanism/` 目录，撤回 `ReportArticle`、导航和 CSS 的改动。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-13：机制解读前端类型、章节骨架与流程图。读 docs/maintenance/refactor-tasks/P4-13-frontend-types-and-flowchart.md。
第 1 步：types/reportV3.ts 类型、mechanismModel.ts、MechanismChapter 骨架（第 3 章后插入 + 导航项）、CSS 与测试，提交 "P4-13 (1): ..."。
第 2 步：buildMechanismFlow + MechanismFlow.tsx（@xyflow/react，禁止滚轮缩放）与测试，提交 "P4-13 (2): ..."。
不引入新 UI 库，不渲染 mermaid，不改 SafeMarkdown。
```
