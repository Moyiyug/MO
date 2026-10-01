# 2026-09-28 报告生成失败复核与修复设计

> 状态：调查及开发计划，未实施产品修复。调查代码基线为独立工作树 `D:/MyProject/MO-worktrees/smoke-framework-remediation`，分支 `feat/smoke-framework-remediation`，提交 `e432b6d46f91`。本文件保存在主工作区；两处代码不能混为同一版本。

实施入口：[报告生成闭环修复开发计划](../superpowers/plans/2026-09-28-report-generation-closure-repair.md)。前置背景是 [09-26 R2 方案](../superpowers/plans/2026-09-26-smoke-framework-remediation.md)；本调查核对的是其后实际实现暴露的问题。

## 1. 调查输入与证据边界

主输入是 Grok 的[方法比较章三次失败调查](D:/MyProject/MO-worktrees/smoke-framework-remediation/docs/maintenance/2026-09-27-method-comparison-report-failure.md)，辅助材料是[09-27 离线验收记录](D:/MyProject/MO-worktrees/smoke-framework-remediation/docs/maintenance/2026-09-27-three-repo-remediation-acceptance.md)和该工作树的问题账本。源码位置以下均相对此工作树，行号对应上述提交，以符号为长期定位依据。

本轮实际执行：

- 读取两个工作区状态、提交差异和六份 context 的现有内容/差异；没有合并、提交、回滚或清理运行时文件。
- 以 SQLite `mode=ro` 和 `PRAGMA query_only=ON` 查询任务 `5b82785d9da24ee98a3b4ca4176ec6c9`；通过生产 `ReportContextService → freeze_research_contract → build_support_catalog → compile_chapter_support → build_section_packet → project_anchor_catalog` 离线投影。查询前后 `mo.db*` 文件大小和修改时间一致。
- 对现有章节写作器、传输回调和局部修订函数执行离线探针，最终 6 个断言通过，全部模型响应来自 fake；这是故障机制验证，不能称为产品修复通过。
- 未执行 pytest 全量、前端构建、真实模型、任务恢复、审批、服务重启或烟测。原调查提及的嵌入 404 原始日志全文本轮未取得，不能确定具体供应商端点/模型配置根因。
- 扩展探针首次导入现有测试辅助模块时，LiteLLM 尝试拉取公开价格表，被网络权限阻止；随后设置进程级 `LITELLM_LOCAL_MODEL_COST_MAP=True`，修正探针目标位置后重跑成功。没有付费模型请求。不得把首次运行写成完全未尝试联网。

本地复核输出（不入库、不作为产品状态源）：

- [只读投影结果](../../output/2026-09-28-report-investigation/readonly-projection.json)
- [离线探针结果](../../output/2026-09-28-report-investigation/offline-probes.json)

## 2. 已重新核实的现场

| 项目 | 09-28 只读结果 |
|---|---|
| 状态/模板 | `WAITING_USER_APPROVAL` / `method_selection` |
| 仓库 | Keras、Detectron2、`apple-aiml-research/ml-cvnets` |
| 报告快照 | 0 |
| 证据 | 134：repo_file 58、model_inference 72、web 4；没有 run_log |
| 六类产物 | 最新均版本 3；方法评估有 3 个 methods、0 个 claims |
| 支持目录 | source_observation 134、proposal 2、constraint 10；claim/gap 均为 0 |
| 预检 | `bounded`，issue_codes 为空 |
| 写作结果 | 前三章各 completed 3 次；方法比较 needs_review 3 次 |
| 调用预约 | response_recorded 17，unknown 3 |
| 传输账本 | 23 条全部 response_recorded |
| 恢复边界 | GENERATION_INTERNAL_ERROR 3 次，共用 1 个清单指纹 |
| 两张操作表 | research_generation_operations 为 needs_review 3 条；report_generation_operations 仍 running 3 条 |

逐章投影：

| 章 | 支持/锚点数 | 实际缺口 |
|---|---:|---|
| conclusion | 8 | answer 为 0，只剩 scope；生成草稿不证明回答了研究问题 |
| problem_framing | 10 | 仅 scope 要求，研究问题没有独立可写性责任 |
| research_landscape | 134 | 大量来源摘录不等于方法族及关系覆盖 |
| method_comparison | 0 | compare 与 selection 两项均为 0 |
| gaps_and_contradictions | 0 | 无 run_log、仍有 unresolved_question，却没有可引用 gap |
| experiment_plan | 136 | 2 条 proposal 加来源归属；不等于数据/指标/基线/变量均有支持 |
| decision_path | 1 | answer 为 0，只有 proposal |
| limitations_and_references | 134 | 来源列表不能替代明确的实验与资料边界 |

因此本次首个实际停点是报告写作，仓库摄取不是该停点的直接原因。后续章节、确认和导出尚未走到，不能宣称它们已经正常。

## 3. 对 Grok 结论的核对与修正

### 3.1 已证实的主链

```mermaid
flowchart TD
  A[比较矩阵与 RepoCard] --> B[MethodAssessment.methods 有内容]
  B --> C[artifact builder 未生成 owner claims]
  C --> D[V2 catalog 不投影 methods]
  D --> E[compare 与 selection 无支持]
  E --> F[预检仍返回 bounded]
  F --> G[向模型发送空锚点目录]
  G --> H[写作失败且安全诊断丢失]
  H --> I[预约 unknown / 恢复 INTERNAL_ERROR]
  I --> J[执行摘要时间戳改变输入身份]
  J --> K[新 operation 再写大纲和已完成章节]
```

`artifact_builders._build_method_assessment`（480–512）只生成载荷；`_candidate`（300–309）没有填 claims。`report_support_catalog.build_support_catalog` 只遍历顶层 claims，额外处理 proposal/gap/constraint，却不处理方法评估的比较单元。增强器还禁止修改 claim ID 集合，因此不能指望模型增强自动补上原本不存在的 claims。

`report_chapter_support` 的 selection 要求没有生产者；空 assertion 返回 bounded；总预检不检查每个必需章是否有可写材料。`reader_report_pipeline._generate_for_operation`（1865–1883）只拦 invalid/waiting_user。这是确定性输入契约错误，增加 timeout、tokens 或重试不能补上目录。

### 3.2 原调查中需要收窄的说法

1. **“每章只有一轮本地重试”不成立。** `reader_report_llm.write_one` 分别使用 empty/schema/output_limit 三个布尔量，绑定修复还可以再次进入完整写作。离线注入 empty → output_limit → schema → valid，实际发出 4 次 fake 调用。现场每次两条传输只描述那次运行，不能证明全路径预算上限，也不能据此反推具体模型错误。
2. **response_recorded 不等于保存了有效正文。** 网关在拿到供应商响应后、正文抽取/非空/JSON 校验前记录此状态。因此可证明收到响应，不能证明正文非空或排除空内容/短截断。具体失败字段、finish_reason 未保存，无法还原；约 2 秒的耗时不是失败分类证据。
3. **问题不止“有 methods、没有 claims”。** 比较中的证据作用域、批准对象覆盖、同轴比较与条件选型都需显式建模。把所有 methods 文本或所有 source claims 直接升级为 assertion 会违反 R-003。
4. **下一章零锚点是已复现输入问题，下一章一定报同一异常是预测。** 应把它纳入离线测试，不能写成现场已发生。

## 4. 结构性问题与新增发现

| ID | 模块与定位 | 事实及修复责任 | 证据深度 |
|---|---|---|---|
| RPT-001、RPT-004 | `report_chapter_support`、pipeline preflight | 零支持仍付费；bounded 缺少“为何可写”的条件 | 源码+真实数据投影 |
| RPT-002、RPT-003 | `artifact_builders`、catalog、requirement | 比较数据到 owner claim 再到选型要求的链路未贯通 | 源码+真实数据投影 |
| RPT-005、RPT-007 | llm → batch → pipeline → recovery | 已有 model_failure_kind/schema location，包装后丢失 request_state；批准逻辑仅按两个 code 判断未知费用 | 源码+账本+探针 |
| RPT-006 | `report_context.source_fingerprint` 44–92 | seed 的 created_at/updated_at 进入研究身份；仅改 1 秒即改变指纹，导致 artifact/operation/大纲/章节全部失去复用 | 源码+真实 context 变形探针 |
| RPT-008 | `execution_service._stream_graph` 1233–1259 | 任意普通更新都发布 completed；需以持久中断与快照判定 report_writer 是否完成 | 源码；现场事件顺序引用原调查 |
| RPT-009 | orchestration / generation operation repository | 外层 research operation 收尾，内层 report operation 未收尾 | 源码+当前库 |
| RPT-010 | EvidenceMap builder / gap catalog | 仅当所有 evidence 都为空才生成 coverage_gap，漏掉“有文献但无运行日志”等具体缺口 | 源码+真实数据投影 |
| RPT-011 | GPTResearcher adapter / paper node | 只配置 FAST/SMART/STRATEGIC LLM，不能据此推断 embedding 被正确绑定；部分失败状态仍需单独表达 | MO 源码；404 现场根因未独立复核 |
| RPT-012 | `report_generation_failure`、`report_stage_identity` | `classify_generation_failure`、`classify_model_exchange`、`stage_identity` 仅定义/测试，无生产调用；新增模块的测试通过不证明入口已接入 | 全生产源码调用检索 |
| RPT-013 | `report_recovery_service.decide`、tables、budget | approved_budget 仅校验非空、进入请求哈希，未保存可用额度；max_transport_attempts/max_wall_seconds 未被实际发送闸门消费，logical 上限仍来自 pipeline 配置 | 全生产源码与持久 schema |
| RPT-014 | gateway `_note_transport` 210–220 | observer 存在即 return，跳过 before_transport；ledger 只记数，不原子检查批准上限 | 源码+离线探针 |
| RPT-015 | `report_sentence_revision`、pipeline `_write_sections` | apply_section_revision 无生产调用；函数写回 lead/paragraphs 却不更新 bindings；探针替换 support 后 bindings 原封不动 | 调用检索+6断言探针 |
| RPT-016 | `scripts/smoke_live_image_framework.py` | 工作树入口有授权仍 return 2；只有 evaluate/status，没有 live driver。主工作区旧脚本有 driver，但无新持久会话完整接线 | 两处脚本全文核对 |
| RPT-017 | fake/fixture 与验收 | 恢复集成替换 generate_for_workflow，JSON 回放只测 parser，章节覆盖使用手工 catalog；没有捕获真实 artifact→packet→prompt 的空目录 | 测试源码，未重跑全套 |

### 4.1 更早的缺口仍需纳入后续验收

- `SMOKE-CROSS-LANG` 仍 strict xfail。来源词面不重合不能直接证明中文转述不受支持；也不能删除语义校验来放过夸大句。
- `SMOKE-RUN-LOG-GAP` 仍 open，本次真实数据证实确无 run_log；必须生成特定缺口并限制实验结论。
- `problem_framing` 的新检查只在全部 catalog 文本都像执行限制时才失败；真实目录有其他来源就不触发。其要求表仍只有 scope，不能视为完整修复。
- 现有三仓 fixture 把 CVNets 写成 `facebookresearch/CVNets`，与真实任务的 `apple-aiml-research/ml-cvnets` 不同。它可用于虚构集合测试，但不能标成现场忠实回放。
- 新增局部修订函数以整段匹配第一条 binding，无法保存多句、多用途对应关系；在接入生产前要修正粒度。

这些问题具有共同的结构原因：**生产者、投影器、校验器、持久状态与测试分别演进，缺少贯穿真实入口的契约检查。** 保留现有架构可以修复；目前证据不足以支持推倒整个报告系统。

## 5. 修复路线选择

| 路线 | 收益 | 限制/判断 |
|---|---|---|
| A：修通 artifact→support→写作与恢复账本（推荐） | 维持既有版本/证据/审批架构，能消除确定性空输入和重复付费根因 | 需要跨模块契约与生产链测试，按开发计划切片 |
| B：让 V2 临时直接读取 methods 载荷 | 容易让方法比较出现锚点 | 增加 claims/载荷两条断言来源，身份、证据粒度和历史兼容更复杂；本轮不采用 |
| C：切 legacy、放松绑定或增加重试 | 可改变表面停点 | 不能验收 v2，不解决付费/恢复/诊断；不作为修复方案 |

采用 A。事实仍由版本化 artifact/claim 持有；catalog 只投影。比较 claim 绑定具体仓库、比较轴、证据和静态/运行语义；没有证据的判断落成 gap/pending。每个必需章节在付费前得到 write / bounded_gap / block 的明确判定；有限报告必须有真实冻结 gap 可讲，禁止空包写作。

调用记录区分“是否发出/是否收到响应”和“正文是否有效”；统一安全失败对象跨层传递。付费许可独立于缓存键持久化，恢复消耗同一授权下的剩余额度；改时间戳、prompt 版本或清单指纹不能创造新授权。两张操作表与快照状态通过现有服务事务收尾，GET 只读。

## 6. 与已有开发的关系

09-26 R2 继续作为总体范围与 PRD 边界；09-27 提交是本计划实施起点。保留已完成的共享数值抽取、V2 不回退 V1、当前候选门禁、执行上下文生命周期、摄取覆盖和持久 smoke session。

新计划是**增量修复与接线补全**：补 T1/T2 产物及逐章语义、重开 T3 原子修订生产接线、T5/T6 故障/授权/身份闭环，补 T9A 实际 live driver，重新验收 T10。原离线通过数不撤销，但不能扩大为对应生产问题已解决。摄取性能专项仍归原计划；嵌入 404 作为相邻独立切片，若资料覆盖依赖它才阻塞 live 验收。

## 7. 本轮结论

报告生成失败有确定的框架原因，不能仅归因于模型“不按格式回答”。优先级是：阻止空输入付费 → 补足比较/缺口内容 → 统一故障与预算 → 稳定恢复身份 → 修正操作/事件 → 接通原子修订和真实烟测。最终通过须有真实 v2 三仓报告、一次安全恢复、质量/证据检查及授权后的确认导出记录。

以上尚是修复设计。当前任务保持等待、快照仍为 0。
