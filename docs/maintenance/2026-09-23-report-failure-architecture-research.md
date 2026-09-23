# 问题四：报告失败根因复核与结构优化设计

> 日期：2026-09-23；一致性复核更新：2026-09-24。状态：调研与设计完成，**方案尚未实施、未获真实模型验收**。
> 基线：`b4f4897e20dee7f94154aac3b29a197079cbf106`；同时核对当前工作区源码。
> 入口：[原始调查](2026-09-21-runtime-defect-investigation.md) §3 问题四；配套：[分步骤开发设计](../superpowers/plans/2026-09-23-report-support-contract-v2.md)。原始调查保留历史身份。

## 1. 结论与范围

这次失败的直接障碍是：生产 builder 只在 `evidence_map` 写入顶层 claims，而大纲与证据包用章节的 `allowed_artifact_types` 限制 claim 来源。实验计划、决策路径等章选择了语义合理的产物类型，却找不到该类型下的 claim。两次确定性检查因此失败；第三次候选没有留下结构化输出，异常类别无法追溯。

更深的结构问题是，系统把**来源摘录、研究论断、研究计划、章节主题、句子证据绑定**压进同一条 claim 通道，再让模型解决服务器数据契约之间的冲突。报告是科研判断的产物，但当前若干门禁实际检查的是“有没有一个指定类型的 claim”“是否出现仓库名”“每句话有没有 claim anchor”。这些检查有必要的安全意图，却不是完整的科研支持关系。

推荐在现有 artifact-first 架构内增加**冻结的研究契约、统一支持目录、章节支持计划与分类恢复策略**。六类 ResearchArtifact、ReportSnapshot、现有 Service/图/数据库、八个规范 section 和模型 recipe 均继续复用。支持目录是精确版本产物的可重建投影，不另建可编辑的事实库。服务器决定哪些材料可用于事实、假设、边界、缺口；模型在这个范围内组织和解释。

不建议单独删除门禁、给所有产物复制全量 claims、把 evidence_map 无条件加入每一章，或增加重试次数。这些做法可以改变局部报错，却不能保证论断有效、范围正确和恢复安全。

本轮只读核对指定任务持久化记录、源码与测试，运行纯函数探针及聚焦离线测试；没有恢复真实任务、调用付费模型、安装依赖、克隆仓库、修改产品代码或业务数据。问题三摄取性能、问题五/六长请求超时不纳入本次实施设计。

## 2. 证据等级与现场复核

本文的“已证实”指源码、持久化记录或本次离线探针可以直接证明；“风险”指存在机制，但未证明是本次失败原因；“设计决定”指拟议行为，不能当作当前实现。

### 2.1 指定任务的留存记录

任务：`f76dbc773f27498b8fd294eb74c63c2d`。使用 Python `sqlite3` URI `mode=ro` 和 `PRAGMA query_only=ON` 查询 `runtime/mo.db`，未经应用服务启动任务。

| 项目 | 2026-09-23 复核值 | 能说明什么 |
|---|---|---|
| Task | `FAILED` | 任务已失败 |
| 六类 artifact | 均为 v1；claims 数依次 `0,0,127,0,0,0` | 当前任务存在生产契约不匹配 |
| 第一次 outline finalization | `CHAPTER_CLAIM_SOURCE_MISSING`、`LEARNING_OBJECTIVE_UNCOVERED` | 问题定位到确定性大纲校验 |
| 第一次缺来源章节 | `problem_framing, experiment_plan, decision_path` | 与无顶层 claims 的产物范围吻合 |
| 第二次 finalization | 仅 `CHAPTER_CLAIM_SOURCE_MISSING` | 学习目标问题已消除，来源问题仍在 |
| 第二次缺来源章节 | `experiment_plan, decision_path` | problem_framing 已添加 evidence_map，其他两章仍未添加 |
| 第三次 outline candidate | `needs_review`；无结构化输出；统一安全错误文案 | 不能据此区分 JSON、schema、模型或传输错误 |
| ReportSnapshot | 0 条 | 未走到报告发布 |
| 历史 operation | `running`，`completed_at=NULL` | 老数据仍保留问题 2a 的残留；不代表当前写侧修复无效 |

本轮核对的 `report_v3_orchestration.py` 已包含失败无条件收尾的修复。不能把原报告中“有可复用产物就不收尾”的旧逻辑继续描述为当前代码。

**对原调查的两项收窄：**

1. 在产物集合和章节允许类型都不变的前提下，门禁不可满足；但整份大纲重生成可以改变允许类型。因此不能说所有重试必然失败。现有测试甚至明确保护“第二次全量重规划改变范围后成功”的路径。
2. 第三次调用持续约 13 秒不证明模型成功响应，也不证明 JSON/schema 错误。该次根因仍未知；已知的是前两次结构阻塞及最后的安全失败状态。

### 2.2 代码证据索引

路径均相对仓库根；行号对应上述基线，后续开发应优先按符号定位。

| 编号 | 代码入口 | 关键事实 |
|---|---|---|
| E01 | [artifact_builders.py](../../apps/api/mo_api/services/artifact_builders.py) `_candidate` 300、`_build_evidence_map` 388、`_build_experiment_plan` 494、`_build_decision_memo` 530 | 默认 claims 为空；只有 evidence_map 赋 claims；其余 payload 仍含假设/建议等信息 |
| E02 | [reader_report_outline.py](../../apps/api/mo_api/services/reader_report_outline.py) `finalize` 199–232 | 有任一可用 claim 后，每一章都需从其允许类型选择 claim |
| E03 | [reader_report_evidence.py](../../apps/api/mo_api/services/reader_report_evidence.py) `SectionEvidencePacketBuilder.build`、`_allowed_artifacts`、`_map_relationships` | 同样按产物类型筛选；主题选证据不产生 claim 支持关系；仅允许产物中的 EvidenceMap 才贡献 gap/contradiction |
| E04 | [reader_report_prompts.py](../../apps/api/mo_api/services/reader_report_prompts.py) `_allowed_anchor_catalog` | 正文授权目录需要 claim ID、label、review flag 等完整关系字段 |
| E05 | [reader_report_validation.py](../../apps/api/mo_api/services/reader_report_validation.py) `_validate_sentence_contract` 1615 起、`_validate_claim_anchors` | 每句（包括标题、过渡、提问）都要求 evidence anchor；后续还会校验具体关系 |
| E06 | [reader_report_outline.py](../../apps/api/mo_api/services/reader_report_outline.py) `_object_issue` 414、`_approved_identifiers` 438、`finalize` 269 起 | 研究对象校验依赖仓库/论文标识；任意错误反馈都会追加排序后的首个标识 |
| E07 | [reader_report_pipeline.py](../../apps/api/mo_api/services/reader_report_pipeline.py) `_outline` 796、`_stage` 660、`generate` 1367 | 来源缺失不属于局部修复集合；确定性失败触发整份候选重生成；通用异常包裹 |
| E08 | [report_generation_stage.py](../../apps/api/mo_api/models/report_generation_stage.py) 21–27 | 错误文本统一脱敏，未持久化可区分原因的类型码 |
| E09 | [report_writer.py](../../apps/api/mo_api/workflows/nodes/report_writer.py)、[execution_service.py](../../apps/api/mo_api/services/execution_service.py) `_stream_graph`、`_fail_task` | 未处理异常进入节点/任务 FAILED；已有 durable interrupt 机制可复用 |
| E10 | [report_v3_orchestration.py](../../apps/api/mo_api/services/report_v3_orchestration.py) 118–168、205 起 | artifacts 先提交，叙事分阶段持久化；复用检查主要依赖 source fingerprint；失败收尾已修 |
| E11 | [report_context.py](../../apps/api/mo_api/services/report_context.py) `source_fingerprint` 40 | evidence 有内容哈希，RepoCard/Comparison/Repro 主要记录 ID，未完整覆盖同 ID 内容变化 |
| E12 | [test_reader_report_pipeline.py](../../apps/api/mo_api/tests/unit/test_reader_report_pipeline.py) `test_outline_claim_free_artifact_scope_uses_full_replan` 1444 | fake 在第二次主动改变范围；验证了重试分支，但不能代表生产模型可靠改变范围 |
| E13 | [artifact_validation.py](../../apps/api/mo_api/services/artifact_validation.py)、[research_quality.py](../../apps/api/mo_api/services/research_quality.py)、[report_service.py](../../apps/api/mo_api/services/report_service.py) `confirm_report` | 已有关键证据、task 归属、无 run_log、快照引用及确认阻断；需要保留 |

### 2.3 本次离线探针

使用生产 `ArtifactBuilderRegistry.deterministic()`、`ReaderReportOutlineFinalizer` 和 `SectionEvidencePacketBuilder`，输入来自现有合成 fixture，不读取真实 key、不发网络请求。

| 输入变体 | 实际输出 | 含义 |
|---|---|---|
| 1 条有效证据，六类生产 builder | claims 数 `0,0,1,0,0,0` | 复现结构分布，无需 127 条现场数据 |
| 所有章节只允许 research_brief | `CHAPTER_CLAIM_SOURCE_MISSING` | 可确定性复现直接阻塞 |
| 将所有顶层 claims 置空 | 大纲 blocking codes `[]` | 门禁存在全局非单调行为；这不代表最终报告也会通过 |
| 所有章节允许 evidence_map，选同一现有 claim | 大纲 blocking codes `[]` | 大纲通过不证明章节相关性、充分性 |
| 包仍只允许 research_brief | 0 evidence、0 support、required claim unavailable | 单改大纲门禁无法修复下游包 |
| 同包增加能匹配的 evidence topic | 1 evidence、0 support | “选到原文”不等于“拥有合法叙事论断” |

探针还说明：大纲 finalizer 与 packet builder 对中文主题的分词策略不同（前者连续中文生成双字片段，后者保留连续词段）。这属于同一主题可能前后不一致的结构风险；本次事故尚未证明由此触发。

## 3. 当前故障链路

```mermaid
flowchart TD
    A[已批准计划与执行材料] --> B[六类 Artifact Builders]
    B --> C[evidence_map 有 claims 其余只有 payload]
    C --> D[模型选择每章 allowed_artifact_types 与 claim IDs]
    D --> E{按允许类型能找到可用 claim?}
    E -- 否 --> F[全量大纲重生成]
    F --> D
    E -- 是 --> G[章节证据包与逐句绑定]
    F -- 耗尽或其他异常 --> H[安全通用异常]
    H --> I[report_writer 失败与 Task FAILED]
```

形式化地，令 `U(t)` 为类型 t 中非 pending、evidence IDs 非空且属于本任务的 claim 集；章节 c 的允许类型为 `A(c)`。当前门禁在 `∪U(t) ≠ ∅` 时要求每个 c 都有 `∪{U(t): t∈A(c)} ≠ ∅`，并至少选中一条。这里把“全局有事实”隐式转换成“每个章节都必须有事实”，也把主题类型转换成证据访问边界。

科研产品中这两个转换都不普遍成立：计划约束来自用户批准，假设描述未来实验，局限说明证据不足；它们需要可追溯来源和明确语义，但不应被伪装成已经发生的事实。

## 4. 系统性根因与产品影响

### 4.1 内容所有权与证据所有权耦合（已证实）

`allowed_artifact_types` 同时用于“这一章谈什么”和“这一章能引用什么”。EvidenceMap 本来是全局关联/缺口视图，却被当作可被章节排除的普通内容类型。于是实验计划无法使用 EvidenceMap 中的根据，决策章节可能无法看到影响决策的缺口。

改进：章节 owner 继续控制编辑与定向再生成的主产物；证据通过精确版本、task 归属、显式依赖和用途授权。不要用 owner 类型代替授权。

### 4.2 来源摘录与研究论断混同（已证实机制；未证明引发第三次异常）

`_build_evidence_map` 基本把每个 EvidenceItem 的摘要复制为 `source-{id}` claim。除 MODEL_INFERENCE 外默认 FACT，弱/missing 主要降低置信度并要求复查。它不能证明摘录内所有子句都是可陈述的事实，也不能把“README 宣称某效果”自动升级成“效果经 MO 验证”。

同时，ExperimentPlan/DecisionMemo 的部分嵌套字段引用全量 evidence IDs；`_candidate.evidence_ids` 也覆盖所有输入。这是输入来源集合，不能天然当作每一结论的最小支持集。给每种产物填同样的 claims 会扩大这个问题。

改进：区分 source observation、已有 ReportClaim、任务约束、计划项和 gap。来源摘录在过渡期仅以“来源记载”使用；关键事实/推断/建议必须有真实 claim 和明确关系。模型增强只能写 payload 的当前契约也要同步升级，不能指望它悄悄补齐顶层 claims。

### 4.3 同一规则在多个阶段重复且不等价（已证实）

finalizer、packet builder、prompt anchor catalog、正文 validator 分别解释“可用支持”。主题命中可以得到 evidence，但没有合法 claim anchor；扩大章节类型可过大纲，却不证明正文命题有支持。单层修复会把错误推迟到更昂贵阶段。

改进：共享一个支持解析器和判定结果；大纲、证据包、正文、编辑、confirm 使用同一契约版本。基础结构检查在任何叙事付费调用前完成。

### 4.4 每句强制 claim 与科研叙事语义冲突（已证实）

当前 `_validate_sentence_contract` 不区分提问、转承、标题、实验提案与事实：每句都需 evidence anchor。标题“下一步实验设计”、问题“哪些边界仍未验证”未必是一条研究结论。强行绑定容易制造无意义引用并增加模型输出失败面。

改进：每句仍需位置与内容哈希，但仅断言类句子强制 claim/evidence；计划句引用计划项，边界句引用研究契约，缺口句引用 gap。无断言的导航、提问可用结构性绑定。模型标注为 teaching/question 不能豁免其中隐藏的事实、数值或运行成功断言；语义复审不确定时保守阻断。

### 4.5 研究目标被仓库标识替代（已证实机制；范围偏移程度为风险）

MO 的选型/领域调研以用户问题为中心，仓库是样本与证据源。当前 finalizer 却要求 central_question 包含仓库或论文标识；任意 retry feedback 还固定加入排序后第一个标识。现场该标识为 `infiniflow/ragflow`。这会给模型施加单仓倾向，但不能据此断言整篇报告已偏题——事故尚未产出正文。

改进：冻结来自已批准计划的 research question、范围和对象集合；仓库名只校验其是否属于范围，不作为研究问题正确性的充分或必要条件。目标变化必须 Replan，不能靠模型重写题目吸收。

### 4.6 结构缺陷、证据不足与模型格式失败走同类重试（已证实）

模型无法给空类型变出已存在的 claim。全量重试只能靠改变分类躲过局部约束。加进局部 repair code 集也不够：当前 repair schema 不允许变更 `allowed_artifact_types`，且仍未解决研究语义。

改进：错误由拥有对应数据的模块修复。可确定性修复的引用/覆盖用本地变换；缺材料变成显式 gap；目标不清进入澄清；有限 JSON/schema 修复才消费模型预算。有效结构失败不应默认重复调用同一付费阶段。

### 4.7 执行结果、内容质量与任务状态混用（已证实）

`needs_review` 同时可能表达模型结果不明、契约失败、内容需复审。抛出通用异常后任务 FAILED，用户却仍可能拥有可复用 artifacts。诚实的 insufficient 报告与生成失败又是不同情况。

改进：保持现有 TaskStatus；报告操作增加类型化 outcome 和 recovery 信息。无快照的可处理阻塞通过 durable interrupt 进入等待；完整但证据不足的草稿进入正常审阅；不可恢复系统错误才失败。问题 2a 的结束计时修复继续保留。

### 4.8 错误脱敏丢失诊断维度（已证实）

不应存供应商原文，但安全枚举码、失败阶段、attempt、是否已发送、是否响应已落库等信息本身可以持久化。当前只保留统一字符串，调查无法分辨第三次的真实失败类别。

改进：白名单 Failure DTO，与用户文案分离；未知历史错误保持 `UNKNOWN_LEGACY`，不根据用时猜分类。

### 4.9 缓存边界与定向再生成的潜在失效（风险）

现有阶段指纹、唯一约束、完成阶段复用已有价值。但 source fingerprint 对部分实体仅记录 ID，artifact 复用未检查 builder 契约版本；确定性 stage identity 默认 `deterministic-v1`。同 ID 内容变更、规则升级可能复用不适用结果。

定向再生成的某些阶段基于旧 artifact 集复用，而验证使用当前集；新增统一支持关系后，单看 section owner 更不足以表达“结论章引用了新改的比较结果”。

改进：哈希真实依赖内容、契约/构建器/校验器版本与模型配方配置摘要；以消费的支持项建立章节依赖闭包；改动影响到的章节和综合结论重新校验。第一版宁可多失效，不能错误命中。

### 4.10 测试验证了局部分支，缺少生产形状组合（已证实边界）

现有测试并非不存在，也不全是弱测试。大纲、证据、审批、幂等各层有明确断言；但“claim-free 后第二次成功”的 fake 直接改用可通过范围，未检验自然章节 owner 与生产 builder 联接后能否无运气成分地满足契约。离线套件绿灯与本次真实失败可以同时成立。

改进：保留原安全负例，增加生产 builder → 支持目录 → 各章节支持计划 → packet → validator 的组合契约测试，并在真实模型 lane 中单独统计语义质量。

### 4.11 外部一致性意见的代码复核

用户提供外部审阅后，本轮核验了三处真实接线差异：

1. `report_evidence_index.py:get`（62–91）固定了 artifact 版本，但仍从当前 EvidenceRepository 读取摘录。精确历史 artifact 不等于精确历史 evidence；旧数据缺少可核验冻结材料时必须显示缺失，不能用当前内容充当历史，旧正文和标签也不重新解释。
2. `report_v3_regeneration.py` 的 FULL_REGENERATION_REQUIRED 当前 next_action 是全量重生成报告。新设计对目标/范围变化使用独立 RESEARCH_REPLAN_REQUIRED，并阻断所有报告直接重生成入口；旧码只代表已批准范围内的完整报告重建。
3. `plan_service.py:approve`（292–308）会在执行中 Replan 批准后进入 EXECUTING，`routers/plans.py`（100–101）立即调 resume_after_replan；`execution_service.py:reconcile_startup`（315 起）也会把 RESUME_PENDING＋PLAN_APPROVED 推进到执行，resume_after_replan 在运行前 resolve interrupt。`services/state_machine.py` 当前没有 EXECUTING→WAITING_USER_APPROVAL 直接边。

因此计划必须修改批准 service/router、显式 execute、启动对账与 resolve 时机，不能只增加 recovery POST。采用现有 EXECUTING→REPLANNING→WAITING_USER_APPROVAL→PLAN_APPROVED 路径；批准只表示可执行，持久化的显式启动请求才授权调度。缺启动请求的重启只能恢复等待状态。这是报告恢复必要的控制面修正。

另有两个接线要求：当前通用图中断出口 `_persist_step_interrupt` 会落为 STEP_APPROVAL，新恢复必须按受信任的 kind 分派并传递持久决定，不能复用普通步骤的 bool resume。当前 resume_after_replan 只更新 disabled_node_ids；范围改变后需要把新计划的节点输入和失效集合接入图恢复。同范围报告重试可复用上游，新范围则只复用输入未变的节点，不能无条件承诺“不重跑上游”。

定向再生成固定一个主 owner，结论章沿用 DecisionMemo，ResearchBrief 只是支持依赖。反馈类别不能直接代表影响大小：structure 必须重检大纲；depth/examples/repetition 也先检查断言与引用是否变化。计算出闭包不等于获得执行授权，任何超出已批准章节/费用范围的变化均先重新批准、再执行。

## 5. 方案比较与选择

| 方案 | 收益 | 风险/代价 | 决策 |
|---|---|---|---|
| A：全部 builder 补顶层 claims | 局部改动少，沿用下游结构 | 易重复/造 claim；不能解决每句锚点、跨类型缺口与研究目标 | 仅对确实存在论断的字段补建，不能作主方案 |
| B：删除来源门禁或统一加入 evidence_map | 很快减少当前 outline 错误 | 推迟到正文失败；任何单 claim 可充数；范围与相关性仍弱 | 不选；只能作为离线对照 |
| C：统一支持契约＋分层验证＋分类恢复 | 适应现有产物与多种科研内容；失败更早、更可解释 | 需同时调整 reader schema、验证、恢复、版本索引与测试 | **推荐，分阶段迁移** |
| D：独立新报告 Agent/新事实数据库 | 长期扩展自由 | 第二真相源、审批旁路、重复成本与大规模迁移 | 本轮不选 |

## 6. 推荐结构

```mermaid
flowchart TD
    A[Task 与已批准 Plan] --> B[ResearchContract 冻结目标与范围]
    C[精确版本 Artifacts 与 Evidence] --> D[SupportCatalog 只读派生]
    B --> E[预检与 ChapterSupportPlan]
    D --> E
    E -- 可写 --> F[模型编排大纲与章节正文]
    E -- 明确不足 --> G[有限范围与 gap 计划]
    G --> F
    E -- 需用户决定 --> H[持久化 Interrupt]
    F --> I[统一绑定校验与 grounding]
    I --> J[受限编辑与最终确定性门禁]
    J --> K[不可变 Snapshot 与 User Review]
    K --> L[Markdown 及历史证据索引]
    H --> A
```

### 6.1 五个边界

1. **研究契约**：用户问题、模板、批准计划版本、对象集合、约束/unknowns；描述“研究什么”。服务器冻结；模型只提出显示标题与教学组织。
2. **支持目录**：artifact/claim/字段路径/证据内容哈希的精确引用；描述“哪些材料能承担哪种用途”。不能编辑成另一份事实。
3. **章节支持计划**：内容 owner、必答问题、可用支持项、证据缺口、预期结论上限、依赖；描述“这一章可以写到哪里”。
4. **叙事**：句子位置、类型、支持绑定和解释文本；不写回 artifact，不允许凭语言流畅度创造事实。
5. **执行与发布**：确定性步骤、付费步骤、预算、失败/恢复、snapshot 原子发布；内容不足与运行失败分开。

### 6.2 内容规则

| 内容 | 必需支持 | 禁止 |
|---|---|---|
| fact / inference / recommendation 关键论断 | 精确 ClaimRef＋非空有效 evidence＋关系与语义核验 | 用全局 evidence_ids 充当任意结论支持 |
| 来源记载 | SourceObservation＋来源/版本，正文明确归因 | 把 README/论文声称等同于 MO 运行验证 |
| 已批准目标、预算、范围 | Plan 版本和字段引用 | 当作外部算法性能事实 |
| 假设/拟议实验 | 具体计划项、条件与证伪标准；其研究根据单独引用 | 表述为已完成、已优于基线 |
| pending / gap | 缺口来源、影响范围、下一步；可无正向证据 | 自动升级为 fact 或最终强推荐 |
| 纯过渡、导航、非断言问题 | 合法句子坐标；结构性绑定 | 借类型标签藏入比较结论、数值或运行结果 |

支持类型不取代四类 ClaimLabel。已有 label 保留，新增的是“非 claim 内容的来源/用途”。无法证明为纯结构句的内容仍按断言核验。绝不自动把未支持的强断言简单改标签后放行；应删除/收窄为真正的边界陈述或暂停。

### 6.3 章节覆盖规则

八个规范 section 保留，但不强制每章都含一个非 pending claim，也不强制所有模板同等篇幅。每章要求“可用材料或显式、诚实的不足说明”；比较章无可比较证据时说明不能比较；决策章缺关键条件时列决策触发条件与待确认项。前提不清、核心冲突或需要新副作用时按 R-002/R-004 等待用户。

全局缺口与矛盾按**相关对象/claim/字段依赖**投射到章节，不因 owner 类型被隐藏。无关 evidence/claim 的加入不应使既有章节从可写变成阻塞；有关的新反证使章节失效则是正确行为。

### 6.4 恢复与成本

付费前完成契约预检；各阶段记录输入、输出哈希与失败类型。完成的有效阶段复用；已知收到但 schema 不合格的响应只做有预算的定向修复；响应是否发生不明时不得自动再次计费。人工授权明确产生一个新 attempt，并告知可能重复成本。

有完整草稿但结论不足，可进入审阅并保持 insufficient；有 critical blocker 不可确认；没有合法草稿不得用空壳 snapshot 假装 REPORT_DRAFT。报告节点的可恢复等待使用真实 interrupt，通用程序错误仍进入 FAILED。

这一恢复边界符合 LangGraph 的节点重放语义：resume 会从中断节点开头重新执行，不能把“保存 checkpoint”理解成任意外部副作用恰好一次。[官方 Interrupts 说明](https://docs.langchain.com/oss/python/langgraph/interrupts)

### 6.5 兼容性策略

- 保留六类 artifacts 及四种 claim label，旧 artifact 可进入只读兼容解析；只有足够精确的关系才能升级为断言支持。
- 新 reader schema 使用独立版本；旧快照继续由旧读取器解释，新生成不可复用旧协议的“已通过”结论。
- 旧快照缺少可验证的历史证据内容时，证据索引增量返回 unresolved_references，不回填当前摘录；原 items.excerpt 仍为字符串，旧客户端安全缺项。保留历史正文、标签和已确认状态；新确认缺关键证据则阻断。旧产物的 V2 支持目录适配只服务显式新生成，历史 GET 不经过该转换。
- snapshot 固定 artifact、evidence 及支持 manifest；旧报告不混入最新证据。旧数据缺精确材料时显示缺失，不静默补最新。
- 旧顶层 `claims` 保留；不为满足门禁把全量 evidence 复制到每个 artifact。需要补 claim 时追加新 artifact 版本并重新审批相关决策。
- 新 API 字段向后兼容；新增恢复入口与旧 generate/regenerate 分工清楚；旧客户端不能误批准新类型恢复。
- 不要求新的向量库、图数据库、队列平台或模型供应商。保留 SQLite/现有依赖，减少迁移面。

## 7. 改进点、代价与不能承诺的部分

| 维度 | 当前结构 | 优化目标 | 权衡 |
|---|---|---|---|
| 兼容性 | 依赖顶层 claims 分布 | 可读取现有 typed payload 与 claims | 需要显式兼容规则与版本分流 |
| 可靠性 | 模型猜类型和精确 ID 来修结构 | 服务端编译可满足的支持计划 | 增加纯函数模块与契约测试 |
| 科研逻辑 | 把未来计划/边界压成事实锚点 | 支持类型与断言标签分开 | 语义复审仍有模型误判风险 |
| 成本 | 数据结构失败也全量重写 | 预检＋局部修复＋有界预算 | 过于保守会增加等待次数 |
| 恢复 | 多类问题最终表现为失败 | 安全失败码、真实等待、精准续跑 | 主库和 checkpoint 间需对账 |
| 版本 | 部分粗粒度指纹 | 内容/协议/依赖闭包 | 第一版缓存命中率可能下降 |
| 用户体验 | 只有通用失败 | 哪章缺什么、已保存什么、下一步影响 | 需少量 UI/接口扩展 |

不承诺“再也不失败”或具体真实模型成功率。可确定降低的是不可满足的结构重试、错误缓存复用和重复提交；语义正确性需要独立 fixture 与经授权的 live 验收。Pydantic 保证声明的类型和约束，不能替代科研事实判断，这也是保留语义 grounding 的原因。[官方 Models 说明](https://docs.pydantic.dev/latest/concepts/models/)

## 8. 验证与交接

本轮聚焦命令（仓库根 PowerShell）：

```powershell
$reportProbeTemp = Join-Path (Get-Location) ('output/report-architecture-pytest-' + [guid]::NewGuid().ToString('N'))
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_artifact_builders.py apps/api/mo_api/tests/unit/test_reader_report_outline.py apps/api/mo_api/tests/unit/test_reader_report_evidence.py -q -ra -m "not live_model" -p no:cacheprovider --basetemp "$reportProbeTemp" --tb=short
```

结果：64 个用例执行到 100%，退出码 0。首次未指定 basetemp 的运行因默认临时目录 `pytest-of-Admin` 权限失败，64 个 setup error，并非业务断言失败；换用新的隔离目录后通过。没有跑全量回归、前端构建或 live lane，因为本轮没有产品代码修改。上述通过验证当前行为，**不代表拟议方案已实现或问题四已修复**。

开发顺序、文件清单、DTO、恢复状态、依赖闭包、迁移回退和可检验标准见[配套开发设计](../superpowers/plans/2026-09-23-report-support-contract-v2.md)。PRD 映射：R-001～R-004；F-003/F-009/F-010/F-011/F-012/F-018/F-019/F-020；P-003/P-007/P-011。没有修改 PRD 或降低现有 critical evidence gate。

2026-09-24 对用户提供的外部一致性意见逐项核对源码后，修正配套链接、单一 owner、反馈分类、范围变化专用出口、再生成三步授权、旧证据读取和批准/启动/重启边界。采用现有合法状态路径，不新增 EXECUTING→WAITING_USER_APPROVAL 直接边；未将外部意见直接当作运行事实。

文档检查：两份文件的本地 Markdown 链接、代码围栏、Python/JSON 示例语法检查通过；15 个拟议 DTO（含公共基类）的 Pydantic schema 可生成；开发步骤为 10 项、验收编号为 24 项。此检查只证明文档示例可解析与引用一致，不等于新方案功能测试通过。
