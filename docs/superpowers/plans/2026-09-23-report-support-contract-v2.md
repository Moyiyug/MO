# 问题四：报告支持契约 V2 分步骤开发设计

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 本文件交付设计，不代表已授权实施、付费验证或数据迁移；不要因阅读本计划自动启动开发或子 Agent。

**Goal:** 在保留 MO 现有产品与审批边界的前提下，消除报告章节与产物 claims 分布的结构冲突，让证据不足可解释、模型失败可定位、已完成工作可安全复用。

**Architecture:** 保留六类 ResearchArtifact、ReportSnapshot 和 durable report_writer；新增服务器冻结的 ResearchContract、从精确产物版本派生的 SupportCatalog、按内容用途编译的 ChapterSupportPlan。大纲、证据包、逐句绑定、grounding、编辑和确认共享同一解析/验证契约；预检与分类恢复接入现有状态机和 SQLite interrupt。

**Tech Stack:** 当前 Python/FastAPI/Pydantic/SQLModel、LangGraph/SQLite、ModelGateway recipe、React/TypeScript/TanStack Query；不新增运行依赖、外部服务或事实数据库。

**状态与基线：** 2026-09-23 设计完成，待进入独立实现切片。代码基线 `b4f4897e20dee7f94154aac3b29a197079cbf106`；工作区用户已有改动必须保留。根因与现场证据见[深化调查](../../maintenance/2026-09-23-report-failure-architecture-research.md)。本计划所有新增类、字段、文件和接口均为**拟议契约**；下文明确标记的“现有”才是当前可调用能力。

## 1. Global Constraints

- R-001：默认 PlanMode；批准计划不自动执行。ResearchContract 绑定批准计划的精确版本。
- R-002：目标、标准、资源或关键证据不明确时等待澄清/Replan；不能通过生成器改变问题来消化不确定性。
- R-003：ReportClaim 保持 `fact | inference | recommendation | pending`；非 pending 关键 claim 有有效 evidence；无 run_log 不声称复现成功。
- R-004：依赖安装、仓库 shell、模型/数据下载、私有访问、付费 API、长任务、最终强推荐继续审批；重试不能绕开调用预算。
- 不重建 M14/M15/M16，不创建独立报告 Agent、第二真相库或新任务状态枚举。
- Artifact/Snapshot 追加版本；Markdown/legacy report 单向投影；所有 GET 只读，不补生成、迁移或修复数据。
- 业务只传 recipe ID；不硬编码供应商、模型、base URL、key；不自动切换角色或供应商挽救失败。
- 保留八个 canonical section key、四个模板和现有任务/Agent 两条入口；章节 owner 与支持依赖分离。
- 默认测试离线。live lane 须另行授权范围、费用/调用/时间预算，不能用离线结果代替发布验收。
- 新接口保留 typed request/response、409/CAS、脱敏、幂等；Agent 仍只调用 service facade。

## 2. 范围、阶段目标与非目标

| 阶段 | 目标 | 任务 | 发布门槛 |
|---|---|---|---|
| A：定义并证明契约 | 生产形状夹具；冻结目标；支持目录与预检 | T1–T3 | 零模型调用即可区分可写、明确不足、需要等待、结构损坏 |
| B：贯通报告生成 | 章节计划、typed bindings、统一校验、版本快照 | T4–T6 | 生产 builder 组合离线完成；负例仍被阻断 |
| C：恢复与兼容 | 分类失败、预算/缓存、durable 恢复、历史读取与 UI | T7–T9 | 重启与并发窗口通过；旧报告可读；没有审批旁路 |
| D：受控切换 | 跨模板回归、影子比对、迁移回退、授权 live | T10 | 离线门禁完成；live 结果独立记录；达到下文指标才切默认 |

不纳入：RepoIngest 性能/embedding 改造、通用 HTTP 长任务化、任意 shell、全产品 Agent runtime 重构、自由形式事实知识图谱。报告恢复的新入口只处理本域控制，不顺手改问题五/六接口。

## 3. 模块与职责

以下路径相对仓库根；实施时按此边界逐文件提交，不在 `reader_report_pipeline.py` 中继续堆全部新逻辑。

| 拟新增模块 | 输入 → 输出 | 职责/禁止 |
|---|---|---|
| `apps/api/mo_api/models/report_support.py` | typed DTO | 契约、支持引用、章节计划、版本 manifest；不访问数据库 |
| `services/report_research_contract.py` | ReportContext → ResearchContract | 读取目标/批准计划/范围；不调用模型猜目标 |
| `services/report_support_catalog.py` | 精确 artifacts/evidence → SupportCatalog | 字段级引用解析、兼容投影、冲突检查；不编辑原 artifact |
| `services/report_support_policy.py` | 契约＋目录＋章节用途 → 判定 | 唯一可用性/用途授权规则，供各 reader 阶段复用 |
| `services/report_chapter_support.py` | 契约＋目录 → 8 章支持计划 | owner、需求、支持、缺口、依赖编译；不使用字符串拼接强制仓库名 |
| `services/report_generation_failure.py` | 本地类型化异常/阶段状态 → Failure DTO | 安全分类、重试决定、用户动作；不保存供应商原文 |
| `services/report_recovery_service.py` | 持久 operation/interrupt＋恢复请求 → durable intent | CAS、预算批准、恢复计划；不在 GET 或 router 内执行模型 |
| `services/report_support_compatibility.py` | v1 artifact/snapshot → 只读 V2 视图 | 显式兼容映射；不默默造新 claim 或回写历史 |

复用并修改：`artifact_builders.py`、`artifact_validation.py`、`reader_report_{outline,evidence,llm,pipeline,prompts,validation,renderer}.py`、`report_v3_{orchestration,regeneration}.py`、`report_context.py`、`research_quality.py`、`report_service.py`、`report_evidence_index.py`、`report_progress.py`。持久层继续使用 `storage/report_v3_repository.py`、`storage/tables.py`、`storage/db.py`，按下面的增量列/表设计升级。

只有执行边界新增恢复类别需要触碰 `workflows/nodes/report_writer.py`、`workflows/state.py`、`services/execution_service.py`、`models/execution_control.py`。不改 Agent 直接调用底层 repository 的禁令。

## 4. 核心数据契约

### 4.1 研究契约、引用与目录

下面是拟放入 `models/report_support.py` 的最小公共契约。`ArtifactReference`、`CanonicalSectionKey`、`ReportConclusionStatus`、`ClaimLabel` 沿用现有类型。实现要补本文列出的交叉字段 validator，不依靠模型填充这些服务器字段。

```python
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .enums import ClaimLabel
from .report_v3 import ArtifactReference, CanonicalSectionKey, ReportConclusionStatus
from .research_artifact import ArtifactType
from .reader_report import NarrativeSentenceLocation, NarrativeParagraph, AllowedNumericObservation
from .evidence import EvidenceItem

class FrozenDTO(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

class PlanFieldRef(FrozenDTO):
    plan_id: str
    plan_version: int = Field(ge=1)
    pointer: str  # RFC 6901 路径；例如 /confirmed_context/0
    value_hash: str

class EvidenceRef(FrozenDTO):
    evidence_id: str
    content_hash: str

class ResearchContract(FrozenDTO):
    contract_version: Literal["research-contract-v2"] = "research-contract-v2"
    task_id: str
    plan_id: str
    plan_version: int = Field(ge=1)
    goal: str
    template: Literal["research_landscape", "reproduction_review",
                      "method_selection", "experiment_planning"]
    output_language: Literal["zh", "en"]
    approved_objects: tuple[str, ...]
    confirmed_constraints: tuple[PlanFieldRef, ...]
    unknowns: tuple[str, ...]
    fingerprint: str

class SupportOrigin(FrozenDTO):
    artifact: ArtifactReference | None = None
    plan_field: PlanFieldRef | None = None
    pointer: str
    value_hash: str

class SupportEntry(FrozenDTO):
    support_id: str
    kind: Literal["claim", "source_observation", "constraint", "proposal", "gap"]
    origin: SupportOrigin
    claim_id: str | None = None
    label: ClaimLabel | None = None
    text: str
    evidence_refs: tuple[EvidenceRef, ...]
    depends_on: tuple[str, ...]
    allowed_uses: tuple[Literal[
        "assertion", "source_attribution", "scope", "planned_action", "gap_notice"
    ], ...]
    affected_requirement_ids: tuple[str, ...] = ()
    requires_user_review: bool = True

class SupportRelation(FrozenDTO):
    relation_id: str
    kind: Literal["support", "contradiction", "gap", "condition_for"]
    origin: SupportOrigin
    subject_support_ids: tuple[str, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    affected_requirement_ids: tuple[str, ...]
    description: str

class SupportCatalog(FrozenDTO):
    catalog_version: Literal["support-catalog-v2"] = "support-catalog-v2"
    task_id: str
    contract_fingerprint: str
    entries: tuple[SupportEntry, ...]
    relations: tuple[SupportRelation, ...]
    fingerprint: str
```

固定不变量：

1. `SupportOrigin` 的 artifact/plan_field 必须且只能有一个；artifact 必须属于本 task，ID/type/version 全部匹配。pointer 必须在这个不可变版本内解析且 value_hash 一致，不允许 `eval` 或任意对象反射。
2. claim entry 引用该 artifact 中**唯一**的真实 ReportClaim；非 pending 时 evidence refs 非空且逐个同任务、内容一致。若不同 artifact 使用相同 claim ID，不猜最新、不覆盖，报 `CLAIM_ID_COLLISION`；确有同义引用也用复合引用，不按裸字符串合并。
3. `source_observation` 仅允许 `source_attribution`。对于关键的“来源记载 X”句，仍须绑定真实 ReportClaim 和 evidence IDs；不能用新增类型绕过 R-003。旧 `source-{id}` 可保留原 claim，使用范围收窄为来源归因，不能自动批准运行结论。
4. constraint 只支持批准计划边界；proposal 只支持拟议行动；二者不是 fact。若其中包含关键经验论断，需要额外 claim 支持。
5. gap 可没有正向证据；记录影响的 requirement IDs，按原始来源字段可追溯。已存在 `CoverageGap.affected_claim_ids` 原样解析；新“尚无 claim 的缺口”用 requirement ID 表达，不制造占位事实。
6. `support_id = hash(task_id, origin, pointer, value_hash, kind, catalog_version)`；稳定排序、去重、规范 JSON。显示 `S01` 等短名可以是 prompt 局部别名，但服务器必须一一映射，模型不得定义 ID/版本/哈希。
7. 顶层 artifact.evidence_ids、provenance.input_evidence_ids 仅作血缘，不给任意叶字段授权。跨字段推断依赖显式 `depends_on`；禁止自动套全任务 evidence。
8. frozen DTO 禁止属性替换；嵌套现有模型也以规范序列化副本进入 manifest，并在每个消费边界验证哈希，不能把 `frozen=True` 误当成递归不可变保证。

### 4.2 章节支持计划

```python
class ChapterRequirement(FrozenDTO):
    requirement_id: str
    purpose: str
    required_use: Literal[
        "assertion", "source_attribution", "scope", "planned_action", "gap_notice"
    ]
    support_ids: tuple[str, ...]
    gap_ids: tuple[str, ...]
    status: Literal["supported", "bounded", "gap", "needs_user"]

class ChapterSupportPlan(FrozenDTO):
    section_key: CanonicalSectionKey
    owner_artifact_types: tuple[ArtifactType, ...]
    requirements: tuple[ChapterRequirement, ...]
    support_ids: tuple[str, ...]
    conclusion_ceiling: ReportConclusionStatus
    dependency_fingerprint: str

class ReportPreflightResult(FrozenDTO):
    disposition: Literal["ready", "bounded", "waiting_user", "invalid"]
    issue_codes: tuple[str, ...]
    chapters: tuple[ChapterSupportPlan, ...]
    fingerprint: str
```

`owner_artifact_types` 使用现有 ArtifactType 枚举。它用于导航/编辑 owner，不决定引用范围。章节只有从 catalog 编译出的支持项才可以入 packet；模型可以选用更少的非必需项，不能扩权。

确定的章节规则：

| canonical section | 主 owner | 最低合格内容；无事实时的合法行为 |
|---|---|---|
| conclusion | decision_memo、research_brief | 回答已批准问题；列明结论上限；不足时明确无法选定 |
| problem_framing | research_brief | Plan 目标/约束引用，不要求经验事实 claim |
| research_landscape | research_landscape | 方法/对象及来源归因；缺分类依据则展示有限覆盖 |
| method_comparison | method_assessment | 可比较维度的 claim；没有同口径证据时明确不可排序 |
| gaps_and_contradictions | evidence_map | 相关 gap/矛盾双方；不得用来源数量代替冲突处理 |
| experiment_plan | experiment_plan | hypothesis、变量、指标、证伪标准与资源；明确 proposed |
| decision_path | decision_memo | 条件建议、替代项、触发条件；强推荐仍审批 |
| limitations_and_references | evidence_map | 真实引用、边界与尚未验证内容 |

四模板只调整 emphasis 和各 requirement 的内容，不改变 evidence、审批或八 section 契约。纯已知不足但边界清楚可 `bounded`；未知目标/用户偏好、核心矛盾未解决、需要额外检索/运行则 `waiting_user`。关键引用损坏为 `invalid`，不能当普通 gap 隐藏。

### 4.3 句子绑定与编写接口

新增 V2 绑定，与 V1 `NarrativeClaimAnchor` 并存读取，避免旧 JSON 直接被新 enum 拒绝：

```python
class SentenceBindingV2(FrozenDTO):
    location: NarrativeSentenceLocation
    sentence_hash: str  # 服务端计算，模型不返回
    kind: Literal[
        "assertion", "source_attribution", "scope", "proposal", "gap", "structural"
    ]
    support_ids: tuple[str, ...]
    structural_reason: Literal["heading", "transition", "question"] | None = None
```

structural 时 support_ids 允许为空且 reason 必填；其他类型 reason 必须为空、支持项至少一条。位置覆盖仍完整、顺序一致、无重复。模型只返回 location、kind、support aliases 和必要的 structural_reason，服务器物化 sentence_hash 及关联的真实 claim/evidence。

关键断言最终仍投影为现有 label/evidence 关系；constraint/proposal/structural 不伪造 ReportClaim。模型把性能数字、比较结论、成功运行改标 `structural` 时，语义检查返回 `ASSERTION_KIND_MISMATCH`；类型不确定时暂停/定向重写，不能允许标签成为放行口。

新内部签名（均在上表对应 service；同步函数必须纯函数）：

```text
freeze_research_contract(context: ReportContext) -> ResearchContract
build_support_catalog(contract: ResearchContract, artifacts: dict[ArtifactType, ResearchArtifact],
                      evidence: list[EvidenceItem]) -> SupportCatalog
compile_chapter_support(contract: ResearchContract, catalog: SupportCatalog) -> ReportPreflightResult
resolve_support(catalog: SupportCatalog, support_id: str, use: str) -> SupportEntry
build_section_packet(contract: ResearchContract, catalog: SupportCatalog,
                     chapter: ChapterSupportPlan) -> SectionEvidencePacketV2
validate_bindings(draft: NarrativeSectionDraftV2, packet: SectionEvidencePacketV2,
                  catalog: SupportCatalog) -> list[ValidationIssue]
```

`SectionEvidencePacketV2` 与 `NarrativeSectionDraftV2` 在同一模型文件定义。gaps 和 contradictions 引用 catalog 中的关系，避免又按关键词重新推导一次；来源双方的 evidence 必须随包完整保存。

```python
class SectionEvidencePacketV2(FrozenDTO):
    schema_version: Literal["section-packet-v2"] = "section-packet-v2"
    task_id: str
    section_key: CanonicalSectionKey
    contract_fingerprint: str
    chapter_plan: ChapterSupportPlan
    selected_support_entries: tuple[SupportEntry, ...]
    evidence: tuple[EvidenceItem, ...]
    relations: tuple[SupportRelation, ...]
    allowed_numeric_observations: tuple[AllowedNumericObservation, ...]
    fingerprint: str

class NarrativeSectionDraftV2(FrozenDTO):
    schema_version: Literal["section-draft-v2"] = "section-draft-v2"
    section_key: CanonicalSectionKey
    title: str
    lead: str
    paragraphs: tuple[NarrativeParagraph, ...]
    teaching_examples: tuple[str, ...]
    misconception_corrections: tuple[str, ...]
    project_implications: tuple[str, ...]
    limitations: tuple[str, ...]
    follow_up_questions: tuple[str, ...]
    bindings: tuple[SentenceBindingV2, ...]
```

编译器对 relation subject/ref 逐个解析；每个缺口的 affected_requirement_ids 必须落在当前报告的需求集合内。需求 ID 由四模板的服务器规则表定义，目录构建先登记来源关系，chapter 编译第二遍解析需求关联；不得让模型命名需求，也不产生 builder 循环依赖。以上是模型字段契约，长度、空内容、位置覆盖和跨字段规则继承现有 reader 模型约束并增加本文不变量；不是只复制声明即可完成实现。

## 5. 流程、边界与持久化

### 5.1 首次生成

```text
读取批准计划与 ReportContext
→ 预检计划/权限/角色/预算
→ 复用或生成六类 artifacts（先提交可复用边界）
→ artifact 引用校验 + ResearchContract + SupportCatalog + ChapterSupportPlan
→ 持久 generation manifest；结构 invalid 不调用叙事模型
→ 可写/有界：模型生成教学组织（不能改冻结目标、范围、支持授权）
→ 每章 packet → section write → 引用/句子确定性检查
→ grounding → 有界局部修订 → pedagogy → constrained editor
→ 变更句/章重新 grounding + final deterministic gate
→ 单事务提交 snapshot、evaluation、legacy projection、operation 完成
→ REPORT_DRAFT → REVIEW_REQUIRED → 用户确认后 DONE
```

“预检在付费前”需区分：权限/输入检查在 artifact enhancement 前；完整支持可满足性在 artifacts 存在后、任何 outline/section 付费前。不得为了实现宣称而把已有 artifact enhancement 成本漏算。

服务器确定 canonical sections、真实 IDs、研究范围和结论上限。模型只建议章目的、阅读衔接、概念解释与选定支持项的叙述；学习目标使用服务器稳定 requirement ID 映射，中文词匹配仅作提示，不作真实支持的证明。

### 5.2 持久层增量

| 对象 | 拟议变化 | 事务规则 |
|---|---|---|
| `ReportGenerationStageResult` 与 stage row | nullable `failure` JSON；`contract_version`；`validator_version`；`budget_reservation_id` | claim/开始提交后才发请求；输出/安全失败各自短事务 |
| `ResearchGenerationOperation` 与 row | nullable `manifest` JSON、`parent_operation_key`、`recovery_request_id`、`budget` JSON | 新 key 表示经授权的新尝试；历史 operation 不清空终态 |
| `ReportSnapshot` 与 row | nullable `support_manifest` JSON、`reader_contract_version` | 与 evaluation/legacy projection/operation 成功同事务 |
| 新 `report_call_reservations` 表 | reservation_id、operation_key、stage_key、attempt、approved_budget_id、state、时间 | 唯一 `(stage_key,attempt)`；CAS 预留预算；不是第二执行状态机 |
| 新 `report_recovery_requests` 表 | id、task/operation/interrupt、action、base fingerprints、idempotency key、decision、时间 | 同 key 同 payload 复用；异 payload 409；与 interrupt 决定同事务 |

`manifest` 包含 ResearchContract、artifact refs＋payload/claims 哈希、来源 evidence 的冻结内容/哈希、catalog、chapter plans、pipeline/schema/policy/builder/prompt/recipe 版本及预算授权引用。它是不可变执行输入/快照附件，无独立编辑 API，不替代 artifact 真相。成功 snapshot 保存其实际使用的 manifest；失败 operation 仍可用于解释缺口。

evidence 暂无独立版本表时，snapshot 内保留实际使用的 evidence 投影与内容哈希；历史 report/evidence-index 读这个快照，不能以“ID 一样”引入被改过的当前 evidence。confirm 按精确 snapshot manifest 重检并检查撤销/删除策略；源记录被显式撤销时阻断新确认，已发布历史显示撤销提示，不能静默改写原文。

SQLite 升级使用当前 `storage/db.py` 的升级入口，但新增版本迁移函数必须可重入、先探测列/索引、备份后验证。新增唯一约束前查重；发现冲突退出升级并报告数量，不擅自合并。只迁移结构，不批量补生成报告。JSON 默认 null，历史值通过读取器兼容。

### 5.3 缓存与定向再生成

缓存键计算：

```text
hash(task_id, approved_plan_version, stage_name, section_key,
     consumed_support_ids_and_content_hashes, contract_fingerprint,
     schema_version, policy_version, validator_version, builder_version,
     prompt_hash, recipe_digest, profile_config_digest,
     bounded_revision_directive, retry_attempt)
```

不把真实 key、token、base URL 写入 key 或 API；profile 配置摘要由网关安全生成。增加类型版本不能授权再次付费；v1 模糊付费状态仍需显式恢复。

定向再生成按消费依赖计算闭包：artifact 字段/claim 变更 → 受影响支持项 → 消费章节 → 全局 outline 适用性/结论状态/综合结论 → final gate。仅修改文风：只重写目标章、其最终 grounding 与全局组装；旧未变章的 hash 不变。改变研究范围：`FULL_REGENERATION_REQUIRED`，回 PlanMode。owner 决定编辑入口，依赖闭包决定实际受影响面，返回给用户预览额外章节/预算。

若无法可靠计算影响，保守使全部 reader 阶段失效，经过预算批准再运行。首版不要为提高缓存命中率削弱哈希边界。

## 6. 分类失败、预算与恢复

### 6.1 安全失败对象

```python
class GenerationFailure(FrozenDTO):
    code: Literal[
        "SUPPORT_PLAN_INVALID", "EVIDENCE_INSUFFICIENT", "RESEARCH_SCOPE_UNRESOLVED",
        "MODEL_OUTPUT_CONTRACT_INVALID", "MODEL_CONFIG_INVALID", "MODEL_RETRYABLE_FAILURE",
        "MODEL_OUTCOME_UNKNOWN", "CLAIM_ID_COLLISION", "EVIDENCE_REFERENCE_INVALID",
        "GENERATION_INTERNAL_ERROR", "UNKNOWN_LEGACY",
    ]
    category: Literal["contract", "evidence", "format", "configuration",
                      "transient", "ambiguous", "invariant"]
    stage_name: str
    section_key: CanonicalSectionKey | None = None
    attempt: int = Field(ge=1)
    request_state: Literal["not_sent", "response_recorded", "unknown"]
    retry_action: Literal["none", "local_repair", "approved_retry", "replan", "operator_review"]
    issue_codes: tuple[str, ...] = ()
```

| code / 类别 | 系统动作 | 用户动作 |
|---|---|---|
| `SUPPORT_PLAN_INVALID` / contract | 停在付费前，不整份重试 | 查看缺失/冲突引用；开发修复或重建产物 |
| `EVIDENCE_INSUFFICIENT` / evidence | 边界明确则生成 bounded/insufficient；需要决定则 interrupt | 可选择有限报告或补充资料重规划 |
| `RESEARCH_SCOPE_UNRESOLVED` / evidence | 持久等待，不猜单一仓库 | 回到 Plan 澄清 |
| `MODEL_OUTPUT_CONTRACT_INVALID` / format | 已知有响应时，预算内 1 次局部修复；再次失败等待 | 查看阶段，批准新的有限尝试 |
| `MODEL_CONFIG_INVALID` / configuration | 无请求时停止，明确配置问题 | 配置修好后显式恢复 |
| `MODEL_RETRYABLE_FAILURE` / transient | 仅已证明未发送或已有供应商幂等保证时按预算重试 | 超预算等待 |
| `MODEL_OUTCOME_UNKNOWN` / ambiguous | 禁止自动重发；预留预算保持占用 | 明示可能重复费用后批准新尝试 |
| `CLAIM_ID_COLLISION`、`EVIDENCE_REFERENCE_INVALID` / invariant | 禁止发布/确认 | 修复输入，不作“不足”掩盖 |
| `GENERATION_INTERNAL_ERROR` / invariant | 关闭 operation，保留失败状态和安全定位 | 维护后恢复；未知错误不吞掉 |
| `UNKNOWN_LEGACY` / ambiguous | 老记录保持未知 | 显式选择恢复策略，不从耗时猜类别 |

模型响应文本/供应商异常原文不落 failure。JSON/schema 校验仅保留允许的 field location 与 error code，不记录错误输入值。不要通过 `str(exc)` 做业务决策；用类型和网关安全码。结构、运行和质量三类状态分别表达，`needs_review` 不再只有一句通用话。

### 6.2 重试和预算固定规则

- 新报告仍使用 `REPORT_OUTLINE_MAX_ATTEMPTS` 作为 outline 总尝试上限（默认 3、最多 3），V2 正常模式最多 1 次生成＋1 次局部修复；设置为 1 时不得局部修复。结构预检失败消耗 0 次 outline 调用。
- section JSON/binding 格式失败最多 1 次局部修复；grounding 每个有问题章节最多 1 次改写，编辑后最多 1 次变更位置修复。pedagogy 不阻断证据合格的报告，预算不足可以带非阻塞质量提示结束，不能偷偷追加模型。
- 一份 operation 必须有显式批准的 `max_logical_calls`、`max_transport_attempts`、`max_wall_seconds`；没有可执行预算授权时在首次付费前等待，不从 env 默认值推断用户同意。金额只有具备有效计费数据才能作硬上限，否则标明金额未知。
- 批准预算的默认提案采用 `2 + 8 + 3 + 1 + 1 = 15` 个基础逻辑调用：outline(含一次格式修复)、8 章、最多 3 个整体 grounding 时点、pedagogy、editor。章节修复所需的附加次数必须计入明确的上限；不声称该数字是当前生产调用数。实现根据实际 review 分片策略生成预算明细，计划与实际任务数不匹配时阻断，不能套公式低报。
- 并发章在调模型前通过 SQLite CAS 预留预算；上下层重试共享同一个计数器。网关内部 HTTP 尝试也计入 `max_transport_attempts`，需要请求钩子，不能只统计业务 complete_recipe 次数。
- 超时不能等同“没有扣费”；记录 request_state=unknown。SQLite 与外部供应商之间不能提供无条件 exactly-once；目标是“不静默重复模糊调用”，不是宣称网络副作用恰好一次。

### 6.3 真实状态与恢复协议

不新增 TaskStatus。恢复细分在 operation failure 和新的 `InterruptKind.REPORT_RECOVERY` 中表达；新增枚举必须同步前后端并验证旧读取器。

| 结果 | Node / Task | operation | 后续 |
|---|---|---|---|
| 正常或诚实不足的完整报告 | completed / REPORT_DRAFT，再按现有审阅流程 REVIEW_REQUIRED | completed | 用户确认；不足结论与 confirmed 状态独立 |
| 需批准新调用/处理模糊调用 | waiting_user / WAITING_USER_APPROVAL | needs_review，计时关闭 | REPORT_RECOVERY interrupt |
| 目标/范围需改变 | waiting_user / REPLANNING，走现有 Plan 澄清/批准 | needs_review | 新计划批准后仍须显式 execute |
| 不可恢复内部错误 | failed / FAILED | needs_review＋failure | 维护排查；不伪造暂停或完成 |
| 已有完整但 critical gate 不过的草稿 | 完整 blocked snapshot，审阅路径 | completed（生成尝试完成） | snapshot.status=blocked，confirm 始终拒绝 |

新增从 EXECUTING 到 WAITING_USER_APPROVAL 的报告恢复原因检查；恢复只接受当前 task、operation、plan fingerprint 一致的 REPORT_RECOVERY。**不要复用普通 step approve 的 bool 请求批准未知付费重试**。

推荐控制顺序：report_writer 获得 typed wait outcome → 落 failure/停止计时 → 同事务记录 interrupt intent、task waiting 和安全事件 → `interrupt()` → checkpoint → API 持久批准与 resume_pending → 显式 execute 启动 → 完成后 resolve。`interrupt()` 放在模型异常包装范围之外，不让 `_stage` 的 BaseException 捕获把它写成供应商失败。

主库与 checkpoint 不是单事务：intent 是可对账事实，startup reconciliation 处理“intent 已提交但 checkpoint 未存”“checkpoint 已存但 UI 事件缺失”“批准已存但进程未恢复”三个窗口。恢复同一 node 会重入，先查 manifest/完成阶段/恢复请求，绝不重复已完成副作用。[LangGraph 官方 interrupt 重入约束](https://docs.langchain.com/oss/python/langgraph/interrupts)

### 6.4 REST 与前端契约

保留现有 GET report/progress/versions/evidence-index 与 regenerate/confirm 路径。progress 增加可选 `failure` 安全投影、`recovery` 摘要、`active_elapsed_seconds`；旧 elapsed_seconds 保留既有含义并停止于 attempt 终点。用户展示仅包含 code、章节、说明、动作和影响，不含 operation key/profile/prompt/本地路径。

拟新增：

```http
POST /api/tasks/{task_id}/report/recovery
```

```json
{
  "interrupt_id": "server-issued-id",
  "idempotency_key": "client-request-id",
  "expected_plan_version": 2,
  "expected_manifest_fingerprint": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "action": "approve_retry",
  "approved_budget": {
    "max_logical_calls": 2,
    "max_transport_attempts": 2,
    "max_wall_seconds": 240
  },
  "acknowledge_possible_duplicate_charge": true
}
```

action 枚举：`approve_retry | choose_bounded_report | request_replan | reject`。approved_budget 仅 approve_retry 或确有新增付费的 bounded 分支可用；其他 action 带预算拒绝。对于 unknown/旧失败的有费用重试，ack 必须 true。bounded 也不天然免费，其调用清单必须已批准。请求表示记录决定，不自动开始模型调用。

返回 `200 ReportRecoveryDecision`：request_id、status=`resume_pending | replan_required | rejected`、task_status、requires_explicit_execute、next_action。批准后经状态机到 PLAN_APPROVED，只有已有 `/execute` 才调度；`request_replan` 进入现有计划服务，不在报告服务内伪造批准。reject 沿既有拒绝语义结束本次执行并保留产物。重复同 key 同 body 返回同决定；同 key 异 body、过期 manifest/plan、错误 interrupt/task、已被另一决定消费均 409；无对象 404，字段错误 422。

对**历史 FAILED 且没有新 interrupt**的任务：新增只读诊断可展示，但 recovery POST 不直接复活；用户先走明确 replan，由服务创建合法恢复边界。不能直接把数据库状态改 EXECUTING。

Agent facade 复用同一个 ReportRecoveryService；没有服务器合法 interrupt、预算和批准，不执行。前端按钮遵循“批准/选择”与“开始执行”分离；刷新、返回、网络超时后使用服务端 request/interrupt 状态对账。

## 7. 分步骤实施计划

以下 T1–T10 为独立评审单元；每单元先写能暴露风险的测试，再实现，再执行聚焦验证，最后检查差异并独立提交相关文件。未获得执行授权时保持全部复选框未完成。每条命令中的新增测试文件由相应任务先创建。

### T1：固化生产形状与失败基线

**Files**

- 新增 `apps/api/mo_api/tests/fixtures/research_quality/report-support-v2-cases.json`。
- 新增 `apps/api/mo_api/tests/unit/test_report_support_contract.py`、`tests/helpers/report_support_cases.py`。
- 对照现有 `test_artifact_builders.py`、`test_reader_report_outline.py`、`test_reader_report_evidence.py`；保留安全断言。

**Interfaces**：helper `make_support_case(name)` 返回合成 ReportContext、生产 builder 输出、章节需求和 expected disposition；禁止依赖真实 runtime。使用 production builder，不直接为所有 artifact 填 claims。

- [ ] 建立 8 类夹具：仅 EvidenceMap 有 claim；无任何证据；proposal-only；同 ID 异内容；跨 task；中文同义主题；矛盾双方；旧 source claim。再按四模板参数化。
- [ ] 加入当前行为特征测试，证明门禁/packet 现状；另写 V2 期望测试，必须因缺失新解析器失败，不把旧 bug 标记为永远正确。
- [ ] 在 fixture 中保留真实事故的数据**形状**和 code，删除真实 task/evidence ID 与来源正文。
- [ ] 用下面断言定义关键性质；新增 unrelated evidence 不改变原有 chapter disposition，新增有关反证可以改变。

```python
def test_unrelated_claim_does_not_invalidate_proposal_chapter():
    case = make_support_case("proposal-only")
    before = compile_chapter_support(case.contract, case.catalog)
    after = compile_chapter_support(case.contract, case.with_unrelated_claim())
    assert case.chapter(before, "experiment_plan") == case.chapter(after, "experiment_plan")
```

- [ ] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_support_contract.py -q -m "not live_model" -p no:cacheprovider`；T1 阶段 V2 测试应红，标明具体缺失，不提交假绿。

**阶段目标/依赖**：无前置；给 T2–T6 提供输入与行为标准。集成前不能独立启用 V2 路由。

### T2：冻结研究契约与支持目录

**Files**：新增 `models/report_support.py`、`services/report_research_contract.py`、`services/report_support_catalog.py`、`services/report_support_compatibility.py`；修改 `services/report_context.py`；新增 `tests/unit/test_report_support_catalog.py`。

**Consumes**：T1 fixture、现有 ReportContext/Artifacts/Evidence。**Produces**：§4.1 的两个 builder 签名、目录精确查找和稳定哈希。

- [ ] 写失败测试：批准计划缺失阻断；多仓库目标不要求具体 repo 名；同 ID 内容变更改变 fingerprint；乱序输入不改变 fingerprint。
- [ ] 实现字段白名单提取，不遍历任意字符串猜 claim；支持 origin pointer、exact version、task 和 evidence hash。
- [ ] v1 顶层 claims 直接引用；旧 source claim 限为来源归因；嵌套 hypothesis 投影 proposal；无真实 claim 的 recommendation 只能成为待验证计划/缺口，明确提示该条未可用于肯定推荐。
- [ ] 实现重复 claim、未知 schema、越界 pointer、cross-task、缺引用的类型化失败；不默默保留最后一个字典值。
- [ ] 将 ReportContext 中仅 ID 的相关输入指纹升级为内容哈希；忽略 task.status 等非输入变化。

```python
def test_same_id_changed_evidence_is_not_reused(case):
    original = build_support_catalog(case.contract, case.artifacts, case.evidence)
    changed = case.change_evidence_text_keep_id("changed assertion")
    updated = build_support_catalog(case.contract, case.artifacts, changed)
    assert original.fingerprint != updated.fingerprint
```

- [ ] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_support_catalog.py apps/api/mo_api/tests/unit/test_report_context.py -q -m "not live_model" -p no:cacheprovider`，追加 §9 的新隔离 basetemp。

**阶段目标/依赖**：依赖 T1；纯函数调用数=0，目录不是可写的新领域事实。

### T3：统一支持策略与可满足性预检

**Files**：新增 `services/report_support_policy.py`、`services/report_chapter_support.py`、`tests/unit/test_report_support_preflight.py`；修改 `artifact_validation.py`、`artifact_builders.py` 及其测试。

**Consumes**：T2 目录。**Produces**：`resolve_support`、`compile_chapter_support`、四种 disposition。

- [ ] 按 §4.2 表建立八章 requirement policy，四模板明确差异；不要硬编码每章最少一个 non-pending claim。
- [ ] 把用途校验集中到 resolve_support，跨阶段都调用它；保留数值、run_log、模型推断标签约束。
- [ ] 对已有 payload 的肯定研究结论，仅在有字段级支持时由 owner builder 生成真实 ReportClaim；缺支持就显式 gap。同步 enhancer 契约和版本，旧 enhancer 不能删除/伪造 IDs。EvidenceMap 链接在所有 owner claims 完成后派生，避免 builder 顺序循环。
- [ ] 验证冲突映射与 gap 不依赖 `allowed_artifact_types`；无关项不进入章依赖。
- [ ] 在 orchestration 接线前，用 fake gateway 断言 invalid/needs-user 不会触发 outline 或 section。

```python
async def test_structural_failure_stops_before_paid_narrative(case, spy_gateway):
    result = compile_chapter_support(case.contract, case.invalid_catalog)
    assert result.disposition == "invalid"
    assert spy_gateway.calls == []
```

- [ ] 运行 `test_report_support_preflight.py`、`test_artifact_builders.py`、`test_artifact_validation.py`，检查现有无 run_log 和跨 task 负例仍红绿有效。

**阶段目标/依赖**：T2；在生产形状下实验计划有 proposal 支持，决策不足有 gap，不能靠全类型 claims 填充过关。

### T4：大纲与证据包改用共享支持计划

**Files**：修改 `models/reader_report.py`、`services/reader_report_outline.py`、`reader_report_evidence.py`、`reader_report_prompts.py`、`reader_report_llm.py`、`reader_report_pipeline.py`；新增 `prompts/reader_report/outline.v2.md`、`outline_repair.v2.md`；修改对应 unit tests。

**Consumes**：ResearchContract＋ReportPreflightResult。**Produces**：V2 outline（server-owned scope/IDs）和 SectionEvidencePacketV2。

- [ ] 测试自然 owner 不含 EvidenceMap 的实验章仍可引用合法跨产物支持；未知 support token 拒绝。
- [ ] 模型只生成教学内容并选支持别名；冻结字段由服务器物化。删除 V2 任意错误强制排序首仓名称的行为，V1 历史读取不重写。
- [ ] finalizer 检查 requirement 覆盖、重复章节、语言与引用；教学同义词检查作反馈，不能证明 evidence 支持。
- [ ] packet 从 chapter plan 的支持集派生；需要矛盾关系时两个来源共同装入，缺一方给显式 gap，不能保留单边证明。
- [ ] 确定性可修复的重排/别名物化由服务器完成；语义不清不静默修正。模型局部修复仅限允许的章目的/覆盖选择，不得改 catalog。

```python
def test_outline_does_not_force_one_repository(case):
    result = case.finalize_v2(central_question=case.contract.goal)
    assert "RESEARCH_OBJECT_MISMATCH" not in result.issue_codes
    assert result.contract_fingerprint == case.contract.fingerprint
```

- [ ] 运行 outline/evidence/prompts/LLM 四组单测和 T1–T3 测试；保留 required ID、task 归属、数值上下文负例。

**阶段目标/依赖**：T3；大纲可满足性与 packet 同源；同一个无法解析的支持项不能前一层通过后一层才发现。

### T5：句子类型、grounding 与受限编辑统一

**Files**：修改 `models/reader_report.py`、`services/reader_report_llm.py`、`reader_report_validation.py`、`reader_report_pipeline.py`、`reader_report_renderer.py`；新增 `prompts/reader_report/{section,grounding,editor}.v2.md`；新增 `tests/unit/test_report_sentence_bindings_v2.py`，扩展现有 validation/pipeline tests。

**Consumes**：T4 packet、T2 catalog。**Produces**：完整 V2 draft、统一 ValidationIssue；仍输出 legacy claim view。

- [ ] 写四组失败测试：结构句无 claim 可通过；性能断言标成 structural 仍失败；proposal 不得写成 completed；source attribution 不得写成已复现。
- [ ] 物化 typed location 与哈希；服务端合并别名到真实 refs，模型不能生成哈希/版本。
- [ ] 所有断言类位置必须有合法 claim/evidence，保留同句多来源及逐子句核验；无关证据不能充数。
- [ ] 编辑器只改服务器授权位置；新增事实或引用越界 `EDITOR_UNAPPROVED_CLAIM`；更改的句子和受影响结论重新验证，未改内容可复用精确判断。
- [ ] 有限证据下仍能完整表达 honest insufficient；不为八句/固定长度凑无意义引用。已有 canonical section 数不变，字数只作质量提示。

```python
def test_proposed_experiment_cannot_be_reported_as_completed(case):
    draft = case.draft("实验已经验证方案优于基线。", kind="proposal")
    issues = validate_bindings(draft, case.proposal_packet, case.catalog)
    assert "PROPOSED_EXPERIMENT_PRESENTED_AS_COMPLETED" in {x.code for x in issues}
```

- [ ] 运行 V2 sentence tests、现有 `test_reader_report_validation.py`、`test_reader_report_llm.py`、`test_reader_report_pipeline.py` 和 reader-ready regression fixtures。

**阶段目标/依赖**：T4；没有结构性句子误绑；无法确定的事实仍阻断，不能只靠模型自报类型降低 R-003。

### T6：版本 manifest、快照、证据导航与 confirm

**Files**：修改 `models/report_v3.py`、`models/report_generation_stage.py`、`models/research_generation.py`、`storage/tables.py`、`storage/db.py`、`storage/report_v3_repository.py`、`services/report_v3_orchestration.py`、`report_service.py`、`report_evidence_index.py`、`research_quality.py`；新增 `tests/unit/test_report_support_manifest.py`，扩展 repository/API tests。

**Consumes**：T2–T5 的冻结输入与 draft。**Produces**：§5.2 manifest、V2 snapshot 读取与确认。

- [ ] 先做 nullable 字段升级和可重入 migration；旧 v1 文件夹具从升级前 SQLite 复制到临时库测试，不拿正式 DB 做回归。
- [ ] 实现 artifacts 阶段提交、manifest 持久化、最终 snapshot/evaluation/operation 同事务；中间失败无部分可确认快照。
- [ ] 将 renderer workflow version 设置为 `reader-support-v2`；独立 reader_contract_version。不要仅凭已有 `schema_version="1.0"` 区分 reader-ready，因为当前读者快照也可能沿用该默认值。
- [ ] GET 读取 frozen support manifest；claim links 映射 exact artifact/version；旧版本索引继续使用旧契约。V2 不将最新 claims 混入旧快照。
- [ ] confirm 按版本加载全部 refs、检查当前发布有效性和 critical issues；blocked 不能用高总分放行；旧 fallback 仍不可确认。

```python
def test_history_uses_frozen_evidence_content(case):
    snapshot = case.persist_v2_snapshot()
    case.change_current_evidence_same_id("different content")
    history = case.read_version(snapshot.version)
    assert history.support_manifest == snapshot.support_manifest
    assert case.write_count_during_get == 0
```

- [ ] 运行 manifest、report_v3_repository、report_evidence_index、report_v3_renderer、report_service，以及 API GET 只读测试。

**阶段目标/依赖**：T5；旧读者报告、legacy fallback 和 V2 三类可识别；没有历史真相漂移。

### T7：分类失败、预算、缓存与再生成依赖

**Files**：新增 `services/report_generation_failure.py`、预算 reservation repository（放入 `storage/report_v3_repository.py`，超过职责边界时拆 `storage/report_call_repository.py`）；修改 stage/gateway 安全调用钩子、pipeline、orchestration、regeneration、report_progress；新增 `tests/unit/test_report_generation_failure.py`、`test_report_budget.py`、`test_report_support_dependencies.py`。

**Consumes**：T6 manifest 和 stage persistence。**Produces**：§6 Failure DTO、预算预留、精确缓存键、影响闭包。

- [ ] 为 schema/error code/request_state 映射写矩阵测试；不把 timeout 自动当可免费重发。
- [ ] 在每次逻辑调用和 transport attempt 前申请 reservation；预算不足不发送；并发事务不能超额；未知结果不退回预留。
- [ ] 区分纯确定性阶段完成、模型响应落库、模糊发送；每次 attempt 保留审计，不把老 needs_review 清成 running 冒充原尝试未失败。
- [ ] 哈希加入 contract/policy/validator/prompt/recipe/profile 安全摘要；old outcome unknown 即使版本变化也需审批。
- [ ] 实现字段→支持→章节→综合结论闭包；不再只以 target section 标记复用。

```python
async def test_parallel_reservations_never_exceed_budget(case):
    results = await case.reserve_concurrently(requests=8, remaining=3)
    assert sum(r.granted for r in results) == 3
    assert case.transport_calls <= 3
```

- [ ] 运行 failure/budget/dependency、stage_repository、report_v3_regeneration、model_gateway/recipes/vendor_request 聚焦测试；assert 总调用与实际 transport 次数，不只检查最终 snapshot。

**阶段目标/依赖**：T6；相同输入复用、变化输入不误复用，结构失败和模糊调用无静默新费用。

### T8：报告恢复接入任务控制面

**Files**：新增 `services/report_recovery_service.py`、`models/report_recovery.py`；修改 `models/execution_control.py`、`services/execution_service.py`、`workflows/nodes/report_writer.py`、`workflows/state.py`、`routers/report.py`、Agent service facade；新增 `tests/integration/test_report_recovery.py`、`test_report_recovery_restart.py`。

**Consumes**：T7 failure/预算/manifest。**Produces**：§6.3 状态路径和 recovery REST。

- [ ] 写 real SQLite 两会话 CAS 测试：同决定幂等、异决定 409、无批准不调用、旧 plan/manifest 不得恢复。
- [ ] 实现 REPORT_RECOVERY 持久 interrupt、等待事件、批准 intent 与显式 execute；防止普通 step approve 路由消费该 interrupt。
- [ ] 把 `interrupt()` 放在错误包裹之外；未知异常仍 _fail_task，已分类可恢复等待不落 FAILED。
- [ ] 用 durable SqliteSaver 而非仅 MemorySaver，分别注入 intent/checkpoint/approval/append snapshot 的崩溃窗口并重启；验证旧付费阶段复用、上游节点不重跑。
- [ ] 将 startup reconciliation 扩展到新类别；owner lease 过期才接管，恢复 request 是真相，内存 registry 只是缓存。

```python
async def test_approval_does_not_start_report_automatically(case):
    await case.request_recovery_approval()
    assert case.task_status == "PLAN_APPROVED"
    assert case.model_calls == 0
    await case.execute()
    assert case.resumed_from_report_boundary
```

- [ ] 运行 recovery/restart、`test_interrupt_resume.py`、`test_execution_service.py`、`test_report_v3_workflow.py`、Agent tool boundary tests。

**阶段目标/依赖**：T7；等待、拒绝、Replan、恢复真实可达，不能只在前端展示卡片。

### T9：前端兼容和可解释恢复

**Files**：修改 `apps/web/src/types/reportV3.ts`、`types/reportEvidenceIndex.ts`、报告进度类型所在文件、`api/reportV3.ts`、`features/workflow/WorkflowView.tsx`、`components/ReportGenerationProgressCard.tsx`、`features/report/ReportOverviewView.tsx`、`components/QualityGatePanel.tsx`、`ReportArticle.tsx`；新增 `features/report/components/ReportRecoveryPanel.tsx` 与同名测试。

**Consumes**：T6/T8 API。**Produces**：新旧版本读者视图与服务端驱动的恢复交互。

- [ ] 先写组件/API 测试：needs_review 停止计时；显示保存的阶段和缺口；批准按钮不自动调用 execute；double click 复用幂等键。
- [ ] 绑定四种恢复动作、费用未知说明和影响章节预览；使用明确用户动作，不用动画/本地计时推进状态。
- [ ] 新快照非 claim 内容显示来源/计划/缺口，断言保留四标签与证据跳转；隐藏内部支持 token 和技术字段。
- [ ] 无 V2 字段时走现有 V1；未知 reader contract 显示“版本暂不支持”且禁确认，不尝试按新结构猜解。
- [ ] 检查刷新、后退、SSE 断开/恢复、多页面并发决定；失败后再开页面通过只读 API 恢复上下文。

```typescript
expect(screen.getByRole('button', { name: '批准本次重试' })).toBeEnabled()
await user.click(screen.getByRole('button', { name: '批准本次重试' }))
expect(recoveryApi).toHaveBeenCalledTimes(1)
expect(executeApi).not.toHaveBeenCalled()
```

- [ ] 在 `apps/web` 运行 `npm run test:contracts`、`npm run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism`、`npm run lint`、`npm run build`；隔离数据浏览器验收桌面/移动端等待和恢复。

**阶段目标/依赖**：T8；前端不造 Task 状态、不重试未知费用；旧版本阅读/导出不退化。

### T10：整体门禁、切换与文档交接

**Files**：新增 `tests/integration/test_report_support_v2_flow.py`；扩展 `test_report_v3_live_model.py`（保持 opt-in）、四模板 quality/reader fixtures；同步 `.env.example`、README、`docs/context/MO_{Tech,Backend,Frontend,DevPlan,Backend_Testing,Process}.md`。

**Consumes**：T1–T9。**Produces**：带新鲜命令/结果的发布记录、兼容矩阵、可回退版本。

- [ ] 影子模式只编译 V2 contract/catalog/preflight，与 v1 输入对照，不产生额外模型调用或快照；输出脱敏差异计数。
- [ ] 新增 `REPORT_READER_CONTRACT_MODE=legacy|shadow|v2`，初始默认 legacy；只影响**新 operation**，resume 始终按持久 manifest 版本；非法值启动报错。同步 Settings、配置示例和 README，不能建一个未接线开关。
- [ ] 运行 §8 全部验收矩阵；用真实生产 builders＋fake transport 跑四模板，从 report_writer 到 snapshot、confirm、历史 evidence-index。
- [ ] 离线通过后，用户另行批准才运行 live：采用代表性中文多仓、证据不足、定向再生成三类，计划/预算明示；若需要额外场景，不自动扩张调用预算。
- [ ] 先让 V2-capable 版本同时读 v1/v2，再开少量新任务 V2；已有 v1/unknown 操作不可自动重试；观察错误码/成本/质量达到验收后改默认。
- [ ] 文档写入实际行为和测试日期，原调查保留历史身份；移除 v1 写路径必须单独切片，保留历史读路径。
- [ ] 检查每次提交只包含本任务文件，不带真实 env、业务 DB/索引/运行日志，不触碰用户已有暂存文档。

**阶段目标/依赖**：所有前置；离线完成与 live 发布分别签收。不能因 V2 不通过悄悄 fallback 到放宽门禁的 v1 强行出报告。

## 8. 可验证验收标准

| ID | 输入/故障注入 | 必须观察到的结果 | 层级 |
|---|---|---|---|
| AC01 | 生产 builder 仅 evidence_map 有 claims，自然 chapter owner | preflight 可生成合适的 scope/proposal/gap 支持；无结构重试；不复制 claims | 纯函数＋组合 |
| AC02 | 全无 evidence | 明确 insufficient/等待；不得出现 supported 或无依据推荐；不靠零 claims 绕门禁 | 组合＋API |
| AC03 | 无关 claim 加入 | 既有章节 disposition/fingerprint 不变（全局 manifest 可变） | 性质测试 |
| AC04 | 相关反证加入 | 依赖章节失效、冲突可见；决策上限收紧 | 组合 |
| AC05 | 跨 task、悬空引用、同 ID 异内容 | 付费前失败；0 outline 调用；安全 code | 单元＋服务 |
| AC06 | 标题/纯过渡/非断言问题 | 完整位置覆盖，无虚假 evidence anchor | reader 单元 |
| AC07 | 数值/运行成功伪装为 structural/proposal | critical 阻断，不确认；保留无 run_log 门禁 | validation＋confirm |
| AC08 | 多仓库研究目标不含具体 repo 名 | 目标仍有效；出现未批准对象则拒绝/澄清 | contract＋outline |
| AC09 | evidence topic 命中但无 claim | 不生成虚假正向 claim；source attribution 或 gap 按类型处理 | packet＋LLM |
| AC10 | chapter owner 不含 evidence_map | 相关 gap/contradiction 仍可见，双方证据齐全 | packet |
| AC11 | 相同输入再次调用 | 已完成阶段不重复模型调用；snapshot 唯一 | repository＋服务 |
| AC12 | 改 prompt/policy/recipe/字段内容 | 影响阶段失效；预算不足先等待 | cache＋budget |
| AC13 | 定向改比较的关键 claim | method/comparison 消费章、结论/决策按依赖重检；无关章字节不变 | regeneration |
| AC14 | 模型返回后、落库前崩溃 | unknown 付费状态不自动重发；批准后新尝试留痕 | durable restart |
| AC15 | intent/checkpoint/批准各窗口崩溃 | startup 对账可恢复，不跳过计划、不重跑上游副作用 | durable restart |
| AC16 | 两 worker 并发抢预算/恢复/append | 唯一赢家；不超上限；无重复 snapshot/事件决定 | 真实 SQLite 多会话 |
| AC17 | 生成/等待/失败 | operation 每次结束有终点，进度不永远 running；GET 零写入 | API＋前端 |
| AC18 | v1 reader、legacy fallback、v2、未知版本 | 三类兼容正确；未知版本安全拒绝；旧 fallback 不确认 | migration＋UI |
| AC19 | 当前 evidence 被改而读历史 | 历史内容/关联保持原快照；明确撤销可阻止新确认 | evidence-index＋confirm |
| AC20 | 高分但关键引用/grounding 失败 | blocked 且 confirm 409；诚实 insufficient 经所有门禁可确认 | quality＋API |
| AC21 | 未批准／普通 step approve／过期 plan | 0 模型调用；409 或等待；批准计划不自动执行 | workflow＋Agent |
| AC22 | JSON格式与语义多次失败 | 受预算限制；有区分的安全码；无供应商原文 | transport＋pipeline |
| AC23 | 四模板×完整/不足/冲突×中英 | 相同支持契约；关键门禁无退化；完整 bounded 文章可阅读 | 离线回归 |
| AC24 | authorized live 黄金任务 | 无结构不可满足导致的重试；证据/范围人工评审通过；记录费用与失败 | 独立 live |

发布的量化门槛：

- 上表离线关键安全/恢复用例 100% 通过；结构预检失败的叙事调用=0。
- 同一次批准预算内，逻辑/transport 调用均不超上限；已完成完全相同阶段复用时新增调用=0。
- schema/未知版本/跨任务/断链的误放行=0；旧只读版本 artifact/evidence 关系回归全部通过。
- 真实模型成功率和时延只报告实际样本，不规定未经基线测量的“提升百分比”。live 人工评审不通过则不得默认切 V2。
- 不用减少报告生成失败数掩盖更多错误确认；分别统计结构错误、格式错误、语义阻断、诚实不足、人工等待、不可恢复失败。

## 9. 验证命令与执行边界

所有后端命令从仓库根执行，解释器完整路径为 `apps/api/.venv/Scripts/python.exe`。按阶段选对应测试文件，实际执行使用下面模板并为每轮分配新的 basetemp。

```powershell
$reportV2Temp = Join-Path (Get-Location) ('output/report-v2-pytest-' + [guid]::NewGuid().ToString('N'))
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_support_contract.py apps/api/mo_api/tests/unit/test_report_support_catalog.py apps/api/mo_api/tests/unit/test_report_support_preflight.py -q -ra -m "not live_model" -p no:cacheprovider --basetemp "$reportV2Temp"
```

集成阶段分别使用新 GUID 临时目录运行：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_report_support_v2_flow.py apps/api/mo_api/tests/integration/test_report_recovery.py apps/api/mo_api/tests/integration/test_report_recovery_restart.py -q -ra -m "not live_model" -p no:cacheprovider
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider
```

若默认临时目录权限不可用，为每条命令追加一个新建且未使用过的 `--basetemp`，不得指向业务 runtime 或已有资料目录。禁止为验证递归清理共享测试目录。后端 fixture 可加载根 env，但所有网络/模型被 mock；验证实际 transport 入口已隔离。

前端在 `apps/web` 执行：

```powershell
npm run test:contracts
npm run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism
npm run lint
npm run build
```

live 不在默认命令中：沿用精确 marker 和 `MO_RUN_LIVE_MODEL_TESTS=1`，只运行获得授权的文件/场景，批准前不设置开关。确认当前 harness 的逻辑调用上限与本方案预算接线后才能运行，不能照搬历史“80 次”作为费用授权。

## 10. 依赖顺序与兼容风险

```mermaid
flowchart LR
    T1[生产形状基线] --> T2[契约与目录]
    T2 --> T3[策略与预检]
    T3 --> T4[大纲与证据包]
    T4 --> T5[句子与验证]
    T5 --> T6[快照与历史]
    T6 --> T7[预算缓存与失败]
    T7 --> T8[恢复控制面]
    T8 --> T9[前端与Agent接入]
    T9 --> T10[整体门禁和切换]
```

T2–T3 可合为一个最小纯函数切片，T4–T6 必须一起达到组合门禁才允许新任务写 V2。T7–T9 是有付费副作用的上线前置，不可先“出报告”再补审批恢复。结构性切换不依赖问题三摄取优化合入，但要适配其现有 Evidence/RepoCard 契约。

| 风险 | 应对与回退 |
|---|---|
| 兼容层把旧全量 evidence 当真实支持 | 限定字段白名单/用途；缺支持显式 gap；不生成肯定推荐 |
| 放宽结构句绑定产生事实逃逸 | server typed location＋断言检测＋grounding；不确定保守阻断；AC07 |
| 新增字段让旧服务读错/丢字段 | nullable 增量迁移、版本分流；滚动更新先升级读取器；未知版本禁确认 |
| 改 policy 后复用旧 completed | 完整版本哈希；新 operation/明确恢复；不只改 prompt |
| 新 recovery 形成第二状态机 | reuse TaskStatus/lease/interrupt；恢复请求只记录决定，任务执行仍 graph |
| 多章并发超预算 | SQLite 原子 reservation＋网关 transport 钩子；unknown 不退预算 |
| 主库/checkpoint 不一致 | intent-first＋startup reconciliation；三类故障窗口实测 |
| 定向再生成影响其他结论 | 依赖闭包；用户预览扩大的章节/预算；必要时全量失效 |
| 旧失败任务没有 manifest | read-only UNKNOWN_LEGACY；显式 replan 建新边界，禁止猜测补历史 |
| V2 调用失败回滚到旧写流程 | 同一 operation 禁 fallback；新任务可按开关暂回 legacy；旧/新版本均由兼容二进制读取 |
| 回滚软件读不懂 V2 | 回滚到最后一个同时支持 v1/v2 的版本；真要退更老版本须停机、恢复成套 DB/checkpoint 备份，不只回代码 |
| 删除任务遗留新表数据 | Task 删除同事务/受控流程覆盖新 manifest、reservation、recovery；EXECUTING 仍不可删 |
| 过度保守导致等待过多 | 单独统计等待类别、审阅语义误报；先改策略/夹具，不能直接关闭 evidence gate |

## 11. PRD 追踪与交接产物

| PRD | 对应实现任务 | 主要验收 |
|---|---|---|
| F-003、R-001/R-002/R-004 | T7/T8/T9 | AC14–16/21，真实等待与显式执行 |
| F-009、R-003 | T2–T6 | AC05–10/19/20，精确支持与无伪事实 |
| F-010、P-003 | T7–T9 | AC17，停止计时与安全下一步 |
| F-011/F-018/F-019、P-007/P-011 | T2–T6/T9 | AC01–04/11–13/18，artifact-first、版本与定向再生成 |
| F-012 | T7/T10 | recipe 不变、预算与 transport 计数、无供应商硬编码 |
| F-020 | T1/T3/T5/T10 | AC20/23/24，critical gate 先于总分，离线与 live 分离 |

每个实现切片交接：改动文件与 PRD 映射、对应 AC、实际命令/退出码/失败或跳过、schema/migration 影响、未完成风险；完成后更新当前 context 与带日期 Process。计划复选框只在该步骤真实实施且验证后勾选。本次文档交付不勾选、不声称报告已恢复。
