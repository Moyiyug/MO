# 开题 Hub 打磨设计（2026-10-24）

## 目标

把开题入口做成更接近 Gemini 首页的干净开始页：淡色轮换背景、MO 品牌标、对话框下浮卡「最近」、全部历史进独立路由并用右下→左上「掀布」过渡；知识地图小地图默认收起、需要时再展开成带标题的明确面板。

## 已确认决策

| 项 | 决策 |
|----|------|
| 背景 | 很淡的谷歌蓝/红/黄/绿中心缓慢轮换（约 12–16s）；`prefers-reduced-motion` 时静态淡蓝 |
| 品牌 | 问候区用现成 `MoMark`，不用指南针 |
| 最近 | 输入框下方最多 4 张浮卡；无开题时不硬塞空卡 |
| 历史入口 | 去掉右上角「历史」弹层；从浮卡区「展开全部」进入 |
| 历史路由 | 新路由 `/proposals/history`（可前进后退） |
| 进历史过渡 | **不是翻页**：一块布从**右下角往左上角**对角掀开；减动效时短淡入 |
| 历史页形态 | 顶栏返回 + 标题 + 搜索；卡片网格（非笔记表/文档库） |
| 方案基线 | A + 更戏剧的掀布（非 book curl） |
| 小地图 | 默认不展示；按钮「小地图」展开带标题面板；约 200×140；可再收起；节点 ≤3 可不显示按钮 |

## 范围

### In

1. **`/proposals` 首页**（`ProposalListView` + `proposal.css`）
   - 全页 soft-rotate 径向渐变动画（四色）
   - Hero：`MoMark` + 现有文案/输入/深度档/CTA
   - Recent：浮卡（标题、阶段 pill、相对时间）；「展开全部」→ `/proposals/history`
   - 删除 `historyOpen` 弹层与右上角「历史」按钮

2. **`/proposals/history` 历史页**
   - 新路由 + `routePaths` + lazy route 组件（可与 list 同文件拆 view，或独立 `ProposalHistoryView`）
   - 顶栏：返回 `/proposals`、标题「全部开题」、搜索
   - 主体：可搜索的卡片网格（标题、想法一行摘要、阶段、更新时间）→ 点击进 `conversation_id`
   - 与笔记列表视觉区分：卡片网格 + 开题阶段语义，不用表格/文件库排版

3. **掀布过渡**
   - 进入 history 时：覆盖层从右下→左上 clip/mask 掀开，露出历史页
   - 返回首页：反向或短淡出（实现时二选一并在计划里写死；默认反向掀回）
   - `prefers-reduced-motion: reduce`：300ms opacity 淡入淡出，无掀布

4. **KnowledgeMap MiniMap**
   - 默认不渲染展开的 `MiniMap`
   - 右下角 toggle 按钮文案「小地图」
   - 展开：带 header「小地图」+ 关闭的面板，内嵌现有 MiniMap（色：掌握绿 / 缺口橙 / 未检查灰）
   - 节点数 ≤3：不显示按钮（也无面板）

### Out

- 笔记列表本身的大改
- 改开题五阶段业务逻辑
- 安装 Grok Build
- 服务端 API 变更（仅用现有 `useProposals`）

## 架构 / 组件

```
/proposals                    → ProposalListView (hub)
/proposals/history            → ProposalHistoryView (cards + search)
                              ↘ 共享：displayTitle、STAGE_ZH、openProposal、卡片子组件（建议 ProposalCard）
KnowledgeMap                  → MiniMapPanel（collapsed | expanded）
```

- 路由：在 `router.tsx` / `routePaths.ts` 增加 `proposalsHistory`
- 样式：继续落在 `proposal.css`（`.mo-pr-gemini*`、新增 `.mo-pr-history*`、`.mo-km-minimap-panel*`、背景 `@keyframes`）
- 掀布：CSS `clip-path` 或 mask 动画（优先 CSS；若不够再轻量 Web Animations）；避免依赖重 3D 库

## 数据流

- 两页均 `useProposals()`；客户端按 `updated_at` 排序；历史页本地 filter 搜索
- 创建开题仍走现有 `useCreateProposal` → navigate conversation

## 动效细节（掀布）

- 方向：锚点在**右下**，掀向**左上**（对角线）
- 时长：约 450–650ms，ease-out；可打断（快速连点以最终路由为准）
- 帷幕层可用浅表面色或与 hub 同系淡渐变，掀开后卸掉以免挡点击
- 减动效：无 clip 动画

## 小地图细节

- 展开态 `aria-expanded`、面板 `role="dialog"` 或 `group` + `aria-label="小地图"`
- 保留 MiniMap `pannable` / `zoomable` 与既有 `nodeColor`
- 面板尺寸约 200×140（含标题栏后整体可略高）

## 错误 / 空态

- 列表 loading：现有 `LoaderBlock`
- 列表 error：危险 callout
- Hub 无数据：一句轻提示，无空卡
- History 无匹配：搜索无结果文案

## 测试

- 路由：`/proposals/history` 可直达；返回回 hub
- Hub：无「历史」弹层；浮卡 ≤4；MoMark 在 DOM
- MiniMap：默认无 `.react-flow__minimap`（或等价）；点按钮后出现；≤3 节点无按钮
- `prefers-reduced-motion`：无长时间动画类（抽测或 CSS 媒体查询存在即可）
- 现有 ProposalPanel / KnowledgeMap 单测不回归

## 成功标准

1. 截图：hub 有淡色背景 + MO 标 + 浮卡，无右上历史弹层
2. 截图/录屏：进 history 为右下→左上掀布（或减动效淡入）
3. 截图：history 为卡片网格且明显异于笔记页
4. 截图：KM 默认无小地图缩略；展开后有「小地图」标题面板
5. 合入 `feature/proposal`（或经确认的目标分支）并在约定时推远程

## 实现顺序（供后续 plan）

1. Hub 视觉：背景动画 + MoMark + 浮卡 + 移除历史弹层
2. History 路由与卡片页
3. 掀布过渡
4. MiniMap 默认收起面板
5. 真机截图验收 → 推送
