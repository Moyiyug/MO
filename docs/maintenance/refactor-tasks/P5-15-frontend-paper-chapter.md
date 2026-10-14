# P5-15 前端：论文章卡片与步骤上的"论文依据"

> 设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。分支：`feature/p5-papers`。代码根目录 `apps/api/mo_api/`。
> 对应：设计 §9。前置：P5-14。规模：M（2 个提交）。
> **测试规则：**CI 额度用完了，只在本地跑本任务 §6 的相关测试；全套只在阶段结束或合并前跑（设计 §12）。测试一律离线（respx / 假网关 / 假嵌入），不发起真实网络或付费调用。
> 前端测试命令：`cd apps/web && npx vitest run src/features/report/papers src/features/report/mechanism && npm run lint`。**本任务结束时**再跑一次前端全套：`npm run test:contracts && npm run test:unit && npm run lint && npm run build`。

## 1. 目标
1. `types/reportV3.ts` 加 `PaperScoutResult`、`PaperPick`、`PaperCard`、`CardField`、`KeyNumber`、`StepPaperLink`，与后端 1:1，`ReportSnapshot` 加 `papers?: PaperScoutResult | null`。
2. `features/report/papers/PaperChapter.tsx`、`PaperCard.tsx`：在 `ReportArticle.tsx` 里 `MechanismChapter` 之前渲染。
3. 机制步骤卡显示"论文依据"角标，点击滚到对应论文卡。

## 2. 背景
- 先例：`features/report/mechanism/MechanismChapter.tsx`（怎么从 snapshot 取字段、怎么挂到 `ReportArticle`、侧栏目录怎么加条目，`rg -n "MechanismChapter\|它内部怎么运作" apps/web/src`）。
- 样式：Tailwind 4，跟机制卡片保持一致（同样的卡片边框、标题字号、徽标样式），**不新增依赖**。
- 后端字段名以 `models/paper.py` 为准；前端契约测试在 `apps/web/tests/*.test.mjs`，看是否有"类型与后端样例一致"的契约测试，如有就加论文样例。

## 3. 涉及文件
| 文件 | 改动 |
|---|---|
| `apps/web/src/types/reportV3.ts` | 加类型 |
| `apps/web/src/features/report/papers/PaperChapter.tsx`、`PaperCard.tsx`、`paperLabels.ts` | 新建 |
| `apps/web/src/features/report/papers/PaperChapter.test.tsx` | 新建 |
| `apps/web/src/features/report/components/ReportArticle.tsx` | 渲染论文章、目录条目"论文怎么说" |
| `apps/web/src/features/report/mechanism/` 下的步骤卡组件 | 加可选 prop `paperLink?: {title, quote, anchorId}` |

## 4. 步骤
### 提交 1：类型 + 论文章
- 每张卡：角色徽标（原始论文/综述/基准评测/相关工作）、标题（外链，`target="_blank" rel="noreferrer"`）、年份 · venue、"为什么选它"（灰底一行）、五个字段（问题、方法、为什么这样设计、实验条件、局限），关键数字表格；每个已核对字段右侧一个"原文"小按钮，展开显示英文 quote 和节名。
- 未核对字段显示"未核对"灰字；`abstract_only` / 模板卡在标题旁显示"只读到摘要"。
- 顶部一句总述（同后端 §8 第 1 段）；`source_status` 里非 ok 的来源用小字列出"暂不可用：…"。
- 底部 `<details>`："没选的论文和原因"。
- `status === "skipped"`：只显示一行提示；`papers` 为空/undefined：不渲染，目录也不出现。
- 卡片 id：`paper-${paper_key 中非字母数字替换为 -}`。

### 提交 2：步骤角标
- `MechanismChapter` 拿到 `snapshot.papers?.step_links`，按 `(repo_url, step_id)` 查到链接，传给步骤卡；步骤卡底部显示"论文依据：{论文短标题(≤30字)} — {quote 前 80 字}"，点击 `document.getElementById(anchorId)?.scrollIntoView({behavior:"smooth"})`。

## 5. 不要碰
不用 `@xyflow/react`；不改流程图 SVG；不改工作流页面。

## 6. 测试（vitest + testing-library，用手写夹具 `papers/fixtures.ts`，P5-16 会换成后端导出的金样）
- `renders summary and cards in role order`、`hides unverified field text`、`shows abstract-only badge`、`skipped shows one line`、`absent papers renders nothing and no nav item`、`quote toggle`、`rejected list in details`。
- 机制：`step card shows paper link and scrolls`（mock scrollIntoView）。

## 7. 验收
- [ ] 相关测试和 lint 通过；任务结束时前端全套（contracts、unit、lint、build）本地通过。

## 8. 回滚
撤销两个提交。

## 9. Grok Build 提示词
```text
任务 P5-15：按 docs/maintenance/refactor-tasks/P5-15-frontend-paper-chapter.md 加前端类型、features/report/papers/PaperChapter 与 PaperCard（在机制章之前渲染），以及机制步骤卡上的"论文依据"角标。照 MechanismChapter 的写法，不加依赖。两个提交，结束时本地跑前端全套。提交 "P5-15 (n/2): ..."。
```
