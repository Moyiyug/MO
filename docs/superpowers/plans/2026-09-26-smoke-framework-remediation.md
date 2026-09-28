# 三仓烟测框架根因治理 Implementation Plan

> 修订版 R2（2026-09-26）：已处理审查 G1–G8、P1–P11；[逐项处理与测试替身盘点](../../maintenance/2026-09-26-smoke-plan-review-resolution.md)。本文是本轮整改的整合执行入口，历史计划的取舍、三态模式与分批验收见 §1.1–§1.4。修订未改变产品代码、部署配置或历史任务状态。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有 MO 框架内消除已证实的摄取、报告契约、修复与恢复缺陷，使三仓研究能够获得可信的版本报告，并让无法完成的任务准确、有界、可恢复地暂停。

**Architecture:** 保留 LangGraph、SQLite、Chroma、六类 ResearchArtifact、SupportCatalog 和追加 ReportSnapshot。统一 V2 内部支持身份，补齐章节/数值证据编译，将正文与绑定作为一个修订单元，分离当前候选发布门禁与历史审计。所有失败、缓存和恢复使用同一依赖身份及预算记录，正常生成和恢复共用生产执行路径。

**Tech Stack:** 项目现有 Python/FastAPI/Pydantic/SQLModel/LangGraph、Chroma、ModelGateway；React/TanStack Query；pytest/Vitest。使用已安装依赖，不新增任务框架或数据库。

## Global Constraints

- 本文为待实施计划，2026-09-26 仅完成调查与文档；不代表下列接口已存在或真实验收已通过。
- 依据 [根因与设计方案](../../maintenance/2026-09-26-smoke-structural-root-cause-analysis.md)；当前实现以生产代码和 context 为准。
- `I have checked MO context.`
- `Relevant PRD constraints: R-001–R-004; F-001–F-012; F-015; F-018–F-020; P-003/P-007.`
- `Relevant technical constraints: durable workflow, recipe-only model calls, append-only artifacts/snapshots, read-only GET, existing frontend state boundaries.`
- `This change implements PRD IDs: 本轮只制定上述需求的修复计划；实际实现按各任务映射验收。`
- `I will not bypass PlanMode or approval gates.`
- 不回滚现有工作区改动，不清理被跟踪的 runtime，不提交真实配置、数据库、索引、供应商原文或运行日志。
- 范围变化回到 PlanMode；批准后显式 execute；未知付费结果不自动重发；无 run log 不声称复现成功。
- 新 operation 使用显式 reader contract 版本；历史 operation/快照按原版本读取，禁止恢复时静默换契约。
- 测试默认离线。真实仓库、外部研究和模型调用只在已有授权及明确额度内执行；新增范围/额度需沿产品审批。

---

## 1. 基线、目标与拆分

调查轮于 2026-09-26 只读核对的任务 `b56d6c99ad3c4c8b98158758901df50c`：3 张卡、1 份三仓比较、0 快照，等待报告恢复批准；停点为实验计划最终重写重复 JSON 键。最后一次完整确定性检查为 26 条 blocking，修复后整体验证尚未运行。本次 R2 文档修订未重新打开业务库，该数据是有日期的调查基线，不是实时状态。

项目拆为报告主链与独立摄取治理两条交付线。报告线为 T0→T1→T2/T3→T4→T5→T6→T9A→T10A；T7A/T8A 提供必要的健康检查与故障回归，不要求先实现 T7B/T8B 的全部治理。完整框架交付为 T7B/T8B→T9B→T10B。每个切片的提交遵守 §4.4 白名单及已有修改保护。

| 任务 | 优先级 | 依赖 | 估算有效开发日 | 完成标志 |
|---|---|---|---:|---|
| T0 失败回放与补丁盘点 | P0 | 无 | 1–2 | 无网络即可重现当前关键失败 |
| T1 支持身份与章节预检统一 | P0 | T0 | 2–3 | 无 V1/V2 身份误判，不可写章节零付费写作 |
| T2 数值与研究内容接线 | P0 | T1 | 2–3 | 数字带上下文，同轴三仓比较，提案不伪装结果 |
| T3 正文与绑定原子修订 | P0 | T1 | 3–4 | 局部修复无需返回整章，漏绑定不传播 |
| T4 当前候选与历史审计分离 | P0 | T1–T3 | 2–3 | 修好后能通过，篡改/未支持仍被拒 |
| T5 阶段身份、错误和调用预算 | P0 | T0；集成依赖 T3/T4 | 3–4 | 同缺陷不循环扣费，未知结果不重发 |
| T6 执行恢复统一 | P0 | T5 | 2–3 | 正常、二次失败、重启恢复及提交崩溃均幂等 |
| T7A 基线健康 / T7B 摄取治理 | A=P0 验收前置，B=P1 | A:T0；B:T0，对接 T6 | 合计 2–4 | A 验证现有三仓健康；B 完成结果协议与索引恢复 |
| T8A 可用性回归 / T8B 适配加固 | A=P0 验收前置，B=P1 | T0 | 合计 1–2 | A 不重复改已修 SSE；B 完成编码及零来源治理 |
| T9A 报告烟测 / T9B 全量展示 | A=P0，B=P1 | A:T4–T6、T7A/T8A；B:再依赖 T7B/T8B | 合计 2–3 | A 严格验证三仓报告；B 接入新增摄取/研究状态 |
| T10A 报告验收 / T10B 框架验收 | A=P0，B=P1 最终交付 | A:T1–T6、T7A/T8A、T9A；B:全部任务 | 合计 2–3 | 报告主链与完整治理分别记录通过情况 |

表内 22–34 个有效开发日是未做 T0 重叠核销前的保守工作量，按每周 5 日为 4.4–6.8 周；加约 20%–30% 风险缓冲，排期暂按 27–44 日（约 5.4–8.8 周）管理，另计外部等待。09-22/09-23 的重叠任务不能再加一次工期；T0 按已有实现与当前测试核销，记录扣减/新增项后重估。历史未勾选不等于尚无代码，已有代码也不等于已验收。

### 1.1 与两份历史计划的归属

本轮采用下表作为执行归属规则；旧文档保留原设计和勾选历史，文首增加被接管/保留范围链接。不存在同时执行同一模块的两份任务清单。与旧计划不同的数值/packet/修订设计以本 R2 方案为本轮拟议实现，产品规则仍以 PRD 为准。

| 旧计划及任务 | 本轮唯一归属 | 保留与排除 |
|---|---|---|
| [09-23 报告支持 V2](2026-09-23-report-support-contract-v2.md) T1–T3 | T0/T1 | 现有 ResearchContract/SupportCatalog/预检先盘点复用，不从零重建 |
| 同计划 T4–T6 | T1–T4、T10A | 补双 builder、数值、修订和 manifest/确认；已落地版本兼容保留 |
| 同计划 T7–T9 | T5/T6/T9A | 同一缓存、预算、恢复、前端契约；不另建恢复服务 |
| 同计划 T10 | T10A 的三态测试/报告验收；默认切换独立决定 | 本轮不自动改变代码/示例默认值，不以本机 v2 推断默认已迁移 |
| [09-22 摄取优化](2026-09-22-repo-ingest-optimization-v2.md) D1/D2/D3/D6 | T7B 仅接管本次故障直接涉及的 worker 结果、deadline、发布/恢复与来源一致性 | T0 用 R01–R14 对照表逐项标 implemented/verified/gap/out_of_scope，未覆盖容量/调度项仍归旧计划 |
| 同计划 D4/D10 | T7A/T7B、T9B/T10B 共用正确性与可观测性验收 | 性能 A/B 与灰度默认切换留在性能专项，不重复建 benchmark |
| 同计划 D5/D7/D8/D9 | 继续由旧计划维护 | tiered/hybrid/FTS、渐进索引、并发/计算性能不进入本轮关键路径与工期 |

若盘点发现本轮修复依赖旧计划某个未完成基础项，必须在问题账本标明该 R/D 编号、最小前置工作和工期变化，再纳入所属任务；不能无记录扩展 T7。T0 的核销产物保存于 `docs/maintenance/smoke-remediation/plan-ownership.md`（实施时创建）。

### 1.2 legacy / shadow / v2 与默认模式

当前事实：`config.py` 类型为 `Literal["legacy", "shadow", "v2"]`，代码默认和 `.env.example` 都是 legacy；本机 `.env` 的单项配置为 v2。环境覆盖是合法配置，不是默认值冲突。`report_reader_mode.py` 的“新 operation 默认 legacy”注释不完整，T1 改为说明“采用有效设置并在 operation 持久绑定”。

| 模式 | 当前/目标职责 | 报告权威及验收要求 |
|---|---|---|
| legacy | 兼容 V1 写作、读取和恢复；保留 V1 packet 投影 | V1 原门禁仍完整有效；不得用其通过替代 V2 验收 |
| shadow | 在 legacy 路径上计算 V2 预检/packet 差异，当前 manifest 仅记 support_diff_count | 生成、发布沿 legacy；确定性影子计算不得增加付费调用或产生 V2 快照。影子缺陷不得改写 legacy 结果，必须被记录 |
| v2 | 新 V2 operation 的写作/修订/grounding/确认/发布统一使用冻结 V2 支持 | V2 packet 是本模式唯一权威，禁止缺包时静默回落到 V1；V1 仅供兼容投影/影子对照 |

有效取值顺序：已有 operation 持久绑定值优先；新 operation 读取当前 Settings（进程环境优先于本地 env，再取代码默认）；历史未绑定值沿已有兼容规则读取，并登记迁移情况。恢复或配置缓存重载不得改变已绑定模式。拟议 `section-draft-v2.1` 是数据 schema 版本，不是第四种运行模式。

本轮方案不改变默认值、不删除 shadow。若未来切代码默认到 v2，须另有默认迁移决定、三态全量门禁、legacy/shadow 历史恢复证据与真实 V2 验收，明确提交默认/示例/文档变更；本轮完成不自动触发该决定。

### 1.3 八章→开发任务→反向验收

所有章节都属于验收目标。调查中“gaps 章未列为目标”仅描述当次最终重写选中的七章，不排除后续开发覆盖。

| 章节 | 内容责任/任务 | 必须通过与拒绝的案例 |
|---|---|---|
| conclusion | T1/T2 支持/结论上限；T4 最终复核 | 有条件结论可通过；无运行日志的性能优越结论拒绝 |
| problem_framing | T1 `report_research_contract`→requirements；T2 表达 | 有研究问题/对象/评价标准；仅“120 分钟/需审批”不能满足 |
| research_landscape | T2 方法家族/关系/资料来源；T4 跨语言 | 有来源的方法关系综合；仓库元数据堆叠不能代替研究版图，零抓取有明确缺口 |
| method_comparison | T1 三仓覆盖；T2 同轴数值；T4 结论 | 三仓同维度比较；跨维度分数排行拒绝 |
| gaps_and_contradictions | T1 EvidenceMap 投影；T2 缺口内容；T4 冲突解决 | 缺 run log 明确 gap；双侧冲突保留双方证据，不能只剩一侧或被措辞消除 |
| experiment_plan | T2 假设/实验字段；T3 局部修订；T4 用途 | 提案与结果区分；漏绑定/重复键有界失败；完整中文实验计划可通过 |
| decision_path | T2 条件决策；T3 定向依赖；T4 解决证明 | 支持变化同时重审结论/决策；无依据强推荐、旧 critical 未解决拒绝 |
| limitations_and_references | T1 gap/来源类型；T2 数字/引用；T4 边界 | 局限与来源匹配；错任务引用、无来源数字、删必需局限拒绝 |

T0 将每行映射到 fixture ID 与实际 pytest node ID；T10A 检查八行均有正反例且无空收集，不按模型某次是否选中该章决定覆盖。

### 1.4 分批完成语义

- **T10A 报告主链通过**：T7A 确认三仓基线健康、T8A 可用性无回归，并满足完整的三仓研究→报告→授权审阅/导出清单；不要求先实现新的索引自愈或性能方案。若健康检查实际失败，必须停止 live，把具体修复提升为 P0 前置；不能忽略故障宣布通过。
- **T10B 本轮框架治理完成**：额外通过 T7B/T8B/T9B 的故障与恢复场景。T10A 通过不能把未完成的 P1 标记为已修复，也不能替代大仓性能专项验收。

## 2. 文件职责与接口约定

以下“新增”均为本计划提出；实施时先核对同名文件，避免覆盖其他工作。

| 文件 | 责任 |
|---|---|
| `apps/api/mo_api/services/report_support_policy.py`（改） | 唯一支持解析、用途及当前章节成员检查 |
| `apps/api/mo_api/services/report_support_compatibility.py`（改） | 历史别名/模型向规范表示的单向转换 |
| `apps/api/mo_api/services/report_research_contract.py`（改） | 冻结 goal/对象/计划约束，为章节要求提供上游契约；不把执行约束当研究问题 |
| `apps/api/mo_api/services/report_chapter_support.py`（改） | V2 权威 packet builder、可写性预检、研究要求、数值支持投影 |
| `apps/api/mo_api/services/reader_report_evidence.py`（改） | 保留 V1 兼容 builder；抽取现有数值规则为两 builder 共用纯函数 |
| `apps/api/mo_api/models/report_support.py`（改） | 扩展现有 V2 DTO；不另造第三套报告领域模型 |
| `apps/api/mo_api/services/report_v3_regeneration.py`、`report_regeneration_plan.py`、`report_support_dependencies.py`（改） | 预览/批准/执行的修订范围与依赖闭包，保证普通生成和定向再生成接入同一规则 |
| `apps/api/mo_api/models/report_revision.py`（新增） | 修订请求、问题指纹、基稿身份和解决证明 |
| `apps/api/mo_api/services/report_sentence_revision.py`（新增） | 服务器应用正文/绑定原子修订，拒绝越权和过期修订 |
| `apps/api/mo_api/services/report_final_gate.py`（新增） | 编排当前候选验收和 critical 解决证明；调用统一规则，不复制一套校验 |
| `apps/api/mo_api/services/reader_report_validation.py`（改） | 拆出历史审计职责，保留确定规则和真实 grounding 的公共入口 |
| `apps/api/mo_api/services/report_stage_identity.py`（新增） | 规范 stage 依赖身份和版本摘要 |
| `apps/api/mo_api/services/report_generation_failure.py`（改） | 统一错误分类、request_state 和可用恢复动作 |
| `apps/api/mo_api/services/report_budget.py`（改） | 逻辑调用与 transport 尝试共同预算，覆盖全部重试 |
| `apps/api/mo_api/services/execution_service.py`（改） | 所有执行入口共用恢复上下文和持久对账 |
| `scripts/smoke_live_image_framework.py`（改） | 真实流程驱动、持久跟踪会话、成果验收 |

建议接口形状如下，具体字段变更需同时更新 schema、兼容转换和测试，不得只写提示词：

```python
# report_support_policy.py：只在兼容入口允许 claim 别名。
def canonical_support_id(catalog: SupportCatalog, token: str) -> str: ...
def resolve_packet_support(
    catalog: SupportCatalog,
    packet: SectionEvidencePacketV2,
    support_id: str,
    use: str,
) -> SupportEntry: ...

# report_chapter_support.py：沿用已有入口，补全语义。
def compile_chapter_support(
    contract: ResearchContract, catalog: SupportCatalog
) -> ReportPreflightResult: ...

# reader_report_evidence.py：从现有 _numeric_observations 提取公共纯函数。
# 复用 iter_numeric_mentions / _numeric_context，不新写正则解析器。
def extract_numeric_observations(
    evidence: list[EvidenceItem],
) -> tuple[list[AllowedNumericObservation], list[ForbiddenClaim]]: ...
```

数值权威唯一确定为现有 `AllowedNumericObservation`。不新建 `report_numeric_support.py`，不增加重复持有 value/unit/context 的 `NumericSupport`。V2 在 packet 中增加只含 `observation_fingerprint`、`support_id`、`quantity_kind` 的 `NumericSupportBinding`，引用 `allowed_numeric_observations` 中的对象；quantity_kind 为 observed/evaluated/planned/constraint。生成哈希、来源核对与用途规则共用，禁止观察列表与绑定各存一份可独立变化的数值事实。V1 `_numeric_observations` 可保留为向公共函数委托的兼容壳。

新写作契约由现有 V2 演进，拟定版本标识 `section-draft-v2.1`。增加 `NarrativeUnit`：服务器持久 unit_id、展示位置/角色、text、显式用途、support_ids；支持用途沿现有 assertion/source_attribution/scope/proposal/gap/structural。初稿首次规范化时服务器分配 ID，修订时保留；不能以内容 hash 充当稳定 ID。哈希随内容变化，ID 不变。

```python
# report_revision.py：示意类型名均在本任务组定义。
class UnitReplacement(FrozenDTO):
    unit_id: str
    text: str
    support_ids: tuple[str, ...]

class SectionRevision(FrozenDTO):
    section_key: CanonicalSectionKey
    base_fingerprint: str
    replacements: tuple[UnitReplacement, ...]
    deleted_optional_unit_ids: tuple[str, ...] = ()
    resolves_issue_fingerprints: tuple[str, ...] = ()

# report_sentence_revision.py
def apply_section_revision(
    current: NarrativeSectionDraftV2,
    revision: SectionRevision,
    packet: SectionEvidencePacketV2,
    catalog: SupportCatalog,
) -> NarrativeSectionDraftV2: ...
```

禁止任意新增来源、修改非目标单元、静默改任务范围。正文里多项实质断言必须全部有支持；把整段塞进一个 unit 不能规避逐句门禁。新增段落是独立的结构修订请求，不能混入局部修订。

## 3. 实施任务

### T0：冻结证据与建立失败回放

**PRD：** F-009/F-019/F-020，R-003。**交付：** 可复现失败集、当前补丁清单、实际测试基线。

**文件：**

- 新增 `apps/api/mo_api/tests/fixtures/reader_report_live_regressions/manifest.json`。
- 新增同目录 `v2_identity.json`、`numeric_context.json`、`stale_draft.json`、`section_revision.json`、`duplicate_keys.txt`、`chapter_coverage.json`、`three_repo_replay.json`。
- 新增 `apps/api/mo_api/tests/integration/test_reader_report_failure_replay.py`。
- 修改 `apps/api/mo_api/tests/unit/test_reader_report_validation.py`、`test_report_support_v2.py`。
- 新增 `docs/maintenance/smoke-remediation/issues.json`、`plan-ownership.md`；实际实施/命令/计数记入 `docs/context/MO_Process.md`。原根因报告冻结调查身份；新证据需带日期追加勘误及指向 Process，不把原结论改成实施日记。

- [ ] 从只读库提取最小失败输入，替换 task/evidence IDs，保留正文、证据关系及导致失败的格式；清除凭据、内部路径和无关原文。manifest 记录来源任务、阶段、代码版本、契约版本、预期判定和脱敏方式。
- [ ] 将场景标为 active_failure / fixed_regression / hypothesis。active_failure 必须在当前真实实现复现；已修身份问题是 fixed_regression，保存原非法边界和对照输入、做故障敏感性验证，不能把最新已合法稿空跑当新修复。hypothesis 先标注证据，不预判应通过。
- [ ] 为每个夹具建立正反断言，直接调用真实 `ReaderReportValidator` / 支持解析器；模型边界只回放录制/构造输出。按[测试替身清单](../../maintenance/2026-09-26-smoke-plan-review-resolution.md)保留纯编排替身，给实际内容发布、grounding、语言/数值、修复验收补真实 gate；不得把所有替身测试都称质量验收。
- [ ] 至少复现：合法 support ID/唯一别名；同数字不同指标；正确中文改写与错误夸大；旧稿有错而新稿已修复；缺绑定；重复 JSON 键；三仓中仅一仓成功。
- [ ] 记录 legacy/shadow/v2 三态全量基线、有效模式断言与实际收集数；补默认值/环境覆盖/已绑定 operation 优先级测试。把未接线的 sentence repair prompt 标为实验；由 T3 合并或撤除该实验。
- [ ] 完成 §1.1 旧计划核销和 §4.3 问题账本；fixture manifest 每项引用 issue_id、case_id、来源 hash、预期反例、pytest node ID。所有已修历史项与当前待修项分开计数。
- [ ] 独立提交脱敏 fixture 和回放测试；不提交 output/runtime。

**测试断言示例：** `test_corrected_final_is_not_blocked_by_obsolete_draft` 用同一旧稿、一个正确修订稿、一个仍错误的修订稿；前者不因旧正文重复阻断，后者必须被真实门禁拒绝。先记录当前失败，再由 T4 使前者通过。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_reader_report_failure_replay.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 收集数大于 0 且 manifest 指定 node ID 全部被执行；活动缺陷复现、已修回归有负例敏感性证据。strict xfail 仅用于登记中的活动缺陷，并记录 issue/node/reason/owner/退出任务；T10A 的范围内 xfail 全部移除，T10B 清除剩余本轮目标。T0 是基线交付，不是业务门禁已绿；导入错误、全 skip、empty-run 都不能作复现或通过。

### T1：统一支持身份并收紧可写性预检

**PRD：** F-009/F-018/F-019，R-002/R-003。**依赖：** T0。

**修改：** `models/report_support.py`、`services/report_research_contract.py`、`report_support_policy.py`、`report_support_compatibility.py`、`report_support_catalog.py`、`report_chapter_support.py`、`reader_report_evidence.py`、`reader_report_pipeline.py`、`reader_report_validation.py`、`report_reader_mode.py`。

**测试：** `unit/test_report_support_contract.py`、`test_report_support_preflight.py`、`test_report_support_v2.py`、`test_reader_report_validation.py`。

- [ ] 先写唯一别名可转换、冲突别名拒绝、跨任务/目录外/hash 变化拒绝的失败测试；所有生产消费者对同一个支持给出一致结果。
- [ ] 在兼容入口实现 `canonical_support_id`；新 V2 写作包、修订、grounding、最终门禁、确认及证据索引都消费规范 ID。catalog/packet/evidence 三方身份不得只比字符串存在。
- [ ] 将章节 requirement 分为“研究内容必须存在”和“支持用途合法”。方法比较要求批准对象集合覆盖；问题章要求研究问题，不允许只用执行时限满足；缺 run log 必须形成明确 gap。
- [ ] 明确 `ready/bounded/waiting_user/invalid`：必需研究要求没有合法内容则不调正文模型；bounded 只有可写的诚实范围且符合原批准范围/决定才放行。保留八章规范结构，不强求每章装入不存在的主张。
- [ ] V2 最终门禁不再借用 V1 packet 来决定同一正文的支持合法性；legacy operation 保留原路径。入口选择后不得混用。
- [ ] 删除 V2 `_packets_for_writing` 的缺包回落语义，改成完整 V2 包缺失则零调用阻断；legacy/shadow 继续按 §1.2 分工。补模式持久绑定、环境变更后恢复不切换、shadow 无额外付费及无 V2 snapshot 的测试。
- [ ] 增加跨生成/定向再生成/确认/证据索引的一致性回归，并同步 Backend 当前实现说明。

**测试矩阵：** 有完整支持→可写；仅 scope 无比较证据→等待研究或明确有限决定且正文调用为 0；有合法 gap→可写不足结论；重复 claim alias→冲突；篡改同 ID 内容→拒绝。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_support_contract.py apps/api/mo_api/tests/unit/test_report_support_preflight.py apps/api/mo_api/tests/unit/test_report_support_v2.py apps/api/mo_api/tests/unit/test_reader_report_validation.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 新增的跨生成/修订/确认一致性、缺包禁止回落和研究要求正反例先 RED 后 GREEN；已修身份误报只作为历史回归，明确断言 cases/锚点数大于 0，并以回退旧解析策略的隔离故障注入证明测试会失败。恶意/过期/跨任务锚点仍失败；不可写预检 outline/section 调用均为 0。不得用历史“72”作本次应修复数量。

### T2：补齐数值来源与研究内容

**PRD：** F-006/F-008/F-018/F-020，R-003。**依赖：** T1。

**新增：** `tests/unit/test_report_numeric_support.py`；生产数值逻辑在既有 `reader_report_evidence.py` 中复用，不新增第三条提取路径。

**修改：** `models/reader_report.py` 的现有 `AllowedNumericObservation`、`models/report_support.py`、`services/reader_report_evidence.py`、`artifact_builders.py`、`report_chapter_support.py`、`reader_report_validation.py`、`reader_report_prompts.py`、`prompts/reader_report/section.v1.md`；测试 `test_reader_report_evidence.py`、`test_artifact_builders.py`、`test_report_support_catalog.py`、`test_reader_report_prompts.py`。

- [ ] 先写数字反例：同为 0.85 但 accuracy 与 docs score 不同；0.85 与 85% 只有明确单位转换时等价；相同指标但仓库/数据集/版本不同不能混用；计划目标不能当实测结果。
- [ ] 用同一份已选 EvidenceItem 构造两种 packet：当前 V1 能提取带单位观察、V2 为空必须真实 RED；先把 `_numeric_observations` 逻辑提为 `extract_numeric_observations`，V1 委托它并保持输出，再让 V2 消费同一函数。比较共有来源的 value/unit/context/evidence IDs 完全相同；V2 额外按冻结 support 过滤，不能为求相等扩大证据集合。
- [ ] 保留并填充 `AllowedNumericObservation` 的 value/unit/context/sample_or_version/captured_at/evidence_ids；在 V2 包增加 observation→support 的精确关联，禁止继续固定 `()`。
- [ ] 按 §2 的单一数值模型增加只含引用的 NumericSupportBinding。范围数值绑定 PlanFieldRef，实验目标绑定 proposal，观测数值绑定 evidence；无 evidence_ids 仅允许精确 plan/proposal 来源及对应用途，不能伪造成实测。缺可靠单位/条件时保留现有 ForbiddenClaim，不用正则猜指标来填满字段。
- [ ] 数字校验恢复为“值+单位+指标+对象+条件+版本+用途”核对；资料缺上下文就报缺口，不把仅在 source text 出现的数字视为有效。
- [ ] 将比较评分标注为静态评价 inference。章节比较按同一 rubric axis 横向展示三仓，缺值为 unknown；禁止用 A 的技术路线分与 B 的文档分直接排优劣。
- [ ] 研究问题、方法家族、实验设计使用对应 artifact 内容；执行预算不占据研究问题正文，英文引用与中文叙述分开。实验计划要求 baseline、指标、变量和证伪条件，不伪造结果。
- [ ] 按 §1.3 逐章落地：research_landscape 加方法家族与有来源关系；gaps_and_contradictions 保留无 run log 缺口和双侧冲突；decision_path 加适用条件/触发再验证的证据并与 conclusion 联动，不仅修方法比较和实验计划。
- [ ] 用 T0 的真实章节样本回放数值和覆盖检查，记录真缺陷/误报分类；更新提示词版本和依赖身份。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_numeric_support.py apps/api/mo_api/tests/unit/test_artifact_builders.py apps/api/mo_api/tests/unit/test_report_support_catalog.py apps/api/mo_api/tests/unit/test_reader_report_validation.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 计划/评价/实测数字不能互换；支持目录已有数值可正确进入章节；三仓比较按轴覆盖；没有 run log 的结果仍只能静态评估。

### T3：实现正文与绑定的原子修订

**PRD：** F-011/F-019，R-003。**依赖：** T1，可与 T2 分切片。

**新增：** `models/report_revision.py`、`services/report_sentence_revision.py`、`tests/unit/test_report_sentence_revision.py`。

**修改：** `models/report_support.py`、`models/reader_report.py`、`services/reader_report_llm.py`、`reader_report_prompts.py`、`reader_report_pipeline.py`、`report_support_compatibility.py`、`report_v3_regeneration.py`、`report_regeneration_plan.py`、`report_support_dependencies.py`、`prompts/reader_report/section.v1.md`、`section_anchor_repair.v1.md`、现有实验 `section_sentence_repair.v1.md`。定向入口测试同时覆盖 `tests/unit/test_report_regeneration_entries.py`、`tests/integration/test_report_v3_regeneration.py`。

- [ ] 先测实验计划“改写原段落/新增段落/列表删除”三个样本，证明基于旧位置或冻结旧锚点无法正确表达这些修订。
- [ ] 实现 §2 的 NarrativeUnit 与规范化转换；服务端建立稳定 ID、正文哈希和展示位置，模型初稿不再维护两份重复正文。旧 V2 仅在边界转换并记录迁移 provenance。
- [ ] 实现 `apply_section_revision`：检查 base_fingerprint；unit_id 存在且被授权；新支持属于本章且用途兼容；正文和支持同时修改；无关单元逐字保持；完成后重算全部派生指纹。
- [ ] 风格修订不改变支持集合；证据修订允许重选本章合法支持；新增来源必须触发补研究。删除只允许明确可选且获准的单元，之后重新检查章节完整性。
- [ ] 将最新 duplicate-key 失败接入短修订输出：只返回所需单元，不返回整章；对重复键继续严格报格式错，保留 response_recorded。一次结构修复仍无效则交 T5 暂停。
- [ ] 接线普通生成、报告恢复、定向再生成三入口：再生成计划先预览依赖闭包再批准，执行以批准 fingerprint 校验；新增来源或扩大章节依赖返回 replan，不能在 `report_v3_regeneration` 绕过新修订接口。模型格式失败仍由 reader client 分类，计划服务只管授权，不把 duplicate-key 解析塞进审批服务。
- [ ] 绑定缺失修复保留已冻结正文，只补缺项；新增/改变正文必须走原子修订，不能沿用旧证据。合并当前零散修复辅助函数，删除无调用实验或真正接线，不能两套规则长期并存。
- [ ] 添加请求体规模和调用次数断言：修一个句子不发送整篇报告，不重复写其他七章；格式失败不产生 snapshot。

**原子性示例（验收语义）：** 若修订把“计划比较”改成“已达到 90%”，即便返回合法 JSON，也须因用途/数值不符整次拒绝，旧稿与旧绑定均保持原值。若仅把英文局限翻译为被同一来源支持的中文，应保留 unit_id、更新 hash，并触发相应复核。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_sentence_revision.py apps/api/mo_api/tests/unit/test_reader_report_llm.py apps/api/mo_api/tests/unit/test_reader_report_prompts.py apps/api/mo_api/tests/unit/test_reader_report_pipeline.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 缺绑定、重复键、位置漂移都有有界结果；未经允许的文本/证据改变为 0；最终实验计划修订无需整章重写。

### T4：分离最终发布门禁与历史问题审计

**PRD：** F-009/F-019/F-020，R-003。**依赖：** T1–T3。

**新增：** `services/report_final_gate.py`、`tests/unit/test_report_final_gate.py`。

**修改：** `services/reader_report_validation.py`、`reader_report_pipeline.py`、`report_research_contract.py`、`models/report_revision.py`、`services/report_v3_orchestration.py`、`report_v3_regeneration.py`、`report_regeneration_plan.py`；测试 `test_reader_report_validation.py`、`test_report_support_v2.py`、T0 回放测试。`report_research_contract.py` 负责批准研究范围的冻结，最终门禁核对当前候选仍引用该冻结版本；章节 requirement 仍由 `report_chapter_support.py` 编译。

- [ ] 用 T0 stale_draft 夹具写真实 validator 测试：旧稿保留错误，新稿修好且有精确复核时可通过；旧稿仍可审计。不得再用 OnceValidator 人为返回 pass 证明质量。
- [ ] 拆成当前候选校验、历史编辑授权审计、critical 解决证明三个职责；旧稿内容错误不再直接计入当前发布 blockers，但篡改与未获授权的修改仍阻断。
- [ ] 每个问题用规则版本+section/unit+输入内容+相关支持生成 fingerprint；解决证明记录前稿问题、修订后的 hash、最终评审结果。旧评审不能证明新稿合格。
- [ ] 对 T0 的中文/英文样本标注“支持/夸大/错主体/错数字/证据不足”。词面覆盖可以作为审查提示，若改变阻断策略，必须由当前正文与来源上的真实语义评审接替。未知或评审矛盾继续等待审查。
- [ ] 同一规则只执行于当前候选一次；呈现按问题身份去重，同时保留历史出现次数。18 个 unsupported binding 不因聚合成 2 个错误码而遗漏。
- [ ] 最终事务前检查候选 fingerprint、目录/计划版本和评审 fingerprint 一致，无 critical 后才追加 snapshot；事务外的旧评审结果不能越过版本竞争。
- [ ] 回放“先坏后好”“先好后被编辑弄坏”“两处同数不同条件”“评审通过但正文 hash 已变”四组反向案例。

**建议接口：** `ReportFinalGate.evaluate(current, history, catalog, packets, reviews)` 返回当前 `ValidationIssue` 集合和已解决问题引用；`current` 是规范章节映射，`history` 是不可变 revision 记录，reviews 仍用现有 GroundingReview/PedagogyReview。pipeline 只编排，不重复实现这些规则。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_final_gate.py apps/api/mo_api/tests/unit/test_reader_report_validation.py apps/api/mo_api/tests/integration/test_reader_report_failure_replay.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 解决旧稿错误后能够发布合法候选；未支持正文、过期评审、越权修改仍不能发布；33 条历史记录不会被误解为 33 个新缺陷。

### T5：统一阶段身份、失败分类与真实调用预算

**PRD：** F-012/F-019，R-001/R-004。**依赖：** T0；与新写作链集成需要 T3/T4。

**新增：** `services/report_stage_identity.py`、`tests/unit/test_report_stage_identity.py`。

**修改：** `services/report_generation_failure.py`、`report_budget.py`、`reader_report_pipeline.py`、`reader_report_llm.py`、`adapters/model_gateway/gateway.py`、`storage/report_v3_repository.py`、`storage/tables.py`、`storage/db.py`；已有阶段/操作 repository、model gateway、report support 测试。

- [ ] 写格式错误分类测试：重复键/缺字段/漏绑定都为 response_recorded；发送后断线为 unknown；发送前配置错为 not_sent/configuration。错误分类不得由异常措辞或等待时长猜测。
- [ ] 实现规范 StageIdentity：批准计划与研究指纹、精确支持内容、输入候选、指令、prompt/schema/policy/validator 版本、recipe 配置和非敏感 profile 配置摘要。事件时间/重试日志不改变研究输入；任何摘要不得包含 key/token。
- [ ] 执行状态与验收状态分开存储：例如 `output_validation_status=pending/accepted/rejected/needs_review`。review 调用 completed 但结论 needs_revision 可以缓存，不能当成 accepted prose。历史行无新字段时按原契约解读并显式兼容，不批量伪造通过。
- [ ] 将真实 transport 尝试挂到 approved operation 的预算：stage logical_call_id、transport_attempt_id、parent_call_id、request_state。网关重试、空输出重试、schema 修复都必须预留并记账；未知结果占用额度且不重发。
- [ ] 增加 issue fingerprint 熔断：相同研究/正文/修复策略及问题集合不变，第二次恢复返回明确 needs_evidence/replan/operator_review，不再次调用模型。默认每类问题允许一次局部修复；扩大尝试必须显式增加策略/预算并留痕。
- [ ] 缓存与授权分离：版本变化会失效缓存，但不会自动授权新的付费调用。成功阶段跨已登记恢复边界复用，预算跨脚本重启/恢复 operation 保留累计链路。
- [ ] 表字段采用兼容升级；测试旧库、升级重复运行和事务回滚。禁止直接修改真实 runtime 验证迁移。

**错误→动作规范：**

| 类别 | 默认动作 |
|---|---|
| 格式/绑定错误且响应已保存 | 批准预算内一次局部修复，失败后暂停 |
| 临时错误且可证明未发送 | 预算内有界退避；记录每次 transport |
| 已发送结果未知 | 等待明确处理，不自动重发 |
| 来源不足/目标无法满足 | 补研究或用户批准有限报告 |
| 输入身份冲突/内部不变量错误 | operator_review，保留诊断，不让模型猜修复 |
| 同问题同输入同策略 | 停止付费循环，说明必须改变的输入或策略 |

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_report_stage_identity.py apps/api/mo_api/tests/unit/test_report_generation_stage_repository.py apps/api/mo_api/tests/unit/test_report_generation_operation_repository.py apps/api/mo_api/tests/unit/test_model_gateway.py apps/api/mo_api/tests/unit/test_report_support_v2.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** actual model transport counter 与预算 ledger 一致；恢复无重复成功调用；相同错误不再循环；unknown 不因版本变化自动再发。

### T6：统一正常执行、恢复与启动对账

**PRD：** F-003/F-010/F-019，R-001/R-004。**依赖：** T5。

**修改：** `services/execution_service.py`、`report_recovery_service.py`、`workflows/execute_context.py`、`workflows/nodes/report_writer.py`、`storage/repositories.py`、`storage/tables.py`；测试 `unit/test_execution_service.py`、`test_execution_control_repository.py`、`integration/test_interrupt_resume.py`、`test_report_v3_workflow.py`。

**新增测试：** `apps/api/mo_api/tests/integration/test_report_recovery_lifecycle.py`。

- [ ] 先写完整生产路径：报告失败→批准→PLAN_APPROVED（零调用）→显式 execute→重建 context→恢复阶段→再次失败→新中断等待；同一批准只消费一次。
- [ ] 抽取执行上下文建立/注册/清理到 ExecutionService 共用边界，普通执行、报告恢复、restart reconciliation 采用同一生命周期。registry 不保存唯一真相。
- [ ] 将 resume intent 与 approval identity 持久化；checkpoint 和主库不能跨库单事务，使用幂等 intent+reconciliation 补偿，不假定一次写入同时完成两边。
- [ ] 对每个故障窗口注入退出：批准落库前后、execute intent 后/context 前、请求返回前后、snapshot commit 后/node return 前、新中断创建前后、lease 失效。断言没有新批准就没有新副作用。
- [ ] 修复后只追加一个对应输入的 snapshot；同一幂等执行返回相同成果。第二次失败保持 WAITING_USER_APPROVAL，不能误进 REPORT_DRAFT 或 FAILED。
- [ ] 损坏历史 checkpoint 进入明确不可自动恢复状态；先在备份副本验证迁移边界，不直接修改原任务 status 或删除 checkpoint。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_report_recovery_lifecycle.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/integration/test_interrupt_resume.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 正常/恢复/启动路径具有相同审批与上下文保证；跨进程恢复不重复模型调用或快照；旧损坏任务有受控处理结果。

### T7：补齐摄取诊断和索引健康契约

**PRD：** F-004/F-005/F-008，R-002/R-004。**依赖：** T0，对接 T6。

**拆分：** T7A 先读取现有发布成果并运行相关离线回归，确认三仓集合、索引可查询、来源一致且没有新故障，作为 T10A 前置。T7B 再实施下列结果协议、deadline、健康探针、受控重建与子阶段记账；按 §1.1 核销旧摄取计划重叠项。T7A 失败的具体项提升为 P0 修复，其他治理保持独立排期。

**修改：** `adapters/repo_ingest/gitingest_adapter.py`、`worker.py`、`worker_client.py`、`services/repo_ingest_service.py`、`storage/repo_ingest_repository.py`、`storage/vector_store.py`、`workflows/nodes/repo_ingest.py`、`code_understanding.py`、`comparison_builder.py`、`config.py`；必要配置同步 `.env.example`、README、Backend。

**测试：** 现有 `test_repo_ingest_worker.py`、`test_repo_ingest_contract.py`、`test_repo_ingest_service.py`、`test_repo_vector_store.py`、`test_repo_ingest_serial_routing.py`、`integration/test_repo_ingest_resume.py`。

- [ ] 模拟 clone timeout、网络中断、Git 非零退出、worker 被终止、结果文件不完整，断言安全错误准确且没有 token/认证头。
- [ ] 完善 worker 结果 envelope 和总 deadline 传递：克隆时间不得超过剩余 worker/批准预算；索引使用独立预算但计入任务资源账本。记录有效限制来源，拒绝互相矛盾的配置或明确取较小值。
- [ ] 保持 monkeypatch/env 修改仅在 worker 内，保留串行路由；生产图测试多次扩容和建卡失败自跳转，代码理解只在最终摄取结束后执行一次。
- [ ] 扩展现有候选 ID/计数校验为同 generation 读回与查询健康验证；验证后才允许既有 publish_card 事务切换指针。记录 snapshot/selection/chunker/embedding 指纹。
- [ ] 统一子阶段记账：当前三仓 index/card/publish 已完成而 ingest/select/split/embed 仍 pending。明确哪些子阶段有真实完成记录、哪些被合并/跳过，并从实际输出投影；不能直接批量把 pending 改成 completed。回归断言已发布成果与可见阶段状态无矛盾。
- [ ] 注入坏索引，保留快照和卡片，标记明确证据缺口；批准重建时产生新 candidate，验证成功后发布，失败时旧指针和资料不丢失。不把异常捕获作为索引修复。
- [ ] 比较前对照批准的三仓集合：3/3→继续；2/3 或 1/3→按已批准目标暂停补摄取或 replan，不默默跳过比较。
- [ ] 对 TensorFlow/PyTorch 只先补可诊断性与受控失败测试；是否重跑大仓另按容量验收额度，不混入黄金三仓任务。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_ingest_worker.py apps/api/mo_api/tests/unit/test_repo_ingest_contract.py apps/api/mo_api/tests/unit/test_repo_ingest_service.py apps/api/mo_api/tests/unit/test_repo_vector_store.py apps/api/mo_api/tests/unit/test_repo_ingest_serial_routing.py apps/api/mo_api/tests/integration/test_repo_ingest_resume.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。

**退出标准：** 每仓成功/失败及阶段明确；索引健康与建卡是独立可见状态；损坏索引可恢复；三仓目标不能被部分成功绕过。

### T8：外部研究适配与 API 可用性回归

**PRD：** F-006/F-010，R-003/R-004。**依赖：** T0。

**拆分：** T8A 执行现有 SSE/前端订阅回归并检查三仓研究产物的可用性，不重复重写已修 SSE；T8B 实施日志编码隔离、零来源结果契约及新反例。T8A 若出现 API 不可用或编码引起重复调用，相关修复立即成为 T10A 的 P0 前置。

**修改：** `adapters/paper_research/gpt_researcher_adapter.py`、`workflows/nodes/paper_research.py`；已修路径 `routers/events.py`、`services/event_bus.py`、`apps/web/src/features/workflow/WorkflowView.tsx` 仅在回归失败时作相关修正。

**测试：** `unit/test_gpt_researcher_adapter.py`、`integration/test_sse_connection_lifecycle.py`、`apps/web/src/features/workflow/WorkflowView.test.tsx`。

- [ ] 注入不支持 Unicode 的 stdout sink，确认日志写入失败不导致研究请求重发，已返回研究响应被保留。受控 UTF-8 日志或关闭上游直接流式打印，并保留脱敏诊断。
- [ ] 区分“研究 adapter 调用完成”和“抓取到有效可引用资料”；0 页结果产生 evidence gap 和适当结论上限，不包装成充分文献研究。
- [ ] 重跑现有真实 ASGI 长连接测试：20 条空闲 SSE、100 次开关、503、历史查询失败/断连清理；空闲流不占数据库连接，普通请求仍响应。
- [ ] 保留 WorkflowView 稳定 effect 与 2/4/8/16/30 秒退避，测试普通重渲染不新建订阅；不通过扩大连接池来掩盖 Session 生命周期问题。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py apps/api/mo_api/tests/integration/test_sse_connection_lifecycle.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`。如修改前端，执行本计划 §4 的前端门禁。

**退出标准：** 编码故障不触发重复付费；资料空缺可见；长连接下健康/任务/审批接口测试 p95 小于 500 ms、最大值小于 2 s（测试环境目标，真实运行另记录，不混称生产 SLA）。

### T9：烟测、问题账本与进度展示

**PRD：** F-001/F-002/F-010/F-011/F-015/F-019，P-003/P-007。**依赖：** T9A 依赖 T4–T6、T7A/T8A；T9B 额外依赖 T7B/T8B。A 完成报告成功判据、会话续记、恢复与审批；B 接入新摄取/资料状态。不把 B 未完成包装为 A 的全框架通过。

**修改：** `scripts/smoke_live_image_framework.py`、`scripts/test_smoke_live_image_framework.py`、`services/report_progress.py`、`apps/web/src/types/reportV3.ts`、`apps/web/src/api/reportV3.ts`、`apps/web/src/features/report/components/ReportRecoveryPanel.tsx`、`apps/web/src/features/workflow/components/ReportGenerationProgressCard.tsx`；对应现有测试及 `integration/test_report_progress_api.py`。

- [ ] 用假时钟测试 API 启动失败后恢复、连续故障达到阈值、重复状态震荡、同错误新 event、脚本重启继承预算和已处理中断。
- [ ] 启动健康检查与 follow 共用故障等待政策；保留可配置 90 分钟无实质进展和 60 分钟 API 故障上限。任务资源默认 120 分钟与监视时长分开，额度耗尽必须按审批续期，不把监视无限当成执行授权无限。
- [ ] 按 §4.3 的固定位置和 schema 实现 session.json/events.jsonl/issues.json 关联，保存 task_id、last_seq、accepted outputs、issue fingerprints、累计 recovery/transport budget、上次有效进展。恢复传同一 smoke_session_id；事件追加后再原子更新投影，损坏文件不能自动重置审批额度，先重放日志并与后端 durable 状态对账。
- [ ] 更新成功判定：批准对象恰好三仓、卡片与发布索引身份一致、比较矩阵覆盖三仓、快照对应当前输入、reader_ready、无 critical、版本证据索引可读。新增生成通过/完整闭环通过两个标志，避免 REPORT_DRAFT 就宣称审阅导出完成。
- [ ] 确认和导出仅在用户/该次烟测已授权的范围内通过正式 API；有限报告如实标 conclusion_status，不伪装 supported。保存 task/version/revision、结果 hash、耗时、调用/修复计数及安全问题摘要。
- [ ] 进度投影按唯一验收成果计算，展示“正在修复实验计划/缺少来源/等待决定”等原因；当前候选有 blocker 时不显示 100%，GET 无副作用。
- [ ] 前端恢复动作来自后端 typed failure/next_action：证据不足不只给重试按钮；重复问题说明所需的新输入；批准与开始执行继续分开。

**命令：** `apps/api/.venv/Scripts/python.exe -m pytest scripts/test_smoke_live_image_framework.py apps/api/mo_api/tests/unit/test_report_progress.py apps/api/mo_api/tests/integration/test_report_progress_api.py -q -m "not live_model" -p no:cacheprovider --basetemp "$caseTemp"`，另跑 §4 前端门禁。

**退出标准：** 假进展不能无限续命；脚本重启不重置恢复额度；三卡但无比较/无合格快照不能成功；问题及解决过程可追溯。

### T10：全链验收、旧任务恢复与文档交付

**PRD：** F-001–F-012/F-015/F-018–F-020，P-003/P-007，R-001–R-004。**依赖：** T10A 按 §1.4 验收报告主链；T10B 待剩余 T7B/T8B/T9B 完成后验收整个整改范围。两者分别记录用例数和未覆盖项。

**修改/新增：** `tests/integration/test_reader_report_failure_replay.py`、`test_report_recovery_lifecycle.py`、`test_report_v3_workflow.py`；新增 `docs/maintenance/<实际验收日期>-three-repo-remediation-acceptance.md`，同步 `docs/context/{MO_Backend,MO_Frontend,MO_Backend_Testing,MO_DevPlan,MO_Process}.md`。

- [ ] 按批次完成 §4 三态全量门禁、实际 node 清单核对和反向敏感性验证；移除对应目标的 xfail。T0 的调查文档不写实施日记，所有通过/失败/跳过/环境阻塞进入 Process 和日期化验收报告。
- [ ] 在隔离副本测试旧 operation/快照读取。新 schema/prompt/validator 的依赖失效只重算受影响阶段；涉及付费仍需要批准。不得直接把旧操作改成新契约或旧错误标为 resolved。
- [ ] 对当前 b56 任务先只读计算兼容性和恢复计划，列出可复用阶段、需重算阶段、费用额度与缺失证据；通过正式恢复入口执行。若旧 checkpoint 不可安全迁移，保留该任务原状态及成果，建立明确来源的新任务，不直接改库“修成功”。
- [ ] 在已有授权内运行同话题 Keras/Detectron2/CVNets fresh 黄金任务；记录实际 revision。另运行一次批准恢复/服务重启路径，核对成功阶段没有重复付费。
- [ ] fresh 与 resume 都必须满足 §5 的全部验收条件；若真实模型失败，按问题账本回到对应任务修复，不以增大恢复次数替代处理。
- [ ] 大仓容量作为独立结果：clone/index 耗时、内存、API 响应、审批预算及明确错误；未跑则明确未验收，不能拿小仓通过覆盖。
- [ ] 更新当前架构/context 和日期化 Process；原调查保留历史身份。交付改动文件、实际命令/结果、任务/快照/导出记录、剩余限制，不向上游仓库提 PR。

**退出标准：** 可复现离线证据与两条真实路径均成立；有可打开的报告版本及授权导出结果；未解决缺口写入报告，不存在以跳门禁达成的成功。

## 4. 验证、问题记录与提交纪律

### 4.1 每个可提交切片的 RED→GREEN→反向验证→全量门禁

一个切片是 T0/T1 等可独立验收单元，或明确拆出的 A/B；不是每改一行就重复全量测试。

1. **RED：** 记录具体 node ID、有效模式、输入 fingerprint 与实际失败。必须命中目标业务断言；导入/权限/零收集不算 RED。已修历史问题使用隔离故障注入验证敏感性，登记为 regression，不虚构当前失败。
2. **GREEN：** 最小实现后同一 node 通过，记录命令、代码版本/工作区差异摘要、collected/passed/failed/skipped/xfail/xpass 和耗时，禁止复制历史数字。
3. **反向验证：** 在同一真实校验路径输入错对象/错数值/错 hash/越权修订/结果未知，确认拒绝；对关键 guard 做隔离回退或 monkeypatch 故障注入，确认正向测试会失败。故障注入不得带入产品提交。
4. **全量门禁：** 交付代码切片前执行下列 legacy/shadow/v2 三态完整离线后端矩阵；脚本测试单独执行，因为根 pytest 不收集 scripts。有前端契约/交互改动时执行前端全部门禁。T0 可记录带已登记缺陷的基线，不能将其称为产品全绿。

每条 §3 聚焦命令执行前，在仓库根初始化独占路径；同一 `$caseTemp` 仅用于一次 pytest，下一次重新生成。全部用工作区 output 下的新目录，不删除既有目录、不使用 runtime、系统默认 Temp 或固定共享 basetemp。

```powershell
$repoRoot = (Resolve-Path .).Path
$gateRoot = Join-Path $repoRoot ('output/verification-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $gateRoot -ErrorAction Stop | Out-Null
$caseTemp = Join-Path $gateRoot ('focused-' + [guid]::NewGuid().ToString('N'))
$env:TEMP = $gateRoot
$env:TMP = $gateRoot
$env:REPORT_READER_CONTRACT_MODE = 'v2'
```

所有模式完整收集同一后端入口，只排除 live_model；禁止把 V2 限制为两个集成文件，或通过全局 fixture 强制 legacy 使环境矩阵失效。明确测试历史 legacy 的用例可局部绑定 legacy，但必须标注其目的；默认值测试隔离 env、配置文件和 settings cache，单独验证代码默认 legacy，而生产回放断言 operation 实际绑定所选模式。

```powershell
foreach ($mode in @('legacy', 'shadow', 'v2')) {
    $env:REPORT_READER_CONTRACT_MODE = $mode
    $collectionTemp = Join-Path $gateRoot ($mode + '-collection-' + [guid]::NewGuid().ToString('N'))
    & apps/api/.venv/Scripts/python.exe -m pytest --collect-only -q -m 'not live_model' -p no:cacheprovider --basetemp $collectionTemp *> (Join-Path $gateRoot ($mode + '-collection.log'))
    if ($LASTEXITCODE -ne 0) { throw "$mode collection failed" }
    $modeTemp = Join-Path $gateRoot ($mode + '-full-' + [guid]::NewGuid().ToString('N'))
    $junitPath = Join-Path $gateRoot ($mode + '-junit.xml')
    & apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m 'not live_model' -p no:cacheprovider --basetemp $modeTemp --junitxml $junitPath *> (Join-Path $gateRoot ($mode + '-full.log'))
    $pytestExit = $LASTEXITCODE
    if (-not (Test-Path -LiteralPath $junitPath)) { throw "$mode missing test results" }
    [xml]$resultXml = Get-Content -LiteralPath $junitPath -Raw
    $caseCount = @($resultXml.SelectNodes('//testcase')).Count
    $nonSkipped = @($resultXml.SelectNodes('//testcase[not(skipped)]')).Count
    if ($pytestExit -ne 0 -or $caseCount -eq 0 -or $nonSkipped -eq 0) { throw "$mode gate failed or empty" }
}
$caseTemp = Join-Path $gateRoot ('smoke-script-' + [guid]::NewGuid().ToString('N'))
& apps/api/.venv/Scripts/python.exe -m pytest scripts/test_smoke_live_image_framework.py -q -ra -m 'not live_model' -p no:cacheprovider --basetemp $caseTemp --junitxml (Join-Path $gateRoot 'smoke-junit.xml')
if ($LASTEXITCODE -ne 0) { throw 'smoke script gate failed' }
```

脚本非零即停，修复后运行尚未完成的模式；交付记录必须三态齐全。进一步把 collection/JUnit 的 node IDs 与 fixture manifest、替身处置清单逐项比对，确认每个目标正反例实际执行。caseCount>0 只是最低防空跑条件，不能替代覆盖检查；任意目标被 skip/xfail 就不能标该目标验收通过。三态数量不同要列出具体 node 与原因。

### 4.2 前端与真实验收

前端目录 `apps/web`：

```powershell
npm.cmd run test:contracts
npm.cmd run test:unit -- --pool=threads --maxWorkers=2 --no-file-parallelism
npm.cmd run lint
npm.cmd run build
```

每条命令单独检查退出码并留存实际计数。受限环境使 build 启动子进程失败时，可用 `npm.cmd exec --offline -- tsc -b` 做已安装工具的类型检查诊断，禁止因此将 build 标绿。记录“typecheck 通过、build 环境阻塞”，在允许构建的环境补跑 build 后才满足前端门禁；不静默下载依赖或更改安全限制。

T10A 的真实验收使用有效 v2 配置并核对 operation 持久模式、schema 和 prompt/validator 版本；新建和恢复均必须走生产 stages+真实 validator。legacy/shadow 的全量离线兼容结果单列。已有脚本入口保持如下，新 session 参数在 T9 实现后同步帮助文档：

```powershell
apps/api/.venv/Scripts/python.exe scripts/smoke_live_image_framework.py
apps/api/.venv/Scripts/python.exe scripts/smoke_live_image_framework.py --task-id <已核实并获准恢复的任务ID>
```

### 4.3 问题账本、fixture 与重启续记

这是工程问题记录，不新增产品任务状态真相源。产品状态仍由现有 SQLite/lease/interrupt/checkpoint 决定。

| 位置（实施时创建） | 内容与持久规则 |
|---|---|
| `docs/maintenance/smoke-remediation/issues.json` | 可入库的脱敏问题主表；schema_version、issue_id、module、confidence、status、first_seen、evidence_refs、fixture_case_ids、test_node_ids、owner_task、last_verification_ref；状态含 open/fixed_unverified/verified/deferred，不填原始供应商响应 |
| `apps/api/mo_api/tests/fixtures/reader_report_live_regressions/manifest.json` | case_id→issue_id→fixture 路径/hash→正反预期→精确 pytest node IDs→reader modes→active_failure/fixed_regression/hypothesis；多 case 可对应一个问题 |
| `output/smoke-remediation/<smoke_session_id>/events.jsonl` | 本地不入库，append-only；event_id/seq、task/operation/stage/section、input/issue fingerprints、request_state、attempt、action、结果、时间、代码版本；每条 flush，禁止存 key/原始认证命令 |
| 同目录 `session.json` | events 的可重建投影：schema_version、session_id、task_id、last_seq、已处理 interrupt IDs、累计恢复次数、有效进展、引用的后端 ledger 位置。临时文件写完后原子替换 |
| `docs/context/MO_Process.md` | 每次实施及实际验证摘要，引用 issue_id、fixture manifest、输出摘要；不将过程写回原调查结论 |

续记流程：显式恢复同一 session_id→读取 JSONL 验证递增 seq/event_id 幂等→只恢复尾部完整行并登记截断事实→重建 session 投影→查询后端持久 operation/interrupt/budget 对账→确认无未决差异后继续。中部损坏、任务不匹配或未知付费结果时停止自动恢复，不新建 session 来清零额度。后端调用预算为权威，session 只记录脚本驱动次数。

T0 初始化问题主表与 fixture 关系；T5 产出稳定 failure/issue fingerprints；T9A 接入实际 JSONL/续记；T10 按 issue_id 闭环。每个“已修复”必须有本次 test node 结果及对应输入，不只更新状态字符串。

### 4.4 脏工作区与提交白名单

- T0 保存本轮相关文件的 unstaged/staged 基线清单及 diff 摘要到本地 output，先区分用户已有修改、本轮修改和已有暂存；不 reset、stash、checkout 或清理用户内容。
- 每个切片列出**具体文件**白名单；禁止 `git add .`、`git add -A`、宽目录暂存或 `git commit -a`。runtime、`apps/api/runtime`、output、`.env` 即使已跟踪也不能进入本轮提交。
- 新建且仅属于本轮的文件可 `git add -- <逐个文件>`；包含既有修改的文件使用逐 hunk 暂存并审查。不能安全分离时保留工作区、交付差异说明，不能为了“独立提交”回滚或夹带他人改动。
- 提交前核对 `git diff --cached --name-status`、`git diff --cached --check` 和完整 staged diff，集合必须等于本切片获准暂存文件/片段。若已有他人 staged 修改，不直接普通 commit 把它们一并提交；先隔离本轮索引/切片或暂缓提交并说明。
- 提交后再比对工作区基线，确认用户原修改仍在；不把运行过程中变动的 WAL/SHM 视为需要顺手提交的依赖。

## 5. 最终验收清单

| 层次 | 必须满足 |
|---|---|
| 审批 | 候选确认、批准计划、显式执行；范围/费用/长期任务符合批准，unknown 不自动重发 |
| 摄取 | 精确三仓集合，快照/卡片/索引可追溯，索引可查询或缺口明确且不冒充完整目标 |
| 研究 | 比较覆盖三仓同一轴，关键结论有来源，无 run log 不声称复现 |
| 写作 | 八章符合研究用途，中文叙述可读，稳定句子身份及精确支持，提案与结果分明 |
| 校验 | 当前候选无 critical；历史 critical 有解决证明；数值含单位/条件；最终评审 fingerprint 精确匹配 |
| 持久化 | 追加至少一个合格 snapshot，reader_ready 与结论上限真实；GET 不生成；重放不重复版本 |
| 恢复 | 一次成功恢复+一次受控重启路径，成功阶段不重付费、第二次失败可重新等待、无 context 丢失 |
| 审阅导出 | 正式审阅/确认与导出按授权完成；输出和对应快照版本、证据索引一致 |
| 观测 | 调用/重试/费用或 token 统计来源清楚；重复问题有终止理由；脚本重启不清空额度 |

一次成功只证明该次任务。建议把 fresh+resume 作为本轮最低真实门槛，再按明确预算积累稳定性样本；不以两次样本宣称任意仓库和供应商都可靠。

## 6. 迁移、回退和不在本轮的范围

- 迁移先在隔离数据副本做，新增列保持旧版本读取；新增 DTO 有显式版本，旧快照永不回写。历史不完整阶段缺少验收信息不能自动标 accepted。
- 逐切片部署；若新写作契约出现回归，可暂停该契约的新 operation，继续读取历史报告。不能将进行中的 V2 操作静默退到 legacy 获得较松门禁。
- 未知模型结果需要保留并人工/供应商对账，不能靠回退清除 ledger。新的付费尝试由真实批准控制。
- 不将“迁移到 Redis/Postgres/Celery”“全局模型替换”“GPU/远程 embedding”“并行摄取所有仓库”作为本轮必要修复；现有证据不支持这些是直接根因。
- 本计划完成后再决定大仓性能专项、依赖锁定及历史 runtime 清理；这些各自保留独立验收范围。

## 7. 计划自检记录

- 覆盖：摄取协议/索引/完整性→T7；论文资料/编码→T8；支持/数值/章节→T1/T2；格式/绑定/编辑→T3；历史与最终门禁→T4；缓存/错误/计费→T5；审批/恢复→T6；观测/烟测/导出→T9/T10。
- 复用：SupportCatalog、ChapterSupportPlan、AllowedNumericObservation、lease/interrupt/checkpoint 和发布事务均已有代码；计划补齐并拆分职责，未列为从零重建。
- 风险：跨语言判断、索引底层损坏原因、大仓 Git 具体失败仍需独立证据；不得以设计建议冒充已确认根因。
- 实施边界：本次只读核对与文档交付，没有执行上述开发步骤，也没有启动真实模型测试。
