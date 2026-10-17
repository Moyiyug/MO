# P6-19 收尾：清理遗留、全套验证、手动走查、更新文档

> 前置：P6-01～P6-17 全部完成（P6-18 可选）。规模：S（1 个提交，纯清理；没有新功能）。**最后一次跑前端全套。**

## 1. 目标
1. 删掉前面任务留下的、已经没人用的样式和组件；
2. 前端全套（单元、契约、lint、构建）通过；
3. 按清单把整条流程手动走一遍并留证据；
4. 在设计方案文档和进度记录里写下"已实施"。

## 2. 背景（已核对）
- 可能变成无人使用的东西（**逐个用 `rg` 确认后才删**）：
  - `src/index.css` 的 `.mo-dim-table*`（P6-12 之后对比页改用 `.mo-data-table*`；`rg -n "mo-dim-table" src` 只剩 css 自己才能删）、`.mo-source-link*` 仍被 `EvidenceLinks` 使用，**不要删**；
  - `features/plan/components/PlanReadiness.tsx` 与 `features/plan/PlanReadiness.test.tsx`（P6-05 之后 `PlanReviewView` 不再用它；如果别处也没用，连测试一起删；`derivePlanReadiness` 在 `planReadiness.ts`，**要保留**）；
  - `components/common/StatusGuide.tsx` 仍被 `WorkflowStatusGuide` 等使用，**不要删**；
  - `components/common/visual/SectionRail.tsx`：P6-08 删了进度页的使用；`rg -n "SectionRail" src` 看是否还有别处用，没有则可删（连同 `visual/index.ts` 的导出）。
- `tests/*.test.mjs`（契约测试）检查 `.mo-ornament-*`，别误删。

## 3. 涉及文件
按 §2 的 `rg` 结果确定；预期最多涉及：`src/index.css`、`src/features/plan/components/PlanReadiness.tsx`、`src/features/plan/PlanReadiness.test.tsx`、`src/components/common/visual/SectionRail.tsx`、`src/components/common/visual/index.ts`；文档：`docs/maintenance/2026-10-17-frontend-redesign.md`、`docs/context/MO_Process.md`。

## 4. 步骤
1. 逐项 `rg` 确认引用，只删确认无人使用的（每删一项，立刻跑一次 `npx tsc -p tsconfig.app.json --noEmit`）。
2. 全套：
```bash
cd apps/web
npm run test:unit
npm run test:contracts
npm run lint
npm run build
```
   任何失败：先判断是不是本系列任务引入的；是就在本提交里修，**不得**删除或放宽测试。
3. 手动走查（用本地后端和一个真实或夹具任务，浏览器宽度分别 1500px 与 1100px），把每条的结果（通过/不通过 + 一句话）写进 `docs/context/MO_Process.md` 的当天记录：
   - [ ] 全站字体为系统中文无衬线；背景无网格；无黑色大块；最小字号 12px（P6-01～03）
   - [ ] 计划页：一张计划卡 + 待办行 + 底部大按钮；生成中也能选澄清（P6-04/05）
   - [ ] 进度页：时间线主视图；审批卡内嵌；流程图可选且不消失（P6-06～08）
   - [ ] 报告页：三栏；目录高亮；[n] 打开右栏依据；每章只有一行依据入口；证据卡无哈希（P6-09～11）
   - [ ] 对比页：结论条、DataTable、Markdown 粗体渲染正确（P6-12）
   - [ ] 质量门禁：先结论；无全大写代码；有下一步（P6-13/14）
   - [ ] 导航：计划/进度/报告/依据；依据页三标签（P6-15/16）
   - [ ] 骨架屏、完成提示、三条要点（P6-17）
   - [ ] （如果做了 P6-18）流程图自动布局
4. `docs/maintenance/2026-10-17-frontend-redesign.md` 末尾追加一节 `## 实施状态（P6）`：列出已完成的任务编号和提交；未完成/推迟的（例如"旧路由重定向到 /basis"、"导出用 SVG 图"、"节点起始时间需要后端提供"）逐条写明。
5. `docs/context/MO_Process.md` 追加一条带日期的记录（做了什么、跑了哪些命令、走查结果）。

## 5. 不要碰
任何功能代码（除非全套测试暴露的是本系列引入的回归）；后端；不要 push 到 master，不要合并。

## 6. 本地验证
同 §4 第 2 步（全套）。

## 7. 验收
- [ ] `npm run test:unit`、`test:contracts`、`lint`、`build` 全部通过；
- [ ] 手动走查清单全部有结果记录；
- [ ] `git diff --stat` 只有删除/文档改动。

## 8. 回滚
`git revert`。

## 9. Grok Build 提示词与提交信息
```text
任务 P6-19：按 docs/maintenance/refactor-tasks/P6-19-phase-end-cleanup.md 清理无人使用的样式和组件，跑前端全套，写走查记录和文档。提交 "P6-19: cleanup leftovers and record P6 results".
```
