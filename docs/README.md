# MO 文档导航与维护约定

> 2026-10-21 更新。先判断要找的是当前规范、实现事实，还是历史计划，不要按搜索命中的顺序决定开发方向。编码智能体的入口是 [AGENTS.md](../AGENTS.md) → [MO_Tech](context/MO_Tech.md)。

## 当前入口

| 文档 | 职责 |
|---|---|
| [根 README](../README.md)、[后端 env 示例](../.env.example)、[前端 env 示例](../apps/web/.env.example) | 安装、配置、启动、受控部署；示例注释说明生效边界 |
| [产品功能清单](product/features.md) | **当前全部用户功能**：入口、接口、开关默认值、状态与已知限制（2026-10-29 按代码整理） |
| [AGENTS.md](../AGENTS.md)（[CLAUDE.md](../CLAUDE.md) 引用它） | 智能体协作入口：必读顺序、铁律、约定、本地运行与测试、存量失败、交接 |
| [待办清单](MO_待办清单.md) | 当前未完成与未修复事项（唯一维护处） |
| [MO_PRD](context/MO_PRD.md) | F/P/R 产品要求，不用实现缺陷反向降低规范 |
| [MO_Tech](context/MO_Tech.md) | **当前架构总览**：主流程、目录地图、关键表、开关、缓存前缀与计划生成幂等规则、常见坑 |
| [MO_Backend](context/MO_Backend.md) | API（含笔记本、API Key、计划生成状态）、workflow、存储、报告细则、模型/上游 adapter |
| [MO_Frontend](context/MO_Frontend.md) | 路由、M3 视觉规范、笔记本与任务工作台、状态与展示规则 |
| [MO_Repro](context/MO_Repro.md) | 本地复现实验的来源、计划审批、执行证据、环境修订、历史恢复与支持边界（2026-11-11 核对） |
| [MO_DevPlan](context/MO_DevPlan.md) | 带日期的历史里程碑（当前待办见待办清单） |
| [MO_Backend_Testing](context/MO_Backend_Testing.md) | 测试入口、隔离、覆盖、live 授权边界 |
| [MO_Process](context/MO_Process.md) | 带日期的实现和验证记录，只记到 2026-10-17，之后看 git log；不要拿旧通过数当作当前证据 |
| [MO_BUGS](context/MO_BUGS.md) | 历史缺陷与新核对项；修复状态需按代码/验证重新判断 |
| [操作指南](MO_操作指南.md) | 使用流程与排障，配置表仅链接回 README/env |
| [发布运维](operations/MO_RELEASE_REMEDIATION_RUNBOOK.md) | 受控发布、备份、恢复、真实验收与签字 |
| [测试审计](maintenance/2026-09-21-test-suite-audit.md) | 冗余清单、保留理由、落地对照与验证范围 |
| [2026-09-24 真实任务页面卡死](maintenance/2026-09-24-live-task-ingest-ui-hang.md) | 初次只读调查；原因以后续 SSE/连接池复核为准 |
| [2026-09-24 摄取并发状态](maintenance/2026-09-24-repo-ingest-concurrent-state-investigation.md) | 固定边与摄取自跳转并行写入 `evidence_items` 的调查 |
| [2026-09-25 三仓烟测](maintenance/2026-09-25-live-three-repo-smoke-investigation.md) | TensorFlow/PyTorch/Keras 那次未通过烟测的当时记录 |
| [2026-09-25 小仓库报告恢复](maintenance/2026-09-25-small-repo-report-recovery-investigation.md) | Keras/Detectron2/CVNets 报告恢复与支持缺口的当时记录 |
| [2026-10-01 图像框架真实烟测失败](maintenance/2026-10-01-live-image-framework-smoke-failure.md) | 合并后的真实三仓任务在八章写完后被 v2 句子种类检查拒绝，快照为 0；只读库与离线重放 |
| [2026-10-09 架构设计问题与重构设计](maintenance/2026-10-09-architecture-design-review-and-refactor-plan.md) | 18 项架构问题（ARCH-001～018）的证据、根因与商用级重构设计、P0～P3 路线和适合本地实施的切片；设计未实施 |

## 调研参考

- [2026-10-21 智能体产品与架构调研参考](research/2026-10-21-agent-product-architecture-reference.md)：对话中的架构审查、会议材料启发和开源项目调研汇总。**仅作调研参考，不作为开发内容、实施计划或执行授权。** 其中静态发现、设计建议和效果指标均需在未来使用前重新核对。

## 本轮已实现的设计

- [关注视角设计契约](maintenance/2026-10-21-notebook-lens-design.md)与[九项开发任务](maintenance/refactor-tasks/LENS-INDEX.md)：已在分支 `codex/notebook-focus-lens` 实现。范围仍只是三档关注视角、创建默认、运行快照和本地验收。脱敏结果见 [验收说明](maintenance/2026-10-22-notebook-lens-acceptance.md)。

## 历史资料的使用边界

- `superpowers/specs/`、`superpowers/plans/`：原设计/实施切片；按日期和状态阅读，不自动成为新的执行授权。
- `prompt/`、`MO_Report_V2_Backend_Refactor_Prompt.md`：历史开发输入，不能作为当前 API/路由真相。
- `架构报告.md`、`MO_真实轮次不可行点与修复路线报告.md`：阶段性分析；当前实现以 context + 生产代码为准。
- [环境配置与网关核查](MO_环境配置与网关核查.md)：保留问题 ID 和最近改造证据；密钥有效性、额度、供应商可用性只代表当时检查，不推断当前状态。
- 运维/Process 中旧测试数和截图是当时证据，不是新的发布承诺。

## 同步规则

配置变更更新 env 注释、README 与相应 context；API 变更同步 schema、前端 types/API 和测试；当前行为更新对应 context，完成与验证记录追加 Process。文档与代码冲突时定位具体入口与复现，不凭旧计划整体重写；PRD 与实现冲突作为明确待办处理。

Markdown 文档已入库。真实 `.env`、key/token、业务数据库、索引、`runtime/`（含 `runtime/secrets/`）、运行日志都不入库；`runtime/` 下只跟踪 `.gitkeep`。不要覆盖用户未提交的改动。
