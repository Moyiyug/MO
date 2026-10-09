# MO 文档导航与维护约定

> 2026-09-21。先判断要找的是当前规范、实现事实，还是历史计划；不要按搜索命中顺序决定开发方向。

## 当前入口

| 文档 | 职责 |
|---|---|
| [根 README](../README.md)、[后端 env 示例](../.env.example)、[前端 env 示例](../apps/web/.env.example) | 安装、配置、启动、受控部署；示例注释说明生效边界 |
| [AGENTS.md](../AGENTS.md) | 协作入口、必读顺序、约束、验证与交接 |
| [MO_PRD](context/MO_PRD.md) | F/P/R 产品要求，不用实现缺陷反向降低规范 |
| [MO_Tech](context/MO_Tech.md) | 当前代码导航、架构边界与已知限制 |
| [MO_Backend](context/MO_Backend.md) | API、workflow、存储、模型/上游 adapter |
| [MO_Frontend](context/MO_Frontend.md) | 已实现双工作台、路由、状态、展示规则 |
| [MO_DevPlan](context/MO_DevPlan.md) | 当前维护待办 + 带日期的历史里程碑 |
| [MO_Backend_Testing](context/MO_Backend_Testing.md) | 测试入口、隔离、覆盖、live 授权边界 |
| [MO_Process](context/MO_Process.md) | 带日期的实现/验证记录，不复制旧通过数作当前证据 |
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

## 历史资料的使用边界

- `superpowers/specs/`、`superpowers/plans/`：原设计/实施切片；按日期和状态阅读，不自动成为新的执行授权。
- `prompt/`、`MO_Report_V2_Backend_Refactor_Prompt.md`：历史开发输入，不能作为当前 API/路由真相。
- `架构报告.md`、`MO_真实轮次不可行点与修复路线报告.md`：阶段性分析；当前实现以 context + 生产代码为准。
- [环境配置与网关核查](MO_环境配置与网关核查.md)：保留问题 ID 和最近改造证据；密钥有效性、额度、供应商可用性只代表当时检查，不推断当前状态。
- 运维/Process 中旧测试数和截图是当时证据，不是新的发布承诺。

## 同步规则

配置变更更新 env 注释、README 与相应 context；API 变更同步 schema、前端 types/API 和测试；当前行为更新对应 context，完成与验证记录追加 Process。文档与代码冲突时定位具体入口与复现，不凭旧计划整体重写；PRD 与实现冲突作为明确待办处理。

Markdown 文档已跟踪。真实 `.env`、key/token、业务数据库、索引、运行日志不应入库。现存被跟踪的 runtime 文件是历史债务；清理单独处理，勿覆盖用户未提交改动。
