# 架构重构任务拆分：索引、顺序与依赖

> **2026-10-22 关注视角任务包已在本地分支 `codex/notebook-focus-lens` 实施（未推送、未合并 master）**：[LENS-INDEX](LENS-INDEX.md) → LENS-01～09；[设计契约](../2026-10-21-notebook-lens-design.md)；[Grok Build Goal 指令](LENS-MASTER-PROMPT.md)。本轮只实施关注视角。最新 AGENTS 与 LENS 测试/权限/视觉规则优先于下文历史 P0～P6 的 CI、视觉和停止点约定。

> 日期：2026-10-09。性质：实施任务拆分，**全部尚未实施**；不构成真实付费调用、清理 runtime 或改写 git 历史的授权。
> 来源：[架构设计问题与重构设计](../2026-10-09-architecture-design-review-and-refactor-plan.md)（下称“主文档”）§4、§6、§7。
> 基线：最初为分支 `fix/basic-bugs-and-arch-review`（提交 `607eb98`）。**2026-10-10 已对 `master` `0d74c8c`（P0 全部合入 + PR #5 分层测试/CI）复核全部 P1 任务**：P0 改动过的文件中的行号已逐条映射更新（脚本按两版差异对齐，删除/改写的行人工复核）；P1-08～P1-20 以 `0d74c8c` 为准。动手前仍先用 `rg` 重新定位，行号漂移时以函数名为准。
> 证据账本：2026-10-10 负责人决定采纳“论断—证据—立场”证据账本，见 [调研与决定清单](../2026-10-10-evidence-ledger-research-and-decisions.md)；P1-08～P1-11 已修订，新增 P1-16～P1-20。**D9 已确认（不设影子期）：P1-19 合入即默认 `enforce`；P1-08 取消，P1-20 降为可选延后。**
> 读者：在本地用 Grok Build 等编码模型逐个实施的开发者。每个任务文件末尾都有可直接粘贴的提示词。
> **P1 总目标提示词**：[P1-MASTER-PROMPT.md](P1-MASTER-PROMPT.md)（分支 `refactor/p1`、顺序、每任务循环、红线、停止点）。粒度与停止点总览见 §8。

## 1. 使用方法（给弱模型与操作者）

0. 每个任务文件结构相同：1 目标、2 背景（带行号）、3 要改的文件、4 逐步修改（含可照抄的代码）、5 不要改动、6 测试、7 验收清单、8 回滚、9 Grok Build 提示词。L/M 任务的提示词按“第 N 步”拆开，**一次只粘贴一步**，该步测试全绿并提交后再给下一步。

1. **严格按顺序**做，一次只做一个任务；前置任务未合并不要开始后续任务。
2. P0 时每个任务一个提交；**P1 起按任务文件 §4 的“提交划分”逐个提交**（1a/1b/2a… 各算一个），全部在 `refactor/p1` 分支上，提交信息 `P1-xx (1a): ...`，见 [P1 总目标提示词](P1-MASTER-PROMPT.md)。
3. 把任务文件里“Grok Build 提示词”整段粘贴给模型；如模型改了“不要改动”清单里的文件，直接丢弃本次修改重来。
4. 每个任务完成后跑该任务列出的测试，再跑一次全量离线回归（见 §3），全部通过才算完成。
5. 完成后在 `docs/context/MO_Process.md` 追加一条带日期的记录（做了什么、跑了什么命令、结果），遵守 `docs/README.md` 的同步规则。

## 1.1 P1 进度（2026-10-11）

| 状态 | 任务 |
|---|---|
| 已完成（`refactor/p1`，草稿 PR #6，CI 绿） | P1-01、P1-02、P1-03、P1-04、P1-05、P1-09、P1-10 提交 1、P1-12、P1-13、P1-14、P1-15、P1-21、P1-06 + `P1-06-fix` |
| 停止点 S1 | 已通过（负责人 2026-10-11 记录“P1-06 已评审通过”） |
| 下一个 | P1-07 |
| 之后（第三段） | P1-16 → P1-17 → P1-11 → P1-18（提交 4 为付费停止点 S2） → P1-22（提交 4 为付费停止点 S3） → P1-24 → P1-23 → P1-19 |
| 不做 | P1-08（已取消）、P1-20（可选延后）、P1-10 提交 2/3（可选）、P1-25（提议未排期） |

## 2. 任务总表

| 编号 | 任务 | 对应主文档 | 规模 | 前置 |
|---|---|---|---|---|
| [P0-01](P0-01-frontend-charge-ack.md) | 前端不再自动确认“可能重复扣费” | ARCH-003 | S | — |
| [P0-02](P0-02-declare-error-responses.md) | 报告/恢复路由声明非 2xx 响应 | ARCH-003 | S | — |
| [P0-03](P0-03-paperqa-explicit-failure.md) | PaperQA 全部失败时抛错、默认关闭元数据查询 | ARCH-009 | S | — |
| [P0-04](P0-04-embedding-alias-and-endpoint.md) | embedding 默认改用免费额度内的 `tongyi-embedding-vision-flash`，端点读 `QWEN_BASE_URL` | ARCH-010 | S | — |
| [P0-05](P0-05-task-blocking-projection.md) | 任务资源返回阻塞/失败原因 `blocking` | ARCH-005 | M | — |
| [P0-06](P0-06-repo-not-found-recheck.md) | “仓库不存在”先用 `git ls-remote` 复核 | ARCH-007 | S | — |
| [P0-07](P0-07-demo-status-consistency.md) | Demo 走通“阅读版报告 → 确认 → DONE”（轻量方案 A） | ARCH-006 | S | — |
| [P0-08](P0-08-untrack-runtime-files.md) | 运行时文件出库、收紧 `.gitignore` | ARCH-008 | S | —（所有者已确认） |
| [P0-09](P0-09-linux-ci.md) | Linux CI（后端离线 + 前端） | ARCH-012 | S | P0-08 |
| [P0-10](P0-10-research-network-preflight.md) | 研究网络预检与 `ALLOW_PRIVATE_URLS` 文档 | ARCH-014 | S | — |
| [P1-01](P1-01-settings-consumption-test.md) | 配置“声明即消费”检查测试 | ARCH-011 | S | — |
| [P1-02](P1-02-wire-web-search-retriever.md) | 接线 `WEB_SEARCH_RETRIEVER` | ARCH-011 | S | P1-01 |
| [P1-03](P1-03-wire-default-permissions.md) | 接线 `DEFAULT_ALLOW_*` 与 `GET /api/meta/defaults` | ARCH-011 | M | P1-01 |
| [P1-04](P1-04-graph-resume-contract-tests.md) | 执行图恢复契约测试 | ARCH-013 | M | — |
| [P1-05](P1-05-graph-controller-facade.md) | `GraphController` 门面收敛 `update_state` | ARCH-013 | M | P1-04 |
| [P1-06](P1-06-alembic-baseline.md) | Alembic 基线与版本检查 | ARCH-015 | L | P0-09 |
| [P1-07](P1-07-utc-datetime-normalization.md) | 时间字段统一为带时区 UTC，解除 sqlmodel 锁 | ARCH-015 | L | P1-06 |
| [P1-08](P1-08-report-shadow-grading.md) | ❌ **已取消**（D9：不设影子期，观测数据不再需要；放行码集合只在 P1-19 定义） | ARCH-001 | — | — |
| [P1-09](P1-09-lenient-binding-parse.md) | `sentence_bindings` 逐条容错解析（保留：避免坏坐标导致整章付费重写，账本无法裁决解析失败） | ARCH-001 | S | — |
| [P1-10](P1-10-server-sentence-ids.md) | 服务器生成 `sentence_id`（提交 1 是账本论断键，尽早合入；锚点修复变体默认关闭） | ARCH-001 | M | 提交 1：—；提交 2/3：P1-09 |
| [P1-11](P1-11-publication-level.md) | 快照 `publication_level` 与 `gap_summary`（来自账本；P1-19 后即实际发布档位） | ARCH-001 | M | P1-06、P1-16、P1-17 |
| [P1-12](P1-12-action-descriptors.md) | 动作描述符与 `decision_token` | ARCH-003 | M | P0-01、P0-05 |
| [P1-13](P1-13-decisions-endpoint-problem-json.md) | `POST /decisions` 与 problem+json 错误 | ARCH-003 | L | P1-12 |
| [P1-14](P1-14-smoke-authorization-cli.md) | 烟测授权文件与可执行 CLI | ARCH-004 | M | P1-12 |
| [P1-15](P1-15-research-worker-subprocess.md) | 网页研究子进程化（父进程不改 `os.environ`，默认关闭） | ARCH-014 | M | P0-10、P1-02 |
| [P1-16](P1-16-evidence-ledger-tables.md) | 证据账本表 `report_ledger_claims`/`report_ledger_links`（迁移 `0002`） | ARCH-001 | M | P1-06 |
| [P1-17](P1-17-claim-extraction-shadow-ledger.md) | 论断抽取与证据账本落库（grounding 立场作基线，不调用模型；P1-19 前只记录） | ARCH-001 | M | P1-10 提交 1、P1-16 |
| [P1-18](P1-18-claim-stance-check.md) | DeepSeek 立场判官 SUPPORTS/REFUTES/NEUTRAL（D1 已确认为主路径；grounding 复用为回退；提交 4 授权真实验证后切默认 `llm`） | ARCH-001 | M | P1-17 |
| [P1-19](P1-19-ledger-publish-gate.md) | 以账本裁决发布 `enforce`（D6 已确认：非关键缺口可带标注发布，缺口上限按报告类型配置、数值已确认；D9 已确认：提交 4 默认 `enforce`，`shadow`/`legacy` 仅作回滚调试；真实性阻断不变） | ARCH-001 | M | P1-11、P1-17、P1-18 |
| [P1-20](P1-20-retire-sentence-bindings.md) | ⏸ **可选、延后**：退役坐标契约，章节写作 v3（坐标问题已不阻断，收益只剩省修复费用；需真实 A/B，D7） | ARCH-001 | L | P1-09、P1-10、P1-17 |
| [P1-21](P1-21-method-comparison-table-model.md) | 方法比较表：数据模型、服务器预填（开源代码/维护活跃度/复现难度）、可比性规则（纯代码，无行为变化） | ARCH-001 | S | — |
| [P1-22](P1-22-method-comparison-table-fill.md) | 方法比较表：模型填表阶段 + 服务器逐格校验 + 注入方法比较/决策路径写作包（默认 off，授权真实验证后 on） | ARCH-001 | M | P1-21（建议 P1-18 后） |
| [P1-23](P1-23-method-comparison-ledger.md) | 方法比较表进证据账本（逐格论断；指标格与场景建议为关键，D3） | ARCH-001 | S–M | P1-17、P1-22 |
| [P1-24](P1-24-method-comparison-render-export.md) | 方法比较表渲染（章首 GFM 表、可比性说明、分歧、场景建议）、前端、导出 | ARCH-001 | M | P1-21、P1-22 |
| [P1-25](P1-25-test-db-template-proposal.md) | **提议，未排期**：测试库模板化（会话级建一次表，每用例复制文件），降低本地磁盘与耗时 | 测试基础设施 | S | 无；需负责人决定是否排期，不在 P1 总提示词顺序内 |
| [P1-26](P1-26-write-first-citation.md) | **已实施（2026-10-12）**：报告改为“先写后引”（write_first），取代 P1-19/P1-20 的写时绑定与整节重写循环；旧流程以 `REPORT_FLOW=legacy` 保留 | 报告生成 | L | P1-16～P1-24 |
| [P1-27](P1-27-hybrid-slot-report.md) | **P0–P3 已实施（2026-10-12），P4 付费验证待批准**：混合“槽位”报告（服务器定内容、模型只措辞），`REPORT_FLOW=slot` 开启，默认仍为 write_first | 报告生成 | L | P1-26 |
| [P2-01](P2-01-execution-policy-table.md) | 抽取执行策略表（1508 组合等价） | ARCH-002 | S | P1-12 |
| [P2-02](P2-02-invariant-tests.md) | 不变量组合测试 + 旧接口拒绝未提供的动作 | ARCH-002 | M | P2-01；第 4 步需负责人确认 |
| [P2-03](P2-03-run-aggregates-shadow-projection.md) | 7 张聚合表与影子投影（“双写”） | ARCH-002 | L | P1-06、P1-07、P2-02 |
| [P2-04](P2-04-reconcile-read-switch-retire.md) | 对账、读切换（旧表下线只写草案） | ARCH-002 | L | P2-03；C 阶段需负责人批准 |
| [P2-05](P2-05-split-modules-and-generated-docs.md) | 生成式规范文档、模块大小棘轮、逐个拆分超大模块 | ARCH-016 | M+ | P0-09、P2-01（拆分报告模块宜在 P2-04 后） |
| [P3-01](P3-01-worker-process-separation.md) | 执行器进程与 API 分离（SSE 持久化轮询可提前做） | ARCH-017 | L | P1-07、P2-04 |
| [P3-02](P3-02-auth-and-ownership.md) | 认证、`owner_id` 与按用户费用 | ARCH-018 | L | P1-06、P1-13；第 4 步需 P2-04 |
| [P3-03](P3-03-containers-and-windows-ci.md) | 容器镜像与 Windows CI 矩阵 | ARCH-012 | M | P0-08、P0-09 |

规模：S ≈ 半天到 1 天，M ≈ 1–3 天，L ≈ 3 天以上（L 类任务内部已拆成多个可单独提交的小步）。

## 3. 通用命令

后端测试（仓库根目录执行；Windows 把 `bin/python` 换成 `Scripts/python.exe`）。**本地尽量少跑**（2026-10-10 负责人决定），按需逐级扩大，快速层与全量交给 CI：

```bash
# 第 0 级（每一步）：只跑任务 §6 点名的测试文件/用例；少于约 50 个用例时串行（不加 -n）
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_xxx.py
# 第 1 级（每次提交前）：testmon 选受影响用例；仓库根、不带路径；最多 -n 2（首次会全量建库 .testmondata）
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
# 第 2 级（仅触发时，每个任务最多一次）：快速层，-n 2..4
apps/api/.venv/bin/python -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 2
# 全量（含 slow）：本地不跑，除非负责人明确要求；由 CI backend-full 负责
```

第 2 级触发条件（任一）：改了共享基础设施——`tests/conftest.py`、`pytest.ini`、持久化模型或 `storage/tables.py`、数据库/迁移、`adapters/model_gateway/`、`services/execution_service.py`、`services/state_machine.py`、`config.py` 设置；第 1 级 testmon 选中超过 300 例；任务验收清单明确要求。任务文件里旧写法“全量离线回归”一律按本节理解：本地最多第 2 级，全量看 CI。

CI 是关卡：每个任务完成即推送 `refactor/p1`；`ci.yml` 只对 push master 与 pull_request 运行，所以功能分支要有一个指向 master 的草稿 PR。CI（`backend-fast`、`backend-full`、`frontend`）失败就在同一分支追加修复提交，不改历史。

本地慢、写盘多的原因：`apps/api/mo_api/tests/conftest.py:46-56` 的函数级 `engine` fixture 每个用例都新建 SQLite 文件并 `create_all` 全部表，xdist 每个 worker 再重复。优化提议见 [P1-25](P1-25-test-db-template-proposal.md)（提议，未排期）。

前端（在 `apps/web` 执行；Windows 用 `npm.cmd`）只跑与改动相关的那一个脚本，四项全跑交给 CI `frontend`：

| 改动 | 本地只跑 |
|---|---|
| `src/types/`、API 客户端/契约 | `npm run test:contracts` |
| 组件、hooks、页面逻辑 | `npm run test:unit -- <相关测试文件>` |
| 仅样式/文案 | `npm run lint` |
| 路由、构建配置、类型导出 | `npm run build` |

依赖安装必须带锁：

```bash
uv pip install --python apps/api/.venv/bin/python -r apps/api/requirements.txt -c apps/api/constraints.txt
```

新增依赖时，同时更新 `apps/api/requirements.txt`（`==` 精确版本）与 `apps/api/constraints.txt`（`uv pip freeze` 结果），并在提交信息里说明原因。

## 4. 依赖关系

```mermaid
flowchart TD
  subgraph P0[P0 止损与诊断]
    P001[P0-01 扣费确认]
    P002[P0-02 错误响应声明]
    P003[P0-03 PaperQA 显式失败]
    P004[P0-04 embedding flash]
    P005[P0-05 阻塞原因]
    P006[P0-06 not found 复核]
    P007[P0-07 Demo 一致]
    P008[P0-08 runtime 出库]
    P009[P0-09 Linux CI]
    P010[P0-10 研究网络预检]
  end
  subgraph P1[P1 解阻与契约]
    P101[P1-01 配置消费检查]
    P102[P1-02 检索器接线]
    P103[P1-03 默认权限接线]
    P104[P1-04 恢复契约测试]
    P105[P1-05 GraphController]
    P106[P1-06 Alembic]
    P107[P1-07 UTC 时间]
    P108[P1-08 已取消]:::dropped
    P109[P1-09 容错解析]
    P110[P1-10 sentence_id]
    P111[P1-11 发布分级]
    P112[P1-12 动作描述符]
    P113[P1-13 decisions API]
    P114[P1-14 烟测 CLI]
    P115[P1-15 研究子进程]
    P116[P1-16 账本表]
    P117[P1-17 账本落库]
    P118[P1-18 立场判官]
    P119[P1-19 账本裁决]
    P120[P1-20 写作 v3 可选延后]:::optional
    P121[P1-21 比较表模型]
    P122[P1-22 比较表填写]
    P123[P1-23 比较表入账本]
    P124[P1-24 比较表渲染]
  end
  subgraph P2[P2 复杂度收敛]
    P201[P2-01 策略表]
    P202[P2-02 不变量测试]
    P203[P2-03 聚合影子投影]
    P204[P2-04 读切换]
    P205[P2-05 拆模块]
  end
  subgraph P3[P3 商用基础设施]
    P301[P3-01 worker 分离]
    P302[P3-02 认证]
    P303[P3-03 容器与 Windows CI]
  end
  P008 --> P009
  P009 --> P106 --> P107
  P101 --> P102
  P101 --> P103
  P104 --> P105
  P109 --> P110
  P106 --> P116
  P110 -.提交1.-> P117
  P116 --> P117 --> P118
  P106 --> P111
  P116 --> P111
  P117 --> P111
  P111 --> P119
  P118 --> P119
  P109 -.-> P120
  P110 -.-> P120
  P119 -.上线后视修复费用再定.-> P120
  P121 --> P122 --> P124
  P122 --> P123
  P117 --> P123
  P123 -.建议在默认 enforce 前.-> P119
  classDef dropped fill:#eee,stroke:#999,color:#999,stroke-dasharray:4
  classDef optional stroke-dasharray:4
  P001 --> P112
  P005 --> P112
  P112 --> P113
  P112 --> P114
  P010 --> P115
  P102 --> P115
  P112 --> P201 --> P202 --> P203 --> P204
  P106 --> P203
  P107 --> P203
  P201 --> P205
  P009 --> P205
  P204 --> P301
  P107 --> P301
  P106 --> P302
  P113 --> P302
  P204 -.第4步.-> P302
  P116 -.迁移 0002.-> P203
  P111 -.迁移 0003.-> P203
  P203 -.迁移 0004.-> P302
  P119 --> P205
  P124 --> P205
  P106 --> P303
  P008 --> P303
  P009 --> P303
```

P0 内部除 P0-08 → P0-09 外互不依赖，可以任意顺序；推荐先做 P0-01、P0-03、P0-05。

## 5. 推荐执行顺序

1. **P0**（可并行，约 1–2 周）：P0-01 → P0-03 → P0-05 → 其余；P0-08（所有者已确认）之后做 P0-09。
2. **P1 第一批（不依赖迁移）**：P1-01 → P1-02/P1-03；P1-04 → P1-05；P1-09（P1-08 已取消）；P1-12 → P1-13 → P1-14；P0-10 + P1-02 → P1-15。
3. **P1 第二批（数据模型）**：P1-06 → P1-07；P1-10 提交 1 可提前单独合入。
4. **P1 第三批（证据账本，ARCH-001）**：P1-10 提交 1 → P1-16 → P1-17 → P1-11 → P1-18 提交 1–3 → 授权真实验证后 P1-18 提交 4（默认切 `llm`）→ P1-19 提交 1–4（提交 4 默认 `enforce`，无影子期；建议在 P1-18 提交 4 之后，使判官主路径与裁决同时生效）。P1-10 提交 2/3 可选（锚点修复变体）；P1-20 可选延后。方法比较表（[设计](../2026-10-10-method-comparison-design.md)）：P1-21 随时可做 → P1-22 提交 1–3 → P1-24 → P1-23，建议都在 P1-19 提交 4 之前；P1-22 提交 4（默认 on）需授权真实验证。
5. **P2**（P1 全部合入后）：P2-01 → P2-02 → P2-03（迁移 `0004_run_aggregates`，要求 P1-16 `0002`、P1-11 `0003` 已在链上）→ P2-04；P2-05 的工具部分（生成文档、棘轮）可在 P2-01 后即做，棘轮基线执行时现场生成；报告模块拆分放到 P2-04 后且 P1-17～P1-19、P1-22、P1-24 已合入。
6. **P3**（按需）：P3-03 在 P0-09、P1-06 后（容器启动先 `migrate upgrade`）；P3-01、P3-02 在 P2-04 之后（P3-02 迁移 `0005_owner_id`；账本表经 `task_id` 继承归属，不加列）。

## 6. 调研中已离线验证的代码与需要人工确认的事项

已用当前代码离线验证（任务文件中的代码可直接照抄）：

| 任务 | 验证内容 |
|---|---|
| P1-01 | 配置消费测试，2 passed |
| P1-04 | 执行图恢复契约测试，10 passed |
| P1-08（已取消） | 影子判定函数；注意测试固件句子类型全是 `not_required`，测试需改为 CLAIM |
| P1-09 | 宽松解析：首版原型丢弃绑定导致 `NARRATIVE_ANNOTATION_MISMATCH` 与整节重写，最终方案在物化阶段补齐缺失标注；“全部无效”时原样交还校验，否则会破坏 `test_section_writer_retries_empty_compact_claim_ids` |
| P1-10 | `sentence_units` 与 id→位置换算，4 个测试通过，能经由现有 `_apply_anchor_repair` |
| P1-21～P1-24 | 2026-10-10 在 `0d74c8c` 临时工作树实测：`models/method_comparison.py`、`method_comparison_prefill.py`、`method_comparison_fill.py`、`method_comparison_render.py` 的 11 个纯函数用例通过；P1-22 提交 2/3、P1-23、P1-24 提交 2/3 为草图 |
| P1-16～P1-20 | 2026-10-10 在 `0d74c8c` 的临时工作树中叠加 P1-10 提交 1 + P1-16 + P1-17 + P1-18 实测：账本表建表/读写、`evidence_ledger` 7 例、流水线挂钩 3 例、`claim_stance` 4 例、判官阶段 2 例通过；后端快速层 2044 passed、2 skipped。P1-19 `decide_publication` 5 例、P1-20 `materialize_v3` 2 例（可无损还原 v2 草稿）通过。P1-19 提交 2、P1-20 提交 2/3 的接线只是草图，未跑通 |
| P1-12 | `decision_token` 签发/校验 |
| P1-15 | 子进程客户端：并发两次父进程环境不变、错误、非 JSON、超时 |
| P2-01 | 策略表与旧 if 链 1508 个组合完全等价 |
| P2-02 | 策略自洽 3216 例；修复额度 11 例；“提供的动作都可执行”32 例中 23 个提供动作全部可执行，**发现旧 `/report/recovery` 接受 9 个未提供的动作** |
| P2-03 | ORM `after_flush` + `after_flush_postexec` 同事务投影原型（提交生效、回滚一起回滚） |
| P2-05 | 生成文档脚本输出、模块大小棘轮（当前 18 个文件超过 800 行） |

已确认的决定（2026-10-09，项目负责人）：

| 任务 | 决定 |
|---|---|
| P0-07 | 采用**轻量方案 A**：Demo 用固定文本生成 reader_ready 快照，通过确定性质量门，走 `confirm_report`，最终 `DONE` + confirmed 快照；不追求文字质量。已离线验证可行 |
| P0-08 | 同意停止跟踪运行时文件。从 git 历史中清除（`git filter-repo` + 强制推送）**仍需另行明确批准**，见 P0-08 §10，本任务不做 |
| P0-04 | 不用带日期的付费快照，默认改为 `tongyi-embedding-vision-flash`（768 维）。2026-10-09 实测：flash 返回 200，带日期快照返回 403 `AllocationQuota.FreeTierOnly`。“免费”指免费额度内（每模型 100 万 token、90 天）且开启了仅免费额度保护，不是永久免费 |

仍需人工决定后才能做的：（方法比较表 M1–M9 已于 2026-10-10 确认，见[设计 §7](../2026-10-10-method-comparison-design.md)）证据账本 D2、D4、D5、D7、D8（D1、D3、D6 含数值、D9 已于 2026-10-10 确认）（论断粒度、阈值、REFUTES/NEUTRAL 处理、`sentence_bindings` 去留、费用上限，见[决定清单](../2026-10-10-evidence-ledger-research-and-decisions.md)；文档中的默认值均标【待负责人确认】）、P1-19 `LEDGER_ADJUDICATED_CODES` 范围（D5）、P1-18 提交 4 前的授权真实验证与 P1-20 A/B 的真实付费运行、P2-02 第 4 步（旧接口行为变更）、P2-04 C 阶段（停写/删表）、所有真实付费验证（P1-14 首次运行、P1-15 联网验证；P0-04 的真实脚本只在免费额度内运行，也需人确认）。

## 7. 所有任务共同遵守的约束

- 不降低 PRD R-001～R-004：不绕过 PlanMode 与审批；不在没有证据时把结论写成事实；付费调用与高风险动作必须审批。
- 本地测试按 §3 分级、尽量少跑；全量本地不跑，CI 是关卡。
- 不运行 `live_model` 标记的测试，不调用真实付费模型；需要真实验证的步骤在任务里单独标出，由人决定是否执行。
- 不把密钥、`.env`、数据库、`runtime/` 下文件加入提交。
- 不顺手重构任务范围外的代码；不删除或改写既有测试的断言意图（只有任务明确要求时才更新期望值）。
- 公开错误不得包含密钥、绝对路径、堆栈、operation key 或供应商原文（沿用现有脱敏函数）。
- 配置变更同步 `.env.example`、`README.md` 与相应 `docs/context/*.md`；API 变更同步后端 schema、前端 `apps/web/src/types`、`apps/web/src/api` 与测试。

## 8. 粒度审计与停止点（2026-10-10）

审计口径：每个提交约 ≤200 行改动（照抄的已验证代码 + 测试可略超），文件/函数/行号以 `master` `0d74c8c` 为准（2026-10-10 已 `git fetch` 确认 `origin/master` 仍为 `0d74c8c`）。“已验证”= 代码在临时工作树跑通；“草图”= 实施时按任务中的“核对”项确认。

| 任务 | 提交（步骤） | 代码状态 | 停止点 / 授权 |
|---|---|---|---|
| P1-01 | 1 | 已验证 | — |
| P1-02 | 1 | 草图（小） | — |
| P1-03 | 3（后端 / 前端 / 文档） | 草图 | — |
| P1-04 | 1 | 已验证 | — |
| P1-05 | 2（新门面 / 替换调用点） | 草图 | — |
| P1-06 | 4 | 草图 | **S1：完成后等负责人评审**；只在数据库副本演练 |
| P1-07 | 3 | 提交 1 草图；提交 3 依赖升级在独立虚拟环境先试 | 本地全量层 |
| P1-08 | — | ❌ 已取消 | — |
| P1-09 | 1 | 已验证（原型） | — |
| P1-10 | 提交 1 必做；2/3 可选 | 提交 1 已验证 | — |
| P1-11 | 4 | 草图 | 需 P1-06、P1-16 |
| P1-12 | 3（令牌 / 描述符 / 前端） | 令牌已验证，其余草图 | — |
| P1-13 | 3 | 草图 | — |
| P1-14 | 4 | 草图 | 首次真实运行不属于本任务（需单独授权） |
| P1-15 | 3 | 子进程客户端已验证 | 真实联网验证不属于本任务（需授权） |
| P1-16 | 2 | 已验证 | 需 P1-06 |
| P1-17 | 1a、1b、2 | 已验证 | — |
| P1-18 | 1、2、3、4 | 1–3 已验证（判官阶段 2 例） | **S2：提交 4 需授权真实验证** |
| P1-19 | 1、2、3、4 | 提交 1 已验证；2–4 草图 | 提交 4 默认 `enforce`（D9 已确认，无停止点） |
| P1-20 | — | 已被 P1-26 write_first 取代（legacy 回退保留） | — |
| P1-21 | 1a、1b、2 | 已验证 | — |
| P1-22 | 1、2a、2b、3、4 | 提交 1 已验证；2a–3 草图 | **S3：提交 4 需授权真实验证** |
| P1-23 | 1、2 | 草图（依赖 P1-17 类型） | — |
| P1-24 | 1、2、3 | 提交 1 已验证；2–3 草图 | — |

本次拆分：P1-17 提交 1 → 1a/1b（原 426 行）；P1-21 提交 1 → 1a/1b（原 234 行）；P1-22 提交 2 → 2a/2b；P1-03、P1-05、P1-12 补写提交划分；P1-01/02/04/09 标明单提交。

## 9. P4：仓库工作流与机制解读（2026-10-12，尚未实施）

- 设计：[2026-10-12-repo-workflow-explainer-design.md](../2026-10-12-repo-workflow-explainer-design.md)
- 索引与总目标提示词：[P4-MASTER-PROMPT.md](P4-MASTER-PROMPT.md)
- 任务：P4-01 → P4-16，严格按顺序执行，每个任务都依赖前一个。P4-16 是付费停止点 S4，需要负责人授权。
