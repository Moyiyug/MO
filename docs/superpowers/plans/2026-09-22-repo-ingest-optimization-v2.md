# 仓库摄取与代码理解优化开发需求计划

> 2026-09-26 起，D1/D2/D3/D6 里与本次故障直接相关的结果、时限和发布恢复，以及 D4/D10 的正确性验收，归 [smoke remediation ownership](../../maintenance/smoke-remediation/plan-ownership.md)。D5/D7/D8/D9 与性能 A/B 仍由本文维护。本文保留原设计与勾选历史。

> **For agentic workers:** 按 `executing-plans` 技能逐任务实施与检查；任务用复选框跟踪。本文件是待评审开发需求，不是代码执行授权；不得因读取计划自动启动开发、联网验收或付费模型。

**Goal:** 在保留摄取材料、来源与审批语义的前提下，减少不必要的向量计算和失败重试，使仓库调研可恢复、可解释、可测量地提速。

**Architecture:** 保留当前快照、task 内缓存、候选索引及原子发布。在补齐生产控制后，从“整文件按预算筛选并提前向量化”演进为“完整材料的轻量检索 + 证据覆盖约束 + 有界渐进向量化”。索引选择与补充在 `repo_ingest` 内完成，`code_understanding` 读取已发布结果；GET 仍然只读。

**Tech Stack:** Python/asyncio、现有 SQLModel/SQLite/LangGraph、Chroma、已缓存 ONNX MiniLM；轻量词法索引用本机已验证可用的 SQLite FTS5。第一阶段不新增依赖，不更换模型，不使用远端 embedding。

日期：2026-09-22；代码依据 `3c4e710`。对应[实际问题与修复方案](../../maintenance/2026-09-22-repo-ingest-remediation-plan.md)，缺陷编号 R01～R14。原评审为[代码审阅](../../maintenance/2026-09-22-repo-ingest-optimization-review.md)；原计划保留历史身份。本轮交付文档，下面复选框均未完成。

## 1. 全局约束与目标

- 已检查 MO 六份 context；映射 F-003/F-004/F-005/F-009/F-010/F-012/F-020 与 R-001～R-004。
- SQLite lease、interrupt、checkpoint 是执行真相；owner/attempt/plan fencing、付费结果不明需审批、卡片/证据/索引原子发布不得弱化。
- “保留全部材料”指保留本次批准摄取范围内实际取得的正文与证据；不声称已取得被 exclude、体积限制或上游失败挡住的全仓文件。
- 引入 `hybrid-v1` 作为新记录的显式策略；现有 `full`、`tiered` 语义与历史记录可读。既有任务不因部署配置改变而静默换策略。
- 黄金标签只用于评价，不传给生产选择器。用户已确认的必需路径、目标与仓库材料本身可以作为生产输入。
- 不执行被调研仓库的代码；静态 AST/配置/文本解析须限时限尺寸、拒绝路径越界，不导入仓库模块。
- 模型调用仍走 recipe → role → profile。外部 embedding、依赖安装、模型下载、私有访问、长任务和 live lane 必须沿用审批。
- 本计划不解决报告生成问题四，不改 Discovery、Agent 架构或前端状态体系，不清理历史 runtime。

### 1.1 发布目标（均为待验收要求）

| 维度 | 验收门槛 | 说明 |
|---|---|---|
| 冷运行整节点速度 | large 与 mixed-5 相对正确 full/v2 基线 B1，中位时间至少下降 30%，目标 50% | 测从节点进入到全部仓结果持久化；人工审批等待单列 |
| 新构想的额外收益 | hybrid 相对修复后 tiered/v2，索引阶段目标再降 30% | 探索目标，未达到不影响独立保留正确性修复 |
| 小仓回归 | 中位耗时不增加超过 10%；≤2 秒场景另允许 0.2 秒绝对噪声 | 不能用大仓收益掩盖小仓劣化 |
| 关键证据 | 隐藏黄金集合中 must-have 可检索覆盖 100%，关键查询能进入证据包 | “文件还在磁盘”不能算召回通过；旧 tiered 文件选择门禁仍保留 |
| 检索质量 | 相对同材料 B1，Recall@10/nDCG@10 绝对下降均不超过 0.02 | 按仓、语言、目录类别分层；不能只看总体平均 |
| 来源/失败完整性 | 串仓错误 0；输入仓库均有成功、失败或 gap 结果，遗漏 0 | 混合失败不减少成功仓的证据 |
| 恢复有效工作 | 已验证快照不重克隆；已落缓存的唯一文本不重算；已落付费结果不重调 | 候选已验证且未变时不重写整个集合 |
| 资源/控制 | 父子进程合计峰值 RSS ≤4 GiB（本机约 27.8 GiB）；loop lag p95≤200 ms、不得连续阻塞 1 s | UTF-8 预留不等于 RSS；至少测 5 仓 |
| 停止响应 | 停止后不再发新批/新模型请求；计算最多收尾一个已启动批 | 本地小批停止目标 ≤2 s，若做不到需独立可终止进程 |
| 可观测性 | 每仓每阶段耗时、失败分类、预算、缓存/唯一计算量、选择原因持久化 | 重启后可读；公开事件只显示安全摘要 |

### 1.2 基线与历史数字的使用

输入评审附录 C：合成 large 的旧索引路径为 28266 → 5000 块，中位墙钟 570.50 → 100.91 秒，约 −82.3%。每变体仅两次，且 clone/card 是替身、质量门禁失败。该结果支持“减少向量化数量”的方向，**不是当前生产 B1，也不是本计划完成率**。

基线固定为：B0＝旧 `add_chunks` 仅供历史解释；B1＝先修 R01～R06/R08～R11 的 full/v2 串行；C1＝修复后的 tiered/v2 串行；C2＝同策略 inflight=2；C3＝hybrid-v1。可选计算后端另作为 C4，不与选择策略同时变化。

## 2. 对现有实现策略的复盘

| 当前做法 | 应保留的价值 | 需要调整的策略 |
|---|---|---|
| 快照、repo 作用域 ID、显式 embedding 与缓存 | 防跨仓覆盖、可恢复、同文本复用 | 快照句柄贯穿，减少多次 load/save；批内先去重 |
| 每仓一个候选集合，验证后 SQL 原子发布 | 消费者看不到半成品 | 选择清单/词法索引引用一并验证发布；完成候选恢复时直接复用 |
| 按文件选择最多约 5000 块 | 已证明大仓减量潜力 | 不用路径字典序主导；增加类别配额与证据覆盖；按查询需要选片段 |
| 1500 字符、200 重叠、MiniLM 256 token | 与旧索引一致，迁移成本低 | 字符窗可能大幅截断；设计独立 token 窗实验，不把窗口缩小当无损加速 |
| 对全部选中文件先构建密集向量索引 | 实现直观 | 当前消费者仅取每仓少数片段，预计算量与实际需求不匹配 |
| pipeline clone/embed/write/card 四通道 | 可重叠外部等待 | embed hook 实为占位；采用真实阶段、停止检查和容量准入，先不增加 CPU embedding 并发 |
| 超时/超限再调用 lightweight ingest | 有机会取得局部材料 | 对 clone 网络成本往往无效；一次获取、分类重读/重试，共用 deadline |

CPU 近似账本为 `T_embed ≈ 唯一 cache miss 数 / 实测吞吐`，不能简单按总 chunk 数估恢复耗时。固定 256 宽度使长块前向工作接近，但字符数并非真实 token 数；attention、batch、硬件和 padding 都影响计算。不存在“任何切块/批次调整必定无收益”的结论。

## 3. 新构想：证据覆盖驱动的渐进索引

### 3.1 数据流与边界

```mermaid
flowchart TD
  A[批准的仓库与执行预算] --> B[获取一次并保存快照句柄]
  B --> C[全量已摄取材料目录与词法索引]
  C --> D[结构必需项和目标查询候选]
  D --> E[类别配额与初始向量片段]
  E --> F[按唯一文本查缓存并计算缺失]
  F --> G{证据覆盖检查}
  G -->|缺口且额度允许 最多两轮| H[补充相关片段]
  H --> F
  G -->|满足或显式不足| I[验证清单与索引]
  I --> J[原子发布卡片 证据 索引引用]
  J --> K[代码理解读取混合检索结果]
```

扩展发生在当前 repo attempt 的未发布候选内；每轮将选择/缓存/进度持久化。达到覆盖或额度后发布明确的 ready/gap 状态；若缺少强制证据或需要超额，先 interrupt，不用模型置信度绕过。已发布集合保持不可变；改变目标或补充发布需要新 plan/attempt，不能在 GET 隐式扩展。

### 3.2 全量材料的轻量检索层

在任务目录内建立只对应一个快照指纹的 SQLite catalog：文件路径、语言/类别、字节数、内容哈希、片段行号/字符偏移、静态符号/标题、原始证据引用。词法索引覆盖所有已摄取且受支持的文本，较大的 JSON/生成文件也能被显式路径或标识符找到；非文本/未提取材料单列 gap。

采用已有 SQLite FTS5，不引入独立搜索服务。本机只读能力探针已确认可以建立 FTS5 表；性能还需测量。FTS5 提供 BM25 与可选 tokenizer；其 trigram 对少于三个字符的全文查询有限制，不能直接假定适合中文短词。[SQLite 官方 FTS5 文档](https://sqlite.org/fts5.html)

第一版应用层规范化：路径分隔符、snake_case/camelCase 拆词；中文查询与文档同步生成汉字二元片段，单字和精确路径使用有界字面匹配补充；查询项转义并参数化，限制词数与返回数。原正文与行号保留不变。英文概念与中文目标的映射仅用固定可审查领域词表（如安装/install、测试/test），无结果时报告缺口；不默认增加一次 LLM 查询改写费用。

### 3.3 选择与覆盖，不依赖黄金答案

生产输入是任务目标、已批准路径和快照。确定性提取 README 安装/运行引用、依赖脚本、入口以及关键配置，生成安装、运行、核心模块、测试/样例、数据/模型约束等有限查询。每仓每查询词法候选上限 80，总候选先去重；保留少量结构代表提供词法不命中的回退。

分层选择先修 `tiered-v2`：必需项不被配额裁掉；剩余块预算的初始权重为 core 35%、docs 20%、examples 15%、tests 15%、config/data 10%、other 5%。类别不存在则再分配；权重是实验起点，按模板调整并进入 policy hash，不能把黄金分布写死为生产规则。

`hybrid-v1` 在此基础上选择“文件内相关窗口”，不再整文件填满所有预算。每个必需文件保留可定位全文的词法入口和至少一个对应证据片段；不把仅存在文件视为关键证据已召回。必须同时评价文件覆盖、片段召回、最终证据包三层。

初始向量工作量候选值为每仓 **1000 个窗口**；扩展每轮最多 500 个窗口，最多两轮，总量候选上限 2000（还受实际预算批准限制）。这些值由基准校准，记录到输入配置。对于必须覆盖的窗口已超过额度的情况，不裁掉必需项：请求有界扩额，或显式 pending 等待用户缩小范围。

词法与向量结果按稳定排名融合，例如 `score(d)=Σ 1/(60+rank_i(d))`，并应用每仓/每类别多样性约束；不能把 BM25 数值与 Chroma 距离直接相加。该公式是本计划的可检验设计选择，不是已证实最佳参数。

### 3.4 小批计算与上下文消费

- 一个计算 worker 内每次最多 32 条；按完整 embedding 缓存键去重后计算，一份向量映射回多个 source/path 独立 chunk ID。缓存命中、批内复用、实际新算、失败/未调度分别计数。
- 保持已安装 MiniLM 权重，第一轮先不改变字符切块，使 C1/C2 的选择收益可归因；C3 单独引入 `token-window-v2`，最大输入 256 token（含特殊 token），建议最多 240 正文 token、32 正文 token 重叠，保留准确偏移。长文本全覆盖的 token 窗可能**增加**块数，因此只对候选相关片段使用，并把质量/耗时同时计量。
- padding 实验保持 256 的截断上限，仅按批内最长实际序列补齐并可按长度分桶；这不同于把截断改成 64。短片段有潜力，满窗口片段收益有限；需验证 ONNX 动态维度、向量差异及排序稳定。[Hugging Face padding/truncation 文档](https://huggingface.co/docs/transformers/main/pad_truncation)
- `code_understanding` 继续一次模型调用，不默认按仓增加调用次数。现有每仓最多两条、每条前 800 字符会再次丢信息：改为按“核心结构、执行/安装、测试/配置”装配带来源的 EvidencePack，在现有 6000 字符总预算内公平分配。取命中窗口，不总取文档开头；无法容纳时显式 gap，禁止提高输入量却继续静默截断。

### 3.5 与 GPU、量化、远端 embedding 的关系

| 优先顺序 | 方向 | 收益预期与估算口径 | 复杂度/依赖 | 风险与决定 |
|---|---|---|---|---|
| 1 | 修 tiered + 质量门禁 | large 少算工作量的高收益方向；历史旧路径 −82.3% 仅作潜力证据 | 中；不新增依赖 | 先修关键文件漏选，不直接改默认 |
| 2 | 渐进混合检索 | 5000 → 1000～2000 唯一窗口时，理想 embedding 工作量减少约 60%～80%；需扣除 catalog/召回/扩展开销 | 中高；本机 FTS5 可用 | 新方案主线；中文/跨语言和证据覆盖是主要风险 |
| 3 | 失败分类、一次获取、缓存恢复 | 已完成快照恢复可免 clone；避免第二次无效 clone；具体节省等于被避免阶段的实测时间 | 中；Git/adapter 契约 | 成功率和长尾收益优先于平均数；不保证所有失败可恢复 |
| 4 | clone/index/card 有界重叠 | 上限是可被隐藏的等待时间；不能预先承诺统一 10%～20% | 中；R02/R03/R04 先完成 | 先 inflight=2、CPU embed=1、card=1；单独评估 card=2 |
| 5 | 批内去重、快照复用、session 复用 | 重复材料/恢复收益可观；冷独特正文收益小 | 低中；已有缓存 | 以唯一 miss 比例算账，不把哈希优化当主要瓶颈 |
| 6 | 动态 padding、INT8 等本地计算实验 | 依长度/CPU/模型而变，无预设倍数 | 中；padding 可用现有库，量化产物需独立审批/指纹 | padding 先验证数值；量化可能降质且非所有硬件都提速。[ORT 量化文档](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html) |
| 7 | GPU | 前向可能更快；总收益受索引减量后占比限制 | 高；当前代码固定 CPU，需核实设备/provider/驱动 | 本机历史枚举为 AMD 780M，不能直接用 CUDA。Windows DirectML/WinML 独立试验，不能保证集显快于 CPU。[ORT DirectML](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html) |
| 8 | 部分算力由远端承担 | `T≈请求批数×往返/并发 + 服务计算 + 限流等待`；需与本地唯一 miss 时间比较 | 高；授权、预算、网关与网络、批量/限流策略 | 第二阶段可选，不默认发送源码；按下面规则隔离向量空间。[Model Studio embedding API](https://www.alibabacloud.com/help/en/model-studio/text-embedding-synchronous-api) |

远端的两种合法实现边界：

1. **同一权重/tokenizer/预处理的远端服务**：分担部分批次，经一致性与指纹验证后可作为同空间算力；查询同指纹。明确允许外发的公开材料和每次预算，超时结果不明进入 needs_review。
2. **不同供应商/模型**：不能把 MiniLM 与另一模型的向量混进同集合，即使维度相同。按仓/索引代使用单一模型，或两个独立集合各自编码查询后按排名融合。新增 repo embedding adapter 与 recipe/role/profile 配置边界；现有 PaperQA 的 DashScope adapter 不能未经适配直接当 repo 后端。

本地 hybrid 若已达到目标，不为追求局部吞吐继续引入 GPU/远端复杂度。若 embedding 仍占节点大头且体验未达标，才进入独立批准的后端实验；不在同一个 A/B 同时换模型、选择器和并发。

## 4. 文件与契约设计

保留 `repo_ingest_records` 为任务内执行记录，不新增旁路任务状态机。优先利用现有 JSON selection/input_config/metric_summary 承载带 `schema_version` 的清单；如实际需要新 SQL 列，必须提供 SQLite 迁移/回退读取测试，不能仅依赖 `create_all`。

| 文件（相对仓库根） | 动作与职责 |
|---|---|
| `apps/api/mo_api/models/repo_ingest.py` | 扩展快照句柄、选择清单、预算、证据包类型；旧字段兼容 |
| `apps/api/mo_api/adapters/repo_ingest/worker_contract.py` | 新建：父子进程共享限额/输入输出校验，移除分散常量 |
| `apps/api/mo_api/services/repo_ingest_control.py` | 新建：容量 ticket、执行权检查、停止信号和预算接口 |
| `apps/api/mo_api/services/repo_ingest_coordinator.py` | 新建：从节点抽出可注入、生产与基准共用的协调器；复用现有 service/pipeline |
| `apps/api/mo_api/adapters/repo_ingest/worker.py`、`worker_client.py`、`gitingest_adapter.py` | 统一契约、快照句柄、分类 deadline/重试、最小环境 |
| `apps/api/mo_api/adapters/repo_ingest/source_checkout.py` | 后续新建：固定 Git 操作、受控 checkout、commit 与本地重复读取；不执行用户 shell |
| `apps/api/mo_api/services/repo_ingest_pipeline.py` | 容量准入与阶段停止检查，调度真实阶段 |
| `apps/api/mo_api/storage/repo_ingest_repository.py`、`repo_snapshot_store.py` | 持久清单/预算/阶段与引用校验、恢复；短事务 fencing |
| `apps/api/mo_api/storage/vector_store.py`、`repo_embedding_cache.py`、`repo_chunking.py` | 计算/写入批拆分、去重、候选复用、可版本化窗口与检索 |
| `apps/api/mo_api/adapters/embeddings/local_repo_embedding.py` | 小批显式控制、可选动态 padding；不自动下载 |
| `apps/api/mo_api/storage/repo_text_catalog.py` | 新建：快照对应的 SQLite FTS5/路径/片段索引，发布后只读 |
| `apps/api/mo_api/services/repo_evidence_retrieval.py` | 新建：目标查询、覆盖检查、混合排名及证据包装配 |
| `apps/api/mo_api/services/repo_index_policy.py` | tiered-v2 类别配额/代表，hybrid 的窗口选择；纯函数 |
| `apps/api/mo_api/services/repo_ingest_metrics.py`、`repo_ingest_acceptance.py` | 有作用域的持久指标与机器可执行门禁 |
| `apps/api/mo_api/workflows/nodes/repo_ingest.py`、`code_understanding.py` | 节点只负责图/审批/事件，委托协调器与已发布检索 |
| `apps/api/mo_api/services/execution_service.py`、`workflows/execute_context.py` | 构造明确控制与版本依赖，不靠给 store 动态贴属性 |
| `apps/api/mo_api/workflows/nodes/comparison_builder.py` | canonical 关联兼容；其它下游按相同身份检查 |
| `apps/api/scripts/benchmark_repo_ingest.py`、`tests/helpers/repo_ingest.py`、`tests/fixtures/repo_ingest/manifest.json` | 生产路径基准、多场景、冷/暖/恢复与独立黄金集 |
| `apps/api/mo_api/config.py`、`.env.example`、`README.md`、相关 context | 配置约束、实际入口、门禁和回退同步 |

核心类型/接口草案（在对应开发任务内实现，不是当前已有 API）：

```python
@dataclass(frozen=True)
class RepoSnapshotHandle:
    task_id: str
    source_uri: str
    snapshot_ref: str
    utf8_bytes: int
    file_count: int
    revision: str | None

@dataclass(frozen=True)
class SelectionManifest:
    schema_version: int
    snapshot_ref: str
    input_hash: str       # goal + policy + approved paths + ingest config
    chunker_version: str
    selected_chunk_ids: tuple[str, ...]
    required_paths: tuple[str, ...]
    deferred_reasons: dict[str, str]
    catalog_ref: str | None
    rounds_completed: int

class ExecutionGuard:
    def check(self) -> None: ...  # 失权/停止抛领域安全错误，短 Session
    def stop(self, reason: str) -> None: ...

class ResidentBudget:
    async def acquire(self, owner: str, size: int) -> None: ...
    async def release(self, owner: str) -> None: ...

class RepoTextCatalog:
    def build(self, handle: RepoSnapshotHandle) -> str: ...  # sealed catalog ref
    def search(self, catalog_ref: str, query: str, limit: int) -> list[RepoHit]: ...

class RepoEvidenceRetrieval:
    def queries(self, goal: str, required_paths: tuple[str, ...]) -> tuple[str, ...]: ...
    def fuse(self, lexical: list[RepoHit], dense: list[RepoHit], limit: int) -> list[RepoHit]: ...
```

`RepoHit` 沿用现有来源/locator/document 契约并增加可选 offsets，不复用 Chroma 距离字段存 BM25 原分；排名来源另记录。清单中的 chunk IDs 可以存文件引用+哈希而非把数万 ID 全写进 SQL JSON，但校验必须精确。所有引用局限 task 路径，缓存仍 task 内，不做跨用户/跨任务共享。

## 5. 阶段与开发任务

依赖：`D1 → D2 → D3 → D4 → D5 → D7 → D8 → D10`；`D6` 在 D3 后进行，须在 D10 前完成；`D9` 在 D4 有可信基准后按独立变体评估。正常开发可以在这些依赖之间安排并行工程，但本次未派发实现任务。

每个任务包含一次可单独评审的测试周期。先运行新增反例确认当前失败，再实现，最后运行受影响现有测试；预期 PASS 是未来验收要求，不能预填测试数量。

### D1：恢复生产入口契约与来源一致性（阶段 A，P0）

**文件**：R01/R05/R06/R13 所列文件；新 `worker_contract.py`；测试修改 `unit/test_repo_ingest_worker.py`、`test_repo_ingest_adapter.py`、`test_code_understanding_sources.py`，新 `integration/test_repo_ingest_wiring.py`。

**输入/输出**：输入为原始仓库 URL 与 Settings；输出为 canonical 身份、统一 validated worker request、明确 legacy/v2 模式、安全领域错误。

- [ ] 增加节点→真实 adapter→假子进程入口测试；200 MB 参数必须到达验证后的 fake worker，禁止 fake 掉整个 `ingest`。
- [ ] 统一体积限制与安全配置错误，保留 50 MB 默认；移除“生产关闭 worker”的错误说明。
- [ ] canonical 化新任务关联；旧卡片比较时兼容，v2 缺索引只产 gap；固定错误码映射。
- [ ] 覆盖恢复 clone/card 调用次数为 0、`.git` 洞察进入 comparison、部分失败仓不遗漏。
- [ ] 聚焦回归并审阅副作用边界；提交只含该切片及文档。

关键反例：

```python
assert canonical_source_uri('https://github.com/o/r.git') == 'https://github.com/o/r'
# 集成测试还须断言：生产节点调用 worker=1，legacy=0；v2 无发布时模型调用=0。
```

### D2：真实资源准入与停止控制（阶段 A，P0）

**文件**：`repo_ingest_control.py`、`models/repo_ingest.py`、pipeline、worker client、snapshot、vector store、local embedder、context/factory；测试修改 `test_repo_ingest_pipeline.py`、`test_repo_vector_store.py`，新增 `unit/test_repo_ingest_control.py`。

**接口**：消费 `RepoSnapshotHandle`；产出 `ResidentBudget` 与 `ExecutionGuard`，生产依赖由 factory 显式构造。

- [ ] 用 `asyncio.wait_for(..., 1)` 加入估计偏小/超大独占反例；加入两个已入场任务的 needs_review 交错测试。
- [ ] 让 clone 返回句柄，载入前按完整大小申请 owner ticket；移除 incremental reserve；`finally` 清理引用与 ticket。
- [ ] 计算按 32 条检查 guard、缓存逐批持久化，写入批单独设置；取消后不启动后续批，最终 SQL fencing 保留。
- [ ] 每阶段拿到信号量后复查 stopped；已派发模型请求独立收尾记账，未派发的不再启动。
- [ ] 验证最大驻留字节、RSS、loop lag、失 lease 停止与恢复；保持默认 inflight=1。

### D3：持久预算、清单与阶段复用（阶段 B，P1）

**文件**：models、repository、ingest service/coordinator、节点与现有 interrupt 持久化路径；测试修改 `test_repo_ingest_repository.py`、`test_repo_ingest_service.py`、`integration/test_repo_ingest_resume.py`，新 `unit/test_repo_ingest_budget.py`。

**接口**：消费快照句柄与 guard；输出 `SelectionManifest` 和带 approval ID/作用域的预算 JSON，均有 schema_version。`RepoIngestRepository.complete_stage` 沿用 CAS 方式更新；预算扣减也需相同事务条件。

- [ ] 加 full/正常 tiered 超额、第二仓不继承第一仓扩额、恢复不重置预算测试。
- [ ] 统一实际 miss 预留与执行 deadline；定义 `requested = hit + reused_in_batch + computed + failed + not_scheduled`，实际算力另按唯一键统计。
- [ ] 持久选择一次；卡片服务接收该引用，删除空 goal 的多余重选；补索引阶段 verified 标记。
- [ ] 对已完成 candidate 校验后复用；输入/模型/选择指纹不同必须新版本或 needs_review。
- [ ] 五个原重启窗口继续通过，再增加选择保存后、一个 embedding 批落缓存后、预算批准后的窗口。

### D4：同生产路径的指标与基准（阶段 B，P0 验收前置）

**文件**：新 coordinator；metrics、acceptance、CLI/helper/manifest；测试修改 `unit/test_repo_ingest_metrics.py`、`test_repo_ingest_benchmark.py`，新 `integration/test_repo_ingest_benchmark_v2.py`。

**接口**：节点和 CLI 共用协调器，外部获取与卡片 gateway 可注入；指标输入绑定 task/plan/repo/attempt，输出逐轮 JSON 和持久 metric_summary。正式生产构造与基准构造仅替换外部依赖，不绕过控制器与发布。

- [ ] 增加使用 legacy 路径、重复目录、中断丢结果、伪造缓存、漏仓/错来源时 CLI 必须失败的测试。
- [ ] 拆开 acquire/read/snapshot/select/split/cache/tokenize/forward/index/verify/card/publish/wait；捕获节点独立墙钟与失败状态。
- [ ] 每轮结果落盘，run UUID 保证新目录，单机锁拒绝第二个基准进程；固定种子和交替 A/B 次序，保留环境与指纹。
- [ ] 实现 small/medium/large/mixed-5/recovery；增加有界可控延迟模拟网络与模型等待，时间缩放可用于 CI；明确标为模拟。
- [ ] 自动执行质量门禁，输出质量和速度两个判定；严格离线默认，缺缓存非零退出。

缓存守卫测试最低包含：

```python
with pytest.raises(AcceptanceError):
    check_cache_accounting(requested=4, hit=1, computed=1, failed=0)
# 进一步用逐键事件核对：标为 hit 的 key 必须确实来自成功、校验通过的缓存读取。
```

### D5：可安全试验的 tiered-v2（阶段 C，P0 开关前置）

**文件**：index policy、models、config、fixtures；修改 `test_repo_index_policy.py` 与 benchmark_v2 测试。

**接口**：`select_index_content` 保留旧入口；版本化策略消费实际目标/显式必需路径，输出持久选择清单与配额统计。旧策略不得因升级变成新算法。

- [ ] 固定现有黄金集并添加隐藏变体，large 不能再漏 quickstart/test_main；选择器模块不得引用 tests/manifest。
- [ ] 用 README/配置引用和结构关联选代表，按块配额而非文件数回填；data/other 显式分类。
- [ ] 覆盖 generated/minified-only、必需超预算、不识别布局、无 README、长文件和多语言；回退仍经统一预算。
- [ ] 跑 B1/C1 单变量 A/B 与检索质量；未通过保持 full 默认。

### D6：失败仓有界恢复与一次获取（阶段 C，P1）

**文件**：adapter、worker contract/client、`source_checkout.py`、coordinator/record；修改 `test_repo_ingest_adapter.py`、worker 测试，新 `unit/test_repo_source_checkout.py`。

**接口**：获取输出为受控 checkout 引用及真实 revision；本地提取仅接受已校验引用，不能接受任意 shell/文件路径。单 attempt 的 deadline 包含全部获取/重读/重试。

- [ ] 先实现错误分类与重试矩阵，用 fake clock 断言确定失败 1 次、瞬态最多 2 次、总时限不扩张。
- [ ] 核对已安装 gitingest 的本地目录读取接口；隔离固定 Git 获取与目录提取，保留上游必要校验，不依赖不存在的 clone/read 公共方法。
- [ ] 同 checkout 超限后只重读轻量材料；局部材料明确标识范围，不能冒充完整仓；缓存损坏重取需符合审批预算。
- [ ] mixed-5 中加入不存在、超时、超限、checkout 不兼容、模型结果不明等各一个变体，逐仓显示结果与耗时。
- [ ] 恢复已成功仓无需重做，失败仓仅重跑获准阶段；发布前仍遵守关键证据门禁。

### D7：完整材料的词法目录与证据查询（阶段 D，新构想）

**文件**：新 `repo_text_catalog.py`、`repo_evidence_retrieval.py`，扩展 models/snapshot；新 `unit/test_repo_text_catalog.py`、`test_repo_evidence_retrieval.py`。

**接口**：上文 `RepoTextCatalog.build/search`，引用绑定 task/snapshot/normalizer 版本；`RepoHit` 保留准确来源/偏移。catalog 未封存前不能发布。

- [ ] 用英文标识符、中文二字词、单字/路径回退、特殊 FTS 符号、JSON 配置与长文件尾部证据写检索反例。
- [ ] 实现规范化、FTS 索引与有界字面补充，保留原始文本定位；只读查询不产生索引写入。
- [ ] 给每仓有限目标子查询和类别代表，不调用新 LLM；词法无命中时保留 gap 与结构候选。
- [ ] 测 catalog 构建与查询成本、空间、损坏/重启与 task 路径隔离；FTS5 不可用时安全退回 full/v2，禁止运行时安装扩展。

### D8：有界渐进向量化与消费端证据包（阶段 D）

**文件**：retrieval、index policy、coordinator、vector/chunking、repository、code_understanding；新 `integration/test_repo_ingest_hybrid.py`，扩展来源测试。

**接口**：输入已封存 catalog、预算与快照；输出合并后的未发布候选及最终 selection manifest。发布时将 catalog_ref/选择哈希同已有 card/index 事务绑定。

- [ ] 以重要证据位于文件尾部、仅词法可找、仅结构可找、中文目标跨英文仓、五仓预算公平为反例。
- [ ] 先建立最多 1000 个候选窗口，按质量缺口最多扩展两轮，每轮 500；重复窗口走缓存，超预算 interrupt。
- [ ] token-window-v2 记录偏移与版本，检查特殊 token 总长度不超过 256；不得把全文字符窗直接拼成超长输入。
- [ ] 词法/向量排名融合，逐仓多样性选入 EvidencePack；总 prompt 仍 6000 字符、一次模型调用，明确未覆盖领域。
- [ ] 发布并重启后两类索引引用、证据与来源一致；缺 catalog 或 fingerprint 不匹配时不静默只用另一代索引。
- [ ] 跑 B1/C1/C3 的质量及速度消融，单独报告 catalog 成本与扩展比例。

### D9：有证据的计算与流水线调优（阶段 E，可择优保留）

**文件**：local embedder、cache、vector、pipeline/control、benchmark；修改向量/pipeline 测试，新 `unit/test_repo_embedding_batching.py`。

**接口**：模型指纹与数值验证沿用；计算策略变化记录 preprocess/runtime 版本。持久缓存不会因线程数变化随意失效，但预处理/权重变化必须隔离。

- [ ] 批内完整键去重，测试重复来源保留、计算次数下降；快照与 tokenizer/session 只在受控生命周期内复用。
- [ ] 对 batch 16/32/64、固定/动态 padding、ORT 线程配置分别 A/B；每次只变一个因素，记录模型数值与检索门禁。
- [ ] 先试 inflight=2、embed=1、card=1，再独立试 card=2；控制器用进程级资源额度避免多个任务各占全部 CPU，执行权仍在 DB。
- [ ] R02～R04 全部通过才允许启用重叠；热降频/其它任务干扰的运行标为不可比。
- [ ] 量化/GPU/远端仅输出单独实验提案与预算；不在本阶段静默安装或接真实供应商。

### D10：整合验收、灰度与回退（阶段 F）

**文件**：acceptance/benchmark、config、README、env 示例、context/Process、新 `docs/maintenance/2026-09-22-repo-ingest-optimization-v2-validation.md`（实施时创建）。

- [ ] 完成 §6 场景、数据分层与门槛，保存原始记录、代码/数据/模型指纹与失败明细。
- [ ] 先显式 opt-in 新任务，保持代码与示例默认一致；质量/稳定性/耗时门槛均满足后才评审是否改变默认。
- [ ] 以同 task 历史 plan、活任务、失败 attempt 验证回退与清理：只回收未引用且已失效对象，默认先 dry-run。
- [ ] 同步当前技术说明，修正“默认 Chroma embedding/worker 关闭”等已与实际 v2 不符的表述；Process 只记本次实测。
- [ ] 执行适当完整离线回归；若修改公共事件契约，同步前端 types/API/展示及相关测试/build。未改前端则不虚报前端验收。
- [ ] 独立审阅需求覆盖、质量门禁和失败预算，确认无未记录限制，再决定发布；不向上游仓库提交 PR。

## 6. 验证与性能基准规范

### 6.1 场景矩阵

| 场景 | 必测状态 | 检查重点 |
|---|---|---|
| small / medium / large | 冷索引+冷向量缓存；模型已本地安装 | 策略是否减量、正确 B1 对照、构建/检索质量 |
| mixed-5 全成功 | clone/read/card 可控延迟 + 实际本地 embedding | 流水线重叠、跨仓公平、峰值资源 |
| mixed-5 单仓失败 | 失败仓放首/中/尾；故障类型分别测 | 失败时长、无效重试、剩余仓成功、结果清单完整 |
| 温缓存 | 同快照/模型/窗口，重建候选 | 真实命中和唯一新算量，不能用旧集合重复 add 伪装 |
| 已发布恢复 | 同 plan 重启 | clone/embed/card/index rewrite 均为 0 |
| 五原窗口 + 新批次窗口 | SQLite checkpoint、新 owner、真持久临时存储 | 幂等、审批、预算与候选复用 |
| 特殊材料 | 单大文件、多语言、中文目标、稀有目录、长 JSON、深路径、无 README | token 截断、结构偏置与检索缺口 |

合成样本用于可重复开发；至少准备不同布局的公开仓固定 revision 快照做离线盲测，获取前单独确认网络/体积/时间预算。本轮不获取这些仓。算法开发集与验收集分离，人工标注查询/证据片段，不能只用选择器反向生成“黄金答案”。

### 6.2 计量方法

- 每个主要变体至少 5 次成对串行测量，交替 AB/BA，报告原值、中位、极差；p95 至少 20 次有效独立运行后再报告。
- 区分冷向量缓存、暖缓存、已发布恢复、冷/暖 ONNX session；数据指纹、窗口、输入配置、模型/依赖版本、CPU/内存/provider 相同才可配对。
- 同组 B1/C 预先取得相同范围、足够完成 full 基线的计算授权；否则“优化变体做得少、基线等待审批”不能拿来比较。预算超额/拒绝另用控制场景验证，人工等待既单列也计入用户感知总耗时。
- 节点墙钟 `T=end-start`；阶段 wall、队列等待、CPU time（实际采集才有）、人工等待分列。并发阶段时间允许重叠，不相加为节点时间。
- `speedup=T_B1/T_C`，`reduction=(T_B1-T_C)/T_B1`；同时报告 embedding 真实 miss/s、总/唯一块数、缓存命中、失败次数、持久写入/校验时间、磁盘与父子 RSS。
- 总收益用 `S_total = 1/((1-f)+f/S_embed)` 估算上限，f 必须来自同一生产路径的阶段测量。例如 f=0.6、embedding 快 5 倍，总体只有约 1.92 倍；不直接沿用旧失败任务的 f。
- 每个失败仓报告 `first_attempt_ms / retry_ms / cleanup_ms / final_status`；默认单仓 worker deadline 为 180 秒，自动重试共享剩余额度。预期避免一次无效尝试的收益等于该尝试的时间，不能统一承诺“每仓省 60 秒”。
- 性能 JSON 包含 `quality_pass`、`performance_pass`、`input_repo_count`、逐仓最终状态；任一关键质量失败不能输出“整体达标”。

### 6.3 实施时的验证命令

在仓库根运行；临时目录必须每次新建。以下新测试文件需对应任务实现后才能执行：

```powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
$ingestPlanTemp = Join-Path (Get-Location).Path ('output/repo-ingest-validation/' + [guid]::NewGuid().ToString('N'))
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_repo_ingest_wiring.py apps/api/mo_api/tests/unit/test_repo_ingest_control.py apps/api/mo_api/tests/unit/test_repo_ingest_budget.py apps/api/mo_api/tests/integration/test_repo_ingest_benchmark_v2.py apps/api/mo_api/tests/integration/test_repo_ingest_hybrid.py -q -ra -m 'not live_model' -p no:cacheprovider --basetemp $ingestPlanTemp
```

升级后的基准 CLI 保留 `--variant full-serial/tiered-serial/full-pipeline/tiered-pipeline` 参数名，但结果需记录 `path_version=v2`；新增 `hybrid-serial/hybrid-pipeline`、`--cache-state cold/warm/published-resume` 与 `--quality-gates`。未实现前不要运行并当成已有能力。

```powershell
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic --scenario large --variant full-serial --repeats 5 --strict-offline --cache-state cold --quality-gates --output output/benchmarks/repo-ingest/v2-b1-large.json
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic --scenario large --variant hybrid-serial --repeats 5 --strict-offline --cache-state cold --quality-gates --output output/benchmarks/repo-ingest/v2-c3-large.json
```

正式长基准与真实模型验收依项目规则单独授权；普通 CI 用小样本/假向量验证机制，不能声称测得真实加速。实现后完整离线后端使用仓库规范命令；前端仅在相关契约/展示改动时增加 contract/unit/build 验证。

## 7. 风险、回退与退出条件

| 风险 | 预防与检测 | 回退/退出 |
|---|---|---|
| 词法偏置或跨语言漏召回 | 隐藏查询、变名/中文/稀有目录测试，按层检查证据包 | 新任务用修复后 full/v2；不靠降低黄金标准放行 |
| token 窗增加块数/重复 | 计唯一 token/window、候选上限、对照 chunker-v1 | 冻结窗口版本并回旧窗口；不同版本不复用错缓存 |
| 并发导致内存或审批竞态 | 容量 ticket、执行 guard、阶段前复查、父子 RSS | 新任务 inflight=1；活任务按已存配置恢复 |
| 索引/词法清单部分完成 | attempt 私有候选、引用校验、SQL 原子发布 | 复用上一已发布版本或 pending，禁止半成品降级 |
| 新策略质量失败 | 关键门禁先于速度、逐仓 gap | 保留材料等待用户调整；full 扩额仍需预算审批 |
| 失败获取重复消耗 | 分类与共用 deadline、一次 checkout 重读 | 停止该仓并显式失败；不得无限重试拖住其它仓 |
| 远端模型/量化改变空间 | 指纹隔离、同后端查询、独立集合/排名融合 | 不跨空间复用；回本地需明确新 attempt 与预算 |
| 配置/数据库迁移不兼容 | schema_version、旧记录读取、备份与迁移测试 | 回退兼容读路径；不能仅回代码而继续使用不兼容索引 |

暂不做跨任务共享缓存、无界 worker 池、全仓长期后台自动补向量、多模型同集合、默认付费查询改写、以模型自评分代替证据门禁。它们不属于达到本轮目标的必要条件。

发布顺序：先 S0～S2 正确性与 B1 → tiered-v2 显式试用 → hybrid-v1 显式试用 → 通过多场景门禁才评审默认值。若 hybrid 的新增复杂度没有带来稳定收益，保留 tiered-v2、失败治理与恢复优化即可，不要求为了完成计划上线所有实验。

## 8. 本轮交付状态

本轮已完成代码核查、离线反例探针、现有相关测试复跑和上述计划编制；产品功能、默认策略、数据库与真实任务均未修改。当前相关测试复跑 **138 passed，118.48 秒**，与新反例可以同时成立：既有测试尚未覆盖这些生产接线/交错情形。新方案、性能指标与任务复选框均待实施验收，未声称实际任务已提速。
