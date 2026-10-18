# 前端全量设计方案（2026-10-17）

状态：提案，未实施。范围：`apps/web`。目标：让"调研 → 报告"这条主线读起来像一份可信的研究报告，而不是一组后台页面。

## 0. 结论先行

1. 不推翻现有技术栈（React 19 + Vite + Tailwind 4 + Radix + TanStack Query + zustand）。问题在信息层级、令牌不统一和少数组件，不在框架。
2. 工作流流程图继续用 `@xyflow/react`（项目已在用），加 `elkjs` 做自动布局，替换现在手写坐标的 `buildGraph.ts`。"流程图消失"的根因在节点被整体替换，见第 6 节。
3. 报告阅读体验是第一优先：论文卡、对比表、机理图统一成同一套"报告组件"，引用和数字一律可点回依据。
4. 分三期：P0 修稳（约 2–3 天）、P1 令牌与组件统一（约 1 周）、P2 流程图与报告阅读重做（约 1–1.5 周）。

## 1. 现状盘点

### 1.1 技术栈

React 19、react-router 7（`app/router.tsx` 懒加载路由）、TanStack Query、zustand（`stores/workflowStore`）、Tailwind 4 + 一份 2300 多行的 `index.css`、Radix（dialog/label/collapsible/slot）、`@xyflow/react`（工作流图）、`mermaid`（已装）、`three` + `@react-three/*`（只用于欢迎页）、`motion`、`sonner`、`lucide-react`。

### 1.2 页面清单

| 路由 | 视图（features/…） | 作用 | 主要问题 |
|---|---|---|---|
| `/welcome` | welcome | 产品介绍，3D 场景 | 依赖 three，体积大；与应用内风格割裂 |
| `/agent/new`、`/agent/:id` | agent | 对话式入口，创建调研 | 与 `/tasks/new` 两个入口并存，用户不知道选哪个 |
| `/tasks`、`/tasks/new` | tasks | 任务列表与创建 | 状态文案分散在 `uiCopy.ts` 与组件里 |
| `/tasks/:id/plan` | plan | 澄清、选仓库、评分权重、批准 | 计划生成中控件被禁用（已修）；一页塞四个标签，主操作不够突出 |
| `/tasks/:id/workflow` | workflow | 流程图、节点抽屉、审批、日志 | 流程图手写布局；节点整体替换导致重测；抽屉与节点计时不一致（已修） |
| `/tasks/:id/artifacts` | research-artifacts | 结构化中间产物 | 偏技术视图，对普通读者价值低 |
| `/tasks/:id/evidence` | evidence | 证据列表与关系 | 与报告里的引用是两套入口 |
| `/tasks/:id/comparison` | comparison | 方法对比 | 与报告里的对比表重复 |
| `/tasks/:id/report`、`report/:section` | report | 报告总览与章节 | 章节导航、质量门禁、导出混在顶部 |
| `/history` | tasks | 历史 | — |
| 设置 | settings | 模型、连接、开关 | — |

### 1.3 组件盘点

- `components/ui`：badge、button、card、dialog、input、label、sonner、textarea（shadcn 风格，只有 8 个）。
- `components/common`：ClaimLabel、EvidenceSummary、InfoHierarchy、NextActionBar、PageCommandBar、QueryState、SafeMarkdown、SectionTabs、StatusBadge、StatusGuide、SupportingDrawer。
- `components/common/visual`：BlueprintPanel、BlueprintEmptyState、BlueprintSkeleton、EvidenceMarker、MetricChip、SectionRail、VisualGuideCard、WaitingGuide、Ornament 系列（装饰图形）。
- 业务组件：`report/mechanism/*`（StepCard、ParamCards、MechanismFigure、InsightCards、AlignedSteps、UncoveredList）、`report/papers/*`（PaperChapter、PaperCard）、`workflow/*`（StepNode、WorkflowNodeDetailPanel、ReportGenerationProgressCard）。

观察：装饰类组件（Ornament、Blueprint）占比高，而"表格、卡片、数字、引用"这类阅读基础件没有统一实现，论文卡、机理卡、对比表各自一套样式（`mo-mech-*`、`mo-dim-*`、`mo-report-article-markdown table`）。

## 2. 信息架构

当前的导航把"过程页"和"结果页"并列。建议按用户任务重排：

```
任务（列表 / 新建）
 └─ 任务详情（单页壳，顶部固定：目标、状态、下一步按钮）
     ├─ 1 计划   确认问题、仓库、权重，批准
     ├─ 2 进度   流程图 + 当前节点 + 日志（审批在此）
     ├─ 3 报告   阅读主场：目录 + 正文 + 右侧依据
     └─ 4 依据   证据、中间产物、对比（都从报告里的引用点进来）
设置
```

要点：

1. 任务详情用同一个壳，四个阶段做成步骤条（已有 `TaskStageRail`），当前阶段高亮，后续阶段在没数据时灰显但可点。
2. "产物、证据、对比"并入"依据"，入口放在报告右侧栏和每个引用上，不再占顶级导航。
3. 欢迎页和 `/agent` 对话入口合并为一个"新建调研"页，欢迎内容缩成首屏下方的一段介绍；three 场景改为按需懒加载或换成静态图。
4. 每个阶段页只有一个主按钮（`NextActionBar` 已有，需要强制只出一个）。

## 3. 设计令牌

现有令牌在 `index.css` 的 `:root`（`--mo-*`，oklch），方向是对的：纸白底、墨色字、蓝线。问题是组件里混用硬编码值（`text-blue-700`、`#9aa5b1`、SVG 里的十六进制）。提案：保留现有色相，补齐语义层，所有组件只引用语义令牌。

### 3.1 颜色（语义层，映射到现有值）

| 令牌 | 用途 | 现值来源 |
|---|---|---|
| `--c-bg` / `--c-surface` / `--c-surface-raised` | 页面 / 卡片 / 浮层 | `--mo-paper` / `--mo-paper-strong` / 白 |
| `--c-text` / `--c-text-muted` / `--c-text-faint` | 正文 / 次要 / 注释 | `--mo-ink` / `--mo-ink-muted` / 新增 |
| `--c-line` / `--c-line-strong` | 分隔线 / 强调线 | `--mo-line` / `--mo-line-strong` |
| `--c-accent` / `--c-accent-soft` | 主色 / 浅底 | `--mo-blue` / `--mo-blue-faint` |
| `--c-ok` / `--c-warn` / `--c-bad` / `--c-idle` | 成功 / 等待 / 失败 / 未开始 | `--mo-success/warning/danger/status-pending` |
| `--c-evidence` | 引用与依据标记 | 新增，建议青色（`--mo-electric-cyan` 降饱和） |
| `--c-diff` | 对比差异底色 | 现 `DIFF_BAND` 的值 |

规则：状态色只用于状态，不用于装饰；引用只用 `--c-evidence`；深色模式留到 P2，只要所有颜色走令牌就能加。

### 3.2 字体

- 正文：系统无衬线中文栈（`"PingFang SC","Microsoft YaHei","Noto Sans SC",system-ui`），不引入网络字体（国内网络稳定性）。
- 代码与数字：`ui-monospace`；表格里的数值用 `font-variant-numeric: tabular-nums`。
- 字阶（rem）：12 / 14 / 16（报告正文）/ 18 / 22 / 28，报告正文行高 1.85，界面行高 1.5。
- 报告正文栏宽限制在 `42rem`（约 38 个汉字×2 行的舒适宽度），表格和图可以突破到 `64rem`。

### 3.3 间距、圆角、阴影

- 间距：4px 基数，序列 4 / 8 / 12 / 16 / 24 / 32 / 48；章节之间 48，卡片内边距 16，表格单元格 `8×12`。
- 圆角：卡片 8，按钮 6，徽标 999；去掉 `clip-path` 切角（`--mo-clip-cut-*`），它在小尺寸上边缘发虚。
- 阴影只保留两档：`--shadow-card`（几乎看不见）和 `--shadow-pop`（抽屉、弹窗）。
- 动效：保留 120/200/320ms 三档，并遵守 `prefers-reduced-motion`（`useMotionSafe` 已有）。

## 4. 组件清单

分三层，目标是把现在散落的样式收敛到下面这些件。

**基础件（`components/ui`，补齐）**：Button、IconButton、Badge、Tag、Card、Tabs、Select（原生 select 的统一外观）、Input、Textarea、Checkbox、Switch、Tooltip、Popover、Drawer、Dialog、Toast、Skeleton、EmptyState、Table（含固定首列与滚动提示）。

**阅读件（新增 `components/report-kit`）**：

| 组件 | 说明 | 取代 |
|---|---|---|
| `Prose` | 报告正文排版，限宽，标题锚点 | `mo-report-article-markdown` |
| `DataTable` | 数字对齐、首列固定、列宽自适应、移动端可折成卡片 | 对比表、论文关键数字表、`mo-dim-table` |
| `Cite` | 行内引用角标，悬停预览、点击展开右侧依据 | `ClaimLabel`、`EvidenceMarker` 的一部分 |
| `SourceQuote` | 原文摘录块，带来源和"摘要/全文"标记 | 论文卡里的"原文" |
| `EntityCard` | 论文卡、步骤卡、参数卡共用骨架（标题行、徽标、字段行、折叠区） | `mo-mech-card` 系列 |
| `Figure` | 图 + 图注 + 放大 + 下载 SVG | 机理图外壳 |
| `InlineCode` | 反引号渲染，全站一处实现 | `inlineCode.tsx` |
| `Callout` | 提示 / 警告 / 说明，三种 | 各处零散提示条 |

**业务件**：TaskStageRail、NextActionBar、WorkflowGraph、NodeDrawer、ApprovalCard、ReportToc、QualityGateBadge。

清理：Ornament 系列保留在欢迎页，不进入应用页面；`BlueprintPanel` 的"蓝图"装饰风格退出阅读页，只在空状态使用。

## 5. 版式问题与处理

| 问题 | 处理 |
|---|---|
| 对比表最后一列被截断 | 已修一版（列宽缩小、文字折行、首列固定、边缘阴影提示）。后续改用 `DataTable`，超过 5 列时移动端折成"每个方法一张卡" |
| 论文卡占位文字、数字挤在一起 | 已修：空字段隐藏，只读摘要时显示一条"仅读到摘要"；数字表固定四列 |
| 机理图标签压线 | 已修：占位标签不再画虚线，循环标签放到连线外侧 |
| 计划页四个标签塞在一页 | 改为纵向分段 + 右侧"完成度"侧栏，缺什么直接跳到什么 |
| 抽屉盖住流程图 | 桌面端改为右侧固定面板（可收起），移动端才用抽屉 |
| 日志里有原始调试行 | 日志分"摘要 / 详细"两层，默认只显示摘要，详细行折叠 |
| 状态措辞不统一 | 所有状态文案收口到一个 `uiCopy` 表，组件不得自带中文状态词 |
| 加载闪烁 | 已修：路由等待提示延迟 250ms 才出现；后续用骨架屏代替整页提示 |

## 6. 报告阅读体验

目标：读者能一口气读完，需要核对时一步到依据。

1. **版式**：左侧目录（章节 + 当前位置），中间正文（限宽），右侧"依据栏"（点击引用或数字时滑出，不跳页）。移动端目录收成顶部下拉，依据栏变底部抽屉。
2. **引用**：正文里只出现 `Cite` 角标（如 ①②），内部证据 ID 永不显示。悬停显示来源名、一句摘录、"摘要/全文"。点击在右侧栏展开完整摘录并给出原文链接。
3. **数字**：凡带数字的句子必须挂 `Cite`；对比表里的数字单元格同样可点，点开能看到出处、模型、数据集和条件。核对不到的数字不显示（现有"暂不列出"规则保留，文案统一为"依据不足，未列出"）。
4. **表格**：用 `DataTable`；数值右对齐、等宽数字；首列固定；列多时给出"可横向滚动"的提示；表下方一行说明哪些数字因依据不足被省略。
5. **卡片**：论文卡、步骤卡、参数卡共用 `EntityCard`。论文卡固定结构：标题行（角色徽标 + 标题链接）→ 元信息（年份·来源·"仅读到摘要"）→ 为什么选它（一句中文）→ 字段行（问题/方法/局限）→ 关键数字表 → 折叠的原文。
6. **图**：机理图用 `Figure`，点击步骤在依据栏显示代码位置；图例固定在图下方；提供"下载 SVG"。
7. **章节状态**：每章顶部一行小字写明"依据完整度"（例如"全文 3 篇 / 仅摘要 2 篇"），取代现在散落的告警条。
8. **打印与导出**：打印样式隐藏目录和依据栏，引用转脚注，保证导出 PDF 与屏幕内容一致。

## 7. 工作流流程图：技术对比与建议

### 7.1 现状与"流程图消失"的原因

`WorkflowView` 每当节点状态变化都重新 `buildStepGraph` 并 `setNodes(graph.nodes)`，等于把所有节点对象换成新的。`@xyflow/react` 的节点尺寸是渲染后测量得到的，节点被整体替换后要重测，期间节点保持隐藏；如果此时视口又没有重新适配，就会看到"部分节点成功后图消失"。位置还是手写的"每行 3–4 个、交错偏移"，节点数变化时观感不稳定。这是根据代码做的判断，真实浏览器里没有稳定复现，需要在第一步做稳定性修复后再验证。

### 7.2 方案对比

| 方案 | 优点 | 缺点 | 适配度 |
|---|---|---|---|
| **保持 @xyflow/react + elkjs 自动布局**（推荐） | 已在项目里；交互（缩放、拖动、选中）现成；ELK 的分层布局适合有依赖关系的流水线；可保持节点对象稳定，只更新 data | 增加一个依赖（elkjs 约 1.5 MB 未压缩，建议放 Web Worker 或按需加载）；布局是异步的 | 高 |
| @xyflow/react + dagre | 更小更简单，同步布局 | 项目停止活跃维护；边路由和并行分支的效果比 ELK 差 | 中 |
| 纯 SVG 自绘（类似现在的机理图） | 无依赖；完全可控；SSR/导出方便；节点数固定约 7 个，复杂度可控 | 缩放拖动、键盘可达性、选中态都要自己做；以后加节点类型成本高 | 中 |
| Mermaid | 已装；文本即图 | 无法做节点内按钮、计时和状态动画；点击交互弱；样式难统一；体积大 | 低（只适合在报告里放静态示意图） |
| D3 / 自写力导向 | 灵活 | 流水线不需要力导向，抖动反而差 | 低 |
| 换成"步骤条 + 时间线"（不画图） | 最简单，移动端最好，状态一眼可见 | 看不出并行和依赖；用户明确想要流程图 | 作为移动端降级形态保留 |

### 7.3 建议

保持 `@xyflow/react`，新增 `elkjs`（`layered` 算法，方向从左到右，节点间距固定）做布局；移动端（窄屏）自动降级为纵向时间线，不渲染画布。

视觉：节点改为统一的"状态卡"（左侧状态色条 + 图标，标题，一行副标题，右下角计时）；边用单一灰线，运行中的边才有流动动画；当前节点高亮并自动居中；已完成节点降低对比度，让读者把注意力放在当前节点。审批节点用黄色边框和一个明确的"需要你批准"按钮，直接在节点上操作，不必先开抽屉。

### 7.4 迁移步骤与工作量

| 步骤 | 内容 | 估时 |
|---|---|---|
| 1 | 稳定性修复：节点 id 不变时只更新 `data` 与样式，不替换节点对象；每次 `nodesInitialized` 变化后按需 `fitView`；加一个"重新适配"按钮；补测试（状态变化前后节点始终可见） | 0.5 天 |
| 2 | 抽出 `WorkflowGraph` 组件，把布局函数改成 `layout(steps) → positions`，先保留现有手写布局作为基线 | 0.5 天 |
| 3 | 接入 `elkjs`（懒加载，失败回退到基线布局），位置缓存，节点数不变时不重新布局 | 1 天 |
| 4 | 新节点卡和边样式、当前节点居中、审批在节点上直接操作 | 1–1.5 天 |
| 5 | 窄屏时间线降级、键盘可达性（Tab 在节点间移动，Enter 打开详情）、减少动效 | 1 天 |
| 6 | 浏览器实测一轮（桌面 + 窄屏），截图验收 | 0.5 天 |

合计约 4.5–5 天，其中第 1 步可以马上做，风险最低。

## 8. 分期计划

**P0 修稳（2–3 天）**：本次已完成的显示问题；流程图稳定性（7.4 第 1 步）；日志分层；状态文案收口。验收：真实浏览器跑一轮，无占位文字、无截断、流程图全程可见。

**P1 令牌与组件（约 1 周）**：落地第 3 节的语义令牌并替换硬编码颜色；建 `report-kit`（`Prose`、`DataTable`、`EntityCard`、`InlineCode`、`Callout`）；论文卡、机理卡、对比表改用新组件；视觉回归用截图基线。

**P2 导航与阅读体验（1–1.5 周）**：任务详情单壳 + 步骤条；合并"产物、证据、对比"入口；报告三栏布局与依据栏；`Cite` 悬停预览；流程图换 ELK（7.4 其余步骤）；打印样式。

**P3（可选）**：深色模式；欢迎页轻量化（去掉 three 或懒加载）；移动端细化。

## 9. 风险与取舍

- `index.css` 过大，替换令牌时易漏：先用脚本列出所有硬编码颜色，再分批替换，配合截图对比。
- 依据栏需要后端为每个引用提供稳定的"来源名 + 摘录 + 是否全文"，现有 evidence 接口大体够用，缺的字段在 P2 开始前先确认。
- elkjs 体积：放到流程图所在路由的懒加载块里，不进入首屏包。
- 测试：每个新组件配单测；P2 的布局改动配一轮真实浏览器截图验收，不只靠 jsdom。

## 实施状态（P6）

已在分支 `feature/p6-frontend` 实施，未推送、未合并。

| 任务 | 提交 |
|---|---|
| P6-01 | `64c0760` |
| P6-02 | `41298c6` |
| P6-03 | `750dca3`、`e0835e5` |
| P6-04 | `33d508a` |
| P6-05 | `5898c4e`（其间另有 lint 修复 `e8e7961`，把 `bindingLabel` 移出组件文件） |
| P6-06 | `337a18b` |
| P6-07 | `d0dece4` |
| P6-08 | `ce876d1` |
| P6-09 | `29038a7` |
| P6-10 | `6f5d166` |
| P6-11 | `a183af5` |
| P6-12 | `c0ab949` |
| P6-13 | `4730a65` |
| P6-14 | `b5abc20` |
| P6-15 | `3c7923c` |
| P6-16 | `c15dd31` |
| P6-17 | `2ef7b99` |
| P6-19 | 本提交 |

推迟或未做：

- P6-18（elkjs 自动布局）未做。流程图仍是可选的懒加载视图。
- 旧的 `/evidence`、`/comparison`、`/artifacts` 没有重定向到 `/basis`。阶段栏的「依据」指向 `/basis`，旧地址继续可用。
- 导出用 SVG 的机理图未做，需要重做基准文件。
- 节点起始时间仍由前端计，刷新后不准确；要准确需要后端提供。
- 欢迎页和 Agent 入口的视觉没有在本系列里统一。2026-10-17 走查：欢迎页坐标字 11.52px，Agent 页最小 8.8px。深色模式未做。
- 三条要点、报告三栏、质量门禁和对比表没有在真实报告上核对。本机四个任务都没有报告版本。对比矩阵已经存在，页面在报告草稿之前显示「对比尚未生成」。
- 报告三栏的 1360px 断点还没有在真实屏幕上微调。1500px 与 1100px 下，计划页和进度页没有横向溢出。
