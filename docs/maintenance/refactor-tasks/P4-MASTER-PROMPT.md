# P4 总目标提示词与索引：仓库工作流与机制解读

> 日期：2026-10-12。设计：[../2026-10-12-repo-workflow-explainer-design.md](../2026-10-12-repo-workflow-explainer-design.md)。
> 基线：`master`，提交到分支 `feature/p4-mechanism`。P4 代码统一提交到分支 `feature/p4-mechanism`，再开一个指向 master 的**草稿 PR**，这样 CI 才会跑。合并由负责人决定。（这几份文档本身是负责人要求直接提交到 master 的；代码是否也直接进 master，留给负责人决定，见设计 §11。）
> 代码状态：P4-01 的代码可以照抄（已在临时工作树验证）；其余任务给的是签名和规则，属于“草图”，实施时先用 `rg` 核对引用位置。
> 用法：把 §2 整段粘贴给 Grok Build；每个任务的细节都在各自文件里。**一次只做一个任务（L/M 任务一次只做一步）。**

## 1. 顺序与依赖

| 序 | 任务 | 内容 | 前置 | 规模 | 付费 |
|---|---|---|---|---|---|
| 1 | [P4-01](P4-01-mechanism-models-and-settings.md) | 数据模型与开关 | — | S | 否 |
| 2 | [P4-02](P4-02-source-snapshot-and-locations.md) | 快照读取与行号 | P4-01 | S | 否 |
| 3 | [P4-03](P4-03-symbol-index.md) | 符号索引（ast + tree-sitter） | P4-02 | M | 否 |
| 4 | [P4-04](P4-04-repo-map-ranking.md) | 仓库地图（PageRank） | P4-03 | S | 否 |
| 5 | [P4-05](P4-05-entry-points-and-vector.md) | 选路径与入口（规则 + 向量）；夹具仓库 | P4-04 | M | 否 |
| 6 | [P4-06](P4-06-binding-bridge.md) | 跨语言绑定桥 | P4-05 | M | 否 |
| 7 | [P4-07](P4-07-bounded-trace.md) | 有界追踪与步骤计划 | P4-06 | M | 否 |
| 8 | [P4-08](P4-08-llm-explain-prompts.md) | recipe、提示词与 strict schema | P4-07 | M | 否（假网关） |
| 9 | [P4-09](P4-09-validate-and-fallback.md) | 校验与模板回退 | P4-08 | M | 否 |
| 10 | [P4-10](P4-10-persistence-and-evidence.md) | 迁移 0004 与证据 | P4-09 | M | 否 |
| 11 | [P4-11](P4-11-orchestrator-and-node-hook.md) | 编排器与节点挂载（开关默认关闭） | P4-10 | M | 否 |
| 12 | [P4-12](P4-12-report-integration.md) | 报告快照、对齐、markdown 渲染（留图钩子） | P4-11 | M | 否 |
| 12A | [P4-12A](P4-12A-mechanism-figure-svg.md) | 论文插图式流程图：布局 + 确定性 SVG + 导出嵌图 | P4-12 | M | 否 |
| 13 | [P4-13](P4-13-frontend-types-and-flowchart.md) | 前端类型、骨架与 React SVG 流程图（不用 @xyflow/react） | P4-12A | M | 否 |
| 14 | [P4-14](P4-14-frontend-cards-and-compare.md) | 卡片、图下点击展开与并排对比 | P4-13 | M | 否 |
| 15 | [P4-15](P4-15-offline-regression-fixtures.md) | 离线回归、SVG 金样与前端夹具 | P4-14 | S | 否 |
| 16 | [P4-16](P4-16-paid-acceptance.md) | 真实验收【付费停止点 S4】 | P4-15 | S | **是，需负责人授权** |

> 流程图方案（2026-10-12 负责人决定）：报告里的流程图是**论文插图式静态 SVG**（竖向步骤、编号 + 图注、两仓同步骤同一行、差异高亮、点击在图下展开卡片），后端出布局和 SVG，页面与导出同一张图。本功能**不用 `@xyflow/react`**，导出默认不含 mermaid。

## 2. 总目标提示词（≤15 行）

```text
你在仓库 MO。目标：按 docs/maintenance/refactor-tasks/P4-MASTER-PROMPT.md §1 的顺序实施 P4-01～P4-15（含 P4-12A），提交并推送到分支 feature/p4-mechanism。
开始前：git fetch；分支不存在就从 master 新建，并开一个指向 master 的草稿 PR；已存在就 checkout 后 pull --ff-only；git status 必须干净；按 git log 的 "P4-xx" 前缀和 docs/context/MO_Process.md 找到下一个未完成的任务。
每个任务：完整读该任务文件 → 按 §4 一次做一个提交 → 只跑 §6 列出的测试 → 提交信息 "P4-xx (n): ..." → git push → 等 CI 变绿后再做下一个。
红线：只改任务 §3 列出的文件；不删除、不放宽已有测试；不 push master，不 merge，不 force push，不改历史；
不发起真实模型或网络调用，不读、不打印 .env 和密钥；不碰 runtime/ 下的真实数据库。
停止并报告：前置任务没完成、CI 连续两次红、需要改 §3 以外的文件、走到 P4-16（付费，需要负责人授权）。
每完成一个任务，在 docs/context/MO_Process.md 追加一条带日期的记录：做了什么、跑了哪些命令。
```
