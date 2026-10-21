# MO 智能体产品与架构调研参考

> **文档性质：调研参考，不作为开发内容。**
>
> 整理日期：2026-10-21。来源为本次对话中的项目只读架构审查、用户提供的会议学习稿，以及公开开源项目和官方文档调研。
>
> 本文不是 PRD、开发计划、实施方案、任务清单、缺陷验收记录或发布结论，不构成修改代码、运行任务、调用付费模型或扩大权限的授权。文中的建议、优先级和指标均用于后续讨论，不能直接作为开发指令。
>
> 当前需求与实现仍以 [MO_PRD](../context/MO_PRD.md)、相关 context、生产调用链和实际验证为准。本文记录的是对话时的观察；未来引用其中的代码问题和外部项目状态时，应重新核对。

## 1. 对话目标与调研范围

本次对话先检查 MO 当前架构与优秀智能体产品之间的差距，再结合会议材料和开源项目讨论产品功能、记忆、来源参考、缓存和工具召回的改进方向。最后按用户要求将讨论整理为本参考文档。

- 架构审查：只读查看项目文档、前后端调用链、测试意图和已有验收记录。
- 会议材料：阅读指定目录中的五份 DOCX，并查看教育、AIM、PilotDeck、StatFormBench 的四张示意图；没有重新转录音频。
- 公开调研：核对相关仓库、源码或官方文档，没有克隆、安装或运行这些项目。
- 验证边界：调研没有启动 MO、运行测试、调用真实付费模型或新增实测结果。代码问题属于静态审查发现，本次未动态复现，不能表述为已复现故障。
- 本次整理：仅保存文档、参考导航和文档整理记录，不实施本文建议，不修改业务代码或开发计划。

## 2. 对当前 MO 架构的判断

MO 已有较完整的科研智能体底座，当前可以概括为三条产品路径：

| 路径 | 已有主干 |
| --- | --- |
| 研究任务 | 计划与审批 → 持久化执行图 → 检索、摄取、分析 → 研究产物与版本化报告 |
| Agent 对话 | 持久会话 → 技能选择 → 类型化工具 → 领域服务，复用任务状态机 |
| Notebook 学习 | 来源管理、问答、Studio、引导学习、掌握状态；共享模型网关，拥有各自的生成与恢复逻辑 |

已有能力包括 PlanMode、执行租约、持久化中断与恢复、审批 CAS、类型化工具、证据门禁、六类科研产物、报告版本和前端服务端状态对账。M14、M15、M16 均已有实现，不能作为空白模块重建。

对话中的核心判断是：**各条产品路径的可信度、恢复能力和质量标准还不够一致，尤其是新增 Notebook 能力尚未完整继承正式研究链路的证据、版本、预算与恢复契约。**

审查也纠正了旧文档可能造成的误判：当前代码已有 Python 依赖与传递依赖约束、权限默认值接线、API Key 设置、缓存遥测和共享 embedding 缓存。不能直接把旧文档中的欠账当成当前能力缺失。相关入口见 [requirements](../../apps/api/requirements.txt)、[constraints](../../apps/api/constraints.txt)、[设置路由](../../apps/api/mo_api/routers/settings.py)。

### 2.1 静态审查发现

下表的 P1/P2 是对话中的讨论优先级，不是正式开发任务级别，也不表示已立项或已验收。

| 讨论优先级 | 观察与用户影响 | 当时核对的代码入口 |
| --- | --- | --- |
| P1 | Agent 将无证据 claim 在内部降为 pending，但返回的确定性正文没有同步改变；消息也未保存对应 claim 标签。用户可能看不到结论已被降级。 | [runtime.py](../../apps/api/mo_api/agents/runtime.py) 的 `_prepare_content`、`_complete_final`；[agent.py](../../apps/api/mo_api/models/agent.py) 的 `ConversationMessage` |
| P1 | Notebook 删除末尾来源再新增时可能复用 S 编号；历史引用又按当前编号解析，可能指向不同资料。 | [notebook_service.py](../../apps/api/mo_api/services/notebook_service.py) 的 `_next_ordinal`、`delete_source`；[NotebookMarkdown.tsx](../../apps/web/src/features/notebook/NotebookMarkdown.tsx) |
| P1 | Agent 固定读取最早 200 条消息并忽略分页游标；超过边界后，最新问题与工具结果可能不进入模型，检索可能退回旧问题。 | [runtime.py](../../apps/api/mo_api/agents/runtime.py) 的 `_db_messages`、`_turn_model_state`；[agent_repository.py](../../apps/api/mo_api/storage/agent_repository.py) 的 `page_messages` |
| P1 | Studio 对已有合法引用的段落主要检查标签存在；论文卡的 verified 主要证明引文可定位及数字出现，不能充分发现反向概括、错误因果或指标归属。 | [notebook_studio.py](../../apps/api/mo_api/services/notebook_studio.py) 的 `validate_output` 与 citecheck 入口；[papers/validate.py](../../apps/api/mo_api/services/papers/validate.py) |
| P2 | Studio、引导学习依赖进程内后台任务，重启后主要通过过期失败恢复界面，阶段复用弱于正式报告链；Agent 也缺少真正的用户取消闭环。 | [notebook_studio.py](../../apps/api/mo_api/services/notebook_studio.py)、[notebook_guided.py](../../apps/api/mo_api/services/notebook_guided.py)、[AgentComposer.tsx](../../apps/web/src/features/agent/components/AgentComposer.tsx) |
| P2 | 多任务来源下，研究快捷操作默认选择首个任务；任务导入是一次性内容快照，完成报告或生成新版本后缺少显式刷新与过期提示。 | [NotebookLayout.tsx](../../apps/web/src/features/notebook/NotebookLayout.tsx) 的 `startResearch`；[notebook_service.py](../../apps/api/mo_api/services/notebook_service.py) 的 `add_task`、`_task_chunks` |
| P2 | 六维质量评测已经存在，但部分评分主要衡量字段完整性、来源类型数量与关系存在，不能充分证明科研结论和行动建议的实际质量。 | [research_quality.py](../../apps/api/mo_api/services/research_quality.py)、[Agent 评测说明](../../apps/api/mo_api/tests/evals/README.md) |
| P2 | 报告预算较完整，Agent、Studio、引导学习的预算与成本归属仍较分散；工具次数上限不能直接回答花费、剩余额度和重试代价。 | [runtime.py](../../apps/api/mo_api/agents/runtime.py)、[gateway.py](../../apps/api/mo_api/adapters/model_gateway/gateway.py)、[notebook_studio.py](../../apps/api/mo_api/services/notebook_studio.py) |

以上均应在未来单独开发切片前重新核对，不能仅凭本文宣称问题仍然存在或已经修复。

### 2.2 必须保留的实现与验收边界

- slot 报告没有绕过六类产物和 F-020 门禁；差距在于不同内容路径的支持验证与结果评测力度不一致，不能概括为“没有质量门禁”。
- 历史上已有真实报告生成、确认和导出成功记录，例如 [MO_Process](../context/MO_Process.md) 中 2026-10-06 的三仓恢复闭环。不能表述为项目从未通过真实调用。
- 历史单任务成功不能覆盖最新默认链路、新增论文/机制/学习能力的全部组合，也不能代替成功率、费用、耗时与质量的持续验收基线。
- 本次评审按本地、受控单用户产品定位进行。任意自主 shell、自发多 Agent 和复杂多租户不作为当前产品必须补齐的能力。
- 涉及 F-009、F-016～F-020、P-010、R-001～R-004 等要求的讨论，仅用于说明关联；本次没有实现任何 PRD 功能。

## 3. 会议材料与启发

材料目录：`D:\MyProject\AI\会议学习稿\周日`。下列链接为本机来源，其他机器不保证可访问；本文不复制音频或原始媒体。

| 材料 | 参考小节 | 对 MO 的启发 | 证据边界 |
| --- | --- | --- | --- |
| [00 会议转译稿](D:/MyProject/AI/会议学习稿/周日/00-会议转译稿.docx) | 四场报告及整理口径 | 将教学、问题形成、运行环境、研究验证放到同一产品链条思考 | 保留听不清、存疑和未展示实现的部分 |
| [01 教育学智能体](D:/MyProject/AI/会议学习稿/周日/01-教育学智能体.docx) | 三个情境；正确率必要但不充分 | 学习者改变环境、观察反馈、解释结果；将学习状态绑定实际行为证据 | 演示地址不等于源码仓库；没有可复核的教学提升百分比 |
| [02 数学智能体 AIM](D:/MyProject/AI/会议学习稿/周日/02-数学智能体AIM.docx) | 路线扩展；Explorer/Verifier/Refiner；依赖与品位 | 研究分支、可检查命题、反例、按下游影响分配核验投入 | 材料中的 AIM v1 Verifier 未明确内部就是 Lean；不能合并不同页面的机制 |
| [03 PilotDeck 工程架构](D:/MyProject/AI/会议学习稿/周日/03-PilotDeck工程架构.docx) | 白盒记忆；两套路由；Always-on | 项目隔离、记忆纠错与回滚、可解释召回、长期目标及独立副本 | 讲稿基于历史源码快照；S1/S2/S3 隐私路由须与已确认的难度路由分开 |
| [04 科研智能体](D:/MyProject/AI/会议学习稿/周日/04-科研智能体.docx) | 真正缺口在执行之前；StatFormBench | 在 PlanMode 中确认用户要解决的问题、变量角色和成功条件 | 基准中的一次形式化输出不等于多轮科研系统；口播榜单数字不作为工程依据 |

公开调研后来找到 AIMv2 和 StatFormBench 的官方仓库，补齐了会议材料当时未列出的来源；它们不反向证明会议中的每项描述均已实现。

## 4. 产品功能方向

以下是讨论候选，不是开发排期。共同目标是：让用户能够定义问题、做出选择或操作，并留下可复核的研究与学习证据。

### 4.1 问题定义工作台

**痛点：**“研究 FAISS 和 HNSW”可能意味着选型、学习实现、寻找研究缺口或设计实验。目标不同，需要的证据与交付物不同。

**建议闭环：**展示这次要做的决定或获得的能力、研究对象、适用场景、资源限制、比较标准、成功条件和未确认假设。歧义影响研究方向时，给出两三个合理解释供用户选择或修正；已明确的请求直接推进。

**复用与最小范围：**扩展已有 ResearchBrief 和计划审阅展示，不新增另一套研究真相源。统计任务可以参考任务类型与变量角色；工程选型、代码学习使用各自的问题结构。用户确认后，形成计划内的研究契约。

**参考：**[AIMv2 problem-clarifier](https://github.com/TheoryFoundry/AIMv2/blob/main/.aim/skills/problem-clarifier/SKILL.md)、[StatFormBench](https://github.com/THU-CongLab/StatFormBench)。

### 4.2 结论验证与反例工作台

**痛点：**报告列出推荐和实验计划后，用户仍不清楚哪条结论最值得核实，如何开始反驳它。

**建议闭环：**选择结论 → 查看成立条件 → 搜集支持、反证与失效条件 → 判断材料是否充分 → 修订结论范围。比较时同时核对对象、数据规模、硬件、指标、版本和实验条件。

**复用与最小范围：**从 DecisionMemo 的一项关键推荐开始，复用 EvidenceMap、立场判断、ExperimentPlan 和定向再生成。Explorer 提候选，Verifier 独立读取冻结原文，Refiner 按具体缺陷修订；先作为有界阶段实现。可先接受用户提供的日志、表格或公开 fixture；真实运行继续走审批、预算和幂等。

**进一步讨论：**展示“最值得核验的三个问题”，优先考虑证据薄弱且影响多个下游结论的假设，公开排序理由。反例推翻假设本身可以是有效研究进展。

**参考：**[AIMv2](https://github.com/TheoryFoundry/AIMv2)、[PaperQA2 算法](https://github.com/Future-House/paper-qa#paperqa2-algorithm)。模型审查通过不能称为形式化证明。

### 4.3 情境式代码学习与掌握证据

**痛点：**能复述概念、看过答案和能独立迁移不是同一种能力。现有 Quiz、Guided 和 Mastery 已有讲解、检查、提示、评分与误解补救，增量应落在操作和证据上。

**建议闭环：**先预测 → 改参数或输入 → 看轨迹变化 → 解释差异 → 换一个情境独立尝试。例子包括调整搜索算法输入、修改缓存请求序列、观察调用路径与参数影响。

**复用与最小范围：**先做一个预先审核、浏览器内确定运行的小实验，模型负责讲解和反馈；仓库代码执行仍走沙箱与审批。每次学习尝试记录原题、答案、提示程度、结果和来源版本，区分能解释、能预测、能修改、能迁移。Mastery 继续作为学习事件的汇总投影。

**效果判断：**重点观察新情境下的独立完成率、提示依赖程度和掌握判断的后续预测能力，不以课程完成率或看过答案作为充分依据。

### 4.4 研究路线、个人标准与变化跟踪

**痛点：**长对话容易遗失放弃某条路线的原因；统一总分可能掩盖用户更在意的创新性、可实现性、学习价值；来源变化后，旧结论也难以定位受影响范围。

**建议闭环：**保留路线 A/B/C 的选择、暂缓或放弃原因，绑定关键假设、已有产物版本、下一项检查与停止条件。显式保存当前任务的决策偏好，允许用户修改并追溯版本。

**复用与最小范围：**复用 ResearchLandscape、ResearchBrief、ExperimentPlan、DecisionMemo 和 replan。先保存分支关系与选择理由，不同时启动多个执行 Agent，也不训练统一的“品位模型”。

**后续可讨论能力：**用户主动订阅仓库、论文或实验结果变化后，只读生成“变化 → 受影响结论 → 建议检查”清单；需要重新研究时形成候选计划，交用户批准。本文没有创建订阅或自动化。

## 5. 架构优化方向

### 5.1 分层、可纠正的记忆

| 层次 | 内容与使用方式 |
| --- | --- |
| 核心约束 | 当前目标、预算、禁止事项、已确认要求；少量固定注入 |
| 项目决策 | 选择理由、失败路线、未决问题；按任务、Notebook 和研究分支隔离 |
| 历史经历 | 详细对话、工具结果与失败过程；按需检索 |
| 科研事实 | 保持在 Evidence、Artifact、Snapshot 中；记忆保存指针与版本 |
| 学习状态 | 掌握证据、误解和提示依赖；服务教学调整 |

派生记忆应保留范围、来源、时间、状态和替代关系。用户能查看本次采用的记忆，纠正、禁用或恢复；整理追加版本并支持回退。用户偏好是否跨项目复用需显式区分，科研结论不直接提升为全局画像。

先修正历史窗口，再用 token 预算驱动旧工具结果裁剪、中段摘要与近端历史保留。当前用户消息、未完成工具调用、最新审批结果、预算、否定要求和证据 ID 应受保护。原始消息保持完整，摘要仅作为模型可见投影，不能替代领域状态或把 pending 压缩成 fact。

**参考：**[PilotDeck](https://github.com/OpenBMB/PilotDeck)、[Hermes 记忆](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/memory.md)、[Deep Agents 上下文管理](https://github.com/langchain-ai/deepagents/blob/main/openwiki/concepts/context-management.md)。

### 5.2 结合结构、语义和研究关系的来源检索

建议分别利用文档章节、页码、文件、符号与调用路径；词法和语义候选召回；支持、反驳、依赖与适用条件。长论文和教材可试验先沿文档树定位，再读取具体内容，作为现有检索的一条候选路径。

每次召回应可追溯查询、来源版本、候选/选中片段、排序依据、排除原因、耗时和预算，用来区分“没找到材料”“选错材料”和“读错材料”。默认审计优先保存 ID、哈希和安全摘要，避免重复保存私密原文。

历史引用绑定不可变来源身份及版本。来源更新或删除时，旧回答应继续解释当时依据；新引用使用新版本。原文与模型摘要分字段，语义支持判断覆盖已有合法引用的内容。

**参考：**[PageIndex](https://github.com/VectifyAI/PageIndex) 的树状定位、[PaperQA2](https://github.com/Future-House/paper-qa) 的问题驱动搜证与反证。它们的公开成绩不能直接移植为 MO 的检索质量承诺。

### 5.3 缓存命中与失效契约

MO 已有 [稳定来源头与动态检索尾](../../apps/api/mo_api/services/notebook_service.py)、回合上下文冻结、[缓存遥测](../../apps/api/mo_api/adapters/model_gateway/cache_telemetry.py)和[embedding 缓存](../../apps/api/mo_api/storage/repo_embedding_cache.py)，本方向是继续贯通和验收这些基础。

| 层次 | 优化方向 | 失效条件 |
| --- | --- | --- |
| 模型前缀缓存 | 固定规则、工具定义、来源概览顺序；动态信息追加到后部；避免重写历史 | 来源、技能或模型语义配置改变 |
| 检索/解析/embedding 缓存 | 复用相同来源版本的解析、分块、向量与检索结果 | 内容、解析器、模型、检索配置或授权范围改变 |
| 研究阶段缓存 | 依赖未改变时复用已完成分析、检查和报告阶段 | 上游证据、研究目标、反馈或生成契约改变 |

可讨论引入明确的上下文版本，在回合边界更新来源和记忆，工具 schema 固定排序。权限仍实时校验，撤销要求或资料变化时及时失效；不能为维持命中继续使用失效内容。

命中效果以供应商实际返回的缓存 token 为依据，缺失时标未知。[DeepSeek 官方缓存规则](https://api-docs.deepseek.com/guides/kv_cache/)还涉及前缀单元是否已持久化。应同时观察命中 token 比例、首字延迟、有效结果成本；embedding 命中、阶段复用和供应商前缀命中分别统计。

### 5.4 工具描述、召回与按需加载

MO 已有技能过滤、统一 registry 校验、技能切换和工具调用评测。先完善工具适用场景、易混淆情形、状态前提、参数示例、返回内容及失败后的下一步，并用真实表达构建正反例。

目录扩大后，可讨论内部采用“权限/状态过滤 → 候选召回 → 加载 schema → 原 registry 执行”。工具发现不能扩大授权，执行仍通过 facade 与 service，不增加任意工具 HTTP 执行接口。

延迟加载会节省 schema token，也可能增加发现轮次、改变前缀。小目录应保留直接加载基线，按目录规模比较正确工具执行率、延迟和成本。工具 Recall@k、调用参数正确率和最终执行成功率需要分开度量。

**参考：**[Deep Agents](https://github.com/langchain-ai/deepagents)、[OpenClaw Tool Search](https://github.com/openclaw/openclaw/blob/main/docs/tools/tool-search.md)。

### 5.5 结论依赖、增量研究与一致运行保障

在现有 claim→evidence 上补充 claim→claim，可表达“推荐依赖比较结果，比较依赖指标条件，条件依赖来源版本”。来源变化后，相关下游进入待复审，其余内容继续复用；历史快照保持不变。

依赖影响可以帮助分配核验预算，但不能以节点中心性或审查次数代替真实性。该机制可同时服务研究分支、来源刷新、报告阶段缓存和变化跟踪。

运行保障方面，讨论中还建议将已有安全错误分类、重复调用熔断和报告预算机制贯通到 Notebook：上下文超限对应压缩，认证/余额错误停止，参数错误有界修正，已发送但结果未知的请求保留审批恢复。外层与网关重试共享尝试账本，避免独立放大。

用户停止、取消、恢复、重复请求处理和阶段复用也应形成一致契约。实现时继续复用现有 durable 控制面，不能从其他项目照搬自动换模型、无限重试或跳过未知费用确认。

## 6. 开源项目参考目录

以下是本次调研筛选的参考对象，不是依赖引入清单或性能排名。仓库默认分支、许可证与维护状态会变化；采用具体代码前需重新核对适用版本与许可。

| 项目 | 参考价值 | 适配边界 |
| --- | --- | --- |
| [OpenBMB/PilotDeck](https://github.com/OpenBMB/PilotDeck) | 项目隔离、白盒记忆、召回轨迹、长期目标 | 讲稿历史快照与当前代码分开；三级隐私设计不直接认定为已实现 |
| [TheoryFoundry/AIMv2](https://github.com/TheoryFoundry/AIMv2) | 问题澄清、命题依赖图、渐进审查 | 与会议 AIM v1 区分；图中命题不天然等于已证明事实；MO 保留追加版本 |
| [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent) | 有容量边界的核心记忆、历史检索、经验复用 | 按项目和可信度隔离，不把所有经历固定注入 |
| [langchain-ai/deepagents](https://github.com/langchain-ai/deepagents) | 上下文压缩、大结果外置、技能按需加载、人工审批 | 先借鉴机制；是否引入库需另行评估，不替换 MO 领域状态机 |
| [Future-House/paper-qa](https://github.com/Future-House/paper-qa) | 问题驱动搜证、迭代查询与反证 | MO 已集成，增量是深化使用及核验；公开库与论文内部检索条件存在差异 |
| [VectifyAI/PageIndex](https://github.com/VectifyAI/PageIndex) | 长文档树状定位和可追溯检索 | 作为候选检索路径评测，不能直接承诺替换现有检索后的收益 |
| [THU-CongLab/StatFormBench](https://github.com/THU-CongLab/StatFormBench) | 问题类型与变量角色的评测设计 | 是基准项目，不是通用 Agent 运行时；不用会议口播数字作为当前榜单 |
| [OSU-NLP-Group/ScienceAgentBench](https://github.com/OSU-NLP-Group/ScienceAgentBench) | 真实科学任务的结果、执行与成本评测 | 是评测与基线项目；MO 需选符合自身范围与授权的任务 |

另核对的 [Open Deep Research](https://github.com/langchain-ai/open_deep_research)在本次调研时已归档，可参考研究拆分、压缩和评测设计，不作为活跃维护状态的推荐依据。

## 7. 效果判断与讨论中的先后关系

讨论中建议先保障长会话和历史引用正确性，再以“问题定义卡＋结论反证”验证研究价值，以一个情境挑战验证学习价值；随后逐步讨论白盒记忆、研究分支和变化跟踪。这仅是依赖关系和投入顺序的建议，不是排期、负责人分配或开发授权。

| 方向 | 建议观察的指标 |
| --- | --- |
| 问题定义 | 目标解释准确率、关键歧义识别率、后续返工次数 |
| 记忆 | 关键约束保留率、跨项目污染率、纠错后再次出现率 |
| 来源 | 关键证据召回率、支持判定准确率、反证漏检率、历史引用错绑数 |
| 缓存 | 实际命中 token、阶段复用率、首字延迟、每个有效结果成本 |
| 工具 | 正确工具召回与执行率、参数正确率、误触发率、发现轮次、审批边界保持 |
| 学习价值 | 独立迁移成功率、提示依赖程度、掌握状态与后续表现的吻合度 |
| 研究价值 | 人工核查时间、错误强推荐、下一步行动被接受并实际推进的比例 |
| 运行保障 | 重启恢复、取消生效、重复副作用、未知结果重发、错误到下一步的一致性 |

应先记录当前 MO 基线，再对单项变化做对照，保留失败分布、样本数和必要的人工复核。结构门禁继续保留，另用真实任务判断最终结果。执行型结论只有运行日志和结果检查都满足条件时，才能称复现成功。

开源项目自报费用、榜单成绩和会议口播数字均不作为 MO 的预期提升幅度。默认回归使用冻结资料、mock 和 fixture；真实外部调用和付费验收需要独立授权。

## 8. 使用本参考文档的约定

1. 阅读本文不会改变 MO 的产品范围、PlanMode、审批、证据规则、配置或默认行为。
2. 本文中“建议”“最小范围”“优先级”“指标”均是调研讨论内容，不是已批准需求或待执行任务。
3. 将某条建议转为开发时，应另行确认目标和范围，重新核对现状，再按仓库要求形成正式实施切片与验证方式；不能直接执行本参考文档。
4. 后续实现和验收记录写入正式 context/Process，本文保留调研日期与历史身份，不因实现变化而自动成为当前规范。
