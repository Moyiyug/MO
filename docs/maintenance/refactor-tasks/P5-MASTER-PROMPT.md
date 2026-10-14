# P5 总目标提示词与索引：论文调研（Paper Research v2）

> 日期：2026-10-14。设计：[../2026-10-14-paper-research-design.md](../2026-10-14-paper-research-design.md)。
> 基线：**P4 合入 master 之后的 master**（P5 依赖 `services/mechanism/*` 和迁移 0004）。P5 代码提交到分支 `feature/p5-papers`，再开一个指向 master 的**草稿 PR**。合并由负责人决定。（这几份文档本身是负责人要求直接提交到 master 的。）
> 代码状态：各任务给的是签名和规则，属于"草图"，实施时先用 `rg` 核对引用位置。
> 用法：把 §2 整段粘贴给 Grok Build；每个任务的细节都在各自文件里。**一次只做一个任务（M 任务一次只做一个提交）。**
> **测试规则：GitHub Actions 额度已用完（11 月 1 日恢复），CI 不会跑。每个任务只在本地跑该任务 §6 的相关测试；全套只在 P5-12、P5-15、P5-16 结束时和合并前本地跑。**

## 1. 顺序与依赖

| 序 | 任务 | 内容 | 前置 | 规模 | 付费 |
|---|---|---|---|---|---|
| 1 | [P5-01](P5-01-paper-models-and-settings.md) | 数据模型与开关 | P4 已合入 | S | 否 |
| 2 | [P5-02](P5-02-paper-source-layer.md) | 来源层：接口、HTTP（预算/节流/退避）、注册表与探测 | P5-01 | M | 否 |
| 3 | [P5-03](P5-03-arxiv-source.md) | arXiv 来源 | P5-02 | S | 否 |
| 4 | [P5-04](P5-04-openalex-s2-crossref-sources.md) | OpenAlex / Semantic Scholar / Crossref + 记录合并 | P5-03 | M | 否 |
| 5 | [P5-05](P5-05-paper-cache-tables.md) | 迁移 0005：论文缓存与结果表 | P5-04 | M | 否 |
| 6 | [P5-06](P5-06-repo-citation-extraction.md) | 从仓库 README/CITATION/bib 抽引用 | P5-05 | S | 否 |
| 7 | [P5-07](P5-07-candidate-collection.md) | 收集候选：种子 → 引用图 1 跳 → 关键词兜底 | P5-06 | M | 否（假网关） |
| 8 | [P5-08](P5-08-quality-filter-score-select.md) | **质量关**：硬淘汰、打分、选篇、中文理由 | P5-07 | M | 否 |
| 9 | [P5-09](P5-09-fulltext-and-sections.md) | 全文读取（arXiv HTML/PDF）与切节 | P5-08 | M | 否 |
| 10 | [P5-10](P5-10-card-extraction-llm.md) | 卡片抽取：recipe、提示词、strict schema | P5-09 | M | 否（假网关） |
| 11 | [P5-11](P5-11-card-validation-and-fallback.md) | 卡片核对（引文回原文）与模板回退 | P5-10 | M | 否 |
| 12 | [P5-12](P5-12-orchestrator-and-node-hook.md) | 编排器、证据、节点挂载（开关默认关）；**后端全套** | P5-11 | M | 否 |
| 13 | [P5-13](P5-13-mechanism-paper-links.md) | 论文 ↔ 机制步骤联动 | P5-12 | S | 否 |
| 14 | [P5-14](P5-14-report-integration.md) | 报告快照与"论文怎么说"渲染 | P5-13 | M | 否 |
| 15 | [P5-15](P5-15-frontend-paper-chapter.md) | 前端论文章与"论文依据"角标；**前端全套** | P5-14 | M | 否 |
| 16 | [P5-16](P5-16-offline-regression-fixtures.md) | 离线端到端回归与金样；**前后端全套** | P5-15 | S | 否 |
| 17 | [P5-17](P5-17-paid-acceptance.md) | 真实验收【付费停止点】 | P5-16 | S | **是，需负责人授权** |
| 18 | [P5-18](P5-18-domestic-mirror-sources.md) | 国内镜像来源（后续，等负责人给地址） | P5-17 | S～M | 否 |
| 19 | [P5-19](P5-19-user-paper-library.md) | 用户自己的论文库（后续，预留） | P5-17 | M | 否 |

> 开源约定（2026-10-14）：所有 API key 都是用户自填的可选环境变量（设计 §6.1），不填也要能跑。

## 2. 总目标提示词（≤15 行）

```text
你在仓库 MO。目标：按 docs/maintenance/refactor-tasks/P5-MASTER-PROMPT.md §1 的顺序实施 P5-01～P5-16，提交到分支 feature/p5-papers。
开始前：git fetch；确认 master 已含 P4（有 apps/api/mo_api/services/mechanism/），没有就停止报告；分支不存在就从 master 新建，已存在就 checkout 后 pull --ff-only；git status 必须干净；按 git log 的 "P5-xx" 前缀和 docs/context/MO_Process.md 找下一个任务。
每个任务：完整读该任务文件 → 一次一个提交 → 只在本地跑该任务 §6 的测试（CI 额度已用完，不等 CI）→ 提交信息 "P5-xx (n): ..."。
推送：本地攒提交，只在 P5-12、P5-15、P5-16 完成并本地跑过全套后各 push 一次（每次 push 都会发一封 CI 失败邮件）。第一次 push 后开指向 master 的草稿 PR。
红线：只改任务 §3 列出的文件；不删除、不放宽已有测试；不 push master，不 merge，不 force push，不改历史；
测试全部离线（respx/假网关），不发起真实网络或模型调用，不读、不打印 .env 和密钥；不碰 runtime/ 下的真实数据库。
停止并报告：前置没完成、同一测试修两次仍失败、需要改 §3 以外的文件、走到 P5-17（付费，需负责人授权）。
每完成一个任务，在 docs/context/MO_Process.md 追加一条带日期的记录：做了什么、跑了哪些测试。
```
