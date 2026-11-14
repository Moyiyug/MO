# MO 后端测试与验证上下文

> 2026-10-21 校准（命令与存量失败）。默认验证不调用真实模型、不克隆外部仓库、不污染业务 runtime。测试通过数必须附本次命令与范围；历史计数见 DevPlan/Process，不作为当前验收。

> 2026-11-11 补充：复现实验当前代码/命令/结果见 [本轮验证记录](../testing/2026-11-11-repro-development.md)。下方 10-22 失败清单是历史基线，不能代替当前分支的实际结果。本轮不安装依赖，真实模型仅在用户明确授权的固定样本、独立测试数据库与有限预算下调用。`scripts/kernel/verify_repro_local.py` 要求 `--live --source --output`，默认不调用；每例最多 24 次模型响应、估算 $0.05 和 210 秒。Windows 使用单独的用户目录工作区，位置写入输出证据。

上一轮在未修改的 `8be80bc` checkout 对照发现的 9 个失败是历史记录。11-11 后续合并验收已用 UTF-8 运行、固定 lens 夹具 LF 换行、修复前端组件导出，并补上 slot 离线重放的直接 embedder 隔离；当前结果见 [合并验收记录](../testing/2026-11-11-master-merge-validation.md)。旧清单不能用于豁免未对照的新失败。新增迁移时同步所有 head 断言，固定历史迁移的断言保持原版本。

## 1. 命令与收集范围

本地从仓库根运行（Windows 用 `apps/api/.venv/Scripts/python.exe`，Linux/macOS 用 `apps/api/.venv/bin/python`），只验证改动影响的用例和必要的 Windows 专项。全量离线回归默认在 GitHub CI 运行。

| 级别 | 何时 | 命令 | 说明 |
|---|---|---|---|
| 0 | 影响范围明确 | `python -m pytest -q -m "not live_model" -p no:cacheprovider <对应测试文件或 ::用例>` | 少于约 50 个用例时串行（不加 `-n`），多于时最多 `-n 2` |
| 1 | 影响范围分散，且已有可用 testmon 数据 | `python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2` | 仓库根、不带路径，也可串行 |
| CI 全量 | 共享基础设施改动、合并到 `master` 前，或负责人要求时 | GitHub Actions → `ci` → `backend-full` | 包含慢用例，显式排除 `live_model` |

改动 `conftest.py`、`pytest.ini`、数据库迁移或模型网关等共享设施时，本地点名跑代表性用例，广泛影响交给 CI。点名运行时纳入相关的慢用例。涉及 Windows 的虚拟环境、目录连接点或文件占用行为时，按改动点名跑 Windows 专项，例如 `integration/test_repro_lifecycle_api.py::test_approved_environment_revision_runs_workspace_python[windows-uv-alias]`。Ubuntu 全量记录只覆盖该环境实际执行的用例。

提交和合并可以引用同一受测代码、测试输入和相关环境的通过记录，前提是记录覆盖当前所需范围。交接记录应包含受测版本或快照、命令、依赖与离线环境，以及结果和覆盖范围。扩大范围时依据已有用例结果补齐缺项。如果现有记录无法确认覆盖，选择所需范围并说明原因。

每次 CI 工作流运行只由 `backend-full` 执行一次后端全量离线回归，临时数据库写入 CI runner 的临时目录。`backend-fast` 保留原检查名供分支保护使用，等待全量并转发其结果。PR 自动触发工作流。直接推送 `master` 不触发 CI。验收某个已推送的分支时，可在 Actions 中手动运行 `ci`。优先复用同一受测提交已有的通过记录或等待运行中的检查。交接记录附工作流链接、`backend-full` 打印的实际 checkout SHA 和用例结果。仅有本地改动或 CI 暂不可用时，全量验收记为待完成。

`backend-full` 使用 pytest `-v`。日志开头记录 xdist 实际启动的 worker 数，执行过程中逐条记录用例名和结果。

**已知存量失败**（2026-10-22 在 master `6ffa94f` 和关注视角分支上各跑同一组命令。两边失败名单相同，交接时只允许这些）：

- `unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions`：Windows 文件模式 `438`，断言是 `0o600`。master 与本分支都是这条断言失败。
- `unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only`：Windows 的 `os` 没有 `setpriority`。master 与本分支都是 `AttributeError`。
- `unit/test_research_worker.py::test_isolated_switch_calls_the_client_and_skips_the_env_swap` 在部分环境失败。这次两边都通过，只留下 langchain-community 弃用警告。
- `unit/test_gpt_researcher_adapter.py` 收集时导入失败：当时本地没装 gpt-researcher，缺 `langchain_classic`。本地受影响范围含此文件时，记录收集结果。
- 前端 `npm run lint` 两边都是退出码 1，5 个 error、2 个 warning：`AgentComposer.tsx` 卡片高度 effect 的 setState（master 第 286 行，本分支第 294 行）、`router.tsx` 的 react-refresh 只导出组件、`SettingsView.tsx` 的两处同样报错、`useElapsed.ts:45` 的 effect setState，以及 `TaskListView.tsx` 的 2 个 warning。

最近几个功能对应的测试：

- 计划生成：`integration/test_plan_generation_start.py`、`integration/test_agent_task_bridge.py`
- API Key：`unit/test_api_key_settings.py`
- 缓存布局：`unit/test_prompt_cache_layout.py`、`unit/test_report_prompt_cache_layout.py`
- 对话重写预算：`unit/test_chat_regeneration_plan.py`

Agent 工具调用的真实模型评测是 `apps/api/mo_api/tests/evals/run_agent_eval.py`（说明见同目录 README）。它不被 pytest 收集，只在数据库副本上跑，会付费调用，需要授权。

关注视角的真实效果评测是 `apps/api/mo_api/tests/evals/run_lens_eval.py`。pytest 不收集它。`--help` 和 `--dry-run` 不调用模型；`--dry-run` 打印每轮 58 个旅程、两轮 116 个，以及 `model_calls=0`。`--summarize --out` 只重算已有记录。`--live` 必须显式给出隔离 API 的 `--base-url` 和 `--out`，并拒绝指向端口 8000。它只走已经启动的对话、Studio 和引导学习接口。Guided 答案只能来自 `--answer-map` 里与实际题目哈希匹配的预先核准答案卡；没有匹配时记 `awaiting_oracle`，不计完成。

实验可靠性评测入口为 `apps/api/mo_api/tests/evals/run_experiment_eval.py`。`--dry-run --suite all` 只核对样本、阶段与预算。真实模式使用专用回环服务，隔离数据库、checkpoint、工作区和 Repro 凭据，按每次模型传输尝试记账。前后阶段共用预算，人工复核按尝试 ID 追加。Windows 可以为每个阶段指定通过完整性标签探测的独立用户目录。启动和审批命令见 [评测运行说明](../../apps/api/mo_api/tests/evals/README.md)，CPU 固定查询对照、运行记录和已覆盖范围见 [实验可靠性验证记录](../testing/2026-11-12-experiment-reliability-validation.md)。

磁盘与耗时的主因：`tests/conftest.py:46-56` 的函数级 `engine` fixture 每个用例都新建 SQLite 文件并 `create_all` 全部表（xdist 每个 worker 重复）。优化提议见 [P1-25](../maintenance/refactor-tasks/P1-25-test-db-template-proposal.md)（未实施）。

### 1.1 分层标记

`pytest_collection_modifyitems`（`apps/api/mo_api/tests/conftest.py` 末尾）自动打标记，测试文件里不手写：

- `unit`：`tests/unit/` 下全部用例；`integration`：`tests/integration/` 下全部用例。
- `slow`：`apps/api/mo_api/tests/slow_tests.txt` 中列出的节点 id（标准：单个用例 call 阶段 ≥ 1 s，2026-10-10 Linux 8 核 `-n auto` 实测）。可只写函数名以匹配全部参数。新增或变慢的用例超过 1 s 时加入清单；变快后移出。用 CI `backend-full` 的耗时日志，或给本地点名运行的用例加 `--durations=0`，查看 `call` 行。
- `live_model`：手写标记，需要单独授权（见第 4 节）。

### 1.2 testmon（增量选择）

- pytest-testmon 用 coverage 记录“每个用例执行到了哪些代码”，存到运行根目录的 `.testmondata`（已 gitignore）。之后只选中依赖了改动代码的用例。只改注释或空白不会触发。
- 第一次运行会跑全量并建库。没有可用数据时，本地用第 0 级，广泛影响由 CI 全量覆盖。
- 必须带 `--testmon-forceselect`：否则只要用了 `-m`，testmon 会自动关闭选择，退化为全量。
- 不要和 `-p no:cacheprovider` 一起用：testmon 2.2.0 会因读不到 `--lf` 选项报 `KeyError: 'lf'`。
- 从仓库根运行且不带路径参数，数据库在根目录。带上 `apps/api/...` 路径时，pytest 会改用 `apps/api/pytest.ini`，数据库落在 `apps/api/.testmondata`，两者互不共享。
- 改了 `conftest.py`、`pytest.ini`、依赖版本或 fixture 数据文件后，testmon 未必能感知。此类改动本地点名跑代表性用例，由 CI 覆盖全量。

### 1.3 xdist（并行）

- `-n auto` 按 CPU 核数起 worker。用例按 worker 分发，每个用例仍用自己的 `tmp_path` SQLite（`engine` fixture）、自己的 MemorySaver 执行图和 checkpoint 库。没有固定端口，也不写真实 `runtime/`，所以可以并行。
- 已知的时序敏感用例：它们靠固定次数的轮询（`for _ in range(N): await asyncio.sleep(...)`）等待后台任务，在高负载并行下可能偶发超时。`unit/test_execute_graph.py::test_execute_graph_interrupt_and_resume` 曾在 8 worker 下 4 次中失败 2 次。原因是内存中断标记先于 `waiting_user` 事件落库，已改为两者都出现后再断言，并放宽轮询次数。类似写法还在 `test_repo_ingest_worker.py`、`test_sse_events.py`、`test_repo_ingest_control.py`、`test_sse_connection_lifecycle.py`、`test_repo_ingest_resume.py` 中。遇到偶发失败，先单独重跑该用例确认；不要为通过并行而删除断言。
- 只跑一两个文件时，`-n` 的 worker 启动开销（约 5–8 s）比收益大，可以去掉 `-n auto`。

聚焦最近改造：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_model_gateway.py apps/api/mo_api/tests/unit/test_model_recipes.py apps/api/mo_api/tests/unit/test_vendor_request.py -q -m "not live_model" -p no:cacheprovider
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_discovery_node.py apps/api/mo_api/tests/unit/test_repo_discovery_brief.py apps/api/mo_api/tests/unit/test_repo_discovery_structure.py apps/api/mo_api/tests/unit/test_github_search_adapter.py apps/api/mo_api/tests/integration/test_repo_candidates_flow.py -q -m "not live_model" -p no:cacheprovider
```

根 `pytest.ini` 收集 `apps/api/mo_api/tests`，API 目录的配置收集相对路径 `mo_api/tests` 并提供 `pythonpath=.`；二者是不同工作目录的入口，不是两份套件。选择一个入口运行即可，不要各跑一次后把结果相加。两处 marker 注释只提到部分开关，完整定义以下表为准。`-p no:cacheprovider` 避免共享 pytest cache；必要时用新的临时 `--basetemp`，不要指向真实 runtime 或已有资料目录。

2026-10-21 静态盘点：后端有 274 个 `test_*.py`，参数化会使实际用例数大于函数数。前端有 5 个 Node contract 文件（`apps/web/tests/*.test.mjs`，共 54 个用例），由 `npm run test:contracts` 收集；131 个 Vitest 文件（786 个用例），由 `npm run test:unit` 收集，配置在 `apps/web/vite.config.ts`。另外还有 `npm run lint` 和 `npm run build`，后者包含 `tsc -b`。

任务事件流的长连接占用用 `integration/test_sse_connection_lifecycle.py` 覆盖：空闲 SSE 不保留连接、404、连接池耗尽时的 503，以及断连后订阅归零。审批交接用执行服务和 `PendingInterruptRepository.handoff_resumed` 的单元测试覆盖。这些测试不下载仓库、不调用真实模型。

## 2. 离线隔离与 fixture

`apps/api/mo_api/tests/conftest.py` 提供临时 SQLite engine、Plan SQLite saver、Execute MemorySaver、API client，并替换模型、RepoDiscovery、摄取、PaperQA/Web Research、向量化等依赖。API 测试通过 ASGITransport 访问实际 routes/services，外围模型/网络使用 fake。

实验问句分类、实验条件校验、读者报告校验（`test_reader_report_validation.py`）和读者报告提示词（`test_reader_report_prompts.py`）使用 `pure_unit` 标记。标记用例省略 SQLite 建表及执行图初始化，仍应用现有离线替身。显式依赖 `engine`、`plan_graph` 或 `execute_graph` 的标记用例会在收集时失败，尝试走数据库连接或工作流入口也会被拦截。

报告再生成的中英文措辞由 `unit/test_report_regeneration_feedback.py` 直接验证判定函数，也使用 `pure_unit`。章节接口保留代表性的 200 和 409 用例，分别验证仅目标产物增加版本、需重规划时版本不变。

注意真实边界：

- `conftest.py` 导入 `mo_api.main`，入口会加载根 `.env`。不要声称测试进程绝不读取 env；应保证真实 key 不被使用/输出，必要处显式 monkeypatch 配置。
- 部分 adapter unit 与 `test_paperqa_real.py` 自行负责隔离，没有采用全部全局 fake；新增类似例外必须检查所有外部入口。
- `live_model` 标记会解除部分模型 fake；项目全链 lane 还会解除 production adapter fake。所以默认命令显式排除 marker，不能只依赖 env 恰好未设置。
- `test_paperqa_real.py` 是已安装真实库的导入/API 契约测试，不发送真实 LLM 请求；不能因名称带 real 就当成需删除的 live 套件。
- 在可联网的 Windows 进程跑普通回归时，显式设 `MO_PAPER_SEMANTIC=0` 和 `MO_PAPER_TREE=0`。论文报告的语义增强使用独立的权重下载入口，Hugging Face 的离线环境变量不覆盖该入口。论文快照测试仍保留来源和顺序断言，嵌入下载契约由独立 fixture 验证。
- 独立 fixture 不可连接正式 SQLite/checkpoint/index，不以真实 GitHub/付费模型验证普通回归。
- 仓库/向量普通测试使用真实临时 Chroma 和确定性 fake embedding，不标 `live_model`。`--strict-offline` 基准才走本地 ONNX，缺缓存必须非零退出且不下载。fake 速度不是性能结果。

## 3. 领域覆盖与保留边界

| 领域 | 主要测试入口（均在 `apps/api/mo_api/tests/`） | 必须保留的保证 |
|---|---|---|
| Task/状态/删除 | `unit/test_state_machine.py`、`test_task_delete.py`、`integration/test_tasks_api.py` | schema/URL、合法迁移、409、关联清理、任务归属 |
| Plan/Discovery | `unit/test_plan_*`、`test_repo_discovery_*`、`test_github_search_adapter.py`、`integration/test_plan_flow.py`、`test_repo_candidates_flow.py` | Brief/召回/结构/重排/seed 豁免、选仓与批准、降级不克隆 |
| 模型 | `unit/test_model_gateway.py`、`test_model_recipes.py`、`test_vendor_request.py` | role/profile、配方预算、供应商字段、JSON 截断、tool response、脱敏与重试 |
| Durable execution | `unit/test_execution_control_repository.py`、`test_execution_service.py`、`test_execute_graph.py`、`integration/test_interrupt_resume.py`、`test_preflight_failures.py` | lease CAS、审批单赢家、startup/replan/restart、resume 不重复副作用 |
| Agent | `unit/test_agent_*`、`test_conversation_service.py`、`integration/test_conversations_api.py`、`test_conversation_sse.py`、`test_agent_*` | 5 skills/18 typed tools、service 边界、审批、幂等、重启恢复、消息/event 顺序 |
| Adapter/证据 | `unit/test_repo_ingest_adapter.py`、`test_paperqa_adapter.py`、`test_gpt_researcher_adapter.py`、`test_evidence_store.py` | MO schema 映射、来源、失败脱敏、临时资源、profile 配置 |
| Report V3/artifact | `unit/test_research_artifact_*`、`test_artifact_*`、`test_report_v3_*`、`unit/test_report_support_v2.py`、`unit/test_report_support_contract.py`、`unit/test_report_support_catalog.py`、`unit/test_report_context.py`、`unit/test_report_support_preflight.py`、`unit/test_report_sentence_bindings_v2.py`、`unit/test_report_support_manifest.py`、`unit/test_report_regeneration_entries.py`、`integration/test_research_artifacts_api.py`、`integration/test_report_closure_offline_chain.py`、`test_report_v3_*` | append-only、provenance、幂等/单事务、GET 零写、定向再生成/feedback、三个再生成入口在调用前阻断范围变化与依赖扩大、critical gate、V2 预检零大纲调用、恢复批准不自动执行、离线收口链覆盖八章/四模板/`write`/`bounded_gap`/`block` |
| 读者报告 | `unit/test_reader_report_*`、`test_report_generation_stage_repository.py`、`test_report_evidence_index.py`、`test_report_progress.py`、`integration/test_report_progress_api.py` | 精确证据绑定、语言/叙事、授权句子修复、付费阶段复用、版本隔离/进度只读 |
| 旧报告兼容 | `unit/test_report_v2.py`、`test_report_service.py`、`test_report_*seed*`、`test_report_polish.py` | legacy 读取/投影仍有生产调用，不能凭文件名删除 |
| Demo/沙箱 | `unit/test_sandbox_guard.py`、`integration/test_demo_fixtures.py`、`test_e2e_smoke.py` | 默认关闭、审批/白名单/限目录、run log、离线样例闭环 |

非 pending 关键 claim 有 evidence、无 run log 不称复现成功、GET 不生成、critical blocker 不被总分放行等应同时有领域与边界验证；相似主题不等于重复。

24 个 `test_research_quality_regression.py` 场景覆盖四模板 × 六条件的 artifact/quality；12 个 reader-ready fixture 场景覆盖读者叙事、关系、语言与确认语义。两组互补，不能只凭 fixture 数量合并。旧 schema 1.0/fallback draft 可读但不可确认；诚实的 insufficient 可以确认。

## 4. 真实验收：必须单独授权

| 文件 | 精确开关（值为 `1`） | 范围 |
|---|---|---|
| `integration/test_agent_live_model.py` | `MO_RUN_AGENT_LIVE_MODEL_TESTS` | 生产 skill selection + 两次 tool-calling turn，当前断言 3 次逻辑模型调用；本地 FastAPI/SQLite/审批恢复 |
| `integration/test_report_v3_live_model.py` | `MO_RUN_LIVE_MODEL_TESTS` | 真实中文 reader-ready 报告、定向 depth 再生成与幂等复用；当前逻辑预算 80 |
| `integration/test_task_to_report_live_model.py` | `MO_RUN_LIVE_TASK_FLOW_TESTS` | 空仓 TaskCreate、真实 GitHub 发现/公开仓摄取到报告；当前逻辑预算 80 |

调用预算以测试源码为准；内部传输重试不是新的逻辑阶段，因此逻辑次数不等于供应商 HTTP 次数/费用上限。Agent runtime 最多 6 个 tool proposals 与 live test 的 3 次模型调用是不同维度。启用前明确数据范围、调用/费用/时间预算；不执行未授权私有访问，不输出密钥/供应商原文。

仅在授权后，例如运行 Agent lane：

```powershell
$env:MO_RUN_AGENT_LIVE_MODEL_TESTS='1'
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_agent_live_model.py -m live_model -q -p no:cacheprovider
Remove-Item Env:MO_RUN_AGENT_LIVE_MODEL_TESTS
```

报告两个 lane 同样选择精确文件及对应开关；不要一次打开三个开关跑全部测试。离线通过、单次 selection probe 和完整 live chain 必须分开记账；本轮文档维护未运行任何 live lane。

烟测入口 `scripts/smoke_live_image_framework.py` 在没有已有授权时拒绝真实运行，也不发出模型请求。`--authorize-live` 的普通非空字符串同样拒绝，不会把未知费用自动确认。离线判定和会话续记由 `scripts/test_smoke_live_image_framework.py` 覆盖。结构化 `SmokeAuthorization` 只驱动 `run_smoke_driver`。已有 `task_id` 的续跑不重新生成计划，不再 POST `/api/tasks`、`/plan`、`/repo-candidates`、`/clarifications`、`/approve-plan` 或第一次空 JSON `/execute`。第一次 `task_id` 为空时仍创建、计划、批准并 execute 一次。顺序仍是计划、候选确认、澄清和 approve-plan；批准不是 200 不发第一次 execute，第一次 execute 可以是空 JSON。之后若状态是 `PLANNING`、`PLAN_APPROVED` 或 `EXECUTING`，报告未通过且限额未触发，就继续读任务、卡片、比较、快照、证据、进度和质量。时钟不动且观察相同，两次后停止，不按分钟睡眠。传输失败在 60 分钟窗口内返回后重试，不立刻退出码 3；退出码 3 用于 API 故障满 60 分钟或任务时间预算。本次只把本轮时钟累加进 `task_seconds_used`，不用 `last_substantive_at` 补记空闲。create、execute、confirm、export、恢复类别、逻辑预算、传输预算和已批准仓库写入会话；旧投影缺字段时用默认值。`report_recovery` 仅在授权且中断是新的时 POST；非 200 不增加 `recovery_count`，422 非 0 退出。200 且响应带 `execution_context` 时，接着 POST execute，JSON 含 `idempotency_key`、`interrupt_id`、`expected_plan_version`、`expected_input_fingerprint`。只有这次 execute 返回 200 才调用 `record_recovery`。缺少 `execution_context`、execute 不是 200，或调用返回 None 时不记录，不把该中断留在 `handled_interrupt_ids`，并以非 0 退出；之后的一次调用仍可再 POST 这次 execute。同一组澄清答案第二次不提交。错误指纹含 `unknown` 时 `reconcile(unknown_paid=True)`，捕获 `SmokeSessionDamaged` 后退出码 4，不降低计数。任务事件游标是 `task_event_seq`，请求 `GET /api/tasks/{id}/events?since=<task_event_seq>`，超时 1 秒。它和烟测日志 `last_seq` 分开，日志序号更高也不会挡住更小的任务事件序号。JSON `events` 里更高的 `seq` 只推进 `task_event_seq`。SSE、超时或没有 `json()` 不改 `task_event_seq`，循环继续。不读 SQLite，不阻塞。本地 ledger ref 仍指向 issues 账本。空证据或较短的比较不会让 `generation_passed` 为真。会话文件只写在调用方给出的目录，默认是 `output/smoke-remediation/<smoke_session_id>/`。根 pytest 的 `testpaths` 不收集 `scripts/`，三态门禁需要单独跑这个文件，并另跑 `apps/api/mo_api/tests/integration/test_smoke_driver_api_flow.py`。`--task-id` 只在已有授权下表示准备恢复哪一个任务；CLI 授权检查通过也不会在本入口自动调用模型。这次没有 live run。RPT-016 仍是 open。

2026-10-01 的报告收口离线记录在 `docs/maintenance/2026-10-01-report-generation-closure-acceptance.md`。`integration/test_report_closure_offline_chain.py` 用假模型网关跑真实 builders、V2 catalog、写作器、strict parser、两个 validator、两张 operation repository、恢复服务和报告 API。八章、四模板，以及 `write`、`bounded_gap`、`block` 都在这条链上。GET 不创建报告，也不批准计划。新鲜中文 v2 三仓 live 链、live confirm 和 Markdown 导出都没有运行。干跑字段保持未知。同一天的三态门禁使用 `pytest -q -ra -m "not live_model" -p no:cacheprovider --override-ini addopts=`。collected 按 passed + failed + skipped + xfailed + xpassed + deselected 计算。legacy 退出码 0：collected 1899、passed 1896、failed 0、skipped 0、xfailed 0、xpassed 0、deselected 3，3197.34s。shadow 第一次退出码 1：collected 1899、passed 1895、failed 1、skipped 0、xfailed 0、xpassed 0、deselected 3，2359.63s。失败是 `test_execute_graph_interrupt_and_resume`。单独重跑退出码 0，collected 1、passed 1、failed 0、skipped 0、xfailed 0、xpassed 0、deselected 0，3.00s。v2 退出码 0：collected 1899、passed 1896、failed 0、skipped 0、xfailed 0、xpassed 0、deselected 3，2333.75s。这组数字是这次命令的输出，不是历史 1692 或 1823。离线通过不写成 live 文献结论已接受。

T10A 的离线验收使用 `test_reader_report_failure_replay.py`、`test_report_recovery_lifecycle.py` 和 `test_report_v3_workflow.py`，再加三态全量。它不代替 live lane。没有 `MO_RUN_LIVE_MODEL_TESTS` 时不能把离线通过写成真实三仓报告已验收。

T10B 使用同一组三个文件验收 T7B/T8B/T9B：缺仓不跳过比较、零来源仍是缺口、进度只读这三项。中文改写仍是 strict xfail，不能算通过。三态全量和烟测脚本要单独记数。离线结果不能写成 Keras/Detectron2/CVNets 的 live 通过，也不能代替大仓容量。

## 5. 测试冗余与新增原则

具体到文件、测试名、行号、保留方及落地对照见 [2026-09-21 测试审计](../maintenance/2026-09-21-test-suite-audit.md) §8。

- §3 的 10 个同层重复用例已删除，保留指定替代方；有限 §5 合并未降低 pathname/SafeMarkdown/rAF/WelcomeScene 禁令。
- 弱断言已改为会失败的输入（Plan 聚合、风险分组、证据附录分组、无 run_log）；不能再靠删测试掩盖覆盖缺口。
- fixture 可共享不等于整组测试冗余；库契约/服务/API、正常恢复/故障窗口各有职责。
- 新增测试应能在目标行为被破坏时失败；避免只验证自建字面量或源码里出现一个单词。
- 源码扫描用于明确架构/安全禁令；业务行为优先通过真实函数/组件/API 验证。编译期 `satisfies` / `@ts-expect-error` 由 TypeScript build 验证，不能把运行时 `toBeDefined()` 当 schema 校验。

后端新增功能覆盖 happy path、关键失败路径；涉及副作用加审批/幂等/恢复；报告改动加版本/证据/critical gate；Agent 加事件续传/工具边界。改文档/注释无需新增同构测试，核对链接、配置值与代码契约即可。验证结果附日期、命令、范围、失败/跳过情况，不使用旧总数作为 DoD。
