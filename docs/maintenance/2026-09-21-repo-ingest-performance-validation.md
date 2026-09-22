# 仓库摄取性能验证记录

日期：2026-09-21。分支 `feat/repo-ingest-performance`。

## 结论

性能目标**没有**宣布达成。大仓与 mixed-5 的 C 对 B1 成对中位数没有测完。本轮交付的是身份、快照、发布、分层选择、来源归因、隔离 worker 和有界调度的离线正确性，外加小合成样本上的 B0 计时。

历史失败执行的 1337.6 秒不是比较基线。

## 已记录的离线计时

`--strict-offline` 在本机两次跑通合成 small（缓存已存在，没有下载模型）。两次内容哈希相同：`612142003c6b80856c0ca2e1c7e57416906f3ff99dec69bba1af293d6335c5d7`。80 个文件、309 块。墙钟中位数约 5.8 秒和 5.3 秒。`index` 是 `collection.add` 的墙钟，包含本地 MiniLM 与写入，不是单独的 embedding 秒数。

指定的 large 五次重复在会话中断时没有写出 JSON。不能用那次未完成运行做 C 对 B1。

2026-09-22 用同一条 `--strict-offline` 命令，对合成 small 各重复 2 次，四个变体都退出 0。本地 ONNX 缓存已存在，没有下载。中位数：`full-serial` 6.55 秒，`tiered-serial` 6.52 秒，`full-pipeline` 6.33 秒，`tiered-pipeline` 6.36 秒。这次 small 的 tiered 选择了全部 80 个文件、延后 0 个，因为软预算 5000 块装得下。这不是 large 或 mixed-5 的 C 对 B1，下降远不到 30%，性能目标仍然不算达成。JSON 在任务 scratch 的 `benchmarks/`，不入库。

## 质量负例

`repo_ingest_acceptance` 拒绝：缺 must-have、少报一个仓库、错误 `source_uri`、把失败算进 cache hit。阶段墙钟不由并发阶段耗时相加得到。

## 重启窗口

2026-09-22。五个持久窗口和活 lease 用生产 `AsyncSqliteSaver` 跑过，不是 MemorySaver。

命令：

`apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_repo_ingest_pipeline.py apps/api/mo_api/tests/unit/test_execution_service.py apps/api/mo_api/tests/unit/test_execution_control_repository.py apps/api/mo_api/tests/integration/test_repo_ingest_resume.py apps/api/mo_api/tests/integration/test_interrupt_resume.py -q -m "not live_model" -p no:cacheprovider`

退出码 0。`--collect-only` 为 42 项，同一次 `-q` 运行打出 42 个通过点。`apps/api/pytest.ini` 里的 `-q` 和命令里的 `-q` 叠在一起后，pytest 不再打印 “N passed” 那一行。日志在任务 scratch `t8-windows-pytest.log`，不入库。

`test_restart_window_resumes_on_a_new_execution_service` 覆盖 `after_snapshot`、`during_index`、`after_card_output`、`after_publish`、`before_checkpoint`。检查点写入 SQLite 后关闭连接，另一个 `ExecutionService`（不同 owner）对 `repo_ingest` 调用 `approve_step`。五个窗口的摄取次数都是 1。`after_card_output` 暂停时记录里已有 `card_output`、没有 `card_id`；恢复后发布，`repo.card_infer` 仍是 1 次。`during_index` 恢复后，确定性假 embedding 的调用次数不增加。`test_live_execution_lease_is_not_stolen` 在第一次 `ingest` 还没返回时启动第二个服务，lease owner 不变。

这组结果只说明恢复没有重做已完成阶段，也没有抢走活 lease。它不是 C 对 B1 的速度结论。

## 离线回归

`apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider`

2026-09-22，窗口改动之后：退出码 0，`1403 passed, 3 deselected`，863.33 秒。比窗口改动前多出的 6 项是五个重启窗口和活 lease。

同一命令在分层索引、建卡审批重试和 worker 参数改动之后再跑一次：退出码 0，`1408 passed, 3 deselected`，1403.86 秒。多出的 5 项是这三处的回归测试。

审批拒绝和第二次建卡失败的修复之后，提交 `4419148` 上再跑同一命令：退出码 0，`1410 passed, 3 deselected`，1252.18 秒。当前日志是这次运行，写在任务 scratch `offline-pytest.log`，不入库。T1–T9 的分项日志仍是退出码 0，全量结果包含这些测试。

窗口改动前同命令的结果是 `1397 passed, 3 deselected`，961.08 秒。那份日志已被这次运行替换。

## 未运行

GPU、远端 embedding、真实 Git 克隆、付费模型 A/B、完整大仓 20 次任务。报告链问题四没有因为摄取改动而验收。
