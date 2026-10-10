# MO 技术上下文 — 当前实现

> 2026-09-21 按工作区代码核对。产品要求以 `MO_PRD.md` 为准；本文件描述实现及限制，不代表真实供应商/发布验收。M0–M16 已有基线，历史设计不应作为重建模块的指令。

## 1. 技术栈与可复现边界

| 层 | 当前实现 | 入口 |
|---|---|---|
| 后端 | Python 3.13、FastAPI、Pydantic/SQLModel | `apps/api/requirements.txt`、`mo_api/main.py` |
| 固定任务 | LangGraph + SQLite checkpoint | `workflows/graph.py`、`execute_graph.py` |
| 数据 | SQLite 主库、Chroma、PaperQA task 索引 | `storage/` |
| 模型 | ModelGateway + LiteLLM，角色槽/配方/供应商翻译 | `adapters/model_gateway/` |
| 上游 | gitingest、paper-qa、gpt-researcher、受控 subprocess | `adapters/` |
| 前端 | React 19、TypeScript、Vite 8、React Router 7 | `apps/web/package.json`、`src/app` |
| 状态/展示 | TanStack Query、Zustand、Tailwind 4、Radix、React Flow、安全 Markdown | `src/api`、`stores`、`components`、`features` |
| 展示特效 | Welcome 路由独立加载 Three/R3F；工作台不用常驻 WebGL | `features/welcome` |

Python requirements 多数未锁版本，历史 FastAPI/LangGraph 小版本不应作为当前安装保证。前端有 package-lock，安装用 `npm ci`；推荐 Node 24/npm 11，当前 Vite engine 为 `^20.19.0 || >=22.12.0`。无正式容器化/多租户部署基线。安装、启动、受控部署见根 README。

## 2. 结构与代码导航

以下后端路径相对 `apps/api/mo_api/`，前端路径相对 `apps/web/src/`。

| 能力 | 当前入口 | 修改边界 |
|---|---|---|
| 配置/启动 | `config.py`、`main.py` | 根 env、路径解析、CORS、建表/有限升级、startup reconciliation |
| Task/Plan | `routers/tasks.py`、`routers/plans.py`、相关 services | schema → service → repository，状态迁移/审批不得旁路 |
| Discovery | `workflows/nodes/repo_discovery.py`、`repo_discovery_brief.py`、`repo_discovery_structure.py` | Brief、GitHub 解析、去镜像、结构过滤、重排、合并选择 |
| ModelGateway | `profiles.py`、`recipes.py`、`vendor.py`、`gateway.py` | 配置/预算/供应商字段各司其职，业务只传 recipe ID |
| Execute | `services/execution_service.py`、`workflows/execute_graph.py` | lease、interrupt、checkpoint、replan、幂等 |
| 仓库摄取 v2 | `services/repo_ingest_service.py`、`storage/repo_ingest_repository.py`、`workflows/nodes/repo_ingest.py` | 快照、分块身份、发布列、分层选择；默认仍是 full 且 inflight 1 |
| Agent | `services/conversation_service.py`、`agents/`、`services/agent_research_facade.py` | 持久会话/turn/tools/approvals/events；工具只调 service facade |
| 研究产物/报告 | `services/artifact_*`、`report_v3_*`、`reader_report_*`、`report_*support*`、`report_recovery_service.py` | typed artifact、支持目录/预检、质量、版本、恢复批准与显式 execute |
| 前端路由 | `app/router.tsx`、`routePaths.ts`、`layouts/`、`routes/` | 集中路径、薄路由、独立 Agent/Task 边界 |
| 前端业务 | `features/{agent,tasks,plan,workflow,research-artifacts,evidence,comparison,report,settings,welcome}` | API 真相，不以动画/本地状态推进审批 |

详细 API/存储见 `MO_Backend.md`；路由表唯一维护于 `MO_Frontend.md`。

## 3. 两条产品路径共享能力

```text
Agent UI → Conversation API/SSE → Skill/Typed Tool Runtime ─┐
                                                          ├→ Domain Services
Task UI  → Task/Plan/Workflow API/SSE → LangGraph ───────────┘
                                                               ↓
                        Evidence / ResearchArtifact / ReportSnapshot
                                                               ↓
                            Repository / ModelGateway / Adapter
```

- Agent 的会话状态不映射为 TaskStatus；Agent 创建任务仍从 PLANNING 开始。
- Agent tool 不直接访问 Repository/Adapter/shell；高风险副作用先审批并持久化审计。
- Task lease、pending interrupt、event sequence、checkpoint 是持久真相；进程 registry 只做缓存。
- Replan 在节点边界暂停，批准新计划后恢复；完成节点和已完成付费阶段按幂等边界复用。
- 服务端资源由 TanStack Query 管理；Zustand 只存 UI 草稿、选择、drawer、motion preference。

## 4. 最近的网关与发现实现

### 模型

生产调用链为 recipe → role → profile → vendor request。四个 `MODEL_ROLE_*` 只填 profile ID，名片来自 `apps/api/model_profiles.json`。JSON 历史 `default_routes` 在运行时被角色派生映射替代，修改它不会改变绑定。

- thinking：深度 turn、研究综合、报告编辑；fast：发现/分类、普通 turn、大纲/章节/grounding/pedagogy。
- `complete_recipe` / `complete_recipe_with_tools` 是业务入口；`select(need_*)` 和低层 complete 保留兼容/测试用途，不向新生产代码扩散。
- 全局短超时 30 秒，长配方独立 120 秒；重试默认 2 次，不是整份报告调用总预算。
- 报告章节并发默认 3（1–8），大纲总尝试默认 3（1–3）。
- `GET /models/capabilities` 只回显配置与 key 是否非空，不验证供应商；`POST /models/test` 会真实调用。
- PaperQA 与 gpt-researcher 不经 recipe transport，但模型从角色解析；前者 embedding 为 DashScope REST。仓库 Chroma 仍使用默认 embedding，不受该角色控制。

### 仓库发现

Plan 图为 `task_intake → repo_discovery → plan_builder → approval_gate`。Discovery 从用户点名、Brief 模型召回和最多 3 条补漏查询产生候选；GitHub 解析后去重/去镜像/结构过滤，模型 keep/drop 重排，然后合并种子、保留选中项。整个发现阶段不克隆。

`repo_urls` 种子豁免自动星数和结构过滤；普通自动候选默认最低 200 stars。RAG 主题有内置静态候选，即使自动发现关闭也可能出现，不应把其数值当实时 GitHub 证据。填写种子不关闭搜索，`allow_web_search` 也不控制该发现分支。失败降级详见后端规范。

## 5. 报告与证据

六类产物是 ResearchBrief、ResearchLandscape、EvidenceMap、MethodAssessment、ExperimentPlan、DecisionMemo。artifact/snapshot 追加版本，Markdown/legacy Report 单向渲染，不回写领域事实。

读者流水线：研究包 → 大纲 → 章节证据包 → 章节叙事 → grounding/pedagogy → constrained editor → deterministic gate → snapshot。完成阶段按输入指纹持久化；不明确的中断付费操作进入人工复查，不能盲目重调。GET report/progress/version/evidence-index 只读。

非 pending 关键 claim 必须关联 evidence；模型推断不能冒充 fact；无 run log 不能声称复现成功。critical gate 不被总分覆盖；诚实且边界清楚的 insufficient 可确认，兼容 fallback draft 不可确认。

## 6. 配置与部署的已知边界

| 事项 | 代码事实 / 后续约束 |
|---|---|
| env 加载 | main 加载根 `.env`，进程变量优先；直接实例化 Settings 的 env_file 相对 CWD，脚本应从根执行或显式传配置 |
| 路径 | get_settings 将 `./` 和 `sqlite:///./` 相对根解析；各存储路径独立，不随 RUNTIME_DIR 自动移动 |
| 预留字段 | `APP_ENV`/`API_BASE_URL` 不控制认证/监听；`DEFAULT_ALLOW_*` 与 `WEB_SEARCH_RETRIEVER` 尚无业务消费者 |
| 任务权限 | TaskPermissions + 请求 payload，前端另有 DEFAULT_PERMISSIONS；不能用未接线 env 充当安全开关 |
| Demo | startup seed + Discovery fixture，不是全局网络/模型 mock |
| 安全边界 | 当前无内置登录/多租户隔离，使用本地或受控单用户部署，CORS 不是认证 |
| 数据演进 | Alembic 基线 `0001_baseline`。新库由迁移建表；旧库首次启动就地升级后 stamp。`DB_AUTO_UPGRADE` 默认 true；false 且落后则拒绝启动。之后改表走新迁移，不再往 `db.py` 加 `ALTER TABLE`。代码、主库、checkpoint、索引仍需成套备份 |
| Git 清洁 | runtime 不应跟踪，但已有历史 WAL/SHM/调试文件；清理需独立范围，不覆盖用户改动 |

## 7. 协作 DoD

按 AGENTS.md 先读上下文与 PRD，冻结当前小切片的契约。模型、上游默认 mock；高风险审批、重启幂等、SSE 续传、证据门禁需保留分层覆盖。改配置同步示例/README/上下文，改 API 同步前端类型与调用；测试具体命令以 `MO_Backend_Testing.md` 为准。

上游作为可替换 adapter，产出转 MO schema/EvidenceItem；版本和许可证单独核对，不直接深改或向上游提 PR。`external/` 是可选参考，不是应用运行时路径。
