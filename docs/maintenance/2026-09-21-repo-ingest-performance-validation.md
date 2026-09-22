# 仓库摄取性能验证记录

日期：2026-09-21。分支 `feat/repo-ingest-performance`。

## 结论

性能目标**没有**宣布达成。大仓与 mixed-5 的 C 对 B1 成对中位数没有测完。本轮交付的是身份、快照、发布、分层选择、来源归因、隔离 worker 和有界调度的离线正确性，外加小合成样本上的 B0 计时。

历史失败执行的 1337.6 秒不是比较基线。

## 已记录的离线计时

`--strict-offline` 在本机两次跑通合成 small（缓存已存在，没有下载模型）。两次内容哈希相同：`612142003c6b80856c0ca2e1c7e57416906f3ff99dec69bba1af293d6335c5d7`。80 个文件、309 块。墙钟中位数约 5.8 秒和 5.3 秒。`index` 是 `collection.add` 的墙钟，包含本地 MiniLM 与写入，不是单独的 embedding 秒数。

指定的 large 五次重复在会话中断时没有写出 JSON。不能用那次未完成运行做 C 对 B1。

## 质量负例

`repo_ingest_acceptance` 拒绝：缺 must-have、少报一个仓库、错误 `source_uri`、把失败算进 cache hit。阶段墙钟不由并发阶段耗时相加得到。

## 离线回归

`apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not live_model" -p no:cacheprovider`

结果：1397 passed，3 deselected，961.08 秒。日志在本次任务的 scratch `offline-pytest.log`，不入库。

## 未运行

GPU、远端 embedding、真实 Git 克隆、付费模型 A/B、完整大仓 20 次任务。报告链问题四没有因为摄取改动而验收。
