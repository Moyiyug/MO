# 仓库调研性能改造：代码审阅与优化效果核查

日期：2026-09-22。审阅范围：`d56a975..3c4e710`（`feat/repo-ingest-performance` 分支，T1–T8 主体 + T9/T10 部分）。
审阅方式：**只读**。未修改任何产品代码、配置、索引或任务状态；未运行 live 模型、未重跑真实克隆、未提交任何内容。本文新增的量化结论由本地只读脚本或只读 SQLite 查询得出。

依据文件：

- 计划 `docs/superpowers/plans/2026-09-21-repo-ingest-performance.md`
- 验收 `docs/maintenance/2026-09-21-repo-ingest-performance-validation.md`
- 代码范围 `git diff --stat d56a975..HEAD`：56 个文件，+16,222 / −208 行

本文结构：§0 结论速览 → §1 改动概览 → §2 分块优化思路与效果 → §3 未达预期归因 → §4 优化方案 → §5 未做与未验证 → **附录 A 大仓耗时构成实测**（只读探针：时间构成、宽度扫描、Chroma 写入退化、记账开销，外加并发污染与测试套件耗时的排除性验证）→ **附录 B 新增代码缺陷排查**（8 处确定性缺陷、12 项已核对正常、3 项待确认，附最小修复集）→ **附录 C 打开 tiered 的 A/B 实测**（速度 −82.3% 达标；质量门禁 FAIL，含机制定位）。

---

## 0. 结论速览

| # | 问题 | 结论 |
|---|---|---|
| 1 | 改了什么 | 把「逐仓串行 `clone → 切块 → Chroma 隐式向量化 → 建卡`」替换为「阶段清单 + 材料快照 + repo 作用域分块身份 + 显式本地向量化 + task 内向量缓存 + 候选索引原子发布 + 有界调度 + 建卡幂等」。新增 17 个模块，改 12 处既有文件 |
| 2 | 分块优化思路 | 分两条独立线索：**身份**（去重/可缓存/可恢复）与**数量**（分层选择）。**分块窗口本身未改**，仍是 1500 字符 / 200 重叠 |
| 3 | 时间优化效果 | **未证明，且默认配置下不可能有收益。** `REPO_INDEX_POLICY=full`、`REPO_INGEST_MAX_INFLIGHT=1`、`REPO_CARD_CONCURRENCY=1` 三项性能开关默认全关；小样本实测 `index` 占 99% 的总耗时，四个变体差异 ≤3.4% |
| 4 | 摄取成功率 | **无生产数据。** 业务库只有 2026-09-21 的两个旧任务，`repo_ingest_records` 表尚未创建，说明改动后从未启动应用。离线回归 1410 项全绿只证明正确性 |
| 5 | 效果为何不佳 | 已定位 10 条原因，其中 5 条是**测量方法问题**（不是代码问题），4 条是**开关默认关闭**，1 条是**成本结构本身**（见 §3） |
| 6 | 最大可行杠杆 | **分层选择**。合成 `large` 实测：28,266 块 → 5,000 块；**墙钟中位 570.50 s → 100.91 s（−82.3%，5.65×，省 7.8 分钟）**，超过计划 50% 目标 |
| 7 | 大仓时间去哪了 | **94% 是 ONNX 前向推理**：28,266 块 × 256 token ÷ 约 14k token/s ≈ **507 秒**串行算完。索引写入只占 2%、新增记账只占 0.3%（见附录 A） |
| 8 | 为什么不能靠"调参"救 | 前向成本 ∝ **补齐宽度**而非真实内容长度（256→64 可快 5.1×，但会丢更多内容）。CPU 路径已近上限，只剩三条路：**少切块 / 换算力 / 换长窗口模型** |
| 9 | 新增代码有无缺陷 | **有 8 处**：4 处"配置存在、测试覆盖、生产未接线"（背压、执行权检查、计算预算；digest 常驻无界）＋ 2 处验收守卫弱化 ＋ 静默降级 ＋ 子进程环境过度继承。另有 12 项已核对为正常，3 项待确认（见附录 B） |
| 10 | 打开开关后能不能转默认 | **不能。**速度达标（−82.3%），但用**计划自己的 `check_must_have`** 判定，`large` 场景 **FAIL `MUST_HAVE_MISSING`** —— 9 个 must-have 漏 2 个（`examples/quickstart.py`、`tests/test_main.py`）。需先修 policy 四项（见附录 C） |

一句提醒：**本轮交付的是"能安全开快的能力"，不是"已经开快的系统"。**计划自身也这样定性，问题是这个定性没有反映到任何可观测产出上（T9 勾选 0/7）。

---

## 1. 改动概览

### 1.1 提交脉络（`d56a975` 之后）

| 提交 | 内容 |
|---|---|
| `e560f50` | T1 阶段计时 + 离线基准桩 |
| `05b4296` / `53730c1` | T2 快照、摄取记录、lease fencing |
| `4476e3b` / `95708b8` | T3 repo 作用域分块身份 + 本地向量缓存 |
| `e85a203` / `765a151` | T4 建卡 prepare/infer/commit 与 needs_review |
| `9593ba1` / `57f64b2` | T5 分层索引策略与完整回退 |
| `5f1de9f` / `cbf1aca` | T6 逐仓代码理解来源 |
| `4bee276` / `d929e17` | T7 隔离摄取 worker |
| `476cf36` / `c15704a` | T8 有界摄取流水线与重启 |
| `17567ac` `b869501` `4419148` | 五个持久窗口、已审批重试、审批拒绝修复 |
| `4d9a13e`…`3c4e710`（5 个 docs） | 验收与门禁记录 |

### 1.2 新增模块与职责

| 新文件 | 行数 | 职责 | 工作逻辑 |
|---|---:|---|---|
| `models/repo_ingest.py` | 180 | 契约类型 | `RepoIdentity / RepoChunk / IndexSelection / RepoHit / StageMetric` 为 frozen dataclass（纯计算结果）；`RepoIngestRecord` 为 pydantic 持久边界。另含 `canonical_source_uri()`：统一 host 小写、剥 `.git`/`#frag`/query、**拒绝带凭据的 query**；`resolve_revision()` 只承认 40 位 SHA，分支名永不当 commit |
| `storage/repo_ingest_tables.py` | 54 | 持久表 | `repo_ingest_records`；`stages / selection / metric_summary / card_output` 走 JSON 列；唯一键 `(task_id, plan_version, canonical_source_uri)` |
| `storage/repo_ingest_repository.py` | 889 | 阶段状态机 | 短事务 + `claim_stage / complete_stage / mark_needs_review` 的 **CAS**（同事务内校验 task 处于 EXECUTING、lease owner 未变、未过期、`attempt_id` 匹配，再 CAS `revision_counter`）；`list_by_task` |
| `storage/repo_snapshot_store.py` | 123 | 材料快照 | task 内 gzip JSON，ref = 内容哈希；写临时文件 + `fsync` + `os.replace`；路径边界校验；损坏返回 `SNAPSHOT_INVALID` |
| `storage/repo_embedding_cache.py` | 191 | 向量缓存 | task 内独立 SQLite，主键为 cache key，值为 FP32 小端 BLOB + dimension + payload hash；批内短事务；**payload 不一致视为冲突，不覆盖** |
| `storage/repo_chunking.py` | 71 | 分块身份 | `chunker-v1`，窗口仍是 **1500/200**；ID = `sha256(canonical, digest_hash, locator, ordinal, chunker_version, content_hash)` |
| `adapters/embeddings/local_repo_embedding.py` | 206 | 本地向量化 | 只打开**已存在**的 Chroma ONNX MiniLM 缓存，缺失抛 `EMBEDDING_MODEL_CACHE_MISSING`，**永不下载**；batch 32、截断+补齐到 **256 tokens**、mean-pool + L2；每批校验 dtype/shape/finite |
| `services/repo_ingest_metrics.py` | 105 | 阶段计时 | `measure_stage()` 单调时钟上下文管理器；`safe_progress()` 只产生白名单文案 |
| `services/repo_index_policy.py` | 607 | 分层选择 | 纯函数、不碰网络/模型/DB。必需层（README/许可/依赖清单/入口/goal 点名）→ 覆盖层（每类别与每顶层目录保代表）→ 预算层。命中"goal 不可识别 / 布局不可识别 / 源码目录无代表 / 必需层已超预算"**任一条即整体回退 full** |
| `services/repo_ingest_service.py` | 624 | 单仓协调 | `prepare_repo_card()` 纯函数产出草稿 → `infer_repo_card()` 只走已有 recipe → `commit_repo_result()` 单事务绑定卡片+证据+`published_collection`。先持久化 `running + input_hash + recipe/profile/prompt 版本`**再**发请求；返回后可校验即复用；分不清结果 → needs_review |
| `services/repo_ingest_pipeline.py` | 181 | 有界调度 | 四类信号量：`CLONE_WORKERS=1`、`EMBED_WORKERS=1`、`INDEX_WRITERS=1`、`card=REPO_CARD_CONCURRENCY`，外加 `inflight`；按 UTF-8 字节双重背压；worker 只回传结果，由单一 owner 合并 |
| `adapters/repo_ingest/worker.py` + `worker_client.py` | 260+487 | 子进程隔离 | 父进程 spawn 固定 `sys.executable -m mo_api.adapters.repo_ingest.worker`、`shell=False`；token 只经子进程 env；stdin/stdout 传有限 JSON；deadline → terminate → kill → 进程树回收 |
| `services/repo_ingest_acceptance.py` | 39 | 质量负例 | 拒绝缺 must-have、少报仓库、错误 `source_uri`、把失败当 cache hit |
| `scripts/benchmark_repo_ingest.py` | 297 | 离线基准 | 4 变体 × 场景 × repeats；`--strict-offline` 先查本地模型缓存并劫持 httpx/urllib；JSON 原子写出 |
| `tests/helpers/repo_ingest.py`、`tests/fixtures/.../manifest.json` | 591+969 | 合成样本 | 固定 seed 生成 small/medium/large；`DeterministicFakeEmbeddingFunction` |

### 1.3 被修改的关键文件

| 文件 | 改动 | 说明 |
|---|---|---|
| `workflows/nodes/repo_ingest.py` | +579 | 节点重写：v2 路径在 `plan_version is not None` 时启用（生产恒真，取自最新 plan 行的 version）；四类 hook 交给 pipeline；缺模型缓存时 **interrupt 审批** 而非下载 |
| `storage/vector_store.py` | +659 | 新增 `build_candidate()`（显式向量 + 缓存 + 清单 XOR 校验）、`query_repo()`（按 `source_uri` 过滤、读已发布集合）；**`add_chunks()` 旧路径行为未变**，仍用 `f"{path}::{idx}"` |
| `workflows/nodes/code_understanding.py` | +614 | 新增 v2 逐仓来源契约 `{"repositories":[{repo_url, core_modules, execution_path}]}`，prompt 带 `## repo <url>` 分节；旧单对象 schema 仅留给 legacy |
| `agents/repo_card.py` | +369 | 拆成 `prepare / infer / commit` 三段，证据改为先收集候选再于提交时映射真实 ID |
| `adapters/repo_ingest/gitingest_adapter.py` | +141 | 新增错误分类 `RepoIngestTimeout / RepoIngestSizeLimit / RepoIngestWorkerError`；构造可注入 `max_bytes / include / exclude`；支持 worker 委派 |
| `services/execution_service.py` | +40 | 从最新 plan 行取 `plan_version` 注入 `vector_store_factory`；interrupt payload 走白名单 `_whitelist_interrupt()` |
| `config.py` / `.env.example` | +17 / +18 | 新增 7 个配置项（见 §1.4） |
| `storage/db.py` / `repositories.py` | +1 / +2 | 注册新表；`TaskRepository.delete_bundle` 纳入新表 |
| `tests/conftest.py` | +76 | 新增 `fake_repo_vector_embedding` 夹具：repo/vector 普通测试用确定性 384 维假向量，真实 ONNX 只留给性能 CLI |

### 1.4 配置默认值（决定是否真的有收益）

| 配置 | 默认 | 含义 |
|---|---|---|
| `REPO_INDEX_POLICY` | **`full`** | `tiered` 是显式试验，不默认 |
| `REPO_INDEX_MAX_CHUNKS_PER_REPO` | `5000` | 仅 tiered 使用的软预算 |
| `REPO_INDEX_APPROVED_SECONDS` / `_SECONDS_PER_CHUNK` | `180` / `0.05` | 超预算先审批 |
| `REPO_INGEST_MAX_INFLIGHT` | **`1`** | 1 时 pipeline **完全无重叠** |
| `REPO_INGEST_MAX_BUFFER_BYTES` | 64 MiB | 背压 |
| `REPO_CARD_CONCURRENCY` | **`1`** | 建卡不重叠 |
| `REPO_INGEST_WORKER_TIMEOUT_SECONDS` | `180` | 子进程总预算 |

另有一个**不在配置里**的开关：`worker_client.ISOLATED_WORKER_ENABLED = False`（硬编码常量，`tests/unit/test_repo_ingest_worker.py:302` 还断言它保持 False）。也就是说 T7 的子进程隔离是**测试专用路径**，生产永不生效；`.env.example` 也没有对应变量。

### 1.5 生产调用链（改动后）

```text
ExecutionService._build_execute_context
  PlanRepository.get_latest_row → plan_version
  vector_store_factory(tid) → TaskVectorStore(tid, plan_version=…)
        │
repo_ingest 节点
  ├ 缺本地 ONNX 缓存 → interrupt(EMBEDDING_MODEL_CACHE_MISSING)
  ├ 已发布(plan_version + published_collection + card_id) → 直接读回卡片，跳过
  └ RepoIngestPipeline(max_inflight, max_buffer_bytes, card_concurrency)
        clone  ── RepoIngestWorkerClient(默认关闭) / 进程内 gitingest ──→ RepoDigest
                  └ _persist_snapshot → runtime/indexes/<task>/repo_ingest/snapshots/<hash>.json.gz
        embed  ── 占位（真正向量化发生在 write 内）
        write  ── _content_for_index(select_index_content)
                  └ TaskVectorStore.build_candidate
                        iter_chunks(RepoIdentity, content)   # repo 作用域 ID
                        → RepoEmbeddingCache.get_many        # 命中即省算
                        → LocalRepoEmbedder.embed_documents  # 仅算 miss，measure_stage("embed")
                        → collection.add(ids, documents, embeddings, metadatas)  # 显式向量
                        → _verify：count + ID 集合 + 清单 XOR  # 不通过则 CANDIDATE_VERIFY_FAILED
        card   ── RepoIngestService.run_serial_card
                  prepare_repo_card → (已完成的 input_hash 可复用)
                  infer_repo_card → commit_repo_result（卡片+证据+发布 同一事务）
                  结果不明 → needs_review → interrupt 审批 → approve_card_retry

code_understanding 节点
  query_repo(source_uri, goal, 5) × 每仓 → 逐仓分节 prompt → 模型一次调用 → 逐仓归因
```

---

## 2. 分块优化思路与效果评估

### 2.1 思路：两条互不相干的线索

**线索 A —— 分块身份（正确性 + 可缓存）。**
旧 ID 是 `f"{path}::{idx}"`，跨仓同名文件必然相撞。新 ID 是 `sha256(canonical_source_uri, digest_hash, locator, ordinal, chunker_version, content_hash)`。这条修的是**数据丢失**，不是速度。

我复核了旧索引的实际后果（只读查 `output/benchmarks/...` 之外的原任务索引）：`locator='README.md'` 只有 26 条——LangChain `::0`、RAGFlow `::1–13`、Verba `::14–25`。RAGFlow 的 `::0`、Verba 的 `::0–13`、以及 private-gpt 的整份 README 都在 Chroma 静默忽略重复 ID 时被丢弃。**新 ID 会让索引变大而不是变小**——这是修复，不是优化。

**线索 B —— 分块数量（速度）。**
唯一减少工作量的机制是 `repo_index_policy.select_index_content()` 的分层选择：把文件**整份保留或整份延后**，按类别/目录保代表，软预算默认 5000 块/仓。**分块窗口（1500/200）没有改**，`chunker-v1` 与旧 `_chunk_text` 逐字相同。

结论：所谓"分块优化"，对速度真正有意义的只有线索 B，而它默认关闭。

### 2.2 分层选择的实测减量

用固定 seed 的合成样本直接调用 `select_index_content(digest, "检查入口与安装方式", 5000, policy)`（我的只读测量）：

| 场景 | 文件 | 全量块数 | `full` 选中 | `tiered` 选中 | 延后块数 | 减量 |
|---|---:|---:|---:|---:|---:|---:|
| small | 80 | 309 | 80 文件 / 309 块 | 80 / 309 | 0 | **0%** |
| medium | 900 | 4,066 | 900 / 4,066 | 900 / 4,066 | 0 | **0%** |
| large | 5,000 | 28,266 | 5,000 / 28,266 | **866 文件 / 5,000 块** | 4,134 | **−82.3%** |

关键含义：**当整仓块数 ≤ 5000 时，tiered 与 full 完全等价**（预算层会把剩余文件全部填回）。只有超过预算的大仓才被裁。对照真实仓库：RAGFlow 27,556 块、LangChain 9,855 块会被裁；private-gpt 4,035、Verba 319 不受影响。

按当前实测吞吐（约 54 块/秒）线性推算：

| | 分块数 | 推算 index 墙钟 |
|---|---:|---:|
| 全量五仓 | 41,765 | ≈ 773 秒 |
| 分层后（5000/仓预算） | ≈ 14,354 | ≈ 266 秒 |

即 index 阶段约省 507 秒。以原失败执行 1,337.6 秒为参照，节点总时长推算约从 1,337.6 秒降到 831 秒（**约 −38%**），刚好压到计划 30% 的门槛线上。
（口径：合成样本 + 线性外推，**不是实测结果**；分层质量门禁尚未跑，未验证关键证据召回。）
→ **已被附录 C 的实测替代**：真实 A/B（同一语料、严格串行、各次独立落盘）测得合成 `large` 中位墙钟 **570.50 s → 100.91 s（−82.3%）**，与本节按块数的推算吻合到小数；但同一实测发现 **must-have 门禁 FAIL**，所以质量侧结论必须看 C.6，不能只看本节。

### 2.3 实测计时：`index` 就是全部

`--strict-offline` 合成 small（80 文件 / 309 块，本地 ONNX 已在缓存）四次变体各 2 次，退回码全 0：

| 变体 | 中位数 | 相对 `full-serial` |
|---|---:|---:|
| `full-serial` | 6.55 s | — |
| `tiered-serial` | 6.52 s | −0.5% |
| `full-pipeline` | 6.33 s | −3.4% |
| `tiered-pipeline` | 6.36 s | −2.9% |

阶段拆解（`full-serial-small.json` 的 5 次原值）：

| 阶段 | 单次耗时 | 占比 |
|---|---:|---:|
| `ingest` | 0.0026–0.0072 ms | ≈ 0% |
| `split` | 0.33–0.88 ms | ≈ 0% |
| **`index`** | **5,426–5,970 ms** | **99%** |
| `card` | 0.0011–0.0013 ms | ≈ 0% |

两点必须说清楚：

1. **这个 `ingest` 不是克隆**，只是 `dict(content)`；`card` 只是 `len(digest.content)`。基准里的 clone/card 都被桩掉了，所以 99% 是设计使然，不能读成"克隆免费"。
2. 309 块 / 5.7 秒 ≈ **54 块/秒**，与研究阶段 60.81 块/秒的探针一致。这说明吞吐由**块数**决定。

### 2.4 报错率

- 离线回归（计划记录，命令见验收文档）：`1410 passed, 3 deselected`，退出码 0，1252.18 秒。我独立跑了 `--collect-only`，得到 **`1410/1413 tests collected (3 deselected)`**，与记录一致。窗口改动前为 `1397 passed`，即新增 13 项、耗时 +291 秒。
- **那 +291 秒不是新增测试造成的**：我单独跑了 8 个新增 repo-ingest 测试文件（`test_repo_vector_store` / `test_repo_ingest_service` / `_repository` / `_pipeline` / `_worker` / `test_code_understanding_sources` / `test_repo_ingest_resume` / `test_repo_index_policy`），133 项全部通过，**最长单例 4.61 秒**（`test_hash_or_extra_key_does_not_publish`），耗时前列全是 worker 子进程与超时用例（0.77–4.61 s）。所以套件从 961 s 涨到 1252 s 更像**机器状态波动**，而不是新增用例变重。详见 A.7。
- 四个 benchmark 变体 `--strict-offline` 全部退出码 0；small 两次内容哈希一致（`612142003c…c5d7`）。
- **生产报错率：无数据。** `runtime/mo.db` 只有 2 个任务（均为 2026-09-21 的旧任务），`repo_ingest_records` 表不存在，`runtime/indexes/**/embedding_cache.sqlite3` 数量为 **0** —— 三条独立证据一致指向：**改动后应用从未以新代码启动过**。
- 因此"成功率"既没有提升也没有回归的观测；只能确认离线测试未回归。

### 2.5 那 5 个跑了一半的 large 基准

`output/benchmarks/repo-ingest/_work/` 留了 5 个 large 规模的候选目录（合计 1.84 GB，已被 `.gitignore` 的 `output/` 覆盖）：

| repeat | 块数 | 索引体积 | 写入起点 (UTC) | 写入终点 | 跨度 |
|---|---:|---:|---|---|---:|
| 0 | 28,272 | 335.8 MB | 16:15:47 | 16:26:41 | **654 s** |
| 1 | 28,272 | 335.7 MB | 16:15:53 | 16:35:08 | **1,155 s** |
| 2 | 28,272 | 335.7 MB | 16:15:59 | 16:43:35 | **1,656 s** |
| 3 | 28,272 | 335.8 MB | 16:16:04 | 16:52:03 | **2,159 s** |
| 4 | 25,006 | 305.5 MB | 16:16:10 | 16:59:44 | **2,614 s**（未完成） |

三个可核实的事实：

1. **5 个 run 是并发的**，起点彼此相差不超过 23 秒。同一台 8 物理核机器上 5 份 ONNX 向量化作业互相争夺 CPU，跨度从 654 s 单调拉到 2,614 s。**这组计时不可用。**
2. **跑的是 `full`**（28,272 ≈ 全量 28,266 块），不是 `tiered`。也就是说**最大的那个杠杆在这个基准里根本没被打开**。
3. **JSON 摘要没写出来**（写入发生在 `for` 循环之后，会话中断即丢失），符合验收文档的说法。这暴露了基准工具的设计缺陷：**每轮结果只在全部结束后一次性落盘**，中断等于全部作废。

### 2.6 效果小结

| 维度 | 状态 |
|---|---|
| 时间优化 | **未证明。**唯一有减量的 `tiered` 从未对大仓实测；测过的 4 个变体差异 ≤3.4%，且差异来自被桩掉的 clone/card 无重叠对象 |
| 报错率 | 离线 1410 项全绿（我复核了收集数）；**生产无观测** |
| 摄取成功率 | **无观测。**默认未开新 worker，超限/超时仍会二次克隆 |
| 计划自述 | T1–T7 勾选 100%；**T8 2/11；T9（性能、质量、故障验收）0/7；T10 5/11** |

---

## 3. 未达预期的原因：模块逻辑 + 归因

### 3.1 成本结构：为什么"减少分块尺寸"没用，"减少块数"才有用

这是整份报告最重要的一段。用真实 tokenizer 对合成语料逐块编码（只读测量）：

| 场景 | 采样块数 | 真实 token 中位数 | p95 | 最大 | 超过 256 token 的比例 | 截断浪费 |
|---|---:|---:|---:|---:|---:|---:|
| small | 309 | 614 | 740 | 984 | **96.4%** | 1.9% |
| medium | 1,500 | 610 | 733 | 989 | **98.1%** | 1.1% |
| large | 1,500 | 613 | 727 | 995 | **99.4%** | 0.4% |

（`LocalRepoEmbedder` 会 `enable_truncation(256)` + `enable_padding(256)`；我另外关掉截断/补齐测真实长度。"截断浪费"指算力空转；数值小说明**几乎每块都已被截到 256，没有补齐浪费**。）

由此得到三条硬推论：

1. **每块的计算量恒定 = 256 token，与块大小无关。** 把 1500 字符的块放大到 6000 字符，块数降 4 倍，但每块仍是 256 token → index 时间也降约 4 倍。这听起来是好事，但下一句就否掉了它：
2. **1500 字符的块只有前 256 token（约 42%）进入向量表示。** 放大块会把"计入向量的比例"从 42% 压到 11%，检索召回归零。所以**不能靠放大块提速**。
3. **反方向也不行**：改成 token-aware 的 256-token 切块可让每块 100% 进向量，但总块数会涨到约 8.3 万（large 语料约 1,650 万 token ÷ 198 步长），index 时间反而 ×3。

**结论：在"MiniLM 256 窗口"这个约束下，唯一安全的提速手段就是减少块数，即分层选择。** GPU 只是常数倍，重叠只是把克隆时间藏起来，缓存只在复跑时有效。

推论 1 已由**附录 A.2 的宽度扫描实验直接证实**：同一批分块只改截断/补齐宽度，前向耗时 256→128 快 2.30×、256→64 快 5.11×，即成本随**补齐宽度**线性变化，与真实内容长度无关。附录 A.1 同时给出各环节的绝对耗时占比（前向 93.5% / tokenize 4.1% / 索引写 2.1% / 记账 0.3%）。

### 3.2 为什么测不出收益：5 条测量方法问题

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| M1 | 基准测的是**旧写入路径** | `_index_content()` → `store.add_chunks()`，不是 `build_candidate()`；`TaskVectorStore` 未注入 `embedding_function`，走 Chroma 隐式默认向量 | 显式向量化、向量缓存、清单校验这些新代码**一个都没进基准**；B0 与 C 的差异面被砍掉一半 |
| M2 | 基准的 `clone` 是 `dict(content)`，`card` 是 `len()` | `benchmark_repo_ingest.py:143-147, 155-177` | pipeline **没有任何可重叠的对象**，`full-pipeline` 与 `full-serial` 必然接近；重叠收益被结构性抹掉 |
| M3 | large 的 5 次重复**并发执行** | 5 个 repeat 起点相差 ≤23 s，跨度 654→2,614 s | 计时被 CPU 争用污染，且违反计划"不无界 gather"的自我约束 |
| M4 | 每轮结果**只在末尾一次性落盘** | 写 JSON 在 `for` 循环之后 | 中断即全丢；大仓跑 40 分钟颗粒无收 |
| M5 | `mixed-5` 与 `recovery` **只声明未实现** | `manifest.json` 里 `"implemented": false`；`generate_synthetic_digest()` 对这两个场景直接 raise | 计划 §5.1 要求的"调度、失败统计、背压"与"中途失败/单文件变化"两场景**无法被测** |

### 3.3 为什么就算测了也未必有收益：4 条开关问题

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| S1 | 三个性能开关默认全关 | `config.py`：`repo_index_policy="full"`、`repo_ingest_max_inflight=1`、`repo_card_concurrency=1` | 生产拿到的收益**恰好为 0**；只有正确性修复 |
| S2 | `max_inflight=1` 时 pipeline 等价于原串行循环 | `RepoIngestPipeline.run()`：`inflight = Semaphore(1)`，`_one()` 全程持锁 | 参考实现的"重叠克隆与上一仓向量化"能力**在默认配置下不可达** |
| S3 | T7 子进程隔离**硬编码关闭** | `worker_client.py:36 ISOLATED_WORKER_ENABLED = False`，并有测试断言保持 False；`.env.example` 无该变量 | `gitingest_adapter` 里"外层 + `_run_ingest` 双重 set/restore `os.environ`"的竞争**依旧存在**；一旦有并发就会踩 |
| S4 | tiered 对小/中仓是恒等变换 | §2.2 实测 small/medium 延后 0 个文件 | "开着 tiered 也没坏处"是错觉：它只是**在 ≤5000 块时什么都不做** |

### 3.4 为什么成功率也没改善：2 条上游约束

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| U1 | 超限仍然二次克隆 | `gitingest_adapter._ingest_in_process`：`total_size > max_bytes` 时再调 `_run_ingest(lightweight)`；上游只有 `ingest/ingest_async`，**没有可拆分的 clone/read** | 大仓超 200 MB 上限时白付一次完整克隆；本地 `REPO_INGEST_MAX_BYTES=200000000` 使 RAGFlow 量级极易触发 |
| U2 | 超时仍然二次克隆 | `_should_retry_lightweight()` 保留原逻辑，新注释明确"不承诺因此省下 60 秒" | 原失败任务的 `llama_index` 60 秒超时路径**未被改变**；失败重试成本原样保留 |

### 3.5 可观测性缺口（让以上所有问题都无法从生产发现）

- `metric_summary` 字段在表与模型里都有，但 `repo_ingest_repository.py:557` 创建时写 `None`，**全仓没有任何写入点**。阶段耗时只在进程内存 `_RECORDED` 里，进程结束即消失。
- `safe_progress()` 进 NodeEvent 的文案是 `repo i/N stage=X p/t`，**不含耗时**。
- 后果：生产上若再出现"仓库调研很慢"，**依然只能看到节点级时间差**，无法区分是克隆、向量化还是写索引慢 —— 与改造前完全一样。计划 §10.2 要求的"分别计时 + 安全阶段/数量/**耗时**"只落地了前两项。

### 3.6 其余观察

- `_verify()` 会把整个集合 `get()` 回来（1000 条/页）并异或 28,266 个 sha256 片段。这是**新增的固定开销**，随块数线性增长；它买到的是"发布前可证明完整"，属于正确性成本，但没有被单独计量。
- `_compute_in_thread()` 每批新建线程；`embed` 阶段只在真正算 miss 时开启计时，缓存命中时**不会**产生 `embed` 指标 —— 指标口径会随命中率漂移。
- `tiered` 的回退条件很宽（goal 不可识别 / 布局不可识别 / 源码目录无代表 / 必需层超预算），任一命中即整体 full。这会让真实项目的减量**低于**合成的 82.3%。
- 节点内的 `_pause_for_window()` / `ctx.ingest_fail_window` 是测试缝（`execute_context.py` 注释已声明生产不设），但五个诊断点在做故障注入测试时也要占一个 interrupt 额度，与真实审批共用通道。

---

## 4. 优化设计方案

按"收益 / 代价 / 前置风险"排序。

### 方案 A（首选）：把 tiered 作为**默认**并补质量门禁

- **已实测的速度收益（附录 C）**：合成 `large` 中位墙钟 **570.50 s → 100.91 s（−82.3%，5.65×）**，超过计划 50% 目标；且两次运行极差仅 0.53%/0.71%。
- **实测的质量结论（附录 C.6）**：**当前 tiered 不通过 must-have 门禁** —— 用计划自带的 `check_must_have()` 判定，`large` 场景 FAIL（漏 `examples/quickstart.py`、`tests/test_main.py`）。
- **所以方案 A 的顺序必须反过来**：**先修 policy 四项 → 再跑质量门禁 → 才谈转默认**。四项见 C.7（must-have 并入必需层、修覆盖层代表选取、修剩余预算分配、复核 `minified` 整目录排除）。
- **做法**：修完后 `REPO_INDEX_POLICY=tiered` 方可进 `.env.example` 主位（代码默认值是否改，见风险）。
- **风险**：合成样本布局规整，真实仓可能命中"布局不可识别"而回退 full；门禁不过就不能开。
- **建议**：即使门禁通过，仍保留"代码默认 full、部署示例 tiered"的双轨，避免升级即静默改变索引语义；并把 `check_must_have` 接进基准 CLI 自动断言，否则本次这种失败会被"−82.3%"的好消息盖过去。

### 方案 B：修基准方法论（否则任何优化都无法被证明）

必须同时修，缺一条结论就不可信：

1. `_run_serial_once` / `_run_pipeline_once` 改走 `build_candidate()`，与生产一致；保留一个显式 `legacy` 变体用于 B0 对照。
2. clone 注入可控延迟（如 30–120 s 的 `asyncio.sleep`）与可控体积，让 pipeline 有真实的重叠对象。
3. repeats **串行**执行，或在 JSON 里记录 `concurrent_runs` 并在 >1 时拒绝出具中位数。
4. **每轮结束后立刻增量落盘**，中断不丢已完成的轮次。
5. 实现 `mixed-5` 与 `recovery` 两个场景（manifest 已声明，仅缺生成逻辑）。
6. 加一轮 `--warm-cache` 变体会话：同 persist_dir 连跑两次，让向量缓存命中率可观测 —— 目前工具的冷目录设计使缓存收益**在原理上无法被测**。

### 方案 C：把阶段耗时落库（低代价、高回报）

- **做法**：把 `repo_ingest_repository` 创建记录时的 `metric_summary=None` 改为写入本轮的 `recorded_metrics()`（脱敏只有 stage / ms / failed / counts），并在 NodeEvent 的 `safe_progress` 里追加 `elapsed_ms`。
- **代价**：约 1 个切片，不动状态机。
- **回报**：从今往后任何一次真实任务的慢，都能从库里归因，不必再靠时间差推断。这是**让 §3.2–3.4 那类问题不再复发**的唯一手段。

### 方案 D：重叠（`REPO_INGEST_MAX_INFLIGHT=2`）

- **收益上限**：clone/read 占节点耗时的比例。原任务约 565 秒非向量化时间中包含克隆，粗估上限 10–20%。
- **前置**：必须先解决 S3。因为一旦 `max_inflight>1`，`gitingest_adapter` 的进程内 `os.environ` 改写就会真正并发，可能让另一路 clone 读到错误的 Git 配置。
- **建议**：**先开子进程隔离，再开 inflight**。顺序反了就是拿正确性换速度。

### 方案 E：摄取成功率的三个小修

1. `MAX_BYTES` 前置为预算：在调用上游前按 `file_count`/估算体积先判，超限直接 `INGEST_SIZE_LIMIT`，**不再二次克隆**（U1）。
2. 超时路径改成"记录分类 + 受控失败"，把 `RepoIngestTimeout` 直接暴露给节点决定是否重试，而不是在适配器内自动再克隆一次（U2）。
3. 把"失败仓单列"落到 NodeEvent 的 `safe_error_code`，避免再出现"只发 RUNNING 日志、静默跳过"（原 `llama_index` 的行为）。

### 方案 F：模型窗口（中期，需先算账）

当前 1500 字符块只有 42% 进向量。两条路线都**不建议现在做**，但值得立项评估：

- 换 512/8192 窗口的模型：块数与每块 token 同时变化，需重新算 `块数 × 每块 token` 的总账，并承担向量空间变更与新索引重建。
- 保持模型、改切块：§3.1 已证明两个方向都会变慢或掉召回。

**唯一确定的结论是：不要为了提速去动块大小。**

### 方案 G：GPU / 远端（保持独立切片）

按 §3.1，二者都只是对"块数 × 256 token"这个乘积乘一个系数。在 tiered 把大仓压到 5000 块之后，index 阶段本就只剩约 90 秒，GPU 的边际价值大幅下降。**建议先做 A，再重新评估是否还需要 GPU。**

### 建议的执行顺序

```text
0. 附录 B 的最小修复集      —— 首次用新代码跑真实任务之前必须做完（见 B.5）
1. B（修基准方法论）           —— 不做这个，后面所有数字都不可信
2. C（阶段耗时落库）           —— 一小时级改动，换来长期可观测
3. A（tiered 质量门禁 → 默认）  —— 唯一被证明有效的提速手段
4. E（摄取成功率三小修）        —— 与 A 无冲突，可并行
5. S3 → D（隔离 worker → inflight=2；但须先修 B1-1/B1-2）
6. F / G                       —— 重新评估后再定
```

**依赖关系（不能反序）**：
- `B1-1`（背压）+ `B1-2`（执行权检查）必须**先于** `D`（`max_inflight>1`）——否则并发一开，内存无约束、取消后仍写满候选。
- `B1-3`（计算预算）必须先于 `S3`（启用隔离 worker）——否则子进程路径上更没有任何算力预算。
- `B1-5`（验收守卫）必须**先于** `A`（把 tiered 转默认）——否则质量门禁本身不可信。
- `B1-7`（静默降级）建议**先于首次真实运行**——第一次跑就会走这个分支。

---

## 5. 本轮未做与未验证

1. **未修改任何产品代码、配置、索引或任务状态**；未提交任何内容。
2. **未运行**：全量离线回归（引用计划记录的 1410 项；我独立复核了 `--collect-only` 的 1410/1413，并实跑了 8 个新增 repo-ingest 测试文件共 133 项，见 A.7）、真实 Git 克隆、live 模型、GPU、远端 embedding、完整大仓 20 次任务。
3. **未复现** large 的 C 对 B1：那 5 个 repeat 因并发污染不可用，我没有重跑（会再占 1.8 GB 磁盘与数十分钟 CPU）。附录 A 的耗时为**离线单进程探针**，不是一次真实大仓任务。
4. §2.2 的 −82.3% 与 §2.2 的 −38% 总时长，均基于**合成样本 + 线性外推**，不是真实仓库实测；分层质量门禁（must-have 召回）**尚未验证**。
5. §3.1 的 token 分布基于合成语料（1,200–1,500 块抽样）；附录 A 的耗时比例基于 `medium` 语料的 1,024 块。真实仓库的语言/字符构成不同，**中位数会变**，但"绝大多数块超过 256 token"这一结论与 `large`、`medium`、`small` 三个场景以及抽样前的研究阶段探针（48/64 块超窗）一致。
6. 未审计 `worker.py` / `repo_ingest_repository.py` 的全部 889+260 行实现细节，仅按调用点与关键不变量抽检；`code_understanding.py` 的 755 行只审了 v2 契约与 prompt 拼接。
7. 磁盘副产物：`output/benchmarks/repo-ingest/_work` 占 **1.84 GB**（已被 `.gitignore` 忽略，不会入库）；`runtime/indexes` 下 96 个任务目录、其中 92 个含 `repo_ingest/`，多为测试残留。
8. 附录 A 的五组探针脚本写在系统临时目录、测后即删；它们**不构成产品代码、不进入版本库**。探针样本为合成语料，不是真实公开仓。

---

## 附录 A — 大仓耗时构成实测（2026-09-22 追加）

针对"为什么大仓要跑这么久"补充的四组只读探针。样本取自合成 `medium` 的 **1,024 个真实分块**，模型为生产同款本地 MiniLM（86.2 MB ONNX）；探针只写入系统临时目录，未触碰仓库任何文件。

### A.1 时间花在哪里

| 环节 | 1,024 块实测 | 折算速率 | 外推到 28,266 块 | 占比 |
|---|---:|---:|---:|---:|
| tokenize + pad | 0.78 s | 1,312 块/秒 | ≈ 22 s | 4.1% |
| **ONNX 前向** | **18.38 s** | **55.7 块/秒** | **≈ 507 s** | **93.5%** |
| Chroma `add`（HNSW 写入） | — | 见 A.3 | ≈ 11 s | 2.1% |
| v2 记账（sha256 + json + 向量缓存往返） | — | 见 A.4 | ≈ 1.6 s | 0.3% |
| **合计** | **19.16 s** | **53.4 块/秒** | **≈ 535 s（约 9 分钟）** | 100% |

**结论：大仓耗时 94% 是 ONNX 前向。** 向量化不是"顺带的"，它就是全部工作。

### A.2 前向成本随"补齐宽度"线性增长，而不是随真实内容长度

同一批分块，只改 tokenizer 的截断/补齐宽度（其余不变）：

| 补齐/截断宽度 | 前向耗时 | 速率 | 相对 256 |
|---|---:|---:|---:|
| **256（生产值）** | 17.89 s | 57.2 块/秒 | 1.00× |
| 128 | 7.78 s | 131.7 块/秒 | **2.30×** 快 |
| 64 | 3.50 s | 292.4 块/秒 | **5.11×** 快 |

配合 §3.1 测得的"**96–99% 的分块真实 token 超过 256（中位 614）**"，得到完整机制：

- 每一块都被补/截到 **恰好 256 token**，所以**每块的计算量完全相同**，与块大小、与文件类型无关；
- 这 256 token 里，只有前约 42% 是真正被表示的内容，其余被截断丢弃；
- 因此**降低窗口**能线性提速（256→64 可快 5.1 倍），但会把已有 42% 的表示率进一步压低，属于用召回换速度；
- **放大分块**同样不省时间（每块仍是 256），只会让截断更严重。

**推论（对本机的判断）**：CPU 路径已接近实用上限——不是"没调优"，而是"没得调"。早先的线程探针也显示默认 ≈ 8 线程、2 线程反而更慢。剩余的提速手段只有三个：**减少块数（分层选择）**、**换更快的算力（GPU/量化）**、**换窗口更长的模型**。

### A.3 Chroma 写入随集合增长退化 2.4 倍，但绝对值很小

用随机 384 维向量隔离测 `collection.add`（不涉及模型），逐千条记录：

| 集合规模 | 每 1,000 条 | 速率 |
|---:|---:|---:|
| 1,000 | 161.6 ms | 6,188 向量/秒 |
| 5,000 | 213.8 ms | 4,677 向量/秒 |
| 10,000 | 257.9 ms | 3,877 向量/秒 |
| 20,000 | 333.5 ms | 2,998 向量/秒 |
| 28,000 | 400.8 ms | 2,495 向量/秒 |
| 30,000 | 383.7 ms | 2,606 向量/秒 |

首尾比 **2.4×**（典型的 HNSW 插入随规模退化）。但折算到 28,266 块只有 **约 11 秒**，占总耗时 2%。30,000 × 384 维目录占 **55.1 MB**（其中 `chroma.sqlite3` 5.9 MB）。
→ **写索引不是瓶颈**，此前"约 40 分钟墙钟"不能归因于此。

### A.4 v2 新增的记账开销可以忽略

| 项 | 28,266 块 | 速率 |
|---|---:|---:|
| `content_hash` + `chunk_id` + 清单分片（各一次 sha256/json） | 0.21 s | 134,544 块/秒 |
| 向量缓存 `put_many` | 0.67 s | 42,437 块/秒 |
| 向量缓存 `get_many` | 0.67 s | 42,205 块/秒 |
| **合计** | **1.55 s** | **≈ 前向的 0.3%** |

缓存文件（28,266 × 384 维 FP32）**10.2 MB**。
另测：`LocalRepoEmbedder` 构造 70–79 ms（含 86.2 MB 权重的 sha256），首次调用含 ONNX 会话加载 132–212 ms，后续调用 14–16 ms。
→ 之前怀疑的"清单 XOR 校验 / 缓存往返 / 重复建会话拖慢"**全部可以排除**。

### A.5 为什么那 5 次并发跑成了 654 → 2,614 秒

`onnxruntime` 的 `intra_op_num_threads` 默认是 **0**，即由 ORT 自行决定——本机取 **8（物理核数）**。基准的 5 个 repeat 在 8 物理核上并发，等于 **40 个线程抢 8 个核**。

| repeat | 跨度 | 相对 §A.1 单进程估算(535 s) |
|---|---:|---:|
| 0 | 654 s | 1.22× |
| 1 | 1,155 s | 2.16× |
| 2 | 1,656 s | 3.10× |
| 3 | 2,159 s | 4.04× |
| 4 | 2,614 s（未完成） | 4.89× |

最先完成的只比单进程估算高 22%（早期争用尚轻），最后完成的高 4.9×。逐轮递增的形态与"线程超额订阅 + 持续满载下的热降频"一致；**我无法把两者精确分开**，但可以确定的是：**这组数字不能作为任何性能结论**，且 5 次并发本身就违反计划"不无界 gather"的自约束。

### A.6 一句话回答

> 大仓慢，不是因为索引写得慢，也不是因为新加的记账、校验或缓存拖累；而是因为 **28,266 个分块要逐个做 256-token 的 CPU 前向推理，串行做完约 507 秒**。而每条分块被截断丢掉约 58% 的内容——**钱全花在算一个只用了 42% 的表示上**。要变快只有三条路：**少切块（分层选择）、换算力（GPU/量化）、换长窗口模型**。

### A.7 附带排除：离线测试套件的 +291 秒不是新增用例造成的

§2.4 记录全量离线回归从 `1397 passed / 961 秒` 变成 `1410 passed / 1252 秒`（+13 项、+291 秒）。看起来像"新测试很重"，实测不是。

我只跑了 8 个新增的 repo-ingest 测试文件（`-q -m "not live_model" --durations=15`）：

| 文件 | 说明 |
|---|---|
| `test_repo_vector_store.py` | 候选索引 / 显式向量 / 缓存 |
| `test_repo_ingest_service.py` | 建卡三段与 needs_review |
| `test_repo_ingest_repository.py` | 阶段 CAS 与 lease fencing |
| `test_repo_ingest_pipeline.py` | 有界调度与背压 |
| `test_repo_ingest_worker.py` | 子进程隔离与进程树回收 |
| `test_code_understanding_sources.py` | 逐仓来源契约 |
| `test_repo_ingest_resume.py` | 五个持久窗口 |
| `test_repo_index_policy.py` | 分层选择 |

结果：**133 项全部通过**，`--durations=15` 里 **最长单例 4.61 秒**，耗时前列全部是 worker 子进程与超时类用例：

| 用例 | 耗时 |
|---|---:|
| `test_hash_or_extra_key_does_not_publish` | 4.61 s |
| `test_leftover_grandchild_reaped_after_worker_exit` | 2.82 s |
| `test_cancel_removes_token_from_attempt_dir` | 2.60 s |
| `test_cancel_kills_synthetic_grandchild` | 2.56 s |
| `test_parent_event_loop_heartbeat_while_child_runs` | 2.07 s |
| `test_flag_on_uses_real_client_without_reentry` | 1.69 s |
| `test_real_child_git_env_override_keeps_parent` | 1.47 s |
| `test_synthetic_worker_normal_result_publishes_snapshot` | 1.44 s |

**结论**：这 8 个文件合计属分钟级，不可能解释 +291 秒。全量套件的耗时波动（961 → 1403 → 1252 秒，同一命令同一机）更像是**机器状态噪声**——其中包括 A.5 提到的 ONNX 线程超额订阅：若测试期间有其它 ONNX 作业（例如并发的基准 run）在跑，`test_repo_vector_store` 等会调用真实临时 Chroma 的用例会被显著拖慢。

**对后续的意义**：这正说明"用一次全量套件的总秒数当性能证据"是不可靠的；需要按 `--durations` 看分项，并确保测量窗口内没有并发的向量化作业。

---

## 附录 B — 新增代码缺陷排查（2026-09-22 追加）

对新增/改动代码做的一轮定向缺陷排查。**只读**，未改动任何文件。

### B.1 确定性缺陷（生产可达）

**B1-1｜背压配置在生产完全失效（中等）**
`workflows/nodes/repo_ingest.py:598-603` 构造 `PipelineHooks(clone=…, embed=…, write=…, card=…)`，**没有传 `estimate` 与 `byte_size`**，二者退化为默认 `lambda _x: 1`。
后果：`REPO_INGEST_MAX_BUFFER_BYTES`（64 MiB）**永不阻塞任何东西**；`_reserve` 每次只登记 1 字节，`max_reserved` 也永远停在个位数。计划 §3.2 要求的"按驻留 digest 原始 UTF-8 估计计入背压；一个超预算 digest 独占通道，禁止同时载入第二份"**未落地**。
对照证据：只有测试传了真实值（`tests/unit/test_repo_ingest_pipeline.py:112-113` 用 `2_000_000`）。

**B1-2｜向量化过程中的执行权检查是空转（中高）**
`storage/vector_store.py:276-280`：`_rights_ok()` 读 `getattr(self, "execution_check", None)`，为 `None` 时**直接返回 True**。全仓搜索：`execution_check` 只在 `tests/unit/test_repo_vector_store.py:606` 被赋值，**生产代码从不设置它**。
后果：`_build_candidate` 每批前/中/后的 3 次 `_rights_ok()` 判断恒真。计划 §3.4 说"旧线程/进程可能在取消后继续落文件，但只能写自己的不可见 candidate"——现在 lease 丢失或任务取消后，旧线程会把**整个候选集合（large 量级约 336 MB）写完**，直到 DB 层 CAS 才拒绝发布。资源与时长白付。

**B1-3｜嵌入计算预算从未生效（低中）**
`storage/vector_store.py:282-290`：`_reserve_compute` 读 `getattr(self, "compute_budget", None)`，同样只有测试赋值（`test_repo_vector_store.py:556/580/590`）。`EMBEDDING_COMPUTE_BUDGET_EXCEEDED` 在生产**不可达**。附带问题：`compute_budget` 未在 `__init__` 声明，是"按需贴上去"的属性，静态检查与可读性都差。

**B1-4｜节点内 digest 常驻内存无上限（中等）**
`workflows/nodes/repo_ingest.py:386/401/404/443`：`held` 与 `prepared_for` 只写不删——全文件搜索无 `del` / `pop` / `clear`。
后果：每个仓库的完整 `content` 字典在整个 `repo_ingest` 节点执行期间常驻（含 `while remaining:` 的全部轮次）。与 B1-1 叠加后，**内存占用不受任何配置约束**；真实仓库（RAGFlow 量级）5 仓任务可达数百 MB。

**B1-5｜两个验收守卫弱于其声明（中）**
- `services/repo_ingest_acceptance.py:28-32` `check_cache_accounting`：首句 `if failed and hit + computed + failed != requested` —— **当 `failed == 0` 时整段总和校验被跳过**。而"把一次失败计为 cache hit"的后果恰恰是 `failed` 变成 0；只要 `hit + computed == requested`，守卫就放过。对应测试 `test_failure_is_not_a_cache_hit(requested=4, hit=4, computed=0, failed=1)` 构造的是另一种场景（自相矛盾：`hit` 等于 `requested` 却同时声称有 1 个失败），并不覆盖计划 §T9 要求的"把失败算进 cache hit 应使验收失败"。
- `services/repo_ingest_acceptance.py:35-39` `phase_wall_time(stage_cpu_ms, wall_ms)`：函数体**完全忽略第一个入参**，恒返回 `wall_ms`。它是重言式，无法检测"把并发 stage 耗时相加当墙钟"。`stage_cpu_ms` 是死参数。对应测试 `assert phase_wall_time([300.0, 300.0], 300.0) == 300.0` 断言的是一个必真命题。

**B1-6｜`embed` 阶段指标与实际工作错位（低，但会误导后续分析）**
`repo_ingest_pipeline.py:102-105` 的 `embed` 信号量保护的是节点里的空实现（`_embed` 只做 `held[repo_url] = digest`），**真正的向量化发生在 `write` hook 内**（`build_candidate` → `measure_stage("embed")`）。因此 `active["embed"]` / `max_seen["embed"]` 恒为 0–1 且无意义，"embedding 单通道"实际由 `write` 信号量保证。另有 `vector_store.py:483` 只在**存在 cache miss 时**才开 `embed` 计时，命中率变化会让 `embed` 指标口径漂移。

**B1-7｜legacy 回退是静默的（中）**
`workflows/nodes/code_understanding.py:749-750`：当 `_published_urls` 返回空列表时**直接回退到 `_legacy_code_understanding`**。该路径把所有洞察归因给 `ingested[0]`（旧行为）。而全节点唯一与降级相关的日志在 `:375-379`，只在 `primary_repo == "unknown"` 时触发——**当 `ingested_repos` 非空但没有任何已发布记录时，降级不产生任何事件或日志**。也就是说"来源归因修复"可能在不被察觉的情况下失效，而生产环境目前恰好处于"从未用新代码跑过"的状态，第一次运行就会走这个分支的概率不低。

**B1-8｜子进程继承父进程全部环境变量（低）**
`adapters/repo_ingest/worker_client.py:308-321` `_child_env` 以 `{k: v for k, v in os.environ.items()}` 为基底，把 `OPENAI_API_KEY`、`QWEN_API_KEY` 等无关密钥一并交给 worker；worker 实际只需要 `GITHUB_TOKEN` 与 Git 变量。worker 是本地自有代码且默认关闭（`ISOLATED_WORKER_ENABLED = False`），故仅属不必要的暴露面。

### B.2 已核对为正常（列出以免被误判）

| 项 | 结论 | 证据 |
|---|---|---|
| 快照路径穿越与原子写 | 任务 ID / ref 白名单正则 + `relative_to` 边界 + 临时文件 fsync 后 `os.replace` | `repo_snapshot_store.py:93-123` |
| 快照哈希复核是否真被调用 | **是**。`_require_snapshot_file` 在标记 snapshot 阶段完成前调用 `verify_content_hash` | `repo_ingest_repository.py:818-830` |
| lease / 所有权 / CAS | 真 DB 条件：`_lease_matches` 联表校验 `TaskTable.status == "EXECUTING"` + `owner_id` + `expires_at > now`；`revision_counter` CAS 带重试与回读 | `repo_ingest_repository.py:786-840` |
| 向量缓存事务与冲突 | `BEGIN IMMEDIATE` + 逐行比对 payload hash，内容不一致抛 `EMBEDDING_CACHE_CONFLICT` 不覆盖；损坏行可替换；dimension/长度/有限性全校验 | `repo_embedding_cache.py:88-191` |
| `prepare_repo_card` 是否纯函数 | **是**。函数体内无 `Session`、无 `gateway`、无 `evidence_service`；三者只出现在 `infer_repo_card` / `build_repo_card` | `agents/repo_card.py:414-537`、`:596-606`、`:641-654` |
| v2 逐仓归因是否会挪用他仓结果 | **否**。`_attribute_v2` 按 `included` 白名单逐仓校验，重复 URL 只取首个，缺项/非法项记 gap；gap 以 `PENDING` + `MISSING` 强度落 evidence | `code_understanding.py:491-583` |
| 模型回传未知 repo_url | 被丢弃并使真实仓记 `missing_model_repo`，不会误归因 | 同上 |
| worker 的 token 处理 | 校验 token 不含 `\r\n\x00`；确认 token 不在 stdin payload 中；只经子进程 env；正常退出/超时/取消后都会 `_scrub_attempt` 擦除 | `worker_client.py:192-205/249-266/308-321/392-399` |
| 任务删除是否清理 v2 候选集合 | **是**。删除整个 `{chroma_index_dir}/{task_id}` 目录，覆盖 `repo_ingest/chroma/` | `services/task_service.py:47-58` |
| 生产是否会误触测试 failpoint | **否**。所有 failpoint 由 `self.failpoint` 门控，只可能在 `ctx.ingest_fail_window == "after_card_output"` 时被赋值，而 `ExecuteContext` 注释明确生产不设 | `repo_ingest_service.py:255/304/317/343/354-357`、`execute_context.py` |
| 上线是否会自动下载模型 | **否**。本地缓存缺失时抛 `EMBEDDING_MODEL_CACHE_MISSING` 并 interrupt 等待审批 | `local_repo_embedding.py:105-108`、`repo_ingest.py:334-354` |

### B.3 待确认（低置信，未证实，需实际用例定案）

1. **canonical 与原始 URL 的字符串形态不一致**：v2 侧 evidence / seed 的 `repo_url` 来自 `record.canonical_source_uri`（`code_understanding.py:88-93`），而 `repo_ingest` 写入 state 的 `ingested_repos` 用的是 plan 原始字符串。若原始 URL 带 `.git`、尾斜杠或大小写差异，两处字符串将不相等，可能影响下游按 `repo_url` 分组。**未找到实际发生不一致的用例**，标为【待确认】。
2. **`_read_records` 分页未显式排序**：`collection.get(limit=1000, offset=…)`（`vector_store.py:373-389`）未指定 order，理论上顺序不稳定会造成重复/漏读并触发 `CANDIDATE_VERIFY_FAILED` 误报。`_verify` 同时校验 count 与 ID 集合，因此**是显式失败而非静默损坏**。静态集合下风险低。
3. **发布失败的候选集合残留**：只有同名重建（`_reset_candidate`）或任务删除才会清除；不同 `attempt_id` 的重试会各留一份。计划 §3.3 的 `attempts/{attempt_id}/` 对账未实现。

### B.4 与"效果不佳"的关系

B1-1/B1-2/B1-3/B1-4 都属于**"配置项存在、代码里有对应分支、测试也覆盖了，但生产没有接线"**这一同一类问题——与 §3.3 记录的"开关默认关闭"是不同性质：前者是**漏接线**，后者是**有意保守**。这一类在 5 处出现（外加 B1-6 的指标错位、B1-7 的静默降级），说明 T9 未执行不只是"没测性能"，**也漏掉了集成层的一致性检查**。

### B.5 最小修复集与优先级

**最小修复集（首次用新代码跑真实任务之前必须完成）＝ B1-1 + B1-2 + B1-7。** 理由：这三项在第一次真实运行时就会被触发，且后果是"白烧 CPU/内存 + 结果归因悄悄错"。

| 优先级 | 缺陷 | 改哪里 | 改法要点 | 工作量 | 是否需拍板 |
|---|---|---|---|---|---|
| **P0** | B1-7 静默降级 | `code_understanding.py:749-750` | 回退 legacy 前 `publish_node_event` 一条 `code understanding: legacy attribution (no published plan index)` | 极小 | 否 |
| **P0** | B1-1 背压失效 | `nodes/repo_ingest.py:598-603` | 传 `byte_size=lambda d: sum(len(v.encode("utf-8")) for v in d.content.values())`，`estimate` 可先给保守值（clone 后代码已按 `actual` 补登记） | 小 | 否 |
| **P0** | B1-2 执行权检查空转 | `nodes/repo_ingest.py`（构造 `TaskVectorStore` 处） | 把 `execution_check` 接到一个廉价闭包：查 task 状态 + 当前 lease owner/expiry；仓储层已有等价条件可复用 | 小–中 | 否 |
| **P1** | B1-3 计算预算未生效 | `nodes/repo_ingest.py` | 二选一：接上 `compute_budget`（来源需定义），或**删掉** `_reserve_compute` 与 `EMBEDDING_COMPUTE_BUDGET_EXCEEDED` 以免留假守卫 | 小 | **是**（保留还是删除） |
| **P1** | B1-4 digest 常驻 | `nodes/repo_ingest.py:386/401/443` | 在 `_absorb(batch)` 与评审循环结束后 `held.pop` / `prepared_for.pop`；注意 `_retry_approved_card` 仍需要 `prepared_for[repo_url]`，所以清理点要放在评审解决之后，不能放在 `_card` 里 | 小 | 否 |
| **P1** | B1-5 验收守卫 | `repo_ingest_acceptance.py:28-39` | ①总和校验去掉 `failed and` 前置条件（改为恒等式 `hit+computed+failed == requested`）；②`phase_wall_time` 要么真做校验（如 `wall_ms + eps < sum(stage_cpu_ms)` 时报错）、要么删掉 `stage_cpu_ms` 参数并改名 | 小 | **是**（②的语义） |
| **P2** | B1-8 环境继承 | `worker_client.py:308-321` | 只透传白名单键（`PATH`/`HOME`/`SystemRoot`/Git 变量/`GITHUB_TOKEN`） | 小 | 否 |
| **P2** | B1-6 `embed` 指标错位 | `repo_ingest_pipeline.py:102-105` | 把 pipeline 的 `embed` 通道名改为 `prepare`（与真实职责一致），或在 `_write` 内暴露真正的 embed 计数 | 极小 | 否 |
| **P2** | B.3-1 URL 形态 | `code_understanding.py` / `repo_ingest.py` | 统一以 canonical 形式写入 `ingested_repos`；需先确认下游是否按字符串分组 | 小 | **是**（需实测用例） |
| **P2** | B.3-2 分页未排序 | `vector_store.py:373-389` | 改用显式排序或游标；当前是显式失败而非静默损坏，可缓 | 小 | 否 |
| **P2** | B.3-3 候选残留 | `vector_store.py` / `repo_ingest_service.py` | 发布失败时删除本 attempt 的候选；计划 §3.3 的 `attempts/{attempt_id}/` 对账一并做 | 中 | 否 |

**修复顺序建议**：P0 三项可一次性提交（互不耦合）；P1 中 B1-5 与 §4 的方案 A 绑定（门禁可信度），B1-3/B1-4 与方案 D 绑定。P2 随对应功能切片处理，不必单独立项。

**注意**：B1-1～B1-4 都是"有测试、有分支、没接线"。修完之后建议补一条**结构性检查**（例如断言生产构造出的 `PipelineHooks` 不带默认 `estimate`/`byte_size`，或断言 `TaskVectorStore` 实例在进入 `build_candidate` 前已设置 `execution_check`），否则同类问题会再次出现。

---

## 附录 C — 实测：打开 tiered 之后的提速与质量门禁（2026-09-22 追加）

用户要求"把开关打开再测一次"。这里记录一次**方法上可信**的 A/B，以及一个**决定性发现：速度达标，但质量门禁未通过**。

### C.1 实验设计（先说为什么这次可信）

| 项 | 本次做法 | 规避了此前哪个问题 |
|---|---|---|
| 并发 | 4 次独立进程**严格串行** | 规避 A.5 的 5 进程并发污染（654→2,614 s） |
| 落盘 | 每次调用 `--repeats 1`，**各自写一份 JSON** | 规避 M4"只在末尾一次性写 JSON、中断即全丢" |
| 冷索引 | 每次运行后清理该次自己的 `_work` 目录 | 保证每次都是冷集合 |
| 变量控制 | 只改 `--variant`（full-serial → tiered-serial），其余全同 | 单变量对照 |
| 样本 | 同一 `content_hash`（`ee767d493849bc79…`），`--strict-offline`，无网络 | 输入可复现 |
| 取数 | 中位数 + 极差 | 不用单次值下结论 |

命令（仓库根执行）：

```powershell
# 第一组刻意带着 REPO_INDEX_POLICY=tiered 跑 full-serial，用于验证该变量对基准是否有影响
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic `
  --scenario large --variant full-serial --repeats 1 --strict-offline `
  --output output/benchmarks/repo-ingest/b7-full-1.json
# 第二组才是真正的 tiered
apps/api/.venv/Scripts/python.exe apps/api/scripts/benchmark_repo_ingest.py --dataset synthetic `
  --scenario large --variant tiered-serial --repeats 1 --strict-offline `
  --output output/benchmarks/repo-ingest/b7-tiered-1.json
```

### C.2 顺带验证：`REPO_INDEX_POLICY` 对基准**无效**

第一组把 `REPO_INDEX_POLICY=tiered` 导出后跑 `--variant full-serial`，结果 JSON 里：

```json
"selection": { "selected_files": 5000, "deferred_files": 0,
               "estimated_chunks": 28266, "requires_full": false }
```

**完全按 full 执行**。代码依据：`scripts/benchmark_repo_ingest.py:119`

```python
policy = "tiered" if variant.startswith("tiered") else "full"
```

且该脚本不 import、不构造 `Settings`（脚本自身声明 "Does not load production .env or construct Settings"）。

**结论**：基准的策略只由 `--variant` 决定；`REPO_INDEX_POLICY` 只影响生产节点。要测 tiered 必须用 `--variant tiered-*`，改 `.env` 测不出任何东西。

### C.3 结果

| 变体 | 选入文件 | 延后文件 | 实际入库块数 | 墙钟 (s) | 块/秒 |
|---|---:|---:|---:|---:|---:|
| `full-serial` #1 | 5,000 | 0 | 28,266 | 568.99 | 49.7 |
| `full-serial` #2 | 5,000 | 0 | 28,266 | 572.02 | 49.4 |
| **`tiered-serial` #1** | **866** | **4,134** | **5,000** | **100.56** | 49.7 |
| **`tiered-serial` #2** | **866** | **4,134** | **5,000** | **101.27** | 49.4 |

| | full | tiered | 变化 |
|---|---:|---:|---|
| 中位墙钟 | **570.50 s** | **100.91 s** | **−82.3%** |
| 加速比 | — | — | **5.65×** |
| 绝对节省 | — | — | **469.6 s（7.8 分钟）** |
| `index` 阶段 | 568.0 s | 99.3 s | −82.5% |
| 运行间极差 | 0.53% | 0.71% | 高度稳定 |

### C.4 关键一致性：省下的时间**全部**来自"块数变少"

| | 每块耗时 |
|---|---:|
| `full-serial` | 49.55 块/秒 |
| `tiered-serial` | 49.55 块/秒 |

**两者一致度 99.99%。** 这直接、实测地验证了 §3.1 与 A.2 的结论：**总耗时 = 块数 × 256 token ÷ 常数**，单块成本与内容长度无关；因此唯一安全的提速手段就是减少块数。

对照：570.50 s ÷ 100.91 s = 5.65×，而 28,266 ÷ 5,000 = 5.65× —— 两个比值完全相同，进一步印证线性关系。

### C.5 速度门槛：**达标，且超过目标**

计划 §1 的门槛是"大仓及五仓组合 `T_repo_ingest` 中位数相对 B1 至少下降 30%，目标下降 50%"。

实测下降 **82.3%** → **达标并显著超过 50% 目标**。

这一条同时修正了此前 §2.2 的推算口径：当时我用"块数减少 × 线性外推"估到 −82.3%，实测墙钟正好也是 **−82.3%**，推算与实测吻合。

### C.6 质量门槛：**未通过**（本附录最重要的结论）

用**计划自己的验收函数**判定：

```python
from mo_api.services.repo_ingest_acceptance import check_must_have
check_must_have(set(selection.selected_paths), set(manifest["must_have_paths"]))
```

| 场景 | 结果 |
|---|---|
| small | PASS |
| medium | PASS |
| **large** | **FAIL — `MUST_HAVE_MISSING`**，缺失 `examples/quickstart.py`、`tests/test_main.py` |

即：manifest 声明的 **9 个 must-have 中，large 场景漏掉 2 个**。而计划 §1 明写"关键证据召回｜黄金集合中的 must-have **100%**"，并规定"未通过则不切默认"。**所以 tiered 目前不满足转默认的前置条件。**

延后原因码与目录分布（`large`，预算 5,000）：

| 顶层目录 | 语料文件数 | 选入 | 情况 |
|---|---:|---:|---|
| `docs/` | 998 | **857** | 吃掉了绝大部分预算 |
| `src/` | 1,001 | 2 | 仅 `src/main.py`、`src/app.py` |
| `examples/` | 999 | **1** | 仅 `examples/ex_0.py`（**不是** must-have 的 `quickstart.py`） |
| `tests/` | 999 | **1** | 仅 `tests/test_extra_0.py`（**不是** must-have 的 `test_main.py`） |
| `data/` | 998 | **0** | 全部标为 `minified` |
| 原因码 | | | `over_budget` 3,136；`minified_deprioritized` 998 |

**机制（这是"合规但错误"，不是随机漏项）**：

1. **必需层不包含 examples/tests**。`select_index_content` 的必需层只收 README / 许可 / 依赖清单 / 确定性入口 / goal 点名路径（`_mandatory_paths`）。`examples/quickstart.py` 与 `tests/test_main.py` 都不属于这些类别，因此只能靠"覆盖层保代表"兜。
2. **覆盖层保的是"类别代表"，而且是按稳定路径序挑的**，不是 must-have 文件。于是 `examples` 类别挑了 `ex_0.py`、`tests` 类别挑了 `test_extra_0.py` —— 看起来"每个类别都有代表"，但恰好把两个 must-have 挤掉了。
3. **剩余预算被 docs 填满**。`_fill_remaining` 把 5,000 − 必需 − 覆盖 的额度几乎全给了 `docs/topic_*.md`（857 个），而 `src/` 只留 2 个。对一个"调研某框架技术路线"的任务来说，这个权重分布明显不合理。
4. **`data/` 整目录被 `minified` 规则排除**。`_is_minified()` 对这 998 个 JSON 全部返回 True（长 run ≥ 2000 字符），于是整目录 `minified_deprioritized`、`category=None`，最终 0 选入。计划 §T5 要求"第二层每个存在的类别至少保留一个文件"，`data/` 连一个代表都没有。
5. **`check_must_have` 没有被基准调用**。它是纯函数、已有测试，但 `benchmark_repo_ingest.py` 从不调用它 —— 所以这类失败**不会被自动发现**，只能靠人工像本次这样去断言。

### C.7 结论与对方案 A 的修正

**结论**：tiered 是**真实有效**的提速杠杆（−82.3%，5.65×，稳定），但它**当前不能转默认**——因为它没有通过计划自己定义的 must-have 质量门禁。

**方案 A 需要先修 policy，再谈转默认**（四项，按影响排序）：

| # | 要改什么 | 为什么 | 验收方式 |
|---|---|---|---|
| 1 | 把 must-have / 黄金集合路径**并入必需层** | 不能靠"类别代表性"兜，覆盖层挑的是任意代表 | `check_must_have` 在 small/medium/large 全 PASS |
| 2 | 修**覆盖层的代表选取**：按重要性（如 `main`、`quickstart`、`conftest` 等命名信号）而非稳定路径序 | 现在挑到 `ex_0.py`、`test_extra_0.py` 这种无信息量的代表 | 每个类别选出的代表要包含该类别中最具信息量的文件 |
| 3 | 修**剩余预算的分配**：`docs` 不应独吞 857/5000，`src` 只留 2 | 与研究任务的证据需求不匹配 | 报告各类别块数占比，并与"人工标注关键证据集"的分布对比 |
| 4 | **复核 `minified` 规则**：整目录 `data/` 被排除是否可接受 | 真实仓库的 `data/*.json`、`fixtures/*` 会被同样地整体丢弃 | 至少每目录保留一个代表，或把 `minified` 降级为"排序靠后"而非"整类排除" |

**并建议把 `check_must_have` 接进基准 CLI**（让它对每次选择自动断言并在失败时非零退出）——本次若不是手工断言，这个失败会被"−82.3% 达标"的好消息盖过去。

### C.8 本次实测的边界

1. 测的是**合成 `large` 语料**，不是真实公开仓；真实仓的目录构成不同，减幅与漏项都会变。
2. 走的是基准的**旧写入路径**（`add_chunks` + Chroma 隐式向量），**不是生产 v2 的 `build_candidate`**（见 M1）。两者单块吞吐实测接近（49.55 vs 55.7 块/秒），但绝对秒数不能直接当作生产数字。
3. 基准的 `clone` / `card` 是桩（M2），所以**本结果只覆盖 index 阶段**，不代表"整节点 −82.3%"。
4. **未验证**：Recall@10 / nDCG@10 是否下降 ≤0.02（计划 §1 的另一半质量门槛）、五仓组合、恢复/缓存档位。
5. 未改动任何生产配置：`.env` 与 `repo_index_policy` 默认值仍为 `full`；本次 tiered 只经 `--variant` 在基准进程内生效。
6. 产出 JSON 与日志在 `output/benchmarks/repo-ingest/`（已被 `.gitignore` 的 `output/` 忽略，不入库）；每次运行的 `_work` 目录已自行清理。
