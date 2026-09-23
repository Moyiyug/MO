# 仓库摄取实际代码核查与问题修复方案

日期：2026-09-22。核查代码：`3c4e710`，分支 `feat/repo-ingest-performance`。

本文是**调研与待实施方案**，不是修复完成记录。配套交付：[优化开发需求计划](../superpowers/plans/2026-09-22-repo-ingest-optimization-v2.md)。输入评审：[2026-09-22 代码审阅](2026-09-22-repo-ingest-optimization-review.md)；历史方案与验证：[原计划](../superpowers/plans/2026-09-21-repo-ingest-performance.md)、[验证记录](2026-09-21-repo-ingest-performance-validation.md)。原评审保持不变；本文以当前生产调用链校正其结论。

## 1. 核查结论与范围

现有改造已经建立仓库身份、材料快照、向量缓存、候选集合验证、卡片与索引原子发布、付费请求不确定状态审批以及逐仓来源分析。应保留这些基础，优先修复集成缺口，不重新搭建整套摄取系统。

当前不能直接把 `tiered` 或并发 2 改成默认：质量选择有漏项，资源控制未接完整，且本机配置会被 worker 拒绝。本轮还复现了评审未明确指出的调度死锁、审批后的排队调用继续执行、URL 别名造成下游洞察遗漏。

需求映射：F-003/F-004/F-005/F-009/F-010/F-012/F-020，R-001～R-004。核查覆盖六份 MO context、生产节点与服务、存储、worker、现有测试和基准工具；不涉及报告问题四的修复。

```text
I have checked MO context.
Relevant PRD constraints: F-003/F-004/F-005/F-009/F-010/F-012/F-020; R-001–R-004.
Relevant technical constraints: SQLite lease/checkpoint/interrupt 为执行真相；发布原子；模型走 recipe/role/profile。
This change implements PRD IDs: 本次仅交付上述需求对应的调研与待实施方案。
I will not bypass PlanMode or approval gates.
```

### 1.1 必须修正的评审判断

| 原判断或建议 | 当前核查 | 对方案的影响 |
|---|---|---|
| 隔离 worker 常量为 False，因此生产永不使用 | **不成立。**节点 `_ingest_repo` → `build_worker_ingest_kwargs` 显式传入客户端；adapter 的分支是 `worker_client is not None or flag`。离线替身验证结果为 `flag=false, route=worker` | 不再安排“先打开 worker”这个虚假前置；应统一入口、契约与文档 |
| 只补真实 `byte_size` 即可修背压 | 不完整。估计 1 字节、实际 2 MB、预算 1 MiB 时会等待自己的预留释放；已用 150 ms 有界探针复现 | 必须修改容量申请协议，并在载入大对象之前准入 |
| minified 被硬排除，导致 data 没有代表 | 当前 `_coverage_category` 不检查 minified；它只降低排序。普通 `data/*.json` 无结构类别，加上预算被 docs 用完，才没有代表 | 修类别与配额；不能只移除 minified 判断 |
| 把黄金 must-have 路径直接并入生产选择器 | 会把测试答案泄漏到算法，虚增质量成绩 | 显式用户必需路径可进入输入；隐藏黄金标签只用于验收 |
| large −82.3% 代表完整节点达到目标 | 附录 C 自己限定为旧 `add_chunks` 路径、合成材料、clone/card 替身，各变体 2 次 | 只证明该样本减少向量工作量的潜力，不能宣称生产 B1 或整节点达标 |
| repeats 并发是基准脚本自身行为 | 当前 CLI 的 `for` + `asyncio.run` 是串行；原记录的污染发生于多个独立运行。CLI 仍缺跨进程互斥 | 加运行锁和独立目录，不把循环改写当成修复 |
| `wall_ms < sum(stage_cpu_ms)` 应报错 | 并发时这是正常情况，而且现有计时是阶段墙钟，并非 CPU 时间 | 独立记录节点起止时间与阶段区间，禁止用阶段和代替墙钟 |
| full 默认意味着没有任何速度收益 | 冷启动全量不减少块数；已有快照/向量缓存可减少恢复工作 | 冷运行、恢复、缓存必须分别计量 |
| 没有新表即可断言“从未启动新应用” | 至多说明所查看数据库没有新表；也可能使用另一配置/数据库 | 不把该历史观察提升为所有部署的事实 |

### 1.2 当前实际调用链

```text
ExecutionService._build_execute_context
  └ 最新 plan_version + owner_id + TaskVectorStore 工厂
repo_ingest
  ├ clone 权限 / 本地模型缓存检查
  ├ 已发布记录恢复 / Pipeline(max_inflight 默认 1)
  ├ _clone → _ingest_repo → 显式 worker_client
  │    → 子进程内 GitingestAdapter._ingest_in_process → RepoDigest → 快照
  ├ _embed：仅暂存 digest 与发进度（没有向量计算）
  ├ _write → select_index_content → iter_chunks → build_candidate
  │    → cache.get_many → LocalRepoEmbedder（CPU，32 条/批，256 token）
  │    → cache.put_many → Chroma.add → count/ID/manifest 校验
  └ _card → RepoIngestService → prepare/infer/持久结果
       → 同事务发布 Evidence + RepoCard + published_collection
code_understanding → 每仓 query_repo → 每仓最多两片段 → 一次模型调用
comparison_builder → 按 repo_url 精确字符串匹配 code_insights
```

主要源码根目录为 `apps/api/mo_api/`。下文代码链接定位文件，函数名定位具体改动；行号会随后续修复变化。

## 2. 缺陷清单及详细修复

优先级定义：**P0**＝对应生产路径/性能开关发布前阻断；**P1**＝可信验收及规模化执行必需；**P2**＝后续独立加固。条件性问题明确标出触发条件，不声称每次执行都会触发。

### R01｜worker 与配置的体积契约冲突（P0，本机可触发）

- **表现与范围**：`.env` 当前仅核对的非敏感字段 `REPO_INGEST_MAX_BYTES=200000000`；父、子 worker 均拒绝 `>100000000`。探针返回 `WORKER_BAD_REQUEST`，真实节点会在发起摄取前失败。默认 50 MB 不触发此问题。
- **根因**：[config.py](../../apps/api/mo_api/config.py) 未约束上界；[worker_client.py](../../apps/api/mo_api/adapters/repo_ingest/worker_client.py) `_validate_settings` 与 [worker.py](../../apps/api/mo_api/adapters/repo_ingest/worker.py) `parse_request` 各自硬编码 100 MB。评审只看常量，遗漏节点显式客户端分支。
- **修复**：在共享 worker 契约模块定义一个 `IngestLimits`，Settings、序列化与子进程共用。建议保持 50 MB 默认，将已经使用的 200 MB 纳入可配置合法范围，上限 200 MB；超过上限在启动预检返回专用安全配置错误，禁止静默截断。此值约束提取内容，不冒充 Git 下载硬上限。200 MB 的内存可行性必须和 R02 一起验收。
- **入口**：节点显式创建客户端作为唯一生产路径；兼容进程内 adapter 仅由明确的兼容调用使用。删除重复开关判断或限制其职责，修正文档“生产默认关闭”的说法。
- **验证**：50/100/200 MB 边界在 Settings、client、worker 判定一致，0/负值/超过上限拒绝；用真实节点入口 + 假上游子进程验证选择 worker、父环境不变、200 MB 仅检查参数无需生成等量正文。不要用全局 `fake_ingest` 跳过此入口。

### R02｜背压漏接、实际扩容死锁与完整 digest 长期持有（P0，启用并发前）

- **表现**：生产 `PipelineHooks` 没传 `estimate/byte_size`，全部按 1 字节计；`held` 和 `prepared_for` 在节点结束前不释放。补字节计数后，`_reserve(actual-reserved)` 可能等待本任务自己的预留，也可能多个任务互等。
- **根因**：[repo_ingest_pipeline.py](../../apps/api/mo_api/services/repo_ingest_pipeline.py) 的全局整数预留不知道所有者；载入完整对象后才按实际大小申请，不能阻止此前的内存峰值。[节点](../../apps/api/mo_api/workflows/nodes/repo_ingest.py) 又长期保存对象引用。
- **修复步骤**：① clone hook 返回不可变快照句柄 `{snapshot_ref, utf8_bytes, file_count}`；② worker/父校验时形成可信字节计数；③ 在解压为 digest 前按句柄申请完整容量；④用所有者 ticket 记录预留，成功/失败/取消均释放；⑤单个超预算对象必须等其它 ticket 为零后独占，禁止先拿一小份再等待扩容；⑥返回结果只带持久引用，建卡审批恢复从引用重载；⑦删除 `held/prepared_for` 的完整正文长期引用。
- **过渡处理**：句柄改造前保持 inflight=1，并在单仓结束时释放 digest；不能把该过渡声称为硬内存预算。UTF-8 字节预算只是对象大小代理，必须另测 Python 字符串、JSON/gzip 复制和进程总 RSS。
- **验证**：估计严重偏小、单仓超预算、两仓同时扩容、取消等待者、建卡 needs_review 后恢复；断言队列完成、ticket 最终为零、未超额载入第二个 digest，监测父子进程总 RSS。现有“estimate 已等于 actual”的大对象测试不足。

### R03｜失去执行权仍继续计算，停止粒度过大（P0）

- **表现**：[vector_store.py](../../apps/api/mo_api/storage/vector_store.py) `_rights_ok` 未收到生产 `execution_check` 时恒真。SQL 发布 fencing 仍有效，但不能避免旧工作继续浪费 CPU/写候选。
- **更深层根因**：外层 `_WRITE_BATCH_CAP=5000`；一次 `_compute_in_thread` 可交给 embedder 5000 条。内部虽然按 32 条前向，却没有每批控制检查。仅把回调接上仍可能等近一个大批次；`asyncio.to_thread` 的 await 被取消也不等于线程停止。
- **修复**：将执行控制作为显式必填构造参数传入生产 v2 store。新 `ExecutionGuard` 绑定 task/plan/owner/attempt，线程内按检查点开独立短 Session 校验状态与 lease；不跨线程共享 Session。32 条计算批与 Chroma 写入批解耦：每计算批前后检查停止信号/执行权，立即校验并落向量缓存，再以 128～512 条有界写入。最终发布保留现有事务 CAS，检查回调不能替代它。
- **验证**：在第 1 个真实协调批完成后转移 lease/设取消，后续 embedding 批为 0，不发布；允许已经开始的一个计算批完成。恢复只补未落缓存的批。用同步屏障测试，而非只在开始前设置 `lambda: False`。

### R04｜needs_review 后已入场任务仍启动新模型调用（P0，并发 >1）

- **表现**：两仓、inflight=2、card=1；A 建卡报 needs_review，B 已等待 card 信号量，A 释放后 B 仍调用。探针 `card_calls=['a','b']`。现有测试只覆盖 inflight=1。
- **根因**：`_stopped` 仅在进入 inflight 后检查一次，信号量排队返回后不再检查。
- **修复**：阶段排队完成及副作用发起前重复检查停止/执行权；A 请求待审批后冻结新 clone、计算批和 card dispatch。已经发出的模型请求记录结果或 needs_review，不能假装撤销，也不能自动重发。正在安全完成的持久阶段可收尾，由唯一 owner 汇总状态；多仓评审按 repo/attempt 独立记录，不用一次模糊批准覆盖任意数量新请求。
- **验证**：A 失败时 B 等待 card、B 正在 clone、B 已发模型三种交错；前两种不产生新付费请求，第三种结果被持久化；拒绝后保留此前已发布仓库，恢复不重复请求。

### R05｜URL 别名破坏恢复判定和下游关联（P1，正确性优先）

- **表现**：原始 `https://github.com/o/r.git` 不等于持久 canonical `https://github.com/o/r`。节点 pending 用原始 URL 比较，可能对已发布仓再建候选；RepoCard 保留 digest 原始 URL，v2 洞察使用 canonical URL，[comparison_builder.py](../../apps/api/mo_api/workflows/nodes/comparison_builder.py) `_card_context` 精确比较时遗漏洞察。后者已直接调用函数复现。
- **修复**：进入节点时生成 `{display_url, canonical_source_uri}`，集合判断、持久主键、证据、卡片、洞察关联统一 canonical；展示保留原输入。下游兼容旧卡片时在比较处 canonicalize，不批量重写历史报告/证据。对带分支的 URL 保留 revision 范围；不要擅自把不同分支合并。新 plan 不因旧 state 的 `ingested_repos` 就跳过，必须查同版本发布记录。
- **验证**：`.git`、尾斜杠、host 大小写、query/fragment 的允许形态，重复输入别名去重；完成后重启 clone/embed/card 均为 0；比较包含本仓洞察且不串仓。路径大小写是否归一化另遵循 GitHub 身份契约，不能直接 lower 全路径。

### R06｜v2 无发布记录静默进入 legacy 归因（P0，条件性）

- **表现**：[code_understanding.py](../../apps/api/mo_api/workflows/nodes/code_understanding.py) `if not urls` 不区分“旧任务”与“当前版本没有可用索引”。legacy 仍将全局洞察放到首仓。正常 v2 摄取发布成功不会走该分支，不能断言首次运行必定发生。
- **附带耗时问题**：当前 `_v2_code_understanding` 在所有仓都 blocked 或检索失败时仍无条件调用一次 `code.understanding`；没有可用证据包也会增加模型等待。
- **修复**：显式版本/模式判定。只有无 v2 契约的历史任务允许兼容路径并发出安全兼容提示；已绑定 v2 的任务无索引时生成逐仓 gap/pending，触发既有 replan/等待策略，不查询旧集合、不调用全局归因模型。部分仓已发布时，失败仓也必须作为失败/gap 出现在完整仓库结果清单中；有效证据包为零时不发模型请求。
- **验证**：真正 legacy、v2 零发布、v2 部分发布、当前 plan 缺失但旧 plan 已发布、集合丢失/指纹冲突；断言模型是否调用、来源集合、gap 标签与事件。仅补一行日志不足以修归因。

### R07｜分层选择偏向 docs，关键样例/测试遗漏（P0，tiered 上线门禁）

- **本轮复核**：large 5000 文件、28266 块 → 866 文件、5000 块；其中 docs 857 文件，核心类别 1 + 入口 1；漏 `examples/quickstart.py`、`tests/test_main.py`。small/medium 保留全部。
- **根因**：[repo_index_policy.py](../../apps/api/mo_api/services/repo_index_policy.py) `_rank` 主要按路径，`_fill_remaining` 无类别配额；普通 JSON 无 data 类别；“有类别代表”不等于“代表有用”。
- **修复**：必需项来自用户已确认路径、依赖/运行配置、README 内的有效引用、入口可达关系；为 core/docs/examples/tests/config/data/other 分配块配额与最小覆盖，再用剩余预算回填。代表评分使用显式引用、入口关联、示例运行命令、测试配置/命名和目标相关性，路径仅作稳定破同分条件。generated/minified 保留材料并降权，只有该类材料时仍给代表或显式 gap；记录预算不足原因。
- **验证**：固定现有黄金集，增加变名/深目录/多语言/README 引用/罕见配置和中文目标的隐藏测试，选择器不得读取黄金文件。分别检查关键文件保留、按查询找回关键片段、类别块占比及最终证据包；任一关键门禁失败保留 full 默认。

### R08｜计算预算在生产没有完整执行语义（P1）

- **表现**：store 的 `compute_budget` 只由测试动态赋值；policy 的 full 直接返回，正常 tiered 也不检查耗时，只有 `_expand` 检查。`elapsed_seconds` 在节点未累计；一次 `expansion_state['approved']=True` 会影响本节点后续仓库。
- **边界**：这不能单独证明每次执行违反审批，因为任务本身可能已获长任务授权；但现有 180 秒配置不是统一可执行的硬预算。
- **修复**：保留预算能力并做实，不删除假守卫后宣称完成。用持久 `BudgetGrant(task, plan, repo/总任务范围, limits, approval_id)`，先按实际 cache miss 预留块数/计算量，按单调时钟检查剩余执行时间。full、tiered、回退、恢复同一入口；超额经现有 interrupt，批准新增有限额度，明确适用仓库/阶段/attempt。不能审批一次后布尔值无限放开。
- **验证**：full 超额、普通 tiered 超额、回退超额、全缓存命中、处理中耗尽、重启恢复、拒绝、重复批准；未授权的下一批计算为 0，预算不可被恢复重置。

### R09｜选择结果与阶段记录没有成为执行依据（P1）

- **表现**：`selection` 字段初始 None，生产没有把实际选择落库；`_content_for_index` 丢掉选择对象，只传正文。建卡服务又以节点传入的空 `goal` 重算一次选择，结果也未用于构建当前 candidate。主要完成状态集中在 snapshot/card/publish；其他阶段及实际选择缺乏对账依据。
- **影响**：不能解释哪些材料未向量化；重启重建候选时无法证明沿用原选择；配置哈希虽挡住部分变更，但未绑定完整 goal/摄取参数/选择清单。工作在 index 后、card 前失败时会再次重建候选并写库，即使向量命中缓存。
- **修复**：形成唯一 `SelectionManifest`，绑定 snapshot、canonical repo、plan、goal_hash、摄取配置、policy/chunker/model 版本、selected/deferred/reasons 与统计。选择只运行一次并持久化；各消费者接受相同 manifest。index 阶段保存候选名、清单哈希、验证结果；恢复先验证并复用完成候选，损坏才重建。卡片准备继续读完整摄取材料，不重算索引选择。
- **验证**：重启后 manifest 哈希相同、选择器与写入都不重跑；改 goal/config 触发版本边界；损坏候选重新构建但已缓存向量不重算；实际 Chroma ID 与 manifest 精确一致。

### R10｜阶段指标全局混合、易丢失且标注错误（P1）

- **表现**：[repo_ingest_metrics.py](../../apps/api/mo_api/services/repo_ingest_metrics.py) 的 `_RECORDED` 是进程全局无界列表，没有 task/repo/attempt 标签；生产不清空、不写 `metric_summary`。真实 embed 位于 write hook；card v2 的耗时也没有现有 legacy `measure_stage('card')` 包裹。快照压缩、选择与校验未分开计时。
- **修复**：注入每次运行独立的 `MetricSink`，显式关联 task/plan/repo/attempt/stage；线程通过参数继承而非共享清空全局列表。按阶段完成/批次聚合短事务持久化；记录失败/取消与累计有效工作，零 miss 也有 embed=0、cache hit 数。pipeline 通道改称真实工作（acquire/index/card），不伪造独立 embed 并行。NodeEvent 增加安全耗时/数量摘要，不暴露正文、路径或供应商原文。
- **验证**：双任务交错无串账、恢复无重复累计、缓存阶段可比、进程结束后仍可读取；阶段区间可重叠，节点墙钟以独立起止计。不要把整个全局 `recorded_metrics()` 直接写入某仓记录。

### R11｜基准没有测生产路径，验收函数未真正接入（P0，性能声明前）

- **根因与范围**：[benchmark_repo_ingest.py](../../apps/api/scripts/benchmark_repo_ingest.py) 仍调用 `add_chunks`；pipeline 只有一个仓且 `max_inflight=1`；clone/card 替身几乎无耗时；mixed-5/recovery 生成器拒绝执行；结果仅在所有 repeats 后写出；`_work/{variant}-repeat-{index}` 跨调用可复用旧目录。没有调用质量门禁。严格离线保护仅覆盖部分 HTTP 入口，不能等同全局禁网。
- **校验缺口**：`check_cache_accounting(4,1,1,0)` 被接受；只用总数也不能发现把失败伪装成同数量 hit。`phase_wall_time` 不验证计时来源。
- **修复**：抽取生产协调服务供节点与 CLI 共用；B0 显式标 legacy，B1 用修复后的 full/v2。加入多仓、可控失败/延迟、冷/暖/恢复场景；每轮独立 run ID 目录 + 原子结果或 JSONL，跨进程互斥；恢复运行要求输入指纹完全匹配。质量与速度分别输出，质量失败非零退出。逐请求/唯一计算键记录结果状态，验证非负、分区互斥、恒等式；节点计时由工具自身捕获，使用假时钟/屏障验证重叠。
- **验证**：故意删除黄金片段、伪造来源、遗漏失败仓、伪报缓存、复用脏目录、中断第 2 轮、启动第二进程；均应被识别。离线模式覆盖实际调用边界，缺模型缓存不得下载；不得靠 fake embedding 出具性能结论。

### R12｜失败仓的重复获取成本仍大，失败分类不足（P1）

- **现状**：[gitingest_adapter.py](../../apps/api/mo_api/adapters/repo_ingest/gitingest_adapter.py) 超时会再 `_run_ingest(lightweight)`；内容超限后也再次调用远端 ingest。lightweight 限制读取文件，不能保证减少 Git clone 下载。生产已有 worker 总 deadline（默认 180 秒），不能说完全没有超时上限。
- **修复的第一切片**：失败分为不可重试（无权访问/不存在/无效输入）、可重试瞬态（网络等）、内容超限、checkout 不兼容、结果未知。一次 repo attempt 共用剩余 deadline；自动重试至多一次且必须有可用剩余预算和明确改善条件；同类确定性超时不因换 include 就重新 clone。记录阶段与 attempts，失败仓纳入结果清单，不算缓存命中。
- **后续获取拆分**：先获取一次到任务内受控 checkout，保存真实 commit；同一 checkout 允许重读轻量内容，无需再次网络 clone。Git 下载量/时间与提取内容体积分别限制。远端元数据只能预估，不能当准确内容上限，也不能单凭估算把大仓拒绝掉。
- **验证**：mock clock + fake Git 捕获网络获取次数；确定性失败 1 次、许可瞬态最多 2 次、超限重读仍 1 次获取、超时终止进程树；五仓混合一个失败时其余成功和证据保留。对已获快照的恢复 clone 次数为 0。

### R13｜错误输出与 worker 环境边界（P1/P2）

- **P1 确定问题**：节点 `_card` 的一般异常把 `str(exc)` 与 traceback 写日志，并把 detail 放 NodeEvent/状态。即使大部分 v2 错误已有安全码，任意未包裹异常仍可能泄露绝对路径或上游文本。pipeline 也只检查 code 是否是字符串，没有固定白名单。
- **修复**：领域错误映射为固定 `safe_error_code` 和用户可操作文案；原异常不写公开事件/状态，内部诊断也脱敏、限长。注入带假 token/路径的异常，断言 API/SSE/DB 公开摘要均不包含。
- **P2 加固**：worker `_child_env` 复制整个父环境，还可继承 fake-upstream 测试开关和 PYTHONPATH；改为最小白名单（Windows 启动、临时目录、批准的代理/CA/Git 配置与 GitHub token），测试开关仅由显式测试构造传入。worker 不应通过构造完整 Settings 重载无关 `.env`；提取只接受 validated settings 的摄取核心。保留固定模块、shell=False、Windows 隐藏窗口、进程树回收。
- **验证**：用占位环境值检查无关模型密钥/测试开关不进入子进程；代理、证书与 Git 可用性不被破坏。该加固不代表已经发生密钥泄露。

### R14｜重复快照工作与失败候选残留（P2）

- **现状**：worker client 发布快照后 adapter 又 load，节点 `_persist_snapshot` 再 save，`_build_v2_candidate` 再 save；每次 save 都序列化/压缩/替换。未发布 candidate 或成功 attempt 文件可能积累。现有 cache 还会对同一批内相同 cache key 的多个 miss 重复计算。
- **修复**：R02 的快照句柄贯穿全链，校验一次并复用引用；计算前以完整缓存键批内去重并映射回所有来源块。GC 仅回收过期且不被任何 plan/已发布指针引用的候选/attempt；先预览清单，fenced 对账后处理，绝不按目录年龄删除活任务材料。
- **验证**：同一材料快照写入一次、跨仓相同文本只算一次但仍有独立来源 ID；重启后未发布残留可回收、已发布/活 lease/历史 plan 引用均保留。分页不稳定目前仅属待验证风险，先做多页静态集合契约测试，不认定已有数据损坏。

## 3. 实施顺序与交付边界

| 切片 | 内容 | 前置 | 可独立验收的产物 |
|---|---|---|---|
| S0 | R01、R05、R06、R13 公开错误 | 无 | 当前配置能进入 worker；身份与来源一致；无错误归因/原文泄漏 |
| S1 | R02、R03、R04、R08 | S0 | 可停止、可审批、不会容量死锁的生产协调路径；仍默认串行 |
| S2 | R09、R10、R11 | S1 的控制接口 | 可审计生产 B1、逐轮结果和自动质量判定 |
| S3 | R07、R12 | S2 | tiered 质量修复、失败仓有界获取，完成分项 A/B |
| S4 | R14、R13 环境；新优化需求 | S0～S3 | 去重/清理与渐进检索实验，不强行变更默认 |

各切片先增加能复现生产入口问题的行为测试，再实现最小修复并复跑相关测试；避免仅断言“属性不为 None”或直接测试替身。每个切片单独评审，合并时更新 context、配置示例和 Process。详细文件/接口、性能门槛、风险回退见配套计划。

## 4. 本轮证据与未验证项

本轮离线探针结果（没有真实克隆、模型请求或 ONNX 基准）：

| 探针 | 结果 |
|---|---|
| 生产入口 + adapter 路由替身 | flag=False，进入 worker 分支 |
| 当前 200 MB 参数经 worker 校验 | `WORKER_BAD_REQUEST` |
| 1 字节估计、2 MB 实际、1 MiB 预算 | 150 ms 内未完成；最大预留仍 1；主动取消后退出 |
| inflight=2，A needs_review，B 等待 card | B 仍被调用 |
| 不守恒缓存计数 `(4,1,1,0)` | 被接受 |
| large 选择器 + 固定黄金集 | 5000 块，漏 quickstart/test_main 两文件 |
| 原始 `.git` 卡片 + canonical 洞察 | 比较上下文没有该洞察 |
| 本地 SQLite FTS5 能力 | 内存数据库成功建表；不代表检索质量/速度已验证 |

探针脚本与结果在忽略目录 `output/repo-ingest-audit-20260922/`，可重复运行 `apps/api/.venv/Scripts/python.exe output/repo-ingest-audit-20260922/probe.py`。这是本轮诊断辅助文件，不是产品模块。首次 stdin 探针未产生可用结果，且 LiteLLM 导入尝试获取公开价格表被网络权限阻断；后续脚本设置本地价格表模式并得到上述结果，不把第一次调用算成功证据。

本轮复跑 9 个相关测试文件，**138 passed，118.48 秒，退出码 0**。使用当前已有测试，未把诊断探针混入通过数。首次运行因系统临时目录权限导致 138 个 setup error；改用工作区内唯一新临时目录后通过，没有修改测试断言。实际复跑命令：

```powershell
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
$ingestAuditTemp = Join-Path (Get-Location).Path ('output/repo-ingest-audit-20260922/pytest-' + [guid]::NewGuid().ToString('N'))
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_vector_store.py apps/api/mo_api/tests/unit/test_repo_ingest_service.py apps/api/mo_api/tests/unit/test_repo_ingest_repository.py apps/api/mo_api/tests/unit/test_repo_ingest_pipeline.py apps/api/mo_api/tests/unit/test_repo_ingest_worker.py apps/api/mo_api/tests/unit/test_code_understanding_sources.py apps/api/mo_api/tests/integration/test_repo_ingest_resume.py apps/api/mo_api/tests/unit/test_repo_index_policy.py apps/api/mo_api/tests/unit/test_repo_ingest_benchmark.py -o addopts='' -q -ra -m 'not live_model' -p no:cacheprovider --durations=5 --basetemp $ingestAuditTemp --tb=short
```

日志保存在同一忽略目录的 `pytest.log`。历史 `1410 passed` 不当成本轮结论。未运行完整后端/前端回归、真实任务、远端 embedding、GPU、付费模型或新的大仓耗时 A/B；文中 −82.3% 仅引用输入评审附录 C，并保留其范围限制。

交付文档的相对链接、代码围栏和空白已核对；原评审 SHA-256 保持 `069312a73452ec1220b063a6c224fd1e8d7fb77813ee19f2e2454a5384eceb6a`。全工作区 diff 扫描曾遇到历史 `runtime/pytest-basetemp` 文件访问受限，因此改为限定本次文档检查；没有清理或还原这些 runtime 文件。
