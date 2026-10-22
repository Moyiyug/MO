# MO 待办清单（未完成 / 未修复）

更新时间：2026-10-22（UTC+8），对应 master `6ffa94f`。只整理，未开始实施。分步开发文档见 `docs/dev/p1-next4/README.md`。

## 零、P1 缺陷（优先于新功能修复）

来源：`docs/research/2026-10-21-agent-product-architecture-reference.md` 第 43–46 行（讨论优先级，已在 `6ffa94f` 代码上核对）。每项的分步开发文档见 `docs/dev/p1-next4/`。

- **P1-1 降级结论正文不同步**：`runtime._prepare_content` 在 claim 无证据时把 label 改为 `pending`，但返回的正文不变，`ConversationMessage` 也不保存 claim 标签，用户看不到结论已降级。→ `docs/dev/p1-next4/P1-1-pending-claim-visibility.md`
- **P1-2 来源 S 编号复用**：`notebook_service._next_ordinal` 取 `max(ordinal)+1`，删除末尾来源后再添加会复用编号；历史消息/笔记里的 `[S#.#]` 按当前编号解析，可能指向另一份资料。→ `P1-2-source-ordinal-reuse.md`
- **P1-3 只读最早 200 条消息**：`runtime._db_messages` 调 `page_messages(limit=200)` 并丢弃游标，`page_messages` 按 `seq` 升序；超过 200 条后最新问题与工具结果不进模型。→ `P1-3-latest-messages-window.md`
- **P1-4 引用只查标签存在**：Studio `validate_output` 对已带合法引用的段落只确认标签存在，citecheck 只核对无引用段落；论文卡 `verified` 只证明引文可定位、数字出现，查不出反向概括、错误因果或指标归属。→ `P1-4-citation-faithfulness.md`
更新时间：2026-10-22（UTC+8）。关注视角主链路已在分支 `codex/notebook-focus-lens` 实现；独立复核修复了前端布局，并指出审批恢复和真实效果还有缺口。其余三项新功能仍待定。

## 一、新功能（其余三项继续待定）

完整方案见 `docs/plans/next4/PLAN.md`（已复制进仓库；截图等附件仍在 `/workspace/p5/plans/next4/`）。推荐顺序：1 → 3 → 4。
原四项方案见 `/workspace/p5/plans/next4/PLAN.md`（不在仓库内）。关注视角原交接见 [验收说明](maintenance/2026-10-22-notebook-lens-acceptance.md)，当前结论以 [独立复核](maintenance/2026-10-22-notebook-lens-review.md) 为准。下面三项未纳入这次开发。

**关注视角整改**：R01～R05 的离线修复已在本分支提交。审批恢复会在领取已批准工具前拦住无法识别的快照；响应协议不再把内部信封留在正文；无 run log 的复现成功不会改成 pending 后仍展示；评测保存 Guided 的公开字段并追加每次尝试；事实硬门禁先于风格分；尾句按证据范围表述保证。真实模型矩阵还没有跑。当前结论见 [整改验收](maintenance/2026-10-22-notebook-lens-remediation-acceptance.md)。离线通过，真实效果待验收。

1. **Studio「工程实践拆解」**：通俗、深入，证据不必逐句对应，支持导出 docx。
2. **论文作为 Agent 来源**：新增 `paper` 来源类型，按页切块并与代码共用检索；PaperQA 深读作为后续可选工具。需与现有框架兼容。
3. **发现来源对话框**：参考 NotebookLM，自动查找仓库和论文；仓库复用现有 repo discovery，论文新增按目标检索的薄封装，结果不进入对话前缀。目前只有按钮，点开后提示「即将推出」。

其余待决定的问题：
- 「工程实践拆解」做成第 7 个 Studio 磁贴，还是由「核心原理」切换而来（推荐第 7 个磁贴）。
- 任务详情页是否改成三栏布局（左阶段导航、中内容、右依据抽屉）。
- 论文来源检索方式（推荐 v1 按页切块共用检索，v2 再加 PaperQA）。
- 发现论文是否需要审批卡（推荐不需要）。
- 其他设置项是否也迁到同一套不破坏缓存的机制。
- 发现来源入口是否放在对话框里。

## 二、界面

5. **设置页其余学习偏好**：关注视角已可保存，且只影响之后新建的笔记本。全局水平、回答长度、导师模式仍未实施。
6. **Codex 式审批弹窗**：数据变更类操作改为弹窗挡住输入、等待用户决定，替代消息流里的审批卡。约定在 Agent 功能全部稳定后再做。
7. **更多 Key 的页面配置**：GitHub token、Semantic Scholar、OpenAlex 的 Key 目前只在启动时读取一次，修改需要重启，尚未放进设置页。
8. **Lint 遗留**：与 master `6ffa94f` 相同的 5 个 error、2 个 warning 尚未处理。`AgentComposer.tsx` 卡片高度 effect 的 setState 在 master 是第 286 行，本分支是第 294 行。另外是 `router.tsx`、`SettingsView.tsx` 的 react-refresh 导出，以及 `useElapsed.ts:45` 的 effect setState。`TaskListView.tsx` 有 2 个 warning。

已完成（不再列入待办）：对比页及其余页面已统一为谷歌 M3 风格（欢迎页除外）；样稿中的任务列表、新建任务、计划页、报告页已实现。

## 三、已知问题

9. **调用链稳定性**：yolov5 和 ultralytics 每次生成的路径数在 2 条和 3 条之间变化。
10. **数据库会话风险**：报告、事件、决策、计划、产出几个接口在等待模型时仍持有数据库会话，并发时可能卡住（Studio、引导学习、添加来源已修复）。
11. **Agent 首轮缓存命中率约 15%**：首次读取报告和证据（约 3.7 万字）排在用户问题之后。可行改法是提问前预置绑定任务的摘要，但会改变 Agent 行为，未改。
12. **报告大纲提示尾部的「产出摘要」**每次都未命中缓存。
13. **报告模板句**：共享前缀缓存改造后，每份报告中套模板的句子由 0–1 句变为 1–3 句，样本较少，需继续观察。
14. **意图判断**：用户要求「只补证据、先别改报告」时，Agent 仍提出了重写申请。
15. **测试环境依赖**：未安装 gpt-researcher（`langchain_classic`），`test_research_worker::test_isolated_switch_calls_the_client_and_skips_the_env_swap` 失败，`test_gpt_researcher_adapter.py` 无法导入。
16. **失败任务恢复额度偏小**：恢复失败任务时重试只允许 2 次模型调用，补出的报告几乎全是模板句。
17. **Key 保存与网页搜索并发**：网页搜索进行中保存新 Key，搜索结束时可能把旧的向量化 Key 写回环境。只在时间恰好重叠时出现。

## 四、暂停 / 待讨论

18. **PaperQA 剩余细节**：在 `05e56d2` 处暂停，具体范围待定。
19. **笔记本模式的核心科研功能**：用户认为仍有缺失，约定之后单独讨论。
20. **测试遗留数据**（未删除，等待确认）：
    - 任务 `9ba159ea`（误建）、`cbe4e409`（余额耗尽测试用）。
    - 对话 `ed248c81` 中一张未批准的重写卡。
    - API Key 实测留下的两条对话 `7b21ba9a…`、`bc910bea…`。
    - 界面截图时创建的两个空笔记本 `4b320688…`、`1705f85e…`。
