# MO 通用智能体内核重建计划（参考 DeepSeek Harness 设计）

- 日期：2026-10-28（Asia/Shanghai）
- 分支：`feature/agent-kernel`（自 `master` e3b63ca）
- 状态：已确认（2026-10-28 14:37），执行阶段 0–4

## 已确认决策（2026-10-28）
- 评测主模型：`deepseek-flash`（v4-pro 不作主线）。
- 沙箱网络：白名单默认自动放行 —— GitHub、HuggingFace、PyPI 及其国内镜像（清华/阿里/中科大 PyPI、hf-mirror.com）；其余域名走 ask。
- **沙箱改为 dsh 式原生 OS 后端（用户未装 Docker）**：沙箱是一个接缝（seam），后端为 Linux bwrap（+Landlock 探测）、macOS Seatbelt（sandbox-exec）、Windows 受限令牌/ACL（尽力而为，报告 partial）；Docker 仅作为"检测到才启用"的可选后端。文件效果模式 `read-only / workspace-write / danger-full-access`；每次调用携带策略；执行结果报告 enforcement `full|partial`；区分"沙箱拒绝（denial）"与"运行器失败（runner failure）"；没有可用后端时 **fail-closed**（`SANDBOX_UNAVAILABLE`），确认则降级为只读模式（read/grep/glob/todo 可用，bash/write/edit 需审批后才可在 danger-full-access 下运行，或直接拒绝）。
- **审批照 dsh**：结果为封闭集合 `allowed-once / rejected / cancelled / unavailable`，除 allowed-once 外一律拒绝；每会话策略 `ask|never`；`approval/asked`、`approval/decided` 审计事件写 JSONL（不进模型上下文）；沙箱拒绝的命令 → 升级请求 → 批准后以更宽模式一次性重试。
- 网络白名单保留为策略层（GitHub/HF/PyPI+镜像自动放行，其余 ask）。
- **总原则：每个内核组件优先照 dsh 的设计与行为（读 dsh 文档与源码后用 Python 重写，不复制代码）**；偏离之处在第 8 节记录原因。
- dsh 基线固定为 commit `f3803c9`（2026-10-28 拉取），评测开始前再确认。
- 参考：DeepSeek Harness（dsh，https://github.com/deepseek-ai/deepseek-harness ，MIT，TypeScript）。只借鉴架构与思路，**不复制代码**，全部用 Python 在 `apps/api/mo_api` 内重写。

## 0. 目标与非目标

**目标**
1. 在 MO 后端内实现一个通用智能体内核 `mo_api/kernel/`，能力覆盖 dsh 的主体：循环、工具、压缩、会话持久化、子智能体、权限、沙箱、事件钩子、Profile。
2. 在固定题集上与 dsh 本身（同一 DeepSeek 模型）对照，成功率差距 ≤ 5 个百分点，步数/费用不超过 dsh 的 1.3 倍，缓存命中率 ≥ 90%。
3. 现有固定流程（开题导师、学习式对话、任务报告、仓库研究、PaperQA、调用路径图）逐个迁移为"内核 + Profile"，旧路径保留并由开关控制，直到对照通过。
4. Docker 沙箱随项目打包，用户零配置。

**非目标**
- 不引入 Node/dsh 进程作为运行时（dsh 仅作评测基线）。
- 不改报告生成的 V3 管线本身（只改它调用智能体的入口）。
- 不在本计划内做复现陪练业务功能（在内核阶段 6 之后单独立项）。

## 1. 现状摸底（代码事实）

| 模块 | 位置 | 现状 | 问题 |
|---|---|---|---|
| 回合运行时 | `agents/runtime.py`（2411 行，`AgentTurnRuntime.run/resume`） | 单类里同时有：模型调用循环、技能路由（`_routed_skill/_forced_skill/switch_skill`）、证据/引用门（`_needs_citation`、`mark_pending_sentences`、`_ClaimGateError`）、审批（`_request_approval/resume`）、历史窗口（`history_window_start`、`history_projection_note`）、开题/学习模式特判（`_proposal_state`、`_guided_on`、`_guided_answer_unrecorded`）、中文守卫（`_explains_in_chinese`） | 通用循环与业务规则耦合，无法给新场景复用；无取消/插话；历史靠"截窗+投影说明"，不是追加式压缩 |
| 工具层 | `agents/tools/registry.py`（220）、`contracts.py`（40）、`domain_tools.py`（458）、`result_budget.py`（38） | Pydantic 定义 + `invoke` + 超时 + `sanitize_summary`；结果截断有预算 | 无通用工具（bash/read/edit...）；超长结果只截断不落盘；工具顺序未在会话级冻结（目前靠 `adapters/model_gateway/tool_names.py` 部分保证） |
| 策略/守卫 | `agents/policy.py`（`AgentPolicyGuard`、`validate_assistant_claims`）、`agents/guards.py`（`TurnToolGuard` 重复调用/强制作答） | 业务向策略 | 没有"命令/文件/网络"类权限分级 |
| 技能目录 | `agents/skills/catalog.py`（task-workflow、evidence-qa、literature-scout、research-design、report-critic、notebook-qa、guided-tutor、proposal-mentor） | Python 代码硬编码 | 应变成 YAML Profile |
| 模型网关 | `adapters/model_gateway/{gateway,profiles,recipes,structured,cache_telemetry,tool_names,vendor}.py` | 已有缓存遥测（`MO_CACHE_LOG`，单会话命中 95%） | 可直接复用为内核的 Provider 层 |
| 计划图 | `workflows/graph.py`（LangGraph + SqliteSaver，审批门） | 计划生成固定流程 | 保留，不进内核；仅审批门对接统一审批 |
| 调用路径图 | `services/notebook_callgraph.py`（1852 行） | 从仓库静态分析生成 | 增加"从会话 JSONL 回放生成运行时调用路径"的数据源 |
| 开题 | `routers/proposals.py`（243）、`services/proposal_service.py`，技能 `proposal-mentor`；测试 `tests/unit/test_proposal_*.py`、`tests/integration/test_proposals_api.py`、`tests/evals/proposal_cases.yaml` | 依赖 runtime 内特判 | 迁移为 Profile + 钩子 |
| 学习式对话 | `services/notebook_guided.py`、`learning_preferences.py`、`notebook_mastery.py`，技能 `guided-tutor` | runtime 里 `_guided_on` 等特判 | 迁移为 Profile + 钩子 |
| 任务报告 | `services/report_*`、`reader_report_*`、`report_v3_*`、`agent_research_facade.py`、技能 `task-workflow/report-critic` | 管线自身是确定性流程，只有研究/批评环节走智能体 | 只替换智能体入口 |
| PaperQA | `services/papers/`、`notebook_ask_papers.py`、`notebook_paper.py`，技能 `evidence-qa/notebook-qa` | 工具化 | 迁移为 Profile；后续可作只读子智能体 |
| 入口 | `services/conversation_service.py:486-514` 构造 `AgentTurnRuntime` | 唯一构造点 | 在此加开关分流 |

## 2. 目标架构

```
mo_api/kernel/
  loop.py          # AgentLoop：模型→工具→结果循环
  control.py       # 取消令牌、插话队列、wait_idle
  limits.py        # 步数/token/费用/墙钟上限
  messages.py      # 内部消息模型（与 provider 无关）
  provider.py      # 适配 adapters/model_gateway（流式、usage、cache 字段）
  tools/
    schema.py      # ToolSpec：name, description, params(JSON Schema 由 Pydantic 生成), side_effect 等级, timeout
    registry.py    # 会话级冻结 ToolSet（按 name 排序，序列化后取 hash）
    results.py     # 结果预算：超长写 runs/<session>/artifacts/<id>.txt，模型只看头尾+路径
    builtin/       # bash, read, write, edit, grep, glob, todo, task(子智能体)
    domain.py      # 包装现有 domain_tools 为 ToolSpec
  context/
    compaction.py  # 追加式压缩
    budget.py      # token 估算
  session/
    store.py       # JSONL 追加写、fsync、索引
    replay.py      # 回放/恢复/导出调用路径
  subagent.py      # 进程内派生子循环
  permissions/
    tiers.py       # allow / ask / deny 规则
    approvals.py   # 与现有审批表、前端弹窗对接
  sandbox/
    docker.py      # 容器生命周期（docker SDK 或 CLI）
    image/Dockerfile
  hooks.py         # 事件总线：pre/post tool、step、compaction、usage…
  profiles/
    loader.py      # YAML → AgentProfile
    *.yaml         # proposal-mentor, guided-tutor, evidence-qa, … , general-coder
```

### 2.1 智能体循环（对应 dsh agent-loop）
- `AgentLoop.run(session, user_input) -> async iterator[Event]`。每步：组装请求（冻结前缀 + 历史 + 追加尾部）→ 流式调用 → 解析工具调用 → 并发执行只读工具、串行执行写工具 → 写回结果 → 判断终止。
- **取消**：`CancelToken` 贯穿 provider 流与工具执行；工具执行收到取消时杀掉沙箱进程；会话记录 `cancelled` 事件，保证可恢复（未完成的 tool_call 补一条"已取消"结果，避免下一轮请求格式非法）。
- **插话**：`interject(text)` 放入队列，在下一个"步边界"作为 user 消息追加（不打断正在跑的工具；若用户要求立即中断则走取消）。
- **wait_idle**：`await loop.idle()`，供 API 层/测试/子智能体使用。
- **上限**：`Limits(max_steps, max_tokens, max_cost_usd, wall_clock_s)`；触达时注入一次"请收尾作答"提示（等价现有 `_budget_note`/`force_answer`），再超则强制结束。
- 现有业务规则（引用门、中文守卫、技能路由）不放进 loop，改为 **钩子**（见 2.9）。

### 2.2 工具层
- 统一 `ToolSpec`：Pydantic 参数模型 → JSON Schema；`side_effect ∈ {read, write, exec, network, cost}` 供权限层使用。
- **会话级冻结**：会话开始时按 Profile 解析出工具集，按 name 排序、序列化、计算 `toolset_hash` 写入会话头；整个会话不变（技能切换也不改工具列表，改为"可用性"在工具结果里拒绝 + 系统提示说明，沿用现在 `held_off_tools` 的思路）。这是保持 DeepSeek 前缀缓存命中的关键。
- **超长结果落盘**：超过预算（默认 8k 字符，可按工具配置）写入会话 artifacts，返回 `头部 N 行 + … + 尾部 M 行 + 文件路径 + 总行数`，模型可再用 `read` 分页读。替代现在只截断的 `result_budget.py`。
- 工具错误统一为 `ToolError(code, message, resolution, retryable)`（沿用 registry `_error` 形状）。

### 2.3 基础工具
| 工具 | 说明 | 默认权限 |
|---|---|---|
| `bash` | 在沙箱容器中执行，超时、输出预算、可后台 | ask（只读白名单命令 allow） |
| `read` | 带行号、offset/limit 分页 | allow（工作区内） |
| `write` / `edit` | edit 用精确字符串替换，要求先 read 过（防盲改） | ask / Profile 可设 allow |
| `grep` / `glob` | ripgrep 包装 | allow |
| `todo` | 会话内任务清单，进入事件流供前端显示 | allow |
| `task` | 派生子智能体 | allow（子智能体自身受限） |
| `web_fetch`/`web_search` | 可选，走网关 | ask |
现有 domain tools 全部包装为 ToolSpec，行为不变。

### 2.4 上下文压缩（追加式）
- 触发：估算 token > 模型上下文 × 0.75（V4 系列 1M 上下文，实际按 Profile 设置的软上限，如 128k，控制费用）。
- 做法：用同一模型生成结构化摘要（目标、已做、关键发现、文件/证据引用、待办），作为一条新消息**追加在尾部**；被摘要的旧消息在**下一次请求**中以"折叠占位"呈现 —— 但为保住缓存前缀，策略是：系统提示 + 工具定义 + 第一条用户消息永不改动；压缩点之后的新请求前缀 = 固定头 + 摘要 + 新消息，命中率在压缩后的第一次请求下降一次，随后恢复。
- 单测断言：压缩前后固定头字节完全一致；压缩后连续两次请求的前缀一致。
- 替代 runtime 中的 `history_window_start/history_projection_note`。

### 2.5 会话持久化 / 恢复 / 回放
- 文件：`runtime/sessions/<session_id>.jsonl`，每行一个事件 `{seq, ts, type, payload}`；类型：`session_start(profile, toolset_hash, model)`、`user`、`assistant`（含 reasoning、tool_calls）、`tool_result`、`compaction`、`approval_request/decision`、`usage`、`cancel`、`subagent_start/end`、`end`。
- 追加写 + 每步 fsync；DB 中的会话/消息表仍是前端的权威来源（双写，阶段 3 后对账测试）。
- 恢复：读取 JSONL 重建消息数组，补齐未完成 tool_call；审批 `resume` 改为基于 JSONL 恢复，替代现在的 `_resume_must_parse_snapshot` 快照机制。
- 回放：`replay.py` 导出 `(step, tool, args摘要, 文件/符号)` 序列，给 `notebook_callgraph.py` 增加"运行时路径"图层。

### 2.6 子智能体
- 进程内派生新的 `AgentLoop`，独立消息历史、独立 `Limits`、默认只读工具子集（read/grep/glob/web 与只读 domain 工具），共享父会话的沙箱只读挂载。
- 父只拿到最终摘要（+ 子会话 JSONL 路径），不把子过程塞进父上下文。
- 子会话工具集同样冻结；并发上限默认 3。
- 首批用途：仓库研究、PaperQA 抽取论文指标、issue 检索。开题流程暂不用。

### 2.7 权限分级与审批 UI
- 规则 `deny > ask > allow`，按 `tool + 参数模式` 匹配（如 `bash: "pip install *" → allow in sandbox`、`bash: "rm -rf /*" → deny`、路径越出工作区 → deny、联网到非白名单域 → ask）。
- Profile 定义默认档：`read-only`、`workspace-write`、`sandbox-full`。
- `ask` 时发 `approval_request` 事件 → 复用现有审批表与 `agent_approval_details.py` → 前端弹窗（允许一次 / 本会话允许 / 拒绝）→ 恢复循环。
- 与 `workflows/graph.py` 的 `approval_gate` 保持独立，但 UI 组件复用。

### 2.8 沙箱（原生 OS 后端，零配置；Docker 可选）
> 以下 Docker 描述降为“可选后端”；主路径见文首已确认决策与 `kernel/sandbox/`（`seam.py` 接缝、`bwrap.py`、`seatbelt.py`、`windows.py`、`docker.py`、`policy.py`、`classify.py`）。
- 仓库内提供 `infra/sandbox/Dockerfile`（Python 3.11/3.12 + 常用构建工具 + git + ripgrep，国内镜像源可选）与 `docker-compose.yml` 中的 `sandbox-builder` 服务。
- API 首次需要沙箱时自动检测 Docker：没有镜像则自动 `build`（显示进度事件）；Docker 不可用时降级为"无执行模式"（只允许 read/grep），并在 UI 给出一行说明，不报错。
- 每会话一个容器：工作区目录挂载为 `/work`（读写）、其他只读；默认网络白名单自动放行（GitHub、HuggingFace/hf-mirror、PyPI 及国内镜像），其他域名 ask；CPU/内存/时长限制；会话结束自动销毁。
- 用户不需要写任何配置；高级项（GPU、镜像源）放在现有网络设置页（`routers/network_settings.py`）。

#### 2.8.1 分平台矩阵（按 dsh 每平台设计；`kernel/sandbox/platform.py` 统一探测）
启动时（`MO_AGENT_KERNEL` 开启）在 lifespan 中运行 `capability_report()` 写日志，并新增 `GET /kernel/sandbox`（关闭时不注册路由）。UI 展示尚未做。

| 项 | Linux | macOS | Windows |
|---|---|---|---|
| 首选后端 | bwrap（只读根 + 可写根 bind，`/tmp` 先绑会话临时目录） | Seatbelt `sandbox-exec` SBPL：默认允许、拒绝 file-write*、放行根/临时目录（realpath，处理 `/private` 前缀） | 受限令牌 + Low 完整性级别 + icacls 低标签 + Job 对象（`win_launch.py`） |
| 次选 | Landlock（ABI 探测：≥3 为 full；<3 为 partial，打印 NOTICE；<2 无 REFER） | Docker（可选） | Docker（可选） |
| 无后端 | 只读模式（无执行），fail closed | 同左 | 同左 |
| enforcement | full / Landlock<3 partial | full（仅文件写） | **partial**（网络、读不受限） |
| 启动器失败判定 | bwrap 签名；Landlock `mo-landlock:` 且退出码 125 才算 runner_failure（dsh 复盘 0004） | `sandbox-exec:` 签名 | `mo-lowbox:` 且退出码 125 |
| Shell | `bash -lc`，退回 `sh -c` | 同左 | pwsh → powershell，`-NoProfile -NonInteractive -Command`，前置 UTF-8 OutputEncoding；不默认 Git Bash |
| 路径语义 | 区分大小写 | 按 POSIX 比较（realpath 规范化） | 盘符大写化后 casefold、`/`→`\`、去 `\\?\`/`\\?\UNC\` 前缀、UNC、>240 字符加长路径前缀；包含判断防前缀误判 |
| 符号链接/联接点 | 绑定前 realpath | realpath | 按 realpath 解析；联接点逃逸**未验证** |
| 临时目录 | 每会话目录 → `TMPDIR` | 同左 | `TEMP`/`TMP` |
| 进程树终止 | 新进程组 + `killpg` | 同左 | `CREATE_NEW_PROCESS_GROUP` + `taskkill /T /F`；启动器内 Job 对象 KILL_ON_JOB_CLOSE |
| 编码/换行 | UTF-8，CRLF→LF | 同左 | 先 UTF-8，失败退回 ANSI 代码页（如 GBK），CRLF→LF；设 `PYTHONIOENCODING=utf-8` |
| 环境变量 | 白名单 + 去除含 KEY/TOKEN/SECRET/PASSWORD/CREDENTIAL/COOKIE 的变量 | 同左 | 同左，名称大小写不敏感（`Path`/`SystemRoot`） |

测试：纯逻辑测试（路径、shell 选择、解码、环境、Landlock 访问位、通知行分类、能力报告结构、端点开关）在 Linux 运行；真实 Landlock 测试在本机（内核 6.12，ABI 6）通过；Seatbelt / Windows 真实测试带平台标记，Linux 上跳过。

**未验证**：Windows 启动器（受限令牌/低完整性/Job 对象/icacls）从未在真机运行；macOS Seatbelt profile 未在真机运行；Landlock ABI<3 的 partial 路径仅单测覆盖；Windows 联接点与长路径的实际行为未验证。

### 2.9 事件钩子与遥测
- `HookBus`：`on_session_start, before_request, after_response, before_tool, after_tool, on_compaction, on_approval, on_usage, on_end`；钩子可观察、可修改（如 before_tool 拒绝）、可追加提示。
- 内置订阅者：SSE 推送（接 `services/conversation_event_bus.py`/`event_bus.py`）、缓存遥测（接 `cache_telemetry.py`）、JSONL 写入、费用累计。
- 业务规则改成钩子：引用门/证据账本（`policy.validate_assistant_claims`、`mark_pending_sentences`）、中文守卫、`TurnToolGuard` 重复调用、开题阶段推进、学习模式记录。

### 2.10 YAML Profile
```yaml
id: proposal-mentor
model: deepseek-v4-pro
thinking: true
prompt: prompts/proposal_mentor.md
tools: [read, grep, glob, todo, proposal.*, evidence.*]
permissions: read-only
limits: {max_steps: 24, max_cost_usd: 0.5}
hooks: [citation_gate, chinese_guard, proposal_stage]
compaction: {soft_limit_tokens: 120000}
subagents: []
```
由 `agents/skills/catalog.py` 的 8 个技能一一生成初版 YAML（加载器测试保证字段等价）。另新增 `general-coder`（对标 dsh 默认 profile，用于评测与复现陪练）。

## 3. 固定流程适配清单

| 流程 | 现入口 | 适配方式 | 兼容策略 |
|---|---|---|---|
| 开题导师 | `routers/proposals.py` → `proposal_service` → runtime 特判 `_proposal_state`、技能 `proposal-mentor` | Profile + `proposal_stage` 钩子（阶段推进/契约栏更新）；工具集冻结为开题全集 | 开关 `MO_KERNEL_PROPOSAL`；32 个开题单测 + `test_proposals_api` 在新旧两条路径都跑 |
| 学习式对话 | `notebook_guided.py`、`learning_preferences.py`、`notebook_mastery.py`，runtime `_guided_on/_guided_answer_unrecorded`、技能 `guided-tutor` | Profile + `guided_record` 钩子（答题记录、掌握度更新），分级提示作为提示词模板 | `MO_KERNEL_GUIDED` |
| 任务报告 | `report_*`/`report_v3_*` 管线；研究段走 `agent_research_facade.py` + 技能 `task-workflow/literature-scout/report-critic` | 管线不动；facade 改为调用内核 `run_profile()`；研究可用只读子智能体并行 | `MO_KERNEL_REPORT`；`tests/integration/test_report_packet_production_chain.py`、`test_reader_report_failure_replay.py` 回归 |
| 仓库研究 | `notebook_repo.py`、`repo_ingest_*`、`repo_card.py` | 新增 `repo-research` 子智能体 Profile（read/grep/glob + 沙箱只读） | 旧 ingest 管线保留；智能体为增量 |
| PaperQA | `services/papers/`、`notebook_ask_papers.py`、技能 `evidence-qa/notebook-qa` | Profile 化；指标抽取作为子智能体工具 | `MO_KERNEL_QA` |
| 调用路径图 | `notebook_callgraph.py` | 新增 JSONL 回放数据源（运行时路径图层） | 静态图不变 |
| 计划生成 | `workflows/graph.py`（LangGraph） | 不迁移，仅统一审批弹窗组件 | — |
| 对话入口 | `conversation_service.py:486-514` | `build_runtime()` 按开关返回 `KernelTurnAdapter` 或旧 `AgentTurnRuntime`，对外 `run/resume -> TurnOutcome` 不变 | 总开关 `MO_AGENT_KERNEL=off|shadow|on`；`shadow` 模式只在离线回放用，不双调付费模型 |

迁移原则：先"同行为搬家"（新内核 + 钩子复现旧行为，测试全过），再"行为改进"（压缩、子智能体等）。旧 `runtime.py` 在所有开关为 on 且稳定两周后删除。

## 4. 评测方案

### 4.1 题集（固定，入库）
- SWE-bench Lite 抽 20 题（按仓库分层、偏短补丁，记录 instance_id）。
- SUPER（Expert/Masked 子集）抽 20 题。
- 额外 MO 自建 10 题（开题/PaperQA 回放，用于防回归，不与 dsh 比）。
- 题单写入 `evals/kernel/tasks.yaml`，带种子与版本，之后不再改动。

### 4.2 基线与指标
- 基线：dsh 本身（固定版本 commit），同模型（`deepseek-flash`），同温度、同步数上限、同沙箱镜像。
- 指标：成功率（SWE-bench 用官方测试判定；SUPER 用其评测脚本）、平均步数、输入/输出/缓存命中 token、费用（按实际时段价计算）、墙钟、人工介入次数（应为 0）。
- 每题跑 2 次取均值（降低随机性）；报告附置信区间。

### 4.3 低价时段调度（硬性约束）
DeepSeek 官方定价页（https://api-docs.deepseek.com/quick_start/pricing/ ，2026-10-28 查阅）：
- 自 2026-08-16 16:00 UTC 起分峰谷计价（公告 https://api-docs.deepseek.com/news/news260813 ），**低谷价为高峰价的 50%**。
- 高峰：周一至周五 01:00–04:00 与 06:00–10:00 UTC，即**北京时间 09:00–12:00、14:00–18:00**；中国法定节假日全天及周末全天为低谷。
- 当前价（每百万 token，低谷/高峰）：`deepseek-v4-pro` 输入未命中 $0.66/$1.32、命中 $0.022/$0.044、输出 $1.98/$3.96；`deepseek-flash` 输入未命中 $0.15/$0.30、命中 $0.003/$0.006、输出 $0.60/$1.20。
- 注意：经 dsh 等走服务端 Search/Fetch 的调用自 2026-11-01 00:00（北京时间）起按 $0.75/千次计费；评测中关闭服务端搜索工具，保证两边一致且不额外计费。

调度器 `evals/kernel/scheduler.py`：
- `is_offpeak(now_utc)`：按上面规则 + 节假日表（`evals/kernel/cn_holidays_2026.yaml`，手工维护，含调休工作日）。
- 只在低谷窗口启动任务；每个任务启动前预测时长，若会跨入高峰则推迟；高峰来临前 10 分钟停止派发新任务，在跑的任务允许完成（或按配置取消并记录）。
- 价格表放 `evals/kernel/pricing.yaml`，启动时打印预估成本；每次运行写 `evals/kernel/runs/<ts>/summary.json`。
- 用 `routines`/cron 形式在夜间（北京时间 18:00 后或周末）自动触发；预算无上限但每次运行都记录花费。
- 离线 dry-run 模式（mock provider）用于开发调度器，不产生费用。

### 4.4 通过标准
成功率差 ≤ 5pp；步数、费用 ≤ dsh × 1.3；缓存命中率 ≥ 90%。未达标 → 按失败类别（工具误用、上下文丢失、过早结束、沙箱错误）调优后重跑。

## 5. 分阶段计划

标注：**K** = Kansas（主智能体，核心设计/难点）；**G** = Grok Build（边界清楚的小活，锁定文件与验收测试）。
每个任务完成前必须过**回归门**：
- R1：开题 32 个单测（`tests/unit/test_proposal_*.py` 等现有开题单测集）+ `tests/integration/test_proposals_api.py`
- R2：全量快速单测（`pytest -m "not slow"`，以 `tests/slow_tests.txt` 为准）
- R3：报告链路集成测试（`test_report_packet_production_chain.py`、`test_reader_report_failure_replay.py`）
- R4：前端类型检查（`apps/web` 的 tsc）
- 所有测试离线（mock provider），不调用付费 API。

### 阶段 0：脚手架（约 1 天）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 0.1 | K | 建 `kernel/` 包结构、接口草图（Protocol/ABC）、ADR 文档 | `mo_api/kernel/__init__.py`、`docs/adr/kernel.md` | import 通过；R2 |
| 0.2 | G | dsh 模块对照表（只读其源码，写出概念映射，不粘贴代码） | `docs/plans/dsh-mapping.md` | 覆盖 loop/tools/compaction/session/subagent/permission/hooks/profile |
| 0.3 | G | 开关读取 `MO_AGENT_KERNEL` 等 | `mo_api/config.py` | `tests/unit/kernel/test_flags.py` |

### 阶段 1：循环与工具层拆分（约 1 周）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 1.1 | G | 内部消息/事件数据模型 | `kernel/messages.py`、`kernel/hooks.py`（类型） | 序列化往返单测 |
| 1.2 | G | ToolSpec + 冻结 ToolSet（排序、hash） | `kernel/tools/schema.py`、`registry.py` | 同输入 hash 稳定；顺序无关 |
| 1.3 | G | 结果落盘预算 | `kernel/tools/results.py` | 超长→文件+头尾；边界单测 |
| 1.4 | K | Provider 适配网关（流式、usage、取消） | `kernel/provider.py` | mock 流单测 |
| 1.5 | K | `AgentLoop` + CancelToken + 插话 + wait_idle + Limits | `kernel/loop.py`、`control.py`、`limits.py` | 取消中途工具、插话在步边界生效、上限收尾单测 |
| 1.6 | G | domain_tools 包装为 ToolSpec | `kernel/tools/domain.py` | 现有 domain tool 单测在包装后通过 |
| 1.7 | K | `KernelTurnAdapter`（对外 `run/resume -> TurnOutcome`）+ 入口分流 | `kernel/adapter.py`、`services/conversation_service.py` | 开关 off 时行为不变；R1–R3 |

### 阶段 2：基础工具与 Docker 沙箱（约 1 周）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 2.1 | G | read/grep/glob/todo | `kernel/tools/builtin/*.py` | 各自单测（临时目录） |
| 2.2 | G | write/edit（先读后改、唯一匹配） | `builtin/edit.py` | 非唯一匹配报错等单测 |
| 2.3 | K | 沙箱管理器（自动构建镜像、每会话容器、资源限制、降级） | `kernel/sandbox/docker.py`、`infra/sandbox/Dockerfile`、`docker-compose.yml` | 有 Docker 时集成测试（标 slow）；无 Docker 时降级单测 |
| 2.4 | G | bash 工具（经沙箱、超时、后台、输出预算） | `builtin/bash.py` | 用 fake sandbox 单测 |
| 2.5 | G | 网络白名单代理配置 | `infra/sandbox/proxy/*` | 非白名单域被拒的集成测试 |

### 阶段 3：压缩与会话持久化（约 1 周）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 3.1 | G | JSONL store（追加、fsync、读取、损坏行容错） | `kernel/session/store.py` | 单测 |
| 3.2 | K | 恢复：补齐未完成 tool_call、审批 resume 走 JSONL | `kernel/session/replay.py`、`adapter.py` | 杀进程后恢复单测；审批恢复单测 |
| 3.3 | K | 追加式压缩 | `kernel/context/compaction.py`、`budget.py` | 固定头字节一致；压缩后前缀稳定单测 |
| 3.4 | G | 回放导出 → 调用路径运行时图层 | `kernel/session/replay.py`、`services/notebook_callgraph.py` | 用样例 JSONL 生成图的快照测试 |
| 3.5 | G | DB ↔ JSONL 对账脚本 | `scripts/kernel_reconcile.py` | 样例会话一致 |

### 阶段 4：Profile、业务钩子与流程迁移（约 1.5 周）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 4.1 | G | YAML Profile 加载器 + 8 个技能生成 YAML | `kernel/profiles/loader.py`、`profiles/*.yaml` | 与 `catalog.py` 字段等价测试 |
| 4.2 | K | 业务钩子：引用门/证据账本、中文守卫、重复调用守卫 | `kernel/hooks_builtin/*.py` | 复用 policy/guards 现有单测 |
| 4.3 | K | 开题迁移（`proposal_stage` 钩子） | `hooks_builtin/proposal.py`、`proposal_service.py` | R1 在开关 on/off 两条路径都通过 |
| 4.4 | K | 学习式对话迁移 | `hooks_builtin/guided.py`、`notebook_guided.py` | 学习模式相关单测双路径通过 |
| 4.5 | G | 报告研究入口改调内核 | `services/agent_research_facade.py` | R3 双路径通过 |
| 4.6 | G | PaperQA Profile 化 | `profiles/evidence-qa.yaml` 等 | 现有 QA 单测双路径 |

### 阶段 5：子智能体与权限审批 UI（约 1 周）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 5.1 | K | 子智能体（独立上下文/预算、只读、并发上限） | `kernel/subagent.py`、`builtin/task.py` | 子预算耗尽不影响父；只读被强制 |
| 5.2 | K | 权限规则引擎 | `kernel/permissions/tiers.py` | 规则匹配表驱动单测 |
| 5.3 | G | 审批对接现有表与 `agent_approval_details.py` | `kernel/permissions/approvals.py` | 单测 |
| 5.4 | G | 前端审批弹窗（允许一次/本会话/拒绝）、todo 与沙箱状态展示 | `apps/web/...` | R4 + 截图验收 |
| 5.5 | G | SSE 事件映射 + 缓存遥测订阅 | `kernel/hooks_builtin/sse.py`、`telemetry.py` | 事件顺序单测 |

### 阶段 6：评测 harness 与对照调优（约 1–2 周，跨多个低谷窗口）
| # | 负责 | 任务 | 文件 | 验收 |
|---|---|---|---|---|
| 6.1 | G | 低谷判断 + 节假日表 + 价格表 | `evals/kernel/scheduler.py`、`cn_holidays_2026.yaml`、`pricing.yaml` | 时刻边界单测（北京 08:59/09:00/12:00/13:59/18:00、周末、节假日、调休） |
| 6.2 | G | 题集清单与下载/准备脚本 | `evals/kernel/tasks.yaml`、`prepare.py` | dry-run 准备成功 |
| 6.3 | K | MO 内核 runner + dsh runner（固定版本，同沙箱镜像） | `evals/kernel/run_mo.py`、`run_dsh.py` | mock provider dry-run 全流程 |
| 6.4 | G | 判分与汇总报告 | `evals/kernel/score.py`、`report.py` | 用样例结果生成报告 |
| 6.5 | K | 首轮真实评测（仅低谷，先报预估费用）→ 失败分类 → 调优 → 复测 | — | 达到 4.4 通过标准 |

### 阶段 7：切换与清理
- 各开关逐个设为 on，观察两周；旧 `runtime.py` 删除，`catalog.py` 由 YAML 取代。
- 之后在内核上立项"复现陪练"（`general-coder` + `repro-*` Profile）。

## 6. 风险与对策
| 风险 | 对策 |
|---|---|
| runtime.py 隐性行为多（2400 行特判），迁移漏行为 | 先写"行为清单"测试（对现有特判逐条补单测），双路径跑同一套测试 |
| 工具集冻结与技能切换冲突 | 工具全集冻结，可用性靠工具内拒绝 + 提示；单测锁定 toolset_hash |
| 压缩导致丢关键信息/引用编号 | 摘要模板强制保留证据 ID、文件路径；压缩回归用回放会话检验 |
| Docker 在用户机器不可用（Windows/无权限） | 自动检测 + 降级只读模式；文档化；后续可选远程执行端 |
| dsh 为开发预览版，基线版本漂移 | 固定 commit；记录版本；必要时重跑 |
| 评测费用不可控 | 只在低谷跑；每轮先打印预估；记录实际花费；关闭服务端搜索 |
| 节假日/调休判断错误导致高峰调用 | 节假日表人工维护 + 单测；运行时按实际 usage 价格复核 |
| 许可证：不得复制 dsh 代码 | 只看设计；对照文档用自己的话；PR 审查时检查 |
| 前端事件格式变化影响现有页面 | KernelTurnAdapter 保持旧事件形状，新事件只追加 |

## 7. 待确认问题
1–4 已确认（见文首）。
5. 旧路径保留多久后删除（建议全部开关 on 后两周）？
6. 子智能体首批场景确认：仓库研究 + PaperQA 指标抽取。

## 8. 与 dsh 的偏离记录
| 组件 | 偏离 | 原因 |
|---|---|---|
| 子智能体 | 只有进程内 spawn/fork、一次性、深度 1，没有 cold resume、子收件箱或外部后端（见 §9.5） | MO 子任务是一次性的检索和抽取，结果回到父后即结束 |
| 运行时宿主 | 不用 cordis 插件框架，用普通 Python 类 + 钩子总线 | MO 是 FastAPI 单进程，插件热插拔不需要 |
| 业务回合 | 开题/学习/报告/QA 的回合仍由 `AgentTurnRuntime` 的业务逻辑驱动，内核以“基础设施层”接入（冻结工具集、会话 JSONL、钩子事件、追加式压缩、Profile 解析） | runtime 与 DB 状态机深度耦合，一次性改写成纯钩子风险过大；先保证行为等价，阶段 5 后再把特判逐个下沉为钩子 |
| 会话存储 | JSONL 与现有 DB 双写，DB 仍为前端权威 | 现有前端与恢复逻辑依赖 DB |
| Windows 后端 | 仅做受限令牌的尽力而为实现并报告 partial | 开发/CI 均为 Linux，无法实测 |
| Landlock | 只做探测并报告，实际约束由 bwrap 只读绑定完成 | Python 无现成 Landlock 绑定，bwrap 已覆盖文件效果 |
| 网络白名单 | 两层：①命令文本预检（URL/git 远端/scp 主机），非白名单走审批，批准后对该次调用一次性放行；②`kernel/permissions/egress.py` 回环 HTTP/CONNECT 白名单代理，按调用发凭据（`http://<token>@127.0.0.1:port`），拒绝的主机记录后按沙箱拒绝同样的形状请求一次性提权并重试一次。报告为 **partial**：不走代理环境变量的程序（原始 socket）可绕过；完整强制需要只能访问代理的网络命名空间，未做 | dsh 的沙箱词汇只覆盖文件效果（网络不在其范围内）；这是 MO 增加的一层，放在接缝旁边而不是接缝里 |
| bwrap /tmp | workspace-write 下 /tmp 绑定到每会话私有目录（先绑 /tmp 再绑工作区，工作区在 /tmp 下也可写）；read-only 下 /tmp 跟随只读根 | dsh 由各平台 seam 决定临时目录；这里保证写 /tmp 永远不落到宿主 /tmp |
| 压缩度量 | token 估算用字符启发式（CJK 1 字≈1 token，ASCII 4 字≈1 token），不走 tokenizer；headroom 默认 16384（dsh 为 65536，针对 1M 窗口） | 离线、零依赖；MO 主力窗口 128k |
| 压缩作用范围 | 引擎作用于内核 `AgentLoop` 会话；业务回合仍沿用 `history_window_start`（已有特征测试）直到阶段 5 下沉 | 业务历史在 DB 中，由 runtime 拼装，直接替换会改变缓存前缀与现有评测基线 |
| 压缩事务 | `compaction/end` 携带压缩后完整 surface，回放直接取用 | dsh 用 shadowed seq 重建；Python 侧先选更简单、可精确回放的方式 |
| Profile | YAML 由 `scripts/kernel/gen_profiles.py` 从 `build_skill_catalog()` 生成，等价性测试守护；运行时仍用原 catalog，Profile 提供 flow 映射与 session/start 元数据 | 保证开关关闭/开启两条路径的技能定义字节一致 |
| 业务工具审计 | 内核路径下用代理包装业务 registry，只发 tool/before、tool/after 日志事件，不在内核层二次拦截 | 业务审批（high risk 暂停）已在 runtime 内，避免双重审批 |
| R4 基线 | `ProposalPanel.test.tsx` 的 TS2741 在 master 上已存在，gate 只对新增 TS 错误判失败（`scripts/kernel/baseline_tsc.txt`） | 非本分支引入，不在本任务范围内修复 |
| 冻结工具数组 | 与 dsh 一样整段对话只发一份工具数组（所有非强制技能工具的并集，按名排序，`MO_KERNEL_FROZEN_TOOLS`，默认随总开关）；不再发 `agent.switch_skill`，越权调用由 runtime 既有的 TOOL_NOT_ALLOWED→归属技能自动切换处理 | dsh 用拒绝表达不可用；本项目复用已有的自动切换而不是新写拒绝文案 |
| 思考模式粘滞 | 对话里第一次调用决定 thinking/fast，之后沿用（有保存的 reasoning 即 thinking） | DeepSeek 两种模式对历史渲染不同，来回切换会让整段历史变成 miss；dsh 单模型单模式无此问题 |
| 内核运行入口 | 新增 `/kernel/runs`（设置→沙箱→仓库研究），工作区限定在 `MO_KERNEL_WORKSPACE_ROOT` 下，预设 read-only + UI 审批 | 业务 turn 不走内核沙箱/bash，原审批弹窗没有真实来源；这是第一个真实触发点 |
| 审批推送 | `/kernel/approvals/stream` SSE（服务端 0.5 s 比对），前端失败时回退 2 s 轮询 | dsh 是进程内事件；web 需跨进程推送 |
- **分平台沙箱**：dsh 在 Linux 只用 bwrap；本项目增加 Landlock 作为无 bwrap 时的次选（ABI<3 报告 partial）。Landlock 启动器通过 `python -c` + runpy 引导（子进程环境已清洗、无 PYTHONPATH）。Windows 后端为自研受限令牌 + Low IL 实现，按 dsh 的 ACL runner 惯例报告 partial。能力探测端点仅在内核开启时注册。

## 9. 阶段 5 详细设计：子智能体（参照 dsh subagent / fork-in-process，Python 重写）

### 9.1 dsh 的做法（读 `.dsh-ref/docs/subsystems/subagent.md`）
- 统一激活入口 `startActivation`：后端（spawn / fork / 外部执行）声明能力位，管理器先校验请求再准备子会话。
- 子会话有自己的持久 Session、至多一个活动 activation；结果在资源释放后才 settle；`dispose()` 子先于父释放。
- `spawn` 可选独立 preset（不继承父上下文）；`fork` 继承父当前上下文。
- 取消只有一条规范通道：父工具执行的 signal；启动前触发则清理并拒绝，启动后触发则取消子剩余工作。
- 深度限制（maxDepth）、父会话的 subagentCatalog 记录直系子、`subagent/start`、`subagent/end` 事件。
- 父模型只收到结果（delivery=parent），子过程不进父上下文。

### 9.2 MO 的实现（`kernel/subagents/`）
| 组件 | 设计 |
|---|---|
| `SubagentManager(parent, provider, catalog, hooks)` | 每个父会话一个；`asyncio.Semaphore(3)` 限并发；`max_depth=1`（子不能再派生，`agent.task` 不进子工具集） |
| `spawn(SubagentSpec)` | `mode="spawn"`：全新上下文（只有子 system + 任务 prompt）；`mode="fork"`：复制父消息快照（进程内 fork，之后两边独立追加） |
| 预算 | 每个子有独立 `Limits`（默认 12 步 / $0.02），耗尽只让子以 `limit:*` 结束，父继续 |
| 只读 | 默认只允许 `effect=="read"` 的工具；请求写/执行工具时 `writable=True` 才放行，且父工具 `agent.task` 的 effect 随之变为 `write`，走权限门禁审批 |
| 取消 | 子 `TurnControl` 监听父 `CancelToken`；父取消 → 所有子取消 → 子关闭未完成调用；`SubagentHandle.cancel()` 只取消一个子 |
| JSONL 嵌套 | 子事件写子自己的 JSONL（同一 hook bus，按 session_id 分文件），子 `session/start` 头带 `parent_id`/`depth`/`label`；父 JSONL 记录 `subagent/start`、`subagent/end`（child_id、stop、steps、usage、cost）作为目录 |
| UI 事件 | 父会话上发 `subagent/start`、`subagent/progress`（每步）、`subagent/end`；`ui_events()` 转成前端可用的扁平 dict |
| 结果 | `SubagentResult(child_id, text, stop, steps, usage, cost_usd, structured)`；可选 `output_keys` 要求子最后返回 JSON，解析失败 `structured=None` 不抛 |
| 模型工具 | `agent.task(label, prompt, tools?, mode?)` → 父模型拿到 `{child_id, stop, text}`；`parallel_safe`，所以同一批次多个 task 并发（受信号量限制到 3） |

### 9.3 首批使用者（`kernel/subagents/users.py`）
- `repo_research(manager, questions)`：每个问题一个只读子（read/grep/glob），汇总为 `{question: answer}`。
- `extract_paper_metrics(manager, papers, metrics)`：每篇论文一个子，用内存工具 `paper.read` 读该论文文本，要求输出 `{metric: value|null}` JSON；最多 3 篇并发。

### 9.4 测试（离线，ScriptedProvider）
独立上下文、spawn 和 fork 的区别、并发上限 3、预算耗尽不影响父、只读强制（写工具不在子工具集、`writable` 才有）、父取消传播、JSONL 嵌套（子文件头 parent_id，父目录事件）、UI 事件顺序、两个首批使用者。

### 9.5 偏离
- 没有 cold resume 和子收件箱（dsh 的 continuable child）：MO 的子任务都是一次性的，结果回到父后即结束。
- 没有外部后端（ACP 等）：只做进程内 spawn/fork。
- 深度固定为 1：业务上没有多层委派需求，更深的委派会让预算难以预测。

## 10. 子智能体评测依据与结果（2026-10-28，flash 实测）

依据（均已实际打开核对）：
- Anthropic, How we built our multi-agent research system（https://www.anthropic.com/engineering/multi-agent-research-system）：多智能体比单智能体内部评测高 90.2%；token 用量解释 80% 方差；agent≈4× chat token、多智能体≈15×；并行把复杂查询时间缩短最多 90%；适合广度型、可并行任务，编码类可并行度低。
- MAST, Why Do Multi-Agent LLM Systems Fail?（arXiv 2503.13657）：1642 条标注轨迹、14 种失败模式、3 大类，κ=0.88；7 个开源 MAS 失败率 41%–86.7%。
- MultiAgentBench（arXiv 2503.01935）：里程碑 KPI 衡量协作质量。
- Cognition, Don't Build Multi-Agents（https://cognition.ai/blog/dont-build-multi-agents）：共享上下文；子智能体宜只回答界定清楚的问题、只读。

评测脚本 `evals/kernel/subagent_eval.py`：并行加速、token 倍数、对单智能体的质量、MAST 代理指标（FM-1.3 重复调用、FM-1.5 是否靠上限终止、FM-3.3 引用 file:line 真实性）、上下文隔离、取消传播、只读强制、真实论文指标抽取（答案数字须在原文出现）。

