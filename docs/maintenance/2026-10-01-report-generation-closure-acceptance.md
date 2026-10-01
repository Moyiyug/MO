# 2026-10-01 报告生成收口离线验收记录

日期：2026-10-01。本文件只记录离线收口证据，以及尚未授权的 live 缺口。它不是 live 验收，不是新的报告快照，也不是 Markdown 导出。

## 未执行的 live 链

新鲜的中文 v2 三仓库 live 链没有运行。Live confirm 没有运行。Markdown 导出没有运行。原因是没有新的 provider grant 被授权。在任何 provider 调用之前停止。

离线夹具若需要仓库，地址保持原文：

- `https://github.com/keras-team/keras`
- `https://github.com/facebookresearch/detectron2`
- `https://github.com/apple-aiml-research/ml-cvnets`

## 干跑字段

下列干跑字段已点名，在没有实测值时保持未知。不发明数值。不打开 `D:\MyProject\MO\runtime\mo.db` 去填写它们。

| 字段 | 值 |
|---|---|
| task | 未知 |
| code version | 未知 |
| mode | 未知 |
| input fingerprint | 未知 |
| reusable stages | 未知 |
| stages still to repair | 未知 |
| old unknown charges | 未知 |
| new grant | 未知 |
| maximum logical calls | 未知 |
| maximum transports | 未知 |
| maximum time | 未知 |

本记录自身的代码版本是包含本文件的提交，其父提交是 `f9bc2ad44d9f55c9c1e9ff424632c58019ea376b`。该提交的完整哈希写在未暂存的 `.superpowers/sdd/2026-09-28-report-generation-closure-repair/task-S11-report.md`。不声称产生了新的报告快照。

## 未恢复、未批准、未纳入

任务 `5b82785d9da24ee98a3b4ca4176ec6c9` 没有被恢复。中断 `f343b9a43db84e1dbf9bfd262f417986` 没有被批准。任务 `b56d6c99ad3c4c8b98158758901df50c` 没有被纳入。主数据库没有被打开。2026-09-27 丢失的方法比较响应体没有被编造。

## 仍然开放的项

RPT-011、RPT-015、RPT-016 和 SMOKE-CROSS-LANG 保持开放。`docs/maintenance/smoke-remediation/issues.json` 的 status 值没有被修改。下文可以引用已有测试名，引用不等于把这些项标成已关闭。

## S9 embedding

S9 的 embedding 部分结果不阻塞本次离线验收。它阻塞任何“live 文献结论已被接受”的声称。本次不接受 live 文献结论。

## 离线证据

这些测试已经调用真实组件。引用不是把 RPT-011、RPT-015、RPT-016 或 SMOKE-CROSS-LANG 标成关闭，也不是 live 验收。`integration/test_report_v3_live_model.py` 与 `integration/test_task_to_report_live_model.py` 仍带 `live_model`，`-m "not live_model"` 不收集它们。该标记没有被移除。

八章是 `conclusion`、`problem_framing`、`research_landscape`、`method_comparison`、`gaps_and_contradictions`、`experiment_plan`、`decision_path`、`limitations_and_references`。四模板是 `research_landscape`、`reproduction_review`、`method_selection`、`experiment_planning`。正常、有限、阻断分别对应章节 `write_disposition` 的 `write`、`bounded_gap`、`block`。预检整体 `bounded` 是有限结论，不是 reader-ready 快照。

| 环节 | 已有离线测试 |
|---|---|
| artifact builders | `unit/test_artifact_builders.py`；`unit/test_report_support_contract.py::test_support_case_uses_production_builders`；`integration/test_report_packet_production_chain.py::test_production_builder_reproduces_empty_method_comparison_and_gap_catalogs` |
| V2 catalog | `unit/test_report_support_catalog.py`；`test_support_case_uses_production_builders`；生产链里的 `build_support_catalog` |
| writer | `unit/test_reader_report_llm.py` 的 `ReaderReportSectionWriter`；`unit/test_report_support_preflight.py::test_section_writer_does_not_send_an_empty_production_packet` |
| strict parser | `unit/test_reader_report_llm.py::test_section_batch_keeps_the_duplicate_key_failure`（重复键，`DUPLICATE_JSON_KEY`，`response_recorded`）。写作器调用 `_load_json_strict` |
| real validator | `unit/test_reader_report_validation.py` 的 `ReaderReportValidator`；`integration/test_reader_report_failure_replay.py::test_real_validator_checks_the_revised_production_sentence`；`unit/test_artifact_validation.py` 的 `ClaimEvidenceValidator` |
| operation repository | `integration/test_report_generation.py::test_report_generation_and_export`；`integration/test_report_recovery_lifecycle.py`；`integration/test_report_operation_close.py`；`unit/test_report_support_v2.py::test_resume_follows_persisted_operation_mode` |
| recovery service | `integration/test_report_recovery_lifecycle.py`；`integration/test_report_budget_enforcement.py`；`test_paid_recovery_actions_require_an_unknown_charge_ack` |
| API | `test_report_not_ready_before_execute`（GET 404）；`integration/test_report_progress_api.py::test_report_progress_is_read_only_and_available_before_generation`；`integration/test_report_operation_close.py::test_progress_get_does_not_repair_or_publish` |

八章与四模板已经在 `unit/test_report_support_contract.py::test_fixture_lists_eight_shapes_and_four_templates`、`test_support_case_uses_production_builders`，以及 `unit/test_report_support_preflight.py::test_each_template_chapter_has_a_writable_case_and_a_blocked_case`。后一个矩阵把可写断言为 `write` 或 `bounded_gap`，把阻断断言为 `block`，目录是手写的，没有接上写作器、strict parser、operation repository、恢复服务和 API。生产链把有分数证据的 `method_comparison`、`gaps_and_contradictions`、`conclusion` 断言为 `write`，预检是 `bounded`。空方法比较包在 `test_empty_method_comparison_chapter_is_blocked` 与 `test_section_writer_does_not_send_an_empty_production_packet`：发送数是 0。这些已有断言没有被复制成第二份预检测试。

缺口是同一条离线链同时跑过 builders、V2 catalog、写作器、strict parser、真实 validator、两个 operation repository、恢复服务和 API，并同时点名 `write`、`bounded_gap`、`block`。新增且只伪造模型网关的测试是 `integration/test_report_closure_offline_chain.py::test_offline_chain_covers_templates_chapters_and_dispositions`。四个模板各走真实 builder 与 catalog，各有八章，各有 `write` 与 `block`；阻断章在发送前拒绝，一个 `write` 章经 strict parser 得到草稿。无分数证据的三仓夹具（Keras、Detectron2、ml-cvnets，地址与上文一致）预检为 `bounded`：七章为 `write` 或 `bounded_gap`（`decision_path` 是 `bounded_gap`），`method_comparison` 是 `block` 且发送数为 0。可写七章由写作器解析。`ClaimEvidenceValidator` 不报 `REQUIRED_ARTIFACT_MISSING`。`ReaderReportValidator` 对未绑定锚点和未写的阻断章给出 `NARRATIVE_CLAIM_ANCHOR_INVALID` 与 `NARRATIVE_SECTION_MISSING`。这不是 reader-ready 快照。`ResearchGenerationOperationRepository.claim` 保持 `running` 且 `result_snapshot_id` 为空。`ReportGenerationOperationRepository.bind_reader_contract_mode` 记下 `v2`。

GET `/report` 是 404。GET `/report/progress` 是 200。GET `/report/quality` 是 409。这三次都不创建快照、不创建 grant、不创建中断，任务保持 `WAITING_USER_APPROVAL`。随后才由测试显式调用 `ReportRecoveryService.open_wait`。再次 GET `/report` 仍是 404，仍不批准。显式 POST `/report/recovery` 的动作是 `reject`。响应 `rejected`，`grant_id` 为空，`requires_explicit_execute` 为假，任务变为 `FAILED`。快照数仍是 0。0 张快照在这里表示 GET 和拒绝都没有生成报告。这次夹具任务 id 是 `desensitized-method-comparison-empty`。新开的中断 id 与该任务 id 都落在 `5b82785d9da24ee98a3b4ca4176ec6c9`、`f343b9a43db84e1dbf9bfd262f417986`、`b56d6c99ad3c4c8b98158758901df50c` 之外。引擎 URL 不指向 `runtime/mo.db`。没有调用 execute。

`scripts/smoke_live_image_framework.py` 没有修改。续跑不重做计划，`task_event_seq` 与烟测日志 `last_seq` 仍然分开，恢复只在后续 execute 返回 200 之后记录。空白或只有 `--authorize-live` 普通字符串时仍退出码 2，并且不发送。

## 本次命令

工作区根目录。Python 是 `D:\MyProject\MO\apps\api\.venv\Scripts\python.exe`。`PYTHONPATH` 是本工作区 `apps/api`。`LITELLM_LOCAL_MODEL_COST_MAP=True`。`MO_RUN_LIVE_MODEL_TESTS`、`MO_RUN_AGENT_LIVE_MODEL_TESTS`、`MO_RUN_LIVE_TASK_FLOW_TESTS` 都是 0。每次 pytest 之前删除工作区 `output/`。basetemp 在 `%TEMP%`，不在 `output/`。每个 basetemp 都在对应 pytest 进程退出之后删除。`C:\Users\Admin\AppData\Local\Temp\pytest-m14-merged-full` 仍在。没有打开 `D:\MyProject\MO\runtime\mo.db`。本段计数来自这次命令的输出。collected 按 passed + failed + skipped + xfailed + xpassed + deselected 计算。`-q` 没有单独的 collected 行。

聚焦命令：

`python -m pytest apps/api/mo_api/tests/integration/test_report_closure_offline_chain.py -q -ra -m "not live_model" -p no:cacheprovider --override-ini addopts= --basetemp %TEMP%\pytest-s11-focus`

退出码 0。collected 1，passed 1，failed 0，skipped 0，xfailed 0，xpassed 0，deselected 0，1.48s。

脚本命令（根 pytest 不收集 `scripts/`）：

`python -m pytest scripts/test_smoke_live_image_framework.py -q -ra -m "not live_model" -p no:cacheprovider --override-ini addopts= --basetemp %TEMP%\pytest-s11-script`

退出码 0。collected 22，passed 22，failed 0，skipped 0，xfailed 0，xpassed 0，deselected 0，0.90s。

三态命令，每次一个 `REPORT_READER_CONTRACT_MODE`：

`python -m pytest -q -ra -m "not live_model" -p no:cacheprovider --override-ini addopts= --basetemp %TEMP%\pytest-s11-<mode>`

`integration/test_report_v3_live_model.py` 与 `integration/test_task_to_report_live_model.py` 的 `live_model` 标记仍在。每态 3 deselected。每态另有 1 条既有 langchain 弃用警告，来自 `test_installed_embeddings_filter_accepts_observer`。

| 模式 | collected | passed | failed | skipped | xfailed | xpassed | deselected | 秒 | 退出码 |
|---|---|---|---|---|---|---|---|---|---|
| legacy | 1899 | 1896 | 0 | 0 | 0 | 0 | 3 | 3197.34 | 0 |
| shadow | 1899 | 1895 | 1 | 0 | 0 | 0 | 3 | 2359.63 | 1 |
| v2 | 1899 | 1896 | 0 | 0 | 0 | 0 | 3 | 2333.75 | 0 |

shadow 的唯一失败是 `unit/test_execute_graph.py::test_execute_graph_interrupt_and_resume`。同一条在 `REPORT_READER_CONTRACT_MODE=shadow` 下重跑一次：basetemp `%TEMP%\pytest-s11-shadow-rerun`，退出码 0，collected 1，passed 1，failed 0，skipped 0，xfailed 0，xpassed 0，deselected 0，3.00s。没有加长 sleep，没有删除索引，没有改 live 数据库。legacy 与 v2 里这条测试通过，没有单独重跑。

这次门禁记录到的最低空闲空间是 C: 104.18 GB、D: 98.86 GB。
