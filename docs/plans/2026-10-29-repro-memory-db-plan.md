# 复现排错 · 长期记忆 · 会话压缩 · 数据库升级：需求与分阶段计划（2026-10-29）

> 基于 `docs/plans/2026-10-29-repro-agent-research.md`（调研）与 `feature/agent-kernel` 代码只读调查（HEAD 5a72616）。
> 外部产品链接为公开文档地址；标"待核实"的数字本轮未逐字核对原文，落地前需复查。

## 0. 需求整理（来自 Moyiyug 的意见）

| # | 需求 | 结论 |
|---|---|---|
| N1 | 新内核默认开启 | R0 完成，保留 `MO_AGENT_KERNEL=0` 回退 |
| N2 | 复现/排错 = 内核**默认通用智能体** + MO 编排工作流 + 专用工具 + SKILL | 不再新造"复现专用 agent loop"；新增 profile `repro-engineer.yaml` + 工具 + skills |
| N3 | 复现必然多轮，需要用户补充信息 | 显式"暂停—提问卡—恢复"循环（§1.2） |
| N4 | 数据库需要升级方案 | §2 |
| N5 | 长期记忆（复现、开题、学习通用） | §3 |
| N6 | 上下文会超长，参考 dsh 压缩 | §4 |

## 1. 复现与排错功能

### 1.1 架构
- **执行者**：内核默认通用智能体（loop + bash/files 工具 + 沙箱 + 审批），profile `repro-engineer`，工具集按会话冻结（`MO_KERNEL_FROZEN_TOOLS`）。
- **MO 负责编排**：一个确定性的状态机（`workflows/repro_flow.py`），只决定"现在处于哪一阶段、该加载哪些 skill、何时必须停下问用户、何时验收"，不替模型做具体判断。
- **阶段**：`intake → plan → probe → setup → smoke → experiment → compare → report`，任一阶段可进入 `needs_user`（等待用户）或 `blocked`。
- **完成判定只认证据**：`run_and_verify` 的退出码 + 产物文件 + 期望模式匹配；模型口头说"成功"不算（对应 PaperBench/SetupBench 的"虚假完成"失败模式）。

### 1.2 多轮"暂停—提问—恢复"循环
1. 智能体调用工具 `ask_user(cards[])` → 内核发 `run.paused` 事件，run 状态 `needs_user`，**沙箱进程不保留**（只保留工作区与 venv）。
2. 前端渲染**结构化问题卡**（Google 风格卡片，一卡一问，可选项 + 自由输入 + "不知道/跳过"）。
3. 用户回答写入 `repro_questions`，并按规则沉淀到记忆（如"我的显卡是 RTX 4060 8GB"→ user 级 profile 记忆）。
4. 恢复：回答作为**追加的 user 消息**进入会话（不改前缀，保缓存），flow 从暂停阶段继续。
5. 超过 N 天未回答 → run 标 `stale`，可一键续跑。

问题卡 schema：
```json
{"id":"q_gpu","kind":"choice|text|path|secret|confirm|scale",
 "topic":"gpu|dataset_path|credential|experiment|scale_down|budget|other",
 "question":"本机是否有 NVIDIA GPU？","why":"README 要求 CUDA 11.8 训练",
 "options":[{"value":"none","label":"没有，用 CPU 缩小规模"},{"value":"have","label":"有"}],
 "default":"none","blocking":true,"remember":"user|project|none"}
```
- `secret` 类（HF token、API key）**不进对话与记忆**：前端直接写入本机凭据存储（Windows 凭据管理器 / Linux keyring 或 `.env.local`），智能体只得到 `credential_ref: "hf_token"`，工具运行时注入环境变量，日志脱敏。
- 预先可问的典型问题：GPU/显存、数据集本地路径或是否允许下载、HF/Kaggle 凭据、复现哪个实验/表格、可接受的缩小规模（epoch/样本/模型尺寸）、磁盘与时间预算。
- 规则：能 `env_probe` 探出来的不问用户；一次最多 3 张卡，合并提问。

### 1.3 新工具（kernel/tools/domain/repro/）

| 工具 | 输入 | 输出 | 审批 |
|---|---|---|---|
| `env_probe` | `{checks?:["os","python","conda","gpu","cuda","disk","compilers","network"]}` | `{os, arch, python:[{path,version}], gpu:[{name,vram_mb,driver,cuda}], disk_free_gb, msvc/gcc, proxy_ok}` | 无（只读） |
| `repo_plan` (readme-to-plan 的工具侧) | `{repo_path, paper_id?}` | `{entrypoints[], deps_files[], python_req, cuda_req, datasets[], weights[], experiments:[{id,cmd,expected_metric}], open_questions[]}` | 无 |
| `dep_resolve` | `{deps_files[], python, platform, cuda?}` | `{strategy:"venv|conda|uv", lock_plan[], conflicts:[{pkg,reason,fix}], wheels_missing[]}`，仅给方案，安装走 bash | 安装命令需审批 |
| `fetch_asset` | `{url|hf_repo, kind:"dataset|weights", dest}` | 先 `{size_bytes, license, sha?}` → 用户确认 → `{path, sha256}` | **必审批**，显示大小；>2GB 二次确认 |
| `classify_error` | `{stderr_tail, cmd, env_snapshot}` | `{category, confidence, evidence_lines[], suggested_fixes:[{action,risk,rollback}], matched_kb_id?}` | 无 |
| `run_and_verify` | `{cmd, cwd, timeout_s, expect:{exit_code?, files?, regex?, metric?}}` | `{exit_code, duration_s, stdout_tail, verified:bool, metric_values{}, log_ref}` | 按沙箱策略 |
| `paper_numbers` (PaperQA) | `{paper_id, experiment_hint}` | `{claims:[{table, metric, value, setting, quote, page}]}` | 无 |
| `compare_results` | `{paper_claims[], run_metrics{}}` | `{rows:[{metric,paper,ours,delta,within_tol}], scale_note}` | 无 |
| `repro_report` | `{run_id}` | Markdown/HTML 报告（环境、步骤、问题与修复、对比、未验证项） | 无 |
| `ask_user` | `{cards[]}` | 暂停；恢复时返回 `{answers{}}` | — |
| `fix_log` | `{change, reason, rollback_cmd}` | 记录到 `repro_steps`，供报告与回滚 | 无 |

错误类别（`classify_error.category`）：`dep_conflict, missing_pkg, cuda_driver_mismatch, oom, missing_data, missing_weights, auth_required, path_encoding, toolchain_missing, readme_outdated, network, permission_denied(sandbox), unknown`。先规则匹配（正则库，零成本），未命中再让模型判断。

### 1.4 新 SKILL（skills/repro/*.md，按阶段由编排器注入，不进系统前缀）
- `readme-to-plan`：读 README/requirements/setup.py/environment.yml/Dockerfile → 复现计划与待问问题。
- `python-ml-setup`：venv/uv/conda 选择、torch 按 CUDA 选 index-url、`pip install` 冲突处理顺序。
- `cuda-troubleshoot`：驱动/运行时/torch 三方版本对照，无 GPU 时 CPU 回退。
- `windows-quirks`：路径长度/反斜杠、GBK、`bitsandbytes`/`triton`/`deepspeed` 无 Windows 轮子、`num_workers` spawn、bash 脚本改 pwsh。
- `scale-down`：缩小 epoch/子集/小模型，并在报告里明示"缩小规模，不可直接对比"。
- `data-and-weights`：HF/Google Drive/Zenodo 下载、校验、镜像（hf-mirror）。
- `diagnose-only`：用户贴报错，不执行，只诊断与给命令。
- `honest-reporting`：未验证即标"未验证"，禁止口头宣布成功。

加载方式：skill 文本作为**追加消息**（工具结果形态）进入会话，系统提示与工具列表保持不变，保证前缀缓存。

## 2. 数据库升级方案

### 2.1 现状（只读调查）
- SQLite（`sqlite:///./runtime/mo.db`），SQLModel，已开 WAL（`storage/db.py::enable_sqlite_wal`）。
- 已有 Alembic（`storage/alembic/versions/0001_baseline, 0002_evidence_ledger, 0003_publication_level`），入口 `python -m mo_api.storage.migrate {upgrade,current,stamp-baseline}`；但 `db.py` 里仍有约 8 个手写 `upgrade_sqlite_*` 补丁（ALTER/重建表）作为旧库适配。
- 大量 JSON 列（`tasks.permissions`, `research_contract`, `reproducibility_reports.report_data` 等）。
- 向量：Chroma（`storage/vector_store.py`，按 task 建 collection），本地/云 embedding。
- 内核会话：JSONL 追加日志（`kernel/session/store.py`，每会话一文件，fsync），不在 DB 中；压缩账本也写 JSONL。
- 记忆：只有 `learning_preferences`（全局 lens 默认值），**没有通用长期记忆**。

### 2.2 升级内容
1. **统一迁移**：所有新表只走 Alembic；把 `upgrade_sqlite_*` 冻结为 `0004_legacy_freeze`（不再新增手写补丁）。
2. **新表（0005_repro）**：
   - `repro_projects(id, notebook_id, repo_url, commit, paper_id, status, platform, created_at, updated_at)`
   - `repro_runs(id, project_id, kernel_session_id, phase, status[running|needs_user|blocked|done|failed|stale], scale_mode, cost_tokens, started_at, ended_at)`
   - `repro_steps(id, run_id, seq, phase, cmd, exit_code, verified, error_category, fix_json, rollback_cmd, log_ref, duration_ms)`
   - `repro_questions(id, run_id, card_json, answer_json, answered_at, remember_scope)`
   - `repro_artifacts(id, run_id, kind[log|metric|report|weights|dataset], path, sha256, size_bytes)`
   - 索引：`(project_id, status)`, `(run_id, seq)`, `(error_category)`。
3. **记忆表（0006_memory）**：
   - `memories(id, scope[user|notebook|project], scope_id, type[profile|fact|episodic|procedural], key, content, source_ref, confidence, pinned, status[active|superseded|deleted], supersedes_id, created_at, last_used_at, use_count, expires_at)`
   - `memory_events(id, memory_id, op[add|update|delete|use], actor[agent|user], diff_json, ts)`（审计/回滚）
   - `memories_fts`：SQLite **FTS5**（trigram tokenizer 兼容中文）做关键词召回；向量继续用 Chroma 单独 collection `memories_v1`。
   - 索引：`(scope, scope_id, status)`, `(type)`。
4. **会话索引表（0007_sessions）**：`kernel_sessions(id, kind, notebook_id, run_id, jsonl_path, last_seq, compaction_count, tokens_in, cache_hit_tokens, updated_at)`——JSONL 仍是真相来源，表只做列举与统计（缓存命中率看板直接用）。
5. **运维**：`PRAGMA busy_timeout=5000`, `synchronous=NORMAL`；每日 `VACUUM INTO runtime/backup/mo-YYYYMMDD.db`（保留 7 份）；迁移前自动备份。
6. **暂不迁 Postgres**：单机学生场景 SQLite 足够；schema 避免 SQLite 专有语法（FTS 表除外，单独封装），保留将来切 Postgres+pgvector 的可能。

### 2.3 迁移与回滚
- 升级：启动时 `migrate upgrade` 前先 `VACUUM INTO` 备份 → `alembic upgrade head` → 冒烟（读写各新表）。
- 回滚：每个 revision 写 `downgrade()`（drop 新表）；新表全部是新增，不改旧表，旧版本代码忽略即可；严重时用备份文件恢复。
- 测试：空库升级、旧库（含 legacy 补丁）adopt+升级、upgrade→downgrade→upgrade 往返，Windows/Linux 各一遍（Windows 注意文件锁：备份前关闭连接池）。

## 3. 长期记忆系统

### 3.1 成熟产品参考

| 产品 | 做法 | 可借鉴点 | 来源 |
|---|---|---|---|
| Claude Code | `CLAUDE.md` 分层（企业/用户/项目/子目录），`#` 快速写入，`/memory` 编辑；`/compact` 手动压缩+自动压缩 | 记忆是**人可读可改的文件**、分作用域 | https://docs.anthropic.com/en/docs/claude-code/memory |
| OpenAI Codex | `AGENTS.md` 分层合并（全局 ~/.codex + 仓库 + 子目录） | 项目级说明随仓库走 | https://github.com/openai/codex , https://agents.md |
| ChatGPT Memory | 显式"已保存记忆"+ 引用聊天历史；用户可查看/删除/关闭 | 可见可删、临时聊天不写记忆 | https://help.openai.com/en/articles/8590148-memory-faq |
| Cursor | Rules（`.cursor/rules`，项目/用户）+ Memories（从对话生成、需用户批准） | **写入需用户确认** | https://docs.cursor.com/context/rules |
| Windsurf | Memories 自动生成 + Rules，按工作区 | 工作区作用域 | https://docs.windsurf.com/windsurf/cascade/memories |
| Letta / MemGPT | core memory（常驻上下文块）+ recall/archival（检索），由 agent 用工具自编辑 | 分层：常驻小块 + 外存检索 | https://arxiv.org/abs/2310.08560 , https://docs.letta.com |
| Mem0 | 抽取→与已有记忆比对→ADD/UPDATE/DELETE/NOOP；图变体 Mem0g | 冲突处理四操作；LOCOMO 上较 OpenAI memory 相对提升约 26%（LLM-judge），p95 延迟降约 91%，token 省约 90%（摘要数字，待核实） | https://arxiv.org/abs/2504.19413 |
| Zep / Graphiti | 时序知识图谱，边带有效期（bi-temporal），旧事实失效而非删除 | **事实有效期**、冲突时标 superseded | https://arxiv.org/abs/2501.13956 , https://github.com/getzep/graphiti |
| LangMem | semantic / episodic / procedural 三类；热路径（对话中）与后台（离线）两种写入 | 分类法 + 后台整理 | https://langchain-ai.github.io/langmem/ |
| A-MEM | Zettelkasten 式笔记，自动链接、演化 | 记忆之间关联 | https://arxiv.org/abs/2502.12110 |
| Manus 博客 | KV 缓存命中率是首要指标；前缀稳定、上下文只追加；用文件系统当外部记忆；用 todo 复述目标；保留错误信息 | **直接决定 MO 注入方式** | https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus |

### 3.2 MO 记忆设计
- **类型**：
  - `profile`（用户画像：硬件、操作系统、专业、偏好语言/详略、导师要求）
  - `fact`（项目事实：某仓库需 CUDA 11.8、数据集在 D:\data\cifar、开题已定方向）
  - `episodic`（经历摘要：某次复现卡在 X，用 Y 修好；某次开题讨论结论）
  - `procedural`（做法/技能：本机装 torch 的正确命令；用户确认有效的修复 → 进修复知识库，必要时升级为 skill）
- **作用域**：`user`（全局）/ `notebook`（笔记本：学习、开题）/ `project`（复现项目）。检索按 project → notebook → user 叠加。
- **写入策略**：
  - 显式：用户说"记住…"、问题卡 `remember` 字段、用户在 UI 里直接加。
  - 自动候选：会话结束/压缩前由后台小模型（DeepSeek flash，非峰值时段批处理）抽取，Mem0 式与现有记忆比对 → ADD/UPDATE/SUPERSEDE/NOOP。
  - `profile` 与跨作用域写入**需用户确认**（Cursor 式"建议记忆"气泡）；project 内 fact/episodic 可自动写，但可见可撤销。
  - 禁止写入：密钥、token、个人敏感信息（正则过滤 + 模型判断）。
- **检索**：FTS5 关键词 + Chroma 向量混合，按 scope 权重、`pinned`、`last_used_at` 排序；每次最多注入约 1.5k token。
- **衰减与冲突**：Zep 式不删除，旧事实标 `superseded`；`episodic` 90 天未使用降权；冲突时优先用户确认过的、较新的；无法判定时生成问题卡问用户。
- **UI（Google 风格）**：设置 → "记忆"页，按作用域分 Tab，卡片列表（内容、来源链接、时间），可编辑/置顶/删除/关闭自动记忆；对话中出现"已记住 · 撤销"的小 chip。
- **缓存友好注入（保持 >95% 命中）**：
  1. 系统提示、工具列表、笔记本来源**不含记忆**，字节不变。
  2. 会话开始时把检索到的记忆作为**第一条追加消息**（`[长期记忆快照]`）放在固定前缀之后，本会话内冻结；会话中新增的记忆只以追加形式出现，不回改快照。
  3. 跨会话快照变化只影响该消息之后的部分；快照按 id 排序、格式确定，保证相同记忆集生成相同字节。
  4. 复现项目额外用**文件系统当记忆**（Manus）：工作区 `.mo/REPRO.md`（计划、已知问题、进度 todo），智能体自己读写，不占前缀。

## 4. 会话压缩

### 4.1 现状
- 已实现 dsh compaction-basic 的复刻（`kernel/context/compaction.py`、`kernel/context/history.py`）：阈值 0.8×窗口，保留尾部 16%，先确定性裁剪工具输出（>8KB 头尾保留）再摘要；摘要作为一条 user 消息替换区间；系统前缀字节不变；start/summary/end 事务写 JSONL；滚动摘要；失败回退旧窗口。
- 开关 `MO_KERNEL_COMPACTION`，测试 `test_compaction.py`、`test_history_compaction.py`。
- 本机未找到 dsh 源码，对照基于此前移植时的记录；落地前建议再对照 dsh 仓库最新版本。

### 4.2 改进
1. **结构化摘要 schema**（替换自由文本指令）：
   `{goal, constraints[], decisions[], done_steps[], pending_steps[], key_facts:[{k,v,ref}], files_touched[], errors_seen:[{category,fix,status}], open_questions[], user_answers{}}` → 渲染成固定顺序 Markdown。复现场景特别保留 `errors_seen` 与 `user_answers`，避免压缩后重复问用户、重复踩坑。
2. **压缩前先刷记忆（memory flush）**：进入压缩前先跑一次记忆抽取，把将被压掉的事实写入 `memories`/`.mo/REPRO.md`，再压缩（Claude Code 自动压缩前提示保存、Letta 的做法）。
3. **阈值分级**：0.6 只裁剪工具输出（零模型成本）；0.8 摘要；0.92 强制摘要并只保留最近 N=6 轮。复现会话日志多，`run_and_verify` 结果默认只回 stdout 尾部 + `log_ref`，完整日志落盘（结果外溢，已有 spill 机制）。
4. **保留规则**：最近 N 轮 user/assistant 原文；未回答的问题卡、最近一次失败的完整错误、当前 todo 永不压。
5. **缓存位置**：压缩点只能落在 user 消息边界；摘要放在固定前缀 + 记忆快照之后；压缩频率限制（同一会话两次压缩间至少增长 20% 窗口），避免频繁移动切点破坏缓存。
6. **可观测**：`kernel_sessions` 记录压缩次数、压缩前后 token、之后 5 轮命中率；前端在对话中显示"已压缩较早内容 · 查看摘要"。
7. 手动 `/compact` 入口（输入框菜单）。

## 5. 分阶段计划

| 阶段 | 内容 | 验收 | 评测 | 估时 |
|---|---|---|---|---|
| **R0 内核默认开启** | `MO_AGENT_KERNEL` 默认 1；审批扩到所有写文件/跑命令入口；旧路径保留回退 | 全量 e2e on 15/15；缓存命中（不含报告）≥95%；Windows 单测 0 失败 | 新旧内核回归对照（低价时段） | 2 天 |
| **D1 数据库基础** | Alembic 冻结旧补丁；0005 repro、0006 memory(+FTS5)、0007 sessions；备份/WAL/busy_timeout | 空库/旧库升级与往返降级通过（Win+Linux） | 单测 | 2 天 |
| **R1 复现最小闭环** | `repro-engineer` profile、编排状态机、`env_probe`/`repo_plan`/`run_and_verify`/`ask_user`/`fetch_asset`；skills: readme-to-plan, python-ml-setup, windows-quirks；问题卡 UI | 10 个简单 Python 仓库中 ≥6 个跑通 smoke（退出码验证），虚假完成率 0 | MO-Repro-CN 子集 | 6 天 |
| **M1 记忆 v1** | memories 读写工具、显式记忆、问题卡 remember、快照注入、记忆设置页 | 同一用户第二次复现不再问 GPU/数据路径；注入后命中率仍 ≥95% | 记忆召回小集（30 问） | 4 天 |
| **C1 压缩改进** | 结构化摘要、memory flush、分级阈值、保留规则、`/compact` | 200 轮长会话不超窗；压缩后关键事实召回 ≥90%；命中率下降 ≤3 个点 | 长会话回放（低价时段） | 3 天 |
| **R2 排错引擎** | `classify_error` 规则库+模型、`dep_resolve`、`fix_log` 回滚、cuda-troubleshoot、diagnose-only 模式 | 错误分类准确率 ≥80%（100 条真实报错标注集） | 分类集 + 仓库重跑 | 6 天 |
| **M2 记忆 v2** | 后台自动抽取、Mem0 式 ADD/UPDATE/SUPERSEDE、衰减、冲突问题卡；开题与导学接入 | 错误记忆率 ≤5%（人工抽检）；用户可撤销 | 抽检 | 4 天 |
| **R3 论文对照与报告** | `paper_numbers`(PaperQA)、`compare_results`、scale-down skill、`repro_report` 导出 | 5 篇论文抽数正确率 ≥85%；报告含"未验证项" | — | 5 天 |
| **R4 前端工作台** | 左步骤时间线（H3 风格）/中终端日志/右诊断卡与审批；与 R1–R3 穿插 | 截图验收 | — | 穿插 5 天 |
| **R5 评测** | SUPER Expert、CORE-Bench Hard、EnvBench Python 抽样 + MO-Repro-CN 30 仓库；Win/Linux；对照：纯 DeepSeek、dsh、MO 内核裸跑、完整 MO | 报告成功率、landmark 进度、耗时/费用、虚假完成率、数值偏差 | 全部低价时段（避开工作日 9–12、14–18） | 5 天+ |

**依赖**：R0 → 全部；D1 → R1(落库)/M1/C1；M1 → C1(flush) → M2；R1 → R2 → R3；R4 跟随 R1；R5 最后。合计约 6–7 周。

**Windows / Linux 差异要点**：
- Windows 沙箱是部分隔离（只限写），复现时读用户其他目录不会被拦，需在 UI 提示；Linux bwrap/landlock 完整隔离。
- 无 Docker 默认：venv/uv 为主，conda 可选；Windows 下 shell 用 pwsh，README 里的 `.sh` 需转写（windows-quirks skill）。
- GPU：Windows 多为消费级卡 + 驱动 CUDA 版本，`nvidia-smi` 输出解析两平台一致但路径不同；部分库无 Windows 轮子，需主动建议 WSL 或缩小规模。
- 路径：中文/空格/长路径（>260）与 GBK 输出，`env_probe` 要检测 LongPathsEnabled。
- 凭据存储：Windows 凭据管理器 vs Linux keyring/文件。
- SQLite 备份在 Windows 有文件锁，需先关连接。

## 6. 待 Moyiyug 决定
1. 第一版是否只做 Python/ML 仓库？（建议是）
2. 需要 GPU 的仓库先只支持缩小规模验证，可以吗？
3. 自动记忆：project 内自动写、profile 需确认——这个尺度是否合适？是否要一个"完全关闭自动记忆"的总开关？
4. 凭据（HF token 等）存本机凭据管理器，不进数据库，是否接受？
5. 暂不迁 Postgres，保持 SQLite + FTS5 + Chroma，是否同意？
6. 导师那边是否需要先出一页回答三个问题的材料？
7. MO-Repro-CN 30 个仓库是否由你/同学提供候选清单？
