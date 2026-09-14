# MO 前端插画式背景点缀与工作流视觉体验升级 PRD（V2）

> 面向：MO Web 前端  
> 基于仓库：`https://github.com/Moyiyug/MO` 当前 `master` 可查询代码  
> 本轮重点：页面背景四周线稿点缀、工作流画布插画背景、流程节点状态视觉变化、等待过程交互感、节点详情不再“突脸”遮挡主流程  
> 不涉及：后端报告生成、runtime v2 report 内容密度、API 数据结构变更

---

## 1. 背景与问题

用户已经重做了报告生成，当前 runtime 中 v2 报告“能用”，但本轮不处理报告内容，而是处理前端体验。

从当前截图看，前端页面存在几个明显问题：

1. **页面背景仍然空旷**  
   顶部卡片有一点线稿图案，但页面主体大面积背景没有设计感。用户参考图中“手、天使环、星星、飞鸟、羽翼、线条勾勒元素”的视觉语言没有进入整个页面背景。

2. **已有图案位置不理想**  
   有些图案写进了背景，但集中在页面中间或卡片内部，容易被内容遮挡，也不能形成“页面四周有装饰”的感受。

3. **工作流图太像一排方框**  
   当前流程图基本是横向一条线的节点排列，缺少视觉节奏、路径感、完成反馈和调研旅程感。用户期望流程图背景里能有手、天使环、飞鸟、星星等线稿元素，并且节点完成后出现“线稿变成真实图案/填充图案”的变化。

4. **节点详情展示“突脸”**  
   当前点击节点后右侧 Drawer 以遮罩形式覆盖主页面，在桌面端显得太重，打断流程图阅读。节点详情应该优先以右侧辅助面板或非模态信息卡呈现，Drawer 只用于移动端或强操作。

5. **等待过程缺少交互感**  
   目前等待状态主要靠状态 badge、扫描线和静态 timeline，缺少“正在做什么”的可视化反馈。用户在等待仓库读取、代码理解、报告生成时，应该看到轻量的动效引导，而不是空等。

---

## 2. 现有代码依据

本 PRD 明确基于当前仓库已有前端结构，不要求重做视觉系统。

### 2.1 已有视觉系统基础

当前 `apps/web/src/index.css` 已经定义了 MO 的视觉 token 和基础装饰结构：

- `--mo-paper`、`--mo-blue`、`--mo-line`、`--mo-ornament-*` 等颜色变量。
- `mo-blueprint-panel` 作为卡片/面板基础视觉容器。
- `mo-ornament-host`、`mo-ornament-layer`、`mo-ornament-content` 作为装饰层 CSS contract。
- `mo-node-running`、`mo-node-waiting`、`mo-scan-line` 作为基础动效。

因此本轮应当**扩展现有 ornament contract**，而不是另起一套样式系统。

### 2.2 已有 OrnamentLayer，但能力不足

当前已有：

```text
apps/web/src/components/common/visual/OrnamentLayer.tsx
apps/web/src/components/common/visual/ornamentTypes.ts
apps/web/src/components/common/visual/VisualGuideCard.tsx
```

现有 `OrnamentLayer` 主要支持：

```ts
blueprint | constellation | manuscript | handoff | route | none
```

但当前部分页面或节点已经开始使用更业务化的值，例如：

```tsx
ornament="research-flow"
variant="halo"
motion="draw"
size="sm"
```

这说明当前代码已经朝“插画式装饰系统”走了一步，但类型、组件能力和页面接入尚未完整统一。

### 2.3 Workflow 仍然是标准 ReactFlow 横排图

当前 `WorkflowPage.tsx` 使用：

```tsx
<ReactFlow ... fitView>
  <Background />
  <Controls />
</ReactFlow>
```

节点布局来自 `buildStepGraph.ts`，核心参数是：

```ts
const H_GAP = 280
const V_GAP = 120
position: { x: d * H_GAP, y: i * V_GAP }
```

如果大部分步骤深度连续且每层一个节点，视觉上就会变成一条横线。这正是截图里“方框排成一条线”的原因。

### 2.4 StepNode 已有状态装饰雏形

当前 `StepNode.tsx` 已经尝试在 running / waiting_user 节点里加入 `OrnamentLayer`：

```tsx
running -> research-flow + draw
waiting_user -> halo + pulse
```

但现有 `OrnamentLayer` 类型不完整，且节点本身还没有“完成后由线稿变填充/真实图案”的状态变化。

### 2.5 Drawer 交互过重

当前 `WorkflowPage.tsx` 点击节点调用 `openDrawer(step)`，右侧 `SupportingDrawer` 使用固定定位、全屏遮罩、背景滚动锁定。该模式适合移动端和强审批，但不适合作为桌面端的默认节点详情阅读方式。

---

## 3. 目标

### 3.1 体验目标

让 MO 前端从“干净但空”的工具页面，升级为“有研究感、插画感、引导感”的调研工作台。

用户进入页面时，应能感受到：

- 页面四周有轻量的线稿装饰，而不是只有卡片内部有一点图案。
- 图案不遮挡文字，不抢主信息，但能形成品牌记忆。
- 工作流不是一排方框，而像一条调研旅程路径。
- 等待执行时有明确的视觉反馈：当前步骤在动，下一步可预期，完成后有变化。
- 点击节点不会突然被大面积抽屉遮住主流程。

### 3.2 产品目标

1. 建立一套可复用的 **MO 插画式线稿组件体系**。
2. 在页面背景四周加入 **不影响阅读的边缘点缀**。
3. 重构工作流画布为 **research journey canvas**。
4. 优化 waiting / running / completed 状态的视觉表现。
5. 优化节点详情展示，桌面端默认非模态，移动端保留 Drawer。

---

## 4. 设计方向

### 4.1 视觉参考关键词

参考用户之前提供的图例，提炼为以下关键词：

- 手：引导、交接、触达、操作入口。
- 天使环 / halo：等待、审批、保护、提醒。
- 星星：关键发现、完成反馈、闪光点。
- 飞鸟：任务推进、研究结果流动、完成后的释放感。
- 羽翼：报告生成、结果升维、最终输出。
- 线稿：低干扰、轻量、可动画、可作为背景。
- 从线稿到填充：完成感、状态变化、过程转化。

### 4.2 页面背景放置原则

背景图案不能集中在正中间。应该放在页面四周和空白边缘：

| 区域 | 图案建议 | 用途 |
|---|---|---|
| 左上边缘 | 星星、飞鸟、小轨迹 | 引导进入页面 |
| 右上边缘 | halo、手、轻量弧线 | 状态提示、行动入口 |
| 左下边缘 | 手、羽翼、半透明线条 | 支撑页面重量，避免底部空 |
| 右下边缘 | 飞鸟、星星、完成印记 | 任务结束和报告感 |
| 卡片空白区 | 小型 halo、route、spark | 补充语义，不压正文 |
| 流程图背景 | 手、halo、飞鸟、轨迹线 | 增强旅程感 |

禁止把大图案放在：

- 正文段落正下方。
- 表单输入框后方。
- ReactFlow 节点正后方高对比区域。
- Drawer / Dialog 遮罩中间。

---

## 5. 需求范围

## 5.1 R1：全局页面边缘插画背景

新增 `PageOrnamentField`，在页面外层渲染四周装饰。

### 需求

1. 在 `AppLayout` 的 main 内容区内加入 page-level ornament field。
2. 装饰元素必须位于内容层后方，`pointer-events: none`，`aria-hidden`。
3. 桌面端显示四周装饰；平板端降低密度；移动端只保留极少量或关闭。
4. 支持按页面场景切换：
   - `task-create`
   - `plan-review`
   - `workflow`
   - `comparison`
   - `report`
   - `history`
5. 默认不要放在页面正中间。

### 验收

- 工作流页截图中，除顶部卡片外，页面左右边缘和底部也能看到线稿元素。
- 滚动页面时，装饰不会遮挡卡片文字、按钮、输入框。
- 点击、hover、表单操作不受影响。

---

## 5.2 R2：扩展线稿图案库

扩展 `OrnamentLayer` 和 `ornamentTypes`。

### 新增图案类型

```ts
export type OrnamentVariant =
  | 'blueprint'
  | 'constellation'
  | 'manuscript'
  | 'handoff'
  | 'route'
  | 'hand'
  | 'halo'
  | 'wing'
  | 'bird'
  | 'star'
  | 'spark'
  | 'moon'
  | 'research-flow'
  | 'completion-bloom'
  | 'none'
```

### 新增动效类型

```ts
export type OrnamentMotion =
  | 'none'
  | 'float'
  | 'pulse'
  | 'draw'
  | 'orbit'
  | 'settle'
```

### 新增尺寸类型

```ts
export type OrnamentSize = 'sm' | 'md' | 'lg' | 'xl' | 'page'
```

### 验收

- `WorkflowPage.tsx` 和 `StepNode.tsx` 当前使用的 `research-flow`、`halo`、`motion`、`size` 必须类型合法。
- `npm run build` 不应因 ornament 类型不匹配失败。
- 图案全部为内联 SVG，不新增大体积图片资源。

---

## 5.3 R3：工作流画布背景升级

新增 `FlowOrnamentBackdrop`，用于 ReactFlow 背景内的插画装饰。

### 需求

1. 在流程图背景四周放置低透明度线稿元素：
   - 左上：hand / star
   - 右上：halo / bird
   - 左下：wing / route
   - 右下：completion-bloom / bird
2. 当前 running 节点附近显示轻量运动轨迹。
3. completed 数量增加时，背景里出现更多“填充感”的完成图案。
4. 背景图案不能压在节点正文上。
5. 支持 reduced motion。

### 验收

- 未开始时：画布背景有淡线稿，但不抢眼。
- 执行中：当前节点附近有轻微脉冲或描线动画。
- 有节点完成后：画布角落出现更实的 star / bird / bloom 反馈。
- 所有背景装饰不影响 ReactFlow 拖拽、缩放、点击节点。

---

## 5.4 R4：工作流布局从“一条横线”变为“旅程路径”

当前节点过于线性，需要改成更有节奏的布局。

### 需求

1. 保留依赖关系，但视觉布局采用 serpentine / journey 方式。
2. 节点不再全部贴在同一水平线。
3. 边可以使用 `smoothstep` 或曲线风格。
4. 6 个节点时推荐形成两行或弧形路径。
5. 默认 fitView 不要把节点缩得太小，也不要压到底部。

### 验收

- 6 个节点不应一字排开贴近画布底部。
- 用户能看出“从左到右、由上到下”的流程走向。
- 当前 running 节点视觉优先级最高。
- completed 节点有明显但不过度的完成反馈。

---

## 5.5 R5：节点卡片状态视觉升级

### 需求

不同状态需要有不同视觉语言：

| 状态 | 视觉表现 |
|---|---|
| pending | 低对比线稿卡片，轻量边框 |
| running | 蓝色描线动画、轻微 glow、轨迹线 |
| waiting_user | halo / 手势提示，琥珀色脉冲 |
| completed | 从线稿转为更实的图案，如填充 star / bird / check seal |
| failed | 红色断线、警示图标，不使用可爱图案 |
| skipped | 降低透明度，保持可读 |

### 验收

- completed 节点不只是 badge 改色，而应有“完成后变化”的视觉反馈。
- waiting_user 节点用户一眼能看出需要操作。
- running 节点动效不能过度，不影响读标题。

---

## 5.6 R6：等待过程交互感升级

### 需求

新增或扩展 `InteractiveWaitingGuide`：

1. 显示当前步骤标题。
2. 显示当前步骤正在做什么，例如“读取仓库资料”“分析代码结构”。
3. 显示下一步预告。
4. 使用手、halo、飞鸟、星星等线稿做轻量动画。
5. 用于：
   - Workflow 执行中。
   - QueryState loading。
   - 报告生成中。
   - 等待用户审批。

### 验收

- 用户等待时，不只是看到 skeleton，而是知道系统在做什么。
- 至少工作流页 running 状态有专门的 waiting guide。
- reduced motion 下动画关闭，但内容仍完整。

---

## 5.7 R7：节点详情展示不再“突脸”

### 需求

1. 桌面端点击流程节点，不默认打开全屏遮罩 Drawer。
2. 桌面端应在右侧 `SupportingPanel` 展示节点详情。
3. Drawer 仅用于移动端，或用户主动点击“展开详情”。
4. 右侧详情卡片应该轻量、可读，不遮挡主流程。
5. 保留审批操作，但操作按钮要清楚区分。

### 验收

- 桌面端点击节点后，流程图仍然可见、可操作。
- 不出现大面积灰色遮罩覆盖主画布。
- 移动端仍可用 Drawer 查看详情。

---

## 6. 页面应用策略

### 6.1 WorkflowPage

优先级最高。

应实现：

- 页面四周背景装饰。
- Workflow canvas 内部装饰背景。
- 节点 journey layout。
- running / waiting / completed 状态动效。
- 桌面 inline detail panel。

### 6.2 TaskCreatePage

保留现有卡片，但增加页面边缘背景：

- 左下手势。
- 右上 halo。
- 右下飞鸟。

表单区域不能有高透明度装饰。

### 6.3 PlanReviewPage

适合使用：

- route / hand / halo。
- 审批等待时使用 halo pulse。

### 6.4 ReportPage

适合使用：

- wing / star / manuscript。
- 报告完成后使用更实一点的 completion-bloom。

### 6.5 ComparisonPage

适合使用：

- constellation / route / star。
- 不要干扰矩阵阅读。

---

## 7. 非功能要求

### 7.1 性能

- 所有线稿使用内联 SVG。
- 页面级装饰元素数量桌面端不超过 8 个。
- 单个 SVG path 数量保持低复杂度。
- 动画使用 CSS transform / opacity / stroke-dashoffset，不触发布局重排。

### 7.2 可访问性

- 装饰图案全部 `aria-hidden="true"`。
- 装饰层 `pointer-events: none`。
- 不使用纯动画表达关键业务信息。
- `prefers-reduced-motion: reduce` 下关闭或极弱化动画。

### 7.3 可维护性

- 图案只定义在 `components/common/visual`。
- 页面只声明场景和少量参数，不直接写复杂 SVG。
- 业务状态到视觉状态的映射集中管理。
- 不在页面 JSX 中散落硬编码 SVG。

---

## 8. 成功标准

### 8.1 视觉成功标准

1. 截图中页面四周明显有线稿点缀，而不是只在顶部卡片出现。
2. 线稿图案符合手绘、轻量、研究感风格。
3. 工作流不再是一条直线方框。
4. 节点完成后有可见的视觉变化。
5. Drawer 不再默认突脸遮住桌面端流程图。

### 8.2 工程成功标准

1. `npm run build` 通过。
2. `npm run lint` 通过。
3. ornament 类型统一，不存在 `variant="halo"` 但类型不支持的问题。
4. ReactFlow 节点点击、拖拽、缩放不被背景装饰影响。
5. reduced motion 下可用。

---

## 9. 本轮不做

- 不修改后端 API。
- 不修改报告正文生成逻辑。
- 不引入复杂 3D、Canvas、Lottie、大图片资源。
- 不把装饰图案放进用户可复制报告正文。
- 不为了好看牺牲阅读可用性。

---

## 10. PRD 结论

本轮不是再给卡片加几条线，而是要把 MO 的前端从“卡片式后台页面”升级为“有研究旅程感的工作台”。

核心方向：

```text
页面四周：手 / 飞鸟 / 星星 / halo / 羽翼线稿点缀
流程图背景：研究旅程插画轨迹
节点状态：pending 线稿、running 描线、waiting halo、completed 填充图案
节点详情：桌面右侧非模态，移动端 Drawer
等待过程：有当前步骤、有下一步、有轻量动画
```

只有这样，用户才会在视觉上感知到：MO 不是普通表格后台，而是一个正在帮助他完成调研的 AI research workspace。
