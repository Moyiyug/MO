# MO PRD 完整产品 P2 v0.4 - Cursor/Codex 开发上下文版

> 本文件是 MO 项目的完整产品 PRD 上下文。PlanMode 是核心模块之一，但本文件不是 PlanMode 专项文档。开发智能体必须按本文件校验完整产品功能。

> 2026-09-21 校准：本文定义产品要求；实现与验收状态分别见 `MO_Tech.md`、`MO_DevPlan.md` 和测试/运维记录。M13–M16 已有实现，不再视为“尚未实现”。历史 API draft/伪代码不替代当前 Pydantic schema；本轮不新增功能范围或放宽 R-001～R-004。

## 0. 产品身份

- 产品名: MO
- 版本: P2 v0.4
- 产品类型: 科研调研工作流 + 独立 Agent 对话工作台
- 固定研究闭环: TaskCreate -> PlanMode -> ExecuteMode -> Research Artifacts -> Evidence -> Report -> Review/Export
- Agent 对话闭环: Message -> Skill Selection -> Typed Tool Call -> Backend Capability -> Auditable Result
- 目标用户: 计算机/理工科学生、独立研究者、开发者、比赛 demo 用户
- P2 目标: 在保留可审计固定研究工作流的同时，提供独立对话入口，并把输出从“仓库参数说明”升级为可支撑科研判断、实验设计和下一步行动的研究产物。

两条产品路径 MUST 并行存在、共享后端能力层，但不得互相替代：

- 固定研究任务适合边界清楚、需要计划审批、可恢复执行和正式报告的工作。
- Agent 对话适合探索问题、查询已有研究资产、调用技能/工具以及发起或推进固定任务。
- Agent MUST 通过 Service/API/typed tools 复用能力，不得直接访问 Repository、Adapter、原始 shell 或绕过任务状态机。

## 1. 产品铁律

### R-001 先计划后执行

- MO MUST 默认进入 PlanMode。
- MO MUST 在用户批准计划后才进入 ExecuteMode。
- MO MUST NOT 在 PlanMode 阶段安装依赖、执行脚本、下载大文件、调用高成本 API 或生成最终强推荐。

### R-002 不确定就提问

MO MUST 在以下情况进入 PlanMode/ReplanMode/等待用户确认:

- 用户目标、评价标准、资源限制不明确。
- 用户提供多个仓库但没有说明对比重点。
- 仓库 README、代码、论文或文档之间存在冲突。
- 论文与仓库版本关系不明确。
- 关键结论证据强度为 weak 或 missing。
- 系统准备运行命令、安装依赖、下载数据或模型。
- 系统准备给出最终推荐或导出最终报告。

### R-003 无证据不下结论

- ReportClaim MUST use label: `fact | inference | recommendation | pending`.
- Every important claim MUST have `evidence_ids` unless label is `pending`.
- MO MUST NOT claim reproduction success without run logs.
- MO MUST NOT convert model inference into fact.

### R-004 高风险动作必须审批

The following actions MUST set `requires_approval=true`:

- dependency install: pip/npm/conda/uv/poetry
- shell command execution from repo
- model/data/weight download
- private repo access
- paid API calls
- long-running job
- final strong recommendation

## 2. P1 功能范围

### F-001 TaskCreate 任务创建

MUST support:

- natural language research goal
- 0-5 GitHub repo URLs（可选；留空时由 F-015 RepoDiscovery 自动发现热门相关仓库）
- optional paper/document URLs
- output language: zh/en
- permission switches:
  - allow_web_search
  - allow_repo_clone
  - allow_smoke_test
  - allow_dependency_install
  - has_gpu
  - max_runtime_minutes
- task templates:
  - GitHub repo comparison
  - paper + repo reproducibility review
  - RAG framework survey
  - Agent framework survey
  - LLM evaluation tools survey

Acceptance:

- Creating a task returns a `task_id` and status `PLANNING`.
- Creating a task MUST NOT directly execute repo scripts.
- repo_urls 可为空；为空时进入 PlanMode 触发 RepoDiscovery（F-015）。

### F-015 RepoDiscovery 仓库自动发现

核心功能：用户只给研究目标，MO 自动发现高相关的热门 GitHub 仓库，不强制用户填写仓库 URL。

MUST:

- 在 PlanMode 中由 LLM 将研究目标拆为搜索关键词，经 GitHub Search API（按 stars/相关度）获取候选仓库元数据（名称/stars/语言/简介/topics），再由 LLM 按相关性重排（仅取元数据，低成本、不克隆）。
- 产出 RepoCandidate 候选清单：

```ts
interface RepoCandidate {
  repo_url: string;
  repo_name: string;
  description?: string;
  stars: number;
  language?: string;
  pushed_at?: string;
  topics: string[];
  relevance_score: number; // 0-1
  relevance_reason: string;
  selected: boolean;
  discovered_by: "github_search" | "user_seed" | "model_recall";
}
```

- 用户提供的 0-5 个种子仓库合并为候选（`discovered_by=user_seed`，默认选中）。
- 候选清单 MUST 在 PlanReview 由用户确认（勾选 1-5 个）后写回 `task.repo_urls`，再进入克隆/调研（R-001/R-002）。
- 外部调用失败 MUST 降级（不让 PlanMode 因发现失败而硬中断）；token 仅从 env 读取，不硬编码；日志脱敏。
- 克隆仍受 `allow_repo_clone` 审批门控（R-004 不变）。

当前实现细化：点名提取、`DiscoveryBrief` 召回与最多 3 条补漏查询，经 GitHub 解析、去镜像、结构过滤和 keep/drop 重排后合并种子；模型召回必须先经 GitHub 验真。自动星数默认 200，显式种子豁免。当前 RAG 内置候选属实现特例，不代表实时搜索数据；适用范围与降级见 `MO_Backend.md`。

Acceptance:

- 仅给研究目标即可创建任务并在 PlanReview 看到候选仓库清单。
- 进入执行前 MUST 至少选定一个仓库（候选选择或种子）。
- 无候选或离线时给出可操作提示；DemoMode 可离线返回预烤候选（F-014）。

### F-002 PlanMode 完整计划

MUST output structured plan:

```ts
interface Plan {
  id: string;
  task_id: string;
  task_summary: string;
  confirmed_context: string[];
  unknowns: string[];
  clarifying_questions: ClarifyingQuestion[];
  proposed_steps: PlanStep[];
  report_rubric: ReportRubric;
  risk_summary: string[];
  approval_required: boolean;
  created_at: string;
}
```

`PlanStep` MUST include:

```ts
interface PlanStep {
  id: string;
  title: string;
  description: string;
  tool: "repo_ingest" | "code_understanding" | "paper_research" | "repro_eval" | "comparison" | "critic_review" | "report_writer" | "sandbox_runner";
  risk_level: "low" | "medium" | "high";
  requires_approval: boolean;
  expected_outputs: string[];
  depends_on: string[];
  user_editable: boolean;
  status: "pending" | "approved" | "skipped";
}
```

Acceptance:

- PlanReview UI MUST display confirmed_context, unknowns, questions, steps, risk, rubric.
- User MUST be able to approve plan.
- User SHOULD be able to edit step enabled/disabled state and rubric weights.

### F-003 ReplanMode 执行中重新计划

MUST trigger ReplanMode when:

- evidence conflict found
- approval needed for high-risk action
- required file missing
- model capability missing
- repo analysis fails
- paper/repo relationship cannot be confirmed

Acceptance:

- Workflow node status becomes `waiting_user` or task status becomes `REPLANNING`.
- User can answer/approve and continue execution.
- `EXECUTING -> REPLANNING -> WAITING_USER_APPROVAL -> EXECUTING` MUST 是后端真实可达路径，不得只存在于文档或前端文案。
- 重规划 MUST 先持久化暂停点、原因与待审批项；进程重启后仍可恢复，且 resume 不得重复已完成副作用。

### F-004 RepoIngest 仓库调研

MUST support public GitHub repos.

MUST extract or summarize:

- README
- file tree
- docs
- examples
- tests
- requirements.txt / pyproject.toml / setup.py / package.json
- Dockerfile / docker-compose if available
- license
- key config files

MUST create RepoCard:

```ts
interface RepoCard {
  id: string;
  repo_url: string;
  repo_name: string;
  summary: string;
  primary_language?: string;
  project_type?: string;
  dependencies: string[];
  entrypoints: string[];
  test_commands: string[];
  docs_paths: string[];
  license?: string;
  risks: string[];
  evidence_ids: string[];
}
```

Acceptance:

- For at least 2 repos, system creates RepoCard.
- Every RepoCard MUST have evidence_ids for key fields where possible.

### F-005 CodeUnderstanding 代码理解

MUST identify:

- core modules
- project type
- install path
- run path
- training/inference/evaluation path when applicable
- config/data/model directories
- likely tests/examples

MUST label uncertain conclusions as `inference` or `pending`.

Acceptance:

- Code analysis outputs key modules and execution path.
- No inferred entrypoint may be labeled fact without file evidence.

### F-006 PaperResearch 论文与资料补充

MUST support:

- user-provided paper URLs
- README-linked papers
- project homepage/documentation links
- keyword-based background research when allowed

MUST classify materials:

- official_repo_paper
- official_doc
- background_reference
- model_suggested_reference
- unverified_reference

Acceptance:

- Report MUST distinguish official paper from background reference.
- If repo-paper relationship is unclear, claim MUST be `pending`.

### F-007 ReproducibilityAnalysis 复现评估

MUST score dimensions:

- install clarity
- dependency risk
- examples availability
- tests availability
- data requirement clarity
- GPU/hardware requirement clarity
- external service dependency
- documentation quality

MUST produce:

```ts
interface ReproducibilityScore {
  repo_id: string;
  overall_score: number;
  dimension_scores: Record<string, number>;
  reasons: string[];
  missing_info: string[];
  recommended_next_checks: string[];
  evidence_ids: string[];
}
```

Smoke test:

- P1 MAY support smoke test.
- Smoke test MUST require approval.
- Without run logs, system MUST call result `static_reproducibility_assessment`.

### F-008 ComparisonMatrix 多仓库对比

MUST support 2-5 repos.

Default dimensions:

- technical route
- documentation completeness
- reproducibility
- engineering fit
- research value
- extensibility
- risks
- recommended use case

Default weights:

```json
{
  "reproducibility": 0.30,
  "documentation": 0.20,
  "research_value": 0.20,
  "engineering_fit": 0.20,
  "extensibility": 0.10
}
```

Acceptance:

- User can edit weights before final report.
- Final recommendation MUST include limitations and evidence.

### F-009 EvidenceChain 证据链

MUST define:

```ts
interface EvidenceItem {
  id: string;
  source_type: "repo_file" | "paper" | "web" | "run_log" | "user_confirmation" | "model_inference";
  source_uri: string;
  locator?: string;
  quote_or_summary: string;
  strength: "strong" | "medium" | "weak" | "missing";
  used_by: string[];
  created_at: string;
}

interface ReportClaim {
  id: string;
  claim: string;
  label: "fact" | "inference" | "recommendation" | "pending";
  confidence: number;
  evidence_ids: string[];
  requires_user_review: boolean;
}
```

Acceptance:

- At least 5 key report claims clickable to evidence in demo.
- Claims with missing evidence MUST be pending or require review.

### F-010 WorkflowVisualization 工作流可视化

MUST render logical nodes:

- task_intake
- plan_builder
- user_clarification
- repo_ingest
- code_understanding
- paper_research
- reproducibility_analysis
- comparison_builder
- critic_review
- report_writer

Node status enum:

```ts
type NodeStatus = "pending" | "running" | "waiting_user" | "completed" | "failed" | "skipped";
```

Node detail MUST include:

- input_summary
- output_summary
- evidence_ids
- logs
- error_message
- next_action

Acceptance:

- User can see why workflow is paused.
- Waiting approval nodes are visually distinct.

### F-011 ReportGeneration 报告生成与编辑

MUST generate an artifact-first research report. Markdown is a rendered/exported view, not the domain truth source.

The report MUST be assembled from typed research artifacts defined in F-018 and SHOULD include:

1. conclusion, confidence and decision scope
2. research problem framing and confirmed boundaries
3. field/repository/paper landscape
4. evidence-backed method comparison
5. gaps, contradictions and unresolved questions
6. research hypotheses and experiment plan
7. recommended path, alternatives and decision triggers
8. limitations, evidence and references

The exact emphasis MAY adapt to `research_landscape | reproduction_review | method_selection | experiment_planning`; the fixed workflow and evidence rules do not change. The legacy 13-section data view MAY remain during migration, but MUST NOT become a second truth source.

Acceptance:

- Markdown export works.
- Report preserves fact/inference/recommendation/pending labels.
- Report generation warns user when key pending items exist.
- Every non-pending key claim passes deterministic claim/evidence validation before a draft can be confirmed.
- Regeneration can target an artifact or report section, creates a versioned draft, and preserves prior feedback/history.
- A critical evidence failure MUST block confirmation; an aggregate quality score MUST NOT hide it.

### F-012 ModelGateway 模型路由

Model configuration MUST NOT be hardcoded.

```ts
interface ModelProfile {
  provider: string;
  model_name: string;
  base_url?: string;
  api_key_env: string;
  capabilities: ModelCapability;
  default_temperature?: number;
}

interface ModelCapability {
  text: boolean;
  reasoning: boolean;
  vision: boolean;
  video: boolean;
  tool_calling: boolean;
  json_mode: boolean;
  long_context: boolean;
}
```

当前路由契约：业务传 recipe ID，配方指定 thinking/fast/vision/embedding 角色，角色通过 `.env` 的 `MODEL_ROLE_*` 绑定 profile ID，供应商名片在 `model_profiles.json`。JSON 历史 `default_routes` 不控制绑定；生产不得恢复 capability 优先队列选模。具体供应商和默认名片是部署配置，不作为产品硬编码要求。

Acceptance:

- If a node requires vision and no vision model exists, system returns actionable config error.
- API keys MUST be read from env/config, not stored in source code.

### F-013 ProjectHistory 项目与历史记录

MUST support:

- list tasks
- open task detail
- view plan/history/report/evidence
- rerun or replan from existing task
- delete a non-running task and its local task-level storage

Acceptance:

- User can reopen a completed task and view report/evidence.
- User can delete historical tasks from the history page; deleting an `EXECUTING` task MUST be blocked until cancellation is implemented.

### F-014 DemoMode 样例与比赛演示

SHOULD provide:

- at least one stable demo task
- cached repo summaries or fixture data
- sample report
- sample comparison matrix
- sample workflow events

Acceptance:

- Demo can run without depending on all upstream services being live.

## 2.1 P2 功能契约（M13–M16 已有实现）

本节定义 M13–M16 的产品契约。代码基线已交付，后续增强及真实模型验收分别记录，不能把离线测试通过等同于对外发布通过。

### F-016 Notebook Agent（笔记本内置 Agent）

> 2026-10-23 更正：Agent 不是独立入口，而是每个笔记本（`conversations` 行，路由 `/agent/:conversationId`）内置的对话面板；`/agent` 是笔记本列表。工具调用通过 `_notebook_handler` 注入 `notebook_id`，只作用于当前笔记本及其关联任务。

MUST support:

- 笔记本页内的 Agent 对话面板、消息历史与流式事件；会话即笔记本，不存在脱离笔记本的 Agent 会话。
- 用户可在会话中探索问题、查询已有任务/证据/研究产物、创建研究任务、提交澄清、请求执行或生成报告。
- 每条涉及后端能力的响应记录所选 skill、tool call、输入摘要、结果摘要、`task_id`、`evidence_ids`、审批状态和错误恢复建议。
- 会话状态持久化，进程重启后可继续；消息提交和 tool call 具备幂等键。
- Agent 不得把普通聊天文本伪装成 PlanMode、审批或任务执行状态。

Conversation status:

```ts
type ConversationStatus = "idle" | "responding" | "waiting_user" | "failed" | "archived";
type ConversationMessageRole = "user" | "assistant" | "tool" | "system";
```

Acceptance:

- 用户可从 `/agent/new` 新建对话，在 `/agent/:conversationId` 恢复历史。
- Agent 创建或推进任务时，任务仍完整遵守 R-001~R-004。
- Agent 的 `waiting_user` 卡片明确显示原因、影响和可执行操作。

本轮扩展（不降低上面的 MUST）：笔记本增加关注视角 `engineering | balanced | implementation`。它只改变当前一轮、新 Studio 笔记或重新规划后的讲解侧重。证据、引用、审批、检索材料和真实先修关系不因视角放宽。用户本轮的明确讲法优先于视角。

### F-017 AgentSkillsAndTools 技能与工具契约

Skills define conversation procedures; tools define typed backend capability contracts. Initial skills:

- `task-workflow`: 创建、解释、推进固定研究任务。
- `evidence-qa`: 基于已有证据回答并暴露证据缺口。
- `literature-scout`: 规划论文/网络资料检索并写入研究资产。
- `research-design`: 将问题、证据与约束转成假设和实验方案。
- `report-critic`: 检查报告覆盖度、证据绑定、矛盾与可行动性。

Initial tool groups:

- `task_manage`
- `plan_manage`
- `execution_manage`
- `research_read`
- `report_manage`

All tools MUST return the shared envelope:

```ts
interface AgentToolResult<T> {
  ok: boolean;
  data?: T;
  task_id?: string;
  evidence_ids: string[];
  requires_approval: boolean;
  next_action?: string;
  error?: {
    code: string;
    message: string;
    resolution: string;
    retryable: boolean;
  };
}
```

Acceptance:

- Tool schemas are versioned, validated and documented; failures are actionable and do not expose secrets or local paths.
- Skills can compose tools but cannot call Repository/Adapter directly or bypass approval gates.
- Every mutating tool call is auditable; high-risk calls stop with `requires_approval=true` before the side effect.

### F-018 ResearchArtifacts 结构化科研产物

MUST persist versioned, typed artifacts rather than relying on a single Markdown blob:

- `ResearchBrief`: research question, objectives, scope, assumptions, constraints, inclusion/exclusion, success criteria, unknowns.
- `ResearchLandscape`: method families and relationships among repositories, papers and approaches.
- `EvidenceMap`: claim/evidence links, contradictions, coverage gaps and source strength.
- `MethodAssessment`: conceptual contribution, empirical support, implementation maturity, reproducibility, transferability and limitations.
- `ResearchProposal` / `ExperimentPlan`: hypothesis, rationale, baselines, variables, datasets, metrics, ablations, resources, falsification criteria and expected outputs.
- `DecisionMemo`: scenario-based recommendation, alternatives, decision triggers, limitations and required next checks.

Acceptance:

- Artifacts retain provenance, task/version, authoring source, timestamps and `evidence_ids`.
- Repositories are treated as evidence sources and implementation objects, not as the final report's sole subject.
- Artifact builders may use models, but deterministic validation enforces schema and claim/evidence rules.

### F-019 ResearchReportV3 研究报告 V3

MUST implement this pipeline:

```text
ResearchContext
  -> Artifact Builders
  -> Deterministic Claim/Evidence Validation
  -> Narrative Renderer
  -> Quality Gate
  -> Versioned ReportDraft
  -> User Review
```

Acceptance:

- `report_writer` is an actual resumable workflow node, not a placeholder followed by an untracked background task.
- GET report endpoints remain side-effect free.
- Report versions, targeted regeneration and user feedback are persisted.
- Rendering Markdown never mutates the underlying artifacts.

### F-020 ResearchQualityEvaluation 科研质量评估

MUST evaluate at least:

- research-question coverage
- claim/evidence support and citation association
- cross-source synthesis
- uncertainty and contradiction handling
- experiment/actionability quality
- source quality and provenance

Acceptance:

- Deterministic critical gates run before model-based or rubric scoring.
- Evaluation stores per-dimension score, reasons, blocking issues and evaluator version.
- Initial regression set contains 20-30 representative tasks; later expansion SHOULD reach 50+.
- Evaluation and adapter tests use fixtures/mocks and do not incur real network or paid-model cost by default.

## 2.2 交互式研究开题

开题讨论以当前研究问题为主线，允许从已有问题直接进入实验设计或结果讨论。分阶段开题仍可使用。研究摘要、正式批准的实验计划、学习记忆和运行证据各自保存，适用 R-001～R-004 与 F-009。

| 编号 | 产品契约 |
|---|---|
| IR-01 | 助手从讨论整理研究问题与条件，推测保留为建议。用户可以编辑、固定字段并撤销 AI 的具体修改。 |
| IR-02 | 服务端按字段版本合并修改，保留并呈现冲突。提案关联所依据的研究版本，运行使用已批准的计划和源快照。 |
| IR-03 | 实验设计先解释比较对象、指标和关键取舍。用户委托时可建议并填写重复次数等运行参数，注明依据。实验建议按用户请求保存为可编辑提案。审阅准备、批准计划、明确开始执行分别操作。恢复尝试重新审批。 |
| IR-04 | 运行与原讨论及提案版本关联，结果区分观测、解释和下一步，并可定位运行证据。失败保留记录。 |
| IR-05 | 围绕当前研究决策提供解释、类比、可选预测和反馈。结果讨论先让用户看图或读数，可以写下自己的观察，也可以直接请 AI 带读。AI 依据已核对的运行证据回应，区分观测、解释和待验证的推断。后续验证由用户另行选择。 |
| IR-06 | 保存研究进度、本项目的讲解偏好与有来源的学习记录。用户可以查看、纠正和忘记记录。 |
| IR-07 | 工作区可查阅当前问题、AI 变更、实验状态与允许的下一步，失败时保留可继续处理的条件。 |
| IR-08 | 在受控范围准备实验方法变体，展示代码差异与评估条件。仅比较条件相容的指标，同样保留负结果和未决结论。 |
| IR-09 | 用同一任务和资料包与通用 Agent 对照，记录人工重复操作、投入时间、成本和结论可靠性。用户理解与产品价值另作验收。 |

2026-11-16：IR-03/04/07 增加开题对话的通用复现技能入口。讨论目标可交给既有工作台准备计划、读取进度与结果、请求开始或恢复；批准计划不执行，开始仍独立审批。支持范围和验证边界见 [MO_Repro](MO_Repro.md)。

2026-11-16 第二优先级补充：IR-03/04/07 的自动准备支持更多 Python 仓库布局与实际测试入口，降低用户手写命令、预期输出和依赖信息的负担。依赖待确认与目标无法确定分别处理；选定示例或测试通过不等于论文指标、方法优越性或完整科研问题已验证。

## 3. Product Pages

2026-11-16：IR-03/04/07 的第一优先级已提供六节研究简报（问题、认识、方法、结果、结论、下一步），自动整理已有记录，支持用户修订与 Markdown 导出。入门实验可补齐建议、展开调参、先解释或预测，再审阅并执行；不将讲过或预测过视为已经掌握。

### P-001 TaskCreatePage

MUST include:

- research goal input
- repo URL list
- paper/document URL list
- template selector
- permission switches
- output language selector
- create task button

### P-002 PlanReviewPage

MUST include:

- task summary
- confirmed context
- unknowns
- clarifying questions form
- proposed steps list
- risk summary
- editable report rubric
- approve plan
- regenerate plan

### P-003 WorkflowPage

MUST include:

- workflow graph
- node status
- node detail drawer
- event/log stream
- evidence panel
- approval modal

### P-004 RepoDetailPage

MUST include:

- RepoCard
- file tree summary
- dependencies
- entrypoints
- tests/examples
- risks
- evidence links

### P-005 ComparisonPage

MUST include:

- comparison matrix
- weights
- score explanations
- scenario-based recommendation
- limitations

### P-006 EvidencePage or EvidenceDrawer

MUST include:

- evidence list
- source type
- source uri/path
- strength
- linked claims

### P-007 ReportPage

MUST include:

- research artifact navigation and report version selector
- Markdown preview and section-level editing/regeneration
- claim labels
- evidence jump links
- export Markdown
- quality gate result, contradictions, limitations and pending blockers

### P-008 SettingsPage

SHOULD include:

- model profiles
- capability tags
- default permissions
- default report language
- local storage/database config hints
- 新建笔记本的默认关注视角（水平、回答长度、导师模式仍未开放）

### P-009 HistoryPage

MUST include:

- research task list, status, last update and primary next action
- open, rerun and permitted delete actions
- filter/search and clear empty/error/loading states
- links to the canonical `/tasks/:taskId/...` routes

### P-010 AgentConversationPage

MUST include:

- conversation list/new conversation action
- dedicated message timeline and composer
- skill/tool call cards with status, evidence links and task links
- approval/clarification cards with explicit consequences
- streaming, retry, cancelled/failed and empty states
- 笔记本输入区的关注视角选择，以及已冻结一轮上的「本次使用」标签

MUST NOT embed the fixed task workflow as a hidden chat mode. When a tool creates or advances a task, the UI links to the corresponding task page.

### P-011 ResearchArtifactsPage

MUST include:

- ResearchBrief/Landscape/EvidenceMap/MethodAssessment/ExperimentPlan/DecisionMemo navigation
- artifact version/provenance display
- claim-to-evidence jump links, contradictions and coverage gaps
- section/artifact-targeted regeneration with feedback preservation

## 4. Task Status State Machine

```ts
type TaskStatus =
  | "CREATED"
  | "PLANNING"
  | "WAITING_USER_CLARIFICATION"
  | "WAITING_USER_APPROVAL"
  | "PLAN_APPROVED"
  | "EXECUTING"
  | "REPLANNING"
  | "REPORT_DRAFT"
  | "REVIEW_REQUIRED"
  | "DONE"
  | "FAILED";
```

Allowed flow:

```text
CREATED -> PLANNING
PLANNING -> WAITING_USER_CLARIFICATION -> PLANNING
PLANNING -> WAITING_USER_APPROVAL -> PLAN_APPROVED
PLAN_APPROVED -> EXECUTING
EXECUTING -> REPLANNING -> WAITING_USER_APPROVAL -> EXECUTING
EXECUTING -> REPORT_DRAFT -> REVIEW_REQUIRED -> DONE
any -> FAILED
```

Agent conversation status is a separate state machine and MUST NOT be mapped onto `TaskStatus`:

```text
idle -> responding -> idle
responding -> waiting_user -> responding
responding -> failed -> responding
idle|failed -> archived
```

## 5. API Contract Draft

以下为产品接口草案，不保证每个草案路径均已实现（例如独立 `/nodes` 查询）。当前可调用路由以 `MO_Backend.md` 和 `routers/` 为准，不能凭本列表生成不存在的前端请求。

Backend SHOULD expose:

```text
POST /api/tasks
GET  /api/tasks
GET  /api/tasks/{task_id}
POST /api/tasks/{task_id}/rerun
DELETE /api/tasks/{task_id}
POST /api/tasks/{task_id}/plan
GET  /api/tasks/{task_id}/plan
POST /api/tasks/{task_id}/clarifications
POST /api/tasks/{task_id}/approve-plan
POST /api/tasks/{task_id}/execute
POST /api/tasks/{task_id}/replan
GET  /api/tasks/{task_id}/repo-candidates
POST /api/tasks/{task_id}/repo-candidates
GET  /api/tasks/{task_id}/events
GET  /api/tasks/{task_id}/nodes
GET  /api/tasks/{task_id}/repos
GET  /api/tasks/{task_id}/comparison
POST /api/tasks/{task_id}/comparison
GET  /api/tasks/{task_id}/evidence
GET  /api/tasks/{task_id}/reproducibility
GET  /api/tasks/{task_id}/report
POST /api/tasks/{task_id}/generate-report
POST /api/tasks/{task_id}/regenerate-report
POST /api/tasks/{task_id}/confirm-report
POST /api/tasks/{task_id}/export
POST /api/demo/seed
GET  /api/models/capabilities
POST /api/models/test

POST /api/conversations
GET  /api/conversations
GET  /api/conversations/{conversation_id}
DELETE /api/conversations/{conversation_id}
GET  /api/conversations/{conversation_id}/messages
POST /api/conversations/{conversation_id}/messages
GET  /api/conversations/{conversation_id}/events
POST /api/conversations/{conversation_id}/approvals/{approval_id}

GET  /api/tasks/{task_id}/artifacts
GET  /api/tasks/{task_id}/artifacts/{artifact_type}
```

Events SHOULD use SSE first. WebSocket is optional.

Agent tools are internal typed service contracts. They MUST NOT be exposed as an unrestricted generic HTTP tool-execution endpoint.

## 6. Definition of Done

A feature/PR is complete only if:

- It maps to one or more requirement IDs in this PRD.
- It does not bypass PlanMode for ambiguous or high-risk tasks.
- It stores evidence for important claims.
- It preserves claim labels.
- It does not hardcode model names, base URLs, or API keys in business logic.
- It validates repo URLs and command execution boundaries.
- It provides typed request/response models.
- It has at least one happy-path test or fixture.
- It does not claim reproduction success without run logs.
- It does not silently continue when user approval is required.
- New requirement IDs are used consistently in code, tests and documentation; informal IDs such as `F1` or reused IDs with unrelated meaning are not allowed.
- Agent tool calls and report/artifact versions are replayable and auditable.
- Critical research-quality gates pass before final report confirmation.

## 7. Product Scope Exclusions

- automatic paper submission
- full training or large benchmark automation
- silent dependency installation
- direct PR submission to upstream repos
- complex SaaS billing/multi-tenant permission system
- unapproved access to private repos
- final certainty claims without evidence
- arbitrary autonomous shell/computer control from Agent conversation
- direct Agent access to Repository, Adapter or secrets
- unconstrained self-modifying or self-spawning production agents

## 8. Recommended Project Context Placement

Canonical location:

```text
docs/context/MO_PRD.md
```

Root `AGENTS.md` SHOULD say:

```md
Before making code changes, read:

1. docs/context/MO_PRD.md
2. docs/context/MO_Tech.md
3. docs/context/MO_Backend.md
4. docs/context/MO_Frontend.md
5. docs/context/MO_Backend_Testing.md

Rules:
- Do not bypass PlanMode.
- Do not execute high-risk actions without approval.
- Do not write fact claims without evidence_ids.
- Do not hardcode model configuration.
- Mention the PRD requirement IDs implemented by each change.
```
