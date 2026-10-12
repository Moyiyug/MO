# P4-14 机制解读前端：点击展开的步骤卡、参数卡、突破点、误区、并排对比、未覆盖

> 对应：设计 §9。前置：P4-13。规模：M（2 个提交：1 卡片，2 并排对比与未覆盖）。

## 1. 目标
把设计 §9 里的卡片组件做出来。交互改为“论文插图 + 图下展开”：点击 P4-13 流程图里的某一步，在**图下方**展开这一行的讲解卡片（两仓时按 `PhaseAlignment` 左右并排），图本身不变。

## 2. 背景
骨架、`MechanismFigure`（`selectedStepId`/`onSelect`）、展开区 `mech-detail-<figure_id>` 和 `stepAnchor` 都来自 P4-13。代码摘录不在快照里，只有位置信息。"展开代码"会通过现有的证据接口取原文：`ReportEvidenceLink` 和 `evidenceById`，复用 `ReportArticle` 已经加载好的证据 Map，用 `step.evidence_ids[0]` 拿到 `excerpt`。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/features/report/mechanism/StepCard.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/ParamCards.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/InsightCards.tsx` | 新建（突破点 + 误区） |
| `apps/web/src/features/report/mechanism/StepDetailPanel.tsx` | 新建：图下展开区 |
| `apps/web/src/features/report/mechanism/AlignedSteps.tsx` | 新建：“展开全部步骤”时的逐行列表 |
| `apps/web/src/features/report/mechanism/UncoveredList.tsx` | 新建 |
| `apps/web/src/features/report/mechanism/MechanismChapter.tsx` | 组合上面的组件 |
| `apps/web/src/features/report/mechanism/*.test.tsx` | 新建 |
| `apps/web/src/index.css` | 追加 `mo-mech-card*` 等样式 |

## 4. 步骤

### 提交 1：卡片
`StepCard`（`<article id={stepAnchor(step_id)} className="mo-mech-card mo-mech-phase-{phase}">`）：
```
▌3  在每一层贪心找最近邻                         [已确认]   ← 左侧 4px 色条 var(--mech-phase)；状态徽标文字+图形
做什么   ……
输入 → 输出   查询向量、入口点  →  本层最近的点       （任一侧为空则整行不显示）
为什么这样设计   ……（斜体，图标 💡 不用；前置细竖线）
相关参数   `ef` `M`        ← 按钮，点击滚到 ParamCards 对应卡（id="mech-param-{name}"）
代码位置   hnswlib/hnswalg.h:L245-L301  ▸ 展开   ← 等宽小标签；展开后 <pre> 显示证据 excerpt（≤40 行，行号前缀已在后端）
[E12]                                            ← ReportEvidenceLink
```
- `status === 'template'` 时：不显示"为什么"这一行，标题后面加灰色的"仅定位"徽标，正文颜色用 `--color-muted-foreground`。
- `status === 'unconfirmed'` 时：卡片用虚线边框，徽标显示"未确认"，鼠标悬停时提示"按名称推断：虚函数/工厂，运行时可能走其它实现"。
- 有 `note` 时，在卡片底部用小字显示。

`ParamCards`：网格布局，`grid-template-columns: repeat(auto-fill, minmax(220px, 1fr))`。每张卡显示 `name`（等宽字体、加粗）、`meaning`、"↑ 调大：…"、"↓ 调小：…"，有 `typical` 时再加一行"典型值：…"。

`InsightCards`：
- 突破点：最多 3 张，背景用 `--color-accent`，标题前放一个 lucide 的 `Sparkles` 图标，底部写"见第 n 步"（链接到对应步骤）。
- 误区：两列布局，左列"常见误解"（lucide 的 `XCircle`），右列"实际上"（`CheckCircle2`）。

### 提交 2：图下展开 + 并排对比 + 未覆盖
`StepDetailPanel({ m, figure, selectedStepId, onClose })`，渲染在 `#mech-detail-<figure_id>` 里：
- 未选中时只显示一行灰字“点击图中任一步，查看讲解和代码位置”，以及一个“展开全部步骤”文字按钮（切到 `AlignedSteps`）。
- 选中某一步时：找到它所在的 `step_pairs` 行，两仓则左右并排两张 `StepCard`（另一侧为 null 时显示占位块），单仓则一张。顶部一行“第 n 行 · 图 4-1”+ 关闭按钮；行有差异时加一句差异说明（与 P4-12A 三条 diff 规则同文案：“只有一边有这一步”/“确认程度不同”/“实现语言不同”）。
- 展开/收起用 150ms 高度过渡；`prefers-reduced-motion` 时不动画。展开后焦点移到面板标题，关闭后焦点回到图中那一步。
- 在图里切换步骤只替换面板内容，不滚动页面。

`AlignedSteps({ m, phase })`：
- 有两个仓库，并且 `alignments` 里有这个 phase 时，按 `step_pairs` 逐行渲染 `[StepCard | StepCard]`。某一侧为 null 时，显示虚线占位块，文字是"该仓库在这一步没有对应的实现，或没有追踪到"。
- `alignment.note` 写在表头。
- 只有一个仓库时，退回成单栏，按顺序渲染步骤卡。
- 宽度小于 1024px 时改成上下堆叠，每张卡的顶部加上仓库名标签。

`UncoveredList`：用 `<details>`，标题为"未覆盖（n 项）"。每一项显示 `what`、原因的中文、`hint` 的代码位置。原因的中文对照和后端 P4-12 保持一致，写成一个常量。

`MechanismChapter` 最终的布局顺序：
1. 章节头和图例；
2. 阶段 Tab；
3. 流程图（每个阶段一张，两仓合在同一张图里）；
4. StepDetailPanel（图下展开区，可切到 AlignedSteps 全部列表）；
5. 参数卡；
6. 突破点和误区；
7. 未覆盖列表；
8. 底部一行小字："本章读取 n 个文件、追踪 m 个函数、调用模型 k 次"，数据来自 coverage。

## 5. 不要碰
不改后端；不改其他章节的渲染。

## 6. 测试
- `StepCard.test.tsx`：
  - 三种状态的徽标文字；
  - template 状态下不显示"为什么"；
  - 点击参数会调用 scrollIntoView（用 mock）；
  - 展开后显示 excerpt。
- `StepDetailPanel.test.tsx`：未选中显示提示；选中后显示同一行的两张卡；选中只在一侧存在的步骤时另一侧为占位块；关闭后焦点回到图中步骤；差异说明文案正确。
- `AlignedSteps.test.tsx`：配对时渲染两栏，一侧为 null 时显示占位块，只有一个仓库时为单栏。
- `ParamCards/InsightCards/UncoveredList` 的快照式断言，用文本匹配，不用 snapshot 文件。
```bash
cd apps/web && npx vitest run src/features/report/mechanism && npm run lint && npm run build
```

## 7. 验收
- [ ] 测试、lint 和 build 都通过。
- [ ] 截图 4 张，放在 `docs/maintenance/screenshots/p4/`：桌面图（未选中）、点击某步后图下展开两张并排卡、移动端堆叠、未确认步骤卡。图在展开前后不变。截图要用夹具快照（P4-15 提供）。
- [ ] 无障碍：每个状态都有文字徽标，不只靠颜色区分；Tab 可以用键盘切换。

## 8. 回滚
删除新增的组件，`MechanismChapter` 退回到 P4-13 的版本。

## 9. Grok Build 提示词
```text
你在仓库 MO 的 feature/p4-mechanism 分支。任务 P4-14：机制解读卡片与并排对比。读 docs/maintenance/refactor-tasks/P4-14-frontend-cards-and-compare.md。
第 1 步：StepCard、ParamCards、InsightCards 与测试、CSS，提交 "P4-14 (1): ..."。
第 2 步：StepDetailPanel（点击图中步骤在图下展开）、AlignedSteps、UncoveredList、组合进 MechanismChapter，测试 + lint + build，提交 "P4-14 (2): ..."。
只改 apps/web 下 §3 列出的文件；状态必须有文字徽标。
```
