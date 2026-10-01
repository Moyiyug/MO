# 仓库摄取恢复后的 evidence_items 并发写入冲突调查

> 2026-10-01：下面是 09-24 的调查记录。串行路由和检查点失败只记一次，已在随后的主目录跟进提交里落地。本文不改写当时的证据。

> 日期：2026-09-24；代码基线：`07b8542`。调查任务：`28f501870fe84aa6badfcb82fb6e54e7`。
> 本次仅调查、离线复现与修复方向说明。未修改产品代码，未恢复真实任务，未调用真实仓库/embedding/模型。

## 1. 结论

**根因已确认：仓库摄取节点的动态自跳转与图中原有固定后继边同时生效，使本应串行的 `repo_ingest` 和 `code_understanding` 并行执行，随后同时写入只允许单次更新的 `evidence_items`。**

这不是上次 SSE 数据库连接池问题复发，也不能仅归结为 `evidence_items` 少了一个 `Annotated`。

另外确认两项伴随问题：

1. `_stream_graph` 捕获错误后再次调用同一个失败的 `graph.aget_state(config)`，于是错误处理自身再次抛错，形成用户提供的两层 traceback。最终外层 `_resume` 写入 FAILED，本次任务确实已正常落为失败状态。
2. 第五个仓库的建卡返回 `MODEL_RESPONSE_INVALID`，原流程应保留成果并进入复核/审批。动态路由冲突使该恢复过程转为整个图失败；模型输出问题与图状态冲突需要分别处理。

## 2. 本次任务的真实进展

本地业务库只读结果：任务状态 `FAILED`，执行租约已无记录，两次扩容审批均已 resolved。

| 仓库 | 索引 | 卡片 / 发布 |
|---|---|---|
| huggingface/pytorch-image-models | completed | completed / completed |
| facebookresearch/detectron2 | completed | completed / completed |
| openai/CLIP | completed | completed / completed |
| microsoft/Swin-Transformer | completed | completed / completed |
| ultralytics/ultralytics | completed | needs_review / pending；`MODEL_RESPONSE_INVALID` |

因此，并非五个仓库都调研失败。前四个仓库成品仍在，第五个的快照和候选索引也已保留，只是尚无已发布卡片。没有原始供应商响应证据，不能进一步断言第五仓库具体属于空回复、截断或 schema 不匹配。

关键时间线（北京时间 UTC+8）：

| 时间 / 事件序号 | 记录 | 解释 |
|---|---|---|
| 20:14:48，seq 21 | repo_ingest completed | 节点为下一次摄取/审批返回了 Command；不是所有仓库都完成 |
| 20:14:48，seq 22–25 | repo_ingest 与 code_understanding 同时 pending/running | 原有固定后继与动态自跳转均被调度 |
| 20:14:48，seq 27 | repo_ingest waiting_user | 等待第五仓库扩容审批 |
| 20:15:36，seq 28–31 | 两个节点再次同时 running | 审批恢复后继续同一并发步骤 |
| 20:15:39，seq 34 | code_understanding completed | 摄取尚未结束，代码理解已经产出 |
| 20:17:38，seq 36 | 第五仓库 index 4426/4426 | 索引完成 |
| 20:17:42 | 第五仓库 card needs_review | 建卡失败，本应进入复核路径 |
| 20:17:42，seq 37–38 | repo_ingest completed（4 仓库）→ execute_graph failed | 读取状态合并待写入数据时触发并发写入冲突 |

现有 completed 事件把“本轮节点调用返回”表达成了“逻辑阶段完成”，在自跳转路径中会误导界面。这是可观测性问题，不是并发冲突本身。

## 3. 源码与检查点证据

### 3.1 控制流冲突

[execute_graph.py:39](D:/MyProject/MO/apps/api/mo_api/workflows/execute_graph.py:39) 始终注册：

```python
graph.add_edge("repo_ingest", "code_understanding")
```

[repo_ingest.py:1434](D:/MyProject/MO/apps/api/mo_api/workflows/nodes/repo_ingest.py:1434) 及 1443、1461、1472 行，在已消费扩容批准后又遇到审批、或建卡重试再次失败等路径返回：

```python
return Command(update=_state_so_far(), goto=NODE_ID)
```

此处 `NODE_ID` 是 `repo_ingest`。`Command.goto` 只增加动态后继，不会撤销固定边；官方说明也明确指出混用时两个后继都会执行：[LangGraph Command 路由语义](https://docs.langchain.com/oss/python/langgraph/graph-api#update-and-goto)。

因此实际拓扑变为：

```text
repo_ingest 返回自跳转
  ├─ 动态边 → repo_ingest（继续摄取或准备新审批）
  └─ 固定边 → code_understanding（提前执行）
```

两者均从数据库重建完整证据列表并返回：摄取见 [repo_ingest.py:1268](D:/MyProject/MO/apps/api/mo_api/workflows/nodes/repo_ingest.py:1268)，代码理解见 [code_understanding.py:657](D:/MyProject/MO/apps/api/mo_api/workflows/nodes/code_understanding.py:657)。[MOState:24](D:/MyProject/MO/apps/api/mo_api/workflows/state.py:24) 的 `evidence_items` 是普通列表状态，按 LastValue 处理，只允许同一步一个写入。这一约束原本适合串行图。

Git 历史表明，自跳转相关代码在 9 月 22–23 日已出现；固定边更早存在。本次确认的是两种控制流的组合缺陷，不是 9 月 24 日 SSE 修复新增了一条并行边。

### 3.2 真实检查点确实有两个写入者

只读解析 `runtime/mo_execute_checkpoints.db`，线程为 `exec:28f501870fe84aa6badfcb82fb6e54e7`，最新 checkpoint：

```text
1f1b8118-941f-6fdc-8001-d5239d0e44f2
```

checkpoint 的 channel_values 同时包含 `branch:to:repo_ingest` 和 `branch:to:code_understanding`。该 checkpoint 的 pending writes 中：

| 节点任务 ID | 写入内容 | 归属依据 |
|---|---|---|
| `22de4dfc-f32b-b3d4-3acc-a5dfce905538` | `code_insights` 14 条、`evidence_items` 57 条、`branch:to:paper_research` | code_understanding |
| `4d2f7061-ae52-44d8-8d65-000ebd5902ed` | `repo_cards` 4 条、`ingested_repos` 4 条、`evidence_items` 57 条、两个后继 branch | repo_ingest |

两份 evidence_items 的序列化字节完全相同，SHA-256 均为 `6930aade031f43b0a1d8296fc82efba86979f57a43fed54fd0d02e88693e1622`。**即使内容相同，LastValue 也不接受同一步的两次更新。**因此不是某条证据正文损坏或格式不合法。

### 3.3 为什么异常处理中又报一次

[execution_service.py:1199](D:/MyProject/MO/apps/api/mo_api/services/execution_service.py:1199) 在收到节点输出后读取图状态。LangGraph 读取快照时会应用 pending writes，因此可以在 `aget_state` 而不仅是节点执行时触发本错误。

随后 [execution_service.py:1228](D:/MyProject/MO/apps/api/mo_api/services/execution_service.py:1228) 的 except 分支为了找出失败节点，又无保护地执行 `aget_state`，再次触发相同合并冲突。外层 `_resume` 最终调用 `_fail_task(..., "execute_graph", ...)`，这与 seq 38 一致。

所以“两次 traceback”并不表示两个独立根因，也不表示模型被重试两次。它是同一不一致检查点被读取了两次。

## 4. 离线复现与测试覆盖

使用当前安装的 LangGraph 1.2.4，临时诊断脚本：[probe.py](D:/MyProject/MO/runtime/diagnostics/graph-routing-20260924/probe.py)，结果：[result.json](D:/MyProject/MO/runtime/diagnostics/graph-routing-20260924/result.json)。全部使用内存 checkpointer 与确定性 fake 节点，没有真实数据库写入或模型调用。

| 变体 | 结果 |
|---|---|
| 当前生产 `build_execute_graph`，替换业务节点为 fake，触发一次自跳转 | 稳定出现相同 InvalidUpdateError；随后 aget_state 再次出现相同异常 |
| 保留错误拓扑，仅将 evidence_items 改为追加 reducer | 不再报该异常，但代码理解执行两次，其中一次提前；最终 4 条证据实际只有 1 个唯一 ID |
| 简化图中让摄取仅由 Command 决定去向，完成时再跳转到代码理解 | 摄取执行两轮后代码理解只执行一次；证据 1 条，aget_state 正常 |

最后一行是修复方向的最小原型，不是完整生产修复验收。[官方并发更新错误说明](https://docs.langchain.com/oss/python/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE) 中的 reducer 适用于真正需要合并的并行写入；本项目首先需要恢复串行依赖关系。

本轮还运行了两个现有测试模块，共 **9 个用例通过，退出码 0**：`test_execute_graph.py` 与 `test_repo_ingest_node_followthrough.py`。

覆盖缺口有明确代码依据：后一个模块的 `_graph()` 把摄取直接连到 END，没有能同时写证据的 code_understanding；前一个模块主要覆盖单仓库、克隆审批与顺序调用。它们没有把“多仓库扩容/再次建卡失败 + 自跳转 + 真实生产后继”组合起来。

实际命令（仓库根执行）：

```powershell
apps/api/.venv/Scripts/python.exe runtime/diagnostics/graph-routing-20260924/probe.py
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
apps/api/.venv/Scripts/python.exe -m pytest apps/api/mo_api/tests/unit/test_execute_graph.py apps/api/mo_api/tests/unit/test_repo_ingest_node_followthrough.py -q -ra -m 'not live_model' -p no:cacheprovider --basetemp runtime/diagnostics/graph-routing-20260924/pytest --junitxml runtime/diagnostics/graph-routing-20260924/pytest-results.xml
```

## 5. 建议的最小修复边界

这是调查后的建议，尚未实施，不是新的执行授权。

1. **P0：让摄取只有一种后继路由机制。**推荐在 execute_graph 注册一个很薄的摄取包装节点：原节点返回 Command 时原样转交；返回正常状态字典时包装成 `Command(update=result, goto="code_understanding")`。移除原来的固定 `repo_ingest → code_understanding` 边，保留节点名称、审批及既有状态 schema。普通完成、禁用/跳过、四处自跳转和 interrupt 都需测试，不能只删固定边而漏掉正常后继。
2. **P1：异常收尾不能依赖再次成功读取坏检查点。**`_stream_graph` 使用已知的最近节点名作默认归因；尝试读状态可以单独保护，读失败仍保留原始异常并调用 `_fail_task`。相关恢复入口读取检查点失败也应安全结束，避免错误处理再次遮蔽原错。
3. **P1：区分自跳转与阶段最终完成。**摄取仍需再次运行或等待审批时，不向 UI 宣称整个摄取已完成。保持原审批消费/持久化语义，不用“永远不 resolve 审批”来绕过问题。
4. **回归必须用生产图。**至少覆盖“仓库 A 扩容批准后遇到仓库 B 扩容”和“扩容批准后建卡失败”两种路径；断言摄取未结束时 code_understanding 调用为 0，最终只执行一次，证据唯一，aget_state 可重复读取。补上异常分支里 aget_state 也失败的用例，检查只写一次终态错误。

不建议把 `evidence_items` 直接改为 `Annotated[..., operator.add]` 作为此次修复：当前返回值是完整快照而非增量，追加会重复证据，而且保留提前执行和潜在重复模型请求。即使改为按 ID 去重的 reducer，错误的阶段依赖仍然存在。

## 6. 已失败任务的恢复限制

修正未来路由不会自动清除本任务检查点里**已经保存的两个触发器和冲突 pending writes**。因此不能直接把任务状态改回 EXECUTING 或反复批准/重启，期待旧检查点自行恢复。

后续恢复应单独在一致性备份副本中验证：选择无冲突的恢复边界或构建经过对账的新检查点，保留前四仓库已发布成果与第五仓库候选索引；第五仓库建卡重试仍需审批。提前生成的代码理解结果需要重新确认覆盖范围，不能把只有四仓库的结果直接当成五仓库最终分析。

本轮没有删除/修改检查点、撤销审批、修改真实状态或重做模型请求。确定的是控制流根因和当前成果边界；第五仓库模型返回具体为何无效、旧任务最佳恢复迁移方式仍需独立验证。
