# 仓库摄取串行路由修复计划

> 2026-10-01：第 1、2 点已落到主目录跟进提交。不改 `evidence_items` reducer，不恢复任务 `28f501870fe84aa6badfcb82fb6e54e7`。

> 依据：`docs/maintenance/2026-09-24-repo-ingest-concurrent-state-investigation.md`。
> 不改 `evidence_items` 的 reducer，不恢复任务 `28f501870fe84aa6badfcb82fb6e54e7`，不调用真实仓库或模型。

## 修复

1. `build_execute_graph` 去掉固定边 `repo_ingest → code_understanding`。摄取节点改为薄包装：原节点返回 `Command` 时原样转交；返回普通字典时包装成 `Command(update=result, goto="code_understanding")`。节点名、审批和状态 schema 不变。
2. `_stream_graph` 记住最近节点。读取检查点失败时不再无保护地读第二次；用最近节点调用一次 `_fail_task`，保留原始异常。自跳转或仍要等待审批时，不把摄取发布成整个阶段已完成。
3. 用生产图覆盖：连续两次扩容自跳转、扩容后建卡失败自跳转、普通完成、禁用后的空结果、interrupt。断言摄取未结束时代码理解为 0 次，结束后只执行一次，证据 ID 不重复，`aget_state` 可以连读两次。另测检查点读取失败时终态错误只写一次。

## 不做

不把 `evidence_items` 改成追加 reducer。不清理已损坏的真实检查点。
