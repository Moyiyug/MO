# dsh → MO 内核对照（任务 0.2）

- 日期：2026-10-28
- 计划：[`2026-10-28-agent-kernel.md`](2026-10-28-agent-kernel.md) 第 2 节
- 只读基线：`.dsh-ref`（DeepSeek Harness，MIT，TypeScript，commit `f3803c9`）
- 约束：只借鉴架构与行为，不复制实现。下文用自己的话描述概念，不粘贴 dsh 源码。

路径均相对 `.dsh-ref/`。dsh 把循环、会话、工具、模型适配都做成可替换插件；MO 把同一类职责收成 `mo_api/kernel/` 里的 Python 模块，对外仍走现有 `model_gateway` 与审批表。

## 对照表

### 智能体循环

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/agent-loop/src/agent.ts`、`packages/core/agent-loop/src/index.ts`、`packages/core/agent/src/types.ts`；流程说明见 `docs/architecture.md`、`docs/agent-lifecycle.md` | 一个 driver 拥有一个 agent。一轮 turn 排空已接纳的输入；每一步 step 是一次模型请求加上该响应触发的工具。步内：组装提示与当步工具、流式调用、按模型顺序执行工具、把模型可见事实追加进会话日志，下一步再从日志推导历史。自然停止前有一个串行的 turn-stopping 检查点。 | `kernel/loop.py` | 采纳「模型 → 工具 → 结果」循环、只读工具可重叠、写工具作屏障、结果按模型顺序回写、终止前给钩子一次收尾机会。差异：MO 的 `AgentLoop.run` 是异步事件迭代器，不引入插件上下文、scope 或可替换 driver。业务规则（引用门、中文守卫、技能路由）不进循环，改走 `kernel/hooks.py`。 |
| `packages/core/tool-executor-native/src/index.ts`、`packages/core/tools/src/executor.ts`、`packages/core/agent-loop/README.md`（并发配置） | 原生执行器把一批工具调用交给共享流水线。只有工具自己声明可并发的调用才能进有界滚动池（循环默认上限 10，设为 1 则全串行）；其余调用是独占屏障。结果仍按模型给出的顺序提交。 | `kernel/loop.py` | 采纳「安全的只读调用并发、有副作用的调用串行、结果顺序与模型一致」。差异：MO 用 `ToolSpec.side_effect` 分档（read 可并发，write/exec 串行），不做逐调用的纯函数分类器，默认并发也不照搬 10。 |

### 取消、插话、idle

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/agent/src/types.ts`、`packages/core/agent-loop/src/agent.ts`、`packages/core/agent-loop/src/inbox.ts` | `cancel` 中止当前活动；除非明确保留队列，否则清掉尚未领取的输入。流被取消时，已经交给用户的文本前缀仍写入助手消息并标成中断。还没派发的工具调用补一条「派发前已中止」的结果；失败步里已记录但没有结果的调用补「结果未知」，避免下一请求的工具配对不完整。准备请求的异步阶段若被取消，系统提示和本步用户消息都不落日志。 | `kernel/control.py`（由 `kernel/loop.py` 贯穿 provider 与工具） | 采纳 `CancelToken` 贯穿模型流和工具，取消时补一条「已取消」工具结果，会话记 `cancelled`，保证可恢复。差异：MO 在工具执行中还要杀掉该会话的沙箱进程。dsh 的取消原因带稳定 kind，并区分「结果未知」和「尚未开始」；MO 第一版用统一的取消结果即可，不必照搬那套错误码分层。 |
| 同上，`steer` / `inject` / `followup` | 三条入口：`steer` 在下一个步边界插入并在空闲时唤醒；`inject` 只排队、不唤醒，等下一次有人把循环叫醒；`followup` 独占下一轮 turn。正在跑的工具不会被插话打断。 | `kernel/control.py` | 采纳「插话在步边界生效，不打断在跑的工具」。`interject(text)` 对应 steer 的步边界语义；用户要求立刻停则走取消。差异：MO 不拆三条 API。空闲时的插话直接作为下一轮用户消息即可。 |
| 同上，`whenIdle` / `runMaintenance`；状态只有 idle 与 running | `whenIdle` 等到当前 driver 和穿插的维护任务都停。维护任务在真正空闲时同步占住 agent，公开状态仍是 idle，期间新输入先留在队列里。手动压缩走这条路径。 | `kernel/control.py` | 采纳 `await loop.idle()`，给 API、测试和子智能体用。差异：MO 不单做「空闲维护任务」原语；压缩由循环在步前触发。idle 只表示没有在跑的步或工具。 |

### 步数、token、费用、墙钟

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/agent-loop/README.md`（明确写没有内建 turn 预算）、`packages/core/agent/src/types.ts` 的 `maxTokens`、`packages/llm/token-meter/src/index.ts`、`packages/llm/token-meter/src/usage-projection.ts`、`packages/guard/timeout-policy/src/index.ts` | 循环本身不按步数、费用或墙钟停。单次模型输出可以用 `maxTokens` 封顶。token 计量从日志回放估算压力和缓存用量，不发模型请求，也不下令停止。工具超时是另一插件：只合作式取消声明了时限的调用。要截停失控 turn，得从 turn-stopping 之类的扩展点主动 `cancel`。 | `kernel/limits.py` | 采纳「输出 token 封顶、工具级超时、用量可观测」。差异：这是 MO 相对 dsh 循环多出来的一层。`Limits(max_steps, max_tokens, max_cost_usd, wall_clock_s)` 触达时先注入一次收尾提示，再超则强制结束。费用用网关返回的 usage 与缓存字段累计，不把 dsh 的启发式估算当成计费。工具超时仍放在 `tools/schema.py` 的 `timeout` 上。 |

### 内部消息

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/llm/llm/src/message.ts`、`packages/llm/llm/src/types.ts`、`packages/llm/llm/src/content.ts`、`packages/core/session/src/surface.ts` | 模型词汇（消息、内容块、流式块、请求）与会话事件分开。模型看到的历史由日志投影而来，不另存一份对话数组。空的系统/开发者节点不进入投影。成功的助手消息带上该次 usage；失败、重试、取消且没有可见正文的尝试另记一条不进历史的 attempt，里面留着原始流，供回放而不是给模型。 | `kernel/messages.py` | 采纳「内部消息与供应商线格式脱钩、工具调用和结果成对、usage 跟在助手输出上」。差异：MO 用一份小事件词汇（计划 2.5 列出的 `user` / `assistant` / `tool_result` 等），不实现内容块全家桶、开发者消息、嵌入式原始流，也不把「模型历史」和「持久化日志」做成两套类型。投影规则放在 `kernel/session/replay.py`。 |

### Provider

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/llm/llm/src/index.ts`、`packages/llm/llm-deepseek/src/adapter.ts`、`packages/llm/llm-deepseek/src/sse.ts`、`packages/llm/llm-deepseek/src/translate.ts`、`packages/llm/llm-retry/src/index.ts` | `ctx.llm` 是唯一出站口：注册适配器、解析模型能力、准备一次调用、流式返回，流必有终态。请求在送出前被冻结，适配器不能改写模型可见内容。DeepSeek 适配器负责线协议、SSE 和用量字段（含缓存命中）。重试是可选外挂，不在核心服务里。取消信号活在冻结请求旁边。 | `kernel/provider.py` | 采纳「循环只依赖一个流式端口；取消能打断在途请求；usage 与 cache 字段回到循环」。差异：MO 不新写 DeepSeek HTTP 客户端，只适配现有 `adapters/model_gateway`。不移植多供应商目录、账号登录、文件上传和 dsh 的重试插件；重试策略沿用网关已有行为。 |

### 工具定义

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/tools/src/schema.ts`、`packages/core/tools/src/index.ts`、`packages/core/tools/src/json-schema.ts`、`docs/subsystems/tools.md` | 注册项含模型可见的 name / description / parameters，加上必填的输出约定、执行函数、可选超时和并发分类。送给模型的 schema 只留那三个字段，超时和回调不上线。参数用一份 JSON Schema 子集；非法参数和非法输出走统一错误路径，不把整轮 turn 打崩。 | `kernel/tools/schema.py` | 采纳 `ToolSpec`：Pydantic 生成 JSON Schema，执行与展示字段不进模型请求，错误收成稳定结构（对应现有 registry 的 code / message / resolution / retryable）。差异：MO 用 `side_effect ∈ {read, write, exec, network, cost}` 供权限层使用；dsh 没有这档枚举，并发只看「是否声明可重叠」，权限主要看沙箱模式和审批。 |

### 工具顺序与前缀缓存

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/system-prompt/src/index.ts`、`packages/core/agent-loop/tests/tool-order.spec.ts`、`packages/core/system-prompt/tests/tool-order.spec.ts`、`packages/core/session/src/tool-history.ts` | 模型看到的工具顺序由配置指定，其中必须有且仅有一个「其余工具」占位；未列出的名字再按字典序排。插件加载顺序不算数。每步 `resolve` 一次，条件注册和 per-agent 的 allow/deny 限制可以改变这一步的可见集。同名工具被限制掉之后，提示里没有它，执行时也拒绝。schema 变化会从第一个变掉的声明 token 起让前缀缓存失效。支持「工具更新」的路由可以把新增工具记成一条开发者消息，而不重写更早的请求。 | `kernel/tools/registry.py` | 采纳「顺序稳定、与注册先后无关、模型只看见允许的工具」。差异：MO 在会话开始时按 Profile 解析工具集，按 name 排序、序列化、取 `toolset_hash` 写入会话头，整段会话不变。技能切换不改列表，只在工具结果里拒绝并说明（沿用现有 held_off 思路）。这比 dsh 的逐步 resolve 更严，专门保 DeepSeek 前缀缓存。 |
| `packages/core/agent-loop/src/runtime-context.ts`、`packages/core/agent-loop/README.md`（KV cache）、`packages/core/system-prompt/README.md`（动态上下文）、`packages/interaction/user-approval/src/index.ts`（策略变化不改系统提示） | 前缀复用要求同一路由下，更早的消息和工具声明逐字节不变。系统提示是历史里的系统消息，不是请求上的单独字段；正文没变就不重写。支持 in-history 更新的路由把提示变更追加在已缓存历史之后。易变事实（目录、审批策略、沙箱模式）做成历史尾部的用户角色快照，不回去改系统节点。压缩用替换操作阴影旧区间，缓存从第一个被阴影的历史 token 起失效。 | `kernel/tools/registry.py` 与 `kernel/loop.py`、`kernel/context/compaction.py` 共同保证 | 采纳三条：工具声明字节稳定；系统提示不因目录/权限抖动而改写；易变说明追加在尾部。差异：MO 把「系统提示 + 工具定义 + 第一条用户消息」当成会话级固定头。不实现 dsh 的多代系统节点、in-history 提示追加和按请求系列切换工具声明。 |

### 超长结果落盘

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/spill/spill/src/index.ts`、`packages/spill/spill-local/src/store.ts`、`packages/spill/spill-policy/src/retention.ts`、`packages/spill/spill-policy/src/index.ts`、`docs/subsystems/spill.md` | 溢出存储只负责把全文原样写入会话私有目录并返回定位符和读取提示。策略插件在工具结果被接受后，按估算 token 预算保留头尾，中间换成说明和路径；图片整张留或整张丢。存储失败时保留原始内联结果，不把成功调用改成错误。不配置预算则关闭这条策略。`read` 自己的结果通常不再套一层溢出。 | `kernel/tools/results.py` | 采纳「超预算只给头尾 + 路径，全文留给后续 `read`」。差异：MO 默认按字符（计划 8k，可按工具覆盖），写成 `runs/<session>/artifacts/<id>.txt`，返回头部 N 行、尾部 M 行、路径和总行数。不做图像预算、附件存储和 PTC 子调用日志的分叉。存储失败时 MO 应仍给模型一条可读的截断结果并标明未落盘，避免静默把超长正文塞回上下文。 |

### 内置工具

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/shell/tool-bash/src/index.ts`、`packages/shell/bash-sandbox/src/index.ts`、`packages/shell/shell/src/index.ts`、`packages/jobs/`（后台任务） | `bash` 每次新起一个 shell，通过 shell 执行器跑命令。沙箱执行器先按文件策略包一层 argv。可后台，超时后把仍在跑的命令交给 job 工具去看输出或杀掉。被沙箱拒绝时，模型可以带理由请求一次更宽的模式，执行前先审批。 | `kernel/tools/builtin/*`（`bash`） | 采纳超时、输出预算、可后台、非零退出交给模型判断。差异：命令跑在该会话的 Docker 容器里，不在宿主上套 bwrap。只读命令白名单可 allow，其余 ask。无 Docker 时 bash 直接拒绝并说明，而不是在宿主上裸跑。 |
| `packages/fs/tool-fs/src/read.ts`、`write.ts`、`edit.ts`、`packages/fs/fs-observation-policy/src/index.ts`、`packages/fs/fs/src/index.ts` | `read` 带行窗口；`write` / `edit` 走文件系统缝。edit 是精确字符串替换。观察策略要求先读过该路径，并在文件相对上次读取已变化时拒绝，提示重读。观察表只在进程内，恢复后的会话要重新读。策略不加载时，工具仍能写，只是没有这道闸。 | `kernel/tools/builtin/*`（`read` / `write` / `edit`） | 采纳行号与 offset/limit、先读后改、唯一匹配才替换。差异：MO 不把「没装策略插件就能盲写」留成组合开关，先读后改是 edit/write 的默认契约。工作区内 read 默认 allow；写默认 ask，Profile 可放宽。 |
| `packages/fs/tool-fs-search/src/grep.ts`、`glob.ts`、`search-core.ts` | `grep` / `glob` 直接调用随包的 ripgrep，不经过 shell。超限结果可以把完整列表溢出到 spill，模型再对路径做 read/grep。 | `kernel/tools/builtin/*`（`grep` / `glob`） | 采纳 ripgrep 包装和超限走 `tools/results.py`。工作区内默认 allow。搜索不扩展文件系统抽象。 |
| `packages/todo/tool-todo/src/index.ts`、`packages/todo/tool-todo/src/types.ts` | `todo_write` 把清单写成会话事件，界面读最新一份。它是会话状态，不是模型私有草稿。 | `kernel/tools/builtin/*`（`todo`） | 采纳会话内清单并进入事件流给前端。默认 allow。不照搬「允许多个 in_progress」的配置开关，第一版固定一种清单语义即可。 |
| `packages/subagent/tool-subagent/src/index.ts` | 模型侧委托工具。立刻返回子会话 id；本地子代理还能继续收消息。完成时向父级交最终文本（以及可选的结构化结果），不把子过程逐条塞进父上下文。 | `kernel/tools/builtin/*`（`task`）配合 `kernel/subagent.py` | 采纳「父级只拿摘要」。差异见子智能体一节。工具名用计划里的 `task`。 |
| `packages/web/tool-web/src/fetch.ts`、`search.ts` | 可选的 `web_fetch` / `web_search`，供应商藏在 `ctx.web` 后面，模型侧 schema 不随供应商变。 | `kernel/tools/builtin/*`（可选） | 采纳「可选、schema 稳定」。默认 ask。评测按计划关闭服务端搜索，避免与 dsh 计费口径不一致。 |

### 上下文压缩

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/compaction/compaction/src/index.ts`、`packages/compaction/compaction/src/checkpoint.ts`、`packages/compaction/compaction-basic/src/index.ts`、`packages/compaction/compaction-basic/src/summarizer.ts`、`packages/compaction/compaction-basic/src/region.ts`、`packages/llm/token-meter/src/estimate.ts` | 压缩是可选能力，不在循环骨架里。自动触发看上下文压力（默认约为窗口的 0.8，再扣掉输出预留和一块很大的余量），或在供应商确认溢出后重试。同一次模型调用生成摘要，用一条带来源标记的用户消息替换一段旧表面；被替换事件仍留在日志里但不再投影。近期一段（默认约为可用窗口的 16%）逐字保留。边界必须保持工具调用与结果成对。系统提示、工具声明和无法拆开的超大单条不能靠压缩变小。另有手动 `/compact`。溢出前可以先裁工具结果。锁用日志里的 start/end 事件围住整次操作，崩溃后能看出没做完。 | `kernel/context/compaction.py`（估算放在计划中的 `context/budget.py`，本表不单列实现） | 采纳：用同一模型做结构化摘要（目标、已做、发现、引用、待办）；不改系统提示和工具定义；不拆散工具配对；摘要是追加事件，旧事实仍在日志里。差异：MO 触发用 Profile 软上限（例如 128k，或上下文的 0.75），不照搬 0.8 加 65536 余量。被摘要区间在下一次请求里变成折叠占位，新前缀是固定头 + 摘要 + 新消息，压缩后第一次请求缓存会掉一次，随后恢复。dsh 的替换发生在旧区间的位置上，缓存从被阴影处失效，并保留一段原文尾巴。MO 不做图像卸载、手动 compact 命令和「先裁结果再摘要」的第二套裁剪器（结果体积已由 `tools/results.py` 管）。 |

### 会话持久化

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/session/src/index.ts`、`packages/core/session/src/types.ts`、`packages/session/session-persistence/src/handle.ts`、`packages/session/session-persistence-jsonl/src/format.ts`、`packages/session/session-persistence-jsonl/src/storage.ts`、`packages/session/session-persistence-jsonl/src/generation.ts`、`packages/session/session-checkpoint-policy/src/index.ts`、`docs/subsystems/persistence.md` | 会话是追加型事件日志，序号连续，模型历史从日志推导。持久化是另一条缝：创建/打开返回单写者句柄，append 只保证本进程可见，flush 才承诺崩溃后还在。JSONL 按代存放，可 zstd，打开时选择最高代并沿迁移链升到当前逻辑格式，已提交的代文件不改名不删除。物理上写坏的尾部丢掉，完整事件保留。 | `kernel/session/store.py` | 采纳追加写、事件是事实来源、损坏尾部跳过。差异：MO 是单文件 `runtime/sessions/<session_id>.jsonl`，每行 `{seq, ts, type, payload}`，每步 fsync。不做多代文件名、压缩、跨进程租约和迁移链。数据库里的会话/消息表仍是前端权威来源，JSONL 与之双写，对账在计划阶段 3。 |

### 恢复与回放

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/core/session/src/repair.ts`、`packages/core/agent-loop/src/index.ts`（resume 路径）、`packages/core/session/src/surface.ts`（`deriveMessages`）、`packages/session-query/session-query/src/tracing.ts`、`packages/session-query/session-log-export/src/markdown.ts` | 崩溃停在打开的 turn 上时，存储不删已提交事件。恢复方在取得写权后追加合成收尾：未完成工具的错误结果、缺少的 step 结束、以及「中断」的 turn 结束。只读观察者可以在内存里补同样的收尾而不写回。模型请求一律从日志重新投影。查询包另做只读检索和导出，不负责把工具序列画成调用图。 | `kernel/session/replay.py` | 采纳「从 JSONL 重建消息，补齐未完成 tool_call，审批 resume 走日志而不是内存快照」。差异：MO 的回放还要导出 `(step, tool, args 摘要, 文件/符号)` 给 `notebook_callgraph.py` 做运行时图层。不移植 SQLite 检索、Markdown 导出和 fork 播种。 |

### 子智能体

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/subagent/subagent/src/manager.ts`、`packages/subagent/subagent/src/types.ts`、`packages/subagent/subagent-spawn-in-process/src/index.ts`、`packages/subagent/tool-subagent/src/index.ts`、`docs/subsystems/subagent.md` | 统一的启动接口后面可以是进程内新生、进程内 fork（带上父级已完成历史）或外部产品。新生子代理对话为空，默认继承父级目录和模型，可用选项覆盖。子级有自己的会话；父级目录记录成员。完成通知含最终文本和状态。有深度上限和可选 JSON 输出模式。取消信号从父工具传到子级。 | `kernel/subagent.py` | 采纳进程内再跑一个循环、独立消息历史、父级只收最终摘要。差异：MO 子循环使用独立 `Limits`、默认只读工具子集、共享父会话沙箱的只读挂载，并发默认 3，并把子 JSONL 路径交给父级。不继承父级全部工具，不做 fork 播种，不接外部 CLI，不做深度嵌套产品矩阵。开题流程按计划暂不使用子代理。 |

### 权限档

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/sandbox/sandbox-policy/src/index.ts`、`packages/sandbox/sandbox-policy/src/session-mode.ts`、`packages/sandbox/sandbox/src/index.ts`、`packages/interaction/permission-presets/src/index.ts`、`packages/core/tools/src/index.ts`（`restrict`） | 文件效果三档：只读、工作区可写、完全放开（后者不进沙箱）。默认部署是只读，工作区可写要显式打开。会话可以记下模式切换，重放后仍有效。权限预设把沙箱模式和审批策略捆成一个名字，出厂主要是「工作区可写 + 询问」和「完全放开 + 询问一律拒绝」。工具名的 allow/deny 是另一层，按 scope 过滤可见集，不看参数。审批策略里的 `never` 表示所有询问直接拒绝，而不是全部放行。 | `kernel/permissions/tiers.py` | 采纳档位思想：`read-only`、`workspace-write`、`sandbox-full`，以及「拒绝优先于询问、询问优先于放行」。差异：MO 的规则按 `工具 + 参数模式` 匹配（例如只读 bash 白名单 allow、危险删除 deny、越出工作区 deny、非白名单域名 ask）。这是 dsh 没有的通用匹配器。dsh 的 `never` 不映射成 MO 的 allow。 |

### 审批

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/interaction/user-approval/src/index.ts`、`packages/interaction/user-approval/src/types.ts`、`packages/shell/tool-bash/src/index.ts`、`docs/tool-execution-pipeline.md` | 流水线在执行前可以给出 allow / deny / ask。ask 发给审批服务：先写询问审计，再问应答者，再写决定。唯一的放行是「仅此一次」。拒绝、取消、没有应答者都按失败关闭。应答者抛错也变成不可用而不是放行。典型问法是沙箱拒绝后，模型请求更宽模式并附一句理由，批准前不执行。审计事件不进模型正文。 | `kernel/permissions/approvals.py` | 采纳「先记请求、等人决定、再恢复循环；没人答就不要放行；决定写进会话」。差异：MO 复用现有审批表和 `agent_approval_details.py`，前端是允许一次 / 本会话允许 / 拒绝。本会话允许是 MO 的会话级授权，dsh 核心结果里没有对应项（dsh 要放宽通常是改沙箱模式，而不是记住一条参数规则）。与 `workflows/graph.py` 的审批门保持独立，只复用 UI。 |

### 沙箱

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/sandbox/sandbox/src/index.ts`、`packages/sandbox/sandbox-local/src/index.ts`、`packages/sandbox/sandbox-local/src/profiles.ts`、`packages/shell/bash-sandbox/src/index.ts`、`packages/fs/fs-sandbox/src/index.ts`、`docs/subsystems/sandbox.md` | 沙箱按次调用包住子进程 argv，词汇只有文件效果。Linux 优先 bwrap，其次 Landlock；macOS 用 Seatbelt；Windows 用受限令牌。工作区可写时绑定工作区根和显式额外目录。没有可用 runner 时拒绝执行，而不是裸跑。网络、进程可见性和凭证不在这套词汇里。强制程度分完整和部分，部分强制不能假装成完整。 | `kernel/sandbox/seam.py`、`kernel/sandbox/bwrap.py`、`kernel/sandbox/seatbelt.py`、`kernel/sandbox/windows.py`、`kernel/sandbox/docker.py`、`kernel/sandbox/classify.py` | 采纳 dsh 接缝：三档文件效果模式、每次调用携带策略、执行结果报告 full/partial、先判运行器失败再判拒绝（按后端的拒绝方言）、无可用后端 fail-closed（`SANDBOX_UNAVAILABLE`）。后端：Linux bwrap（Landlock 仅探测并报告）、macOS Seatbelt、Windows 尽力而为（报告 partial）；Docker 仅在检测到时作为可选后端。差异：MO 额外有网络域名白名单策略（GitHub/HF/PyPI+镜像自动放行，其他 ask）；无后端时整体进入只读模式（read/grep/glob/todo 可用）。 |

### 钩子与事件

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `docs/architecture.md`（事件分层）、`docs/agent-lifecycle.md`、`docs/event-producer-consumer.md`、`packages/core/tools/src/pipeline.ts`、`packages/core/tools/src/events.ts` | 三类事件：会话日志（要活过重载）、agent 实时事件（队列、步、状态、请求拦截）、能力事件（工具流水线、文件系统）。工具流水线是有序瀑布：执行前可拒绝或升级为询问，单调守卫一旦拒绝不能被后面的人改回允许，执行周围可以加超时，执行后可以改写结果或追加上下文。压缩、审批、用量都挂在这些点上，而不是改循环源码。 | `kernel/hooks.py` | 采纳一个总线，钩子可观察、可拒绝、可追加提示。MO 的点与 dsh 大致对应：`on_session_start`、`before_request`（步前与发请求前）、`after_response`、`before_tool`、`after_tool`、`on_compaction`、`on_approval`、`on_usage`、`on_end`。内置订阅者接 SSE、缓存遥测、JSONL 和费用。差异：不实现 Cordis 瀑布和 scope 过滤。引用门、中文守卫、重复调用守卫、开题阶段、学习记录作为钩子迁入，不留在循环里。 |
| `packages/experimental/hook-protocol/src/index.ts`、`packages/experimental/hooks-claude-code/`、`packages/experimental/hooks-codex/`、`packages/guard/repeat-tool-reminder/src/index.ts` | 实验桥把 Claude Code / Codex 的 hooks.json 命令钩子接到上述拦截点，合并时拒绝优先于询问。退出码 2 才阻断。重复工具提醒是顾问式的，不阻止调用。 | `kernel/hooks.py` | 采纳「钩子失败不应拖垮进程；拒绝要有模型看得见的理由」。差异：不运行外部 hooks.json，不桥接别的产品。重复调用守卫按计划做成 MO 自己的钩子，语义对齐现有 `TurnToolGuard`，而不是 dsh 在第 3/5/8 次重复时的文案。 |

### Profile 与配置

| dsh 路径 | dsh 做什么 | MO 模块 | MO 采纳 / 差异 |
|---|---|---|---|
| `packages/boot/app-boot/src/profile.ts`、`packages/bundle/base/`、`docs/architecture.md`（Profiles and bundles） | 一个 profile 是一次进程的插件树：有序 bundle、本机补丁、用户补丁。出厂模板是 web、headless、sdk、sdk-minimal、acp，决定的是整机表面，不是某一个智能体的人设。补丁按行替换配置。 | `kernel/profiles/loader.py` | 不把「启动哪套 UI」搬进 MO。MO 进程只有一个后端。Profile 只描述一个智能体配置。 |
| `packages/preset/agent-preset/src/index.ts`、`packages/preset/agent-preset-registry/src/index.ts`、`packages/preset/persona/src/index.ts`、`packages/core/system-prompt/src/index.ts`（persona 段） | 更接近 MO Profile 的是 agent preset：一份 Cordis YAML 列出该智能体额外挂载的插件，会话记住所选 preset。人设前缀/后缀、工具顺序、模型路由、压缩阈值、权限预设散落在多行配置里，没有一张表同时写下模型、工具、权限、限额和钩子。 | `kernel/profiles/loader.py` | 采纳「具名配置决定模型、提示、可见工具和权限档，会话记住这份选择」。差异：MO 是一份 YAML → `AgentProfile`（id、model、thinking、prompt、tools、permissions、limits、hooks、compaction、subagents）。由现有 8 个技能目录生成初版，另加对标 dsh 默认编程体验的 `general-coder`。加载器保证与 `catalog.py` 字段等价。改 YAML 不热替换已经冻结的工具集。 |

## 不照搬的部分

下面这些是 dsh 里有、MO 内核明确不搬的设计。对照表里的差异这里再收成清单，避免实现时顺手移植。

1. **Cordis 运行时。** 插件上下文、可逆 effect、scope 阴影、瀑布式 `next()`、HMR 与 profile 补丁热重载都不进入 Python 内核。扩展点只有 `hooks.py` 和 Profile。
2. **多代会话格式。** 不实现 `session.vN.jsonl`、zstd、单写者租约、跨版本迁移链和「打开时升代」。MO 是单文件 JSONL 加每步 fsync。
3. **SSH 远程沙箱与 Windows AppContainer 细节。** 不移植 SSH 远程后端；Windows 只做受限令牌尽力而为。Landlock 不直接调用（Python 无绑定），仅探测内核 ABI 并据此报告 enforcement。
4. **沙箱不管网络。** dsh 的模式词汇只有文件效果。MO 需要计划里写明的域名白名单，以及白名单外 ask。
5. **外部子代理与编排产品。** 不接 Codex、Claude Code、ACP、独立 dsh SDK 进程，不做 Ralph 循环、Agent Teams、父历史 fork 播种、目标轮次（goal）和定时任务。
6. **程序化工具调用（PTC / `run_code`）、持久 PTY、PowerShell、LSP、MCP、浏览器/计算机操作、插件市场。** 内置工具停在计划 2.3 的集合，外加可选 web。
7. **通用参数规则在 dsh 里不存在。** 不把 `approval policy = never` 理解成「全部允许」。MO 的 deny / ask / allow 匹配器和「本会话允许」是自己的规则，只借用档位名称。
8. **循环内无预算。** 不照搬「只能从外面 cancel 来停失控 turn」。`limits.py` 是 MO 新增的步数、token、费用和墙钟闸，触达先收尾再停。
9. **逐步改变工具集。** 不照搬每步 `resolve`、条件注册和 in-history 工具追加。会话级冻结与 `toolset_hash` 优先于「技能切换就换 schema」。
10. **压缩的表面替换。** 不照搬「摘要占住旧区间的位置 + 保留约 16% 原文尾巴 + 大块 headroom」。MO 保护固定头，摘要追加在尾部，旧正文以折叠占位出现。
11. **溢出的 token 预算与失败回退成全文。** MO 按字符预算落盘；不移植图像定价、附件仓库和「存盘失败就把超长原文留在上下文里」。
12. **外部钩子协议。** 不执行 hooks.json，不桥接 Claude Code / Codex 命令钩子。业务守卫是进程内 Python 钩子。
13. **应用 Profile。** `web` / `headless` / `sdk` 是 dsh 的进程组合，不是 `AgentProfile`。MO 的 loader 只读智能体 YAML。
14. **实现代码。** 不复制、不翻译 dsh 的 TypeScript。本文只记录概念和文件位置，供阶段 1 起按 MO 自己的类型重写。
