# Smoke remediation plan ownership

日期：2026-09-26。基线提交 `07b8542`。本文件只记录本轮整改与两份历史计划的归属，不改写那些计划的设计和勾选历史。

执行入口是 [2026-09-26 smoke framework remediation](../../superpowers/plans/2026-09-26-smoke-framework-remediation.md)。问题状态在 [issues.json](issues.json)。调查原文保持调查身份。下一片是 [2026-09-28 报告生成闭环修复](../../superpowers/plans/2026-09-28-report-generation-closure-repair.md)。

## 报告支持 V2 计划（2026-09-23）

| 旧任务 | 本轮归属 | 基线 `07b8542` 上的处置 |
|---|---|---|
| T1–T3 契约、目录、预检 | T0 / T1 | 已有 ResearchContract、SupportCatalog、`compile_chapter_support`。不从零重建。研究内容与支持用途尚未分开。 |
| T4–T6 双 builder、数值、修订、确认 | T1–T4、T10A | V1/V2 packet 都在。V2 数值列表仍为空。没有正文/绑定原子修订，也没有当前候选发布门禁。 |
| T7–T9 缓存、预算、恢复、前端契约 | T5 / T6 / T9A | 已有 operation 绑定、reservation 和恢复服务。transport 与阶段身份尚未合成一条账本。 |
| T10 三态与默认切换 | T10A 测三态；默认切换不在本轮 | 代码默认和示例仍是 legacy。不删除 shadow。 |

## 摄取优化计划（2026-09-22）R01–R14

状态只表示 `07b8542` 上能否看到对应代码，不表示本轮已验收。`verified` 留给 T7A 的实际回归。

| 编号 | 本轮处置 | 基线状态 |
|---|---|---|
| R01 体积契约 | T7B 只在故障直接涉及时复查 | implemented：`validate_max_content_bytes` 已在 worker 契约中。verified 未在本切片重跑。 |
| R02 背压与 digest | 不扩展进 T7 关键路径 | gap：本轮不实现容量调度。 |
| R03 失权后继续计算 | 旧计划保留 | gap：本轮不改停止粒度。 |
| R04 needs_review 后的新模型调用 | 旧计划保留 | gap：本轮不改并发建卡。 |
| R05 URL 别名 | T7A 健康检查对照 | implemented：已有别名折叠测试。verified 留给 T7A。 |
| R06 无发布记录静默 legacy | T7B 发布指针 | implemented 与 gap 并存：发布指针存在，坏索引仍可能被当成可查询。 |
| R07 分层选择偏 docs | 旧计划 D5 | out_of_scope：tiered 不进入本轮。 |
| R08 计算预算语义 | 旧计划保留 | out_of_scope：不改性能预算模型。 |
| R09 选择结果未驱动执行 | 旧计划保留 | out_of_scope。 |
| R10 阶段指标 | T7B 子阶段记账只覆盖本次三仓矛盾 | gap：index/card/publish 与 ingest/select/split/embed 的完成语义仍不一致。 |
| R11 基准未走生产路径 | 旧计划 D4 性能部分 | out_of_scope：性能 A/B 不进入本轮。 |
| R12 失败仓重复获取 | T7B 的安全错误与 deadline | gap：安全阶段、退出原因和克隆剩余预算尚未收口。 |
| R13 错误输出与 worker 环境 | T7B 公开错误 | gap：本切片未重跑 worker 失败注入。 |
| R14 重复快照与残留候选 | 旧计划保留 | out_of_scope。 |

D5/D7/D8/D9（tiered/hybrid/FTS、渐进索引、并发调优）继续由 2026-09-22 计划维护。

## T7B 2026-09-27

- 批准集合缺仓时比较返回 `needs_replan`，不再用“仓库不足 2 个”跳过。只批准一个仓库时仍跳过。
- 克隆截止时间取 worker 超时和可选批准秒数里更小的一个。索引批准秒数不占用克隆额度。
- 已发布的 index/card/publish 不会把仍是 pending 的早期子阶段改写成 completed。可见投影把它们标成 folded。
- 查询坏索引返回 `REPO_INDEX_DAMAGED`，不把异常当成修复，也不删除集合。
- 执行图仍是摄取结束后才进入一次代码理解。大仓容量没有重跑。

## T10B 2026-09-27

- 离线验收覆盖缺仓不跳过比较、零来源文献缺口，以及进度对这三项的只读展示。
- 真实 Keras/Detectron2/CVNets、批准后的恢复，以及大仓容量都没有跑。
- `SMOKE-CROSS-LANG` 仍是活动缺陷。`SMOKE-RUN-LOG-GAP` 仍只是缺口章里的 gap 假设。任务 b56 只读，没有正式恢复。

## 未接线实验

`section_sentence_repair.v1.md` 不在 `07b8542`。本轮不把工作区里未跟踪的实验提示词带进来。T3 若需要局部修订，只接 `apply_section_revision` 一条路径。

## 工期核销

T0 复用了已有校验器、支持解析、严格 JSON 解析、operation 模式绑定和缺失绑定拒绝。新增的是脱敏回放，不是另一套产品门禁。仍开放的项留在 issues.json，由 T1–T7B 实现。不把历史“72 条身份问题”当成当前待修数量。

## 2026-09-28 下一片

上面的 2026-09-26 链接指向本工作树的 `docs/superpowers/plans/2026-09-26-smoke-framework-remediation.md`。下一片执行入口是 [2026-09-28 报告生成闭环修复](../../superpowers/plans/2026-09-28-report-generation-closure-repair.md)。S0 只冻结失败样本和生产 builder 测试基座，不表示 RPT-001–017 已修复。
