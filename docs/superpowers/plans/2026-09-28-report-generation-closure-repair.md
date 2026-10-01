# 2026-09-28 报告生成闭环修复 Implementation Plan

> **For agentic workers:** 使用 `executing-plans` 按 S0–S11 实施，每片均保留 RED→GREEN→反向验证→全量门禁记录。本文交付调查与计划，不代表已执行修复；使用子代理须有适用授权。

**Goal:** 修复真实 v2 三仓报告的空支持写作、失败诊断丢失、恢复重复付费和状态失真，完成中文八章报告、一次受控恢复及授权后的确认导出。

**Architecture:** 保留 artifact-first、SupportCatalog、SQLite operation/stage/interrupt/ledger 和现有 reader pipeline。补全生产者到投影器的契约，统一付费许可、失败对象和恢复身份；模型只写已有支持允许的内容。沿用现有模块，不再新增与之平行的数值/事实/执行状态来源。

**Tech Stack:** Python、FastAPI、Pydantic、SQLModel/SQLite、LangGraph、现有 recipe gateway、React/TypeScript；不以安装新依赖或升级框架作为修复前提。

## Global Constraints

- I have checked MO context.
- Relevant PRD constraints: R-001–R-004；F-003/F-006/F-007/F-008/F-009/F-010/F-011/F-012/F-018/F-019/F-020，P-003/P-007。S10 的任务创建、候选确认还涉及 F-001/F-002/F-015。
- Relevant technical constraints: recipe→role→profile；SQLite/checkpoint 为执行真相；artifact/snapshot 追加版本；GET 无副作用；公开错误脱敏；现有 M0–M16 不重建。
- This change implements PRD IDs: 上述 ID 的现有契约修复，不新增产品范围。
- I will not bypass PlanMode or approval gates.
- 保持 legacy/shadow/v2 三态与现有默认 legacy；已绑定 v2 operation 不改模式。shadow 只观察，不增加收费写作。
- 不删除关键段落、不将来源归属直接升级为实验结论、不把无运行日志写成复现成功；允许诚实且完整的 insufficient 报告。
- 每个独立切片先证明目标测试会失败，再修复、反向注入同类错误证明断言有效；记录实际 collected/passed/failed/skipped/xfail/xpass。目标场景不得依靠 skip/xfail 验收。
- 保护两个工作区现有改动与 tracked runtime；只按文件/修改块提交，不用 `git add .`、`git add -A` 或 `commit -a`；已有 staged 用户改动不夹带。本轮不提交或修改产品代码。

## 1. 实施基线、文档与范围

### 1.1 必须使用的代码

调查基线：`D:/MyProject/MO-worktrees/smoke-framework-remediation`，`feat/smoke-framework-remediation`，`e432b6d46f91`。主工作区 `D:/MyProject/MO` 的代码尚未合并该分支，**不可把本计划直接套到主目录旧代码后声称修复了 Grok 版本**。

本文及[复核报告](../../maintenance/2026-09-28-report-generation-followup-investigation.md)暂存主工作区。实施时先读取这两个绝对路径，核对分支 HEAD，再将文档同步到实际开发树；不能仅为同步文档而覆盖整个 docs/context。旧 R2 计划在工作树中缺失，而 plan-ownership 仍链接它，S0 一并修复这个交接入口。

背景：

1. [Grok 09-27 调研报告](D:/MyProject/MO-worktrees/smoke-framework-remediation/docs/maintenance/2026-09-27-method-comparison-report-failure.md)。
2. [09-28 复核及证据边界](../../maintenance/2026-09-28-report-generation-followup-investigation.md)。
3. [09-26 R2 总计划](2026-09-26-smoke-framework-remediation.md)与[审查修正](../../maintenance/2026-09-26-smoke-plan-review-resolution.md)。
4. 工作树 `docs/maintenance/smoke-remediation/issues.json`、`plan-ownership.md` 及 09-27 离线验收；历史测试数仅为背景。

### 1.2 承接关系

| 已有内容 | 本轮处理 |
|---|---|
| T1/T2 支持/数值 | 保留共享数值提取与 V2 独占 packet；补实际 builder claims、比较轴和逐章 requirements（S1–S3） |
| T3 句子修订 | 保留已建 DTO；修正 bindings 写回和多句粒度，并接入生产（S8） |
| T4 当前候选门禁 | 保留；补中文语义及完整生产链测试，不恢复历史稿阻断（S8/S11） |
| T5/T6 失败/预算/恢复 | 现有 helper、transport ledger、context 生命周期复用；补全未接入的生产路径（S4–S7） |
| T7B/T8B 摄取/资料 | 保留缺仓阻断、零来源标记、索引健康；404 配置与部分失败独立修复（S9） |
| T9A/T10 烟测/验收 | 保留 SmokeSession；接回实际 HTTP driver，再做 fresh/recovery 验收（S10/S11） |
| 摄取容量/混合检索专项 | 不进入本轮；真实健康失败时仅修明确必要部分 |

### 1.3 优先顺序与依赖

```text
S0 → S1 → S2 → S3 ─────────────────┐
S0 → S4 → S5 → S6 → S7 ────────────┼→ S10 → S11
S2 + S3 + S4 + S5 → S8 ────────────┤
S0 → S9（论文/embedding 独立）───────┘
```

S1 是最早可独立交付的止损：阻止空目录调用。S4–S7 完成前，不以反复批准真实任务验证修复。S9 若尚未闭合，可以用已有来源生成明确的 limited 报告，但不得把依赖该资料的研究目标标成验收通过。

问题到切片的追踪：

| 问题 | 负责切片 | 必须到达的生产边界 |
|---|---|---|
| RPT-001 / RPT-004 | S1、S3 | 全部生成/再生成入口在模型发送前 |
| RPT-002 / RPT-003 | S2、S3 | builder → owner claims → packet → prompt |
| RPT-005 / RPT-007 | S4、S5 | provider → failure → boundary → 审批 → 显式执行 |
| RPT-006 | S6 | report_writer seed → context → operation → stage 复用 |
| RPT-008 / RPT-009 | S7 | 两表/快照/interrupt → SSE/progress |
| RPT-010 / SMOKE-RUN-LOG-GAP | S3 | 真实证据类型 → 具体缺口 → 八章结论上限 |
| RPT-011 | S9 | 真实 adapter 配置及部分结果契约 |
| RPT-012 | S4–S6 | 将身份/分类 helper 的已验证规则用于实际入口 |
| RPT-013 / RPT-014 | S5 | 所有实际 HTTP 发送前原子预算检查 |
| RPT-015 / SMOKE-CROSS-LANG | S8 | pipeline 修订 → 新绑定 → real validator |
| RPT-016 | S10 | CLI → API → workflow → durable smoke session |
| RPT-017 | S0、S11 | 完整生产组合测试及独立 live 验收 |

## 2. 冻结设计与文件职责

### 2.1 内容与章节契约

选择“生产者生成 owner claims，catalog 只投影”，不额外建立 methods→临时 assertion 旁路。

- `models/research_artifact.py`：给 `MethodAssessment` 增加兼容可选 `repo_url`；给 `ComparisonEvidence` 增加兼容可选 `claim_id`。新版本 builder 必填并校验。旧 artifact 可读，进入新生成时追加重建版本，不回写历史行。
- `services/artifact_builders.py`：逐比较单元生成稳定 claim ID，载荷引用 claim ID；文本必须保留仓库、criterion 与 static assessment 语义。无具体 score evidence 时不以 RepoCard 的所有 evidence 冒充该分数依据。缺证单元转 pending/gap，不生成肯定性能结论。
- `services/report_support_catalog.py`：解析 owner claim 引用，保留 artifact version/pointer/value hash；对比较项添加结构化对象/轴关联。补研究问题、计划变量、条件决策与真实缺口的投影；拒绝悬空 pointer/claim 引用。
- `models/report_support.py`：在 `SupportEntry` 添加默认空的 `object_refs: tuple[str, ...]`、`criterion_id: str | None`；在 `ChapterSupportPlan` 添加 `write_disposition: Literal['write','bounded_gap','block']` 与 `blocking_codes`。兼容默认不可使旧包自动获准，生成入口必须重新编译。
- `services/report_chapter_support.py`：集中维护八章 requirements 和 template emphasis。每个 requirement 声明用途、覆盖对象/轴及缺证动作；禁止通过全文出现仓库名来替代结构覆盖。

| 章 | 新增或校正的可写条件 | 缺证表现 |
|---|---|---|
| conclusion | 回答研究问题的 claim/conditional decision + scope | 有明确 gap 才能讲“目前不能确定”；不能仅用时间预算充当结论 |
| problem_framing | ResearchBrief.research_question + 批准范围 + criteria | 缺问题/范围进 replan；执行时间仅 scope |
| research_landscape | 实体、方法族、关系的明确来源 | 无法确认关系需保留 pending；有来源不等于有关系 |
| method_comparison | 每个批准仓库在统一 criterion 上有 claim 或显式 gap | 个别轴缺失可 bounded；整章空包 block |
| method_selection 强调项 | 条件选型 proposal + 支撑比较项 + 触发条件 | proposal 使用 planned_action，不强求无依据 assertion、不产生无条件最佳推荐 |
| gaps_and_contradictions | 无 run_log、缺比较轴、未解决问题、冲突两侧证据 | 不把“没有记录冲突”写成“已证明无冲突” |
| experiment_plan | 基线、变量、数据、指标、资源与证伪条件的 plan 支持 | 不写成已执行结果；未知项列缺口 |
| decision_path | recommendation/alternative/trigger 引用能相互解析 | 无选择依据时给收集证据的路径 |
| limitations_and_references | 本次证据边界 + 可读冻结来源 | 不把 URL 数量当作实验充分性 |

`bounded_gap` 的前提是冻结 catalog 中有可引用的缺口及边界。可采用确定性短章表达缺口，也必须通过同一绑定/最终门禁。`block` 在大纲前阻断；每次付费章节/重写前再次验证输入，以防后续路径绕过。

### 2.2 统一失败对象

扩展已有 `services/report_generation_failure.GenerationFailure`，不另造平行异常体系：

```python
# 添加到已有 FrozenDTO 的字段；代码枚举在同文件扩展。
issue_codes: tuple[str, ...] = ()
schema_locations: tuple[tuple[str | int, ...], ...] = ()
issue_fingerprint: str = ""
logical_call_id: str | None = None
transport_attempt_ids: tuple[str, ...] = ()
local_repair_used: bool = False
```

复用已有 code/category/stage/section/attempt/request_state/retry_action。schema location 仅允许 schema 已知字段和下标，不保存用户值、raw JSON、供应商原文或 secret。新增安全子码覆盖 EMPTY_SUPPORT_PACKET、REQUIREMENT_UNSATISFIED、DUPLICATE_JSON_KEY、SCHEMA_INVALID、BINDING_INVALID、BUDGET_EXHAUSTED；公开主码仍分 contract/evidence/format/ambiguous/invariant，前端使用安全文案映射。

`ReaderReportStageError.failure`、`SectionWriteBatchResult.failures`、`ReaderReportPipelineError.failure` 逐层保留同一对象；老异常没有该字段时从 durable transport 事实重建，仍不能判断则 UNKNOWN_LEGACY。`failure_code` 兼容字段由对象投影，不通过 str(exc) 推断。

| 情况 | 请求状态 | 行为 |
|---|---|---|
| 空支持、范围/配置在发送前被拒 | not_sent | 修输入/配置或 replan；不付费重试 |
| 收到响应但 JSON/schema/绑定错误 | response_recorded | 在同一授权额度内最多一次本地修复；再次失败等待处理 |
| 发出后超时、取消或记录缺失 | unknown | 保留已占额度；新批准与可能重复扣费确认后才允许再发 |
| 收到响应但落库/内部不变量失败 | response_recorded + invariant | 保留响应事实，operator_review，不伪装格式错误 |
| HTTP 返回错误 | 按真实发送/响应记录 | 不能仅因 retryable=True 就记作 not_sent |

同一逻辑调用存在任何未决 transport 时，整体仍须保守处理该未决调用；不得用较早 response_recorded 覆盖后一次 unknown。

### 2.3 缓存身份与付费许可分别持久化

1. **研究指纹**：`ReportContext.source_fingerprint` 按消费者白名单序列化 goal、批准 plan/version、对象、证据内容/归属/强度、RepoCard 研究内容、comparison/repro 研究内容。排除 execution_summary 的事件数量/状态播报/写入时间。其他 seed 如实际参与写作则纳入内容，不能只哈希时间或 ID。
2. **阶段指纹**：现有 stage_cache_key 纳入实际发送的输入、mode/schema/builder/policy/validator/prompt/recipe/profile 的非秘密语义配置。`stage_identity` 统一成为该算法的调用入口，不保留测试专用副本。只写 profile_id 不足以识别同 ID 配置改变。
3. **付费许可**：新增持久 `ReportBudgetGrantTable`，不是新的任务状态机。字段：id、task_id、plan_version、research_fingerprint、interrupt_id、source_request_id、mode、max_logical_calls、max_transport_attempts、max_wall_seconds、activated_at、deadline_at、acknowledge_unknown、status。source_request_id 唯一；初次许可来自已批准计划和显式 execute，恢复许可来自 approved_budget，三种再生成入口来自批准的 regeneration plan。没有许可不得发送。
4. **关联**：现有 reservation/transport 表追加 grant_id、attempt 身份及 stage 关联；start_intent 使用已有 approved_budget_id 绑定 grant。额度通过 `BEGIN IMMEDIATE`/原子 CAS 占用；缓存复用不占新额度，unknown 保留额度，证实 not_sent 可返还且幂等。
5. **期限**：首次实际 execute 激活 wall deadline，重启沿用原绝对截止；单次请求 timeout≤剩余时间。时间耗尽若已有发送未决，保持 unknown，不能把它记作未发送或取消费用。
6. **恢复**：批准只持久化 grant 与 resume intent；`/execute` 才运行。清单包含 task/plan/research/operation/stage/section/draft/issue/strategy/request_state。输入变化后旧批准失效；相同失败、相同输入与策略不能无限批准同一修复。

7. **同输入再次尝试**：稳定的内容缓存身份与 attempt_number 分开。修改现有 stage 唯一约束，使相同稳定输入可以按已批准的 attempt_number 追加一次尝试；原失败行保留，成功复用查询按内容身份读取已完成版本。并发争抢同一批准尝试仍只有一个赢家。SQLite 重建唯一索引/表须在迁移副本验证，不能为续跑直接删除 needs_review/unknown 行。

本地 retry 将 empty/output_limit/schema/anchor 统一为**一份共享额度**：初始调用 + 至多一次修复；HTTP 层每次发送均消费 transport grant。一次获准恢复仍最多一轮局部修复，且必须受总额度约束。这个上限在代码与持久账本共同生效。

### 2.4 操作状态与局部修订

`research_generation_operations` 保留领域编排身份，`report_generation_operations` 保留 reader mode/读侧兼容身份。单一服务完成器在同一数据库事务更新两者的 completed/needs_review/failed、完成时间与快照引用；不新增第三张可变 operation 真相表。启动 reconciliation 修复历史悬挂投影须有明确证据，并留审计；GET 不修复。

局部修订沿用 `SectionRevision`，每个 unit 对应 typed sentence location（field、paragraph anchor、sentence index），覆盖 lead、正文、示例、局限和问题。更新 text/support_ids 后重建相应 anchors、annotations、bindings、sentence/section hash，未授权位置完全保留；失败全量丢弃新候选。旧 V1 路径继续按旧契约，新 V2 路径由同一 resolver 校验。

## 3. 分步实施任务

各任务的“目标测试”均为**待实现断言**，不是本轮通过数。S0 创建的 fixture 必须直接进入生产 builder/LLM/pipeline，禁止在 fixture 中先手工补出将要验证的 support。

本节路径约定：后端 `models/`、`services/`、`storage/`、`adapters/`、`workflows/` 均相对开发树 `apps/api/mo_api/`；省略 services 前缀的服务文件仍在该目录；`unit/`、`integration/` 均相对 `apps/api/mo_api/tests/`。`apps/web/`、`scripts/`、`docs/` 从开发树根定位。修改前先核对实际符号，禁止因主工作区缺少文件而重建已有模块。

### S0 — 冻结失败样本与生产入口测试基座（P0，0.5–1 日）

**文件**：修改 `docs/maintenance/smoke-remediation/{issues.json,plan-ownership.md}`、`apps/api/mo_api/tests/fixtures/reader_report_live_regressions/manifest.json`；新增同目录 `method_comparison_empty_packet.json`、`mixed_retry_sequence.json`，新增 `apps/api/mo_api/tests/helpers/report_production_case.py`、`apps/api/mo_api/tests/integration/test_report_packet_production_chain.py`。复用 `tests/helpers/report_support_cases.py` 中与生产无关的数据构造器。

**接口**：fixture `production_case` 提供 `context`、`artifacts`、`engine`、`task_id`、`gateway`，其中 artifacts 必须由 `ArtifactBuilderRegistry.deterministic().build_all(ArtifactBuildRequest(context=...))` 后经临时 repository 追加生成，不能手造 catalog。gateway 仅替代 provider 返回，记录 recipe、输入摘要和实际发送次数。

- [ ] 保存 task/operation/plan/mode/commit 对照；从只读任务生成脱敏最小输入，保留三种来源、3 methods/0 claims、有证据无 run_log、待解决问题、空目录等因果特征。
- [ ] 原样场景与“期望修复”场景分开标记；manifest 写 source_ref/sha256/issue IDs/测试 node IDs。修正真实回放中的 CVNets URL。
- [ ] 给 RPT-001–017 建账；将旧“函数测试 verified”细分为 unit_verified / integration_pending，保留既往验证证据，不抹去历史。
- [ ] 编写下列期望用例并保存 RED；初始投影必须复现方法比较/缺口零目录，否则 fixture 不忠实。

```python
def test_production_builder_supplies_method_comparison(production_case):
    from mo_api.services.report_research_contract import freeze_research_contract
    from mo_api.services.report_support_catalog import build_support_catalog
    from mo_api.services.report_chapter_support import compile_chapter_support
    c = production_case
    contract = freeze_research_contract(c.context)
    catalog = build_support_catalog(contract, c.artifacts, c.context.evidence_items)
    preflight = compile_chapter_support(contract, catalog)
    chapter = next(ch for ch in preflight.chapters if ch.section_key == 'method_comparison')
    assert chapter.support_ids
```

**退出**：目标 RED 为业务缺陷，不是导入错误；最小 fixture 能由真实 builder 重现原断点。同步本计划/旧 R2 文档链接后仅提交 S0 白名单。

### S1 — 在所有收费入口前阻止不可写章节（P0，0.5–1 日）

**文件**：修改 `models/report_support.py`、`services/report_chapter_support.py`、`reader_report_pipeline.py`、`reader_report_llm.py`、`report_v3_regeneration.py`、`report_regeneration_plan.py`；测试 `unit/test_report_support_preflight.py`、`unit/test_report_regeneration_entries.py`、S0 集成文件。

**接口**：在 report_chapter_support 新增 `assert_section_writable(packet: SectionEvidencePacketV2) -> None`，错误为已有 SupportUseError 携带安全子码；检查空 entries、空 anchor projection、blocking_codes、所有必要 requirement 的覆盖/明确 gap。

- [ ] RED：完整生成、恢复、section/artifact/full 再生成分别构造空包，断言 outline 与 section 调用都为 0。
- [ ] 预检编译八章后先生成全部真实 V2 packet，再判可写性；不能只判总目录非空或包对象存在。
- [ ] 在每个实际调用之前再次执行同一检查；使用下面同一判定，不能各入口复制宽松版本。

```python
def assert_section_writable(packet):
    from .report_support_policy import SupportUseError, project_anchor_catalog
    if not packet.selected_support_entries or not project_anchor_catalog(packet):
        raise SupportUseError('EMPTY_SUPPORT_PACKET', 'section support is empty')
    if packet.chapter_plan.write_disposition == 'block':
        raise SupportUseError('REQUIREMENT_UNSATISFIED', 'required coverage is missing')
```

- [ ] 将失败记录为 not_sent/contract 或 evidence，显示补资料/replan；禁止向模型请求凭空补 claim。
- [ ] GREEN + 反向：删掉任一入口检查，指定生产路径测试必须失败；运行三态门禁。

**退出**：真实脱敏坏输入被零调用阻断；已有合法 bounded 样例仍可通过。此时尚未解决内容缺失，不宣称链路完成。

### S2 — 修通比较产物、owner claims 与选型支持（P0，2–3 日）

**文件**：修改 `models/research_artifact.py`、`models/report_support.py`、`services/artifact_builders.py`、`artifact_validation.py`、`report_support_catalog.py`、`report_support_compatibility.py`、`report_support_dependencies.py`；测试 `unit/test_artifact_builders.py`、`unit/test_report_support_catalog.py` 与 S0 集成文件；同步 `apps/web/src/types/researchArtifact.ts`、`apps/web/src/types/researchArtifact.test.ts`、`apps/web/src/api/artifacts.test.ts`。

**接口**：每个 `ComparisonEvidence.claim_id` 指向该 METHOD_ASSESSMENT 版本内的唯一 ReportClaim；`MethodAssessment.repo_url` 使用已批准的规范 URL。SupportEntry 由此投影 object_refs/criterion_id；fact/inference/recommendation/pending 按来源保持。

- [ ] RED：真实 builder 三仓比较 claims 为 0；同名仓库、重复维度、无 score evidence、错仓 evidence、静态分数被说成准确率均有具体反例。
- [ ] 用 `(task_id, canonical_repo_url, criterion_id)` 的稳定命名生成 claim ID；内容 hash 单独跟随版本。模型增强不能改 ID/来源；EvidenceMap 只建立 owner claim 引用，不复制同 ID claim。
- [ ] 删除 `_comparison_evidence` 对“全部 RepoCard evidence”的无条件 fallback。能证实具体关系才绑定；否则输出显式缺口，不能补一条泛化 evidence 来满足非空约束。
- [ ] 为条件选型投影 DecisionMemo proposal，required_use=planned_action，引用比较依据与条件；不能仅给所有 claims 加 selection tag。
- [ ] 严格断言对象×共同维度覆盖，差异比较保留证据粒度。生成 claim 的核心格式固定如下，claim 只描述输入 assessment，不推导未运行的胜负：

```python
claim = ReportClaim(
    id=claim_id,
    claim=f'{repo_name} / {criterion}: {assessment}',
    label=ClaimLabel.INFERENCE,
    confidence=0.5,
    evidence_ids=validated_evidence_ids,
    requires_user_review=True,
)
```

`claim_id/repo_name/criterion/assessment/validated_evidence_ids` 来自上面已校验的单个比较单元；有 run_log 的实测 claim 必须另经其指标/条件契约，不复用此静态规则。

- [ ] GREEN + 反向：清空 claims、错配 evidence 或移除 selection 映射均使测试失败；旧快照只读不改变。跑三态门禁与前端类型/契约门禁。

**退出**：方法比较有真实可解析支持，三仓及共同轴可核对，selection 有合法 producer；没有任何无依据 assertion。

### S3 — 补全八章可写性与真实缺口（P0，1.5–2.5 日）

**文件**：修改 `services/artifact_builders.py`、`report_research_contract.py`、`report_support_catalog.py`、`report_chapter_support.py`、`reader_report_prompts.py`、`report_support_policy.py`；必要时修改 `models/research_artifact.py` 的 CoverageGap 增加兼容的 code/object_refs/criterion_id；测试 `unit/test_report_support_v2.py`、`unit/test_report_support_preflight.py`、S0 集成文件。

- [ ] RED：有 134 条来源仍没有 run_log gap；问题章只用 runtime 可放行；所有仓名出现在无关来源中仍误判覆盖；模板 emphasis 没有 producer。
- [ ] 在 builder 检查每个批准对象/必要轴、run_log 与 unresolved_question，生成带范围的 gap；没有 run_log 时标 `RUN_LOG_MISSING`，不等于资料全部缺失。
- [ ] 将 §2.1 八章规则放入同一 registry；数据生成与消费使用相同 requirement ID 常量。contract.goal/Brief question 与时间/权限约束分别投影。
- [ ] 为写不足但可诚实限定的章产生 `bounded_gap`：包含具体缺口、影响、下一步；保留八章，不插入伪 claim。不满足这些条件的章继续 block。
- [ ] 核对 proposal/gap/scope 的 anchor 行能被生产 NarrativeSectionGeneration 和最终 validator 同时接受。若选确定性缺口短章，走同一最终门禁；不让模板空句被当事实。

```python
def test_run_log_gap_is_specific(production_case):
    from mo_api.models.research_artifact import ArtifactType
    gaps = production_case.artifacts[ArtifactType.EVIDENCE_MAP].payload.coverage_gaps
    assert any(gap.code == 'RUN_LOG_MISSING' for gap in gaps)
    assert production_case.context.repo_cards
    assert production_case.context.evidence_items
```

- [ ] GREEN + 反向：注入“没有记录冲突即无冲突”“proposal 变完成结果”“缺一个批准仓仍充分”必须失败；关闭 SMOKE-RUN-LOG-GAP 前证明具体运行日志语义。

**退出**：4 模板×8 章均有正反例与 producer→consumer 映射；不能靠添加无关来源通过预检。

### S4 — 保留安全失败诊断并统一恢复决策（P0，1.5–2.5 日）

**文件**：修改 `services/report_generation_failure.py`、`reader_report_llm.py`、`reader_report_pipeline.py`、`report_recovery_service.py`、`workflows/nodes/report_writer.py`、`models/report_generation_stage.py`、`models/report_progress.py`、`storage/tables.py`、`storage/db.py`、`storage/report_v3_repository.py`；测试 `unit/test_reader_report_llm.py`、`unit/test_report_stage_identity.py`、`unit/test_report_generation_stage_repository.py`、`integration/test_report_recovery_lifecycle.py`。

- [ ] RED：真实 `_complete_structured → batch → DefaultReaderReportStages → _stage → report_writer` 注入重复键/schema/空正文/超时，断言目前被压成 INTERNAL_ERROR 的链路。
- [ ] 传递 §2.2 GenerationFailure；stage 表与 ExecutionBoundaryTable 均新增兼容 nullable `failure_data` JSON，boundary 保存同一 failure 的审批快照并记录 stage_id，不成为另一套分类器。保存安全字段及 provider 响应 metadata（是否收到、finish_reason、token usage 如有），不保存原始正文用于诊断。
- [ ] `_classify_paid_failure` 使用异常对象及该 logical_call 的完整 ledger，不再把无 request_state 直接覆盖为 unknown；异常前即已完整记录响应时保持该事实。
- [ ] recovery 依据 request_state/retry_action 决策；approve_retry 与 choose_bounded_report 两条付费分支都校验未知结果确认，后端不可依赖前端按钮隐藏。
- [ ] 清单指纹包含完整 stage/section/input/issue/strategy 身份；新失败替换中断时旧审批不可复用。

```python
assert boundary.failure_data['request_state'] == 'response_recorded'
assert boundary.failure_data['code'] == 'MODEL_OUTPUT_CONTRACT_INVALID'
assert boundary.failure_data['section_key'] == 'method_comparison'
assert 'DUPLICATE_JSON_KEY' in boundary.failure_data['issue_codes']
assert reservation.state == 'response_recorded'
```

以上对象均由隔离数据库读取，禁止在测试里手写 failure_data 再断言同一字面量。

- [ ] GREEN + 反向：已知响应不能变 unknown；实际 timeout 不能变 not_sent；secret/provider 文本/绝对路径不出现在 API/事件/阶段摘要。跑三态门禁。

**退出**：阶段、预约、传输、恢复、progress 的同一次失败可关联且不矛盾；现场已丢失的正文不补造。

### S5 — 接通持久预算与统一修复次数（P0，2–3 日）

**文件**：修改 `models/report_recovery.py`、`services/report_budget.py`、`report_recovery_service.py`、`execution_start_intent.py`、`execution_service.py`、`reader_report_pipeline.py`、`reader_report_llm.py`、`report_regeneration_plan.py`、`report_v3_regeneration.py`、`adapters/model_gateway/gateway.py`、`storage/tables.py`、`storage/db.py`；测试 `unit/test_report_stage_identity.py`、`unit/test_model_gateway.py`、`unit/test_reader_report_llm.py`、新增 `integration/test_report_budget_enforcement.py`。

**接口**：在 report_budget 新增 `reserve_transport(grant_id, logical_call_id, transport_id, now) -> reservation_id`，以 engine 为现有服务依赖；`reserve_logical_call`、`record_transport_outcome` 共用 grant。定义 `ReportBudgetExceeded` 安全错误，发送前被拒记 not_sent，不映射成未知扣费。

- [ ] RED：零预算、第二次 HTTP 超上限、重启 deadline、两线程争最后一个名额、observer+guard 同时安装、连续 empty→length→schema 分别验收。
- [ ] 按 §2.3 schema 持久 grant；批准内容不能只剩 payload_hash。start_intent 与 grant 在批准/执行事务按职责绑定；已批准但未 execute 不启动计时或模型。
- [ ] gateway 每次真正发出前执行全部既有 guard 与 grant 占位，任一拒绝即不发送；observer 负责记录，不能通过 early return 跳过 guard。既有 Agent/非报告调用不被强加报告 grant。
- [ ] Writer 全分支共享 local_repair_used，anchor repair/rewrite 同样计入；将 repair fingerprint/strategy 写到 ledger，不能只给 outline 打标。
- [ ] 模型失败、取消、落库失败保留额度；已证实 not_sent 返还逻辑必须幂等。预算耗尽不是 MODEL_OUTCOME_UNKNOWN，未知 outcome 也不释放名额。

```python
# 生产 writer 使用 fake provider，预算由真实临时 SQLite grant 读取。
assert provider.calls <= approved.max_transport_attempts
assert logical_calls <= approved.max_logical_calls
assert sends_after_deadline == 0
assert local_repairs_for_one_issue <= 1
```

- [ ] GREEN + 反向：绕开 grant/guard 或重置 retry flag 的故障注入必须使测试失败；按三态运行。

**退出**：批准数字能由 durable ledger 审计重算；脚本、服务恢复和再生成入口均不能超额或以新 operation 清零。

### S6 — 稳定研究身份与安全复用（P0，1.5–2.5 日）

**文件**：修改 `services/report_context.py`、`report_stage_identity.py`、`report_generation_failure.py`、`report_v3_orchestration.py`、`reader_report_pipeline.py`、`report_seed_service.py`、`report_support_dependencies.py`、`workflows/nodes/report_writer.py`；测试 `unit/test_report_context.py`、`unit/test_report_context_seed.py`、`unit/test_report_stage_identity.py`、`integration/test_report_recovery_lifecycle.py`。

- [ ] RED：同一真实 context 仅变 seed.updated_at 导致新 key；通过真实 report_writer 连续恢复导致新 artifact/outline/前三章调用。
- [ ] 按 §2.3 实现版本化研究输入白名单，不使用“递归删除所有时间字段”的通用清洗。来源日期等有研究语义的字段仍参与 hash。
- [ ] execution_summary 同内容 upsert 保持研究内容不变；事件去重并排除报告自身的恢复噪声。研究指纹仍以实际消费者为准。
- [ ] 阶段输入与 prompt 完全一致。若缩小为当前章 outline 片段，也同步缩小实际 prompt；不能 hash 一份输入却发另一份。未相关变化可复用，变化内容/证据/配置必须失效。
- [ ] 缓存更名不授予付费许可；对旧未知调用先关联旧 grant/ledger，再决定新执行。历史 fingerprint 通过显式版本兼容读取，不修改历史快照/原 stage key。按 §2.3 增加持久 attempt 身份及唯一约束迁移，修改 `storage/tables.py`、`storage/db.py`、`storage/report_v3_repository.py` 并在 `unit/test_report_generation_stage_repository.py` 验证并发/历史兼容。

```python
from datetime import timedelta
before = context.source_fingerprint()
changed = context.model_copy(deep=True)
seed = changed.report_seeds[0]
seed.updated_at = (seed.updated_at or seed.created_at) + timedelta(seconds=1)
assert changed.source_fingerprint() == before
changed.task.goal = 'A genuinely different research question'
assert changed.source_fingerprint() != before
```

- [ ] 集成断言：同输入成功章的 provider 调用增量为 0；失败章只消耗新批准额度；改同 profile ID 的语义配置仍使相关 cache 失效。
- [ ] GREEN、反向、三态门禁；缓存/授权关系必须走生产入口，不能只测 `version_bump_authorizes_paid_call` 常量函数。

**退出**：重试不新建无意义 artifact 版本、不重写已经有效的前置章、不绕过历史未决费用。

### S7 — 两张操作表、任务与事件一致收尾（P0，1–2 日）

**文件**：修改 `services/report_v3_orchestration.py`、`reader_report_pipeline.py`、`execution_service.py`、`report_progress.py`、`storage/repositories.py`、`storage/report_v3_repository.py`、`workflows/nodes/report_writer.py`；同步 `apps/web/src/types/reportV3.ts`、`api/reportV3.ts`、`features/report/components/ReportRecoveryPanel.tsx`、`features/workflow/components/ReportGenerationProgressCard.tsx` 及对应 tests。

**接口**：在 orchestration 定义一个 operation 收尾入口，接收 `operation_key`、最终状态、snapshot_id 或 GenerationFailure；同一事务更新现有两张操作表。事件由 durable 结果推导。

- [ ] RED：失败后 reader operation 仍 running、空 report_writer update 发 completed、第二次失败和旧 resume 同时出现。
- [ ] completed 的条件为此次 operation 引用已提交 snapshot，且无阻断/活动恢复中断；等待事件包含安全原因和下一步。任意普通 update 不能替代这些条件。
- [ ] 失败收尾与恢复 interrupt 创建顺序设计 crash windows：收尾前、提交后事件前、批准后 execute 前、快照提交后事件前、lease 丢失。重启必须按持久事实对账。
- [ ] 初始化 reconciliation 只修有证据的历史 running 投影，留审计；GET 不迁移、不修库、不发模型。
- [ ] 前端展示 empty support/证据不足/格式失败/未知结果/预算耗尽不同动作；按钮从后端 allowed_actions 来，不复制两套错误码策略。

```python
assert snapshot_count == 0
assert reader_operation.status == research_operation.status == 'needs_review'
assert reader_operation.completed_at is not None
assert last_report_event.status.value == 'waiting_user'
assert progress.percent < 100
```

- [ ] GREEN + 并发/重启反向验证；三态后端 + 前端完整门禁。

**退出**：无快照不能显示报告完成；批准不执行；一次恢复只消费一次批准；旧版本可读。

### S8 — 原子修订接入生产及中文语义校验（P0，2–3 日）

**文件**：修改 `models/report_revision.py`、`models/reader_report.py`、`models/report_support.py`、`services/report_sentence_revision.py`、`reader_report_llm.py`、`reader_report_pipeline.py`、`reader_report_validation.py`、`report_support_policy.py`、`reader_report_prompts.py`、`prompts/reader_report/section.v1.md`；测试 `unit/test_report_sentence_revision.py`、`unit/test_reader_report_llm.py`、`unit/test_reader_report_pipeline.py`、`integration/test_reader_report_failure_replay.py`。

- [ ] RED：替换 support 后旧 bindings 未改变；一段两句只匹配第一 binding；生产 pipeline 未调用新修订器；已支持中文改写仍 xfail。
- [ ] 用 typed sentence location 编制 unit ID，保留多句和不同用途。升级 SectionRevision 的持久 payload 版本，完整恢复 prior candidate+authorized locations，不由模型生成服务端身份。
- [ ] `apply_section_revision` 返回重新验证的全文候选，text、bindings、anchors、annotations 和 hash 同时提交。其原子性包括删除可选句后位置重排；必需段落不能删。
- [ ] V2 grounding/pedagogy/final-validation 的修订路径统一调用它；旧 `_apply_bounded_section_revision` 只用于旧模式兼容。不得保留两个 V2 修订器同时生效。
- [ ] 中文覆盖：确定性校验继续管 ID、来源归属、数字/单位/否定/强度、run_log；词面匹配为确定可判部分提供信号。跨语言不确定项使用现有 grounding recipe 的定向判定与持久结果，不新增无预算的独立模型调用。无法判断仍 review。
- [ ] grounding 结果绑定 draft/packet/validator 指纹；最小对照组包括忠实翻译、夸大比较、主体置换、数值错轴、否定反转。不能删语义门禁或只允许关键词列表来消除 xfail。

```python
assert revised.bindings[target].support_ids == ('authorized-new-support',)
assert revised.bindings[target].sentence_hash != prior.bindings[target].sentence_hash
assert untouched_after == untouched_before
assert current_validator_blockers == []
```

- [ ] GREEN 后撤销对应 strict xfail；通过生产修订入口和真实 validator 验证，再跑三态门禁。

**退出**：正文与证据关系一起修复且可恢复；合法中文句通过、夸大句仍阻断；不靠替身 validator 验收。

### S9 — 文献嵌入配置与部分失败（P1，1–2 日，可独立交付）

**文件**：修改 `adapters/paper_research/gpt_researcher_adapter.py`、`adapters/paper_research/base.py`、`workflows/nodes/paper_research.py`、`services/report_progress.py`；若确需新增配置，同步 `config.py`、`.env.example`、`README.md`；测试 `unit/test_gpt_researcher_adapter.py`、`unit/test_paper_research_node.py`。

- [ ] 先定位实际安装版 GPTResearcher 的 embedding 配置消费点与 404 原始栈，记录包版本和变量名，绝不输出变量值。当前只能确认 MO 未绑定该 embedding 路径，不能直接宣称某个模型名是根因。
- [ ] RED：provider 假响应 404、抓到部分来源后内部嵌入失败、零来源、日志编码失败；断言次数/来源完整性/完成程度。
- [ ] 在现有 adapter 内显式解析受配置支持的 embedding profile 到上游配置；不要在业务节点写 provider/model/base URL。遇到不支持的协议在调用前返回安全配置错误，不静默改用未知默认模型。
- [ ] WebResearchResult 增加 typed `status=complete|partial|failed` 与安全 diagnostics；对上游吞掉异常的情况，优先使用其公开状态/结果接口。若安装版不暴露结构化失败，只能按可验证来源覆盖表达不确定，不能通过日志关键词伪造成功判定。
- [ ] 禁止重发已经返回的研究来修日志；0来源保持 gap，部分来源可保留但下游结论上限跟随真实覆盖。

```python
assert research_call_count == 1
assert result.status == 'partial'
assert result.sources == usable_sources
assert 'EMBEDDING_REQUEST_FAILED' in result.diagnostic_codes
```

- [ ] GREEN + 反向；三态门禁。供应商实际可用性仅在后续已有 live 授权范围内验证；仍无可归因日志时保持原因未决并明确 bounded 验收范围。

### S10 — 接回真实烟测 driver 与审批契约（P0，1.5–2.5 日）

**文件**：修改工作树 `scripts/smoke_live_image_framework.py`、`scripts/test_smoke_live_image_framework.py`、`services/smoke_session.py`；参考主工作区旧脚本的 HTTP 流程；新增 `apps/api/mo_api/tests/integration/test_smoke_driver_api_flow.py`，同步运行说明。

- [ ] RED：当前无论 authorize-live 与否均 return 2。用隔离 FastAPI/本地 fake transport 验证脚本能够创建任务、候选确认、计划审批、显式 execute、报告恢复和轮询，不能只测试 evaluate 的 JSON 字面量。
- [ ] 提取旧脚本 HTTP driver 接入既有 SmokeSession；从 API 取 task/card/comparison/snapshot/evidence/progress/ledger，不直接读业务数据库作完成判据。保留 evaluate/status 离线模式。
- [ ] 固定主题“机器学习的图像识别框架”，优先 Keras、Detectron2、apple-aiml-research/ml-cvnets；所有运行记录实际批准集合，不自动替换仓库或减少比较数。
- [ ] CLI 的授权记录显式区分创建/执行、可批准的恢复类别、逻辑/传输/时间预算、确认导出。未知费用确认不能由任意非空字符串自动同意；脚本不得绕过产品审批与显式 execute。
- [ ] 默认 API 故障 60 分钟、无实质进展 90 分钟、资源 120 分钟，均可在已批准范围内提高；有实质产物进展可持续跟随。状态抖动和相同错误不刷新无进展计时；耗尽预算或需要未授权决定时停止并记录可恢复状态。
- [ ] 重启沿用 session/task/grant/recovery_count/ledger cursor；中部日志损坏、未知模型结果、相同问题无新输入时暂停，不清空预算继续跑。

```python
assert authorized_driver.exit_code == 0
assert authorized_driver.api_calls > 0
assert authorized_driver.session.generation_passed is True
assert unapproved_driver.api_calls == 0
assert resumed_driver.session.session_id == original_session_id
```

- [ ] GREEN + 断网/重启/重复中断/超预算反向验证；root pytest 不收集 scripts，必须单独执行。确认导出授权缺失时可 generation_passed，review_export_passed 必须仍 false。

**退出**：真实流程执行器已存在且经离线 API 组合验证，不再是永远拒绝运行的占位入口。

### S11 — 三态、真实链及历史任务恢复验收（P0，1–2 日，外部等待另计）

**文件**：修改/扩展 S0 集成文件、`integration/test_report_budget_enforcement.py`、`integration/test_report_recovery_lifecycle.py`、`integration/test_report_v3_workflow.py`、`integration/test_report_v3_regeneration.py`、`integration/test_report_v3_live_model.py`、`integration/test_task_to_report_live_model.py`；更新 ledger/manifest/context/process，新增 `docs/maintenance/2026-09-28-report-generation-closure-acceptance.md`（实际执行日期若变化则随日期命名）。

- [ ] 完整离线链只替换外部模型/网络，实际运行 artifact builders、V2 catalog、写作器、strict parser、real validator、operation repository、恢复服务与 API。分别覆盖全部八章、四模板、正常/有限/阻断。
- [ ] 真实模型前先生成 recovery dry-run 清单：任务、代码版本、模式、输入指纹、可复用阶段、待修阶段、旧 unknown、新增 grant、预计最大逻辑/传输/时间。其 GET/诊断操作不能自动创建报告或批准。
- [ ] 检查会话中已有真实调用授权的对象/预算/动作范围；覆盖则复用，不要求重复确认；不覆盖的新增付费/未知结果确认先给出上述具体清单再取得授权。
- [ ] 在同一目标版本完成一条 fresh v2 三仓链：3 个批准仓与发布身份一致、comparison 对象集合相同、8章内容完整、reader_ready、当前 critical=0、证据索引可读。无 run_log 必须静态/有限结论。
- [ ] 完成一条受控失败→批准→显式 execute→恢复链，并验证已完成章调用增量 0、同一授权不重复消费、重启后账本/事件/两张操作表一致。
- [ ] 历史任务 `5b827...` 的恢复先在业务副本离线验证。代码/证据变更导致旧失败清单不再适用时重新生成清单，不复用旧批准、不直接改库跳过阶段。主工作区 `b56...` 是独立历史任务，不自动纳入这次恢复。
- [ ] 经既有或新增适用授权完成确认和 Markdown 导出，记录 task/operation/snapshot/version/mode/commit/source fingerprint/quality/evidence index/export digest/session/ledger/调用总量/耗时。
- [ ] 记录任何未闭合条件；不得用模式切换、skipped、重复状态/0新增快照称通过。S9 未解决且阻碍必需资料时阻止最终验收。

**退出**：离线三态通过；生产中文 v2 fresh 与恢复各有完整 run record；授权后的 review/export 成功；问题账本每项有生产路径测试证据。不能只凭 1692 条历史离线通过数签收。

## 4. 验证命令与记录格式

以下为**实施时要运行的命令**，本次计划编写未运行。实际工作目录必须是已核实的开发树，Python 可复用已有主目录 venv，不安装依赖。每次 new gate_dir，pytest 的 basetemp 只能指向本次新建验证目录。

```powershell
Set-Location 'D:/MyProject/MO-worktrees/smoke-framework-remediation'
$pythonExe = 'D:/MyProject/MO/apps/api/.venv/Scripts/python.exe'
$gateDir = Join-Path (Get-Location) ('output/report-closure-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $gateDir | Out-Null
$env:TEMP = $gateDir
$env:TMP = $gateDir
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONPATH = (Join-Path (Get-Location) 'apps/api')
$env:LITELLM_LOCAL_MODEL_COST_MAP = 'True'
$env:MO_RUN_LIVE_MODEL_TESTS = '0'
$env:MO_RUN_AGENT_LIVE_MODEL_TESTS = '0'
$env:MO_RUN_LIVE_TASK_FLOW_TESTS = '0'

foreach ($readerMode in @('legacy','shadow','v2')) {
    $env:REPORT_READER_CONTRACT_MODE = $readerMode
    & $pythonExe -m pytest --collect-only -q -m 'not live_model' -p no:cacheprovider --basetemp "$gateDir/collect-$readerMode" > "$gateDir/collect-$readerMode.txt"
    if ($LASTEXITCODE -ne 0) { throw "collection failed: $readerMode" }
    & $pythonExe -m pytest -q -ra -m 'not live_model' -p no:cacheprovider --basetemp "$gateDir/run-$readerMode" --junitxml "$gateDir/$readerMode.xml" *> "$gateDir/$readerMode.log"
    if ($LASTEXITCODE -ne 0) { throw "backend gate failed: $readerMode" }
    [xml]$gateXml = Get-Content -Raw -LiteralPath "$gateDir/$readerMode.xml"
    $testNodes = @($gateXml.SelectNodes('//testcase'))
    $executedNodes = @($testNodes | Where-Object { -not $_.SelectSingleNode('skipped') })
    if ($testNodes.Count -eq 0 -or $executedNodes.Count -eq 0) { throw 'empty or all-skipped run' }
}
& $pythonExe -m pytest scripts/test_smoke_live_image_framework.py -q -ra -p no:cacheprovider --basetemp "$gateDir/scripts" --junitxml "$gateDir/scripts.xml"
if ($LASTEXITCODE -ne 0) { throw 'smoke script gate failed' }
```

聚焦 RED/GREEN 可运行上述命令的目标文件或 node ID，仍带独立 basetemp。例如 S0/S2：

```powershell
& $pythonExe -m pytest apps/api/mo_api/tests/integration/test_report_packet_production_chain.py::test_production_builder_supplies_method_comparison -q -ra -p no:cacheprovider --basetemp "$gateDir/s2"
```

新增前端契约或界面行为的切片在 `apps/web` 执行：

```powershell
npm.cmd run test:contracts
npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism
npm.cmd run lint
npm.cmd run build
```

每条命令单独检查退出码；build 因环境受限失败时，可运行 `npm.cmd exec --offline -- tsc -b` 定位，但不替代 build 通过。三态全量不能用 legacy 全量加两个 v2 文件代替；模式专项测试可显式设置自己测试的模式，生产 v2 回放必须断言持久 operation.reader_contract_version 为 v2。

验证记录必须包含：commit+dirty path清单、命令、模式、collected/passed/failed/skipped/xfail/xpass、目标 node IDs、RED 原因、反向失败证据、JUnit/日志引用、真实调用数。JUnit 的 skipped 不可隐藏 xfail，另解析 `-ra` 结果；核对 manifest 中所有目标 node IDs 均被收集并通过。

## 5. 迁移、历史恢复与回退

- SQLite 增量加 nullable 字段/新 grant 表；在临时副本证明旧表可读取、迁移幂等。schema 变化后启动写迁移，GET 不迁移。备份主库、WAL一致视图和 checkpoint；不能随意复制正在写的单个 db 文件。
- 旧数据没有 failure/grant 时，不猜测付费结果；读取历史 ledger 可判定的部分，剩余 UNKNOWN_LEGACY 需审批。只追加审计，不把所有旧 unknown 批量改成 response_recorded。
- 新 claim/requirement/packet/prompt 版本改变时，追加 artifact 和阶段版本，按依赖闭包失效缓存。旧 snapshot/证据索引保留原 manifest；不能用最新 evidence 替换旧引用。
- 发生问题可停止新执行并回退代码到已验证提交；新增字段不破坏旧读路径才允许代码回退。不得仅切 legacy 掩盖 v2 验收失败，不删未知账本或业务数据恢复运行。
- 09-27 调查与验收文件保留历史身份；实际完成记录追加 `MO_Process.md`，当前行为同步 Backend/Frontend/Testing，计划任务勾选附验证引用。

## 6. 最终验收清单

- [ ] RPT-001–010、012–017 均有目标生产路径测试；RPT-011 有独立结论/范围，不与报告格式故障混为一谈。
- [ ] 三仓比较与条件选型支持有真实 producer，八章均满足 write/bounded_gap 条件；零支持时收费调用为 0。
- [ ] 空/schema/duplicate/binding/timeout/内部存储故障具有可追溯而脱敏的具体分类。
- [ ] 批准额度持久保存，重启仍守逻辑/HTTP/时间上限；observer 不跳过 guard，混合错误不会串出第三次本地调用。
- [ ] 相同研究输入恢复复用有效阶段；改变输入必须失效相关阶段且重新检查授权。
- [ ] 两张 operation、task、interrupt、stage、progress/SSE 一致；无 snapshot 不报告完成。
- [ ] 原子修订更新正文及全部绑定/hash，真实 validator 通过；合法中文转述通过且反向夸大被拒。
- [ ] smoke 有实际 API driver，持久续记，恰好三仓；不是 evaluate/status 的离线成功。
- [ ] fresh v2 与批准恢复均产生有效报告；确认和导出授权与结果单独记录。
- [ ] 无 user change/runtime/secret 混入提交，docs/context 与问题账本同步。

## 7. 排期与本次计划自检

S0–S11 合计 **16–27 个开发日**，已包含 S9；按 25% 联调余量约 **20–34 日（4–6.8 个工作周）**。供应商故障、实际长任务、审核等待单列，不承诺固定日期。S0 核实分支后若已有新实现，先用生产路径证明并扣减重复工作，不能叠加 09-26 全部旧工期。

本计划以 RPT-001–017 和旧 CROSS-LANG/RUN-LOG-GAP 对照切片，明确实际开发树、生产接线、预算持久 schema、三态全量、真实模型授权、完整 smoke driver 和历史迁移。计划中的示例断言/字段是实施合同；本轮只完成调查与计划，不把任何待实施项写成已通过。
