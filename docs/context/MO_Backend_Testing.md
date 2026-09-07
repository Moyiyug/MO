# MO 后端测试上下文 v0.3

> 后端测试用于守住 PRD 铁律、API 契约、状态机、证据链和上游隔离。新增功能必须至少有一个 happy-path 测试或 fixture；上游/模型/网络调用默认 mock。真实 ModelGateway 测试只有在用户批准、显式 marker 和环境开关同时满足时运行。

## 0. 测试原则

- 默认不真实联网、不真实扣费、不真实克隆大仓库。
- 测试 DB 使用临时 SQLite，不能污染 `runtime/`。
- 模型网关、GitHub Search、gitingest、paper-qa、gpt-researcher 全部 mock 或 fixture。
- 高风险动作必须测审批/拒绝/状态冲突。
- 关键 claim、EvidenceItem、ReportClaim 的 label/evidence 约束必须由 schema 或服务测试守住。
- 无 run log 不声称复现成功。

运行：

```powershell
apps\api\.venv\Scripts\python.exe -m pytest -q
```

常用聚焦：

```powershell
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_tasks_api.py -q
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/unit/test_task_delete.py -q
```

## 1. 测试基础设施

`apps/api/mo_api/tests/conftest.py` 当前职责：

- 构造临时 SQLite engine 并覆盖 `get_session`。
- 构造隔离 PlanGraph checkpointer。
- 构造隔离 ExecuteGraph。
- mock repo ingest、model gateway、paper/web research、repo discovery。
- 提供 `client`、`created_task_id`、`valid_task_payload` 等 fixture。

新增测试优先复用这些 fixture。确需新增 fixture 时，保持：

- 默认不联网。
- 默认不读真实 `.env` key。
- 默认不写真实 runtime 目录。
- `live_model` marker 只关闭 ModelGateway/ProfileStore fake monkeypatch；临时 SQLite、checkpoint、adapter 和 runtime 隔离仍保留。

## 2. 测试分层

| 层 | 目录 | 适用 |
|---|---|---|
| Unit | `tests/unit/` | schema、纯函数、repository、adapter 映射、service 小范围规则 |
| Integration | `tests/integration/` | FastAPI route + service + repository + workflow 片段 |
| Fixture | `tests/fixtures/` 或 `demo/fixtures/` | demo/report/repo digest/paper contexts 等稳定样例 |

Router 测试用 `httpx.AsyncClient + ASGITransport`。异步测试使用 `pytest.mark.asyncio` 或项目已有 async fixture 风格。

## 3. 当前重点测试文件

### 基础与任务

| 文件 | 守护内容 |
|---|---|
| `integration/test_tasks_api.py` | 创建、列表、详情、缺失 404、repo URL 校验、空 repo 合法、rerun/delete |
| `unit/test_task_delete.py` | 历史硬删除：关联表清理、runtime/checkpoint cleanup 调用 |
| `unit/test_repo_url_validation.py` | GitHub URL 格式、数量、拒绝本地/内网路径 |
| `unit/test_state_machine.py` | 合法/非法任务状态迁移 |

历史删除要求：

- `DELETE /api/tasks/{id}` 成功后返回 204，详情 404，列表不含该任务。
- 不存在任务返回 404。
- `EXECUTING` 任务返回 409。
- 主业务表关联记录清空。
- runtime/checkpoint 清理函数被调用；测试中 mock 掉真实删除。

### PlanMode / RepoDiscovery

| 文件 | 守护内容 |
|---|---|
| `integration/test_plan_flow.py` | 计划生成、澄清、批准、重规划 |
| `integration/test_interrupt_resume.py` | approval interrupt、resume 不重复副作用 |
| `integration/test_repo_candidates_flow.py` | repo candidates GET/POST、选中写回 task.repo_urls |
| `unit/test_repo_discovery_node.py` | 候选合并、离线/demo 降级、用户 seed 默认选中 |
| `unit/test_github_search_adapter.py` | GitHub Search metadata、token 脱敏、失败包装 |

必须覆盖：

- repo_urls 为空时可以创建任务。
- approve 前无选中仓库应 409。
- RepoDiscovery 不克隆仓库，只取 metadata。

### ExecuteMode / Events

| 文件 | 守护内容 |
|---|---|
| `unit/test_execute_graph.py` | ExecuteGraph 节点顺序与基础状态 |
| `unit/test_execution_service.py` | 执行启动、审批、失败路径 |
| `integration/test_sse_events.py` | SSE replay、`since`、node event 字段 |
| `integration/test_preflight_failures.py` | 执行前模型 key/git 检查失败 |

必须覆盖：

- 未 `PLAN_APPROVED` 不可执行。
- preflight 失败返回结构化 409。
- `waiting_user` 事件包含 `next_action`。

### Model / Adapter

| 文件 | 守护内容 |
|---|---|
| `unit/test_model_gateway.py` | capability routing、缺 key、超时/重试、JSON 校验 |
| `unit/test_repo_ingest_adapter.py` | gitingest mock、exclude/include、token 脱敏、体积限制 |
| `unit/test_repo_card_builder.py` | RepoCard 字段与 evidence/label |
| `unit/test_paperqa_adapter.py` | paper context -> EvidenceItem、配置来自 profile |
| `integration/test_paperqa_real.py` | 标记性真实/近真实适配验证；默认不应依赖外网 |

Adapter 测试不允许：

- 打真实 GitHub 大仓库。
- 读真实 API key。
- 把 token/base_url/key 输出到断言失败消息。

### Evidence / Report / Comparison

| 文件 | 守护内容 |
|---|---|
| `unit/test_evidence_store.py` | Evidence 落库、去重、used_by |
| `unit/test_report_service.py` | 报告章节、claim label、pending warning |
| `integration/test_report_generation.py` | generate/get/export/confirm/regenerate 流程 |
| `unit/test_research_artifact_models.py` | 六类 typed payload、provenance、snapshot/quality/write request schema |
| `unit/test_research_artifact_repository.py` | append-only artifact 版本、冲突、supersedes、task 归属 |
| `unit/test_report_v3_repository.py` | snapshot/quality/feedback/operation 持久化与幂等 |
| `unit/test_artifact_builders.py` | 六 builder DAG、fingerprint、falsification criteria、enhancer fallback |
| `unit/test_artifact_validation.py` | claim/evidence、run log、snapshot reference 等 critical issue codes |
| `unit/test_research_quality_gate.py` | 六维评分与 blocking gate 不被总分覆盖 |
| `unit/test_report_v3_renderer.py` | 八 section 纯渲染、legacy 单向投影与标签保留 |
| `unit/test_report_v3_orchestration.py` | operation-first、单事务、resume reuse、模糊重试阻断 |
| `integration/test_research_artifacts_api.py` | artifact/report 版本、富索引契约、结构化 diff、稳定 404、GET 零写入 |
| `integration/test_report_v3_regeneration.py` | typed artifact/section response、full regenerate、feedback、幂等、422/409 error、确认门禁 |
| `integration/test_report_v3_workflow.py` | durable report_writer 的 V3 snapshot/operation 集成 |
| `unit/test_comparison.py` | 默认权重、重算权重、limitations/evidence |
| `integration/test_e2e_smoke.py` | mock 上游的端到端主路径 |

必须覆盖：

- GET `/report` 不应隐式生成报告。
- 报告导出保留 label 文本。
- 非 pending claim 无 evidence 时必须失败。

P2 报告与科研产物新增必须覆盖：

- 每类 `ResearchArtifact` schema、版本、provenance 和 evidence 关联。
- deterministic critical gate 先于 narrative/model-based evaluator；critical fail 不得被总分放行。
- artifact/section 定向再生成只新增目标版本，保留旧版本和 feedback。
- `report_writer` 作为真实 workflow node 可 checkpoint/resume，重复 resume 不重复生成同一版本。
- report snapshot 渲染与 GET 均不改变 artifact 或 task state。

### Reproducibility / Sandbox / Demo

| 文件 | 守护内容 |
|---|---|
| `unit/test_reproducibility.py` | 静态复现评估维度与 label |
| `unit/test_sandbox_guard.py` | 默认关闭、白名单、限目录、超时、非 shell |
| `integration/test_demo_fixtures.py` | demo 离线任务、报告、证据、事件 |

必须覆盖：

- sandbox 未启用或未审批时不执行。
- shell 元字符拒绝。
- run log 写入 evidence；无 run log 不称成功。

### Durable Workflow / Replan（M13）

已覆盖：

| 测试范围 | 守护内容 |
|---|---|
| execution lease/reconciliation unit | lease 获取/过期/回收、启动恢复、单 owner |
| pending interrupt repository | reason/action/risk/resume state 持久化和幂等 resolve |
| execute restart integration | 进程重建 service 后从 checkpoint + DB 恢复 |
| replan integration | `EXECUTING -> REPLANNING -> WAITING_USER_APPROVAL -> EXECUTING` |
| report node integration | 图节点生成 snapshot，失败/重试/恢复不重复副作用 |

必须覆盖：

- 进程内 registry 清空后，后端仍能判断 waiting/running/recoverable 状态。
- 重复 approve/resume 使用同一 idempotency key 时结果稳定。
- 已完成 node 不因 reconciliation 再次克隆、扣费、执行命令或生成重复报告。
- state、event、API response 三者对 replan/approval 状态一致。

当前证据（2026-07-10）：repository、ExecutionService、state machine、plan API、report workflow 与全量回归均通过；包含双 Session/双线程 lease CAS、approve/reject 单赢家、report operation 单 owner/模糊重试阻断、Service 重建和 startup reconciliation。根目录命令 `apps\api\.venv\Scripts\python.exe -m pytest -q` 为 `351 passed`，不依赖真实联网或付费模型。

### Agent Conversation / Skill / Tool（M15）

建议新增：

| 测试范围 | 守护内容 |
|---|---|
| conversation schema/repository | 会话、消息、序号、分页、归档、并发写 |
| conversation service | turn 状态、幂等 message、失败恢复、重启恢复 |
| skill router | 允许 skill、版本、停止条件、无匹配澄清 |
| tool registry/contracts | Pydantic 输入、统一 envelope、错误 resolution、版本 |
| approval integration | mutating/high-risk tool 先等待审批，再恢复一次 |
| task bridge integration | create/query/plan/execute/report 调既有 Service，不绕过状态机 |
| conversation SSE | `since` 续传、顺序、重复事件去重、断线恢复 |
| agent audit | skill/tool/input 摘要/result/evidence/approval/error 留痕 |

必须覆盖：

- Agent tool 不可直接引用 Repository/Adapter/shell；可用依赖注入/静态边界测试守护。
- `task_manage` 创建任务后状态仍为 PLANNING；`execution_manage` 未批准计划时返回可操作冲突。
- `requires_approval=true` 返回前无副作用，拒绝后不执行，重复批准不重复执行。
- tool result 中 task/evidence links 可解析；错误不包含 key、token、绝对路径或 stack trace。
- assistant 产生研究 claim 时执行 R-003；导航、澄清等非研究 claim 文本不强制伪造 evidence。
- 所有模型、GitHub、paper/web 和 adapter 调用默认 mock/fixture，不联网、不扣费。

M15 验收命令：默认测试保持离线；真实 Agent 模型 lane 需显式设置
`MO_RUN_AGENT_LIVE_MODEL_TESTS=1` 并使用 ModelGateway 已配置的 tool-calling profile。
live lane 最多 6 次调用，只发送合成 fixture prompt/schema，不执行工具副作用；18 个
生产 tool contracts、8 个 HTTP/SSE operations、Task bridge、approval/restart
exactly-once 由本地真实 FastAPI/SQLite/Service 集成测试覆盖。

### Research Quality Regression（M14，已完成）

当前固定为 24 个 JSON fixture cases（4 templates x 6 conditions），覆盖：

- `research_landscape`, `reproduction_review`, `method_selection`, `experiment_planning`。
- 证据充足、证据缺失、来源冲突、repo/paper 版本不明、无 run log、无可行基线等情形。
- question coverage、claim/citation association、cross-source synthesis、uncertainty/contradiction、experiment actionability、source quality 六个维度。

每个 case 保存 typed context/evidence、期望 critical gates、关键 claims/evidence 关系和六个最低维度阈值；`test_research_quality_regression.py` 先通过生产 artifact models 构造产物，再调用 `ReportQualityGate("deterministic-v1")`，不以 Markdown 关键词代替领域断言。

默认 Task 9 命令结果为 `24 passed, 2 skipped`，其中两个 live tests 因未设置环境开关而跳过。完成主智能体独立审查及 claim/evidence 关联加固后的完整 M14 聚焦列表为 `118 passed`；最终默认后端回归（2026-07-11）为 `462 passed, 2 skipped`，无 warning。

M15 最终实测（2026-07-13）：durability hardening 后 focused suite `88 passed`；
完整默认后端 suite `527 passed, 3 skipped`；应用级 synthetic DeepSeek live
lane `1 passed`。live lane 真实经过 FastAPI、SQLite、runtime、approval API、
exactly-once resume 与 event persistence，最多 2 次模型调用。生产 18 个 tool
contracts 与 8 个 HTTP/SSE operations 由本地真实 FastAPI/SQLite/Service 测试
覆盖；live lane 只发送合成 fixture prompt/schema，不执行外部工具副作用。

M16-B 交互可靠性补强实测（2026-07-14）：ModelGateway、生产 skill selection、
Agent runtime、conversation service/API/SSE 聚焦套件为 `63 passed`；最终默认离线
后端 suite 为 `551 passed, 3 skipped`。新增测试覆盖认证、无效请求、模型不存在、
超时、上游不可用、配置缺失、畸形 provider response，以及未知 skill/version；断言
持久化与 SSE/REST failure projection 不包含供应商原文、环境变量名、模型名或其他
敏感细节。opt-in Agent live lane 已删除 `select_skill` 覆写，启用后会执行一次生产
skill selection 和两次 tool-calling turn，共 3 次有界 ModelGateway 调用。本轮经
R-004 批准的单次生产 `select_skill` probe 已真实返回目录内 `evidence-qa@1`，证明
真实供应商的 reasoning + JSON selection 路径可用；完整 3-call tool/approval lane
仍保持 skip，不能据此声称整条真实 Agent 工具链已验收。

经用户明确批准后，可运行有界真实模型通道：

```powershell
$env:MO_RUN_LIVE_MODEL_TESTS='1'
apps\api\.venv\Scripts\python.exe -m pytest apps/api/mo_api/tests/integration/test_report_v3_live_model.py -m live_model -q
```

当前通道执行一份完整中文 reader-ready 报告、一次定向 depth 再生成和一次幂等复用检查；逻辑模型调用总预算 fail-closed 为 80，以覆盖按证据锚点切片的初版与编辑后完整 grounding 审查。网络、限流或供应商瞬时故障使用当前用户环境的 `MODEL_CALL_MAX_RETRIES`，并在脱敏调用摘要中记录该配置；逻辑调用预算不把同一调用内部的传输重试误算为新的报告阶段。结构错误、输出上限、证据约束和质量门禁仍然 fail-closed。断言 typed schema、evidence 关联、profile ID provenance、snapshot/stage persistence、定向复用和 evaluator version；不得打印 profile、key、model name 或 base URL。该真实验收当前仍待成功跑通，既往失败或超时诊断不得写成通过记录。

项目级真实全链使用独立开关 `MO_RUN_LIVE_TASK_FLOW_TESTS=1`。它必须从
TaskCreate 的空仓库输入开始，经真实 GitHub RepoDiscovery、候选选择与
PlanMode 审批、真实公开仓库摄取、ExecuteMode 调研节点、Evidence 与
ResearchArtifacts，一直生成 reader-ready 中文报告。验收还必须比较
constrained editor 前的章节草稿与最终持久化报告，证明润色阶段实际产生
内容变化且 post-edit grounding 与 deterministic gate 通过。内置 RAG
方向只是稳定的产品 canary，不得成为提示词、模板、质量门禁或支持领域的
硬编码；通用性继续由跨研究场景 regression fixtures 覆盖。

### Reader-ready 报告回归（M14 补充）

`fixtures/research_quality/reader-ready-*.json` 固定 12 个具名场景：多源充分证据、仅静态仓库分析、来源冲突、问题/仓库错配、论文版本缺失、无 run log 的复现事实、无可行 baseline、模型推断冒充事实、重复 artifact dump、中文任务英文漂移、教学解释浅薄、强文章但诚实 `insufficient`。

`unit/test_reader_ready_regression_fixtures.py` 通过 Pydantic 构造 claim/evidence/relationship，并把 deterministic validator 与 reader validation issue 送入 `ReportQualityGate("deterministic-v1")`。断言对象关系可解析、`support | contradiction | gap` 语义、confirmable 状态、六维 issue codes 和稳定 blocking/non-blocking codes；禁止只用 Markdown 关键词快照代替领域断言。

当前生产 `EvidenceItem` 没有独立 paper-version 字段，也没有专用版本缺失 blocker。回归夹具因此把未知版本明确编码为 `locator=version:unknown`，同时创建 `pending` claim 和 decision-controlling `CoverageGap`，并断言所需的版本/commit 证据；不得为满足测试虚构一个生产 gate code。

完整离线门禁还必须覆盖：

- schema 1.0 快照可读，reader-ready snapshot 追加而非覆盖；
- generation-stage service 重启后复用 completed paid stage；
- 指定版本 report GET 与 evidence-index GET 零写；
- reader Markdown 无 raw evidence UUID；
- 正确界定的 `insufficient` 可确认，compatibility/fallback draft 不可确认；
- PlanMode 与 step approval 仍是执行前置条件。

默认 `pytest` 不启用 `MO_RUN_LIVE_MODEL_TESTS` 或
`MO_RUN_LIVE_TASK_FLOW_TESTS`；必要时使用 `-m "not live_model"`
明确排除。离线 deterministic fixture/人工复审可以独立执行且不扣费；
真实模型 lane 是经用户批准、显式 opt-in 的补充验收，不替代离线回归，
也不得由离线结果推断其通过。

## 4. 新增测试模板

### Route 测试

```python
async def test_route_happy_path(client, valid_task_payload):
    created = (await client.post("/api/tasks", json=valid_task_payload)).json()
    resp = await client.get(f"/api/tasks/{created['task_id']}")
    assert resp.status_code == 200
```

### Repository/Service 测试

```python
from sqlmodel import Session

def test_service_rule(engine, valid_task_payload, monkeypatch):
    with Session(engine) as session:
        service = TaskService(session)
        task = service.create_task(TaskCreateRequest.model_validate(valid_task_payload))
        ...
```

### Mock 外部调用

```python
monkeypatch.setattr(
    "mo_api.adapters.repo_ingest.gitingest_adapter.GitingestAdapter.ingest",
    fake_ingest,
)
```

## 5. 覆盖标准

新增 PR/功能至少满足：

- happy path 测试。
- 关键失败路径测试（404/409/422 或 guard error）。
- 若涉及副作用：审批/幂等/重复 resume 测试。
- 若涉及上游：mock/fixture，不联网。
- 若涉及文档/env：`.env.example` 和上下文同步。
- 若涉及持久执行/Agent：进程重建、重复提交、SSE 续传和审批恢复测试。
- 若涉及报告/科研产物：版本、provenance、critical gate 和 targeted regeneration 测试。
- 测试名/注释中的 PRD ID 必须在 `MO_PRD.md` 存在且语义一致。

建议长期覆盖率目标：整体 ≥70%，关键约束 100%。
