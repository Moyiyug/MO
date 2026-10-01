# 三仓整改方案 R2：审查处理与测试替身清单

日期：2026-09-26。对应 [框架调查 R2](2026-09-26-smoke-structural-root-cause-analysis.md) 与 [开发计划 R2](../superpowers/plans/2026-09-26-smoke-framework-remediation.md)。本次仅只读核对源码、模式配置单项、指定安全日志和测试 AST，并修订文档；没有打开业务库、执行 pytest/build 或修改产品代码。

## 1. 审查处理结论

接受双 builder 断点、三态遗漏、关键文件遗漏、测试替身覆盖不足、旧基线假绿、任务依赖、文档治理、门禁及提交边界问题。以下几处保留精确边界：

- 代码默认 legacy 与本机 env=v2 是合法的覆盖关系，问题是文档与注释没有讲清默认/有效设置/operation 绑定三者，不是两者必须改成同值。
- 109→67→37→33 的变化不能全归因于重复计数或别名碰撞：历史身份解析问题和后续 7 个位置双份来源范围告警分开记录。历史计数沿用原调查轮只读结果，本次未刷新数据库。
- `MO_Process` 的旧表已经位于“历史快照”下；本次加就近的当前状态提示、将“当前/下一步”明确为当时表述，保留历史而不回写为某年某日已完成。
- `_PassValidator` 不是所有场景都应删除。编排/缓存/事务测试可隔离内容质量；质量与发布验收必须另走真实 validator，并明确两类证据边界。
- `tsc -b` 是诊断性类型检查，不能替代 Vite build。受限环境构建被阻塞仍需记录未完成门禁。

## 2. G1–G8 与 P1–P11 的落点

| 编号 | 已落实的方案修订 | 执行与验证落点 |
|---|---|---|
| G1 | 明确 V1 `_numeric_observations` 与 V2 恒空的断点、各模式 packet 权威 | T1 禁 V2 缺包回落；T2 共享既有提取函数，同来源差异测试 |
| G2 | AST 盘点直接点、默认工厂、间接消费者和继承替身，见 §3 | T0 建清单→T3/T4 补真实内容修复/门禁→T10 核对实际 node |
| G3 | legacy/shadow/v2、默认/本机覆盖/持久绑定与 schema 版本分开 | 计划 §1.2；三态全量测试，shadow 无额外调用/无 V2 快照 |
| G4 | 八章逐一绑定负责任务和正反例；gaps 的历史未重写不代表不验收 | 计划 §1.3、T2，fixture manifest 的八章覆盖 |
| G5 | 定义问题主表、fixture manifest、JSONL、session 投影和对账续记 | 计划 §4.3，T0/T5/T9A/T10 分工 |
| G6 | 当前基线与历史快照就近澄清，废止历史“继续重建 M16”的当前解释 | Process 顶部当前状态提示与历史表旁注 |
| G7 | 09-26 作为本轮唯一整合入口，旧计划重叠接管/专项保留矩阵 | 计划 §1.1；旧计划文首链接；T0 plan-ownership 核销 |
| G8 | E1–E8 标明直接读取、历史引用、聚焦核对及未复核范围 | 调查 §1.2；本次 E6 全文 7 行，E5 不刷新，E7 非终态独立证据 |
| P1 | 实施记录进 Process/日期化验收；调查保留原身份，仅日期化勘误 | T0 与 T10 口径一致 |
| P2 | 补 reader_report_evidence、report_research_contract、report_v3_regeneration、report_regeneration_plan，另补实际依赖闭包文件 | 计划文件表及 T1–T4；三生成入口联测 |
| P3 | 唯一数值事实模型 AllowedNumericObservation；不建 report_numeric_support 生产模块或 NumericSupport 事实副本 | T2 复用现有函数；NumericSupportBinding 只存引用/用途 |
| P4 | T7/T8/T9/T10 拆 A/B，健康前置与新治理分开 | T10A 报告闭环、T10B 完整整改；发现真实故障立即提升 P0 |
| P5 | 身份历史问题归 fixed_regression，当前缺陷归 active_failure，假设单列 | T0 非空与敏感性证明；T1 不再以旧“72”作当前修复计数 |
| P6 | 三态均完整后端收集/运行，V2 不再只跑两个文件 | 计划 §4.1；默认隔离测试和有效模式断言防 fixture 强制 legacy |
| P7 | 具体 pathspec/逐 hunk 白名单，暂存用户内容识别，禁止宽范围 add/commit | 计划 §4.4；runtime/output/.env 即使被跟踪仍排除 |
| P8 | 每可交付切片 RED→GREEN→反向→全量；记录实际计数与 node IDs | §4.1，manifest 对照，目标 skip/xfail 不得算通过 |
| P9 | 每次独占 basetemp/TEMP/TMP，固定工作区 output 根；build 阻塞与 typecheck 分开 | §4.1–§4.2；不改变安全限制、不下载工具 |
| P10 | 22–34 日准确折算 4.4–6.8 周；缓冲后约 27–44 日，旧计划工作不重复相加 | T0 核销后重估，风险/外部等待另记 |
| P11 | 统一总体 F-001–F-012/F-015/F-018–F-020、P-003/P-007、R-001–R-004 | Global、T9/T10、Process 同步；各子任务仍保留自身较小映射 |

所有“已落实”指文档修订，未声称对应代码已开发或测试通过。默认切换不纳入本轮，后续需单独决策；方案关系采用本轮整合、旧专项保留的规则，无需靠旧复选框猜实现状态。

## 3. `_PassValidator` 静态盘点与处置

盘点方法：Python AST 只解析三个测试文件，不导入应用、不读取配置、不调用 pytest。

- `test_reader_report_pipeline.py`：19 个 `_PassValidator()` 调用点，其中 18 个测试内直接点、1 个 `_pipeline` 默认工厂；WarningValidator 与 PedagogyValidator 两个继承类。
- `_pipeline()` 共 29 次调用，其中 27 次未传 validator，2 次分别传上述继承替身。直接调用与 helper 消费有重叠，不能把 18+27 相加当作独立测试数。
- `test_report_support_v2.py`：OnceValidator 继承 `_PassValidator`；另从同一文件导入 `_pipeline`，共 20 次调用，19 次使用默认、1 次传 OnceValidator。
- `test_report_support_preflight.py`：导入同一 `_pipeline`，1 次调用继承默认 validator；当前是付费前预检测试，不能由此推导最终正文质量通过。
- 以下共 48 行（47 个具名测试及 1 个默认工厂），是静态引用清单，不是本次通过用例数。

处置标记：**A 保留隔离**＝编排/预算/事务单测可以保留替身，名称/注释明确不证明内容质量；**B 补真实组合**＝保留原编排断言，但必须有真实 builder+validator 的对应组合案例；**C 真实质量验收**＝原测试若只模拟质量返回值，应重命名为“问题传播/流程测试”，另以真实规则测试作为质量验收。所有 B/C 的新 node ID 在 T0 manifest 中登记，由 T3/T4/T10 跟踪。

生产流水线默认 `ReaderReportValidator()`，测试替身不得进入产品默认路径。收敛 `_pipeline` helper 时将 validator 显式化，或命名为 orchestration helper；禁止内容验收测试无意继承通过型默认值。

| 文件（tests/unit） | 用例/工厂 | 调用行及途径（本次静态快照） | 处置 |
|---|---|---|---|
| `test_reader_report_pipeline.py` | `_pipeline（默认工厂）` | 352 直接 | T0：显式注入或改名 orchestration helper，防隐式放行 |
| `test_reader_report_pipeline.py` | `test_success_commits_each_stage_before_next_and_appends_one_snapshot` | 364 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_restart_reuses_completed_paid_stages_with_fresh_runtime_objects` | 408 helper默认、425 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_report_retry_reuses_outline_after_workflow_progress_event` | 438 helper默认、460 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_narrative_feedback_reuses_unchanged_sections_and_reruns_global_stages` | 475 helper默认、492 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_different_feedback_changes_section_stage_identity_and_draft` | 541 helper默认、550 直接、562 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_narrative_snapshot_append_enforces_expected_base_version` | 593 helper默认、602 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_narrative_regeneration_service_preserves_artifacts_and_is_idempotent` | 635 helper默认、647 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_accuracy_feedback_versions_owned_artifact` | 726 helper默认、738 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_research_brief_accuracy_reuses_unrelated_section_stages` | 804 helper默认、810 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_depth_snapshot_base_then_accuracy_regenerates_referenced_owner` | 845 helper默认、851 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_accuracy_snapshot_base_then_depth_preserves_new_owner` | 902 helper默认、908 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_section_feedback_does_not_bind_owner_newer_than_base_snapshot` | 961 helper默认、986 直接 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_changed_logical_route_reclaims_and_recalls_the_stage` | 1025 helper默认、1036 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_migrated_ambiguous_paid_stage_blocks_replay_before_model_call` | 1168 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_restart_calls_only_the_missing_section_when_output_is_unchanged` | 1187 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_changed_section_output_fingerprint_reruns_review_and_editor` | 1212 helper默认 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_ambiguous_paid_call_is_needs_review_and_never_replayed` | 1235 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_approved_report_retry_reuses_completed_stages_and_retries_one_failed_stage` | 1257 helper默认、1291 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_missing_required_section_never_writes_snapshot` | 1306 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_wrong_research_objects_stop_before_first_paid_narrative_call` | 1326 直接 | A：保留入口门禁隔离；T1 覆盖完整有效模式与真实预检 |
| `test_reader_report_pipeline.py` | `test_chinese_outline_and_output_language_are_preserved` | 1338 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_versioned_unapproved_plan_stops_before_every_stage` | 1360 直接 | A：保留入口门禁隔离；T1 覆盖完整有效模式与真实预检 |
| `test_reader_report_pipeline.py` | `test_outline_retry_passes_attempt_and_finalizer_feedback_to_stage` | 1406 helper默认 | B：T3/T4 补真实再生成/依赖组合 |
| `test_reader_report_pipeline.py` | `test_outline_retry_prefers_targeted_repair_when_stage_supports_it` | 1472 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_outline_missing_claim_plan_uses_targeted_repair` | 1524 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_outline_claim_free_artifact_scope_uses_full_replan` | 1560 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_outline_uses_next_bounded_attempt_after_schema_contract_failure` | 1596 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_reader_report_pipeline.py` | `test_nonblocking_reader_validation_issue_is_persisted_in_quality_evaluation` | 1608 继承:WarningValidator、1622 helper继承 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_grounding_regeneration_uses_section_typed_revision_directive` | 1688 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_post_edit_grounding_gets_one_bounded_section_rewrite_and_final_review` | 1763 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_pedagogy_regeneration_uses_section_typed_revision_directive` | 1876 继承:PedagogyValidator、1891 helper继承 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_reader_report_pipeline.py` | `test_append_snapshot_reuses_completed_winner_across_real_sessions` | 2197 helper默认、2220 直接 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_report_support_v2.py` | `test_zero_outline_calls_on_structural_invalidity` | 448 helper默认 | A：保留入口门禁隔离；T1 覆盖完整有效模式与真实预检 |
| `test_report_support_v2.py` | `test_generate_persists_manifest_and_confirm_uses_resolver` | 1255 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_v2.py` | `test_v2_blocking_final_issue_gets_one_bounded_rewrite` | 1306 继承:OnceValidator、1334 helper继承 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_v2.py` | `test_resume_follows_persisted_operation_mode` | 1366 helper默认、1393 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_report_support_v2.py` | `test_paid_attempt_reserves_and_does_not_resend_unknown` | 1429 helper默认、1440 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_report_support_v2.py` | `test_generate_blocks_structural_numeric_sentence` | 1485 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_v2.py` | `test_generate_blocks_completed_proposal_joined_from_claim_anchor` | 1558 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_v2.py` | `test_v2_section_rewrites_invalid_support_location_once` | 1624 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_v2.py` | `test_generate_accepts_teaching_heading_without_claim_anchor` | 1676 helper默认、1700 helper默认、1736 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_v2.py` | `test_generate_raises_outline_issues_before_section_writes` | 1850 helper默认 | A：保留入口门禁隔离；T1 覆盖完整有效模式与真实预检 |
| `test_report_support_v2.py` | `test_preflight_failure_is_not_an_unknown_paid_retry` | 1874 helper默认 | A：保留入口门禁隔离；T1 覆盖完整有效模式与真实预检 |
| `test_report_support_v2.py` | `test_shadow_counts_diff_without_extra_calls_or_v2_snapshot` | 2413 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_report_support_v2.py` | `test_snapshot_stays_unconfirmed_until_operation_commits` | 2431 helper默认、2443 helper默认、2455 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |
| `test_report_support_v2.py` | `test_four_templates_reach_snapshot_confirm_or_history` | 2588 helper默认 | C：T3/T4 补真实质量/发布组合；现有细粒度规则与编排断言保留 |
| `test_report_support_preflight.py` | `test_structural_failure_stops_before_paid_narrative` | 94 helper默认 | A：保留编排/版本/审批隔离；T6/T10 真实链路另验收 |

## 4. 本次文档验证范围

- 只读检查两套 packet builder、ResearchContract、定向再生成/批准依赖、reader 三态绑定、当前安全错误日志以及测试 AST。
- 文档检查包括本地链接、已有/拟新增文件区分、任务依赖、逐项审查映射、模式门禁、数值权威和历史记录口径。
- 未运行测试或模型，未刷新 E5 业务库状态，未改变默认配置。实现后的命令、计数与业务结果由后续 Process/验收记录承担。
