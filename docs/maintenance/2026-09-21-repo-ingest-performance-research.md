# 问题三：仓库调研性能与优化方向调研

日期：2026-09-21。基于工作区 HEAD `d56a975`、当前安装依赖、任务 A 的只读持久化数据和一次短小离线计算探针。

状态：**第一阶段调研完成；用户已确认推荐主线，第二阶段开发计划已完成；产品实现尚未开始。** 正式交接见[开发计划](../superpowers/plans/2026-09-21-repo-ingest-performance.md)。

原始问题：[运行期缺陷调查，问题 3](2026-09-21-runtime-defect-investigation.md)。原调查作为历史证据保留，本报告补充核实并修正部分归因。

## 1. 范围、约束和结论

```text
I have checked MO context.
Relevant PRD constraints: R-001～R-004；F-004/F-005/F-009 的摄取、代码理解和来源证据；F-010 的真实进度；F-012 的角色/配方配置；F-020 的质量验证。
Relevant technical constraints: LangGraph + SQLite lease/interrupt/checkpoint 是执行真相；副作用必须可恢复；默认离线验证；已有模型配方与四个角色槽继续复用。
This change implements PRD IDs: 本轮仅提供上述需求约束下的调研文档，不声明任何产品功能已实现。
I will not bypass PlanMode or approval gates.
```

本轮范围只包括问题三：摄取、切块、embedding、索引写入、RepoCard、相关代码检索及恢复边界。问题 1/2/4/5/6 不在本轮修复范围。没有修改源码、真实 `.env`、索引或任务状态，没有安装依赖、重新克隆仓库、调用真实付费模型、提交或推送。

推荐方向：**先补阶段计时和索引身份/恢复边界，再做分层向量索引与有界流水线并发，缓存服务于恢复和重复调研；GPU、外部 embedding 保留为测量后可选加速器。**

理由：冷启动最大的可控杠杆是实际向量化工作量；当前环境未启用 GPU；直接套已有外部 embedding 适配器会产生大量串行请求；未经隔离的整仓并发会引入环境变量、写入与恢复竞争。分层索引必须经过质量门禁，不能以漏读关键证据换取“更快”。

证据级别约定：`fact` 为代码、数据库查询或本次探针直接观察；`inference` 为解释；`recommendation` 为待验证方案；`pending` 为还缺实测或用户决定。下文所有未来收益均为条件估算或验收目标，**不是已取得的加速效果**。

## 2. 耗时复核：原记录中哪些成立，哪些需要修正

### 2.1 任务总耗时成立，但这不是成功报告基线

只读查询任务 `f76dbc773f27498b8fd294eb74c63c2d` 的 `node_events`：

| 区间 | UTC 数据库时间 | 耗时 |
|---|---|---:|
| repo_ingest running → completed | 08:22:30.581444 → 08:44:48.196530 | 1,337.615 秒，22 分 17.6 秒 |
| 首个摄取 running → report_writer failed | 08:22:30.581444 → 08:48:31.433005 | 1,560.852 秒，26 分 00.9 秒 |
| 其余执行区间 | 上述差值 | 223.237 秒 |

摄取占比 85.70%。但末尾报告失败，所以这个总时长只能叫“本次失败执行的墙钟时长”，不能作为完整成功报告 SLA，更不能通过保留失败仓库来制造优化达标。

### 2.2 RepoCard 落库时间提供更准确的串行分段

| 顺序 | 分段结束依据 | 区间耗时 | 留存在 Chroma 的分块数 |
|---|---|---:|---:|
| LangChain | RepoCard 08:26:33.737345 | 243.156 秒 | 9,855 |
| llama_index 失败段 | 失败事件 08:28:38.746968 | 125.010 秒 | 0 |
| RAGFlow | RepoCard 08:42:00.613908 | 801.867 秒 | 27,556 |
| private-gpt | RepoCard 08:44:14.894076 | 134.280 秒 | 4,035 |
| Verba | RepoCard 08:44:48.169641 | 33.276 秒 | 319 |

这些区间包含相邻小额编排开销，不能再细分为纯克隆或纯推理。

- 原文“LangChain 约 5 分 08 秒”应修正为约 **4 分 03 秒**；不能把失败事件时间直接当成前一仓库完成时间。
- llama_index 的 125 秒失败段，加上适配器的 timeout 后轻量重试逻辑，与“两次 60 秒级 clone 尝试”一致；这是有代码支持的推断，缺少每次尝试计时，不能定为精确的 `60 + 60`。
- RAGFlow 占留存分块 65.98%、占摄取墙钟约 59.95%，是优先分析对象；不能依据两项聚合数据断言各仓耗时严格正比于分块数。
- 41,765 是**成功保留的记录数**，不是所有尝试计算的向量数；跨仓 ID 冲突意味着实际计算量可能更高，见 §5。

### 2.3 索引体积与组成

只读 Chroma SQLite：483,659,776 bytes，collection 维度 384，保存 55,084,957 个文本字符（含重叠），平均每块 1,318.9 字符。按来源/路径统计的留存文件数：RAGFlow 5,015、LangChain 2,884、private-gpt 893、Verba 80。**分块数不等于文件数，不能称这次每仓都摄取了数万文件。**

| 扩展名 | 留存块数 |
|---|---:|
| `.py` | 21,041 |
| `.go` | 12,743 |
| `.json` | 3,296 |
| `.ts` | 1,606 |
| `.md` | 1,099 |

大文件示例：`ragflow/conf/all_models.json` 630 块、`private-gpt/fern/openapi/openapi.json` 335 块、`ragflow/conf/llm_factories.json` 235 块、LangChain `_profiles.py` 202 块、RAGFlow `web/public/iconfont.js` 175 块。这些是候选分层对象，**文件名并不自动证明其无研究价值**。仅去掉全部 JSON 也只减少当前留存块的 7.9%，远达不到数倍整体提速。

## 3. 生产调用链、关键函数和数据流

路径均相对于仓库根；行号对应本次核对版本。

```mermaid
flowchart TD
  A[ExecutionService：审批、lease、恢复] --> B[构造 ExecuteContext]
  B --> C[ExecuteGraph / repo_ingest]
  C --> D[逐仓检查 state 与 RepoCard]
  D --> E[GitingestAdapter.ingest]
  E --> F[RepoDigest：summary / tree / content / source_uri]
  F --> G[TaskVectorStore.add_chunks]
  G --> H[1500 字符切块，200 字符重叠]
  H --> I[Chroma 每批最多 5000 条 add]
  I --> J[默认 MiniLM：每批 32，CPU embedding]
  J --> K[Chroma 存储与向量索引]
  K --> L[build_repo_card：确定性字段与证据]
  L --> M[repo.card_infer：一次逻辑模型调用]
  M --> N[RepoCard 写库，再处理下一个仓库]
  N --> O[code_understanding：全任务一次 top-5 检索]
  O --> P[code.understanding → inference 证据 → 后续研究与报告]
```

| 位置 | 关键函数与职责 | 性能/契约含义 |
|---|---|---|
| `apps/api/mo_api/services/execution_service.py:565` | `_build_execute_context`；工厂创建 task 索引，绑定 `EvidenceService(session)` | EvidenceService 携带一个 SQLModel Session；不得直接拿去多线程共用 |
| `apps/api/mo_api/services/execution_service.py:216`、`:907` | `_run_owned`、`_run`；runner、lease heartbeat、注册上下文、恢复图 | 工作线程/进程必须遵循所有权与取消；取消 await 不保证底层线程已停止 |
| `apps/api/mo_api/workflows/execute_graph.py:29` | `build_execute_graph` | 图按依赖顺序执行；初期提速可局限在摄取节点内部，不必重写整张图 |
| `apps/api/mo_api/workflows/nodes/repo_ingest.py:25`、`:68` | 权限 interrupt；逐仓 `ingest → add_chunks → build_repo_card → create` | 四仓成功才完成该节点；单仓异常记 errors 后继续，全失败则 raise |
| `apps/api/mo_api/adapters/repo_ingest/gitingest_adapter.py:245` | `ingest`、`_run_ingest`、`_parse_gitingest_content` | URL → 上游 clone/read → 文本字典；超时/超限可再次摄取；没有持久化源码快照/commit 字段 |
| `apps/api/mo_api/storage/vector_store.py:15`、`:58` | `_chunk_text`、`add_chunks` | 全文件切块列表先全部驻内存；`asyncio.to_thread` 让出事件循环，但外层仍串行等待 |
| `apps/api/mo_api/storage/vector_store.py:45`、`:90` | `_ensure_collection`、`query` | task 共用一个 collection；documents 入库自动计算向量，query_texts 使用同一 embedding 函数 |
| `apps/api/mo_api/agents/repo_card.py:270`、`:395` | `build_repo_card` | 内容用于依赖、文档、测试等确定性分析；LLM 只接 summary 前 4000 + tree 前 4000 字符，不读整个向量库 |
| `apps/api/mo_api/workflows/nodes/code_understanding.py:67` | `query(goal, n=5)` | 是目前检索该 task 向量库的唯一生产消费者；本地检索，**不是 Web 检索** |
| 同上 `:69`、`:108` | hits 每条前 800 字符组成 prompt；以首个仓库归因 | 数万块最终只给一次全局 top-5，且 prompt 未保留 hit 的 source_uri；应以逐仓覆盖/来源正确性作为优化质量门禁 |
| `apps/api/mo_api/adapters/embeddings/dashscope_embedding.py:53` | `embed_documents` | 只接入 PaperQA，批大小默认 8，串行 HTTP + 批间 0.1 秒；不是现有仓库加速开关 |

**关键数据分工**：RepoDigest.content 同时服务确定性建卡与向量索引；RepoCard/EvidenceItem 才是后续研究的结构化输入。可以独立调整“什么内容进入向量索引”，但不能因此同步删掉确定性建卡需要的内容。未来若延后向量化，必须先持久保存可复用材料，因为 gitingest 正常结束后会删除临时 clone。

## 4. 为什么慢：事实与尚未测量的部分

### 4.1 工作量与消费不匹配

当前 `.env` 的 `REPO_INGEST_MAX_BYTES=200000000`、广泛 include patterns 均经白名单读取确认；本轮不输出任何密钥。每文件以字符切块，步长 1300；长文本重叠会增加约 15.4% 的处理字符量，相对不重叠窗口而言。

默认 MiniLM tokenizer 将输入截断并填充到 **256 tokens**，内部 `_forward` 批次 **32**。因此 5000 是 Chroma 写入批量，不是一次模型前向计算 5000 条；只增大这个数不会等比例提高推理吞吐。把字符块盲目增大，虽减少记录数，却可能让更多尾部内容永远不参与向量表示。

### 4.2 MO 的体积检查发生得太晚

`GitingestAdapter` 没把 `REPO_INGEST_MAX_BYTES` 传成 clone/download 的预算。它在上游返回并解析完整内容后才算总字节，超限再以轻量 include patterns 调一次上游。这可能重复 clone/read。

安装的 gitingest 0.3.1 已使用 `--depth=1`，所以“加浅克隆”不是新优化。其默认单文件上限 10 MiB、文件数上限 10000、总量上限 500 MiB、clone timeout 60 秒，与 MO 的事后限制不是同一层。`include_patterns` 主要缩小解析范围，**并不等价于 Git partial clone/sparse checkout**。单独调低 MAX_BYTES 可能变成先做重活再拒绝/重试。

### 4.3 串行等待与同步上游

外层 `for` 让 Git 网络、CPU embedding、LLM 等待完全相加；但 embedding 内部已经使用 ONNX CPU 多线程。把多个 CPU embedding 作业一起运行容易争用 CPU、内存与索引写锁。

上游 `ingest_async` 在 clone 后直接执行同步 `ingest_query(query)`，遍历、读取、整理文本还可能阻塞事件循环；这也可能影响 lease heartbeat。其是否达到租约风险阈值尚未测量，不能声称已发生 lease 丢失。

### 4.4 目前无法精确归因的耗时

`collection.add(documents=...)` 把 tokenizer、ONNX 前向、向量计算、SQLite/向量索引写入绑在同一调用中。现存事件只覆盖节点边界，Chroma `created_at` 也只是入库时间，不是 embedding 开始时间。

因此结论应为：**CPU 向量计算与过量索引是强嫌疑且已证实存在的成本；其占 1337.6 秒的精确比例仍须分段测量。** 模型冷加载、克隆失败重试、Windows 文件读取/清理、向量写入分别占多少，不能从总时长直接填百分比。

## 5. 并发/缓存前必须处理的正确性问题

### 5.1 已证实的跨仓分块 ID 冲突

当前 ID 是 `f"{path}::{idx}"`，没有 repo 身份；同任务多个仓库的 `README.md::0` 相同。现存数据库直接观察：

| source_uri | 保存的根 README 分块 ID |
|---|---|
| LangChain | `README.md::0` |
| RAGFlow | `README.md::1`～`README.md::13` |
| Verba | `README.md::14`～`README.md::25` |

RAGFlow、Verba 的开头 README 分块被先前仓库占用，这是当前正确性问题，不能当成有效的向量缓存去重。Chroma 官方说明 `.add` 要求唯一 ID，既有 ID 会被忽略；预计算的 embeddings 可与 documents 一起写入，避免再次计算。[Chroma 数据写入](https://docs.trychroma.com/docs/collections/add-data)

优化前置要求：chunk identity 包含规范 repo 身份、revision/内容指纹、路径、块序号、切块版本；embedding cache 再加模型/预处理指纹。旧索引隔离为 legacy，新版本在新 namespace 构建并验完整后切换，不能直接对混合旧索引原地 upsert。

### 5.2 同进程环境变量与 Session

适配器外层及 `_run_ingest` 都暂存/设置/恢复 `os.environ` 的 Git 配置。并发协程可能交错恢复，留下错误值或让另一 clone 读到错误环境。可选解决：受控子进程注入独立 env；或先让 clone 阶段串行、仅流水重叠后续独立工作。只用一个 `asyncio.Lock` 包整个摄取虽然可止竞争，却不会提供 clone 并发收益。

EvidenceService 绑定共享同步 Session；当前证据写入在事件循环中同步完成，不应未经分析就断言已有并发 Session 错误；但将整个建卡函数直接丢到线程池会破坏该边界。推荐 worker 返回结果，由单一写入方使用短事务持久化，或每个 worker 严格使用独立 Session。

### 5.3 完成标记不足以支撑流水化

当前跳过依据是 state 中 ingested_repos 或数据库中 RepoCard 是否存在；没有可校验的 digest/index/card 分阶段完成清单。索引部分写入后失败可能重算；RepoCard 存在时不会检查索引是否完整，且分支只是 append ingested_repos，没有把该卡片补回本次空 repo_cards。

因此不能先让卡片落库、索引后台继续，再沿用“有卡片就是完成”。需要阶段 manifest、确定性身份、原子发布以及重启对账；对于请求已发出但结果未落库的付费操作，应保留 ambiguous/needs_review，不能承诺外部请求绝对 exactly-once。

## 6. 本机条件与短小离线探针

### 6.1 实际环境

| 项目 | 本次读取结果 |
|---|---|
| Python | 3.13.7 |
| Chroma / gitingest | 1.5.9 / 0.3.1 |
| ONNX Runtime | 1.26.0；没有安装 onnxruntime-gpu |
| providers | `AzureExecutionProvider`, `CPUExecutionProvider`；不表示发生了 Azure 网络推理 |
| CPU / 内存 | AMD Ryzen 7 8845H；8 物理核、16 逻辑核；系统可见 27.8 GiB |
| 注册表可见显卡 | AMD Radeon 780M Graphics；未发现可用 CUDA provider |
| 模型缓存 | 本地 ONNX 文件 90,387,606 bytes；模型及 tokenizer 已存在 |

系统 CIM 查询被拒，改用只读 registry/psutil/已安装库读取；未安装硬件探测程序。GPU 实际吞吐与显存可用量仍未测。不能仅凭这次枚举断言未来接入的独显或另一台服务器不可用。

### 6.2 探针方法与结果

使用当前索引的四个 repo，各按已存记录 ID 均匀取 16 块，共 64 块；仅在内存中运行本地已缓存 ONNX 模型。未调用会自动下载模型的 `__call__`，先检查缓存存在，再直接调用相同 `_forward`。每个配置预热 8 块，计时 3 次；固定 CPU provider、batch=32、max_tokens=256、相同输入/模型/pooling/归一化，只改变 `intra_op_num_threads`。不包括 clone、切块、Chroma 写入、LLM 或业务编排。

样本 JSON（ensure_ascii=False）的 SHA-256：`f0296314f0758263ca6054f5bda137d826571d63115db80aafefef1535f8c3cb`。

| intra_op threads | 三次耗时（秒） | 中位数（秒） | 块/秒 | 与默认向量最大绝对差 |
|---|---|---:|---:|---:|
| 0（ONNX 默认） | 1.105 / 1.045 / 1.052 | 1.052 | 60.81 | 0 |
| 2 | 2.237 / 2.313 / 2.218 | 2.237 | 28.61 | 0 |
| 4 | 1.269 / 1.272 / 1.327 | 1.272 | 50.33 | 0 |
| 8 | 1.055 / 1.057 / 1.053 | 1.055 | 60.68 | 0 |

此样本未截断 token 长度最小 22、中位数 369.5、最大 932，48/64 块超过 256 tokens。它说明当前字符切块与模型输入上限存在明显错配，但不能将 75% 外推到全库。

结论：本机此探针不支持“减少线程即可提速”；默认与 8 线程接近。按 41,765/60.81 粗算约 687 秒，只是同吞吐假设下的量级推算，**不是历史实际 embedding 耗时**。均匀按仓抽样过度代表小仓，且未控制机器负载/温度，不能直接据此承诺完整任务缩短到某个分钟数。

## 7. 方案比较与收益排序

以下按“本机、首次大仓调研、收益与改动风险综合”排序；缓存的复跑收益另列。成本均为工程判断，不是实测承诺。

| 排序 | 方案 | 条件收益预期 | 复杂度/依赖 | 主要风险与边界 |
|---|---|---|---|---|
| 前置 | 分段计时 + namespace/manifest 正确性 | 本身不承诺明显加速；避免盲目优化/重复副作用 | 中；已有 SQLite、事件、离线 fixture | 需区分计划/审批耗时和纯执行耗时；不将源码/secret写入公开日志 |
| 1 | 全量材料保留、分层向量化 | 若可把 embedding 工作量减少 60%～80%，且其占节点 50%～75%，模型估算节点约 1.43～2.50 倍；需质量门禁 | 中；确定性选择、覆盖清单、材料快照；无需新 GPU/供应商 | 漏关键文件、语言分布失真；不能只保留 README；向量化预算不是克隆预算 |
| 2 | 有界流水线：clone/read 与 embedding/建卡错峰 | 节省可重叠的网络/LLM等待；首次试验目标节点耗时降低 10%～25%，实际可能更小 | 中；队列背压、单一写入方、独立 Session、env 隔离/串行 clone | CPU 饱和、内存峰值、取消后残留工作、恢复顺序；禁止无界 gather |
| 3 | digest/chunk/embedding 版本缓存 | 首次近乎无收益；相同材料复跑若命中率 h=90%，可免去约 90% 对应 embedding计算，仍有查询/写入/模型等待 | 中；revision + 内容哈希 + 模型/切块指纹，缓存失效/清理 | 不可把相同路径当相同内容；跨任务共享须隔离权限，先做 task 内恢复 |
| 4 | 按失败阶段重试、避免重复 clone/read | 本样本约 125 秒在失败仓，约占节点 9.35%；只去掉其中一次无效重试可省约 60 秒量级 | 中；上游阶段分类、单 clone 快照、超时预算 | 不能通过放弃仓库取巧达标；不能因 timeout 就宣称 README-only 等价完整摄取 |
| 5 | 远端同一 embedding 模型，或整索引改用文本 embedding 服务 | 取决于带宽、RPM/TPM、批量和延迟；高吞吐服务可能显著缩短 E，受租户限额可反而更慢 | 中高；网络/费用审批、embedding transport、输入输出校验、重试与预算 | 源码外发、新向量空间、调用歧义、PaperQA 共用角色的影响；详见 §9 |
| 6 | 本机 AMD GPU（DirectML/WinML 路线） | 本机尚无测量，收益不能承诺；只在算子确实上 GPU 且吞吐优于 CPU 时采用 | 中高；Windows/Python wheel、驱动/EP、ONNX Session 适配，需批准安装 | 集显共享内存、数据复制、算子回落；不能套 NVIDIA CUDA 配置 |
| 条件升级 | NVIDIA GPU / 外部 GPU 机器 | 若实测 embedding 3～8 倍，且 E占50%～75%，节点约 1.50～2.91 倍；纯条件敏感性分析 | 中高；已批准硬件/服务，匹配 GPU runtime；保持同模型可降低质量变动 | 不是当前本机已具备条件；GPU 不加速 Git/LLM/Chroma全部操作 |
| 低优先 | CPU 线程/更大 batch/量化微调 | 当前线程探针无增益；batch需量测；量化可能增益但需向量质量校验 | 低到中；量化可能新增工具/模型转换 | 提高写批大小不等于提高推理批大小；不直接改 site-packages |
| 不推荐首期 | 重写整张执行图、混合不同模型向量、直接取消语义检索 | 没有可靠收益保证 | 高；跨节点恢复/质量契约改造 | 扩大问题范围，可能破坏 R-001～R-004、来源证据与检索可比性 |

收益公式：设节点中 embedding 占比为 `p`，该部分加速倍数为 `s`，其余时间不变，则 `T新/T旧 = (1-p)+p/s`。减少工作量比例 `r` 时相应为 `1-p*r`。多个方案的收益会重叠，不能把百分比直接相加。

若整个 repo_ingest 真正加速 2 倍，且其它 223.2 秒保持不变，本次失败执行的总时长只会从约 26 分缩短到约 14 分 52 秒（1.75 倍），不是整体 2 倍。即使该节点耗时归零，失败执行总时长下限仍约 3 分 43 秒；成功报告的下限不能据此推出。

## 8. 推荐主线的具体含义

### 8.1 先定义边界再减少计算

把“摄取材料”“选择检索材料”“生成向量”“构建卡片”分开。保留当前摄取到的内容及来源指纹，确定性 RepoCard 仍能读取完整 digest；索引先覆盖 README、依赖清单、许可证、入口、核心实现、配置、文档、examples、tests，每个仓库分别分配覆盖预算。大量生成代码、重复资源、模型枚举等是否降级取决于任务目标与可审计规则。

需要显式记录 selected/deferred/omitted 文件及理由、切块数、revision/content hash。默认路径必须为缺口提供 pending/replan 或有预算的扩展索引，不能默默丢失资料。后续试验可比较“全量、每仓 5000 块、每仓 2000 块”三档，**这些是实验变量，不是本轮确定的生产默认值**。

先保留字符切块形成可比基线，再独立比较 token-aware 切块；后者可能增加块数，因此不能只比较 records 数，需同时比较实际 tokens、吞吐和检索质量。若分层选择未通过质量门禁，保留全量索引，转向并发或可选算力后端。

### 8.2 首期采用流水重叠，避免同时跑多个重型 CPU embedding

建议试验起点：一个 embedding 执行通道、一个串行索引发布通道、最多两个在途 repo；原始 Git 环境隔离未完成前 clone 仍串行，但可与上一仓的 embedding/建卡重叠。建卡的模型请求并发上限从 2 试起，保持原配方与总调用预算。

worker 不直接修改共享 MOState；返回按 repo 输入序号标记的结果，由协调者确定性合并，事件仍通过已有 EventBus 持久化。内存队列按 digest 字节数和在途数量双重背压，而不是只按协程数量。

持久化阶段应分别区分 `digest_ready/index_building/index_ready/card_ready/completed/needs_review`（概念状态，具体 schema 由第二阶段冻结）；卡片可先准备，但只有全部必需阶段可校验完成后，才发布该 repo 的完成标记并让依赖节点读取。

### 8.3 缓存优先解决恢复，再考虑跨任务复用

优先 task 内缓存，可避免中途重启后的重复本地计算。缓存键需区分来源权限、repo/revision、文件内容、chunker、模型权重/版本、tokenizer/预处理、维度和归一化。相同 digest 的 LLM建卡还需配方/输入指纹；缺少已完成返回值的付费调用不可无条件重试。

跨任务的公开仓共享缓存能改善重复调研，但增加配额、清理和权限隔离工作，宜后续独立切片。旧索引的 ID 已存在缺陷，应作为兼容读取对象，不能直接充当可信完整缓存。

## 9. GPU 与外部 embedding 的可行性核对

### 9.1 本地 GPU

Chroma 官方支持为默认 ONNX MiniLM 显式选择 GPU provider；NVIDIA 路线要求 `onnxruntime-gpu` 及匹配的 CUDA/cuDNN，不能仅改一个 MO 环境变量。[Chroma GPU 支持](https://cookbook.chromadb.dev/embeddings/gpu-support/)、[ONNX CUDA 要求](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)

当前本机 AMD 780M 应考察 DirectML/WinML。DirectML 要求 DirectX 12，需禁用 memory pattern 和 ORT parallel execution，且同一 session 不支持同时调用 Run；现有 Chroma `SessionOptions` 并未设置所有这些要求，所以只填 provider 名并不完整。需独立环境验证 Python 3.13 wheel、模型算子覆盖与实际 GPU provider，保留同权重 CPU 回退。[ONNX DirectML 文档](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html)

GPU 在 E 占比被确认较大、分层后仍未达目标时更值得投入。保持同一权重/tokenizer/pooling 可降低语义变化，但仍应检查向量数值、排序与证据召回；显卡驱动、执行精度或预处理变化必须进入可复现配置。

### 9.2 不能原样复用 PaperQA 的远端适配器

当前 `DashScopeEmbeddingModel` 默认 8 条一批、串行、批间固定等待 0.1 秒。按 41,765 条一次整体调用粗算需要 5,221 个 HTTP请求，仅固定等待就约 522 秒（8 分 42 秒），尚未计网络、服务推理、重试和写库。实际按仓拆批会略有差异。其默认是多模态 embedding，源码文本检索不应因为已有配置就默认选择它。

新接入需要：复用现有 role/profile 配置；增加类型化 embedding 配方/传输能力；文档与查询采用相同模型/版本和各自正确的 query/document模式；按服务单条token、批条数、总token、RPM/TPM限流；复用HTTP连接；有界并发、指数退避、Retry-After、预算停止；响应长度/维度/顺序/有限浮点数校验；错误脱敏与可恢复批清单。业务节点不选择供应商或硬编码模型/key/base URL。现有 PaperQA 的 lmi 接口可复用设计经验，不能直接当成 Chroma 的同步 embedding 函数。

以目前官方 `text-embedding-v4` 文档为例，单请求最多 10 条、单条最多 8192 tokens，默认1024维且可配置，实际接入应按批准地区和租户重新核对。4万余条意味着4000余次请求，**API存在不代表账户有足够吞吐**。[阿里云文本向量同步 API](https://www.alibabacloud.com/help/en/model-studio/text-embedding-synchronous-api)

远端耗时下界可用 `max(请求数×平均延迟/并发数, 请求数/RPS限额, 输入tokens/TPS限额) + 传输/写入` 估计。先做小规模有预算探针，再扩到整库；费用按实际 tokenizer 和批准服务价格计，不把字符除以4当精确账单。本轮未查询账户额度或使用现有密钥。

### 9.3 “部分算力借用外部”有三种不同含义

| 方式 | 是否可行 | 推荐程度 |
|---|---|---|
| 相同模型、相同权重/tokenizer/归一化，在本地与远端机器分批计算 | 校验输出一致后可写同一空间；需固定版本和结果验证 | 可作为后续吞吐扩容；这是外借计算，不是任意换模型 |
| 某个任务/某个独立索引完整使用一个外部模型 | query与document同后端，使用新namespace，避免旧384维索引混用 | 外部路线的首选；按任务分配是可控的“部分工作外包” |
| 同一collection的一部分块用MiniLM，另一部分用Qwen | 即使维度一致也不是同一语义空间；相似度不可直接比较 | 禁止直接混写；若确需混合，分别索引/查询并做结果融合，复杂度高，首期不做 |

不能通过只改 `MODEL_ROLE_EMBEDDING` 宣称仓库已切远端，也不能忽略该角色同时影响 PaperQA。生产切换必须在授权后创建新索引、验证query路由和维度，并保证失败不会自动外发/切到另一个付费模型。

## 10. 第二阶段计划应采用的验证口径

本节是方案可验收性的约束，**不是已确认方向的正式实施计划**。

1. 冻结输入：固定repo commit/内容哈希、任务目标、选择列表、材料与模型指纹；先建立修复ID冲突的完整基线，再比较分层方案。原1337.6秒记录只作历史参照，不能和改过输入的测试直接比。
2. 分离试验：clone/read、tokenize/embed、index write、RepoCard LLM、编排分别计时；本地可用预计算 embeddings 区分模型和写库。事件API只输出安全阶段/数量/耗时，详细性能日志不含源码或密钥。
3. 数据规模：小仓、多语言中仓、RAGFlow量级大仓、2仓/5仓组合；加入重复README、相同内容不同来源、大文件、超时、部分写入和恢复fixture。新index正确数据量可能比旧41765更多，需按固定材料说明分母。
4. 缓存状态：冷任务/暖模型、暖digest、暖embedding、重启恢复分别计；冷模型但缺缓存时不得触发静默下载。记录机器、依赖、负载、电源模式和CPU/GPU/RSS峰值。
5. 本地稳定性：相同配置先预热，再至少5次成对交错A/B，报median/min/max及单次原值。只有足够样本时才报告p95（建议至少20次小型或阶段级样本）；不能从3～5次全量任务制造精确p95。
6. 性能指标：`T_repo_ingest`、每仓ready时间、阶段wall time、chunks/s、tokens/s、峰值RSS、CPU/GPU利用率、事件循环延迟、索引大小、命中率、网络请求/重试/费用；候选并发=1/2/3，先量资源再选上限。
7. 质量与安全：各仓关键文件/证据保留、来源归因、RepoCard确定性字段一致、检索Recall@k/nDCG@k与人工标注关键证据集、未支持结论仍pending、审批/lease/重启/幂等不退化。分层初步门槛可讨论为关键证据召回100%、整体Recall@k相对完整正确基线下降不超过2个百分点；未通过则不切默认。
8. 候选首期目标：大仓节点median降低至少30%，争取50%；小仓不回退超过10%。这是待正式计划确认的验收目标，未测足够阶段数据前不是交付承诺。共享机器抖动应通过重复成对测量解释。
9. 离线门禁：聚焦 `test_repo_ingest_adapter.py`、`test_repo_card_builder.py`、`test_evidence_store.py`、`test_execute_graph.py`、`test_execution_service.py`、`test_interrupt_resume.py`，补真正的多repo冲突、worker竞争和阶段恢复用例。代码复核发现当前全局fixture隔离了Chroma目录，但**没有全局替换embedding函数**；须明确普通测试的fake embedding与性能lane的真实本地ONNX边界，并阻止缺缓存时自动下载。不能把fake速度当优化结果，也不能凭测试上下文中的概括断言所有向量计算均已mock。
10. 真实lane独立：GPU/外部依赖安装、外发范围、费用与运行时预算先批准；真实性能记录与mock门禁分开；成功输出覆盖的仓库数不得降低；报告问题四仍独立存在，不以摄取优化声称报告链已验收。

## 11. 决策选项与计划边界

| 方向 | 第二阶段要详拆的模块 | 选择理由 |
|---|---|---|
| A，推荐 | 阶段计时/manifest；索引身份；材料快照；分层索引；有界流水线；task内缓存；性能/质量门禁；文档 | 最贴合当前硬件，不新增供应商成本，优化输入规模与调度；质量不通过则保留全量 |
| B，保留全量 | 相同前置正确性/计时；完整索引；有界流水线；本机GPU可行性试验与CPU回退 | 优先保持检索候选全集，接受GPU环境适配成本；收益依赖实测 |
| C，远端优先 | 相同前置正确性/计时；embedding recipe/transport；限流/成本/审批；新索引版本；查询同源；恢复审计 | 适合允许源码外发、有足够配额、愿意承担接入复杂度的情形 |

共同涉及现有模块：`workflows/nodes/repo_ingest.py`、`storage/vector_store.py`、`adapters/repo_ingest/gitingest_adapter.py`、`agents/repo_card.py`、`workflows/execute_context.py`、`services/execution_service.py`、`models/repo.py`、相应repository/schema及测试。远端分支额外涉及 `adapters/model_gateway/` 与 `adapters/embeddings/`；改变配置同步 `.env.example`、README、Backend/Tech/Testing；完成记录写 Process。分层检索若修正来源/逐仓覆盖，还需触及 `workflows/nodes/code_understanding.py`，不得隐藏其行为变化。

用户已确认A方向，正式开发计划已逐项列出新文件、接口、任务顺序/依赖、可勾选实施步骤、测试命令/预期、基准数据与回退点。回退原则：回到修正身份后的完整CPU路径；新旧索引并存与原子切换；停新worker并排空后再退版本；保持旧产物与审批记录；不得删除业务runtime或用原地索引覆盖实现回退。

## 12. 本次验证记录与限制

- 已阅读六份必读context、原问题三及其时间线、相关生产代码与已安装上游实现；已核对HEAD与初始工作区。初始已有 `runtime/mo_execute_checkpoints.db-shm`、`-wal` 修改和未跟踪原调查文档，未回滚它们。
- 执行只读 `git status --short`、`git log -5 --oneline`、`rg`定位和文件读取；`.env`只读取REPO_INGEST配置和embedding角色绑定白名单。
- SQLite通过 `sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)` 查询任务事件、RepoCard时间、Chroma计数/维度/路径/样本；未使用生产Chroma客户端打开或修改索引。早期两次探查因漏传`uri=True`无法打开，修正后查询成功，错误不作为业务故障。
- 完成§6中的64块×4线程配置×3次计时离线探针，所有配置输出与默认向量最大绝对差为0。其完整命令在本任务工具记录中；没有把临时探针加入产品代码。
- 在线资料仅使用Chroma、ONNX Runtime、阿里云官方文档。官方API字段/依赖条件核对不等于实际服务可用性验收。
- 未运行后端/前端全量测试，因为本轮没有实现变更；未运行GPU、远端或全量仓库性能A/B；未重新完成原失败任务。后续计划不能引用历史1232等测试数冒充本次验证。
- 文档完成前核对相对链接、所列文件、引用行与数据计算；最终工作区检查用于确保本轮没有修改产品代码。
