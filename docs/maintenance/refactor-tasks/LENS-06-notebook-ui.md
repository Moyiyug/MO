# LENS-06 笔记本快切、草稿保护与运行展示

> 前置：LENS-02～05。依据：[设计 §6](../2026-10-21-notebook-lens-design.md#6-交互规格)。PRD F-016/P-010。规模 M，6a/6b/6c。路径相对 `apps/web/`。

## 1. 目标

笔记本提供清晰的视角快切，设置互不覆盖；用户知道当前运行用哪个视角，切换不丢输入、学习进度或历史内容。

## 2. 背景

NotebookLayout 的 guided 切换使用整对象 PUT；NotebookSettingsDialog 用 `key=dataUpdatedAt` 重挂表单并在读取失败时给默认值，都会干扰本功能。AgentComposer 存在已知 effect lint；不能把扩大整改当作本次必要范围。

## 3. 涉及文件

`src/api/notebooks.ts`、`src/types/notebook.ts`、现有 Agent types/API/event reducer（只同步 02 的快照投影）；`src/features/notebook/{NotebookLayout,NotebookSettingsDialog,NotebookCreateView,StudioPanel,GuidedLearningView}.tsx`；`features/agent/components/AgentComposer.tsx` 与实际消息快照展示组件；05 的公共选择器。使用 `rg` 找所有 `useUpdateNotebookSettings`、消息发送/建议问题、Studio start、Guided start/restart 入口。测试扩展 `notebook.test.tsx`、`guided.test.tsx`、StudioPanel 对应测试，新建设置表单行为测试。

## 4. 步骤与提交

- [ ] 6a 第一方设置全部改字段 PATCH，包括 guided 开关；hook 使用唯一 query key 和 notebookId mutationKey，暴露该本共享的 saving/reconciling/conflict 状态，不新建服务端偏好 store。
- [ ] 替换 dataUpdatedAt 重挂：首次读成功初始化，未 dirty 时可同步新数据；dirty 时保留草稿和焦点，提示外部更新。保存只发送 dirty 字段及打开表单时基于的 revision。
- [ ] 6b 输入区上方添加“关注：… ▾”快切，放入 NotebookLayout 共用区域；移动端 portal/对话框不裁切、不挤来源按钮。复用 05 文案，归档只读。
- [ ] 设置保存状态的动作守卫覆盖所有新运行入口：普通发送、建议问题、重新回答/继续、Studio 磁贴及折叠栏、Guided start/restart。保存未确定前暂缓这些新动作；不取消已有生成、不影响来源/历史阅读。
- [ ] 保存超时进入结果待确认，保持依赖动作锁定；首次 GET 旧 revision 不得认定失败。目标字段都达成则成功，revision 变了但不符则冲突；读失败提供“重新确认”。允许用户原样重试同一 expected_revision 的 PATCH，CAS 单赢家，不能刷新 revision 后后台覆盖。
- [ ] 快切与设置表单共用变更门控；409 保留草稿。用户选择载入最新版并明确放弃草稿后重置；跨标签通知只触发 GET，不把广播值直接写为真相。
- [ ] 6c 接收响应/GET active turn/消息历史显示持久快照。开始前显示未来默认，运行中显示“本次使用”；切换后刷新、审批等待和首 token 前也仍是原快照。旧未记录历史不贴伪造标签。
- [ ] Studio 用户按钮统一表达“按当前设置重新生成”，创建新 note，不冒称恢复原运行。Guided retry 旧 session，restart 新 session；提示旧路线沿用旧视角，保留 mastery。
- [ ] 相关行为测试、types、改动文件 lint 和审阅；分片本地提交。不要一边写功能一边无依据微调其他页面。

## 5. 不要碰

不重跑/改写历史输出，不通过前端传任意快照覆盖服务器；不改审批卡样式、任务三栏、来源发现；不顺带重构 Composer 存量 effect 行为。若触及它产生新失败则应修本次回归并说明。

## 6. 测试

在 `apps/web`：

```powershell
npm.cmd exec -- vitest run src/features/notebook/notebook.test.tsx src/features/notebook/guided.test.tsx src/features/notebook/LensSelector.test.tsx
npm.cmd exec -- tsc -p tsconfig.app.json --noEmit
```

另点名运行本次新增的 NotebookSettingsDialog/快切/Studio/Agent 投影行为测试，并在记录写出实际路径。至少覆盖 dirty 表单 refetch 不丢焦点、跨标签、409、重复点击、保存超时→GET 旧值→晚提交、未知结果动作锁定、所有旁路入口、旧数据、归档、首 token 前刷新、审批等待、生成中切换、Guided mastery 保留。

## 7. 验收

- [ ] 设置不互相覆盖，错误与未知状态不伪装成功；草稿与焦点不丢。
- [ ] 新运行门控跨入口一致，已有运行不被影响；刷新使用持久快照。
- [ ] 三端布局/键盘/播报符合设计，M3 令牌无新增旧样式。

## 8. 回滚

回退 UI/接口消费但保留新服务端数据，旧 PUT 兼容保证旧 UI 可读写；不清笔记或输入草稿。

## 9. Grok Build 提示词

```text
实施 LENS-06，完整执行 6a/6b/6c，尤其字段 PATCH、dirty/409/晚提交对账和跨入口动作守卫。快照必须取持久 API，不能从当前 lens 猜；只用 M3。先行为测试再实现，跑 §6 和相关 lint，审阅后本地提交，继续 INDEX。
```
