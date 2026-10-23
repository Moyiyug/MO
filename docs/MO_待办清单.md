# MO 待办清单（未完成 / 未修复）

更新时间：2026-10-23（UTC+8），对应分支 `feature/lens-studio-ui`。分步开发文档见 `docs/dev/p1-next4/README.md`。

## 零、P1 缺陷（优先于新功能修复）

来源：`docs/research/2026-10-21-agent-product-architecture-reference.md` 第 43–46 行（讨论优先级，已在 `6ffa94f` 代码上核对）。每项的分步开发文档见 `docs/dev/p1-next4/`。

- **P1-1 降级结论正文不同步**：`runtime._prepare_content` 在 claim 无证据时把 label 改为 `pending`，但返回的正文不变，`ConversationMessage` 也不保存 claim 标签，用户看不到结论已降级。→ `docs/dev/p1-next4/P1-1-pending-claim-visibility.md`
- **P1-2 来源 S 编号复用**：`notebook_service._next_ordinal` 取 `max(ordinal)+1`，删除末尾来源后再添加会复用编号；历史消息/笔记里的 `[S#.#]` 按当前编号解析，可能指向另一份资料。→ `P1-2-source-ordinal-reuse.md`
- **P1-3 只读最早 200 条消息**：`runtime._db_messages` 调 `page_messages(limit=200)` 并丢弃游标，`page_messages` 按 `seq` 升序；超过 200 条后最新问题与工具结果不进模型。→ `P1-3-latest-messages-window.md`
- **P1-4 引用只查标签存在**：Studio `validate_output` 对已带合法引用的段落只确认标签存在，citecheck 只核对无引用段落；论文卡 `verified` 只证明引文可定位、数字出现，查不出反向概括、错误因果或指标归属。→ `P1-4-citation-faithfulness.md`

## 一、新功能

分支 `feature/lens-studio-ui`（2026-10-23，UTC+8）已合入关注视角并完成「工程实践拆解」；论文来源与发现来源对话框由并行分支 `feature/p1-papers-discover` 负责。

- **关注视角**：已完成并合入。三档（工程思路 / 均衡 / 实现细节），新笔记本默认工程思路，旧笔记本保持均衡；视角指令放在请求末尾，不破坏前缀缓存。本轮修正了「所有档位都被强制写函数名和行号」的问题，工程档函数名密度下降约 90%。实测见 `docs/context/MO_Tech.md`「关注视角与工程实践拆解」。
- **Studio「工程实践拆解」**：已完成。第 7 个磁贴（kind `practices`），每节 1–2 个引用、按节检查依据，支持 docx 导出，遵循关注视角。
- **论文作为 Agent 来源**、**发现来源对话框**：见并行分支。

## 二、界面

5. ~~设置页其余学习偏好~~：已完成。关注视角、水平、回复长度、导师模式都可全局保存，只影响之后新建的笔记本（迁移 0010）。
6. ~~Codex 式审批弹窗~~：已完成。待审批时弹出阻塞式对话框（键盘可操作、多项排队显示 1 / N、刷新后恢复），消息流只保留紧凑记录。
7. ~~更多 Key 的页面配置~~：已完成。GitHub、Semantic Scholar、OpenAlex Key 加密保存在设置页，优先于 .env，调用时读取、无需重启，支持测试按钮。
8. ~~Lint 遗留~~：已修复（分支 `fix/known-issues-1023`）。eslint 0 error / 0 warning：设置路由拆到 `SettingsLayout.tsx` 与 `settingsSections.ts`，AgentComposer 改为直接写 DOM 属性，`useElapsed` 改用 `useSyncExternalStore` 时钟，TaskListView 用 `useMemo`。

已完成（不再列入待办）：对比页及其余页面已统一为谷歌 M3 风格（欢迎页除外）；样稿中的任务列表、新建任务、计划页、报告页已实现。

## 三、已知问题

9. **调用链稳定性**：yolov5 和 ultralytics 每次生成的路径数在 2 条和 3 条之间变化。
10. **数据库会话风险**：报告、事件、决策、计划、产出几个接口在等待模型时仍持有数据库会话，并发时可能卡住（Studio、引导学习、添加来源已修复）。
11. **Agent 首轮缓存命中率约 15%**：首次读取报告和证据（约 3.7 万字）排在用户问题之后。可行改法是提问前预置绑定任务的摘要，但会改变 Agent 行为，未改。
12. **报告大纲提示尾部的「产出摘要」**每次都未命中缓存。
13. ~~报告模板句~~：已修复（分支 `fix/known-issues-1023`）。原因是论文来源的句子缺「论文」引用被拒、`128维` 这类贴着汉字的数字被误判为新数字、判定模型把「论文《…》」署名当成额外实体。改为给论文槽位加 `paper` 标记和引用规则、放行槽位原文里的数字、判定提示说明署名与翻译不算新增断言。同样 6 次重写对比：首轮被拒（paper_subject + number）22 → 2 句，降级模板句 3 → 1，共享前缀保持开启，缓存命中 92.8% → 93.1%。
14. ~~意图判断~~：已修复（分支 `fix/known-issues-1023`）。论文侦察完成后的重写卡会读取同一轮的「先别改报告」意图；真实 DeepSeek 对话只出现补证据审批，不再提出重写。
15. **测试环境依赖**：未安装 gpt-researcher（`langchain_classic`），`test_research_worker::test_isolated_switch_calls_the_client_and_skips_the_env_swap` 失败，`test_gpt_researcher_adapter.py` 无法导入。
16. ~~失败任务恢复额度偏小~~：已修复（分支 `fix/known-issues-1023`）。建议额度改为 24 次调用 / 48 次传输 / 1200 秒；真实恢复的报告 69 句由模型写成、0 句降级（原来 0 句 / 28 句模板）。
17. ~~Key 保存与网页搜索并发~~：已修复（分支 `fix/known-issues-1023`）。恢复环境变量时跳过已被别处改写的变量，并补了测试。
21. ~~前端研究任务流程计时会错乱~~（原 18a「研究计时器乱序」合并于此）：已修复（分支 `fix/known-issues-1023`）。原因是计时按节点 id 共用（不同任务同名节点串时间），且等待审批后恢复运行仍从第一次开始计时。改为按任务+节点计时、重新进入运行时重新计时。
22. **研究报告废话太多、真实有效信息不足**（原 18b 合并于此，待讨论）：报告中套话和泛泛结论偏多，具体事实、数字和可操作信息偏少。改进方向需与用户讨论后再定，未实施。

## 四、暂停 / 待讨论

18. **PaperQA 剩余细节**：在 `05e56d2` 处暂停，具体范围待定。
19. **笔记本模式的核心科研功能**：用户认为仍有缺失，约定之后单独讨论。
20. **测试遗留数据**（未删除，等待确认）：
    - 任务 `9ba159ea`（误建）、`cbe4e409`（余额耗尽测试用）。
    - 对话 `ed248c81` 中一张未批准的重写卡。
    - API Key 实测留下的两条对话 `7b21ba9a…`、`bc910bea…`。
    - 界面截图时创建的两个空笔记本 `4b320688…`、`1705f85e…`。
