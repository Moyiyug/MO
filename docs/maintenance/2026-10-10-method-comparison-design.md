# 方法比较章节重设计：结构化比较表 + 逐格证据 + 可比性规则

> 日期：2026-10-10。性质：设计文档（负责人已批准方向；§7 的 M1–M9 已于 2026-10-10 按建议确认）。代码基线：`master` `0d74c8c`。
> 任务：[P1-21](refactor-tasks/P1-21-method-comparison-table-model.md)、[P1-22](refactor-tasks/P1-22-method-comparison-table-fill.md)、[P1-23](refactor-tasks/P1-23-method-comparison-ledger.md)、[P1-24](refactor-tasks/P1-24-method-comparison-render-export.md)。
> 关联：证据账本（ARCH-001，[决定清单](2026-10-10-evidence-ledger-research-and-decisions.md) D3：方法比较中的数值指标与比较判断是关键论断）。

## 1. 负责人批准的方向

1. 章首一张比较表：每个方法一行；列含核心思路、关键指标（精度/速度/内存）、数据需求、开源代码、复现难度；**每个格子都引用来源**。
2. 明确比较条件（数据集、硬件、由谁测量）；条件不一致时标“不可直接比较”，不硬下结论。
3. 按场景给出建议，并输入“决策路径”章。
4. 解释论文之间的冲突及其条件差异。
5. 用 MO 自己的数据：仓库分析、维护活跃度、复现评估进表。

## 2. 现状（`master` `0d74c8c` 实测）

| 方面 | 现在的做法 | 问题 |
|---|---|---|
| 章节存在性 | `method_comparison` 是 8 个固定章之一（`models/report_v3.py:21-30`），标题“方法比较”（`services/report_v3_renderer.py:57`） | 章节总在，但内容只是散文 |
| 阅读版生成（现行主路径） | 大纲 → 每章证据包（`reader_report_pipeline.py:1256` `_packets`）→ 章节写作模型输出 `NarrativeSectionGeneration`：标题、导语、**最多 4 段散文**、少量列表（`models/reader_report.py:316-351`）→ 渲染为 Markdown（`services/reader_report_renderer.py:388-406`） | **没有表格结构**；指标、条件、来源都只能写进句子里，模型容易把不同条件的数字硬比 |
| 章节要求 | `report_chapter_support.py:37-38,72`：只要求一条 `method_comparison.compare` 的 assertion | 不要求条件、不要求每个方法都覆盖 |
| 底层工件 | `method_assessment` 工件（`models/research_artifact.py:199-210`，构建 `services/artifact_builders.py:743-786`）：**按仓库卡**每行一个“方法”，字段多为固定文案（“已收集证据/待验证”）；`comparison_evidence` 来自多仓库对比矩阵 | 行=仓库，不覆盖只有论文没有代码的方法；没有指标、数据集、硬件字段 |
| 多仓库对比矩阵 | `models/comparison.py`：8 个维度（技术路线、文档、复现性、工程适配……）0–1 打分 + 加权排名 + 一句推荐（`services/comparison_service.py`） | 是“仓库质量打分”，不是“方法效果对比”；分数无测量条件 |
| 复现评估 | `models/reproducibility.py`：每仓库 `overall_score`、8 个维度、`missing_info`、`evidence_ids`；标注为静态评估 | 可直接用作“复现难度”列 |
| 仓库元数据 | `RepoCard`（许可证、依赖、入口、测试命令、风险、`evidence_ids`）；发现阶段的 `RepoCandidate.stars/pushed_at`（`models/repo_discovery.py:26-38`，存于计划 `plan.repo_candidates`） | 维护活跃度数据已有，但从未进报告 |
| 数值 | 证据包里已有 `allowed_numeric_observations`（值+单位+上下文+证据，`models/reader_report.py:139-168`；抽取 `reader_report_evidence.py:508`），以及共用的数字语法 `iter_numeric_mentions`（`:91`） | 可用来校验表格里的每个数字 |
| 冲突 | 证据图工件里的 `Contradiction(topic, left, right)`（`research_artifact.py:80-84`），进“缺口与矛盾”章 | 方法比较章看不到冲突的条件差异 |
| 前端 | `ReportArticle.tsx:52` 用 `SafeMarkdown`（已启用 `remark-gfm`，支持表格，`components/common/SafeMarkdown.tsx:3,48`） | 表格只需放进章节 Markdown 即可显示 |
| 导出 | `POST /reports/{task_id}/export`（`routers/report.py:202-222`）导出最新快照经兼容映射后的 Markdown（`report_service.py:149-162`） | 表格进 Markdown 就自动进入导出 |
| 旧确定性渲染 | `report_v3_renderer._render_methods`（`:279-298`）按方法列项目符号 | 仅旧路径，不改 |

结论：数据大部分已经有（仓库卡、复现评估、发现元数据、数值观测、冲突），缺的是**一个结构化的表和规则**，以及把它接进写作、账本、渲染。

## 3. 目标设计

```mermaid
flowchart LR
  A[仓库卡 / 复现评估 / 发现元数据] --> P[P1-21 服务器预填<br/>开源代码、维护活跃度、复现难度]
  E[证据包：证据 + 数值观测 + 冲突] --> M[P1-22 模型填表<br/>核心思路、指标+条件、数据需求、场景、冲突]
  P --> M
  M --> V[服务器校验<br/>引用存在、数字匹配观测、条件齐全、可比性]
  V --> T[MethodComparisonTable]
  T --> W[章节写作：表格摘要作为允许的事实]
  T --> D[决策路径证据包：场景建议]
  T --> L[P1-23 证据账本：每格一条论断]
  T --> R[P1-24 渲染：章首 GFM 表 + 可比性说明 + 冲突 + 场景]
  R --> X[前端 / 导出 Markdown]
```

### 3.1 数据模型（P1-21，`models/method_comparison.py`）

- `MethodComparisonTable`：`rows`、`columns`（固定 8 列）、`comparability`、`scenarios`、`conflicts`、`schema_version="method-comparison-v1"`。
- `ComparisonRow`：`method_id`、`name`、`repo_url`、`cells`。
- `ComparisonCell`：`column`、`value`、`status`（`filled | not_reported | gap`）、`source`（`model | server`）、`evidence_ids`、`conditions`、`note`。模型填的 `filled` 格必须有证据；指标格必须有测量条件。
- `MeasurementConditions`：`metric`、`unit`、`dataset`、`hardware`、`measured_by`（`original_authors | third_party | mo_static_analysis | unknown`）、`setting`。
- `ComparabilityNote`：每个指标列按“条件相同”分组；只有同组内可直接比较。
- `ScenarioRecommendation`：场景、推荐方法、依据列、理由、证据、注意事项。
- `ConflictExplanation`：主题、涉及方法、两边证据、条件差异说明。

| 列 | 中文 | 由谁填 | 来源 |
|---|---|---|---|
| `core_idea` | 核心思路 | 模型 | 证据包 |
| `metric_accuracy` / `metric_speed` / `metric_memory` | 精度 / 速度 / 显存内存 | 模型 | 证据包数值观测（服务器校验数字） |
| `data_requirements` | 数据需求 | 模型 | 证据包 |
| `code_availability` | 开源代码 | 服务器 | 仓库卡（许可证、证据） |
| `maintenance_activity` | 维护活跃度 | 服务器 | 发现阶段 GitHub 元数据（最近提交、星标） |
| `reproducibility` | 复现难度 | 服务器 | MO 静态复现评估（分数→较易/中等/较难） |

**存储**：表作为 `ReportSectionV3.comparison_table`（可空）随快照保存。快照的 `sections` 已是 JSON 列（`storage/tables.py:196`），**不需要迁移**。

### 3.2 生成流程（P1-22）

1. 证据包建好后（`reader_report_pipeline.py:2634`）、章节写作前，服务器用仓库卡、复现评估、`plan.repo_candidates` 预填服务器列（P1-21 `build_prefill`）。
2. 新阶段 `method_comparison_table_fill`（每份报告 1 次，FAST 角色，走 `_stage` 缓存/预算/重放保护）：模型只看到行号、列名、服务器已填格（只读）、证据（按 `reader_ref` 如 E1、E2）、允许的数值观测；返回按 `row_index + column` 的格子、场景、冲突。**模型看不到也不能返回内部 id。**
3. 服务器 `materialize_table` 校验：引用必须存在；指标格中的每个数字必须与所引证据上的某个数值观测（值+单位）一致；指标格必须带条件；服务器列不能被覆盖；不合格的格子降为 `gap` 并记问题码（不阻断）。随后计算可比性；依据“不可比较”指标列的场景建议去掉该依据，依据为空则丢弃。
4. 表的摘要以 `support_relationships` 注入方法比较章与决策路径章的写作证据包，写作模型据此写散文，散文中的比较句照旧受账本检查。
5. 阶段失败（模型错误、超限）时：表仍输出服务器预填部分，模型列全部为 `gap`，记 `METHOD_TABLE_FILL_SKIPPED`，报告继续生成。

### 3.3 可比性规则（P1-21，纯函数，已验证）

- 两个指标格**可直接比较**当且仅当：指标名、单位、数据集、设置都相同（忽略大小写、空格、连字符）；速度和内存列还要求硬件相同；测量方不能是 `unknown`。
- 一个指标列有 ≥2 个已填格时生成一条 `ComparabilityNote`；条件不全或测量方未知的格子单独成组。
- 渲染时不可比较列的格子标“⚠ 不可直接比较”，章内附“可比性说明”。
- 场景建议不得以不可比较的指标为依据（服务器删去该依据）。

### 3.4 与证据账本的关系（P1-23）

- 模型填的每个 `filled` 格 = 一条账本论断（`claim_key = method_comparison:cell:<hash>`，`kind = table_cell`），链接到格子的证据。场景建议和冲突说明也各是一条论断。
- 关键性（D3 已确认）：指标格与场景建议 = 关键；核心思路、数据需求、冲突说明 = 非关键。
- 服务器格（代码、活跃度、复现）是确定性事实，**不进账本**（见决定 M4）。
- `not_reported`（来源确实没有报告）不是论断，不计缺口；`gap` 计入缺口比例。
- DeepSeek 立场判官（P1-18）照常处理这些论断，关键论断优先，共享每份报告 64 对上限。

### 3.5 渲染与导出（P1-24）

- 方法比较章：标题、导语之后**先放表**，再放“可比性说明”“来源之间的分歧”“按场景的建议”，最后是散文段落。
- 格内引用用该章证据的 `reader_ref`（如 [E1]），不出现内部 id；`|` 转义。
- 前端无需新组件即可显示（GFM）；只加横向滚动样式与 `comparison_table` 类型。导出 Markdown 自动包含。

## 4. 排序与依赖

```mermaid
flowchart LR
  P121[P1-21 模型+预填+可比性<br/>无依赖] --> P122[P1-22 填表阶段]
  P122 --> P124[P1-24 渲染/前端/导出]
  P117[P1-17 账本] --> P123[P1-23 表格入账本]
  P122 --> P123
  P123 --> P119c4[P1-19 提交 4 默认 enforce]
```

- P1-21 随时可做（纯代码，无行为变化）。
- P1-22、P1-24 建议在 P1-19 提交 4（默认 `enforce`）**之前**完成并合入 P1-23，使账本接管发布时表格论断已在账本内；否则 `enforce` 初期表格内容不受账本检查。
- P1-22 新增一次付费调用：首次真实运行需按 `AGENTS.md` 授权（决定 M5）。

## 5. 不做的事

- 不实际运行仓库代码做动态复现（只用现有静态评估）。
- 不改旧确定性渲染 `_render_methods`、多仓库对比矩阵的打分逻辑、PlanMode/审批/付费确认。
- 不在报告时重新调用 GitHub API（活跃度用计划阶段已采集的元数据，并注明采集日期）。

## 6. 风险

- 证据里常没有统一条件的指标 → 大量“未报告/不可比较”。这是如实反映，不是缺陷；`not_reported` 不计缺口，避免拖垮发布。
- 行=仓库卡：只有论文没有代码的方法暂时不会成行（决定 M2）。
- 正则判断数字一致性可能漏掉“约 2 倍”这类无单位表述：无单位数字在指标格中会被判为不支持而降为 `gap`（偏保守）。

## 7. 决定事项（✅ 2026-10-10 负责人已按建议确认 M1–M9）

| # | 问题 | 选项 | 已确认（=建议） |
|---|---|---|---|
| M1 | 列集合 | A. 上表 8 列固定；B. 按报告类型增减列 | ✅ **A**，先固定，便于对比与测试；以后按需加列 |
| M2 | 行从哪里来 | A. 仅仓库卡（现有数据）；B. 仓库卡 + 研究全景中的方法实体（无代码的方法，开源代码列显示“未发现开源代码”） | ✅ **先 A 后 B**：P1-21 做 A；B 另开小任务（需要研究全景工件的方法实体与仓库对应） |
| M3 | 可比性严格程度 | A. 严格（指标+单位+数据集+设置，速度/内存加硬件，测量方已知）；B. 只要数据集相同 | ✅ **A**，宁可多标“不可直接比较”，也不误导 |
| M4 | 服务器格（代码、活跃度、复现）是否进账本 | A. 不进（确定性事实，注明来源与采集日期）；B. 进账本，判官标为 `server_fact` | ✅ **A**，避免把确定性数据交给模型判定、浪费判官配额 |
| M5 | 新增一次填表调用的费用 | A. 每份报告 1 次 FAST 调用，计入报告预算（同 D8）；B. 只在“方法选型”报告类型启用 | ✅ **A**；首次真实运行需授权并记录用量 |
| M6 | 指标格缺证据时 | A. 降为 `gap`（计缺口，关键→阻断）；B. 降为 `not_reported`（不计缺口） | ✅ **A 仅用于模型填了但证据不符的格**；来源确实没写的用 `not_reported`。这样既不纵容编造，也不因资料少而发不出报告 |
| M7 | 场景建议数量与决策路径的联动 | A. 1–4 条，决策路径证据包接收，决策路径**至少引用 1 条**（校验码，非阻断）；B. 不强制 | ✅ **A** |
| M8 | 复现难度分档 | 静态分 ≥0.7 较易、0.4–0.7 中等、<0.4 较难 | ✅ 按此；改值需负责人确认 |
| M9 | 维护活跃度分档 | 最近提交 ≤90 天“活跃”、≤365 天“一般”、更久“停滞”，并显示星标数 | ✅ 按此；改值需负责人确认 |
