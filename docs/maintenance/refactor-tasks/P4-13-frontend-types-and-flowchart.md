# P4-13 机制解读前端：类型、章节骨架与论文插图式流程图（React SVG）

> 对应：设计 §9。前置：P4-12A。规模：M（2 个提交：1 类型与骨架，2 流程图）。

## 1. 目标
1. 在 `types/reportV3.ts` 中加入 `MechanismExplainer` 及其子类型，与后端的 `models/mechanism.py` 一一对应。
2. 新建 `features/report/mechanism/MechanismChapter.tsx`：章节头、图例、阶段 Tab、仓库栏，插入在 `ReportArticle` 的第 3 章之后。
3. 新建 `MechanismFigure.tsx`：按后端给的布局 JSON 画静态 SVG 流程图（编号 + 图注），点击某一步只通知选中，展开内容由 P4-14 放在图下方。

## 2. 背景
- 报告页面是 `features/report/components/ReportArticle.tsx`，用 `sections.map(...)` 渲染各章，每章的 id 是 `report-section-${key}`。
- **不用 `@xyflow/react`**（负责人决定：可拖动画布不适合论文式报告）。工作流页面的 `features/workflow/*` 保持不变，本功能不引用它。
- 图的布局、SVG 结构和样式令牌见 P4-12A 与设计 §9.1。
- 样式：`src/index.css` 里有 `mo-report-*` 类和 Tailwind 4 的设计变量（`--color-primary/muted/accent/...`）。**不引入新的 UI 库。**
- 页面上不渲染 mermaid，`SafeMarkdown` 的占位逻辑保持不变（设计 §9）。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/types/reportV3.ts` | 加类型；`ReportSnapshot` 加 `mechanism?: MechanismExplainer \| null` 和 `mechanism_figures?: MechanismFigure[]`（含 `FigureLayout/FigureRow/FigureCell/FigureEdge`） |
| `apps/web/src/features/report/mechanism/MechanismChapter.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/MechanismFigure.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/figureTokens.ts` | 新建：与 `figure_svg.py` 一致的样式常量 |
| `apps/web/src/features/report/mechanism/MechanismFigure.test.tsx` | 新建 |
| `apps/web/src/test/fixtures/mechanismFigure.ts` | 新建：与 P4-12A `hnsw_like` 金样同一输入的 layout JSON |
| `apps/web/src/features/report/mechanism/mechanismModel.ts` | 新建：纯函数（阶段分组、状态文案、按 phase 取图） |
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
export function figureFor(snap: ReportSnapshot, phase: MechanismPhase): MechanismFigure | undefined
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
     （提交 2 放流程图 + 图下方的展开区；P4-14 放卡片）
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

### 提交 2：论文插图式流程图（纯 React SVG，不用 @xyflow/react）
负责人决定：报告里不用可拖动画布。图是**静态竖向步骤图**，坐标全部来自后端 `snapshot.mechanism_figures[*].layout`（P4-12A），前端**不算布局**，只把 layout 逐元素画成 `<svg>` 并加交互。这样页面和导出的 SVG 是同一张图。

- `figureTokens.ts`：原样复制 P4-12A 的颜色、字号、线宽常量（`INK/MUTED/LINE/PAPER/DIFF_BAND/DIFF_MARK/ACCENT/STROKE/DASH/FONT`），文件头注释写明“与 `figure_svg.py` 保持一致”。
- `MechanismFigure.tsx`，props：`{ figure: MechanismFigure; selectedStepId: string | null; onSelect(stepId: string | null): void }`。
  - 外层 `<figure className="mo-fig">`；里面 `<svg viewBox="0 0 W H" width="100%" style={{maxWidth: W}} role="group" aria-labelledby=...>`，元素结构和 class 名与 P4-12A 的 SVG 一致（`mo-fig-row`、`mo-fig-step`、`mo-fig-empty`、`mo-fig-edges`、`mo-fig-legend`），样式用内联属性，取 `figureTokens`。
  - `<figcaption>`：`<strong>图 4-1</strong>　hnswlib 与 Annoy：查询流程`，居中，字号 13px，颜色 `MUTED`，放在图**下方**（论文惯例）。
  - 每个 `mo-fig-step` 是可交互元素：`role="button"`、`tabIndex={0}`、`aria-expanded`、`aria-controls="mech-detail-<figure_id>"`、`aria-label="第 n 步：标题（状态）"`；点击或 Enter/Space 调 `onSelect(step_id)`，再点一次取消选中。
  - 选中态只加一圈 2px `ACCENT` 外框，同一行另一栏的配对步骤加 1px 细框；**图上不出现展开内容**，图保持干净。
  - 不缩放、不拖动、不监听滚轮；窄屏下 SVG 按 `width=100%` 等比缩小，宽度小于 640px 且有两栏时，外层加横向滚动（`overflow-x:auto`），不改排版。
  - 鼠标悬停只改光标为 pointer，不弹浮层。
- `MechanismChapter` 在每个阶段 Tab 下渲染该 phase 对应的 `MechanismFigure`，下方留一个 `<div id="mech-detail-<figure_id>">`，P4-14 往里放展开卡片。没有 `mechanism_figures`（旧快照）时显示一行灰字“此版本报告没有流程图”，不报错。

## 5. 不要碰
不改 `SafeMarkdown.tsx`、`buildGraph.ts`、各章原有的渲染逻辑；不引入 mermaid 的渲染；不 import `@xyflow/react`；不用 `dangerouslySetInnerHTML` 插后端 SVG 字符串。

## 6. 测试
- `mechanismModel.test.ts`：`phasesOf` 的顺序、`locationLabel`、`figureFor`。
- `MechanismFigure.test.tsx`（用 P4-12A 的同一份夹具 layout，前端存为 `src/test/fixtures/mechanismFigure.ts`）：
  - 渲染出的 `.mo-fig-step` 数量、`data-step-id` 顺序、`.mo-fig-row[data-diff=true]` 数量与后端金样 SVG 一致（测试里直接写死期望值，并注释金样文件名）；
  - 图注文字为“图 4-1 …”，位于 svg 之后；
  - 点击、Enter、Space 都会调 `onSelect`，再次点击传 null；`aria-expanded` 随之变化；
  - 未确认步骤的 `aria-label` 含“未确认”；
  - 源码中不出现 `@xyflow/react`（`rg` 断言写进测试脚本也可）。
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
- [ ] 截图（`npm run dev`，并用夹具快照）：两仓同一步在同一行、差异行有底色和“≠”、图注在图下方；点击某一步只出现选中框（展开卡片 P4-14 完成后再复核）。页面图与 P4-12A 金样 SVG 目视一致。

## 8. 回滚
删除 `mechanism/` 目录，撤回 `ReportArticle`、导航和 CSS 的改动。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-13：机制解读前端类型、章节骨架与流程图。读 docs/maintenance/refactor-tasks/P4-13-frontend-types-and-flowchart.md。
第 1 步：types/reportV3.ts 类型、mechanismModel.ts、MechanismChapter 骨架（第 3 章后插入 + 导航项）、CSS 与测试，提交 "P4-13 (1): ..."。
第 2 步：figureTokens.ts + MechanismFigure.tsx（按后端 layout 画静态 SVG，图注在下，可键盘选中步骤）与测试，提交 "P4-13 (2): ..."。
不用 @xyflow/react，不在前端算布局，不渲染 mermaid，不改 SafeMarkdown。
```
