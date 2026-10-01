# 三仓真实烟测：模块归因与框架优化方案

日期：2026-09-26。性质：依据本地实测记录、持久化阶段输出及当前工作区代码完成的调查与设计建议；不是新一轮真实测试验收。

> R2 审查补充：明确 V1/V2 双 packet builder 的能力断点、三态模式与既有计划归属，补测试替身清单和证据复核深度。本次修订只复核源码、配置模式单项和指定安全日志，未重新打开业务库或运行测试。下文运行计数保持原调查轮的时间边界；实施记录统一进入 MO_Process。

## 1. 结论与证据边界

**问题同时涉及摄取、执行恢复和报告流水线；最近一轮的直接阻塞已经集中到报告写作与校验。存在结构性问题，单纯增加超时、换小仓库、换模型或继续批准重试不足以解决。**

目前最主要的结构性问题是：

1. **具体断点是两套 packet builder 并存且能力不对称**：`reader_report_evidence.SectionEvidencePacketBuilder.build()` 经 `_numeric_observations` 抽取数值、单位和条件；`report_chapter_support.build_section_packet()` 却将同类字段固定为空。流水线先构建两套包，再按模式选写作包，旧版校验仍消费另一套包；身份、用途、数值与语义因此可能不一致。
2. 研究产物“有数据”不等于章节“有可用支持”；预检主要检查支持类型，未充分检查研究问题、三仓同维度比较及实验设计的完整性。
3. 全章 JSON 同时携带正文、位置、句型和锚点，修订又采用位置绑定，容易出现正文与标注不同步；局部修复仍要求模型返回整章。
4. 当前候选、历史草稿、编辑审计和最终发布门禁混在一次验证中，修复后的正文仍可能被旧稿错误阻断。
5. 恢复与缓存已有持久化基础，但“响应已返回”“阶段已完成”“内容已验收”区分不足；相同缺陷会被缓存或重复调用放大。
6. 真实组合路径的测试不足：生产图恢复、真实校验器与模型格式失败之间的组合，没有被局部通过充分覆盖。

这里的“根治”应定义为：统一契约、明确责任边界、保证失败可定位且有界、恢复不重复副作用、成功有完整证据。不能保证外部模型永远返回合法内容，也不能把证据不足强行变成成功报告。

### 1.1 调查轮状态：2026-09-26 已只读核对，R2 不重新查库

任务 `b56d6c99ad3c4c8b98158758901df50c`，话题“机器学习的图像识别框架”，选定 Keras、Detectron2、CVNets。

| 项目 | 2026-09-26 核对结果 |
|---|---|
| 任务状态 | `WAITING_USER_APPROVAL` |
| 摄取与比较 | 3 张 RepoCard、1 份三仓比较；摄取、代码理解、资料研究、静态复现评估、比较节点已有完成记录 |
| 报告草稿 | 八章初稿、支持门禁、教学审阅、约束编辑及编辑后章节重写均已越过 |
| 最后一次确定性校验 | 33 条问题，26 条 blocking、7 条非 blocking；时间为 2026-09-25 14:11:32 UTC，即北京时间 22:11:32 |
| 最新停点 | `section_final_validation_regeneration / experiment_plan`；连续 3 次阶段记录为 `needs_review`，安全日志均为重复 JSON 对象键 |
| 其他定向修复 | 本轮最终修复选择 7 章，其中 6 章已有 completed 记录；尚未运行修复后的整体验证 |
| 最后失败时间 | 2026-09-25 14:24:45 UTC，即北京时间 22:24:45 |
| 发布成果 | `report_snapshots` 为 0；没有可据此确认或导出的最终报告 |

“代码理解节点完成”不自动证明各仓库每项检索均健康；`index_unavailable` 的降级记录也不能当成已获得代码级证据。三仓建卡成功不能替代索引质量和研究结论质量验收。

本轮另核对三仓摄取记录：snapshot/index/card/publish 均为 completed 且有发布指针，但 ingest/select/split/embed 子阶段仍为 pending。不能据此断言这些工作没有发生；它说明子阶段记账与成果状态尚未形成统一的可解释语义，烟测不能只数 completed/pending 就推断整链健康。

### 1.2 证据索引

| 编号 | 来源 | 复核深度与结论边界 |
|---|---|---|
| E1 | [摄取并发状态调查](2026-09-24-repo-ingest-concurrent-state-investigation.md) | 调查轮阅读记录并核对路由修复代码；原双写/checkpoint 证据引用历史调查，本轮未再打开旧 checkpoint 重演 |
| E2 | [SSE 根因复核](../superpowers/plans/2026-09-24-task-sse-pool-recovery.md) | 阅读后续调用栈/隔离探针记录并核对已修入口；未重新跑 ASGI 性能探针，取代早期索引阻塞推断 |
| E3 | [首次三仓真实烟测](2026-09-25-live-three-repo-smoke-investigation.md) | 阅读当次失败记录；具体大仓 Git 原因仍未知，不把 unknown 推导为确定超时 |
| E4 | [小仓与报告恢复连续调查](2026-09-25-small-repo-report-recovery-investigation.md) | 阅读连续调查并核对当前关键代码；Chroma 底层损坏和语义告警真伪仍待专门验证 |
| E5 | 本地 `runtime/mo.db`，只读连接 | 2026-09-26 原调查轮直接查询六任务状态/计数，读取 b56 阶段 structured_output 分类统计、比较 repo_urls、三仓 stages 与发布指针；不是只读旧汇总。未读取整库或重新测试索引。R2 引用此快照，不重新查库 |
| E6 | 本地 `output/three-repo-api-final-repair.err.log` | 原调查筛查失败行；R2 再次读取完整 7 行，第 5–7 行三次重复 JSON 键均为 GENERATION_INTERNAL_ERROR；未读取供应商原始响应 |
| E7 | 本地 `output/smoke-live-image-framework-1790345862.log` | 运行日志索引，沿用前轮跟踪背景；R2 未逐行重读，不单独用于确认当前终态。脚本停止后的最终失败以 E5/E6 为依据 |
| E8 | 下文列出的生产代码入口 | 原调查与 R2 直接只读核对 builder、最终校验、修订、模式、缓存及测试 AST；代码机制证据，不等同运行通过 |

原始运行日志、业务库、检查点不入库。历史测试数字只对应历史版本；本轮没有运行业务回归或付费模型。

### 1.3 六次代表性实测的归因

以下计数在 2026-09-26 原调查轮直接查询；R2 未刷新。失败原因由对应调查记录与阶段日志确认。

| 任务 ID | 卡片 / 比较 / 快照 | 状态 | 主要停点 |
|---|---:|---|---|
| `2b3f06027bd348d8967d8ca18c6be67d` | 1 / 0 / 0 | FAILED | 两大仓摄取未知；网络研究编码异常；恢复缺 ExecuteContext |
| `d6d5388519d9424298715db7323b7b92` | 3 / 1 / 0 | FAILED | 报告再次失败时旧 resume_pending 未正确交接 |
| `5ab96aa34386405dbff2b89210b6e67c` | 3 / 0 / 0 | FAILED | Chroma 查询 `Error finding id` 未被边界处理 |
| `1dc9aa8e59bf454daeaa9851cddc87ed` | 3 / 1 / 0 | FAILED | 第二次中断消费旧 resume，report_writer 提前结束，无快照 |
| `1a2442b50f6e431e8e3a7827990df7a5` | 3 / 1 / 0 | WAITING_USER_APPROVAL | 八章写完但 V2 支持门禁有 72 条阻断，部分章无支持 |
| `b56d6c99ad3c4c8b98158758901df50c` | 3 / 1 / 0 | WAITING_USER_APPROVAL | 越过前述停点，最终验证阻断；实验计划最终重写连续 JSON 格式失败 |

## 2. 按模块定位问题

状态含义：**已证实**有日志/数据/代码直接证据；**待核实**尚不能确定底层原因。所谓“已有局部修复”指当前工作区，不能等同发布验收。

| 模块与具体环节 | 问题、性质及证据 | 当前边界与优化方向 |
|---|---|---|
| 摄取：clone/worker 结果协议 | TensorFlow、PyTorch 只有 clone 阶段和 `INGEST_RESULT_UNKNOWN`。已证实诊断不足；具体超时、网络或 Git 失败原因待核实（E3） | 已调整克隆超时，不能据此声称两仓已修好。分阶段安全错误码、退出原因、耗时及结果完整性需补齐 |
| 摄取：图路由 | 自跳转 `Command` 与固定后继同时执行，摄取和代码理解并发写 `evidence_items`（E1） | 当前已有互斥路由及异常收尾修复。保留生产图组合回归；损坏旧检查点不会自动被新代码修复 |
| 摄取：索引查询与发布 | 已发布卡片之后出现 Chroma `Error finding id`（E4） | 当前转换为 `REPO_INDEX_QUERY_FAILED/index_unavailable`，只是受控降级；索引损坏或版本/存储原因仍未确定 |
| 摄取→比较：完整性边界 | 初次 1/3 成功仍向后执行，对比因不足 2 仓跳过（E3） | 通用任务的部分报告可能合理；显式三仓对比应先满足批准范围，缺仓要 replan/有限报告决定，不能默默完成原目标 |
| 资料研究：适配器输出 | Windows GBK 控制台不能输出流式文本，异常引起重新研究（E3） | UTF-8 启动后越过；应在 adapter 内隔离日志编码，日志失败不应触发重复付费。抓取 0 页是另一项证据质量缺口 |
| 工作台：SSE/会话寿命 | 长流持有数据库连接，连接池耗尽，同步等待阻塞请求；前端不稳定依赖增加重订阅（E2） | 当前已有短 Session、稳定订阅、退避测试。不应据旧报告直接迁移数据库或重写 embedding 架构 |
| 执行：报告恢复入口 | 未注册 ExecuteContext；审批记录、checkpoint、中断身份在多次失败后不一致（E3/E4） | 已补上下文和交接。应统一正常执行/恢复/启动对账入口及持久不变量，补所有崩溃窗口 |
| 报告：artifact→支持目录 | 有 24 个带证据的比较评分，但 METHOD_ASSESSMENT 未投影 ReportClaim；缺 run log 未形成 gap（E4） | 已补 inference/gap，解决部分零支持。仍须验证所有六类产物的内容到支持用途映射 |
| 报告：章节预检与证据包 | `_REQUIREMENTS` 对问题章只要求 scope；V1 builder 有 `_numeric_observations`，V2 builder 把同类字段固定为空；bounded 可以含零支持要求（E8） | 双 builder 的能力不对称是数值断点；V2 模式以 V2 包为权威，复用 V1 已有提取规则，两者不能各自演化数值规则。另补研究问题/比较轴/实验字段要求 |
| 报告：正文结构输出 | 初稿空绑定、重写漏 1 个必需段落绑定、重复 JSON 键（E4/E6） | 部分绑定修复已越过真实停点；整章结构仍易失配。正文单元与支持引用应统一，服务端生成哈希和投影 |
| 报告：句型与证据用途 | 初始目录未传 kind/allowed_uses，建议/局限误绑事实支持；曾把待检验假设写成已优于基线（E4） | 提示与局部门禁已加强；不能让通用 CLAIM 的自动映射掩盖正文实际语义，明确句型必须可验证 |
| 报告：最终身份校验 | V2 写作 support_id、兼容 claim_id 与 V1 最终解析不一致；72 条身份阻断经两轮对齐归零（E4/E5） | 证实是跨模块契约缺陷。当前补丁仍保留双包、双模型；需要在入口规范化、全过程同一解析器 |
| 报告：语义与数值校验 | 最新 14 条词面来源覆盖、9 条数值上下文告警；词面算法跨语言不足，V2 数值补丁只比数字是否出现（E5/E8） | 不应把全部告警当误报，也不能以数字相同替代指标/单位/对象/条件相同。逐句标注后校准，保留真实 grounding |
| 报告：编辑与修复 | 位置下标易漂移；有界编辑保留旧锚点；最终重写只变 edited，validator 仍阻断 drafts 的历史问题（E8） | 采用稳定句子 ID、正文与绑定原子修订；历史问题作为审计，当前候选独立判断发布，并证明旧 critical 已被解决 |
| 报告：缓存、预算和可观测性 | 事件历史曾改变大纲缓存；无效草稿被重复复用；历史成功尝试累加使进度 111%；JSON 格式错误被归 `GENERATION_INTERNAL_ERROR`（E4/E6） | 已修部分键与进度；需统一失败分类、依赖指纹、内容验收状态及跨恢复累计调用预算 |
| 烟测：驱动与成功判据 | 启动健康探测无等待循环；新事件/状态变化均算进展；最多 6 次恢复是每次脚本运行计数；成功仅检查终态、三卡与版本存在（E8） | 补持久会话与语义进展、相同问题指纹熔断；比较三仓覆盖、快照门禁、版本证据与审阅/导出都需验收 |

关键入口（相对仓库根）：

- 摄取：`apps/api/mo_api/adapters/repo_ingest/{gitingest_adapter,worker,worker_client}.py`、`services/repo_ingest_service.py`、`storage/{repo_ingest_repository,vector_store}.py`、`workflows/{execute_graph,nodes/repo_ingest,nodes/code_understanding}.py`。
- 恢复与可用性：`services/{execution_service,report_recovery_service,event_bus}.py`、`workflows/{execute_context,nodes/report_writer}.py`、`routers/events.py`、`apps/web/src/features/workflow/WorkflowView.tsx`。
- 报告：`services/{artifact_builders,report_support_catalog,report_chapter_support,report_support_policy,report_support_compatibility,reader_report_llm,reader_report_pipeline,reader_report_validation,report_generation_failure,report_progress}.py`。

## 3. 报告具体坏在哪些章节

这里是科研调研报告写作流水线，不是另一个独立的“论文撰写模块”。论文/网络资料搜集属于上游 `paper_research`，八章叙事属于下游 `reader_report_*`。

| 章节 key | 实际问题 | 需要修复的责任模块 |
|---|---|---|
| `conclusion` 结论 | 早期只有范围约束可用；后来直接带入静态评分，来源范围与数值被阻断 | artifact 支持投影、结论证据选择、数字语义、最终 grounding |
| `problem_framing` 问题定义 | 正文重心落在“120 分钟”“需要确认”等执行约束，研究问题表达不足；数值告警 | ResearchBrief→chapter requirement、范围约束与研究内容的分离 |
| `research_landscape` 研究版图 | 较多仓库说明/评分，来源覆盖告警；方法家族与关系综合不足 | 资料检索质量、ResearchLandscape、跨来源综合与语义评审 |
| `method_comparison` 方法对比 | 曾 0 条支持、0 个绑定；当前样本混用 Keras 技术路线、Detectron2 文档、CVNets 复现评分，不能构成同轴比较 | MethodAssessment→支持投影、三仓同维度矩阵、比较正文组织 |
| `gaps_and_contradictions` 缺口与冲突 | 缺 run log 未成为显式 gap，曾 0 支持 | EvidenceMap 完整性、缺口类型和可写性预检；最新最终修复未将其列为目标 |
| `experiment_plan` 实验计划 | 提案写成已完成/已胜出；漏必需句绑定；中文稿含整段英文原文；最新整章重写连续重复 JSON 键 | proposal 语义、句子数据结构、局部修复接口、输出解析及错误分类 |
| `decision_path` 决策路径 | 引用评分/仓库规模做建议；有界修订曾遗漏授权位置；最终仍有未解决 critical grounding | 决策条件的 evidence 约束、正文与锚点同步修改、问题解决证明 |
| `limitations_and_references` 局限与引用 | 局限句引用类型错误；原始评分标签进入正文；来源范围与数值告警 | gap/source_attribution 选择、参考文献结构化投影、语义与语言审查 |

上述质量观察来自阶段草稿，不能把局部草稿当成已发布成果。也不能通过删除必须的比较、实验计划或限制内容来获得“全链通过”。

### 3.1 错误数下降代表什么

| 确定性校验时间（UTC） | 全部 / blocking | 已证实的变化 |
|---|---:|---|
| 09-25 13:51:09 | 109 / 102 | 72 身份问题 + 14 来源范围 + 13 数值 + 1 语言 + 2 grounding；另 7 教学警告 |
| 09-25 14:02:19 | 67 / 60 | 对齐 V2 支持后，身份问题剩 30 |
| 09-25 14:06:14 | 37 / 30 | 唯一 claim 别名规范化后，身份问题归零 |
| 09-25 14:11:32 | 33 / 26 | 数字出现性补丁减少 4 条数值告警，其余不变 |

这些是**问题记录数，不是相互独立的 bug 数**。最新 14 条来源范围告警实际是同 7 个位置分别在 `drafts` 与 `edited_drafts` 各报一次。最终 grounding 的 2 条聚合阻断背后，最近评审有 43 条 supported、18 条 unsupported binding assessments，状态 `needs_revision`。

身份误报归零有真实运行证据；跨语言语义的 14 条不能据此全部判为误报。数值出现性补丁也没有证明指标语义正确。新增加的最终修复尚未完成实验计划，因而没有修复后的整体验证结果。

审查边界澄清：109→67→37→33 的减少不能只归因于重复计数或“别名不唯一”。原调查中前 72 条身份问题来自契约/解析不一致，其中第二轮残留 30 条是合法唯一 claim 别名未被识别；真正的别名碰撞仍必须拒绝。14 条旧稿/编辑稿重复属于后续来源范围告警，二者是不同问题。当前身份误报已归零，应作为历史回归而非待修数量；T1 要验证新的全入口一致性、缺包回落及预检问题。

## 4. 结构性原因与选择

### 4.1 现有架构值得保留的部分

已有 LangGraph + SQLite lease/interrupt/checkpoint、六类 ResearchArtifact、SupportCatalog、ChapterSupportPlan、句子绑定、阶段缓存、预算表、追加快照及只读 GET。摄取也已有 worker、快照、候选索引、计数/ID 校验及卡片/发布指针事务。

因此不建议重建 M13/M14、不建议为这次失败新增另一套任务框架、消息队列或数据库。问题主要是现有部件之间的契约没有接完整、验收边界没有分清，以及修复流程不断叠加。

| 选择 | 收益 | 局限 | 结论 |
|---|---|---|---|
| 继续加提示词、整章重试、延长等待 | 可能快速越过单次输出问题 | 不修复双契约、历史阻断、缺证据、重复计费风险 | 仅作有界临时措施 |
| 在现有架构上统一契约和阶段责任 | 可分切片验证、保留现有成果与审批、直接覆盖已证实根因 | 需要迁移兼容与生产组合回归 | **推荐** |
| 全量换工作流/数据库/模型供应商 | 可能改变部分性能或输出表现 | 缺乏证明其必要的证据，迁移面大；语义契约问题仍在 | 本轮不采用 |

### 4.2 目标数据流

```mermaid
flowchart TD
    A[批准的研究范围和比较对象] --> B[摄取快照和可查询索引]
    B --> C[代码 论文 网络证据]
    C --> D[六类研究产物及显式缺口]
    D --> E[统一冻结支持目录和章节可写性预检]
    E -->|缺关键证据| R[补研究或审批有限报告]
    E -->|可写| F[带支持引用的章节单元]
    F --> G[章节结构 用途 数值门禁]
    G --> H[语义与可读性评审]
    H -->|可局部修复| I[正文与支持原子修订]
    I --> G
    H -->|候选合格| J[仅对当前候选作最终验收]
    J --> K[追加快照 用户审阅 导出]
    L[持久执行 恢复 预算 问题记录] -.-> B
    L -.-> F
    L -.-> I
    L -.-> K
```

这是一份职责图，不新增产品绕行路径。长任务、付费阶段和范围变更继续受原批准边界约束。

## 5. 详细优化方案

### 5.1 仓库摄取：补齐故障和成果契约

1. **保留进程隔离与串行摄取路由。**现有 gitingest 超时适配会修改导入函数和环境变量，应限定在 worker 内；不用把全局 monkeypatch 并发扩散到 API。为已安装上游版本保留契约测试。
2. **统一分阶段失败结果。**worker 返回 stage、safe_code、request/attempt ID、elapsed、exit reason、是否存在完整快照。区分 clone timeout、transport、权限、输出过大、进程终止、结果缺失。公开摘要脱敏，受限本地诊断可保存安全 stderr 摘要，禁止保存认证头和原始命令行。
3. **统一超时层级。**克隆、worker 总时长、索引预算、任务预算分别定义，避免 clone 最大 600 秒却被默认 180 秒 worker 提前杀死；实际有效上限在进度中可解释。增加已批准额度后才扩大任务工作量。
4. **在现有候选发布上增加读取健康检查。**已有 ID/计数校验继续保留；增加指定 generation 的读回与最小检索检查，记录 embedding/chunker/manifest 指纹。SQLite 发布指针切换必须可对账，不能声称它与 Chroma 是同一个原子事务。
5. **损坏索引走受控重建。**先记录缺口，保留快照/证据/旧索引，用新候选 generation 验证后切换。是否需要外部模型/下载/长任务按原权限处理。不能因为 catch 了异常就标为检索成功。
6. **三仓目标完整性门禁。**进入比较前检查批准对象集合；缺仓时要求补摄取或明确改变范围。小仓黄金任务与大仓容量任务分别验收。

### 5.2 证据编译：让预检真正决定“能写什么”

扩展现有 `artifact_builders`、`report_support_catalog`、`report_chapter_support`，不新增并行的事实来源：

**权威与复用边界：** V2 写作/修订/校验的唯一 packet 权威是 `report_chapter_support.build_section_packet()`；V1 `reader_report_evidence.SectionEvidencePacketBuilder` 继续服务 legacy 与 shadow 的 legacy 输出。把已有 `_numeric_observations` 提为该既有模块的公共 `extract_numeric_observations`，继续复用 `iter_numeric_mentions`、`_numeric_context`，两 builder 委托同一规则。数值事实只存现有 `AllowedNumericObservation`；V2 仅增加按指纹引用的用途/支持关联，不新增独立数值事实模型或第三条解析路径。相同已选来源须产出相同数值上下文，V2 再按冻结支持约束可引用范围。

- 每类产物建立字段到 support kind、allowed_uses、evidence/plan provenance 的映射表；coverage gap 是受限观察，不是不存在研究成果的证明。
- `ChapterRequirement` 同时表达研究内容要求和证据要求。例如方法比较要求三仓在同一比较轴上都有值或显式 unknown；问题章必须包含研究问题/对象/评价标准，执行时限只属于范围信息。
- 实验计划须明确假设、baseline、数据/划分、指标、资源、变量/消融与证伪条件；无证据处写待验证计划，不能伪装实验结果。
- bounded 的含义变为“有完整且诚实的可写范围”，不是“没有支持也试写八章”。关键目标无法满足时回研究/replan；已有批准范围内的不足结论可使用合法 gap/scope，结论上限保持 insufficient/conditional。
- 预检应在付费大纲/正文前发现不可写要求；任何范围缩减必须沿现有用户决定入口。
- V2 包应实际填充现有 `AllowedNumericObservation`，补 support 与观察的精确关联。静态评分、论文报告指标、真实运行指标、计划目标值明确区分，不能混用。

### 5.3 正文与绑定：使用一个规范表示

以已有 `NarrativeSectionDraftV2` / `SentenceBindingV2` 演进为内部规范表示：

- 一次 operation 固定 reader contract。历史 claim 别名仅在兼容入口解析；若别名不唯一，直接报告冲突。新 V2 内部只保存规范 support_id。
- 章节单元包含稳定 unit ID、正文、显式用途、support IDs；服务端计算句子位置、内容哈希、章节指纹。不要同时要求模型维护两份全文及一套脆弱的位置索引。
- “结构标题”“教学解释”“来源陈述”“推断”“实验提案”按内容约束区分，不能因为缺绑定就把实质主张降成 structural。
- 句子修订提交 expected base fingerprint、unit ID、replacement text、replacement support IDs；验证后正文与绑定一起替换。风格编辑冻结支持，证据修复只可从本章批准目录重选支持；新增研究来源回到研究链路。
- 对重复 JSON 键严格拒绝，不能直接取最后一个值。格式修复最多一次且受共享预算约束；仍失败保留响应状态和安全诊断并暂停，不连环整章再写。
- 可选内容删除只删除被判定无支持的具体单元，并重新检查章节必需内容；禁止整字段误删合法句子来掩盖缺陷。

### 5.4 验证与修复：拆开四类责任

| 层次 | 负责事项 | 失败后的动作 |
|---|---|---|
| 结构和身份 | schema、完整绑定、任务/计划/证据 hash、支持用途、别名唯一性 | 局部格式/绑定修复；真正冲突直接阻断 |
| 数值和确定事实 | 值、单位、指标、对象、版本、实验条件、数据来源类型 | 更正引用/表达；缺来源回研究或省略非必需数字 |
| 语义 grounding | 中文改写是否被英文来源支持，是否夸大、错主体、混事实与计划 | 有界正文+绑定修订；证据不足进入 replan/bounded 决定 |
| 发布验收 | 当前完整候选符合章节要求，critical 已解决，精确 fingerprint 的最终评审通过 | 通过才追加 snapshot |

词面覆盖适合作为可解释的线索，不能独自把合法翻译判为有证据或无证据。先为真实失败句做人工支持标注，再校准；如果词面判断降为风险信号，必须由绑定到精确来源和当前正文的语义评审承接，不能删除门禁后直接发布。否定、主体、指标、条件变化应有反例。

**历史审计与发布校验分离：**旧稿仍保留原错误和 revision lineage；最终门禁只对当前候选判定内容质量，并要求每个历史 critical 有 `issue fingerprint → 修订 → 当前复核` 的解决证明。不能简单忽略 drafts 参数而丢失编辑越权/篡改检测。

修复规划器按问题类型选择：绑定修复、正文改写、支持重选、补研究、用户决策。相同输入/策略/问题指纹没有变化时禁止继续有偿重试；变更了正文、证据或修复策略且仍在批准预算内才可能产生下一次调用。

### 5.5 阶段缓存、预算及恢复

- 阶段记录保留现有 completed 等执行状态，另外记录内容验收结果，避免把“调用完成但结果有 blockers”当作可发布成果；审阅阶段完成并返回 needs_revision 本身可以缓存，但只能用于修复规划。
- 缓存身份来自实际消费的研究输入、支持内容指纹、schema/policy/validator/prompt、recipe 和非敏感 profile 配置摘要；不能只 hash route 名或 profile ID。事件、进度与审批时间不进入研究内容键。
- 将逻辑阶段与真实 transport 尝试分开记账，涵盖网关 retry、空回复重试、schema 修复和 grounding 修复。当前阶段预留额度已有实现，但不能仅以 stage 行数代替供应商调用数。
- 已返回但格式非法是 `response_recorded + MODEL_OUTPUT_CONTRACT_INVALID`；请求结果未知是 `MODEL_OUTCOME_UNKNOWN`。后者不得因为换 prompt/version 或恢复 operation 就自动重发。
- 正常 execute、批准后恢复、启动对账共享执行上下文构建和清理规则。SQLite 控制记录与 checkpoint 用 intent+reconciliation 对账，保留原状态机；批准仍不自动执行。
- 连续新中断交接、第二次失败、进程退出、快照已写但节点未结束都要幂等。跨恢复累计预算与已接受产物不因脚本重启而清零。

### 5.6 烟测和观测

- 保持同话题及 Keras/Detectron2/CVNets；记录 canonical URL 和本次实际 revision，支持固定 revision 的离线/可复现实验。
- 启动时健康检查也走有界等待；长时间跟踪与产品任务资源额度分开。建议保留 90 分钟无实质进展、60 分钟连续 API 故障阈值，并增加跨恢复统一额度；延长额度要形成明确批准记录。
- 实质进展是新仓库成果、完成的唯一章节、减少/解决的问题或新的可用证据，不是 retry 事件和状态来回切换。
- 问题记录包含 task/plan/stage/section、input hash、失败类别、attempt、request_state、修复动作、结果及代码版本；重启脚本继承同一跟踪会话，避免重置 6 次恢复上限。
- 成功分两层：生成验收要求三仓完整、比较覆盖三仓、快照 reader-ready、无 critical、证据索引可读；完整链路验收还包括用户审阅/确认与合法导出。有限报告单列结论上限，不能冒充完整研究目标已达成。
- API 进度按唯一阶段及内容验收投影；存在未完成修复时不能显示 100%。SSE/查询故障只说明服务不可达，不能替代任务终态。

## 6. 当前补丁与待收敛风险

1. 连续实测已证明部分修复有效：支持投影越过零支持、绑定修复越过漏标注、V2 身份对齐消除 72 条身份阻断。它们应通过回放和组合测试纳入稳定实现。
2. Chroma 异常捕获是降级；数值出现性匹配是临时补丁；CLAIM 用途推导、整可选字段删除、冻结旧锚点的有界编辑需要重新审查，不能直接视为最终设计。
3. `reader_report_prompts.py` 已增加 `build_section_sentence_repair_messages`，另有 `section_sentence_repair.v1.md`，但当前没有生产调用接线。它是未完成实验，不是已实现的句子修复功能。
4. 替身使用是存量模式：R2 AST 核对 `test_reader_report_pipeline.py` 有 19 个 `_PassValidator()` 调用点（18 个直接点、1 个 `_pipeline` 默认工厂），2 个继承类；29 次 `_pipeline()` 调用中 27 次未覆盖 validator，另 2 次使用继承替身。`test_report_support_v2.py` 另有 OnceValidator，并有 20 次同一 helper 调用（19 次默认）；`test_report_support_preflight.py` 还有 1 次默认 helper 调用。完整清单为 47 个具名测试与 1 个工厂（静态引用数，不是执行通过数），处置见[审查处理记录](2026-09-26-smoke-plan-review-resolution.md)。纯编排/幂等测试可保留替身；正文质量、修复后发布、语言/数值/grounding 验收必须补真实 validator，不能把替身返回通过当质量证据。
5. 最近五文件聚焦回归早于最终校验/数值/最终修复补丁；后续只做了部分定向测试。尚无最新全部改动的完整离线回归，更无真实整链通过。

## 7. 优先级与交付

先建立可复现基线和完整问题账本，再统一支持/数值/当前候选门禁，随后改句子修订与有界恢复。报告主链 T10A 只依赖现有摄取/资料的健康前置检查 T7A/T8A；新增摄取治理 T7B、适配加固 T8B 走独立切片，最终 T10B 统一验收。前置检查若失败，具体修复立即提升为 P0；独立排期不表示可以忽略真实阻塞。

三态与默认归属：代码/示例默认 legacy，本机配置 v2，已有 operation 以持久绑定值为准；shadow 保持 legacy 输出，V2 预检/支持差异只作确定性观察，不新增付费调用，不产生 V2 快照。详细矩阵、默认切换边界及 09-23 报告计划/09-22 摄取计划的唯一执行归属见开发计划 §1.1–§1.2。本轮保留默认，不将切换默认与修复任务捆绑。

详细文件、接口、测试、依赖与验收见 [开发计划](../superpowers/plans/2026-09-26-smoke-framework-remediation.md)。本轮仅新增调查、计划和上下文记录；未更改产品行为、未启动新一轮真实调用。
