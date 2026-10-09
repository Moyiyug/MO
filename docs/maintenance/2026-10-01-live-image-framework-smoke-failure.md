# 2026-10-01 图像框架真实烟测失败原因

> 状态：只读调查，没有改产品代码，没有再次调用模型，没有批准或恢复任务。调查对象是已合并代码上的一次真实运行，不是离线回归。

## 1. 结论

这次烟测没有生成报告。八章草稿都已经由模型写完并保存，随后在读者报告 v2 的句子检查处被拒绝。第一条拒绝是 `research_landscape` 导语：模型把它标成 `teaching`，投影后变成 `assertion`，而这一章可选的支持只允许 `source_attribution`。检查函数因此抛出 `ASSERTION_KIND_MISMATCH`。快照数是 0。

同一批已保存草稿被重放了三次，三次都是这个检查，没有新的章节模型调用。批准重试不会改掉句子和证据的对应关系，所以任务会反复停在同一处。

## 2. 调查范围

| 项目 | 值 |
|---|---|
| 任务 | `30f3b8d4f283471cb2cacaca8609d120` |
| 目标 | 机器学习的图像识别框架 |
| 仓库 | keras、detectron2、ml-cvnets |
| 运行代码 | 工作树 `D:\MyProject\MO-worktrees\local-main-followup`，提交 `55d757343480df962925c4f572510cd23ce2d9f1` |
| 读者契约 | 该次运行的操作行是 `v2` |
| 数据库 | 上述工作树的 `runtime/mo.db`。主目录 `D:\MyProject\MO` 的库没有打开 |
| 主目录版本 | 本地 `master` 仍是 `07b8542`，不是这次进程加载的代码 |

实际做过的事：

- 以 SQLite `mode=ro` 读取任务状态、节点事件、摄取记录、章节阶段和传输账本。
- 把该库备份到临时文件后，用生产函数 `freeze_research_contract`、`project_v1_catalog`、`compile_chapter_support`、`build_section_packet`、`bindings_from_production_draft`、`review_model_sentences` 重放句子检查。重放得到的 31 条问题码与 `review_model_sentences` 的顺序一致。
- 没有启动 API，没有调用模型，没有写工作树数据库，没有改运行中的任务。

临时探针和数据库副本不入库。

## 3. 运行停在哪

任务创建于 `2026-10-01 14:38:01Z`。三个仓库的卡片都已发布，最后更新时间分别是 15:03:14、15:05:05、15:06:18。报告阶段从 15:07:44 开始。

`report_generation_stages` 里与本任务相关的 20 行全部是 `completed`：

| 阶段 | 数量 | 说明 |
|---|---:|---|
| `outline_candidate` | 2 | `deepseek-flash`，两次都有结构化输出 |
| `outline_finalization` | 2 | 确定性阶段 |
| `evidence_packet` | 8 | 八章各一 |
| `section_write` | 8 | 八章各一，`deepseek-flash`，最后一章完成于 15:10:46.578Z |

没有 `section_grounding_regeneration`、`constrained_editor` 或快照阶段。`report_snapshots` 为 0。两张操作表都是 `needs_review`，错误摘要是 `ReaderReportPipelineError: ASSERTION_KIND_MISMATCH`，`result_snapshot_id` 为空，读者契约版本是 `v2`。

传输账本有 10 行，全部是 `response_recorded`：2 次大纲、8 次章节。最后一行是 15:10:39Z 的 `limitations_and_references`。三次恢复之后没有新的账本行，也没有新的章节阶段行。

第一次恢复边界写于 15:10:46.622Z，与最后一章完成时间相接。另外两次边界是 15:11:49Z 和 15:12:06Z。三条的 `failure_code` 都是 `ASSERTION_KIND_MISMATCH`，对外码都是 `GENERATION_INTERNAL_ERROR`，`section_key` 都是空，`attempt` 都是 1，`request_state` 都是 `response_recorded`，`retry_action` 都是 `operator_review`。

这里的 `response_recorded` 不是三次恢复各自又打了一次模型。`report_writer._recovery_failure` 调用 `ensure_failure` 时不带章节。句子检查抛出的 `ReaderReportPipelineError` 只有失败码，没有自己的传输账本。`failure_for_named_code` 在没有账本时把这类已返回结果的复核写成 `response_recorded`。真正的模型调用是前面那 10 行账本。

恢复执行时节点事件里出现过 `repo_ingest` `pending`。摄取记录在 15:06 之后没有更新，所以这不是一次新的克隆。

## 4. 句子为什么被拒绝

`ReaderReadyReportPipeline._generate_for_operation` 在八章 `_write_sections` 返回后立刻调用 `_reject_model_sentences`。该函数调用 `review_model_sentences`。只要有问题，就用第一条的码构造 `ReaderReportPipelineError`，后面的接地审查、编辑和快照都不会开始。

`review_model_sentences` 不直接相信模型正文。它先用 `bindings_from_production_draft` 把生产草稿上的 `sentence_annotations` 收成 v2 绑定，再调用 `validate_bindings`。种类映射里，`teaching`、`claim`、`runtime_claim` 都变成 `assertion`；只有标题和教学示例字段上的 `teaching` 才收成结构性标题。`proposal` 变成 `proposal`，`limitation` 变成 `gap`。

支持是否可用由 `resolve_packet_support` 决定。请求的用途不在该支持的 `allowed_uses` 里时，错误码就是 `ASSERTION_KIND_MISMATCH`。用途是 `assertion` 而支持种类是 `source_observation` 时，也是这个码。断言如果最终没有落到本章证据上，还会再记一条 `EVIDENCE_REFERENCE_INVALID`。

这次预检是 `bounded`，问题码为空。目录共 175 条：`source_observation` 121、`claim` 24、`proposal` 10、`constraint` 18、`gap` 2。证据 118 条，其中 `repo_file` 58、`model_inference` 60，没有 `web`，也没有 `run_log`。六类产物都是版本 1。

各章选中的支持用途：

| 章 | 选中支持 | 允许用途 |
|---|---:|---|
| conclusion | 37 | assertion 24，scope 11，gap_notice 1，planned_action 1 |
| problem_framing | 18 | scope 18 |
| research_landscape | 121 | source_attribution 121 |
| method_comparison | 24 | assertion 24 |
| gaps_and_contradictions | 2 | gap_notice 2 |
| experiment_plan | 131 | source_attribution 121，planned_action 10 |
| decision_path | 27 | assertion 24，planned_action 3 |
| limitations_and_references | 118 | source_attribution 118 |

因此这不是 2026-09-28 那次「方法比较章支持数为 0」的停点。方法比较章这次有 24 条 assertion 支持，八章草稿也都写完了。

重放结果是 20 句、31 条问题。`conclusion` 和 `problem_framing` 没有句子问题。其余章节的问题句数是：`research_landscape` 7，`limitations_and_references` 7，`method_comparison` 2，`experiment_plan` 2，`gaps_and_contradictions` 1，`decision_path` 1。

运行时实际抛出的是按章顺序的第一条，位于 `research_landscape` 的导语。模型标注是 `teaching`，绑定种类是 `assertion`，引用的支持种类是 `source_observation`，允许用途只有 `source_attribution`。句子是：

> 本节以仓库调研与代码理解证据为限，呈现 ml-cvnets、detectron2 与 keras 在版图中的定位差异。

同一章里，段落、纠错、项目含义和局限也把来源观察当成了断言、提议或缺口。`method_comparison` 的项目含义句把一条只允许 `assertion` 的 claim 用作 `proposal`。`experiment_plan` 里还有一句提议被同时判成已完成表述和断言种类不匹配。这些句子都留在已保存草稿里；因为第一条已经让整次生成退出，它们没有单独再向模型重写。

## 5. 为什么批准后还会马上再失败

章节阶段一旦 `completed`，`_stage` 会直接装载原来的 `structured_output`，不会因为恢复而新开一次章节调用。三次恢复都重新进入报告写作，再次读到这八份草稿，再次在 `_reject_model_sentences` 失败。所以两次后续失败只相隔大约十几秒，阶段表和传输账本都没有增长。

失败对象上的 `retry_action` 是 `operator_review`，但进度接口仍给出 `approve_retry`。批准会重新执行，不会修改草稿、支持目录或句子标注。任务因此停在 `needs_review` 和报告恢复，而不是一份可读报告，也不是 `FAILED`。

## 6. 不在本次结论里的事

- 离线测试通过数不能当作这次真实链路的结果。
- 仓库克隆、三张卡片和对比矩阵已经完成，它们不是这次报告停住的直接原因。
- 没有检查模型供应商返回的原文，也没有把句子改写成能够通过检查的版本。
- 主目录里尚未合并的脏工作区不是这次进程的代码。
