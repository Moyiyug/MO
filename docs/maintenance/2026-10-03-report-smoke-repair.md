# 2026-10-03 报告烟测修复与续跑记录

> 持续更新：2026-10-06；本文件记录同一次修复与烟测续跑，历史尝试按时间保留。

## 范围与当前结果

- 对象：2026-10-01 真实任务 `30f3b8d4f283471cb2cacaca8609d120`，话题“机器学习的图像识别框架”，仓库 keras、detectron2、ml-cvnets。
- 基线：主目录 `213fa74`，包含 Grok 已合并的报告与摄取修复。本轮修补实际失败路径，没有重建报告框架。
- 从原工作树只读备份业务库及两个 checkpoint 库到 `output/smoke-20261002/runtime/`。API 只使用此副本，原任务数据未修改，三个仓库没有再次摄取。
- **该真实任务的报告链路已通过，并完成重启复验**：生成、最终复审、版本确认、导出成功；DONE / reader_ready / confirmed v1，八章、最终阻断 0。补齐版本证据索引门槛后再次烟测退出 0，118 条可读、0 未解析。累计 **129 次逻辑调用 / 155 次传输**，0 未知请求，实际烟测 **2948 秒**，在用户批准的 **140/210、120 分钟**内。仅使用同一三仓任务与 api.deepseek.com；原业务库和既有摄取未重做。历史授权及失败记录保留，不能将本次恢复链验收扩展为全新摄取或所有任务稳定性保证。
- 自动审批曾两次拒绝放开网络的 API 启动。用户随后明确回复“允许上述数据发送至 api.deepseek.com，并使用现有 API key”，审批已通过，真实调用已恢复。没有再次请求同一授权，没有绕过拒绝。下面保留此前受限调用的历史记录。

## 逐项问题与修复

| 编号 | 模块与实际断点 | 本轮修复 | 验证边界 |
|---|---|---|---|
| OCT03-01 | V2 章节写作：给模型的可选锚点未明确 `allowed_uses`；句子门禁在修订前中止，复用坏草稿反复失败 | prompt 给出允许用途；普通支持用途冲突按精确句子坐标进入一次有界修订，写作后与编辑后各有独立持久阶段 | 使用真实支持策略的离线用例通过；八章真实支持用途修订已通过，整链验收仍待完成 |
| OCT03-02 | `apply_v2_production_revision` 只替换文本，旧 kind / anchors 留存，无法修复用途冲突 | 对候选坐标先校验冻结 packet / catalog，文本、类型、锚点原子合并；未授权位置保持不变；重绑 hash | 包外引用仍拒绝；夸大主张仍被真实 validator 阻断 |
| OCT03-03 | 支持投影只取同一句的第一个锚点；校验读取整段；“成功标准优于基线”被当作已完成结果 | 校验全部锚点与当前句；明确的未来验收条件可作为 proposal，真实完成断言仍阻断 | 反向覆盖：无效第二锚点、实验已完成、结构句藏事实 |
| OCT03-04 | 类型冲突没有章节、准确坐标、输出失败分类，恢复动作与进度失真 | 保存输出契约失败和章节、坐标；按真实 typed code 投影恢复动作；两个新增修订阶段进入正确进度分区 | 恢复 / 进度回归覆盖 |
| OCT03-05 | 历史检查点 `next=()` 已到 END，SQL 却是 `resume_pending + EXECUTING`；`Command(resume=...)` 无动作 | 已批准且有显式执行意图的报告恢复，在 END 新建持久 report_writer 待执行节点；只续写报告 | 真实副本已从假运行转入报告，并在旧额度过期时正确停在 BUDGET_EXHAUSTED；真实 LangGraph 测试验证再次失败保留中断 |
| OCT03-06 | 烟测授权有 confirm/export 字段，但驱动未调用接口；恢复后仍用旧 WAITING 状态退出 | 恢复后重新读取；成功生成后显式进入待审阅、按版本确认、导出并保存 `report.md`；任一步失败非零退出 | API 驱动成功与失败用例；未声称真实导出通过 |
| OCT03-07 | 脚本把恢复审批指纹与报告内容指纹比较，两者不是同一对象；无审批上下文时又用快照指纹与自己比较 | 独立读取当前六类 artifact 的 type/id/version，与 snapshot 的六类引用规范化后比较；旧版本拒绝 | 覆盖恢复指纹不同但产物一致，以及新产物替换旧报告 |
| OCT03-08 | 每个新中断都会重新申请完整预算，重启也可能反复续额 | 同一烟测会话成功恢复一次后，遇到新中断停止，保留记录；后续须调查并按剩余额度重新给定范围 | 重启不叠加预算的反向用例；产品既有 SQL 预算仍控制每次付费请求 |
| OCT03-09 | 受限环境中真实模型请求上游不可用 | 保留安全错误、账本和恢复中断；获得明确接收方授权后启动联网 API | 已恢复真实调用，历史错误计入累计请求账本 |
| OCT03-10 | compact JSON 物化阶段按字段强制重写类型：misconception→teaching、project_implication→proposal、limitation→limitation，抹掉模型合法的 source_attributed_claim | V2 保留非标题字段的语义类型，由真实支持策略校验；legacy 保持兼容转换 | 写作器生产路径的类型转换用例通过，真实三个章节的支持修订已通过 |
| OCT03-11 | 再次执行时两张 operation 仍为 needs_review，且进度把已开始执行的 resume_pending 当成等待 | 仅在 SQL 审批、匹配显式执行意图与 EXECUTING 同时满足时重开 operation；进度不再显示已消费的旧审批 | 79 项相关回归通过；真实恢复显示 running 且不显示旧审批 |
| OCT03-12 | 通用修订反馈强调 source_attribution，容易被用于只允许 assertion / planned_action 的章节 | 对不含 source_attribution 的章节明确列出允许用途与句子类型，要求改写内容和引用，不能只换标签 | 决策路径真实修订已通过 |
| OCT03-13 | source-only 章节修订仍返回原来的宽泛限制断言，引用的单仓库观察不能支持全体仓库及任务运行结论 | 明确仅允许来源归因；反馈携带错误位置、原文、kind 与原引用的来源主题，要求窄化主张并选择合法完整锚点 | 反馈用例先失败再通过，10 项回归通过；真实 limitations_and_references 修订通过并进入 grounding |
| OCT03-14 | grounding 审查授权了标题修订，但 `units_from_draft` / `_server_unit_id` 未包含 title，合法修订一律 UNIT_NOT_AUTHORIZED | 将标题纳入服务端单元、指纹、坐标映射与原子物化；继续执行候选支持校验 | 实际候选单独修改标题重现失败，其他字段可通过；新增标题正反例 RED→GREEN，21 项相关回归通过 |
| OCT03-15 | 实验计划章按审查删除无支持的教学示例，但生产适配层要求旧位置全部保留，没有接通底层可选单元删除 | 只允许移除全部旧坐标均获授权的可选字段；正文、元数据、锚点同步移除；必需段落及有歧义的部分删除继续拒绝 | 真实候选只读重放通过并保留三段必需正文；71 项相关回归通过，真实实验计划章改写完成 |
| OCT03-16 | 决策路径正文重写连续两次返回重复 JSON 键，原格式反馈只有错误类型，没有具体的序列化纠正要求 | 仅在重复键短修订中明确要求每键一次、只用 compact sentence_bindings、禁止重复旧版元数据；仍只允许一次本地修订 | 两个反馈正反用例 RED→GREEN，90 项 LLM 回归通过；真实短修订输出可解析，后续用途校验仍拒绝不合规内容 |
| OCT03-17 | 支持用途初次修订已正确，但 grounding 要求说明“来自模型推断”时又诱导模型使用 source_attributed_claim，实际选中行只允许 assertion | grounding 前后修订均带冻结 packet 的合法用途提示，明确注明来源不意味着改变句子用途；assertion 行可以 claim 类型注明来源 | 实际候选的 limitation 位置独立重放定位；53 项回归通过；真实决策路径修订完成 |
| OCT04-18 | 旧操作级 128 条计数把阶段预占和 logical 元数据双计，还计入 not_sent；63 条已响应阶段 + 63 条 logical 行 + 2 条未发送恰好触顶，新批准额度尚有剩余却停止 | 旧上限只计非 logical 且非 not_sent 的阶段尝试；真实 grant 的逻辑/传输限制不变，reserved/unknown 仍占用额度 | 新例 RED→GREEN，预算与阶段身份 37 passed；后续恢复组见下一项 |
| OCT04-19 | 旧预算在插入 reservation 前拒绝，stage 保存 not_sent，但没有 reservation 行，导致后续恢复被误判为冲突 | 仅当保存的失败明确为发送前预算拒绝，且独立传输账本没有任何已收费/未知尝试时，重开同一阶段；仍重走预算门禁 | “可恢复未发送 / 不可恢复未知”用例 1 failed + 1 passed → 68 项预算、身份、恢复回归通过（跨中断计时 2591 秒） |
| OCT04-20 | 最终 validator 仅为 pending 行接通 V2 catalog；事实/来源观察仍查旧 ReportClaim ID，V2 支持 hash 和比较别名被误报 | 最终阶段携带按章冻结 packet；复用唯一别名解析及锚点投影，核对全部证据身份、当前任务、内容 hash、label 与 relationship；语义覆盖同时读取完整支持文本 | 原样离线回放消除 28 条身份误报；未知/重复别名、跨任务、章节外、篡改 label/证据仍失败 |
| OCT04-21 | 数值检查把 family-1 当测量值，却漏掉紧邻中文的数字；旧观测列表不覆盖计划限制及模型评分；中文翻译被英文语序检查误拒 | 统一数字 token 边界；V2 数量使用当前句精确绑定的支持/证据，核对值和单位，并要求当前版本完整逐绑定 grounding；中英翻译保留标识符、数字、单位和新增否定检查 | 153 项最终校验/数值回归通过；错误值、百分比/秒偷换单位、缺失或过期 grounding 均阻断 |
| OCT04-22 | 写作限制每句最多两个锚点，实际句子合并三仓信息造成漏引；最终复审仍有实际越界表述，管道只能退出，没有最后一次修复 | 增加独立持久的最终定点修复及复审阶段，反馈要求每句只叙述可完整引用的来源、明确静态模型评分、禁止跨维度拼接原因；随后重跑真实确定性门禁 | 本阶段尚待真实续跑；不会把 needs_revision 改为 pass，不修改业务库来抹除错误 |
| OCT04-23 | 旧最终门禁抛通用异常，已完成的本地校验被报告节点归成 UNKNOWN_LEGACY，恢复误要求重复扣费确认 | 新门禁携带 evidence 类 typed failure，request_state=not_sent；历史恢复 POST 仅在最新阶段为完成的本地阻断校验、全部传输/非元数据预占均确定且无后续工作时对账，保留原失败和校验 stage id | 真实副本只读证明成立；10 项分类/对账用例通过（包括未知请求、缺账本、后续请求/阶段的反向用例） |
| OCT04-24 | 历史 SQLite 日期混合带时区与不带时区，恢复对账比较抛 TypeError | 比较前统一为 UTC | 真实只读重现；时区用例 1 failed → 10 passed |
| OCT04-25 | 最终修复候选删除必需 limitation；后续 decision_path 又返回 ASSERTION_KIND_MISMATCH，原总反馈长度可能挤掉用途提示 | 不允许删除必需段落；按持久失败码把必需坐标/合法 kind 提示前置，仅改变实际失败章节的修订输入，已成功章节保持缓存可复用 | 方法对比、决策路径和局限章的真实重试已完成；整体审查仍未通过 |
| OCT05-26 | 最终复审结果按列表位置绑定。真实保存结果中，缺口章标题收到“推断分数缺少来源”的理由，正文缺论文/缺运行日志句收到其他内容的理由；按 12 个 anchor 切批还会拆开同一句的证据组 | 最终 V2 修复后复审采用 `indexed-bindings-v1`：服务器给出精确句子、kind、整句引用组及编号；模型必须回传编号，返回顺序不再决定归属。漏号、重号、未知编号或 unsupported 不可 pass/消除旧问题；整句证据组不跨批 | 原实现新用例 9 failed / 1 passed，修复后新增组 13 passed；真实模型是否正确理解新输入仍待验证，不把旧理由全部定性为误报 |
| OCT05-27 | 准备新审查契约时，注入 prompt loader 会覆盖附加系统指令，导致缓存文本与实际发送文本不同 | `PromptRequest` 显式保留可信 `system_suffix`，注入 loader 后重新组合并计算版本；支持文本仍只在不可信用户数据中 | 精确发送文本用例先失败，修正后通过；旧契约文本不变，原任务只读缓存重放仍到达最终确定性校验 |
| OCT05-28 | 审查反馈附带大量 evidence ID，超过 4000 字符后实际纠正指令可能被挤掉；编号复审偶发漏项；中英摘要被要求逐字复述全部来源 | 新有界 final_feedback 阶段只携带准确坐标和纠正原因；漏项最多一次格式修订，仍不完整则失败；明确忠实翻译和省略无关独立分句的边界 | 71 项回归通过；真实 8 章修订及 8 批复审完成，但部分模型输出仍原样保留不支持的附加结论，因此未过最终门禁 |
| OCT05-29 | 确定性语义检查把“非常”当作“非”的否定；pytest-based 与 pytest 不匹配；less ideal 的“不太适合”翻译被拒 | 排除“非常”；仅为 -based 复合词补基础词；只在当前精确单个来源含 less ideal/less suitable 时允许相应减弱表达，仍需当前完整绑定复审 | 3 个正例先失败、反例保持通过；187 项语义、数值、失败回放回归通过，新增实体/数值/否定翻转仍被拒 |
| OCT05-30 | 关系支持文本为实体 ID，模型审查缺少冻结 artifact 的名称映射而误判不是 keras；普通改写忽略已有逐句反馈 | 最终一次 precise 修复附冻结实体 ID/name/type 及 artifact 版本；纠正原因按句结构化；写作保留完整 SupportEntry 文本和引用身份、去掉重复 evidence 正文，后续复审仍读取完整引用来源；独立 recipe 走配置的 THINKING/HIGH | 已完成只读缓存重放，未改前序已收费阶段输入；新路径仍须真实复审、确定性门禁与质量门禁，不自动改 pass；实际续跑待记录 |
| OCT05-31 | precise 实验计划候选把 project_implication 移入 p3 并清空原字段；服务端只允许删除 teaching_example / follow_up_question，提示却漏列 project_implication / misconception_correction 等已有必需单元 | 保留删除门禁，针对同阶段持久 UNIT_NOT_AUTHORIZED 的章节在恢复反馈中前置完整保留规则，并按现有可选字段策略逐项标 required；不能用移动正文替代原坐标 | 原候选与旧稿只读对比确认唯一缺失坐标是 project_implication[0]；新用例 1 failed / 1 passed → 55 项修订/管道回归通过（54.10 秒）。只读重放复用前五章，到实验章才出现新请求输入 |
| OCT05-32 | 单操作旧 `maximum=128` 在累计 128 个实际阶段预占时挡住新批准 grant；本轮累计才 113/132，剩余授权未耗尽 | 旧阶段预占有 grant_id 时按该 grant 计数，无 grant 时保留原操作总上限；完整历史用量不删除。实际发送仍由 durable grant 的逻辑/传输/时长门禁跨 operation 统一计费，未知请求防重发不变 | 新显式审批续额用例重现失败；同时覆盖同 grant 超限、无 grant 总上限及跨 operation 不能绕过真实传输额度；回归结果待记录 |
| OCT05-33 | 精确复审后的确定性门禁仍把 YAML-based / Sphinx-based 的基础实体与 flaky 的“不稳定”翻译误认为新增实体或否定 | 仅补充已绑定来源中 -based 基础实体；仅当单一主来源含 flaky/unstable 时归一化“不稳定”，其余实体、数值、单位与否定约束保留 | 新例 3 failed / 4 passed → 相关 55 passed；原样回放移除方法章两条误报，其他真实阻断仍保留 |
| OCT05-34 | 整章重写仍原样保留研究版图三句越界解释及内部 ID；问题章三项准则只绑定两条支持；实验章另有逐绑定驳回 | 最后增加有界文本补丁（每轮最多 16 句）：模型仅返回精确坐标与替换文本，保留原 kind/anchors，过真实支持策略，再只复审改动章节，最终全量确定性校验；不得直接改 pass | 新模块 RED 6 failed → 55 项相关验证通过；管道/prompt 初跑 129 passed / 1 failed（缺受众/schema 标题），修正后相关 92 项通过；新管道真实支持门禁用例 10 passed（6.92 秒） |
| OCT05-35 | 新局部纠正若仅按位置收集驳回会混入旧句意见；缓存返回整份草稿却只覆盖目标句输入，可能恢复旧的未编辑内容 | 收集驳回须同时匹配当前句 hash、claim、evidence 和 relationship；输入包含全部当前章节指纹，任一未编辑章节变化也使旧补丁缓存失效 | 两个新反例 RED 2 failed，修复后包含于 92 项绿色组；这是开发中识别并封住的风险，不声称本次已发生旧稿覆盖 |
| OCT05-36 | 模型已把关系 ID 改为冻结实体名称，但最终 validator 未展开同一映射；两条已批准范围合并后的原样否定分句被一律拒绝 | 仅按同任务、相同 artifact id/version、关系 pointer 和 value_hash 展开该条关系两端的唯一实体名；范围否定的每个分句必须原样存在于自身批准来源，再保留数值/实体/完成断言门禁及精确 grounding | 原样只读重放：五条误报归零，实验章真实驳回仍阻断；新增正确映射、版本/任务/hash/关系篡改、歧义映射以及借用否定/新增数字反例 |
| OCT05-37 | 第一次文本纠正删掉实验建议的必要条件，新复审还发现同章未改段落的混合内容，单次补丁不能覆盖新发现 | 最后文本纠正阶段最终限定最多三轮，每轮基于新的完整草稿、当前意见独立缓存与复审；总预算、审批、必需单元及终态门禁不变，三轮后仍失败则停止 | 第二轮输入只含 experiment_plan 两句，第三轮仅一句；没有新增整章重写、未降低审核标准 |
| OCT05-38 | 实验建议出现审查反转：先要求删除“条件成立”，后又以丢失该条件和“优先评估”拒绝；原始 SupportEntry 实际含这两个短语，模型却声称来源未含 | 最后文本复审新增 `frozen-plan-v1` 上下文：逐句附精确 `authorized_plan_support`、完整条件、origin 与允许用途；要求按待检验计划审查，已完成事实和无条件推荐仍拒绝；完整原始证据及其引用全部保留 | 原文与实际发送材料只读核对确认反转，不能断言模型内部原因；新例 2 failed → 66 passed（38.24 秒），4 个发送/缓存一致性用例通过（2.20 秒）；真实结果待记录 |

没有把教学、局限或实验建议自动改标签放行；生成内容仍必须经过支持用途校验、grounding、真实确定性验证与质量门禁。没有弱化 PlanMode、审批后显式 execute、未知费用停止规则。

### 2026-10-04 最终门禁追加验证

- 153 项校验/数值回归通过（102.77 秒）；68 项最终修复、管道与进度回归通过（63.27 秒）。
- 扩展生产失败回放后为 **299 passed / 1 failed**（230.70 秒）：`test_chinese_negation_reversal_is_rejected` 发现跨语言修复误允许从不相关片段借用否定词。没有忽略该失败；修正为旧接口维持保守否定规则，V2 只有精确单个支持行自身含否定时才可进入当前完整绑定复审。修正后相关回放与新增用例 **41 passed**（24.28 秒）。
- `live-20261004-final-validation` 在恢复接口 422 停止，没有模型请求；`final-recovery` 修好分类后已执行，结论、问题界定、研究版图完成；`required-units` 又完成方法对比、证据缺口、实验计划，决策路径类型冲突仍被阻断。累计 **72 逻辑 / 82 传输**；尚无 reader-ready 快照、确认或导出。
- 已请求提高累计额度至 120/180；收到明确答复前仍执行原 80/120 上限。此处不把申请视为授权。
- `live-20261004-final-kind` 最后使用原额度内的 8 次逻辑调用，决策路径和局限章修订完成、6 批新复审完成；在 `grounding_review_final_repair` 发送前预算拒绝，累计 80/90，驱动退出 3。尚有未解决的内容问题，不能把章节修订完成写成报告通过。
- 前述否定词修正后的 9 文件集中回归：**302 passed，239.63 秒**，日志 `output/smoke-20261002/final-gate-r2.log`。这是离线回归，不是 live 验收。

### 2026-10-05 复审输入与绑定修复

- PRD F-011、F-012、F-019；保留 R-001～R-004。只改变最终 V2 修复后复审的内部模型契约，不更改前端响应、证据真相或审批额度。
- 工程证据：`output/smoke-20261002/final-grounding-audit.json` 保存每条旧判断对应的当前句子。理由错位已在持久结果中观察到；“模型依照正文顺序返回而非 anchor 顺序”属于原因推断，不能声称已读取模型的内部判断过程。离线乱序响应已确定性复现原服务按位置错绑。
- 新审查材料只保留本句实际引用的完整支持行与其证据；唯一别名走既有 `_unique_support_id`，未知/歧义别名拒绝。完整支持文本、来源、允许用途、标签和不确定性均保留，不截断来源来换取通过。超过单批上限的单句证据组在请求前拒绝，不能拆组后失去上下文。
- 新协议限 `grounding_review_final_repair` 的 V2 路径；前序已完成收费阶段及 legacy/shadow 兼容路径保留原输入协议。原任务只读缓存重放仍成功到达 `deterministic_validation`，无模型调用、无业务库写入。新最终复审 prompt 的输入指纹变化，因此旧 6 批结果不能伪装为新协议验收，续跑需重新完成这轮复审。
- 先验证失败：新组 **9 failed / 1 passed**。首次修复验证 **1 failed / 9 passed**：测试夹具误把无关行设为重复别名，修正夹具，并新增未知/歧义别名拒绝用例。随后发现 prompt loader 丢失附加指令，精确发送文本用例复现失败；相应集中组为 **202 passed / 1 failed**（172.46 秒）。修正 loader 后新增组 **13 passed**（12.41 秒）。这些失败保留，不当作绿色基线。
- 最新集中回归 **226 passed，174.29 秒，退出 0**；没有 failed/skip/xfail。范围为 `test_report_grounding_items.py`、`test_reader_report_llm.py`、`test_reader_report_prompts.py`、`test_reader_report_pipeline.py`、`test_report_final_support.py`、`test_report_stage_identity.py` 和 `integration/test_report_closure_offline_chain.py`。使用现有 Python 环境，显式 `REPORT_READER_CONTRACT_MODE=v2`、`LITELLM_LOCAL_MODEL_COST_MAP=True`，pytest 参数 `-q -m "not live_model" -p no:cacheprovider --override-ini addopts= --basetemp output/smoke-20261002/pytest-grounding-final-gate --tb=short`，完整输出 `output/smoke-20261002/grounding-final-gate.log`。
- 问题账本 JSON、唯一编号、新增测试引用及相关文件 `git diff --check` 通过。额度仍为已批准 80/120，已用 80/90。未修改本地烟测助手的上限，未发出新付费请求，未生成合格报告。下一步须在明确新增额度后恢复同一任务，重新完成新契约复审；若仍有真实内容阻断，保留问题继续定位，不自动放行。

### 2026-10-05 新授权后的真实复审与定点纠正

- 明确收到“允许提高到120/180次并继续”后，助手按传输账本扣除历史累计用量，再为本轮恢复提供剩余额度；等待授权的空闲时间不计入实际运行时长。没有清空历史预算、改原库或重新摄取仓库。
- `live-20261005-indexed-review`：8 批编号复审完成，累计 88/98；定位到真正缺引和摘要误判并存，最终门禁阻断。`live-20261005-final-feedback`：追加 8 章修订与 8 批复审，累计 104/116，退出 3。过程包含格式短修订，传输数不等于逻辑调用数。
- 原始候选留在隔离输出 `model-diagnostics/`，证明部分 research_landscape 附加句在模型输出时已经未修正，并非管道合并丢失修改。研究版图的实体 ID/name 对应由当前冻结 artifact 核对，不能自行创造别名。
- 精确修复限定 V2，最多一次；`report.section_repair` / `report.grounding_precise` 使用现有角色绑定和 reasoning 设置，不硬编码供应商、不修改 `.env`。失败仍交由既有 recovery/审批处理。保留独立持久阶段是为了恢复与费用对账，不把多次失败隐藏成单次成功。
- 新测试先 2 failed / 1 passed，首次集中验证 120 passed / 1 failed（75.38 秒）：recipe 目录断言未同步新增两项，已补齐。另一次命令误指向不存在的 integration 管道测试文件，未运行用例，不计通过数。后续改用实际 unit 文件继续验证。
- 修正后的集中回归 **268 passed（190.89 秒）**，发送内容/缓存一致性三契约组 **3 passed / 14 deselected（3.11 秒）**，真实 validator 收口链、恢复与烟测 API 驱动 **35 passed（25.92 秒）**。各组均使用现有环境、关闭 pytest cache、独立 `--basetemp`；主组显式 V2、排除 live_model。日志依次为 `precise-green3.log`、`precise-transmission.log`、`precise-closure.log`，保存在本次隔离输出目录。无全量后端或前端验收声明。
- `live-20261005-precise`：前五章精确修订完成，实验章因 OCT05-31 停止，退出 3；累计 **110/128**，全部已发送请求确定为 response_recorded，无未知请求。原候选保存为 `precise-experiment-candidate.json`。补完反馈后 `live-20261005-precise-units` 使用剩余 **10/52** 继续，审批/execute 均由真实 API 处理，仍受累计预算约束。
- `live-20261005-precise-units`：实验计划和局限章完成，首批精确复审 pass、无 unsupported/issue；第二批发送前触发 OCT05-32 的旧上限，累计 **113/132**，无在途/未知请求，驱动 summary 退出 3，尚无最终快照。只读核对旧阶段表：128 条 response_recorded、3 条 not_sent；保留所有历史行，不通过清库、重置 operation 或增大用户累计授权绕过。
- OCT05-32 新用例先 **1 failed / 17 deselected（1.81 秒）**；修复后预算执行、阶段身份和恢复生命周期 **69 passed（57.69 秒）**，日志 `grant-stage-green.log`，独立 basetemp。2026-10-05 下午继续时，旧隔离 API 进程已不存在，新进程重新加载代码；新会话 recovery / execute 均 200，剩余实际执行时长 5046 秒，等待用户期间的空闲时间未计费或扣时。

## 真实尝试账本

### 2026-10-06 收尾复核

- 上一轮 `live-20261005-plan-grounding` 已在北京时间 2026-10-05 22:05:43 完成真实 generate-report、confirm-report、export，三接口均 200；退出 0，generation_passed / review_export_passed 均 true，累计 **129/155**，最终确定性阻断 0。
- 2026-10-06 重启隔离 API 后，`live-20261006-restart-verification` 退出 0，重复导出 200；收费账本仍 129/155，0 未知请求。两份 Markdown 均 13096 字节、SHA-256 `0223d8816486664af8e1d5ab614db1fd277a445fc8ab566fec61aa0112073552`。API 返回 LF、Windows 保存 CRLF，诊断脚本先错误做跨形式字节比较，随后明确区分“文件字节一致”和“API 文本仅换行归一化后一致”；另一处诊断误用未序列化的 property `blocking_issue_codes`，改读真实 `blocking_issues` 后通过。
- 追加真实版本证据索引检查发现 **0 items / 118 unresolved**，故前述退出 0 仅证明旧脚本的生成确认导出门槛，不足以完成真实功能验收。根因 **OCT06-39**：writer 冻结完整证据在 `support_manifest.packets[*].evidence`，index 只读取旧顶层 `support_manifest.evidence`；同时 smoke 将任务 evidence 列表当作版本索引可读性的证据。
- 修复 index 读取既有 V2 包、核对任务/hash/跨包一致性并使用完整冻结元数据；原快照、确认记录和报告正文不改。补齐 smoke 的同任务/版本/快照索引成功条件。只读生产快照重放已为 **118 items / 0 unresolved**，其中 58 repo_file、60 model_inference，模型推断仍明确其来源性质。
- 新反例 **7 failed / 3 passed / 27 deselected（8.48 秒）**；首次集中组 **2 failed / 35 passed（29.47 秒）** 揭示缺失条目投影误包含已知跨任务 ID，以及旧“原始证据为空”门槛被无意替换，均已保留原边界修复后继续验证。
- 索引/烟测修复最终 **37 passed（27.98 秒）**，`index-green2.log`。重启加载后 `live-20261006-evidence-verified` 按补强门槛退出 0，重新导出成功；只读 `verify_acceptance.py` 验证七个 API 均 200、两张 operation completed、唯一 confirmed v1、118/0 索引、0 阻断、129/155 费用未增加。完整结构化摘要 `output/smoke-20261002/acceptance-20261006.json`；导出文件及 hash 与上轮相同。当前严格验收替代旧脚本的假绿判据，历史 summary 保留原始事实。

- `live-20261005-grant-scope`：剩余精确复审完成，最终门禁仍失败，累计 118/140；之后收到明确累计 140/210 授权。
- `live-20261005-sentence-correction`：一次句子补丁和三章复审完成，累计 **122/145**，全部 response_recorded，驱动退出 3；136 秒实际运行。内部编号与版图越界推论已移除，最终校验仍有 5 条词面误报与未通过的实验章复审，未有快照。修复 OCT05-36 后只读重放仅剩 `GROUNDING_CRITICAL_UNRESOLVED`。
- 本轮离线：句子纠正/真实支持门禁与收口、恢复、烟测 API 驱动 **86 passed（83.33 秒）**，`final-correction-gate.log`。名称/范围新例先 **7 failed / 22 deselected（5.13 秒）**；初次集中组 **6 failed / 60 passed（40.44 秒）** 为测试插入位置导致原函数末尾断言移入新函数、缺本地导入，已移回原位继续验证。失败记录不删除。
- 名称/范围组第二次为 **1 failed / 65 passed（55.33 秒）**，原因是反例直接修改冻结 Pydantic 字段；改为复制构造坏值后，最新 **66 passed（56.39 秒）**。`closing-pipeline.log` 的生产管道/prompt/真实离线收口与局部纠正组 **98 passed（84.78 秒）**。
- `live-20261005-final-conditions`：第二轮纠正完成，实验正文通过，建议的条件语气仍被复审拒绝；累计 **124/148**，实际 111 秒，退出 3。将最多文本纠正轮数明确设为 **3** 后，`conditional-proposal` 第三轮仍因审查反转阻断，累计 **126/151**，没有快照。三轮是整个最终补丁阶段的硬上限，后续恢复复用这些阶段，并不会按恢复次数重新发三轮收费调用。
- `live-20261005-plan-grounding`：针对 OCT05-38 更新最后复审输入，按剩余 14 次逻辑调用、59 次传输继续；原写作和补丁缓存保留。没有更换模型供应商或提高累计 140/210 的授权上限。

- 本地会话：`output/smoke-20261002/sessions/live-20261003-recovery/`；驱动摘要 `output/smoke-20261002/live-summary.json`。
- 恢复前：8 章已保存、20 个完成阶段、10 条历史模型账本、0 快照。只读重放原失败得到 20 个问题句、31 条问题码。
- 新 API 首先重现“EXECUTING 但 END 无工作”，修复后旧批准额度已过期，生成正确中断 `d3f536919d534a47bd162419bf6767d7`。
- 2026-10-03 01:21:39Z：POST recovery 与显式 POST execute 均为 200。批准上限为 40 次逻辑调用、60 次传输、7200 秒。
- 01:21:41Z：`conclusion / section_write` 停在上游不可用。新账本 4 行，其中 3 条 `response_recorded`（错误结果）、1 条 `not_sent`；不把错误响应视为成功文本，也不能据此声称免费。没有 `outcome_unknown` 行。
- 当次副本中断：`0ce8aa5956f24cceaced85a89b0d9cab`，状态 `WAITING_USER_APPROVAL`，code `MODEL_RETRYABLE_FAILURE`，快照为 0。
- 烟测摘要：`exit_code=3`、19 次 API 请求、`generation_passed=false`、`review_export_passed=false`。上述记录属于恢复验证，不是全新摄取验收。
- 后续继续时先查询 SQL reservation / transport 账本扣除本轮已占用额度；不得把上限重新当作每轮新增额度。prompt 内容改变会合法使章节缓存失效，但不重做仓库摄取。
- 用户明确授权联网后的会话 `live-20261003-network`（09:41:11Z 起）：从剩余 39 / 57 次额度执行，8 章重新生成成功；随后来源版图的支持修订失败，定位到 OCT03-10 的后端类型覆盖，未跳过门禁。
- 会话 `live-20261003-kinds`（09:49:21Z 起）：按账本剩余 31 / 48 次额度执行，`research_landscape`、`method_comparison`、`gaps_and_contradictions` 支持修订完成；`decision_path` 的限制句错误绑定到 planned_action，仍被拒绝。诊断输出保存在本地 `model-diagnostics/`，不入 Git。等待用户授权的空闲时间不计入 SmokeSession 的实际运行时长。
- 会话 `live-20261003-decision`（09:55:40Z 起）：剩余 28 / 44 次额度；决策路径通过，随后局限与参考资料章的四个位置仍未修复，退出 3，没有跳过校验。
- 会话 `live-20261003-source`（14:54:16Z 起）：剩余 24 / 40 次额度、6937 秒；局限章修订于 14:54:48Z 前通过，进入 grounding 审查。
- 14:56:45Z：8 批 grounding 完成，发现跨仓库证据混用、将相对限制强化为绝对结论等内容问题，进入定点重写。核心结论章候选被标题单元缺失误拒绝，停在 `UNIT_NOT_AUTHORIZED`。此时累计 27 次逻辑调用、31 次传输；未知费用状态为 0。
- 会话 `live-20261003-title`：修复标题单元后继续使用原上限内剩余额度。已提出累计上限扩展确认，收到同意前不改变 40/60 上限。
- 此会话五章 grounding 重写完成，实验计划章删除可选教学示例时触发 OCT03-15；累计 32 次逻辑调用、38 次传输，仍未有新快照。
- 会话 `live-20261003-delete`：实验计划章改写完成；决策路径两次模型输出包含重复键，按 `MODEL_OUTPUT_CONTRACT_INVALID / DUPLICATE_JSON_KEY` 停止。失败记录保留 `response_recorded` 与 `local_repair_used=true`，未当作内部错误，未放过格式门禁。
- 会话 `live-20261003-format`（15:14:55Z）：剩余 7 / 19 次；第二次格式修订后可解析，但决策路径限制句对 assertion 行用了 source_attributed_claim，OCT03-17 被真实校验拒绝。累计 33 次逻辑调用、43 次传输。
- 2026-10-04 继续时只读核对：累计仍为 33 / 43，所有已发送请求均为 response_recorded，无未知费用请求。grounding 反馈回归初跑 52 passed / 1 failed：夹具使用不受辅助函数支持的 assertion 参数，实际仍生成 source-only；改为明确构造 assertion 行后重跑。
- 会话 `live-20261004-ground-kind`（北京时间 10-04 07:48:01 起）：八章 grounding 后修订完成，pedagogy_review 完成；全局编辑发出前正确停止在 `BUDGET_EXHAUSTED`。累计 40 次逻辑调用、50 次传输（全为已知响应），未擅自提高预算。驱动 `exit_code=3`、210 次 API 读取/操作；`generation_passed=false`、`review_export_passed=false`。
- 最新恢复边界：`32ac85e93dff4ba3bb4c16ee5bee3087`，manifest `sha256:aeaefa124e2f5980bbadbc02270b8beacdc365f44369e05de6e010d5c0facc15`，plan version 2，phase editing。已向用户提出将累计上限提高到 80 / 120 次的确认，未收到确认前不继续付费调用。
- 用户随后明确回复“允许提高到80/120次并继续”。从累计已用 40 / 50 扣除后，会话 `live-20261004-editor` 以剩余 40 / 70 次额度恢复；仍限制同一接收方、同三个仓库、同一草稿用途及实际执行总时长 120 分钟。
- `live-20261004-editor`：全局编辑完成，7 批编辑后 grounding 完成，随后遇到 OCT04-18 的重复计数。累计为 48 / 58，并非新批准的 80 / 120 已耗尽；没有提高额度来掩盖计数错误。
- `live-20261004-budget-fix`：在 68 项回归通过后恢复，继续扣除此前 48 / 58 次用量。模型调用不在途时进程可停止，重启通过已保存阶段恢复，不直接修改业务状态或清除历史费用记录。
- 等待预算决定期间，对编辑前八章做只读词面检查，仍有 21 个待证据复审的句子位置（含中英表述差异和可能的范围问题）。该检查未携带最终逐句审查证明，不能把数量直接当作最终错误数，也不能声称内容已全部合格。本地结果为 `pre-editor-semantic-audit.json`；后续继续使用真实 grounding 与确定性门禁裁决。

## 验证记录

本轮新增行为均先复现失败，再修复，保留拒绝案例。实际运行使用已有虚拟环境、离线模型替身、生产 validator / checkpoint / API，以及独立 `--basetemp`，没有安装依赖。

- 初始句子恢复新用例：7 failed → 句子相关 26 passed。
- 支持 / 原子修订 / 历史失败回放：102 passed，64.12 秒。
- 恢复动作 / 进度 / 操作关闭：75 passed，57.61 秒。
- END 恢复：原实现模型调用仍为 1（应为 2）；仅 transient goto 仍无法保留新中断。最终使用持久待执行节点，用例通过。
- 驱动确认导出：3 failed + 1 passed → 43 passed（含原烟测规则）。随后补充审阅推进、预算续额与版本核对，见最终回归汇总。
- 集中 V2 回归：391 passed，268.57 秒，退出 0，无失败/跳过/xfail；覆盖 14 个文件（报告 LLM/prompt/pipeline、支持策略与修订、进度、历史回放、恢复生命周期、操作关闭、离线收口链、API 烟测驱动及脚本规则）。命令使用 `REPORT_READER_CONTRACT_MODE=v2`，`-q -p no:cacheprovider --override-ini addopts= --basetemp output/smoke-20261002/pytest-final-v2-complete --tb=short`，日志 `final-v2-complete.log`。这是 OCT03-10～12 之前的集中基线，后续增量结果单独记录。
- 最新驱动：46 passed，19.14 秒。问题账本历史边界用例：1 passed。第一次集中回归 386 passed / 3 failed：驱动读取期间本轮正在补充版本接口夹具，完成修改后重新执行整个集中组得到上述 391 passed，未忽略失败。
- 后续增量：operation / 进度 / 恢复 79 passed（59.48 秒）；LLM 物化 / 句子修订 / V2 支持 148 passed（97.23 秒）；source-only 修订反馈 1 failed → 10 passed（5.69 秒）。
- 标题及可选删除适配：71 passed（49.54 秒）；报告主流程、句子绑定与真实确定性验证：190 passed（142.93 秒）。
- 格式反馈完整 LLM 回归：90 passed（52.62 秒）；最新 grounding 反馈与主流程：53 passed（64.99 秒）。`git diff --check` 通过。

本轮未改前端、模型供应商路由、配置默认值或业务 schema。原调查 [2026-10-01 失败报告](2026-10-01-live-image-framework-smoke-failure.md) 保持历史身份；当前行为更新在 `docs/context/MO_Backend.md`，完成及阻塞记录在 `MO_Process.md`。
