你是 Codex，工作目录是 MO 仓库根目录。本轮只做“前端视觉系统与动效升级”。上一轮应该已经完成布局和交互硬伤修复；如果发现明显布局回归，可以顺手修，但不要重写业务逻辑，不要改后端，不要新增依赖。

## 0. 必读上下文

先读取：

1. AGENTS.md
2. docs/context/MO_PRD.md
3. docs/context/MO_Tech.md
4. docs/context/MO_Frontend.md
5. apps/web/package.json
6. apps/web/src/index.css
7. apps/web/src/lib/uiCopy.ts
8. apps/web/src/components/common/*
9. apps/web/src/components/ui/*
10. apps/web/src/pages/*

正式改代码前，先回复：

I have checked MO context.
This pass focuses on visual system and motion only.
I will not bypass PlanMode, approval gates, waiting_user, evidence labels, or Markdown sanitize.
I will not add dependencies unless explicitly approved.

## 1. 设计目标

把 MO 视觉从默认 shadcn/Tailwind 工作台升级为“科研档案 + 冷峻蓝图 + 轻科幻分析界面”。

视觉参考来自用户提供的《明日方舟》活动 PV 截图。不要复制游戏 Logo、角色、字体资产、具体插画或版权元素，只抽象设计语言：

- 白 / 浅灰 / 雾蓝 / 钴蓝
- 半透明纸张感
- 蓝图网格、点阵坐标、细线标注
- 编号圆点、连接线、测绘感 UI
- 手稿线条、淡化轮廓、几何切片
- 非对称面板
- 技术档案、研究报告、观测记录的氛围
- 克制、冷静、可读，不做暗黑赛博朋克

关键词：
blueprint, dossier, translucent paper, cobalt accent, pale grid, vector annotation, numbered marker, thin technical line, archival research interface, understated sci-fi workstation.

## 2. 允许使用的动效

项目已有 motion / motion-react 相关依赖，可以使用现有 motion/react，不要新增动画库。

动效原则：
- 克制、短促、功能性强。
- 模拟 PV 中“蓝图扫描 / 线稿显影 / 卡片入场 / 编号定位 / 证据连接”的感觉。
- 不要做夸张弹跳、彩色霓虹、游戏化爆炸特效。
- 必须支持 prefers-reduced-motion；用户减少动态效果时禁用大部分动画。
- 动效不能影响数据真实性，不能伪造执行进度。

建议动效：
1. 页面进入：轻微 opacity + y 8px，duration 160~240ms。
2. StatusGuide：左侧蓝色扫描线或细微 sweep，高风险时 amber pulse，但仅 waiting_user / warning 使用。
3. 卡片：hover 时边框蓝线变亮、角标显现、阴影微弱变化。
4. Workflow 节点：running 使用线性流动边框；waiting_user 使用克制 amber 呼吸；completed 不要闪烁。
5. Evidence chip：点击时短暂高亮对应证据。
6. Report section：章节切换时淡入，不做大幅位移。
7. Skeleton/loading：使用蓝图线条占位，而不是普通灰块。
8. Drawer：从右侧滑入，带轻微遮罩和背景模糊。

## 3. 全局视觉 token

在 apps/web/src/index.css 中建立或重构 MO 设计 token。可以使用 CSS variables + Tailwind v4 @theme。

建议 token：

- --mo-paper
- --mo-paper-strong
- --mo-ink
- --mo-ink-muted
- --mo-blue
- --mo-blue-soft
- --mo-blue-faint
- --mo-grid
- --mo-grid-dot
- --mo-line
- --mo-line-strong
- --mo-warning
- --mo-success
- --mo-danger
- --mo-shadow-soft
- --mo-radius-panel

要求：
- 保持 shadcn 的 background / foreground / card / primary / muted 等变量兼容。
- primary 建议变成克制钴蓝，不要纯黑。
- body 背景改成浅纸面 + 淡网格 + 点阵，不要太花。
- 保证文字对比度，不要为了氛围牺牲可读性。
- dark mode 如果当前没有完整支持，不要强行做复杂 dark mode；至少不要破坏 .dark 变量。

## 4. 复用视觉组件

新增或改造一组轻量组件，不要引入重型 UI 库。

建议路径：
apps/web/src/components/common/visual/

可新增：

1. BlueprintPanel
用途：替代普通 Card 外壳或包裹关键区域。
特点：
- 半透明浅色背景
- 细边框
- 角标
- 淡蓝网格或点阵底纹
- 可选 index / label / accent
- 支持 motion 入场但尊重 reduced motion

2. SectionRail
用途：报告章节、计划步骤、workflow 时间线左侧编号轨。
特点：
- 编号圆点
- 细线连接
- 当前项高亮
- waiting_user / failed / completed 有不同语义样式

3. MetricChip
用途：仓库数、证据数、结论数、权重总和、节点状态计数。
特点：
- 小尺寸
- 可带状态色
- 可带 title tooltip
- 不显示内部 enum 作为主文案

4. BlueprintEmptyState
用途：统一空状态。
特点：
- 轻蓝图图形
- 不需要插画资产
- 有主 CTA 和次 CTA

5. BlueprintSkeleton
用途：loading 占位。
特点：
- 线条式、淡蓝灰
- 不做强闪烁

6. EvidenceMarker
用途：证据 chip / evidence rail。
特点：
- 显示人类可读标签
- id 只放 title 或技术详情中
- weak/missing/pending 要清晰可见

如果时间有限，优先做 BlueprintPanel / MetricChip / SectionRail。

## 5. 改造现有组件

请改造：

- StatusGuide
- PageCommandBar
- SupportingPanel
- SupportingDrawer
- SecondaryNavigation
- EvidenceSummary
- QueryState
- StatusBadge / ClaimLabel
- StepNode

具体要求：

### StatusGuide

- 变成“页面顶部任务档案条”。
- 左侧保留状态色竖线或扫描线。
- 背景使用 mo-paper + grid。
- warning / blocked 更清晰，但不刺眼。
- CTA 仍可访问、可聚焦、可键盘操作。
- waiting_user 必须比 info 更醒目。

### PageCommandBar

- 视觉上像“操作控制台”，但不要喧宾夺主。
- sticky 时有 backdrop blur 和细线边框。
- 动效只在首次出现或状态变化时轻微淡入。
- 移动端按钮换行友好。

### SupportingPanel

- 支持 sticky side panel，但内部长内容滚动。
- technical 面板使用 dashed / dot grid 风格，但不要首屏暴露技术术语。
- collapsible 动画高度可以使用 CSS transition 或 motion，但必须处理 reduced motion。

### SupportingDrawer

- 右侧抽屉改成“技术档案页”样式。
- title、状态、证据、日志、错误分区。
- error 使用红色但克制。
- 日志区域使用 max-height + monospace + overflow auto。

### EvidenceSummary

- 不要像普通 list dump。
- 按 strength / source type 做轻分组或 chip。
- 默认紧凑，展开后显示 source_uri / locator / quote。
- id 只放 tooltip 或技术详情。
- weak/missing 必须可见。

### StepNode

- 变成蓝图节点：
  - pending：灰线
  - running：蓝色流动边框
  - waiting_user：amber 呼吸 + 警示角标
  - completed：绿色小标记
  - failed：红色小标记
- 只显示短标题、状态、业务工具文案。
- 不显示 node_id。

## 6. 动效实现规则

- 使用 motion/react 的 motion.div 等现有依赖。
- 新建一个小工具 hook，例如 useMotionSafe 或 useReducedMotionSafe，统一处理 reduced motion。
- 所有动画 duration 控制在 0.12s~0.35s。
- 不使用无限循环动画，除非是 running / waiting_user 的状态提示，且幅度必须克制。
- 不对大量列表项做重型动画，避免性能问题。
- React Flow 节点动画使用 CSS class 优先，不要频繁重渲染。
- loading skeleton 不要高频闪烁。

## 7. 页面套用范围

本轮至少套用到：

- TaskCreatePage
- HistoryPage
- PlanReviewPage
- WorkflowPage
- ComparisonPage
- ReportPage

但页面业务结构尽量少改，本轮重点是统一视觉容器、状态样式、动效和基础组件。

## 8. 禁止事项

- 不使用明日方舟 Logo、角色、官方图、字体文件、PV 截图作为资源。
- 不新增图片素材，除非用 CSS 绘制几何线条。
- 不新增依赖。
- 不改变 API contract。
- 不隐藏 evidence / claim / pending / weak / missing。
- 不降低可访问性。
- 不把页面做成营销落地页；MO 是科研工作台。

## 9. 验收

运行：

cd apps/web
npm run build
npm run test
npm run lint

人工检查：
- prefers-reduced-motion 开启时，页面仍然可用且动效减少。
- 360px / 768px / 1440px 不溢出。
- waiting_user 和 failed 状态明显。
- Report 页仍然能安全渲染 Markdown。
- Evidence/Claim 标签没有被隐藏。
- 视觉风格统一，不再像默认 shadcn 组合。

## 10. 最终回复格式

最终回复包含：

1. 设计 token 改了什么。
2. 新增/改造了哪些视觉组件。
3. 哪些页面已套用。
4. 动效策略和 reduced-motion 支持。
5. build/test/lint 结果。
