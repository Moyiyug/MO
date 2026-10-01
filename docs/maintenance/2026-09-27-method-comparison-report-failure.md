# 方法比较章三次失败的调查

> 日期：2026-09-27。状态：只读调查，未改产品代码，未再跑烟测，未重启接口。
> 代码：工作树 `D:\MyProject\MO-worktrees\smoke-framework-remediation`，分支 `feat/smoke-framework-remediation`，提交 `e432b6d46f91`。
> 任务：`5b82785d9da24ee98a3b4ca4176ec6c9`。数据库：该工作树的 `runtime/mo.db`，以 SQLite `mode=ro` 读取。
> 本次不把计划第 5 节的真实模型验收记为通过。快照数仍是 0。

## 1. 结论

报告停在「方法比较」一章。三次执行都调用了模型：结论、问题界定和研究版图每次都能写成草稿，方法比较每次在大约 5 秒内失败，流水线随后进入等待审批。三次之后快照数仍是 0。烟测脚本没有参与这三次写作，任务也没有停在无人处理的空转里。

直接原因是：这次服务按读者契约 v2 写章节，而 v2 给方法比较准备的锚点目录是空的。模型仍被要求为每一句抄录目录中的 claim、证据和关系。目录里没有可抄的条目，章节写作器收到两次模型正文后仍产不出草稿。

空目录来自两条已落地的映射，叠加一个放行条件：

1. 方法评估产物有 3 条方法记录，但顶层 claims 是 0。v2 目录只投影 claims，不投影 `methods` 载荷。比较要求因此一条都匹配不到。
2. 模板 `method_selection` 会为方法比较追加「选型」要求，但目录构建器没有任何条目标这个要求。方法比较章也不能像结论章那样借用其他类型的条目。
3. 两条要求都落成 `bounded` 而不是阻断码。预检结果是 `bounded`，v2 只拦截 `invalid` 和 `waiting_user`，于是空章节仍会发起付费写作。

失败之后，诊断被收成同一种表面错误。预约状态写成 `unknown`，恢复码写成 `GENERATION_INTERNAL_ERROR`，阶段摘要写成 “Narrative generation stage requires review”。因此界面上看不出「锚点目录为空」。批准重试也不要求确认可能的重复扣费。每次重试还会先改写执行摘要种子的时间戳，操作指纹跟着变，上一次的 `unknown` 预约不会挡住下一次付费。

下面用「已证实」表示数据库、源码或本次离线投影可以直接证明；用「未能还原」表示现场没有留下对应记录。

## 2. 调查范围

查了任务状态、节点事件、中断、执行边界、报告阶段、调用预约、传输账本、六类产物和证据条数。再用当前工作树里的契约函数，对最新产物做了一次离线投影，没有发模型请求。

没有做的事：

- 没有重启 `127.0.0.1:8000`，没有再批准中断 `f343b9a43db84e1dbf9bfd262f417986`。
- 没有跑 `scripts/smoke_live_image_framework.py`，没有改产品代码、`.env` 或 `.env.example`。
- 没有恢复任务 `b56d6c99ad3c4c8b98158758901df50c`，没有写主工作区的 `runtime/mo.db`。

服务进程此前已被停掉。本报告的证据是停掉之前已经提交进工作树数据库的记录。

## 3. 现场记录

任务模板是 `method_selection`，输出语言 `zh`，计划版本 2。当前状态 `WAITING_USER_APPROVAL`。`report_snapshots` 为 0。

执行顺序里，和报告失败无关、但已经完成的部分：

| 节点 | 结果 |
|---|---|
| repo_ingest | 完成，摘要为已摄取 3 个仓库。Keras 的索引进度中断已批准 |
| code_understanding | 完成 |
| paper_research | 节点完成。过程中有一次独立的嵌入接口 404，见第 8 节 |
| reproducibility | 完成 |
| sandbox_runner | 跳过，原因是未授权冒烟测试 |
| comparison_builder | 完成，输入摘要为对比 3 个仓库 |

报告写作三次：

| 次序 | 操作开始 | 操作结束 | 方法比较阶段 | 结果 |
|---|---|---|---|---|
| 1 | 2026-09-27 12:31:39Z | 12:32:31Z | 12:32:26.723Z 至 12:32:31.221Z | 等待审批 |
| 2 | 12:34:59Z | 12:35:56Z | 预约创建于 12:35:52.881Z | 等待审批 |
| 3 | 15:33:46Z | 15:34:39Z | 阶段记为 needs_review 于 15:34:35.135Z | 等待审批 |

三次都是同一个配方和档案：`report.section`，档案 `deepseek-flash`，提示词版本 `4977072c8900`。该配方关闭思考、打开 JSON 模式、`max_tokens` 为 32768、超时 120 秒。方法比较两次往返合计大约 4 到 5 秒，不像打满 32768 token 后被截断。超时分支也没有出现。

三次操作的读者契约版本都是 `v2`。这是 `report_generation_operations.reader_contract_version` 的存值，不是进程环境的事后推测。

章节阶段的稳定模式：

| 阶段 | 三次合计 | 预约状态 | 传输账本 |
|---|---|---|---|
| outline_candidate | 6 次完成 | 6 次 `response_recorded` | 6 次 `response_recorded` |
| outline_repair | 2 次完成 | 2 次 `response_recorded` | 2 次 `response_recorded` |
| section_write / conclusion | 3 次完成 | 3 次 `response_recorded` | 3 次 |
| section_write / problem_framing | 3 次完成 | 3 次 `response_recorded` | 3 次 |
| section_write / research_landscape | 3 次完成 | 3 次 `response_recorded` | 3 次 |
| section_write / method_comparison | 3 次 needs_review | 3 次 `unknown` | 6 次 `response_recorded` |

方法比较每次恰好两条传输，时间间隔大约 1.7 到 2.8 秒，两条的最终状态都是 `response_recorded`，没有修复标记。传输账本共 23 行，没有 `not_sent`，也没有 `unknown`。`unknown` 只写在方法比较的三条调用预约上。

三次恢复边界的失败码都是 `GENERATION_INTERNAL_ERROR`，清单指纹都是 `sha256:123c31c424d21f0a80b1deb74ac922518e3b4a22871b1759e3def2595ec7f5d1`。方法比较三次的输入指纹却彼此不同：

- `sha256:4ebb0a17975c66ae…`
- `sha256:9617ccbddb12c291…`
- `sha256:49bbfa008b5a4ada…`

仍在等待的中断是 `f343b9a43db84e1dbf9bfd262f417986`，种类 `report_recovery`，要求是批准一次有界重试或回到计划。前两次报告中断已解决。

## 4. 方法比较的写作输入是空的

离线投影使用工作树里的 `freeze_research_contract`、`build_support_catalog`、`compile_chapter_support`、`build_section_packet` 和 `project_anchor_catalog`，输入是该任务最新六类产物和 134 条证据。投影结果：

| 章节 | 支持条数 | 锚点行数 | 要求 |
|---|---:|---:|---|
| conclusion | 8 | 8 | 回答要求 0 条，范围要求 8 条 |
| problem_framing | 10 | 10 | 范围 10 条 |
| research_landscape | 134 | 134 | 来源归属 134 条 |
| method_comparison | 0 | 0 | 比较 0 条，选型 0 条 |
| gaps_and_contradictions | 0 | 0 | 覆盖要求状态为 gap |
| experiment_plan | 136 | 136 | 计划 2 条，来源归属 134 条 |
| decision_path | 1 | 1 | 回答 0 条，建议 1 条 |
| limitations_and_references | 134 | 134 | 边界 134 条 |

预检 `disposition` 为 `bounded`，问题码为空。目录共 146 条：134 条来源观察、2 条建议、10 条约束。没有任何条目标着 `method_comparison.compare` 或 `method_comparison.selection`。

这解释了为什么失败只落在方法比较，而不是整条模型链路：

- 结论和问题界定的锚点不多，但不是零，三次都写成了草稿。
- 研究版图有 134 条锚点、主题文本约 3 万字，仍然在大约 7 秒内写完。所以方法比较失败不能归因于「这一章材料太大」。
- 方法比较的锚点行数是 0。它是规范顺序里第一个空目录章节。

方法评估产物版本 3 的载荷顶层是 `methods`，长度为 3；同一行的 `claims` 长度为 0。证据地图才有 134 条 claim，而且全部是 `source-` 前缀。来源 claim 只被标成研究版图和局限边界，不会进入方法比较。比较矩阵留在载荷里，写作目录看不到。

v2 写作用的是这份共享包，不是阶段表里那份 v1 证据包。`_packets_for_writing` 在模式为 v2 时整包替换。阶段表里方法比较的 v1 包确实有内容：第一次有 3 条 inference 支持关系。那 3 条没有交给这次的章节模型。以后查库时不能把那几行 `evidence_packet` 当成模型看到的提示。

章节提示要求锚点目录是唯一合法绑定，claim 不能为空，每一句都要有一到两个锚点。目录为空时，这个合同没有可复制的合法绑定。代码没有在调用前拒绝这种包，三次都发出了请求。

## 5. 空目录为什么仍能付费

v2 预检只在 `invalid` 或 `waiting_user` 时停。`bounded` 会继续大纲和章节调用。

空的断言要求被算成 `bounded`，不是缺口。缺口状态才会产生 `REQUIREMENT_COVERAGE_GAP`，而大纲门禁又明确不把这个码当作阻断。因此「比较要求零支持」和「矛盾章是 gap」都不会在付费前停下。

选型要求还有一层独立的结构空洞：全库只有模板表写了 `method_comparison.selection`，没有任何目录条目的 `affected_requirement_ids` 包含它。方法比较也不在 `_section_may_cite` 的可引用章节里。就算以后给方法评估补上非来源 claim，比较要求可以有条目，选型要求仍会是空的，除非另改标记规则。本次三次失败的直接输入是整个章节零锚点；选型标记是同一章上的第二个缺陷。

规范顺序中，方法比较的下一章是矛盾与缺口，投影同样是 0 个锚点。这一章这次没有运行到。若只让方法比较勉强写出草稿，下一次付费停点会落在这里。这是同一份投影的推论，不是这次已经发生的阶段记录。

## 6. 为什么批准重试会再付一次，而且报错不变

报告节点在调用模型之前写入 `execution_summary` 种子。上下文指纹包含每颗种子的 `created_at` 和 `updated_at`。操作键又包含这份指纹。

库里的执行摘要种子只有一行，创建于 12:31:39.482Z，更新于 15:33:46.698Z，与第三次报告开始时间一致。三次研究操作的输入指纹因此不同。新操作键不会读到上一次方法比较的 `unknown` 预约，付费闸门就再放行一次。

同一次操作内部，大纲也是新的模型输出。章节输入指纹含整份大纲，所以即使产物没变，已写完的结论、问题界定和研究版图也不会复用，三次各付一次。传输账本和这三章的完成记录一致。

写作器对一次章节调用只有一轮本地重试：空响应、输出上限或结构校验，三者不会再串成第三次请求。每次恰好两条 `response_recorded`，符合「第一轮失败、本地重试再失败」。两条都已经记下响应，所以不是「请求没发出去」。预约却被写成 `unknown`，因为抛出的 `ReaderReportStageError` 没有 `request_state`。分类函数只认识流水线错误上的那几个传输码，或者异常对象上的 `request_state`。对不上时，它把预约覆盖成 `unknown`，并返回空。阶段异常接着被换成固定句子 “Reader-ready narrative stage requires review”。

恢复码只把少数明确文本留成传输分类。这句固定文本落到 `GENERATION_INTERNAL_ERROR`。恢复指纹只哈希异常类名和任务号，所以三次清单指纹相同，不能区分章节内容。

`decide()` 只有在失败码是 `MODEL_OUTCOME_UNKNOWN` 或 `UNKNOWN_LEGACY` 时才要求确认可能的重复扣费。三次存的是 `GENERATION_INTERNAL_ERROR`，批准接口因此接受了未确认的重试。分类表又把这个码定义成需要人工复核、请求状态未知。分类和建议动作是一套，批准接口是另一套。

阶段摘要还有第二层脱敏：除 “generation interrupted” 和 “generation cancelled” 外，全部存成 “Narrative generation stage requires review”。原始异常、`model_failure_kind` 和 schema 位置都没有落库。服务日志里也没有方法比较的模型警告；仅有的 404 属于论文检索。

## 7. 模型失败种类里，什么已经能确定

已证实：

- 三次都收到了模型正文，不是超时，也不是调用前配置错误。
- 每次本地重试用尽，没有第三轮。这排除了「先空响应再结构错误」或「先输出上限再结构错误」这种会串出第三次调用的组合。
- 配方上限 32768 token 的长截断，与大约 2 秒一次的往返不符。提供商若用更小的上限立刻返回 `length`，现场没有保存 `finish_reason`，不能排除这种短截断。
- 空目录使合同无法被忠实满足。模型没有交出可绑定草稿；若它编造 claim 标识并通过本地绑定，阶段会记成完成。三次都是 needs_review，所以没有走到那一步。

未能还原，也不应再靠一次付费重试去猜：

- 被丢弃的正文是空内容、短 JSON、结构校验失败，还是绑定坐标失败。
- schema 诊断里的字段位置。`failure_diagnostics` 只留在异常对象上，写入阶段前就丢掉了。

## 8. 容易误判的相邻现象

论文检索在 20:29:28（本地时间）记录了 `openai.NotFoundError: Error code: 404`。堆栈停在 GPT-Researcher 的嵌入过滤，查询是三个框架的比较句。该节点随后仍然完成，并留下论文种子。它不是方法比较的 `GENERATION_INTERNAL_ERROR`。

第三次节点事件把 `report_writer` 记成 `completed`，输出摘要为空，时间是 15:34:39Z。同一时刻任务仍是等待审批，快照数是 0，新的报告中断处于 `waiting_user`。执行流把任意节点更新都发布成完成；中断和完成可以落在不同事件上。这次的完成事件不能当成报告已经生成。第一次失败有对应的 `waiting_user` 节点事件，第二次失败没有新的等待事件，也没有完成事件。

`report_generation_operations` 三行的状态仍是 `running`，`completed_at` 和 `report_id` 都为空。研究操作表的对应行则是 `needs_review`，摘要为 “Reader-ready narrative stage requires review”。两张操作表没有一起收尾。

沙箱跳过是因为任务权限 `allow_smoke_test=false`。它发生在比较构建之前，不决定章节写作。

## 9. 代码位置

行号对应 `e432b6d46f91`，以后改动以符号为准。

| 编号 | 位置 | 已证实的行为 |
|---|---|---|
| E01 | `report_support_catalog.py` `_claim_requirements` | 来源 claim 只标记版图与局限；非来源的方法评估 claim 才标记比较。载荷里的 `methods` 不进目录 |
| E02 | `report_chapter_support.py` `_REQUIREMENTS`、`_TEMPLATE_EMPHASIS` | 方法选择模板追加 `method_comparison.selection` |
| E03 | `report_chapter_support.py` `_section_may_cite`、`_requirement_status`、`_disposition` | 方法比较不能借用其他条目；空断言变成 `bounded`；预检仍可放行 |
| E04 | `reader_report_pipeline.py` `_generate_for_operation`、`_packets_for_writing` | v2 只用共享包；`bounded` 不阻止写作 |
| E05 | `prompts/reader_report/section.v1.md` | 锚点必须来自目录，claim 不能为空 |
| E06 | `reader_report_llm.py` `write_one` | 每章一轮本地重试；失败不向外抛原始种类 |
| E07 | `reader_report_pipeline.py` `write_section`、`_classify_paid_failure`、`_stage` | 没有 `request_state` 时预约写成 `unknown`，异常句子被替换 |
| E08 | `report_generation_stage.py` `sanitize_generation_stage_error_summary` | 阶段摘要不再保留原因 |
| E09 | `report_writer.py` `_open_report_recovery`、`_recovery_failure_code` | 指纹不含章节内容；其余文本变成 `GENERATION_INTERNAL_ERROR` |
| E10 | `report_recovery_service.py` `decide` | 只有未知传输码才要求确认重复扣费 |
| E11 | `report_context.py` `source_fingerprint`；`report_writer.py` 种子写入 | 种子时间戳改变操作键，使上一次未知预约失效 |
| E12 | `execution_service.py` `_stream_graph` | 节点更新会发布完成事件 |

## 10. 本次没有闭合的问题

- 计划第 5 节要求的新运行和一次成功恢复都还没有达到。本任务不能当作那次验收。
- 模型正文的具体失败种类未能还原，见第 7 节。
- 中文转述用例、运行日志缺口、大仓库容量，以及任务 `b56d6c99ad3c4c8b98158758901df50c`，都不在这次失败链上。
- 工作树接口已停止。等待中的恢复中断还在库里，本调查没有放行。

## 11. 可分开讨论的问题

| 编号 | 问题 | 证据等级 |
|---|---|---|
| RPT-001 | 方法比较在零锚点时仍调用 `report.section` | 已证实 |
| RPT-002 | `method_comparison.selection` 没有目录来源 | 已证实 |
| RPT-003 | 方法评估的 `methods` 载荷没有变成 claims，比较要求因此为空 | 已证实 |
| RPT-004 | 空断言记为 `bounded`，v2 预检不拦截 | 已证实 |
| RPT-005 | 章节失败被收成 `unknown` 和 `GENERATION_INTERNAL_ERROR`，原始种类丢失 | 已证实 |
| RPT-006 | 执行摘要种子的时间戳使新操作绕过未知预约 | 已证实 |
| RPT-007 | 该失败码不要求确认重复扣费，分类表却要求人工复核 | 已证实 |
| RPT-008 | 无快照时，`report_writer` 仍可能出现完成事件 | 已证实 |
| RPT-009 | `report_generation_operations` 失败后仍保持 `running` | 已证实 |
| RPT-010 | 矛盾与缺口章同样零锚点，位于方法比较之后 | 投影已证实，本次未运行到 |
| RPT-011 | 论文检索的嵌入 404 被节点完成状态盖住 | 已证实，与 RPT-001 不是同一故障 |
