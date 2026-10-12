# 架构设计问题总评与商用级重构设计

> 日期：2026-10-09。性质：架构评审与重构设计，**方案尚未实施、未获真实模型验收**，也不构成新的功能开发、真实付费调用或清理 runtime 的授权。
> 基线：`e4b124b`（`master`），外加同日工作区内尚未提交的基础修复（工具名编码、依赖锁定、视觉角色改用 DeepSeek、重新规划恢复等，见 §5）。下文行号以该工作区为准；未改动文件的行号与 `e4b124b` 一致。
> 入口：[文档导航](../README.md)；相关历史：[报告失败根因复核](2026-09-23-report-failure-architecture-research.md)、[图像框架烟测失败](2026-10-01-live-image-framework-smoke-failure.md)、[报告质量与审批体验讨论](2026-10-06-report-quality-and-approval-ux-discussion.md)。
> 实施拆分：[重构任务索引（P0–P3，33 个可单独实施的任务文件）](refactor-tasks/README.md)。

## 1. 结论与范围

MO 的产品铁律（R-001～R-004）和证据优先的方向是对的，问题集中在**落地机制**上：为了不让模型越权、不重复扣费、不丢失状态，系统层层加上了契约、账本、指纹和门禁，但这些机制没有统一的领域模型，彼此以隐式约定耦合。结果是：

1. **报告是“全有或全无”**。任何一个章节的一处句子绑定不合格，整份报告都没有快照（§4.1）。
2. **恢复链路的正确性靠多张表与多个指纹拼出来**，前后端各自重复一部分规则，出现过“提供批准重试、批准后又立即被拦下”的不一致（§4.2、§4.3）。
3. **对外诊断不足**：任务失败或暂停的原因只留在节点事件里，任务资源本身看不到（§4.5）；外部依赖（GitHub、Semantic Scholar、DashScope、Tavily）失败被折叠成“没找到”或“空结果”（§4.7、§4.9、§4.14）。
4. **工程基础设施偏单机/Windows**：无 CI、无版本化迁移、运行时文件入库、命令与文档以 PowerShell 为主（§4.8、§4.12、§4.15）。

推荐路线：先做**可观测性与诊断契约**（便宜、风险低、立刻减少排障成本），再做**报告分级发布**（解除最大的产品阻断），然后**收敛执行控制领域模型**（降低长期维护成本），最后补齐**商用基础设施**（认证、迁移、CI、多平台）。总路线见 §6，适合本地实施的切片见 §7。

本文只读核对源码、配置、文档与测试，并引用同日早些时候在隔离运行目录中的实测结果（DeepSeek、Qwen DashScope、Tavily 的真实调用；Demo 种子在 `/tmp` 独立库中的启动探针）。本文编写过程**没有修改任何产品代码或配置**，没有提交或推送。

## 2. 证据等级与写法

与 [2026-09-23 复核](2026-09-23-report-failure-architecture-research.md) 一致：

- **已证实**：源码、持久化记录、测试或本次探针能直接证明。
- **风险**：机制存在，但未证明已造成故障。
- **设计决定**：本文拟议的行为，不是当前实现。

每个问题按同一结构展开：现象与证据 → 影响 → 根因 → 目标架构 → 数据模型/API 变化 → 迁移与兼容 → 分阶段步骤 → 测试与可观测性 → 风险 → 验收标准。为便于跟踪，本文问题编号用 `ARCH-xxx`，不复用 `RPT-`/`GW-`/`ING-` 等现有账本编号；关联处显式注明。

## 3. 问题总表

严重度：**S1** 阻断核心产品价值或可能造成错误扣费/错误结论；**S2** 明显增加故障率或排障成本；**S3** 可维护性、可移植性或卫生问题。

| ID | 问题 | 等级 | 严重度 | 主要影响面 | 建议阶段 |
|---|---|---|---|---|---|
| ARCH-001 | 报告句子级 grounding / `sentence_bindings` 契约过严，失败全有或全无（2026-10-10：改为证据账本“论断—证据—立场”裁决） | 已证实 | S1 | 报告产出率、费用 | P1 |
| ARCH-002 | 预算/预留/恢复/checkpoint 机制过度复杂，33 张表、无统一领域模型 | 已证实 | S2 | 正确性、维护成本 | P2 |
| ARCH-003 | 恢复 API 参数多、客户端写死预算并自动确认可能重复扣费；422 等错误未进 OpenAPI | 已证实 | S1 | 费用授权、集成 | P0/P1 |
| ARCH-004 | 烟测 CLI 在任何真实路径上都拒绝（退出码 2） | 已证实 | S3 | 验收能力 | P1 |
| ARCH-005 | 执行中断/失败原因不在任务 API 中暴露 | 已证实 | S2 | 用户体验、排障 | P0 |
| ARCH-006 | Demo 种子自相矛盾：任务 `DONE`，快照 `draft`、进度 99% 且“不能阅读” | 已证实 | S2 | 演示可信度、契约一致性 | P0 |
| ARCH-007 | 仓库存在性依赖 gitingest 5 秒 HEAD，超时/限流被判为“不存在” | 已证实 | S2 | 摄取可靠性 | P0 |
| ARCH-008 | 脚本写入被跟踪的 runtime 文件，`apps/api/runtime/mo.db` 等入库 | 已证实 | S3 | 仓库卫生、数据泄露风险 | P0 |
| ARCH-009 | PaperQA 遇 Semantic Scholar 429 静默返回空答案 | 已证实 | S1 | 论文调研结论正确性 | P0 |
| ARCH-010 | 写死带日期的 embedding 模型；embedding 双轨且无维度/空间一致性校验 | 已证实 | S2 | 可用性、索引正确性 | P1 |
| ARCH-011 | `WEB_SEARCH_RETRIEVER`、`DEFAULT_ALLOW_*` 声明未接线 | 已证实 | S3 | 配置可信度 | P1 |
| ARCH-012 | 工具链与文档以 Windows 为中心，无 CI | 已证实 | S2 | 可移植性、回归保障 | P0/P1 |
| ARCH-013 | LangGraph 路由（`Command`）与状态更新（`update_state`）隐式耦合 | 已证实（已在工作区修复单点） | S1 | 执行恢复正确性 | P1 |
| ARCH-014 | 第三方研究库经进程级环境变量交换配置；SSRF/DNS 与依赖未建模 | 已证实 | S2 | 并发正确性、部署 | P1 |
| ARCH-015 | 无版本化数据库迁移；时间字段时区语义不一 | 已证实 | S2 | 升级安全 | P1 |
| ARCH-016 | 超大服务模块与“文档即规范”的长段落 | 已证实 | S3 | 维护成本 | P2 |
| ARCH-017 | 执行与事件总线是单进程内存态 | 风险 | S2 | 横向扩展、可用性 | P3 |
| ARCH-018 | 无认证/多用户隔离 | 已证实（文档已声明为单用户工具） | S1（商用前提） | 安全 | P3 |

## 4. 逐项分析与重构设计

### 4.1 ARCH-001 报告句子级 grounding 契约过严，失败全有或全无

#### 现象与证据

- 同日真实运行中，`section_grounding_regeneration` 阶段以 `MODEL_OUTPUT_CONTRACT_INVALID` 失败，具体是 `sentence_bindings[9].location` 不合法；换用 `deepseek-v4-pro` 后转为 `BINDING_INVALID`。任务停在恢复等待，没有快照。
- 模型被要求自己输出句子坐标：`NarrativeSentenceLocation` 需要 `field`、`paragraph_anchor`、`item_index`、`sentence_index` 四元组，并按字段类型做互斥校验（`apps/api/mo_api/models/reader_report.py:49-75`）。
- 每章最多 16 条绑定、每句最多 2 个锚点、各列表最多 2 项（`models/reader_report.py:306-330`；全文件共 18 处 `max_length=2` 或 `max_length=16` 约束）。Pydantic 整体校验，**一条绑定坐标错误即整章响应作废**。
- 章节级失败被分类为 `BINDING_INVALID` 并标记 `local_repair_used=True`（`services/reader_report_llm.py:1186-1196`），修复机会只有一次。
- 最终门禁：只要还有任何 `blocking` 问题，就抛 `Reader-ready deterministic validation is blocked`，不写快照（`services/reader_report_pipeline.py:3001-3021`）。最终修复的提示词需要把十余条规则塞进一段文字（`reader_report_pipeline.py:2455-2470`）。
- 历史调查已出现同类模式：`ASSERTION_KIND_MISMATCH` 在八章写完后拒绝整份报告，快照数 0（[2026-10-01 记录](2026-10-01-live-image-framework-smoke-failure.md) §1）。

#### 影响

- 产出率：长报告（8 章 × 多句）里，单句错误概率被放大成整份报告失败概率。设每句坐标/种类出错概率 p，n 句全部正确的概率是 (1−p)^n；p=1%、n=100 时只有约 37%。
- 费用：前面章节的模型花费全部沉没；恢复需要用户批准新的预算。
- 体验：用户看到的是“需要人工复核”而不是一份带缺口标注的报告。这与 [2026-10-06 讨论](2026-10-06-report-quality-and-approval-ux-discussion.md) §2.2“不应机械要求每句话与来源逐字对应”的结论一致。

#### 根因

1. **坐标由模型生成**。句子切分、定位本是确定性工作，却交给模型；模型擅长“这句话依据哪条证据”，不擅长“这是第 3 段第 2 句”。
2. **形状校验与语义校验混在一个 Pydantic 对象里**。形状错误（坐标）和证据错误（引用不支持）走同一个失败分类、同一个修复额度。
3. **门禁只有一档**：`blocking` 即不发布。没有“可发布但带缺口”的中间态，PRD R-003 的“非 pending 关键 claim 必须有证据”被实现成了“所有句子都必须通过”。

#### 2026-10-10 修订：证据账本（evidence ledger）

项目负责人决定只采纳一个外部思路：**从报告正文抽取论断，把每条论断链接到证据片段，用立场判定（SUPPORTS / REFUTES / NEUTRAL）验证**，以“论断—证据支撑检查”取代 `sentence_bindings` 坐标契约的裁决作用。外部项目核实（Lyra 有研究侧证据图与英文 DeBERTa NLI；MARVEL 实际仓库名为 `Nikhil-Mukund/marvel`，无 NLI、无账本数据模型）、MO 现有对应物与全部待决定事项（D1–D9）见 [2026-10-10 证据账本调研与决定清单](2026-10-10-evidence-ledger-research-and-decisions.md)。

对下文目标架构的修订：

- “确定性判定”一步由**证据账本**实现：论断 = 服务器切出的每个需证据句（`claim_key = section_key:sentence_id`）；候选链接 = 锚点中的 `evidence_id`；立场主路径为项目内置通用大模型判官（模型网关 → DeepSeek，D1 已确认），现有 grounding 评审逐锚点结论保留为影子基线与回退；费用按 D8，首次真实运行与默认切换需授权；论断结论 `supported / contradicted / insufficient`。
- 原计划的 `report_sentence_units` 表取消，改为 `report_ledger_claims` + `report_ledger_links`（P1-16）。
- 发布裁决（P1-19）：真实性阻断码照旧阻断；坐标/锚点类阻断码改由账本裁决；关键论断未获支持阻断；非关键论断可带可见缺口标注发布（D6 已确认），缺口比例上限按报告类型配置（研究全景 0.40、实验规划 0.35、方法选型 0.30、复现评审 0.25、兜底 0.35，数值已确认）。关键论断（D3 已确认）：结论、决策路径全部需证据句 + 方法比较中的数值指标与比较判断。
- 坐标契约：P1-19 `enforce` 后坐标/锚点类问题不再阻断发布（D9 已确认，账本直接接管，无影子期）；写作 v3（P1-20）降为可选延后，视上线后锚点修复费用再定。
- 默认值：P1-19 合入后 `REPORT_EVIDENCE_GATE_MODE=enforce`（`shadow` = 旧门禁裁决 + 记录账本，仅调试/回滚；`legacy` = 完全退回旧门禁）；`REPORT_CLAIM_STANCE_JUDGE` 在授权真实验证后为 `llm`；`REPORT_SECTION_WRITE_CONTRACT=prose_then_ids`（2026-10-12 负责人批准切换，`bindings` 保留为回退）。真实性阻断（跨任务引用、失效引用、把计划写成已完成）不变。

#### 目标架构（设计决定）

把“写作—定位—绑定—判定—发布”拆成职责单一的阶段，坐标完全由服务器负责，判定按句子分级，发布按章节分级。

```mermaid
flowchart LR
  A[章节写作<br/>模型只输出结构化段落文本] --> B[服务器切句<br/>生成稳定 sentence_id]
  B --> C[绑定<br/>模型只输出 sentence_id → support_id]
  C --> D[逐句容错解析<br/>坏条目隔离，不废整章]
  D --> E[证据账本判定<br/>论断→证据→立场<br/>supported / contradicted / insufficient]
  E --> F{策略}
  F -->|关键论断 unsupported| G[定向修复该句<br/>或降级为 pending]
  F -->|非关键句 unsupported| H[标注缺口或删除该句]
  F -->|全部满足| I[章节 ready]
  G --> E
  H --> I
  I --> J[快照发布<br/>publication_level 分级]
```

要点：

- **句子身份服务器化**：章节正文由模型以“段落数组 + 列表项数组”给出；服务器按确定性规则（中文句号/问号/分号与英文句点，保护缩写与数字）切句，生成 `sentence_id = sha1(section_key, block_id, ordinal, normalized_text)[:12]`。模型在绑定阶段只引用 `sentence_id`，不再输出坐标。
- **逐条容错解析**：绑定响应按条目独立校验。坏条目进入 `binding_rejections`，其余条目照常使用；只有整体 JSON 不可解析才算格式失败。
- **分级判定**：每句给出 `verdict ∈ {supported, weak, unsupported, not_required}`，`not_required` 用于过渡句、问题句、教学句等不承担事实的句子。
- **策略化门禁**（R-003 落实点）：
  - 关键论断（`fact`/`inference`/`recommendation` 且被结论/建议引用）为 `unsupported` → 定向修复一次；仍失败则**降级为 `pending`** 并进入 `pending_warnings`，而不是阻断整份报告。
  - 非关键句 `unsupported` → 删除该句或加“未经证据支持”的可见标注（按模板策略）。
  - 跨任务引用、失效引用、把计划写成已完成实验等**真实性问题仍然阻断**，不降级。
- **章节级发布**：快照新增 `publication_level`：`reader_ready`（无缺口）、`reader_ready_with_gaps`（有降级/删除，但真实性门禁全过）、`blocked`（真实性门禁失败）。前端对 `with_gaps` 显示缺口清单与“补研究/有限报告”入口。

#### 数据模型 / API 变化

| 对象 | 变化 | 兼容 |
|---|---|---|
| `NarrativeSectionGeneration` | 新版 `v3` 去掉 `sentence_bindings[].location`；正文仍是段落/列表 | 旧版继续可读，`reader_contract_version` 区分 |
| ~~新表 `report_sentence_units`~~（2026-10-10 取消） | 由下两行取代 | — |
| 新表 `report_ledger_claims` | `snapshot_id, task_id, section_key, claim_key, sentence_id, block_id, ordinal, text_hash, kind, granularity, criticality, verdict, support_claim_ids JSON` | 每份叙事快照写入（影子）；旧快照无行 |
| 新表 `report_ledger_links` | `snapshot_id, task_id, claim_key, evidence_id, support_claim_id, relationship, origin, stance, confidence, judge` | 同上 |
| `report_snapshots` | 新列 `publication_level`、`gap_summary JSON`（账本汇总） | 旧行回填：`blocked` → `blocked`，`reader_ready=true` → `reader_ready`，否则 `legacy`；旧行 `gap_summary` 为空 |
| `GET /report/versions/{v}` | 响应增加 `publication_level`、`gaps[]` | 新字段可选，旧前端忽略 |
| `GET /report/progress` | `blocker_reason` 增加 `reader_ready_with_gaps` 语义 | 枚举扩展，前端已有兜底文案 |
| 失败码 | 新增 `SENTENCE_BINDING_PARTIAL`（非阻断，记录性）；`enforce` 下新增 issue code `EVIDENCE_LEDGER_CRITICAL_UNSUPPORTED`、`EVIDENCE_LEDGER_GAPS_NOT_ALLOWED`、`EVIDENCE_LEDGER_GAP_RATIO_EXCEEDED` | 外层 `code` 仍为 `MODEL_OUTPUT_CONTRACT_INVALID`，恢复分类不变 |

#### 迁移与兼容

- ~~以 `REPORT_READER_CONTRACT_MODE` 增加 `v3` 值~~（2026-10-10 修订：该开关表示 support 合同版本，与写作契约正交）。改用独立开关 `REPORT_SECTION_WRITE_CONTRACT=bindings|prose_then_ids`（P1-20）、`REPORT_EVIDENCE_GATE_MODE=off|shadow|enforce`（P1-17/P1-19）、`REPORT_CLAIM_STANCE_JUDGE=grounding|llm`（P1-18）；默认均为现行为或只记录，经离线回放与一次授权真实验收后再切默认。
- 旧快照不重算；`publication_level` 回填为确定性映射。
- 恢复中的旧 operation 继续按旧契约完成，不跨契约续跑（避免同一 operation 混用两套指纹）。

#### 分阶段步骤

1. ~~**P1-a 只读影子判定**（P1-08）~~：**已取消**（D9：不设影子期）。
2. **P1-b 容错解析**（P1-09，保留：解析失败在门禁之前，账本无法裁决）：绑定逐条校验上线（仍用旧坐标），坏条目隔离。这一步单独就能消除 `sentence_bindings[9].location` 类全章作废。
3. **P1-c 服务器切句**（P1-10）：`sentence_units`/`sentence_id`；先用于锚点修复，同时作为账本论断键。
4. **P1-c′ 证据账本**（P1-16 表 → P1-17 影子账本，grounding 立场作基线 → P1-18 DeepSeek 立场判官为主路径）：计算并落库；P1-19 合入前只记录。
5. **P1-d 分级发布**（P1-11 记录/展示 `publication_level`、`gap_summary`；P1-19 `enforce` 裁决，合入即默认，D6、D9 已确认）。
5′. **P1-d′ 方法比较表**（P1-21～P1-24，[设计](2026-10-10-method-comparison-design.md)）：方法比较章改为“章首结构化比较表（每格引用来源、测量条件、可比性标记）+ 分歧解释 + 场景建议（输入决策路径）+ 散文”；指标格与场景建议作为关键论断进账本（D3）；建议在 P1-19 默认 `enforce` 前完成。
6. **P1-e 退役坐标契约**（P1-20，⏸ 可选延后）：写作 v3 “只写正文 → 按 `sentence_id` 选支撑”；坐标问题已不阻断，仅当锚点修复费用仍高时由负责人决定启动（需授权真实 A/B）。

#### 测试与可观测性

- 单元：切句器的确定性（同输入同 id）、中英文混排、编号列表、引号内句号；容错解析对 0/1/全部坏条目的行为。
- 性质测试（Hypothesis）：任意段落文本切句后拼接等于原文（去空白规范化）。
- 回放：用 `docs/maintenance` 中已留存的失败任务草稿（2026-10-01、2026-10-09）离线回放，断言 v3 产出 `reader_ready_with_gaps` 而非 `blocked`，且真实性门禁结果不变。
- 指标：`report_publication_level_total{level}`、`claim_verdict_total{verdict}`、`ledger_link_stance_total{stance,judge}`、`binding_rejections_total{reason}`、每份报告的缺口论断比例。缺口比例超过该报告类型的上限（0.25–0.40，D6 已确认）即阻断，防止“降级”掩盖质量下降。
- 立场判定校准：≥100 对中文标注集，REFUTES 精确率 ≥ 0.9 后才允许用于 `enforce`（D4）。

#### 风险

- 降级过多导致报告空洞：用降级比例阈值与 `reader_ready_with_gaps` 的显式缺口展示约束；超过阈值时转为 `blocked` 并给出“补研究”动作。
- 立场判官误判：LLM 判官有漂移、本地英文 NLI 对中文无保证。默认复用 grounding 评审；判官结果记录 `judge`（模型与提示词版本），可按版本回溯；`enforce` 前需离线标注集校准。
- grounding 评审后又被改写的句子没有判定（`unverified`）：保守地视为 `insufficient`；若上线后数据显示比例高，再考虑对这些句子单独调用判官（受 D8 上限约束）。
- 切句规则与模型写作风格不匹配（超长句、列表内多句）：切句器只决定身份，不改文本；超长句在判定阶段可要求拆分修复。
- 与 R-003 的关系必须在 PRD 层确认：本设计不降低“关键论断有证据”的要求，只改变非关键句的处理方式。需要产品负责人签字。

#### 验收标准

- 离线回放：历史两次失败样本在 v3 下均产出快照，`publication_level=reader_ready_with_gaps`，且没有跨任务/失效引用。
- 单句坐标错误不再导致整章 `MODEL_OUTPUT_CONTRACT_INVALID`（单元测试覆盖）。
- 授权真实三仓任务：快照产出率 ≥ 90%（10 次中至少 9 次），降级句比例中位数 ≤ 10%。
- R-003 回归测试全部通过：非 pending 关键 claim 无证据时不会以 `fact` 身份发布。

### 4.2 ARCH-002 预算/预留/恢复/checkpoint 机制过度复杂

#### 现象与证据

- `storage/tables.py` 等处共有 **33 张 SQLModel 表**（`rg "table=True"`）。其中与“执行控制 + 报告恢复”直接相关的至少 13 张：`ExecutionLeaseTable`、`PendingInterruptTable`、`ExecutionBoundaryTable`、`ExecutionStartIntentTable`、`ReportGenerationOperationTable`、`ResearchGenerationOperationTable`、`ReportGenerationStageTable`、`ReportTransportLedgerTable`、`ReportCallReservationTable`、`ReportBudgetGrantTable`、`ReportRecoveryRequestTable`、`ReportRegenerationPlanTable`、`ReportOperationReconciliationAuditTable`。此外还有两个独立的 LangGraph checkpoint SQLite 文件（`config.py:47-48`）。
- 规则分散：`services/report_budget.py` 1354 行、48 个顶层类/函数；`services/report_generation_failure.py` 1135 行、22 个失败码；`services/report_operation_close.py` 739 行；`services/report_recovery_service.py` 414 行。
- 重复问题检查有两套作用域：章节修复按授权（`section_repair_already_used`，`report_budget.py:355`），大纲修复原先按整个 operation（`assert_issue_repair_allowed`，`report_budget.py:278`）。结果是同日实测中“批准重试”被提供，恢复后在 `reader_report_pipeline.py:1133-1143` 立即抛 `RepeatedIssueBlocked` → `OPERATOR_REVIEW`，没有发出新的模型调用。工作区已把大纲检查改为按授权（§5），但这暴露的是结构问题：**同一业务规则（“每次批准允许修一次”）在两处以不同方式实现**。
- `MO_Backend.md` 中描述 operation 收尾语义的单段落超过 2000 字（`docs/context/MO_Backend.md:336`），说明规则已难以用代码结构直接表达。

#### 影响

- 正确性：规则之间的组合状态多，任何一处偏差都会出现“UI 提供动作 → 后端拒绝”的死路。
- 变更成本：新增一种失败类别需要同时改失败分类、恢复动作、预算策略、进度投影、前端文案。
- 排障成本：理解一次失败需要横跨 5～8 张表的行。

#### 根因

1. **缺少聚合根**。“一次报告生成尝试”在概念上是一个聚合（operation + 阶段 + 调用 + 预算 + 恢复），实现上却是多张平级表，各服务直接读写。
2. **策略写死在过程代码里**。重复问题、修复额度、哪些失败可重试，都是 if/else，没有声明式策略表，也就无法一次性检查一致性。
3. **增量叠加**。每次事故修复都加一张表或一个指纹，没有回头合并。

#### 目标架构（设计决定）

建立 `ExecutionControl` 有界上下文，对外只暴露一个应用服务；内部用 4 个聚合，策略声明化。

```mermaid
erDiagram
  RUN ||--o{ ATTEMPT : has
  RUN ||--o{ GRANT : funded_by
  RUN ||--o| INTERRUPT : paused_by
  ATTEMPT ||--o{ CALL : issues
  GRANT ||--o{ CALL : charges
  INTERRUPT ||--o{ DECISION : resolved_by

  RUN {
    string run_id PK
    string task_id
    string kind "execute|report"
    string state "running|waiting|succeeded|failed|needs_review"
    int plan_version
    string input_fingerprint
    string checkpoint_ref
  }
  ATTEMPT {
    string attempt_id PK
    string run_id FK
    string stage "outline|section|grounding|..."
    string section_key
    string outcome "ok|format|evidence|transient|unknown"
    json issue_codes
    string issue_fingerprint
  }
  CALL {
    string call_id PK
    string attempt_id FK
    string grant_id FK
    string request_state "reserved|sent|received|unknown"
    int tokens_in
    int tokens_out
    numeric cost
  }
  GRANT {
    string grant_id PK
    string run_id FK
    int max_logical_calls
    int max_transport_attempts
    int max_wall_seconds
    string source "plan|recovery"
  }
  INTERRUPT {
    string interrupt_id PK
    string run_id FK
    string kind "step_approval|replan|report_recovery"
    string reason_code
    json allowed_actions
    bool requires_charge_ack
  }
  DECISION {
    string decision_id PK
    string interrupt_id FK
    string action
    string idempotency_key
    string grant_id
  }
```

- **策略表**（代码内常量 + 单元测试，而不是数据库）：`(failure_category, stage) → {retry_mode, repair_budget_scope, user_actions}`。“每次批准允许修一次”只在策略里写一次，章节和大纲共用。
- **一致性不变量**由聚合方法保证：例如 `Interrupt.allowed_actions` 必须是 `Policy.actions_for(last_attempt)` 的子集；`approve_retry` 只有在策略判定新授权下可修复时才出现。
- **checkpoint**：两套 LangGraph checkpoint 文件保留（它们是 LangGraph 的内部状态），但 `RUN.checkpoint_ref` 是唯一引用点，业务代码不再自行解析快照 `next`。

#### 数据模型 / API 变化

| 新聚合 | 吸收的现有表 |
|---|---|
| `runs` | `report_generation_operations`、`research_generation_operations`、`execution_leases`（lease 列并入） |
| `run_attempts` | `report_generation_stages`、`report_regeneration_plans`（作为 attempt 的计划字段） |
| `run_calls` | `report_transport_ledger`、`report_call_reservations` |
| `run_grants` | `report_budget_grants` |
| `run_interrupts` + `run_decisions` | `pending_interrupts`、`execution_boundaries`、`execution_start_intents`、`report_recovery_requests` |
| `run_audit` | `report_operation_reconciliation_audits` |

13 张收敛为 7 张；对外 API 路径不变，内部服务换实现。

#### 迁移与兼容

1. 先引入 Alembic（ARCH-015），建立基线迁移。
2. 新表建好后 **双写**：现有服务写旧表的同时写新聚合（通过仓储层装饰），持续一个版本。
3. 后台一次性回填历史数据；对账脚本逐任务比较旧表投影与新聚合投影（状态、允许动作、剩余预算）。
4. 读切换：进度、恢复、执行入口改读新聚合；旧表只写不读。
5. 观察一个版本周期无差异后停写旧表，再在下一个大版本删除。

#### 分阶段步骤

1. **P2-a 策略表抽取**（不改存储）：把重复问题、修复额度、允许动作集中到 `execution_policy.py`，所有调用点改为查询策略。这一步本身就能消除 §4.2 的不一致类缺陷，适合本地先做。
2. **P2-b 不变量测试**：基于策略表生成组合测试（失败类别 × 阶段 × 授权次数），断言“提供的动作 = 可执行的动作”。
3. **P2-c 新聚合与双写**。
4. **P2-d 读切换与旧表下线**。

#### 测试与可观测性

- 状态机模型测试：用 Hypothesis 的 `RuleBasedStateMachine` 驱动“失败 → 中断 → 决策 → 执行 → 失败”的随机序列，断言不变量（不重复扣费、动作可执行、每次授权至多一次同类修复）。
- 对账脚本作为迁移门禁，差异为 0 才允许读切换。
- 结构化日志统一带 `run_id/attempt_id/call_id`；指标 `run_state_total`、`interrupt_actions_offered_total` 与 `decision_rejected_total{reason}`，后者非零即告警（意味着提供了不可执行的动作）。

#### 风险

- 迁移期双写导致写放大与一致性窗口：SQLite 单写者下影响可控；用单事务双写。
- 历史数据存在不完整行（文档已记录 `running` 残留）：回填时标记为 `legacy_incomplete`，不推断成功。
- 范围大：必须拆为上面四步，每步可单独发布与回滚。

#### 验收标准

- 执行控制相关表 ≤ 7 张；`report_budget.py` + `report_generation_failure.py` + `report_operation_close.py` 合计行数下降 ≥ 40%。
- 组合测试覆盖全部（失败类别 × 阶段）对；`decision_rejected_total` 在回放与离线全量中为 0。
- 历史数据对账差异为 0；现有 2035 个离线测试全部通过。

### 4.3 ARCH-003 恢复 API 参数繁多、客户端写死预算并自动确认重复扣费，错误未进 OpenAPI

#### 现象与证据

- `ReportRecoveryRequest` 需要 7 个字段：`interrupt_id`、`idempotency_key`、`expected_plan_version`、`expected_manifest_fingerprint`、`action`、`approved_budget{3 个子字段}`、`acknowledge_possible_duplicate_charge`（`models/report_recovery.py:10-23`）。批准后还需要第二次调用 `/execute`，带另外 4 个字段（`models/report_recovery.py:43-47`）。
- 缺预算或缺确认返回 **422**：`RECOVERY_BUDGET_REQUIRED`（`services/report_recovery_service.py:241-243`、`274-275`）、`RECOVERY_ACK_REQUIRED`（`report_recovery_service.py:354-362`）。同日实测中出现过一次 `POST /report/recovery` 422。
- 这些 422 与 Pydantic 的请求体校验 422（`main.py:106-113`）共用状态码，但响应形状不同（`{"error","detail","next_action"}` 与 `{"error":"validation_error","detail":[...]}`）。路由均未声明 `responses=`（`rg "responses=" routers` 无结果），OpenAPI 只展示 200 与默认 422 校验错误。
- `GET /report/progress`（`routers/report.py:136-147`）返回 200，携带 `recovery.allowed_actions`，但**不说明每个动作需要哪些字段**；客户端必须自行知道 `approve_retry` 要预算、何时要确认。
- 前端写死预算 `2/2/240`，并对 `approve_retry` **无条件发送 `acknowledge_possible_duplicate_charge: true`**（`apps/web/src/api/reportV3.ts:97-150`）。后端的“可能重复扣费需确认”在默认前端路径上形同虚设，与 R-004（付费 API 必须审批）的意图冲突。

#### 影响

- 费用授权：用户没有看到“可能重复扣费”的提示，确认就已发出。
- 集成成本：第三方客户端或脚本（如烟测驱动）必须复制前端的隐式知识。
- 排障：同为 422，无法区分“请求写错”与“业务前置条件未满足”。

#### 根因

1. 乐观并发参数（版本、指纹）直接暴露给客户端，而不是封装在服务端签发的令牌里。
2. 动作所需输入没有随 `allowed_actions` 一起下发（缺少“动作描述符”）。
3. 错误模型没有统一规范（RFC 9457 problem+json 或等价物）。

#### 目标架构（设计决定）

- **动作描述符**：进度与任务资源返回 `available_actions[]`，每个元素包含 `action`、`decision_token`（服务端签名，内含 interrupt_id、plan_version、fingerprint、过期时间）、`requires`（如 `budget`、`charge_ack`）、`suggested_budget`、`charge_ack_message`。
- **一次调用完成决策**：`POST /api/tasks/{id}/decisions`，正文 `{decision_token, action, budget?, charge_ack?, start_execution: bool}`；`start_execution=true` 时在同一事务内创建执行意图并启动，保留 R-001“批准不自动开始执行”的默认（默认 false）。
- **统一错误**：`application/problem+json`，字段 `type`、`title`、`status`、`code`、`detail`、`next_action`、`required_inputs[]`。业务前置条件不满足用 **409/428**（`428 Precondition Required` 表示缺确认/预算），422 只留给请求体格式错误。
- **前端**：`charge_ack` 只能来自用户勾选；预算默认值来自 `suggested_budget`，可调整。

#### 数据模型 / API 变化

| 变化 | 兼容 |
|---|---|
| 新增 `POST /decisions` 与 `available_actions[]` | 旧 `POST /report/recovery`、`/execute` 保留并标 `deprecated`，内部转调 |
| `decision_token`：HMAC-SHA256（密钥来自本地配置），TTL 30 分钟 | 旧参数仍可直接传 |
| 所有路由声明 `responses={409: Problem, 428: Problem, 404: Problem}` | 仅文档变化 |
| 错误码目录 `docs/` + `GET /api/meta/error-codes` | 新增 |

#### 迁移与兼容

两个版本周期内新旧接口并存；前端先切新接口；烟测驱动随后切换；旧接口加 `Deprecation` 响应头后下线。

#### 分阶段步骤

1. **P0-a（可本地先做）**：前端去掉无条件 `acknowledge_possible_duplicate_charge: true`，改为仅在 `requires_unknown_charge_ack` 时显示确认框并由用户勾选；为现有路由补 `responses=` 声明与错误示例。
2. **P1-a**：动作描述符与 `decision_token`。
3. **P1-b**：`/decisions` 端点与 problem+json；旧接口转调。
4. **P1-c**：下线旧接口。

#### 测试与可观测性

- 合约测试：OpenAPI 快照测试（schema 变化必须显式更新快照）；前端 `test:contracts` 增加 problem+json 解析。
- 安全测试：过期/篡改 token 返回 409；重复 `idempotency_key` 幂等。
- 指标：`decision_total{action,result}`、`charge_ack_shown_total`/`charge_ack_given_total`。

#### 风险

- token 密钥管理：本地单用户场景可从 `.env` 派生；商用需进入密钥管理（ARCH-018）。
- 一次调用即启动执行可能被误用：默认 `start_execution=false`，UI 二次确认。

#### 验收标准

- 前端任何路径不再自动发送重复扣费确认（单元测试断言）。
- OpenAPI 中所有报告/执行写接口声明非 2xx 响应；错误响应 100% 为 problem+json（契约测试）。
- 第三方脚本仅凭 `available_actions` 即可完成恢复，不需要硬编码字段（烟测驱动改造后验证）。

### 4.4 ARCH-004 烟测 CLI 在任何真实路径上都拒绝

#### 现象与证据

- `scripts/smoke_live_image_framework.py:741-748`：未传 `--authorize-live` 返回 2；传了任何字符串也打印“authorization was checked and no model request was sent”并返回 2。结构化 `SmokeAuthorization`（`:48-70`）只能由 Python 调用方构造，CLI 无法生成。
- 文档对此是明确的设计（`MO_Backend.md:370`：“CLI 本身仍不启动真实运行。RPT-016 仍是 open。”），但结果是**仓库里没有任何可执行的真实验收入口**；每次验收都要临时写 Python 驱动，授权边界反而更难审计。

#### 影响

真实端到端验收不可重复，结果无法横向比较；“授权”停留在聊天记录而不是机器可校验的工件里。

#### 根因

把“防止误触发付费”实现为“CLI 永远不触发”，而不是“CLI 只接受可验证的授权工件”。

#### 目标架构（设计决定）

- **授权工件**：`smoke-authorization.json`，字段与 `SmokeAuthorization` 一一对应，外加 `issued_by`、`issued_at`、`expires_at`、`max_cost`、`task_scope`（新建或指定 `task_id`）、`nonce`。由 `mo-smoke authorize` 子命令交互式生成（逐项确认金额、时限、可恢复类别），写入 `output/smoke-remediation/<session>/`（已被 `.gitignore`）。
- **CLI 执行**：`mo-smoke run --authorization <file>` 校验签名（本地 HMAC）、过期时间与 nonce 未使用，然后调用 `run_smoke_driver`。
- **预算硬顶**：驱动层累计真实花费（来自 `run_calls`，见 ARCH-002），超过 `max_cost` 立即停止并退出码 3。

#### 数据模型 / API 变化

无产品 API 变化；新增 CLI 子命令与授权文件 schema（JSON Schema 入库）。

#### 迁移与兼容

保留现有 `--evaluate`、`--status` 行为与退出码含义；`--authorize-live <字符串>` 继续拒绝并提示使用 `authorize` 子命令。

#### 分阶段步骤

1. 授权文件 schema 与校验函数（纯离线，可本地做）。
2. `authorize` 交互子命令。
3. `run` 子命令接入驱动；先在离线 fake API 上全流程测试。
4. 首次授权真实运行，结果写入 `docs/maintenance` 验收记录。

#### 测试与可观测性

- 离线：过期、篡改、nonce 重放、超预算四类拒绝路径；`scripts/test_smoke_live_image_framework.py` 迁入 `apps/api/mo_api/tests`（当前位于 `testpaths` 之外，默认不运行）。
- 运行时：会话目录下 `events.jsonl` 记录每次 API 调用与累计费用。

#### 风险

授权文件被复制复用：nonce 一次性 + 本地已用 nonce 记录。

#### 验收标准

无授权或无效授权时零网络请求（测试中用 respx 断言）；有效授权下可无人值守跑完一次三仓烟测并产出验收记录。

### 4.5 ARCH-005 执行中断/失败原因不在任务 API 中暴露

#### 现象与证据

- `TaskResponse` 只有 `status` 与可选 `execution_context`（`models/task.py:51-64`）。
- `execution_context` 仅在 `REPLAN`/`REPORT_RECOVERY` 类中断且状态为 `RESUME_PENDING`/`WAITING_USER` 时返回，且只含 `interrupt_id`、`expected_plan_version`、`expected_input_fingerprint`（`services/execution_start_intent.py:87-107`）。**不含 `kind`、`reason`、`node`、失败码**；`STEP_APPROVAL` 中断完全不暴露。
- `PendingInterruptTable` 已存有 `node`、`kind`、`status`、`reason`（`storage/tables.py:137-140`），只是没有投影出去。
- 失败时 `_fail_task` 只把原因写进节点事件，然后把任务置为 `FAILED`（`services/execution_service.py:1290-1302`）。同日排查重新规划缺陷时，`GET /api/tasks/{id}` 只返回 `"status":"FAILED"`，原因（`completed without a persisted report`）必须靠给 `_fail_task` 打补丁才拿到。

#### 影响

前端与脚本只能拉取并解析事件流来猜原因；SSE 断线后原因丢失；运营无法按失败原因统计。

#### 根因

任务资源被设计为“状态枚举”，中断与失败被视为事件流的职责，缺少“当前阻塞原因”的读模型。

#### 目标架构（设计决定）

任务资源增加只读投影 `blocking`：

```json
{
  "status": "WAITING_USER_APPROVAL",
  "blocking": {
    "kind": "report_recovery | replan | step_approval | failure",
    "reason_code": "BINDING_INVALID",
    "reason": "第 3 章证据绑定不完整（已脱敏）",
    "node": "report_writer",
    "since": "2026-10-09T07:44:59Z",
    "available_actions": [ ... ARCH-003 动作描述符 ... ]
  }
}
```

- 失败也写入投影：`kind=failure`，`reason_code` 来自统一失败码目录。
- 脱敏规则沿用现有错误脱敏（不含 operation key、profile ID、提示词、路径、密钥）。

#### 数据模型 / API 变化

`tasks` 表新增 `last_failure_code`、`last_failure_reason`、`last_failure_node`、`last_failure_at`（或由 ARCH-002 的 `run_interrupts` 投影）；`TaskResponse.blocking` 可选字段；任务列表 `GET /tasks/page` 增加 `blocking.kind` 便于筛选。

#### 迁移与兼容

新增可选字段，旧客户端无感；历史失败任务回填：从最后一条 `FAILED` 节点事件提取原因。

#### 分阶段步骤

1. **P0（可本地做）**：`_fail_task` 同时写任务失败列；`public_execution_context` 扩展 `kind/reason/node`；补测试。
2. 前端任务详情显示阻塞原因卡片。
3. 与 ARCH-003 动作描述符合并。

#### 测试与可观测性

每类中断/失败各一条集成测试，断言 `GET /tasks/{id}` 的 `blocking` 内容且不含敏感字段（复用现有脱敏断言工具）。指标 `task_blocking_total{kind,reason_code}`。

#### 风险

原因文本泄露内部细节：只输出码目录中的固定文案 + 已脱敏短句。

#### 验收标准

所有 `FAILED`、`WAITING_USER_*` 任务的 `GET /tasks/{id}` 都带 `blocking`；不读事件流即可解释任务为何停下。

### 4.6 ARCH-006 Demo 种子自相矛盾

#### 现象与证据（本次探针，`/tmp` 独立库，`DEMO_MODE=true`）

| 读取 | 结果 |
|---|---|
| `GET /api/tasks/demo_mo_task_001` | `status: DONE` |
| `GET .../report/versions` | 唯一版本 `status: draft` |
| `GET .../report/progress` | `progress_percent: 99`，`message: 当前候选还不能阅读，不能标成完成。`，`blocker_reason: reader_not_ready`，`can_leave_page: false` |
| `GET .../report/quality` | `deterministic_gate_passed: true` |
| `GET .../report` | 结论段为“优先评估 langchain”，同时 `pending_warnings` 列出多条待确认论断 |

- 种子直接把任务行写成 `DONE`（`demo/fixtures/demo_task_data.py:359`），随后调用 `generate_for_workflow` 生成一份 `draft` 快照（`services/demo_service.py:61-67`），从未经过 `confirm-report`。
- 每次启动都覆盖任务行（`demo_service.py:32-39`），时间字段为不带时区的 `2026-06-01T12:00:00`。

#### 影响

Demo 是新用户第一眼看到的东西，却同时宣称“已完成”和“不能阅读”；也说明状态机不变量（`DONE` ⇒ 存在已确认快照）没有在存储层被强制。

#### 根因

种子绕过服务层直接写表，状态机只在服务层检查；Demo 数据与报告读者契约（`reader_ready`）独立演进，没有一致性测试。

#### 目标架构（设计决定）

- **种子走服务层**：`DemoService` 通过 `TaskService` 创建任务、写产物，最后调用与用户相同的 `confirm-report` 流程得到 `DONE`；或者明确停在 `REPORT_DRAFT` 并在 UI 上标为“样例草稿”。二选一，推荐前者。
- **不变量下沉**：仓储层 `TaskRepository.update_status` 对 `DONE` 校验“存在已确认快照”，对 `REPORT_DRAFT` 校验“存在快照”。
- 种子幂等：只在任务不存在时创建；需要刷新时用显式 `POST /api/demo/seed?reset=true`。

#### 数据模型 / API 变化

无 schema 变化；`POST /api/demo/seed` 增加 `reset` 参数。

#### 迁移与兼容

已有 Demo 库：启动时检测到“`DONE` 但无确认快照”的 demo 任务，按新流程重建（仅限 `demo_` 前缀任务）。

#### 分阶段步骤

1. **P0（可本地做）**：新增一致性测试（Demo 种子后断言 `DONE` ⇒ 已确认且 `reader_ready`），先让它失败。
2. 修种子走服务层；必要时调整 Demo fixture 让报告达到 `reader_ready`。
3. 仓储层不变量。

#### 测试与可观测性

全局不变量测试：遍历所有离线集成测试结束时的库，断言 `DONE` 任务都有已确认快照（pytest 会话级 fixture）。

#### 风险

仓储层不变量可能让既有测试 fixture 失败：先以警告模式运行一个版本，统计违反点再收紧。

#### 验收标准

Demo 启动后任务、快照、进度、质量四个读接口语义一致；不变量测试在全量离线中为绿。

### 4.7 ARCH-007 仓库存在性依赖 5 秒 HEAD

#### 现象与证据

- gitingest 克隆前调用 `check_repo_exists`：用 `httpx.AsyncClient(follow_redirects=True)` 对仓库 URL 发 `HEAD`，未设超时即 httpx 默认 5 秒；任何 `RequestError`（含超时）返回 `False`；401/403/404 一律返回 `False`（`apps/api/.venv/.../gitingest/utils/git_utils.py:135-157`）。随后抛 “Repository not found”（`gitingest/clone.py:77-79`）。
- MO 适配器把错误文本里的 “not found” 映射为 `INGEST_NOT_FOUND`（`adapters/repo_ingest/gitingest_adapter.py:281-286`），这是**不可重试**的终态类别。
- 首次环境搭建时实测：网络较慢时公开仓库被判为 `INGEST_NOT_FOUND`；提供 `GITHUB_TOKEN` 后改走 API 才恢复。GitHub 未认证请求的 403 限流同样会被判为“不存在”。

#### 影响

可重试的网络问题被永久化，用户被告知仓库不存在；大仓库/慢网络场景失败率高。

#### 根因

存在性检查是第三方库的内部实现细节，MO 没有自己的“仓库可达性”模型，只能事后解析错误字符串。

#### 目标架构（设计决定）

```mermaid
sequenceDiagram
  participant N as repo_ingest 节点
  participant P as RepoProbe（MO 自有）
  participant G as GitHub API / git ls-remote
  participant I as gitingest
  N->>P: probe(url, token?)
  P->>G: GET /repos/{o}/{r}（有 token）或 git ls-remote（无 token）<br/>超时 15s，指数退避 3 次
  G-->>P: 200 / 404 / 403+RateLimit / 超时
  P-->>N: exists | not_found | forbidden | rate_limited(reset_at) | unreachable
  alt exists
    N->>I: ingest（跳过 gitingest 自带 HEAD 检查）
  else rate_limited / unreachable
    N-->>N: INGEST_TRANSIENT，可重试，带 retry_after
  else not_found / forbidden
    N-->>N: 终态，提示检查 URL 或权限
  end
```

- `RepoProbe` 区分 5 种结果；只有 GitHub API 明确 404（有 token）或 `ls-remote` 明确 “Repository not found” 才算 `not_found`。
- 绕过 gitingest 内置检查：调用其克隆函数时传入已解析的 commit（gitingest 支持按 commit 克隆）或在 worker 内自行 `git clone --filter=blob:none --depth=1`，再交给 gitingest 的本地路径摄取。
- Discovery 阶段已拿到的元数据（stars、默认分支）缓存进探针结果，摄取时复用，减少一次网络往返。

#### 数据模型 / API 变化

`repo_ingest_records` 增加 `probe_result`、`probe_detail JSON`、`retry_after`；失败码新增 `INGEST_RATE_LIMITED`、`INGEST_UNREACHABLE`。

#### 迁移与兼容

旧记录 `probe_result=null`；`INGEST_NOT_FOUND` 语义收窄，前端文案同步。

#### 分阶段步骤

1. **P0（可本地做）**：在 `gitingest_adapter` 中，对 “Repository not found” 先做一次 MO 自有的 `git ls-remote` 复核（15 秒超时），复核成功则按 `INGEST_TRANSIENT` 处理并重试。改动小、收益直接。
2. `RepoProbe` 正式模块与 GitHub API 限流头解析。
3. 绕过 gitingest 内置检查。

#### 测试与可观测性

respx 模拟 HEAD 超时、403 限流、404；子进程 fake 模拟 `ls-remote`。指标 `repo_probe_total{result}`、`repo_probe_latency_seconds`。

#### 风险

`git ls-remote` 依赖本机 git 与网络代理配置；worker 已依赖 git，风险可控。

#### 验收标准

人为注入 HEAD 超时时，公开仓库不再被判为 `INGEST_NOT_FOUND`；真实不存在的仓库仍在 30 秒内给出终态。

### 4.8 ARCH-008 脚本写入被跟踪的 runtime 文件，数据库入库

#### 现象与证据

- 当前被跟踪的运行时文件 33 个（`git ls-files | grep -E "runtime/|\.db$"`），包括：
  - `apps/api/runtime/mo.db`（124 KB，提交 `b435922` 起入库）；
  - `runtime/mo_execute_checkpoints.db-shm`、`-wal`；
  - `runtime/pytest-basetemp/**/test.db` 等 18 个测试临时库；
  - `runtime/diagnostics/**`（含 `production.db`、`prototype.db`，约 1.7 MB）；
  - `runtime/live_repo_discovery.{json,md}`、`runtime/live_brief_diagnose.json`。
- 写入方：`scripts/live_repo_discovery.py:456-457、481` 直接写 `ROOT/runtime/*.json|md`（这三个路径被跟踪）；`scripts/verify_paperqa_e2e.py:81` 写 `scripts/runtime/paper_test/`（运行结束删除文件，但目录留存）。
- `.gitignore` 只忽略 `runtime/*.db` 等顶层模式（`.gitignore` “运行时产物”段），不覆盖 `apps/api/runtime/`、`runtime/pytest-basetemp/`、`runtime/diagnostics/`、`runtime/*.json`。
- `apps/api/runtime/mo.db` 的来源：`database_url` 默认 `sqlite:///./runtime/mo.db`，`get_settings` 会把它转成基于项目根的绝对路径（`config.py:148-172`），注释标为 FIX-1；推测早期版本没有这一转换，从 `apps/api` 启动时在该目录生成了库并被提交（风险推断，未逐提交核实）。
- 文档已承认这是历史债务（`docs/README.md` 末段、`AGENTS.md` §3）。

#### 影响

- 数据泄露风险：被跟踪的业务库可能含任务目标、仓库 URL、模型输出片段；诊断库名为 `production.db`。
- 噪声：运行脚本后工作区出现修改，容易被误提交。

#### 根因

运行时目录与源码目录同根；没有“运行时根目录”单一配置；脚本各自拼路径。

#### 目标架构（设计决定）

- **单一运行时根**：`MO_RUNTIME_DIR`（默认 `<repo>/runtime`，生产建议仓库外，如 `~/.local/share/mo` 或 `/var/lib/mo`）。所有数据库、索引、诊断、脚本输出都从 `settings.runtime_dir` 派生；脚本不得自行拼 `ROOT/"runtime"`。
- **忽略规则收紧**：`runtime/` 整体忽略，仅保留 `runtime/.gitkeep`；`apps/api/runtime/` 忽略。
- **诊断工件**：需要留档的诊断结果转为 Markdown 摘要进 `docs/maintenance/`，原始库不入库。

#### 数据模型 / API 变化

无。

#### 迁移与兼容

1. 单独一个清理提交：`git rm --cached` 上述文件（**不删除本地副本**），更新 `.gitignore`。
2. 若需从历史中彻底移除（含敏感内容），另行评估 `git filter-repo` 并通知所有协作者；这是破坏性操作，需仓库所有者单独决定。
3. 脚本改用 `settings.runtime_dir`，输出路径打印到 stdout。

#### 分阶段步骤

1. **P0（可本地做）**：审计被跟踪的 33 个文件内容是否含敏感数据（只读 SQLite 查询）。
2. 清理提交 + `.gitignore`。
3. 脚本路径统一；增加 pre-commit 钩子拒绝 `*.db`、`*.db-wal`、`runtime/**`。

#### 测试与可观测性

CI 检查：`git ls-files | grep -E '\.db(-wal|-shm)?$|^runtime/'` 必须为空（除 `.gitkeep`）。

#### 风险

本地有人依赖这些被跟踪文件做调试：清理前在 PR 中列清单，`--cached` 保证本地不丢。

#### 验收标准

运行任意脚本与全量测试后 `git status` 干净；仓库内无 SQLite 文件。

### 4.9 ARCH-009 PaperQA 遇 Semantic Scholar 429 静默返回空

#### 现象与证据

- `PaperQAAdapter.query_papers` 对每个文档 `aadd`，异常只记 `warning` 并计数；**全部失败时直接返回 `PaperAnswer(answer="", contexts=[])`**（`adapters/paper_research/paperqa_adapter.py:209-223`）。
- paper-qa 默认在 `aadd` 时查询 Crossref/Semantic Scholar 元数据；未配置 `SEMANTIC_SCHOLAR_API_KEY` 时易被 429 限流。同日实测 `verify_paperqa_e2e.py` 在 Step 3 因 `429 Too Many Requests`（`api.semanticscholar.org/graph/v1/paper/search/match`）失败；关闭 `parsing.use_doc_details` 后同样的文档与模型全部通过。
- 产品适配器在另一次实测中恰好未被限流，返回 721 字答案——说明结果**取决于第三方限流的偶然性**。
- 适配器未暴露 `use_doc_details`、元数据提供方、API key 等配置（`paperqa_adapter.py:201-207`）。

#### 影响

空答案被下游当作“没有论文证据”，可能导致报告结论遗漏关键文献，且用户无从得知是限流造成的。违背 R-003 的精神（证据缺失与证据不存在必须区分）。

#### 根因

外部依赖失败被折叠为“空结果”；结果类型没有“失败/部分成功”语义。

#### 目标架构（设计决定）

- **结果类型显式化**：`PaperAnswer` 增加 `status ∈ {complete, partial, failed}`、`doc_failures[]`（`{doc, code: METADATA_RATE_LIMITED|PARSE_FAILED|EMBEDDING_FAILED, retry_after}`）、`diagnostic_codes[]`，与 `WebResearchResult` 已有的 `status/diagnostic_codes` 对齐。
- **元数据查询策略**：默认 `use_doc_details=False`（本地文件已由用户提供，元数据只是增强）；若启用，必须配置 key 并带退避重试，429 进入 `partial` 而不是失败整个文档。
- **下游消费**：`paper_research` 节点在 `failed/partial` 时写入证据缺口（pending claim）与可见诊断，而不是空证据。

#### 数据模型 / API 变化

`PaperAnswer` 新字段；新配置 `PAPERQA_USE_DOC_DETAILS`（默认 false）、`SEMANTIC_SCHOLAR_API_KEY`、`CROSSREF_MAILTO`（透传给 paper-qa）；`.env.example` 与 README 同步。

#### 迁移与兼容

新字段有默认值；旧调用方只看 `answer` 的行为不变，但不再收到“伪成功”的空答案（`status=failed` 时节点会记录缺口）。

#### 分阶段步骤

1. **P0（可本地做）**：`aadd` 全部失败时抛 `PaperResearchError(code=...)` 而不是返回空；`Settings(parsing={"use_doc_details": False})` 设为默认。各约 10 行改动 + 测试。
2. 结果类型扩展与节点消费。
3. 可选启用元数据并实现退避。

#### 测试与可观测性

单元：模拟 `aadd` 抛 429 → `status=failed` 且带 `METADATA_RATE_LIMITED`；部分文档失败 → `partial`。指标 `paper_doc_add_total{result}`。

#### 风险

关闭元数据后引用格式变简单（无 DOI/作者）：报告引用以本地文件名与用户提供的 URL 为准，可接受；需要时用户显式开启。

#### 验收标准

注入 429 时节点输出可见缺口与诊断码，永不返回无诊断的空答案；`verify_paperqa_e2e.py` 在无 Semantic Scholar key 时稳定通过。

### 4.10 ARCH-010 写死带日期的 embedding 模型；embedding 双轨

#### 现象与证据

- 带日期快照名出现在：`apps/api/model_profiles.json:87-89`（profile `qwen-embedding-vision-plus`）、`adapters/embeddings/dashscope_embedding.py:33、45`（维度表与类默认值）、`scripts/verify_paperqa_e2e.py:63`。
- 同日实测：账号对 `tongyi-embedding-vision-plus-2026-03-06` 的免费额度耗尽（403 `AllocationQuota.FreeTierOnly`），而不带日期的别名 `tongyi-embedding-vision-plus` 与 `-flash` 均可用。
- 端点写死为北京区 `dashscope.aliyuncs.com`（`dashscope_embedding.py:26-29`），`QWEN_BASE_URL` 不生效（`docs/MO_环境配置与网关核查.md:230` 已记录）。
- 默认角色 `MODEL_ROLE_EMBEDDING=qwen-embedding-vision-flash`（768 维），解析得到的 `dimension` 为 `None`（实测 Step 4），依赖服务端默认维度。
- 仓库 Chroma 索引始终用本地 MiniLM（384 维），不受 `MODEL_ROLE_EMBEDDING` 控制（README 第 72 行）。系统中存在两套 embedding，互不知晓。

#### 影响

- 额度/下线/区域差异直接造成功能不可用。
- 若有人把 PaperQA 索引持久化后切换模型或维度，向量空间不一致而不报错（风险）。

#### 根因

模型身份（“哪个模型”）与部署选择（“哪个快照、哪个区域、几维”）没有分层；索引不记录生成它的 embedding 身份。

#### 目标架构（设计决定）

- **Embedding profile 分层**：`family`（如 `tongyi-embedding-vision`）、`tier`（plus/flash）、`version`（`latest` 或日期）、`dimension`（显式）、`region/base_url_env`。业务只引用 profile ID。
- **索引身份戳**：每个向量索引（Chroma collection、PaperQA 索引目录）写入 `embedding_fingerprint = sha256(provider, model, version, dimension, normalization)`；读取时不匹配即拒绝并提示重建。
- **两套 embedding 统一入口**：`EmbeddingService.for_purpose("repo_index" | "paper_qa" | "web_research")`，各自绑定 profile；本地 MiniLM 也是一个 profile（`provider=onnx-local`）。

#### 数据模型 / API 变化

`model_profiles.json` 的 embedding profile 增加 `version`、`dimension`（必填）、`region`；新增 `EMBEDDING_PURPOSE_*` 角色绑定（或扩展 `MODEL_ROLE_EMBEDDING` 为按用途映射）。索引元数据文件 `index_manifest.json`。

#### 迁移与兼容

缺 `dimension` 的旧 profile 启动时用内置维度表补齐并警告；旧索引无身份戳时视为 `legacy`，首次读取写入当前戳（假设未切换过模型），并在文档中说明。

#### 分阶段步骤

1. **P0（可本地做）**：默认值与脚本改为免费额度内的 `tongyi-embedding-vision-flash`（768 维，2026-10-09 负责人决定，见任务 P0-04），维度显式写入；`dashscope_embedding.py` 端点读 `QWEN_BASE_URL`。
2. 索引身份戳与校验。
3. `EmbeddingService` 统一入口。

#### 测试与可观测性

预检（`preflight`）增加 embedding 探测：对每个用途发一次 1 句话请求，报告维度与可用性。指标 `embedding_request_total{profile,result}`。

#### 风险

别名指向的模型版本会被供应商升级，导致向量漂移：身份戳记录解析后的实际版本（若 API 返回），并在变化时提示重建。

#### 验收标准

额度耗尽的快照不再影响默认路径；切换 embedding profile 后读取旧索引会明确报错而不是返回错误结果。

### 4.11 ARCH-011 `WEB_SEARCH_RETRIEVER`、`DEFAULT_ALLOW_*` 声明未接线

#### 现象与证据

- `config.py:51` 声明 `web_search_retriever`，`config.py:118-121` 声明四个 `default_allow_*`；生产代码无任何读取（`rg` 仅命中 `tests/conftest.py:293`）。
- `.env.example` 注释已写明“当前仅在 Settings 声明，GPTResearcherAdapter 未读取”；`AGENTS.md` §3 与 `MO_DevPlan.md` 当前待办第 1 条均记录为待决定事项。
- gpt-researcher 实际检索器由其自身默认值（Tavily）或进程环境变量 `RETRIEVER` 决定。

#### 影响

配置面存在“看似可配实则无效”的开关，运维会误以为已切换检索器或默认权限。

#### 根因

先声明配置、后实现消费，缺少“声明即被消费”的检查。

#### 目标架构（设计决定）

- **接线或删除**，不保留第三种状态：
  - `WEB_SEARCH_RETRIEVER` → 在 `GPTResearcherAdapter` 的受控配置中作为 `RETRIEVER` 传入（见 ARCH-014 的配置对象，而不是改进程环境）；取值白名单（`tavily`、`duckduckgo`、`searx` 等实际安装可用者）。
  - `DEFAULT_ALLOW_*` → 作为 `TaskCreate.permissions` 的服务端默认值，并通过 `GET /api/meta/defaults` 暴露给前端，前端表单初值来自该接口。
- **配置消费检查**：单元测试遍历 `Settings.model_fields`，对每个字段断言在 `mo_api` 非测试代码中至少被引用一次，或列入显式豁免表（带理由）。

#### 数据模型 / API 变化

新增 `GET /api/meta/defaults`；`TaskPermissions` 默认值来源变化（行为变化，需在 Process 记录）。

#### 迁移与兼容

`DEFAULT_ALLOW_*` 的现有默认值与前端当前硬编码默认一致时无行为变化；不一致处列入发布说明。

#### 分阶段步骤

1. **P1（可本地做）**：配置消费检查测试（先豁免现有未接线项，防止新增）。
2. 接线 `WEB_SEARCH_RETRIEVER`。
3. 接线 `DEFAULT_ALLOW_*` 与 meta 接口、前端改造。

#### 测试与可观测性

启动日志打印“已生效配置摘要”（不含密钥）；预检报告列出检索器与默认权限。

#### 风险

`DEFAULT_ALLOW_REPO_CLONE=true` 若成为服务端默认，需确认不违反 R-004（克隆属于计划审批覆盖范围，PlanMode 仍需批准）。

#### 验收标准

`Settings` 中不存在未被消费且未豁免的字段；切换 `WEB_SEARCH_RETRIEVER` 后研究日志显示对应检索器。

### 4.12 ARCH-012 工具链与文档以 Windows 为中心，无 CI

#### 现象与证据

- `AGENTS.md` §4 的启动、测试命令全部为 `apps/api/.venv/Scripts/python.exe` 与 `npm.cmd`；`README.md` 16 处、`MO_DevPlan.md` 26 处、`MO_Backend_Testing.md` 7 处 Windows 专用写法；脚本文档串使用反斜杠路径（`scripts/live_repo_discovery.py:4-5`）。
- 修复前，`tests/unit/test_repo_ingest_worker.py` 在模块级调用 `ctypes.WinDLL`，Linux 上收集即报错；worker 在 POSIX 上不会杀子进程组，超时后孙进程残留（已在工作区修复，见 §5）。
- 仓库没有 `.github/workflows` 或其他 CI 配置；依赖未锁版本（已在工作区锁定）导致 sqlmodel/FastAPI 升级后 27 个测试失败而无人察觉。
- 维护记录中的运行路径为 `D:\MyProject\MO`（如 [2026-10-01 记录](2026-10-01-live-image-framework-smoke-failure.md) §2）。

#### 影响

Linux/macOS 开发者与容器部署需要自行摸索；平台相关缺陷只在换平台时暴露；回归只能靠个人本地执行。

#### 根因

项目起源于单一 Windows 开发机；“可移植性”从未进入验收标准。

#### 目标架构（设计决定）

- **任务运行器**：仓库根增加跨平台任务入口（`justfile` 或 `Makefile` + `scripts/*.py`），命令名统一：`dev-api`、`dev-web`、`test-api`、`test-web`、`lint`、`build`、`preflight`。文档只写任务名，平台差异在任务定义里处理。
- **CI 矩阵**：GitHub Actions，`ubuntu-latest` + `windows-latest`，Python 3.13，Node 24；作业：后端离线测试（`-m "not live_model"`，以 `constraints.txt` 安装）、前端 contracts/unit/lint/build、`git ls-files` runtime 检查（ARCH-008）、OpenAPI 快照（ARCH-003）。
- **容器**：`Dockerfile`（API）+ `docker-compose.yml`（API + 静态前端），运行时根挂卷（ARCH-008）。
- **平台抽象**：进程树管理收敛在 `worker_client.py` 的平台分支（Windows Job Object / POSIX 进程组），测试按平台标记 `@pytest.mark.windows_only` / `posix_only`。

#### 数据模型 / API 变化

无。

#### 迁移与兼容

文档中保留 PowerShell 示例作为“Windows 备注”，主示例改为任务名。

#### 分阶段步骤

1. **P0（可本地做）**：CI 工作流（Linux 单平台起步）+ 依赖锁安装。
2. 任务运行器与文档改写。
3. Windows 矩阵、容器镜像。

#### 测试与可观测性

CI 时长、失败率；`pytest --durations=30` 输出作为工件，支撑后续性能审计（`AGENTS.md` §5 第 3 条）。

#### 风险

全量后端离线测试约 14 分钟：CI 按目录分片并行；PR 只跑受影响目录 + 夜间全量。

#### 验收标准

PR 必须通过 Linux + Windows CI；新成员在任一平台按 README 任务名 15 分钟内跑通测试。

### 4.13 ARCH-013 LangGraph 路由与状态更新隐式耦合

#### 现象与证据

- 提交 `55d7573`（2026-10-01）把 `repo_ingest` 改为通过 `Command(goto=...)` 路由，并删除了 `repo_ingest → code_understanding` 静态边（`workflows/execute_graph.py:41-52`）。
- 重新规划后的恢复路径调用 `graph.aupdate_state(config, {...})` 而不指定 `as_node`。LangGraph 会把更新视为“最后写入节点”（`repo_ingest`）所写，并**只按静态边**重算后继；由于静态边已删除，`next` 变为空，图直接结束，任务以 `completed without a persisted report` 失败。
- 用二分定位到 `55d7573` 为首个坏提交；`test_plan_flow.py::test_executing_replan_pauses_and_resumes_from_checkpoint` 从该提交起一直失败，持续 8 天无人发现（无 CI，见 ARCH-012）。工作区已修复为保留原待执行节点（`services/execution_service.py:1013-1025`），见 §5。

#### 影响

图结构的局部改动静默破坏远处的恢复逻辑；同类风险存在于任何对 checkpoint 做 `update_state` 的代码（`execution_service.py:375`、`:1012`、`:1022-1026`）。

#### 根因

业务代码直接操作 LangGraph 的低层 API，并隐式依赖图拓扑；没有“图控制”抽象和拓扑契约测试。

#### 目标架构（设计决定）

- **GraphController 门面**：所有 `aget_state/aupdate_state/astream` 调用收敛到一个模块，提供语义化操作：`pause_at_boundary()`、`patch_state_preserving_route(update)`、`restart_from(node)`、`mark_terminal()`。
- **拓扑契约**：图定义导出“节点 → 可能后继集合”（静态边 ∪ `Command` 目标白名单），启动时与测试中校验；`route_*` 函数声明其 `goto` 目标集合（装饰器），未声明的目标运行时报错。
- **恢复契约测试**：对每个可暂停节点自动生成“在该节点后暂停 → 更新状态 → 恢复”测试，断言恢复后到达下一节点。

#### 数据模型 / API 变化

无对外变化。

#### 迁移与兼容

门面先包裹现有调用，不改行为；逐个替换调用点。

#### 分阶段步骤

1. **P1-a（可本地做）**：生成式恢复契约测试（参数化遍历执行图节点）。
2. GraphController 门面与调用点替换。
3. 拓扑契约声明与启动校验。

#### 测试与可观测性

图拓扑快照测试（Mermaid 导出入库比较，`graph.get_graph().draw_mermaid()`），改图必须更新快照，评审可直观看到变化。

#### 风险

LangGraph 升级改变 `update_state` 语义：门面集中后只需改一处，并由契约测试覆盖。

#### 验收标准

执行图每个可暂停节点都有恢复契约测试；业务代码中直接调用 `aupdate_state` 的位置为 0（门面除外）。

### 4.14 ARCH-014 第三方研究库经进程级环境变量交换配置

#### 现象与证据

- `GPTResearcherAdapter` 通过 `_swap_env` 临时改写 `os.environ`（`FAST_LLM`、`SMART_LLM`、`EMBEDDING`、`DASHSCOPE_API_KEY` 等），完成后恢复（`adapters/paper_research/gpt_researcher_adapter.py:150-163`），用模块级 `asyncio.Lock` 串行化（`:166-176`、`:441`）。
- 这把同一进程内所有网页研究**串行化**，且锁只防住本适配器自身；同进程其他读环境变量的库（LiteLLM、dashscope SDK）在交换窗口内会读到被替换的值（风险）。
- 依赖缺失：gpt-researcher 的 DashScope embedding 路径需要 `dashscope` 包，原 `requirements.txt` 未列出，实测报 `No module named 'dashscope'`（已在工作区补锁 `dashscope==1.27.7`）。
- 网络安全策略未建模：本机 DNS 把所有域名解析到 `198.18.0.1`，gpt-researcher 的 SSRF 防护跳过全部抓取，结果 `status=partial`、`WEB_RESEARCH_CONTEXT_UNVERIFIED`；需进程环境 `ALLOW_PRIVATE_URLS=true` 才能完整运行。MO 没有对应配置项与预检。

#### 影响

并发研究被串行；配置泄漏到无关组件的风险；部署环境差异（代理、假 IP DNS）只能靠读第三方源码排查。

#### 根因

第三方库以环境变量为主要配置面，MO 没有隔离层。

#### 目标架构（设计决定）

- **子进程隔离**：网页研究与 PaperQA 在独立 worker 子进程中运行（复用 `repo_ingest` 的 worker 模式与进程组管理），配置以显式 `env` 字典传入子进程，主进程环境不变；并发度由 worker 池大小控制。
- **研究网络策略**：`WEB_RESEARCH_ALLOW_PRIVATE_URLS`（默认 false）、`WEB_RESEARCH_PROXY`，由 MO 配置传入 worker；预检对一个公开域名做 DNS 解析，若落在 `198.18.0.0/15` 等保留段则提示“代理/假 IP 环境，需显式允许”。
- **依赖声明**：每个适配器声明其可选依赖（extras：`mo-api[paper]`、`mo-api[web]`），预检检查 import 可用性。

#### 数据模型 / API 变化

新增上述配置；`PreflightService`（`services/preflight_service.py`，执行前由 `routers/events.py:119-129` 调用）增加研究组件检查项。

#### 迁移与兼容

worker 化对调用方透明（适配器接口不变）；首版保留进程内模式作为回退开关。

#### 分阶段步骤

1. **P0（可本地做）**：`.env.example`/README 补充 `ALLOW_PRIVATE_URLS` 说明与预检 DNS 检查；`dashscope` 依赖已补。
2. 研究 worker 子进程化。
3. extras 拆分。

#### 测试与可观测性

并发测试：两个研究请求同时进行，断言主进程 `os.environ` 不变且两者配置互不串扰。指标 `research_worker_busy`、`research_duration_seconds{kind}`。

#### 风险

子进程启动开销（gpt-researcher 导入较慢）：使用常驻 worker 池。

#### 验收标准

主进程中不再出现对 `os.environ` 的写入（静态检查规则）；在假 IP DNS 环境下预检给出明确提示。

### 4.15 ARCH-015 无版本化数据库迁移；时间字段时区语义不一

#### 现象与证据

- `storage/db.py` 515 行，`init_db` 先 `create_all`，再用一系列 `PRAGMA table_info` + `ALTER TABLE ... ADD COLUMN` 与“建新表-拷贝-改名”方式就地升级（`storage/db.py:63-68、235、263-267、285-290、307-311、329-333、355-360、430-477、498-501`）。没有迁移版本号，无法回滚，无法得知某个库处于哪一版。
- 时间字段：sqlmodel 0.0.45 起拒绝不带时区的 datetime、并把 UTC 序列化为 `Z`，导致 27 个测试失败（已在工作区锁定 `sqlmodel==0.0.44`）。Demo 种子的时间为不带时区的值（ARCH-006 探针）。说明代码中带时区与不带时区的时间混用。

#### 影响

升级风险不可控；被锁死在旧版 sqlmodel，无法获得安全修复；多实例/Postgres 迁移困难。

#### 根因

早期为快速迭代用 `create_all`，后续 schema 演化继续叠加在启动代码里。

#### 目标架构（设计决定）

- **Alembic**：基线迁移 = 当前 schema；之后每次变更一个迁移脚本；启动时检查版本，落后则拒绝启动并提示 `mo db upgrade`（本地开发可配置自动升级）。
- **时间规范**：存储层统一 UTC 带时区（`TIMESTAMP WITH TIME ZONE` 语义；SQLite 存 ISO8601 带 `Z`），模型层 `AwareDatetime`；API 统一输出 `Z`。
- 解除 `sqlmodel==0.0.44` 锁定作为验收项。

#### 数据模型 / API 变化

API 时间字段格式统一为带 `Z`（目前部分字段无时区后缀）——这是可见变化，前端解析需确认兼容（`new Date()` 对两者均可解析，但比较逻辑需复核）。

#### 迁移与兼容

1. Alembic 基线：对现有库执行 `alembic stamp` 到基线（前提：库已由当前 `init_db` 升级到最新）。
2. 时间数据迁移脚本：把不带时区的值视为 UTC 补后缀。
3. 原 `init_db` 的就地升级逻辑保留一个版本，用于把旧库带到基线，然后删除。

#### 分阶段步骤

1. **P1-a**：Alembic 基线 + 版本检查。
2. **P1-b**：时间规范化（模型、存储、API）。
3. **P1-c**：升级 sqlmodel/FastAPI 至最新并解除锁定（FastAPI 0.137 的惰性路由变化需同步调整架构边界测试，见 §5）。

#### 测试与可观测性

迁移测试：对每个历史版本的样例库（从 git 历史生成）执行升级，断言 schema 与最新一致、数据不丢。

#### 风险

SQLite 的 `ALTER` 能力有限：Alembic 使用 `batch_alter_table`。

#### 验收标准

`storage/db.py` 中不再有 `ALTER TABLE`；依赖锁中 sqlmodel、FastAPI 为当时最新稳定版且全量测试通过。

### 4.16 ARCH-016 超大服务模块与“文档即规范”的长段落

#### 现象与证据

- 报告相关服务 34 个文件、约 2.26 万行；最大的 `reader_report_pipeline.py` 3029 行、`reader_report_validation.py` 2857 行、`report_service.py` 2043 行、`reader_report_llm.py` 1973 行。
- `MO_Backend.md:336`、`:370` 各是一个超过 2000 字的单段，用自然语言精确描述状态机与恢复语义。

#### 影响

新成员难以建立心智模型；行为的权威来源在长段落与代码之间来回漂移；评审难以发现组合缺陷（如 ARCH-002 的两套重复检查）。

#### 根因

ARCH-001/002 的结构问题在代码与文档两侧的投影。

#### 目标架构（设计决定）

- 代码：按 ARCH-001 的阶段（写作/切句/绑定/判定/发布）与 ARCH-002 的聚合拆分模块，单文件目标 ≤ 800 行。
- 文档：状态机与策略改为**可执行规范**——策略表（ARCH-002）导出 Markdown 表格、状态机导出 Mermaid 图，文档由脚本生成并在 CI 校验一致；`MO_Backend.md` 只保留链接与要点。

#### 分阶段步骤

随 ARCH-001/002 落地逐步进行；不单独立项大重写。

#### 验收标准

报告目录单文件 ≤ 800 行；状态机与策略文档由代码生成，CI 校验无漂移。

### 4.17 ARCH-017 执行与事件总线是单进程内存态（风险）

#### 现象与证据

- 执行以 `asyncio.create_task` 在 API 进程内运行，句柄存于 `ExecutionService._background_tasks`、暂停事件存于 `_pause_events`（`services/execution_service.py:156-159、344`）。
- `EventBus` 是进程内 `asyncio.Queue` 订阅表（`services/event_bus.py:18-22`）。
- 已有 `ExecutionLeaseTable` 与启动对账，说明设计上考虑了重启恢复，但不支持多进程同时服务。

#### 影响

API 进程重启会中断正在执行的任务（依赖启动对账恢复）；不能多副本部署；长任务与 HTTP 服务争用同一事件循环。

#### 目标架构（设计决定）

- **执行器进程分离**：API 只写“执行意图”；独立 `mo-worker` 进程按 lease 领取并运行图（lease 机制已存在，可直接复用）。
- **事件**：事件已持久化在 `node_events`；SSE 端点改为“持久化事件轮询 + 进程内通知”的组合（SQLite 下用短轮询，Postgres 下用 `LISTEN/NOTIFY`）。

#### 分阶段步骤

P3；在 ARCH-002 聚合收敛后再做，避免在旧表上做分布式化。

#### 验收标准

API 进程重启不影响正在执行的任务；两个 API 副本 + 一个 worker 下 SSE 事件完整有序。

### 4.18 ARCH-018 无认证与多用户隔离

#### 现象与证据

`AGENTS.md` §3：“`APP_ENV` 不启用认证；当前为本地/受控单用户工具。” CORS 允许凭据且来源由配置正则控制（`main.py:81-88`）。所有任务、对话对任何能访问端口的人可见。

#### 影响

商用部署的前提条件缺失；付费 API key 由服务端统一持有，任何访问者都能消耗额度。

#### 目标架构（设计决定）

- OIDC 登录（或反向代理认证头）→ `principal_id`；所有任务、对话、快照增加 `owner_id`，仓储层强制过滤。
- 费用归属：`run_calls`（ARCH-002）带 `principal_id`，支持按用户配额。
- 密钥：服务端 key 进入密钥管理（环境注入或 Vault），`decision_token` 签名密钥同源。

#### 迁移与兼容

单用户模式保留（`AUTH_MODE=none`，仅绑定 `127.0.0.1`）；启用认证后历史数据归属到初始管理员。

#### 验收标准

`AUTH_MODE=oidc` 下未登录请求全部 401；跨用户读取任务返回 404；按用户统计费用。

## 5. 已在工作区修复、本文不再展开的问题

以下问题已于 2026-10-09 在工作区修复（**未提交**），对应的结构性根因已并入上文相应条目：

| 问题 | 修复要点 | 关联 |
|---|---|---|
| 工具名带点（如 `task.read`）不符合供应商 `^[a-zA-Z0-9_-]+$`，Agent 请求被拒 | 新增 `adapters/model_gateway/tool_names.py`，发送前编码、回复后映射回原名；历史消息同步编码 | 供应商协议与内部命名解耦 |
| 大纲修复的重复问题检查按整个 operation，导致“批准重试”后立即 `OPERATOR_REVIEW` | `report_budget.assert_issue_repair_allowed` 改为按授权（grant）作用域 | ARCH-002 |
| 步骤 id `step_repo_ingest` 与节点 id `repo_ingest` 不一致 | `execution_service._resolve_step_node_id` 两种都接受 | ARCH-005 |
| 重新规划后恢复，图直接结束 | 更新状态时以 `Command(goto=snapshot.next)` 保留待执行节点 | ARCH-013 |
| 种子仓库被标为自动发现 | `repo_discovery._merge_seeds_and_selection` 识别种子 URL | — |
| worker 测试模块级 `ctypes.WinDLL`；POSIX 孙进程残留 | 平台守卫；POSIX 新会话 + `killpg` | ARCH-012 |
| 测试读取本机 `~/.cache/chroma` | `conftest` 隔离假缓存与假向量化 | ARCH-012 |
| 烟测脚本导入路径、基准 `--output` 被忽略 | 修正 `sys.path`；写汇总 JSON | ARCH-004 |
| 依赖未锁版本，sqlmodel ≥0.0.45、FastAPI ≥0.137 破坏 27 个测试 | `requirements.txt` 全部 `==`，新增 `constraints.txt`，锁 `sqlmodel==0.0.44`、`fastapi==0.136.3`，补 `dashscope==1.27.7` | ARCH-012、ARCH-015 |
| 视觉角色依赖 Kimi key | 新增 `deepseek-vision` profile 并设为默认 | ARCH-010（profile 分层） |
| 两个时序敏感测试偶发失败 | 事件数稳定后再比较；断言与文件顺序无关 | ARCH-012 |

修复后离线全量：后端 2035 个用例，2033 通过、2 个 Windows 专用跳过；前端 contracts 55/55、Vitest 499/499、lint 与 build 通过。数字只代表 2026-10-09 该工作区状态。

## 6. 总体路线图与优先级

优先级原则：**先止损（错误扣费、错误结论、静默失败）→ 再解阻（报告产出率）→ 再降本（复杂度）→ 最后扩展（商用基础设施）**。每一阶段结束都应有离线全绿 + 对应验收记录追加到 `MO_Process.md`。

| 阶段 | 目标 | 包含 | 估算（1 名熟悉代码的工程师） | 退出条件 |
|---|---|---|---|---|
| **P0 止损与诊断**（1–2 周） | 不再静默失败，不再误确认扣费，有 CI | ARCH-003 P0-a、ARCH-005、ARCH-006、ARCH-007 P0、ARCH-008、ARCH-009 P0、ARCH-010 P0、ARCH-012 P0、ARCH-014 P0 | 8–10 人日 | CI 绿；三类静默失败均有诊断码；Demo 一致 |
| **P1 报告解阻与契约**（3–5 周） | 报告可分级发布；恢复 API 自描述；迁移可控 | ARCH-001、ARCH-003 P1、ARCH-004、ARCH-011、ARCH-013、ARCH-014 worker 化、ARCH-015 | 20–25 人日 | 授权真实三仓快照产出率 ≥ 90%；OpenAPI 完整；Alembic 上线 |
| **P2 复杂度收敛**（4–6 周） | 执行控制领域模型统一 | ARCH-002、ARCH-016 | 20–30 人日 | 控制表 ≤ 7；不变量组合测试全绿；对账差异 0 |
| **P3 商用基础设施**（按需） | 多用户、多副本、可部署 | ARCH-017、ARCH-018、ARCH-012 容器与 Windows 矩阵 | 15–25 人日 | 认证、配额、worker 分离、容器化发布 |

```mermaid
gantt
  title MO 架构重构路线（相对周）
  dateFormat  YYYY-MM-DD
  axisFormat  第%W周
  section P0 止损与诊断
  CI 与运行时清理(ARCH-012/008)      :p0a, 2026-10-12, 5d
  失败原因暴露(ARCH-005)             :p0b, 2026-10-12, 3d
  PaperQA/仓库探测/embedding 止损     :p0c, after p0b, 4d
  前端扣费确认与错误声明(ARCH-003a)   :p0d, after p0b, 2d
  Demo 一致性(ARCH-006)              :p0e, after p0d, 2d
  section P1 报告解阻与契约
  容错解析(ARCH-001 b)               :p1a, after p0e, 3d
  服务器切句与证据账本(ARCH-001 c/c′)  :p1b, after p1a, 10d
  分级发布与账本裁决(ARCH-001 d)      :p1h, after p1b, 6d
  动作描述符与 decisions API          :p1c, after p0e, 8d
  Alembic 与时间规范(ARCH-015)        :p1d, after p0a, 6d
  图控制门面与恢复契约(ARCH-013)      :p1e, after p1d, 5d
  研究 worker 化(ARCH-014)            :p1f, after p1e, 5d
  授权烟测 CLI(ARCH-004)              :p1g, after p1c, 4d
  section P2 复杂度收敛
  策略表抽取与不变量测试              :p2a, after p1b, 7d
  新聚合双写与对账                    :p2b, after p2a, 12d
  读切换与旧表下线                    :p2c, after p2b, 8d
  section P3 商用基础设施
  worker 进程分离(ARCH-017)           :p3a, after p2c, 10d
  认证与配额(ARCH-018)                :p3b, after p2c, 12d
```

依赖关系要点：

- ARCH-015（Alembic）是 ARCH-002 双写迁移的前置。
- ARCH-003 的动作描述符应先于 ARCH-004 烟测 CLI，否则 CLI 要再复制一次隐式规则。
- ARCH-001 的容错解析（P1-b）不依赖其他项，可最早开始；影子判定（P1-a）已取消。
- ARCH-017/018 应在 ARCH-002 之后，避免在将被替换的表上做分布式与多租户改造。

## 7. 适合在本地自行实施的切片

逐步实施说明（每个任务含文件与行号、代码草图、测试命令、验收清单、回滚说明与 Grok Build 提示词）见 [refactor-tasks/README.md](refactor-tasks/README.md)。

挑选标准：改动集中在 1–3 个文件、不需要真实付费调用即可验证、不改变对外 API 形状或只做向后兼容的新增、可单独回滚。

| 切片 | 涉及文件 | 工作量 | 验证方式 | 备注 |
|---|---|---|---|---|
| 前端不再自动确认重复扣费 | `apps/web/src/api/reportV3.ts`、恢复对话框组件 | 0.5–1 天 | Vitest：未勾选时请求体不含 `true` | 最高性价比；直接对应 R-004 |
| PaperQA 全部失败时抛错 + 默认关闭元数据查询 | `adapters/paper_research/paperqa_adapter.py` | 0.5 天 | 单元测试模拟 429 | 消除静默空答案 |
| embedding 默认改为免费额度内的 `tongyi-embedding-vision-flash`、端点读 `QWEN_BASE_URL` | `model_profiles.json`、`dashscope_embedding.py`、`scripts/verify_paperqa_e2e.py` | 0.5 天 | 现有 embedding 单测 + 一次免费额度内的真实小请求 | |
| 失败原因写入任务资源 | `execution_service._fail_task`、`execution_start_intent.public_execution_context`、`models/task.py` | 1–2 天 | 集成测试断言 `blocking` | 新增可选字段，兼容 |
| “not found” 二次复核（`git ls-remote`） | `adapters/repo_ingest/gitingest_adapter.py` | 1 天 | 子进程 fake + respx | |
| Demo 一致性测试与种子修正 | `services/demo_service.py`、fixture | 1 天 | 新增不变量测试 | |
| runtime 清理（`git rm --cached` + `.gitignore`） | `.gitignore` | 0.5 天 | `git status` 干净 | 先审计内容；不改写历史 |
| CI（Linux 单平台） | `.github/workflows/ci.yml` | 0.5–1 天 | PR 上运行 | 以 `constraints.txt` 安装 |
| 配置消费检查测试 | 新测试文件 | 0.5 天 | 测试本身 | 先豁免现有未接线项 |
| 执行图恢复契约测试 | 新测试文件 | 1 天 | 测试本身 | 能提前发现 ARCH-013 类回归 |
| 证据账本落库（复用 grounding 立场，不调用模型） | `services/evidence_ledger.py` + 快照写入挂钩（需 P1-06/P1-10/P1-16） | 2–3 天 | 离线单测 + 假流水线 | 代码草图已在临时工作树验证 |

不建议本地单独实施的：ARCH-002 聚合迁移、ARCH-015 Alembic 基线、ARCH-017/018。它们涉及数据迁移或部署形态，需要评审、对账脚本与回滚预案。

## 8. 不在本文结论里的事

- 本文没有修改产品代码、配置默认值或业务数据；没有清理被跟踪的 runtime 文件（仅列出范围）。
- 引用的真实调用结果（DeepSeek、DashScope、Tavily）只代表 2026-10-09 当时的账号额度与网络环境，不能推断当前可用性（与 [环境配置与网关核查](../MO_环境配置与网关核查.md) 的约定一致）。
- 工作量为粗略估算，未经团队排期确认。
- 所有设计均不降低 PRD R-001～R-004；ARCH-001 对非关键句的降级处理需要产品负责人确认其与 R-003 的边界后才能实施（证据账本相关的 D1–D9 见 [2026-10-10 决定清单](2026-10-10-evidence-ledger-research-and-decisions.md)，文档中的默认值均待确认）。
- 是否改写 git 历史以彻底移除入库数据库（ARCH-008）属于仓库所有者的决定，本文不作建议默认。

## 9. 关联文档与约束

- [MO_PRD](../context/MO_PRD.md)：R-001～R-004、F-006/F-007（论文/网络调研）、F-011/F-018～F-020（报告）、F-014（Demo）。
- [MO_Tech](../context/MO_Tech.md)、[MO_Backend](../context/MO_Backend.md)：当前架构与 API；本文落地后需同步更新。
- [2026-09-23 报告失败根因复核](2026-09-23-report-failure-architecture-research.md)：支持目录与研究契约设计，ARCH-001 在其之上改造句子层。
- [2026-10-01 图像框架烟测失败](2026-10-01-live-image-framework-smoke-failure.md)、[2026-10-06 报告质量与审批体验讨论](2026-10-06-report-quality-and-approval-ux-discussion.md)：ARCH-001、ARCH-003 的产品侧依据。
- [测试审计](2026-09-21-test-suite-audit.md)：ARCH-012 CI 分片与性能审计的输入。
