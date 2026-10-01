# 2026-09-27 三仓报告主链离线验收（T10A）

这是报告主链 T0–T6、T7A、T8A、T9A 的离线验收记录。它不是 T7B、T8B、T9B 或 T10B 的完成记录，也不是真实模型验收。2026-09-26 的调查文档保持原身份，这里不改写那些结论。

## 已核对的离线行为

- 已绑定的 operation 在环境改成别的模式后仍读原来的 `reader_contract_version`。没有绑定的历史行按 legacy 读取，当前环境即使是 v2 也不会写进该行。旧的 `needs_review` 和错误摘要保持原样。
- 旧快照按原版本读取。确认失败时不追加第二份快照，也不把 `reader_contract_version` 写成新契约，阶段仍是 `needs_review`。
- 提示词版本只让对应阶段失去复用。同一输入下未改版本的章节仍然复用。版本变化不授权新的付费调用。
- 默认和 `.env.example` 仍是 `legacy`。shadow 仍在。

聚焦命令：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_reader_report_failure_replay.py apps/api/mo_api/tests/integration/test_report_recovery_lifecycle.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py -q -ra -m "not live_model" -p no:cacheprovider
```

2026-09-27 这次运行退出码 0：收集 31，非跳过 29，跳过 2。跳过的两条仍是 strict xfail：`SMOKE-CROSS-LANG` 的中文改写，以及 `SMOKE-PARTIAL-REPO-SET` 的三仓只成功一仓仍跳过比较。新增的三条都通过：历史 operation 不升级、旧快照只读、提示词变化不授权付费。

## 任务 b56 的只读恢复计划

只读备份了主目录 `runtime/mo.db` 和执行检查点后再查询任务 `b56d6c99ad3c4c8b98158758901df50c`。检查前后活库和检查点的大小、修改时间没有变化。没有执行恢复，没有改库。

- 任务状态仍是 `WAITING_USER_APPROVAL`。计划版本 1 未批准，版本 2 已批准。
- 报告快照 0 份。因此没有可打开的报告版本，也没有授权导出结果。
- 阶段记录：completed 73，needs_review 25。已完成阶段可以按原指纹复用。需要重算的是这 25 条未通过阶段，以及以后提示词、校验器或输入指纹变了的阶段。重算若要调用模型，仍要单独批准。
- 中断：1 条步骤批准已解决，53 条报告恢复已解决，1 条报告恢复仍在 `waiting_user`。检查点副本可以打开，里面有 `checkpoints` 表。因为没有付费授权，这次没有走正式恢复入口。
- 边界上的失败码是 `ASSERTION_KIND_MISMATCH` 19、`GENERATION_INTERNAL_ERROR` 20，另有 15 条阶段复查文案。这些旧错误没有被标成 resolved。

## 明确没有验收的部分

- 真实 Keras、Detectron2、CVNets 的 fresh 运行和批准后的恢复/重启没有跑。本会话没有 `MO_RUN_LIVE_*` 授权。离线通过不能写成 live 通过。
- 大仓 clone、索引耗时、内存和 API 响应没有测，不能用小仓或离线夹具代替。
- `SMOKE-CROSS-LANG` 仍是 open。`SMOKE-PARTIAL-REPO-SET` 仍留给 T7B。`SMOKE-RUN-LOG-GAP` 的现有断言只说明缺口章里有 gap，没有单独证明运行日志缺口，所以账本仍是 open。
- T7B 的摄取子阶段、T8B 的零来源文献契约、T9B 的摄取和资料状态展示都没有在这一片完成。

## 三态全量

`pytest -q -ra -m "not live_model" -p no:cacheprovider`，每种模式一个新的 basetemp。legacy 和 v2 第一次退出码 0：1675 条，非跳过 1673，跳过 2。shadow 第一次退出码 1：同样 1675 / 1673 / 2，失败的 1 条是 `test_comparison_builder_via_execute`。该任务停在 `code_understanding`，错误是 chroma hnsw “Nothing found on disk”，当时还没有报告 operation。这条单独整套 shadow 重跑退出码 0，同样 1675 / 1673 / 2，比较测试通过。烟测脚本单独 21 条，非跳过 21，跳过 0。

跳过的两条仍是中文改写和三仓只成功一仓仍跳过比较。它们不是这一片的通过项。

## 2026-09-27 框架治理离线验收（T10B）

这是 T7B、T8B、T9B 完成后的框架记录。它不改写上面的 T10A 结论，也不是真实模型验收。2026-09-26 的调查文档仍保持调查身份。

## 这一片核对的行为

- 批准了三个仓库、只有一张卡片时，比较节点不发布“仓库不足 2 个”的跳过。把覆盖判断强行改成 skip 后，同一断言会失败。只批准一个仓库的跳过路径没有改。
- 调研节点只调用一次。0 个可引用页面时证据强度是缺失，正文里有“可引用”，没有“充分”。进度读取到「调研调用已完成，但没有抓到可引用页面。」
- 同一任务同时有被后续索引覆盖的早期摄取子阶段、零来源证据，以及未到齐的批准仓库时，进度一次读出这三条说明。摄取行仍是 pending，证据正文不变。
- 日志写不进去时不重发已经返回的研究。这条仍由适配器测试 `test_unicode_log_failure_does_not_resend_a_completed_research` 执行。集成测试的自动替身会替换适配器，所以没有把这条再放进恢复测试。
- 默认和 `.env.example` 仍是 `legacy`。shadow 仍在。GET 不生成报告。

计划列出的三个集成文件：

```powershell
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/integration/test_reader_report_failure_replay.py apps/api/mo_api/tests/integration/test_report_recovery_lifecycle.py apps/api/mo_api/tests/integration/test_report_v3_workflow.py -q -ra -m "not live_model" -p no:cacheprovider
```

2026-09-27 这次运行退出码 0：收集 34，非跳过 33，跳过 1。跳过的一条仍是 strict xfail：`SMOKE-CROSS-LANG` 的中文改写。三仓只成功一仓不再跳过。

## 任务 b56

T10B 再次只读备份了主目录 `runtime/mo.db` 和执行检查点。检查前后大小和修改时间没有变化。没有走正式恢复，没有改库，没有新建任务。

- 状态仍是 `WAITING_USER_APPROVAL`。计划版本 1 未批准，版本 2 已批准。
- 报告快照仍是 0 份。没有可打开的报告，也没有授权导出。
- 阶段仍是 completed 73、needs_review 25。已完成阶段可以按原指纹复用。需要重算的是这 25 条未通过阶段，以及以后提示词、校验器或输入指纹变了的阶段。重算若要调用模型，仍要单独批准。
- 中断仍是 1 条步骤批准已解决，53 条报告恢复已解决，1 条报告恢复在 `waiting_user`。检查点副本可以打开。因为没有付费授权，正式恢复没有执行。
- 边界上的失败码仍是 `ASSERTION_KIND_MISMATCH` 19、`GENERATION_INTERNAL_ERROR` 20，另有 15 条阶段复查文案。这些旧错误没有被标成 resolved。

## 明确没有验收的部分

- 真实 Keras、Detectron2、CVNets 的 fresh 运行和批准后的恢复/重启没有跑。`MO_RUN_LIVE_MODEL_TESTS`、`MO_RUN_AGENT_LIVE_MODEL_TESTS`、`MO_RUN_LIVE_TASK_FLOW_TESTS` 都不是 `1`。离线通过不能写成 live 通过。
- 大仓 clone、索引耗时、内存和 API 响应没有测。
- `SMOKE-CROSS-LANG` 仍是 open，strict xfail 保留。支持的中文改写仍会被语义锚点挡住，这一片没有改校验策略。
- `SMOKE-RUN-LOG-GAP` 仍是 open。现有断言只说明缺口章里有 gap，没有单独证明运行日志缺口。
- `SMOKE-PROPOSAL-AS-RESULT` 的提案文本测试通过，账本改为 verified。这不是 live 报告通过。

## 三态全量

`pytest -q -ra -m "not live_model" -p no:cacheprovider`，每种模式一个新的 basetemp。legacy、shadow、v2 第一次都退出码 0：1692 条，非跳过 1691，跳过 1。唯一跳过的是 `test_supported_chinese_paraphrase_passes_real_validator`。烟测脚本 21 条，非跳过 21，跳过 0。这组数字不能写成 live 通过。
