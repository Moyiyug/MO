# 仓库调研性能优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 本次授权仅为调研与编写计划；执行代码、依赖安装与真实付费验收不由本文自动授权。

**Goal:** 在保持摄取材料、证据覆盖、审批和可恢复性的前提下，减少仓库向量化工作量及串行等待，以可复现基准证明大仓摄取耗时下降。

**Architecture:** 保留现有 LangGraph 节点依赖与 Service 边界，在 repo_ingest 内引入任务内材料快照、阶段清单、带来源的分块身份、分层索引和有界流水线。SQLite 保存阶段真相与已发布索引引用；文件系统和 Chroma 的构建结果先处于不可见状态，通过所有权校验后发布。CPU embedding 维持单通道，RepoCard 计算与持久化拆开，GPU/外部 embedding 不进入本期默认路径。

**Tech Stack:** Python 3.13、FastAPI、LangGraph、SQLModel/SQLite、Chroma 1.5.9、ONNX Runtime 1.26.0、gitingest 0.3.1、已有 ModelGateway recipe、pytest；不新增必需第三方依赖。

## Global Constraints

- 2026-09-21 用户明确选择“按推荐主线编写计划”。设计依据为 [第一阶段调研](../../maintenance/2026-09-21-repo-ingest-performance-research.md)，不是实现验收证明。
- R-001：默认 PlanMode；批准计划不自动执行。沿用 task lease、interrupt、checkpoint，不创建旁路执行状态机。
- R-002/R-004：扩大预算、缺模型缓存而需下载、调用歧义后的付费重试等在副作用前等待明确审批；配置不能替代任务权限。
- R-003/F-004/F-005/F-009：保留原始摄取材料与来源；关键证据不足仍 pending；无 run_log 不声称复现成功。
- F-012：现有 `repo.card_infer`、`code.understanding` 继续走 recipe；本期不改四个角色绑定，不将 PaperQA embedding 当作 Chroma 开关。
- 首期不改问题1/2/4/5/6，不重写执行图，不升级依赖，不做跨任务缓存，不引入远端 embedding 或 GPU 安装。
- 不改真实 `.env`，不删除/回滚用户已有改动，不提交runtime、索引、原始仓库内容、测量日志或密钥，不向上游提PR。
- 默认回归隔离数据库、索引、网络和模型下载。当前conftest只隔离Chroma路径，未全局替换其embedding计算，实施时须补显式可选择的离线embedding fixture。
- 本期无新REST接口或前端状态体系；安全进度通过现有NodeEvent字段，公开错误不含源码、绝对路径、密钥、堆栈或供应商原文。
- 每个task结束先跑指定聚焦测试再记录结果；只提交该task相关文件。本文不要求执行者自动提交，提交遵循届时用户授权。

---

## 1. 交付阶段、依赖与验收决策

| 阶段 | 任务 | 独立交付物 | 依赖/出口 |
|---|---|---|---|
| P0 可测量 | T1 | 阶段计时、离线基准工具、固定样本协议 | 先得到旧实现B0；不宣称优化 |
| P1 正确与可恢复 | T2～T4 | 身份/manifest/快照、正确完整索引、建卡结果复用 | T2→T3→T4；形成完整正确基线B1 |
| P2 减少工作量 | T5～T6 | 分层选择与来源正确的检索；full回退 | 依赖B1；先单通道验证质量/耗时 |
| P3 重叠等待 | T7～T8 | 隔离摄取worker、有界队列、审批/取消/恢复 | T7可先于T5开发，集成T8依赖T4/T6/T7 |
| P4 验收与部署 | T9～T10 | 成对性能/质量结果、配置/文档/回退演练 | 所有聚焦测试通过后才扩大回归 |

实施顺序固定为 `T1 → T2 → T3 → T4 → T5 → T6 → T7 → T8 → T9 → T10`；不因T7理论可并行就默认派发多agent。

三条清晰比较线：B0=当前旧实现；B1=修正跨仓ID/恢复语义但仍完整串行索引；C=候选优化。B0可能漏索引，所以性能宣称以 **C 对 B1** 为主；B0仅说明现场体验。T5不通过质量门禁时，保留B1完整索引，继续测P3，不降低证据要求。

### 首期验收指标

| 指标 | 门槛 |
|---|---|
| 大仓及五仓组合 `T_repo_ingest` 中位数 | 相对B1至少下降30%，目标下降50%；未达30%则只交付正确性/可观测改进，不宣布性能目标达成 |
| 小仓中位数 | 相对B1回退不超过10%；绝对增量≤0.2秒的噪声单独注明，不以百分比误报 |
| 关键证据召回 | 黄金集合中的must-have 100%；至少包含每仓README、许可证、依赖、核心实现、入口、examples/tests、任务特指文件（存在时） |
| 普通检索 | 固定查询集Recall@10、nDCG@10较B1下降均不超过0.02；同时报告分仓和中文/英文查询，不能只报总平均 |
| 来源与持久化 | 同名文件0冲突、跨仓错误归因0；恢复不重复已完成LLM调用、证据/卡片/已发布索引 |
| 内存与调度 | 在本次27.8GiB机器上新增基准场景峰值RSS≤4GiB；若B1自身已超限先记录并阻断并发升档；事件循环延迟p95≤200ms且无持续1秒阻塞 |
| 权限与故障 | 未批准0 clone/下载/付费重试；lease丢失后0发布；仅完整且可校验的阶段允许复用 |
| 范围 | 成功摄取仓库数不能减少；失败仓必须单列，不能靠跳过llama_index达标；摄取成功不等于报告问题四已修复 |

门槛是本计划定义的验收标准，不是预测。机器负载或样本抖动导致无法判定时增补成对重复，不放宽阈值。

## 2. 文件结构与职责

以下路径均相对于 `D:/MyProject/MO/`。

| 新建文件 | 唯一职责 |
|---|---|
| `apps/api/mo_api/models/repo_ingest.py` | 配置快照、身份、manifest、阶段、性能指标、检索命中的内部类型 |
| `apps/api/mo_api/storage/repo_ingest_tables.py` | `repo_ingest_records` 表；不把大量源码放入SQLite |
| `apps/api/mo_api/storage/repo_ingest_repository.py` | 短事务、阶段CAS、lease fencing、已发布索引引用和结果提交 |
| `apps/api/mo_api/storage/repo_snapshot_store.py` | task内gzip JSON快照、内容校验、原子写入、路径边界 |
| `apps/api/mo_api/storage/repo_embedding_cache.py` | task内SQLite浮点向量缓存、内容/模型指纹校验；避免每块单独创建小文件 |
| `apps/api/mo_api/storage/repo_chunking.py` | 来源身份、1500/200基线分块、迭代批次、稳定ID |
| `apps/api/mo_api/adapters/embeddings/local_repo_embedding.py` | 显式本地ONNX计算、缓存检查、指纹、数值校验与计时 |
| `apps/api/mo_api/services/repo_ingest_metrics.py` | 单调时钟阶段指标与安全NodeEvent摘要 |
| `apps/api/mo_api/services/repo_index_policy.py` | 确定性分层选择、覆盖原因和deferred清单 |
| `apps/api/mo_api/services/repo_ingest_service.py` | 一仓准备/恢复/完成协调，不维护第二套任务状态机 |
| `apps/api/mo_api/services/repo_ingest_pipeline.py` | 有界调度、背压、确定性合并、停止/排空 |
| `apps/api/mo_api/adapters/repo_ingest/worker.py` | 固定子进程入口，隔离上游同步解析与Git环境 |
| `apps/api/mo_api/adapters/repo_ingest/worker_client.py` | 启停worker、协议/超时/大小校验、进程回收 |
| `apps/api/scripts/benchmark_repo_ingest.py` | 离线阶段/完整节点基准、成对A/B与JSON摘要 |
| `apps/api/mo_api/tests/helpers/repo_ingest.py` | 合成digest、计数fake、可控barrier、黄金查询fixture工具 |
| `apps/api/mo_api/tests/fixtures/repo_ingest/manifest.json` | 合成样本定义、固定seed、gold evidence/query标签；不存第三方大仓副本 |

必须修改：`config.py`、`storage/db.py`、`storage/vector_store.py`、`storage/repositories.py`（删除联动）、`agents/repo_card.py`、`services/execution_service.py`、`workflows/execute_context.py`、`workflows/nodes/repo_ingest.py`、`workflows/nodes/code_understanding.py`、`tests/conftest.py`。

视对应task明确修改：`adapters/repo_ingest/gitingest_adapter.py`（安全错误分类/worker支持）、`services/preflight_service.py`（缓存存在性）、`tests/unit/test_task_delete.py`、既有focused tests；前端生产文件本期不修改。

## 3. 内部契约、配置与持久化边界

### 3.1 核心类型（T2落地，T3～T8不得各造同义类型）

在 `models/repo_ingest.py` 定义以下契约；类型本身不推进task状态。

```python
from dataclasses import dataclass
from typing import Literal

StageName = Literal["ingest", "snapshot", "select", "split", "embed", "index", "card", "publish"]
StageStatus = Literal["pending", "running", "completed", "failed", "needs_review"]
IndexPolicy = Literal["full", "tiered"]

@dataclass(frozen=True)
class RepoIdentity:
    task_id: str
    plan_version: int
    source_uri: str
    digest_hash: str
    revision: str | None  # 不可取得commit时保持None；不能将branch名冒充commit

@dataclass(frozen=True)
class RepoChunk:
    id: str
    source_uri: str
    locator: str
    ordinal: int
    document: str
    content_hash: str

@dataclass(frozen=True)
class IndexSelection:
    selected_paths: tuple[str, ...]
    deferred_paths: tuple[str, ...]
    reasons: dict[str, str]
    estimated_chunks: int
    requires_full: bool

@dataclass(frozen=True)
class RepoHit:
    document: str
    locator: str
    source_uri: str
    distance: float

@dataclass(frozen=True)
class StageMetric:
    stage: StageName
    elapsed_ms: float
    input_bytes: int = 0
    chunks: int = 0
    cache_hits: int = 0

class RepoIngestNeedsReview(RuntimeError):
    def __init__(self, code: str, repo_url: str) -> None:
        self.code, self.repo_url = code, repo_url
        super().__init__(code)
```

持久模型用Pydantic/SQLModel进行边界校验，内部frozen dataclass用于计算结果。`RepoIngestRecord` 至少包含：`id, task_id, plan_version, source_uri, input_config, config_hash, digest_hash, snapshot_ref, selection, embedding_fingerprint, stages, metric_summary, candidate_collection, published_collection, card_id, card_output, card_input_hash, owner_id, attempt_id, revision_counter, safe_error_code, created_at, updated_at`。`stages`保存每阶段status/input_hash/output_hash/attempt/时间，不存凭据或原始模型异常。

唯一键：`(task_id, plan_version, canonical_source_uri)`。一次ingest执行固定输入配置；中途改env不得静默更换策略。重规划的新version创建新record，可复用同任务中经hash核验且授权范围相同的已完成材料/计算，不复用未知状态。

### 3.2 配置（P0/P1默认保守，P4门禁后才升档）

| 配置 | 初始默认 / 验证范围 | 约束 |
|---|---|---|
| `REPO_INDEX_POLICY` | `full`；候选`tiered` | 门禁通过后部署示例可选择tiered，代码默认仍full |
| `REPO_INDEX_MAX_CHUNKS_PER_REPO` | 5000；正整数 | 是tiered的软预算，必需材料超限时走完整/审批，不截断事实 |
| `REPO_INGEST_MAX_INFLIGHT` | 1；允许1～3 | 候选2；不改变embedding单通道/clone单通道 |
| `REPO_INGEST_MAX_BUFFER_BYTES` | 67108864；≥1048576 | 按驻留digest原始UTF-8估计计入背压；一个超预算digest独占通道，禁止同时载入第二份 |
| `REPO_CARD_CONCURRENCY` | 1；允许1～3 | 候选2；需已批准调用范围，记录同一input_hash |
| `REPO_INGEST_WORKER_TIMEOUT_SECONDS` | 180；30～600 | worker总预算，还受task剩余运行时间限制；不改上游60秒timeout的含义 |

本期 `embedding_workers=1`、`index_writer=1`、`clone_workers=1` 固定；不添加未消费的GPU、远端、模型名环境变量。参数在启动时校验、首次运行时写入record，变更需新版本/显式replan。

### 3.3 身份与文件/索引布局

```text
CHROMA_INDEX_DIR/{task_id}/
  chroma.sqlite3                         # 旧task目录保持兼容，只读旧路径
  repo_ingest/
    snapshots/{digest_hash}.json.gz      # 相对路径引用，不拼接用户文件路径
    embedding_cache.sqlite3              # content/model key → FP32向量BLOB与校验信息
    attempts/{attempt_id}/               # 未发布结果、worker输出；重启对账
    chroma/                             # v2客户端目录
```

新collection按repo输入版本、模型/切块/policy指纹和attempt命名，名字只用安全哈希。每repo一个collection便于发布、恢复和分仓查询；同一task只能合并相同embedding空间与distance配置的结果。初期保持当前默认的归一化MiniLM和L2距离，不同时修改检索度量。

分块ID为 `sha256(canonical_source_uri, digest_hash, locator, ordinal, chunker_version, chunk_content_hash)`；向量缓存key为 `sha256(chunk_content_hash, model_weights_hash, tokenizer_hash, preprocess_version, dimension, normalization)`，仅限同task，来源映射保留在每条chunk元数据中。缓存相同文本不能合并来源证据。

向量缓存采用独立task内SQLite，主键为缓存key，记录dimension、FP32小端BLOB、payload hash；每批短事务写入。禁止生成四万余个JSON小文件。原子缓存写入只表示可验证的本地计算存在，不表示repo/index/task已完成；发布真相仍在主业务SQLite。已有key的payload不一致视为指纹/数值冲突，不覆盖。

文件先写同目录临时文件、flush/fsync后os.replace；SQLite只有校验文件hash成功才标记阶段completed。Chroma/文件系统与SQLite不是跨库事务：先构建私有candidate，再通过SQLite短事务发布引用。读端只读已发布collection，未发布candidate即使完整也不能被查询。

### 3.4 复用与所有权

- 所有stage提交在一个SQLite写事务内同时检查task EXECUTING、当前lease owner和expiry、record.attempt_id，再CAS `revision_counter`；禁止先检查后跨事务提交。card/index并行更新同一record时，CAS失败只重读并合并阶段字段，不能重跑已经完成的计算或模型请求。
- 每次拥有执行权生成新的attempt_id。旧线程/进程可能在取消后继续落文件，但只能写自己的不可见candidate，不能推进manifest或写RepoCard/Evidence。
- `ingest/snapshot/embed/index`可凭内容hash恢复；card已发送但没有持久化有效输出时标needs_review，等待显式审批，不自动重试。
- `published_collection + card_id`完整可校验才是repo完成标记；卡片已存在本身不够。恢复时从DB重建完整repo_cards/evidence/state。
- legacy任务继续使用原路径，不自动重嵌入或重写旧报告。新任务使用v2；旧任务若要求迁移，显式新建研究任务或replan，并在预算内重建，不将旧缺块索引伪装成完整缓存。
- `vector_store_factory(task_id)`保留现有调用形态，闭包注入本次context固定的plan_version；v2查询只读这一版本record所发布的collection。没有发布记录时返回明确未就绪，不回退到另一个plan版本或混入legacy。legacy上下文继续使用原query路径。

## 4. 逐任务实施步骤

### T1：建立阶段计时和B0基线（F-004/F-010/F-020）

**文件：** 新建 `services/repo_ingest_metrics.py`、`scripts/benchmark_repo_ingest.py`、`tests/unit/test_repo_ingest_metrics.py`、`tests/helpers/repo_ingest.py`、`tests/fixtures/repo_ingest/manifest.json`；修改 `workflows/nodes/repo_ingest.py`、`storage/vector_store.py`、`tests/conftest.py`。路径前缀按§2。

**接口：** `measure_stage(stage, clock=time.perf_counter) -> context manager`返回elapsed；`safe_progress(repo_position, repo_count, stage, processed, total) -> str`只生成白名单文案。benchmark CLI在§5定义。

- [x] 用fake clock先验证计时；异常退出仍记录failed阶段，不能把wall clock调时影响elapsed。

```python
def test_measure_stage_uses_monotonic_elapsed():
    from mo_api.services.repo_ingest_metrics import measure_stage
    ticks = iter([10.0, 10.125])
    with measure_stage("embed", clock=lambda: next(ticks)) as result:
        pass
    assert result.elapsed_ms == 125.0
```

- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_ingest_metrics.py -q -p no:cacheprovider`。首次因模块/行为未实现失败；实现后该文件退出0。
- [x] 节点记录ingest总段、add_chunks总段、card总段；向量store记录split、collection.add总段。B0保持行为不变，不能在此阶段把add总段误标为纯embedding。后续T3增加纯embedding/write细分。
- [x] benchmark从合成manifest生成同seed的dict，记录原材料hash、chunks/字符分布和阶段耗时；禁止默认读`.env`启用外网。提供`--strict-offline`，缺本地模型缓存明确退出，绝不自动下载。
- [x] conftest新增只针对repo/vector相关普通测试的确定性fake embedding fixture：真实Chroma临时存储+固定维度向量；专用本地性能CLI显式使用真实本地ONNX。不要用标记live_model的方式放开网络来跑本地embedding。
- [x] 建立B0：合成小/中/大输入，LLM、clone使用确定性fake，真实本地向量计算与写入分开记录。历史任务只有旧Chroma残存片段，不可把它重建为声称完整的原始repo digest。

**完成证据：** 基准manifest hash、5次原值/median、依赖版本、机器条件、cold/warm定义；只提交合成fixture和基准工具，测量原始JSON保留在忽略目录。

### T2：阶段清单、材料快照和身份（F-004/F-009/R-001/R-004）

**文件：** 新建 `models/repo_ingest.py`、`storage/repo_ingest_tables.py`、`storage/repo_ingest_repository.py`、`storage/repo_snapshot_store.py`；修改 `storage/db.py`、`storage/repositories.py`、`tests/unit/test_task_delete.py`。新建测试 `test_repo_ingest_repository.py`、`test_repo_snapshot_store.py`。

**接口：** `RepoSnapshotStore(base_dir).save(task_id, digest) -> snapshot_ref`、`.load(task_id, snapshot_ref) -> RepoDigest`；ref为内容hash。repository提供`get_or_create(task_id, plan_version, source_uri, config)`、`claim_stage(record_id, stage, owner_id, attempt_id, input_hash)`、`complete_stage(record_id, stage, owner_id, attempt_id, expected_revision, output)`、`mark_needs_review(record_id, stage, owner_id, attempt_id, safe_code)`、`list_by_task(task_id)`。每个写方法自己创建短事务或接受明确同一事务，不共享长Session。

- [x] 先写快照往返、篡改检测、路径越界测试，使用现有RepoDigest类型：

```python
def test_snapshot_roundtrip_preserves_all_material(tmp_path):
    from mo_api.models.repo import RepoDigest
    from mo_api.storage.repo_snapshot_store import RepoSnapshotStore
    digest = RepoDigest(summary="s", tree="README.md\nsrc/a.py",
        content={"README.md": "说明", "src/a.py": "print(1)"},
        source_uri="https://github.com/o/r")
    store = RepoSnapshotStore(tmp_path)
    ref = store.save("task-a", digest)
    assert store.load("task-a", ref).model_dump() == digest.model_dump()
```

- [x] 参数化篡改gzip、hash不匹配、`../`task/ref、snapshot临时文件、磁盘写失败；分别返回`SNAPSHOT_INVALID`或`SNAPSHOT_WRITE_FAILED`，公开文案不带路径。
- [x] 落地§3类型、table注册和唯一约束；新增表通过现有create_all创建，不重建业务旧表。将新table加入TaskRepository.delete_bundle；task目录下快照随已有受控删除一起清理，EXECUTING删除依然409。
- [x] repository用两独立Session验证claim只有一个赢家；假时间让owner A lease过期并由B取得，A complete不能提交；检查SQL更新同时包含owner/expiry/revision条件。
- [x] 输入配置固定；相同任务/计划/repo不同配置不能覆盖原record，返回`INGEST_CONFIG_CHANGED`等待replan；相同内容不同repo的来源分别保存。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_ingest_repository.py apps/api/mo_api/tests/unit/test_repo_snapshot_store.py apps/api/mo_api/tests/unit/test_task_delete.py -q -m "not live_model" -p no:cacheprovider`，确认通过后检查现有表/数据未改变。

**出口：** 无内容删除；损坏缓存不复用；新表和已有任务删除语义一起通过。

### T3：正确完整索引与本地embedding缓存（F-004/F-005/F-009）

**文件：** 新建 `storage/repo_chunking.py`、`storage/repo_embedding_cache.py`、`adapters/embeddings/local_repo_embedding.py`；修改 `storage/vector_store.py`；新建 `tests/unit/test_repo_vector_store.py`、`test_local_repo_embedding.py`；保留 `test_evidence_store.py` 的领域证据测试。

**接口：** `iter_chunks(identity: RepoIdentity, content: dict[str,str]) -> Iterator[RepoChunk]`；`LocalRepoEmbedder.fingerprint`、`embed_documents(texts) -> list[list[float]]`、`embed_query(text) -> list[float]`；TaskVectorStore新增`build_candidate(record_id, identity, chunks, attempt_id) -> CandidateIndex`、`query_repo(source_uri, text, n) -> list[RepoHit]`。`CandidateIndex`含collection_name、fingerprint、expected_count、actual_count、chunk_manifest_hash；其发布仍由repository负责。

- [x] 先写跨仓同名文件ID与幂等测试：

```python
def test_chunk_identity_includes_repo():
    from mo_api.models.repo_ingest import RepoIdentity
    from mo_api.storage.repo_chunking import iter_chunks
    a = RepoIdentity("t", 1, "https://github.com/o/a", "digest-a", None)
    b = RepoIdentity("t", 1, "https://github.com/o/b", "digest-b", None)
    ca = list(iter_chunks(a, {"README.md": "same"}))
    cb = list(iter_chunks(b, {"README.md": "same"}))
    assert ca[0].id != cb[0].id
    assert ca == list(iter_chunks(a, {"README.md": "same"}))
```

- [x] 实现稳定JSON/hash，路径作为locator保存而不用于创建本地目录；固定字符chunker-v1=1500/200，先不改token策略。流式产生batch，避免全库ids/documents/metadatas三份大列表驻留。
- [x] LocalRepoEmbedder显式打开已有ONNX缓存，缺失时抛`EMBEDDING_MODEL_CACHE_MISSING`，由节点审批路径处理；不能调用默认自动下载。保持权重/tokenizer/归一化/384维与当前实现一致；FP32、NaN/Inf、返回条数和维度逐批验证。
- [x] 每批先查task本地内容向量缓存，只计算miss；缓存hit仍生成对应来源的chunk记录。输出`requested/hit/computed/stored`四个计数，不能把requested当作成功写入。
- [x] `RepoEmbeddingCache.get_many(keys)`返回已核验的key→vector，`put_many(entries)`以唯一key短事务插入；按§3.3编码FP32并验证BLOB长度、dimension、hash。计算线程只返回向量，cache写入由仍有执行权的协调者负责；损坏记录忽略并记录safe warning，重新计算前仍检查预算。
- [x] Chroma写入显式同时传documents与embeddings；query传query_embeddings；禁止发生隐式第二次embedding。批大小使用`min(5000, client.get_max_batch_size())`并通过库契约测试核对当前版本支持；读取阶段不得create新collection。
- [x] 每repo/attempt独立candidate；全部batch完成后核对精确ID集合、元数据hash和count，再交给manifest发布。部分batch失败时无published指针；重启可读取缓存重建新candidate，不重算已有向量。
- [x] 真实临时Chroma+fake embedding验证两仓README::0都能查到各自来源；模拟第三批失败、重复resume、模型fingerprint变化、legacy-only读取、新旧并存。查询必须不写库/不下载。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_vector_store.py apps/api/mo_api/tests/unit/test_local_repo_embedding.py apps/api/mo_api/tests/unit/test_evidence_store.py -q -m "not live_model" -p no:cacheprovider`；重跑T1阶段基准以得到纯E和纯W耗时。

**出口：** 比B0保存更多缺失分块是正确性修复，不当成性能回归缺陷；B1完整材料/ID清单冻结。

### T4：建卡计算与持久化解耦，恢复不重复扣费（F-004/F-009/F-012/R-004）

**文件：** 修改 `agents/repo_card.py`、`storage/repo_ingest_repository.py`；新建 `services/repo_ingest_service.py`、`tests/unit/test_repo_ingest_service.py`；修改 `tests/unit/test_repo_card_builder.py`。

**接口：** 新增`prepare_repo_card(task_id, digest) -> RepoCardDraft`（纯函数，包含候选EvidenceItem和现有确定性字段）；`infer_repo_card(draft, digest, gateway) -> RepoCardDraft`（仅已有recipe调用）；`commit_repo_result(record_id, draft, candidate, owner_id) -> RepoCard`（短事务）。原`build_repo_card`作为兼容wrapper保留旧调用签名，但新pipeline不共享EvidenceService Session。

- [x] 用覆盖LICENSE、requirements、pyproject、package.json、docs/tests的fixture验证prepare不写DB、不调用模型，字段/labels与当前实现一致。UUID或时间不同不算语义差异；已有fact/inference/pending规则不得变弱。
- [x] 把现函数中的证据写入改为先收集候选证据；提交时按现有`task_id/source_uri/locator`去重并映射真实evidence IDs。创建卡片、绑定证据、record.card_id与published_collection在**同一事务**中完成；失败全回滚。
- [x] card阶段先持久化`running + input_hash + recipe/profile/prompt版本`再发请求；返回的有效结构化结果先存card_output，再提交卡片。已完成且输入一致时复用；prompt/profile变化不复用。
- [x] 模型请求超时/传输失败等无法确认结果的路径进入needs_review；确定性JSON校验失败也保留安全失败码，审批后才新attempt。不因为现builder原先吞异常就自动重调付费调用；保留“不足标pending”的结果仅在明确选择静态降级时产生。
- [x] 最少验证三故障窗口：请求前崩溃无调用、请求后输出未落库→needs_review、输出已落库卡片未提交→复用输出；fake gateway计数分别0、1、1，不能第三种变2。

```python
@pytest.mark.asyncio
async def test_resume_reuses_completed_card_output(ingest_harness):
    # ingest_harness在tests/helpers/repo_ingest.py构造真实临时SQLite、
    # RepoIngestService与CountingGateway；failpoint只影响持久化边界。
    h = ingest_harness
    await h.run_until("card_output_saved")
    assert h.gateway.call_count == 1
    await h.restart_and_resume()
    assert h.gateway.call_count == 1
    assert h.card_count() == 1
    assert h.published_repo_count() == 1
```

- [x] helper接口固定为`run_until(failpoint)`、`restart_and_resume()`、`card_count()`、`published_repo_count()`、`gateway.call_count`，只封装生产服务，禁止在helper中重新实现恢复算法。继续参数化failed/owner_lost/damaged_candidate。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_card_builder.py apps/api/mo_api/tests/unit/test_repo_ingest_service.py -q -m "not live_model" -p no:cacheprovider`。

**出口：** 完整串行v2实现形成B1；行为变更“模糊付费结果需审批”要写入Backend，不能隐藏为纯性能重构。

### T5：分层索引策略与完整材料回退（F-004/F-005/F-009/F-020）

**文件：** 新建 `services/repo_index_policy.py`、`tests/unit/test_repo_index_policy.py`；修改 `config.py`、`services/repo_ingest_service.py`、fixture manifest、`.env.example`。

**接口：** `select_index_content(digest, goal, max_chunks, policy) -> IndexSelection`。纯函数、不访问网络/模型/DB；策略版本进入config_hash。

- [x] 从真实现象构造合成多仓：同名README、巨大生成JSON、深层源码、罕见扩展、无README、多语言项目、任务点名tests/data/config。gold标签在选择算法前写入manifest，禁止用算法自己的输出充当gold。
- [x] 选择规则：第一层保留所有README/许可/依赖清单、确定性识别入口、goal明确点名的路径；第二层为core/docs/examples/tests/config按类别和目录均匀覆盖；第三层其余文件按goal词命中、目录覆盖与稳定路径顺序填预算。识别不了goal/项目布局，或必需层已超预算时`requires_full=True`，不裁掉必需层。
- [x] 在第二层每个存在的类别至少保留一个文件，各顶层源码目录至少保留一个代表；没有可判别的代表时回退完整。generated/minified/重复文本仅降低优先级，不全局禁止；goal点名时提升到必需层。
- [x] 每个被延后的路径给固定reason code；原digest和RepoCard确定性分析继续使用全部content。selected/deferred两集合互斥且并集等于所有文件路径。

```python
def test_policy_keeps_mandatory_files_and_accounts_for_rest(repo_digest):
    from mo_api.services.repo_index_policy import select_index_content
    s = select_index_content(repo_digest, "检查入口与安装方式", 5000, "tiered")
    selected, deferred = set(s.selected_paths), set(s.deferred_paths)
    assert {"README.md", "LICENSE", "pyproject.toml", "src/main.py"} <= selected
    assert not selected & deferred
    assert selected | deferred == set(repo_digest.content)
    assert all(p in s.reasons for p in deferred)
```

- [x] per-repo软预算比较2000/5000/full；规则不满足覆盖时回退full，但先核算剩余task预算。超过已批准时间范围抛`INDEX_EXPANSION_APPROVAL_REQUIRED`，进入T8中断路径。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_index_policy.py apps/api/mo_api/tests/unit/test_repo_ingest_service.py -q -m "not live_model" -p no:cacheprovider`。先保持max_inflight=1，对B1只改变selection一个变量。

**出口：** 质量门禁通过前tiered只为显式试验配置；记录每类材料数量/块数/估计token与遗漏说明，不只展示“减少了多少块”。

### T6：按仓检索和来源归因（F-005/F-009/R-003）

**文件：** 修改 `workflows/nodes/code_understanding.py`、`storage/vector_store.py`；新建 `tests/unit/test_code_understanding_sources.py`；修改 `tests/unit/test_execute_graph.py`。

**接口：** `TaskVectorStore.query_repo(source_uri, text, n=5)`只查询该repo已发布collection。v2 `code_understanding` 每repo使用独立来源上下文，返回的code_insights带对应repo_url；旧task读取结果不改历史证据。

- [x] 先写两仓有同名module却不同execution_path的fixture。断言提示词含本仓source_uri/locator，模型只收到该仓snippets，生成insight归本仓；禁止再把一份全局结论复制给所有仓。
- [x] 每仓检索top-5，从中选最多2段构造带source_uri的分仓候选包，维持全task一次模型调用，不增加已批准模型次数。所有仓prompt总字符预算6000，包含goal/JSON指令/URL/locator的开销；计算剩余字符后按仓轮转分配，每仓每段最多800字符。无法容纳某仓最小材料时显式记录缺口，不能将其伪装成已分析；gold检索评估仍用未裁剪top-10以区分检索与prompt覆盖。
- [x] 初期首选单次调用的最终契约：`{"repositories":[{"repo_url":"...","core_modules":["..."],"execution_path":"..."}]}`；每repo独立校验，漏项保持pending/缺口，不能将其它repo结果挪用。记录prompt版本；保持recipe ID和调用预算，不修改角色槽。
- [x] 比较B1与tiered时，两者均使用相同新来源契约，以免把归因修复混入selection效果。旧单对象schema只为legacy路径保留；v2非法返回不得用正则捞出全局模块再贴给首仓。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_code_understanding_sources.py apps/api/mo_api/tests/unit/test_execute_graph.py -q -m "not live_model" -p no:cacheprovider`；offline计数fake证明没有增加v2的code.understanding调用数。

**出口：** 检索与prompt来源可追溯，分层质量评估具有可信基础。本task不扩展到报告重写。

### T7：隔离上游摄取与同步文件处理（F-004/R-004）

**文件：** 新建 `adapters/repo_ingest/worker.py`、`worker_client.py`、`tests/unit/test_repo_ingest_worker.py`；修改 `gitingest_adapter.py`、`services/repo_ingest_service.py`、`tests/unit/test_repo_ingest_adapter.py`。

**接口：** `RepoIngestWorkerClient.ingest(repo_url, attempt_dir, settings_snapshot, deadline) -> snapshot_ref`；仅接受服务校验后的公开repo URL、固定schema和服务生成的attempt目录，不能接受命令/任意模块/任意写路径。

- [x] 先mock进程工厂验证调用固定`sys.executable -m mo_api.adapters.repo_ingest.worker`、`shell=False`、Windows无窗口；token只经子进程env，不能进argv/日志。env复制后在child覆盖Git变量，父进程值执行前后完全一致。
- [x] worker只做ingest和写内容快照，不创建Chroma/DB、不调用LLM、不执行仓库脚本。通过stdin传有限JSON请求，stdout返回小型JSON结果/ref/count/hash；上游stdout重定向到安全诊断通道，主协议不能夹带日志。
- [x] 同步文件遍历在child完成，父事件循环只等待进程/协议；子进程产出先写服务生成的候选文件，父校验schema、hash、体积、路径后由T2发布快照。
- [x] parent实现deadline、取消、terminate→短宽限→kill→wait回收；Windows需覆盖终止进程树，避免留下git子进程。进程树回收方案通过已有Windows平台能力验证，不安装系统级工具；只终止本次创建且持有身份的worker树。
- [x] clone默认仍1；parent可与上一仓embedding重叠。不得仅把当前`ingest`丢进线程池后仍在共享os.environ上改值。
- [x] 重试分类保守：网络/clone timeout仍走受控失败/现有有界重试，不直接降级README-only；成功clone后因MO体积超限不自动再次完整clone，返回安全状态并利用已取得快照/明确重规划。具体拆clone/read接口若超出上游公共API能力，本期保留现有次数并记录，不修改site-packages；不得承诺这项一定省60秒。
- [x] 测试正常结果、坏JSON、无输出、stderr含伪secret、超时、取消、父事件循环心跳、worker退出但git残留模拟；进程实际integration只运行自有合成worker，不clone公网。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_ingest_worker.py apps/api/mo_api/tests/unit/test_repo_ingest_adapter.py -q -m "not live_model" -p no:cacheprovider`。

**出口：** 环境变量无竞争、上游解析不阻塞父循环；若Windows进程树回收未验证，不启用该worker默认路径或max_inflight>1。

### T8：有界流水线、审批和重启集成（F-003/F-004/F-010/R-001～R-004）

**文件：** 新建 `services/repo_ingest_pipeline.py`、`tests/unit/test_repo_ingest_pipeline.py`、`tests/integration/test_repo_ingest_resume.py`；修改 `execute_context.py`、`execution_service.py`、`nodes/repo_ingest.py`、`services/preflight_service.py`、`config.py`、`tests/conftest.py`。

**接口：** `RepoIngestPipeline.run(task_id, repo_urls, goal, owner_id, plan_version) -> list[RepoOutcome]`；`RepoOutcome`包含input_position、repo_url、card/evidence引用、safe_error_code、needs_review。run只有在所有worker停止/排空后返回或抛出，结果按输入序号排序。

- [ ] 先以barrier fake验证clone(B)开始时embed(A)尚未结束，但embed并发最大1、write并发最大1、clone并发最大1、总在途≤配置；不用真实sleep的秒数断言并发正确性。
- [ ] 调度流程：claim record→load/ingest snapshot→select→启动embedding/index与已审批建卡→join→验证candidate→单事务publish。pipeline worker不直接append MOState、不共享SQLModel Session；Node只合并最终结果。
- [ ] 在途byte预算在load前预约、释放时归还；超大单repo独占，Chroma分批流式构造。模型建卡并发独立semaphore，不能因为repo并发2就自动增加API重试次数。
- [ ] ExecuteContext只增加运行期依赖（owner_id、plan_version、服务工厂），不将registry当作完成真相；record从DB恢复，不把大型digest塞进LangGraph checkpoint。
- [ ] 审批发生在协调者：预检发现缺缓存/需要扩索引或模糊付费重试时，停止派发、排空/取消其它worker，持久化needs_review，然后在repo_ingest顶层调用现有`interrupt`。payload包含安全reason/impact/requires_approval；不得在后台协程中抛GraphInterrupt后丢失checkpoint。
- [ ] `execution_service._persist_step_interrupt`从图interrupt中提取白名单安全原因/required_action，保留现有NodeEvent/API schema；模糊模型重试明确说明可能已有费用。approve只授权对应record/attempt；重复approve无第二次请求，拒绝保持现有终止语义。
- [ ] 对缺本地模型的默认路径，提供“停止并由部署者预置缓存”的下一步；本期不实现自动下载器，不能把普通clone授权误当模型下载授权。
- [ ] lease丢失：立刻停止新副作用/派发，取消worker，所有DB发布fenced；未结束的本地线程仅能写私有attempt，不能删除其正在写的目录。新owner不会复用未校验结果。
- [ ] 部分仓失败仍按现有研究边界记录safe errors和缺口；因审批阻塞不能转成“单仓失败后继续”。完整失败raise；成功结果完整重建repo_cards/evidence/ingested_repos，不允许“DB已有卡片而state为空”误判全失败。
- [x] 重启测试使用SQLite持久checkpointer和新ExecutionService实例，不能用现有MemorySaver冒充进程重启证明；覆盖snapshot后/index中/card输出后/publish后/checkpoint前五个窗口，以及活lease不抢占。2026-09-22：`AsyncSqliteSaver` 关闭后重开，新 `ExecutionService` 批准 `repo_ingest`。五个窗口与活 lease 测试通过。
- [x] 运行 `apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_ingest_pipeline.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/integration/test_repo_ingest_resume.py apps/api/mo_api/tests/integration/test_interrupt_resume.py -q -m "not live_model" -p no:cacheprovider`。2026-09-22 退出码 0（42 项，含上述窗口）。日志 `t8-windows-pytest.log` 在任务 scratch，不入库。

**出口：** 先以full+inflight1通过，再full+2，最后tiered+2；任一失败回退上一档，不一次开启所有优化。

### T9：性能、质量与故障验收（F-020）

**文件：** 完善 `scripts/benchmark_repo_ingest.py`、fixture manifest；新建 `tests/unit/test_repo_ingest_benchmark.py`（验证计时/统计/离线边界，不写“自己造数据自己断言”性能测试）；记录 `docs/maintenance/<实际日期>-repo-ingest-performance-validation.md`。

- [ ] 按§5完成B0/B1/C数据、缓存状态、配置矩阵；先获得真实完整B1，再以相同输入交错A/B，保持LLM返回固定以隔离本地计算。另行实网验收才包含真实Git和LLM时间。
- [ ] 假输出扰动测试：删掉一个must-have文件应使质量gate失败；吞掉一个repo结果、改错source_uri、将一次失败计为cache_hit应使验收失败；phase wall time不能由并发stage耗时相加伪造。
- [ ] cold-index/warm-model阶段至少5组；大仓20次全任务若成本过高只报median/min/max，p95留给≥20次阶段样本。不得将不足样本的p95作为门槛证据。
- [ ] 选默认候选算法：先淘汰质量/故障门禁失败项，再淘汰RSS/延迟超限项，在剩余中选median最小且小仓达标者；若差异<5%，选并发更低/索引更完整者。tiered与full都不达性能门槛，保留full并报告瓶颈，GPU/远端另开授权切片。
- [ ] 缓存验收：相同输入第二次只验证manifest/必要查询，不clone、不重新计算已有embedding、不重复成功的card调用；改变一个文件只重算该文件变化块。模型指纹变化强制新namespace，不误用缓存。
- [ ] 完成聚焦套件后运行一次完整后端离线门禁：`apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider`。报告本次通过/失败/跳过数量与耗时，不复制旧数。
- [ ] 未改前端时不为文档跑前端构建；若实施中意外需要改变NodeEvent/API schema，先补后端model、web types/API与行为测试，并运行前端contract/unit/lint/build，此变更须在记录中明确。

**出口：** 性能达标、质量不退化、恢复安全三者同时满足才允许将tiered+2列为建议部署配置。

### T10：文档、开关、灰度和回退演练（F-004/F-010/F-020）

**文件：** `.env.example`、`README.md`、`docs/context/MO_Backend.md`、`MO_Tech.md`、`MO_Backend_Testing.md`、`MO_DevPlan.md`、`MO_Process.md`；更新第一阶段调研与本计划完成勾选，不覆盖原问题调查。

- [ ] 配置表同步默认/生效点/重启要求/运行中固定配置，明确MAX_BYTES仍不限制Git下载量、DEMO_MODE非禁网开关、MODEL_ROLE_EMBEDDING未因此接入仓库。
- [ ] 记录v2 index/manifest路径、legacy只读兼容、task删除、无自动下载、needs_review/显式重试语义和完整材料回退；测试文档修正真实Chroma与fake embedding的实际边界。
- [ ] 灰度顺序：新合成task→新公开仓任务（单独批准实网）→重复/恢复任务；历史运行中的task不切引擎、不改索引、不重写report。计划批准/execute依旧分开。
- [ ] 演练参数回退：max_inflight/card_concurrency回1、policy回full；已经开始的record不热改，排空后用新批准版本从snapshot重建完整v2 candidate，验证后切引用。不能退回有跨仓ID冲突的旧写入算法。
- [ ] 演练代码回退：停服务并确认无worker写入，成套备份代码/主库/checkpoint/task目录；旧版没有v2读取能力时恢复成套备份或继续维护兼容reader，不能只回滚代码后假设其能读v2。新增表可保留，禁止在回退脚本自动DROP/删除快照。
- [ ] 执行链接/配置消费者扫描、`git diff --check`、相关文件diff核对；Process写实际日期、命令与结果、未执行的live范围。运行日志、业务素材留在忽略目录，只有脱敏摘要入文档。

**出口：** 一页交接可定位测量结果、启用配置、恢复/回退步骤和剩余限制；不把未运行GPU/外部模型描述为支持或验收完成。

## 5. 性能基准规范与可执行命令

### 5.1 样本与黄金集合

| 样本 | 输入设计 | 用途 |
|---|---|---|
| small | 约300块、80文件、多种必须材料 | worker固定开销、小仓回退 |
| medium | 约4000块、900文件、多语言/深路径 | 常规吞吐、来源/覆盖 |
| large | 约28000块、5000文件、长JSON/生成文件/源码混合 | RAGFlow量级、RSS/选择收益 |
| mixed-5 | 1个large+1个约10000块+medium+small+受控失败repo | 调度、失败统计、背压 |
| recovery | 中途失败/取消、1个文件变化、相同材料再运行 | task内缓存和幂等 |

合成文本需有自然语言/源码/JSON，不用同一字符串重复28000遍导致虚假100%缓存命中。seed固定；每文件hash、chunk数量、平均/分位token、重复率、目录/语言比例写manifest；可复用§6原64块探针做局部吞吐参照，但不能提交历史源码片段。

真实公开仓基准必须固定commit；材料没有本地完整快照时，取得下载/时间授权后采集，保存在受控临时目录，不使用现存有冲突Chroma拼出“全量”材料。为每仓建立至少10个gold查询（安装/入口/核心机制/测试/examples/配置/限制等），包含中文与英文；must-have文件由人工/确定性已知fixture标签确认。总数至少40查询，不能只测goal一个问题。

### 5.2 CLI契约（由T1/T9实现，当前尚不可执行）

从仓库根运行；脚本内部加入`apps/api`模块路径，不要求持久修改环境变量。

```powershell
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic --scenario large --variant full-serial --repeats 5 --strict-offline --output output/benchmarks/repo-ingest/full-serial.json
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic --scenario mixed-5 --compare full-serial,tiered-serial,full-pipeline,tiered-pipeline --repeats 5 --paired --strict-offline --output output/benchmarks/repo-ingest/paired.json
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic --scenario recovery --variant tiered-pipeline --repeats 5 --strict-offline --output output/benchmarks/repo-ingest/recovery.json
```

`full-serial`为B1，`tiered-serial`只改selection，`full-pipeline`只改调度，`tiered-pipeline`组合。B0须在修改前保存同样的基准摘要，或者用独立旧checkout读取固定fixture；不得反复改当前源码来采基线。

`--output`先校验解析后的路径位于workspace的`output/benchmarks/repo-ingest/`或用户明确指定的临时根；不允许覆盖生产runtime。缺模型缓存/访问网络尝试/输出路径越界分别返回非零和稳定错误码。命令只有在T1已实现且本地模型已获授权预置时运行，不自动安装或下载。

### 5.3 输出字段与对比方法

每次run输出：variant、source/config/model hashes、sample counts、开始时间、总墙钟、stage metrics、每仓结果、cache hits/misses、gateway逻辑调用数、RSS峰值、CPU采样、事件循环延迟、磁盘bytes、失败/审批/重试数、quality metrics、软件/硬件版本。

并发任务的各stage总CPU工作时间可以大于节点墙钟；必须分别报告，不能把stage求和叫总耗时。速度提升=`median(B1)/median(C)`；时间下降=`1-median(C)/median(B1)`；同时列绝对秒差。

暖缓存分为暖模型、暖digest、暖embedding、完整repo已完成四档；每档有独立输出，不混报。LLM fake基准只证明本地提速；有批准的真实模型/网络试验单独标live，费用与HTTP重试也单独计数。

## 6. 风险登记与回退措施

| 风险/触发 | 预防/检测 | 回退或停止动作 |
|---|---|---|
| 分层漏掉关键证据 | must-have+Recall/nDCG、逐仓清单、goal特指文件 | 停tiered，从保留snapshot构建full；超预算先interrupt |
| 新旧embedding或chunker混用 | fingerprint +维度+namespace校验 | 拒绝写入/读取混合空间，保留旧published引用 |
| Chroma构建成功但DB提交失败 | candidate不可见、manifest最后发布 | 复用已校验缓存重建/对账，绝不只看card存在 |
| CPU争用或内存超限 | 单embedding、双预算背压、RSS/loop lag | inflight/card并发降1；保留选择优化单独验证 |
| worker挂死/子git残留 | deadline、固定进程树身份、取消测试 | 停新派发并回收自有进程树；不误杀其它用户进程 |
| 旧owner线程继续写 | attempt隔离+SQLite lease fencing | 不发布旧candidate；确认排空后再清理其临时目录 |
| 模型请求已发但结果不明 | durable card running/output边界 | needs_review；明确批准新attempt才重试 |
| 缓存损坏/磁盘不足 | hash校验、原子replace、写入错误分类 | 不标completed、不删除旧可用snapshot；提示恢复/释放资源 |
| 旧task迁移/回滚不兼容 | legacy reader、v2新task、成套备份 | 不自动迁移活跃task；代码回退需配套数据兼容检查 |
| 基准有偏/假加速 | B1正确基线、固定样本、成对AB、同成功仓数 | 重新测量/报告未达标；不以跳过、失败或fake替代真实性能 |

## 7. 本计划交接状态

- [x] 第一阶段完成代码、数据、已安装依赖与官方资料调研。
- [x] 用户确认推荐主线，仅授权编写详细计划。
- [x] 已明确阶段/文件/接口/依赖、测试与基准、风险/回退。
- [x] T1～T7 与 T8 的调度/发布路径已有离线实现。2026-09-22 已用 SQLite checkpointer 和新 ExecutionService 跑完 snapshot 后、index 中、card 输出后、publish 后、checkpoint 前五个窗口，以及活 lease 不抢占。
- [x] 全量性能A/B、GPU、外部embedding、真实报告链验收均未运行。性能目标未宣布达成。

映射需求：F-003/F-004/F-005/F-009/F-010/F-012/F-020、R-001～R-004；不新增无出处的PRD编号。后续执行前以届时工作区状态复核本计划，尤其用户已有修改、依赖版本与真实输入授权范围。
