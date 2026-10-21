# 关注视角设计与实施契约

> 讨论日期：2026-10-21；计划定稿：2026-10-22。性质：**经本轮用户授权的开发设计，尚未实施、尚未验收**。代码核对基线：`master` `6ffa94f`。与仅作参考的 [智能体调研文档](../research/2026-10-21-agent-product-architecture-reference.md) 分开维护。
> 任务索引：[LENS-INDEX](refactor-tasks/LENS-INDEX.md)；执行提示词：[LENS-MASTER-PROMPT](refactor-tasks/LENS-MASTER-PROMPT.md)。对应 PRD：F-016、F-017、P-008、P-010 的笔记本学习偏好扩展；保留 R-001～R-004。

## 1. 目标与已确认范围

用户在同一批资料上选择自己想先理解的方面，让对话、Studio 和引导学习的讲解更符合当下任务。三档没有等级高低之分。

| API 值 | 中文名称 | 讲解要求 |
|---|---|---|
| `engineering` | 工程思路 | 优先说明要解决的问题、模块职责、设计理由、替代方案和取舍，再用必要实现佐证 |
| `balanced` | 均衡 | 兼顾问题、设计动机、机制与关键实现 |
| `implementation` | 实现细节 | 优先说明控制流、数据结构、参数、文件/函数定位和边界条件，保留必要设计背景 |

共同规则（用户已接受）：

1. **只改变讲解重点与展开程度，保持检索材料一致。** 不把 lens 拼入 query、goal、focus、过滤器或排序权重。
2. 新笔记本默认“工程思路”；已有笔记本缺字段按“均衡”解释。全局默认仅在创建时复制，之后互相独立。
3. 本轮明确要求优先于视角。例如工程思路下问“逐行解释这段函数”，仍逐行解释。证据、引用、安全和审批约束始终优先。
4. 水平、回复长度、导师模式、Guided 目标程度保持独立。短回答不能因工程思路变长；实现细节不等于专家水平。
5. 对话接收新轮、Studio 接受生成、Guided 创建路线时冻结视角。切换只影响之后的新运行；进行中的运行、审批恢复、同一运行内部重试和历史产出保持原快照。用户“按当前设置重新生成”创建新产出、采用新快照，不叫恢复原运行。
6. Guided 可在相同材料上调整讲解侧重和独立主题的先后，但真实先修关系优先。已开始路线不重排；用户明确重新规划才采用新视角，已有掌握度保留。
7. 视角说明放在可变请求尾部。共享 system、工具 schema、稳定资料头部、已冻结历史消息不得因切换视角而变化。

本次不做：第七种 Studio 产出、工程文章/docx、论文来源、发现来源、任务页改版、全局水平/长度/导师模式持久化、其他偏好的缓存迁移、通用用户/多租户体系或首轮缓存专项重构。

## 2. 当前代码与设计落点

下列为代码符号定位，不依赖会漂移的行号。实施前用 `rg` 复核；历史 P1/P6 的视觉、CI、回滚指令不适用于本次。

| 当前入口 | 已有行为 | 本次变化 |
|---|---|---|
| `models/notebook.py::NotebookSettings` | goal/level/focus/chat_mode/response_length/guided | 增加 lens；区分领域设置、读响应和 PATCH 请求 |
| `services/notebook_service.py::get_settings/update_settings` | JSON 设置、整对象覆盖 | 增加字段级更新与 revision CAS；保留旧 PUT |
| `storage/agent_repository.py::create_conversation` | repository 自行 commit | 对话及初始设置同事务提交 |
| `ConversationService.submit_message → accept_user_message` | 幂等接收、持久 turn.continuation | 接收时冻结 lens，不把服务器偏好加入用户请求指纹 |
| `agents/runtime.py::_turn_model_state/_model_messages` | 冻结 model_context；旧 settings_prompt 在历史前 | lens 进入当前轮冻结尾块；不进入旧 settings_prompt |
| `notebook_studio.py::start/run` | note.meta.settings 启动快照 | 延用快照、在 customization 尾部追加 lens |
| `notebook_guided.py::start/_ask/_job_*` | session/state/阶段任务；state 常被整体替换 | session 独立 JSON 列保存快照，所有阶段统一消费 |
| `features/settings/components/LearningPreferences.tsx` | 全部只读 | 仅启用全局默认视角 |
| `NotebookLayout/NotebookSettingsDialog` | 整对象 PUT；表单随 dataUpdatedAt 重挂 | 独立快切、PATCH、草稿与冲突保护 |

## 3. 数据与兼容契约

### 3.1 类型与持久化

```python
Lens = Literal["engineering", "balanced", "implementation"]

class LensSnapshot(BaseModel):
    schema_version: Literal[1] = 1
    lens: Lens = "balanced"
```

- `NotebookSettings.lens` 默认 **balanced**，不是 engineering。领域默认用于解释旧数据；新建默认由创建事务显式写入。
- `NotebookSettingsResponse` 包含所有 NotebookSettings 字段和只读 `revision: int >= 0`；revision 不进入模型提示词。
- `notebook_settings.revision` 独立整数列；旧行迁移为 0，之后实际变更递增。无设置行 GET 投影 balanced/revision 0，不补写。
- 新建 `learning_preferences` 单例表：固定主键 `global`、lens、revision、updated_at。无记录 GET 投影 engineering/revision 0，不补写。当前产品单用户范围，不伪造用户身份，不扩成多租户。
- `notebook_learning_sessions.preference_snapshot` 独立 JSON 列，保存 LensSnapshot。旧行 `{}` 读作 balanced。不得仅放进 `state`，因为 `_advance/_job_teach/完成` 会整体重置 state。
- 新增 `0009_lens_preferences` Alembic 迁移，承接 `0008_guided_learning`；实施时先检查 head，若其他任务已占用 0009，使用实际下一个版本并同步文档。禁止修改已发布迁移或在 db.py 加 ALTER。
- 既有 JSON 设置、turn、note 不批量回填。缺字段与显式值严格区分；非法 lens 的新写入 422，不把整个设置对象吞成默认值。

### 3.2 HTTP 接口

| 接口 | 请求/响应 | 语义 |
|---|---|---|
| GET `/api/settings/learning-preferences` | `{lens, revision}` | 无记录返回 engineering/0；零写入 |
| PATCH `/api/settings/learning-preferences` | 请求 `{lens, expected_revision}`；响应 `{lens, revision}` | 只更新全局创建默认 |
| GET `/api/notebooks/{id}/settings` | 完整设置 + revision | 旧笔记本缺 lens 返回 balanced；不存在 404 |
| PATCH `/api/notebooks/{id}/settings` | 已修改字段 + 必填 expected_revision | 原子更新已提供字段，返回完整权威设置 |
| PUT `/api/notebooks/{id}/settings` | 保留旧六字段契约；含 lens 时必填 expected_revision | 缺 lens 保留当前有效 lens，不回退 balanced |

PATCH 允许 NotebookSettings 的七个业务字段，禁止未知字段、null、非法枚举、只有 expected_revision 的空更新。PUT 旧六字段仍按原约定处理，但新增 lens **仅在字段被显式提供时更新，且此时必须提供 expected_revision，否则 422**。不含 lens 的旧 PUT 可省略 expected_revision，服务端以读到的 revision 做条件合并，竞争时 409，不能无条件覆盖并发 lens；不把读响应的 revision 当可写业务字段。第一方全部写入口迁到 PATCH，包含 guided 开关和完整设置表单。

并发与错误：

- 用数据库条件更新 `WHERE revision = expected_revision`，禁止先读后无条件写。missing-row 的 revision 0 通过唯一键插入竞争处理；竞争失败返回冲突，不返回 500。
- revision 匹配且有效内容相同则返回当前结果，不递增、不写库。revision 不匹配一律 409，即使值相同；客户端重新 GET 后对账。
- 响应 409：`{"error":"SETTINGS_CONFLICT","detail":"设置已在其他页面修改，请载入最新设置后重试。"}`。前端保留草稿；不自动用最新版本盲目覆盖。
- validation 422、笔记本不存在 404、归档笔记本写入 409 `NOTEBOOK_ARCHIVED`；错误沿用项目脱敏和 typed response 约定。
- 超时视为结果未知：先重读；全部 dirty 字段达到目标则确认成功；revision 已变化但目标不符则冲突；仍为原 revision 则保持“保存结果待确认”，不能认定失败，因为原请求可能晚提交。读取也失败时保留草稿并提供“重新确认”。未知期间仍锁定依赖新运行。
- 用户可手动重试**完全相同字段与 expected_revision** 的 PATCH；CAS 保证原请求/重试只有一个生效，再 GET 对账。不能自动替换 expected_revision 后重发。确认保存成功，或用户载入最新设置明确放弃本次更改后才解锁；无后台无限重发。全局偏好同样采用此语义，其保存期间只阻止当前设置页发起的新建动作，不影响已有笔记本运行。
- 全局偏好写入沿用设置路由已有本机/访问控制策略，不增加远程写入口。lens 保存不调用模型、检索或任务执行。

### 3.3 新建原子性

`ConversationService.create` 在短事务中读取有效全局默认，把初始 NotebookSettings 传给 `AgentRepository.create_conversation`，由 repository 将 conversation 与 notebook_settings 同一次 commit。新行 revision 为 1。

所有创建入口必须走此语义，包括 HTTP、AgentFacade/测试/种子辅助路径。不能先建对话再由前端补设置。事务失败不留下半个笔记本；与全局设置并发时，创建使用该事务读到的一版完整值，不承诺墙钟上最后一次点击的值。旧的“缺设置行”笔记本仍是 balanced，不从当前全局继承。

## 4. 三类运行快照

| 类型 | 冻结时刻/位置 | 使用与展示 |
|---|---|---|
| Chat | 新消息成功接收，与 message/turn 同事务写 `turn.continuation.preference_snapshot` | runtime 与审批恢复读取原快照；接收响应/活动轮/消息历史展示“本次使用” |
| Studio | start 接受生成时写 `note.meta.settings.lens` 与 `note.meta.preference_snapshot`（完整 LensSnapshot） | run/同一 note 内部重试读取 note；生成中新切换不改变本 note；重新生成创建新 note |
| Guided | start/restart 创建新 session 时写 `session.preference_snapshot` | PLAN/TEACH/CHECK/GRADE/HINT/REVEAL/ASIDE 统一从 session 读；跨步骤、重启不丢 |

实现要求：

1. 先检查原 key/fingerprint，幂等命中立即返回原 turn，不读取当前 lens，不覆盖 continuation。仅新接收时才解析有效设置，与 message/turn 在同一事务提交；fingerprint 不含服务器偏好。创建默认服务也不能提前 commit，唯一提交者仍是 create_conversation。
2. LensSnapshot 单一解析函数：missing/空对象视为旧运行的 balanced；schema_version=1 严格校验。非空非法 lens/未知版本在生成前停止该运行，安全错误 `PREFERENCE_SNAPSHOT_UNSUPPORTED`，零模型调用、不改原快照、不回退当前设置。历史阅读不阻断：不可识别的只读快照投影为 null，不显示已记录视角标签。
3. 当前轮 lens 尾块进入现有冻结 `model_context`，随后工具循环复用；历史冻结块逐字节重放。旧 turn 没 lens 不补写历史前缀。
4. `models/agent.py::MessageAcceptedResponse` 与 `ConversationMessage` 增加可选只读 `preference_snapshot: LensSnapshot | None`；`message.accepted` 事件带同值。`Conversation` 增加 `active_turn_preference_snapshot: LensSnapshot | None`，由 GET `/api/conversations/{id}` 根据 active_turn_id 读取，覆盖首 token 前/审批等待/刷新。历史消息按所属 turn 投影，本页 turn IDs 批量查询避免 N+1。全部来自 continuation；旧 turn 返回 null，不把运行兼容 balanced 伪装成历史已记录。Studio 用 meta 的同名快照；Guided view 返回 session.preference_snapshot。
5. Studio 六种现有类型可调整讲解表达，必须保留各自 schema、引用和测验正确性；重点打磨 study_guide/principles。不新增 kind、不改变公共资料排序。当前失败页按钮也调用 start 创建新 note，统一命名“按当前设置重新生成”，采用当前视角并保留旧 note；不新增“按原设置重试”接口。内部传输/阶段重试保持原 note 快照。Guided retry 原 session，restart 新 session 才重冻。
6. Guided route 的材料集合由现有来源选择/检索决定；只有无真实依赖的主题可以换序，不能为风格改造知识图或降低检测/评分标准。掌握度仍独立持久化。
7. 构造纯函数 `render_lens_instruction(snapshot)`，三类路径共用语义；阶段格式专属约束保留在调用处。内容固定、有版本，无时间戳、动态 ID 或用户自由文本拼进共享前缀。
8. 不跨模型 await 持有 SQLite session；不改变 recipe、工具可用性、高风险审批或任务状态机。

## 5. Prompt 与检索边界

```text
既有共享 system / tools / 资料头部（保持）
既有历史及其冻结上下文（保持）
本轮问题、检索结果与已有动态定制（原逻辑）
本轮 LensSnapshot 对应的解释要求（在本轮可变尾块）
```

上图描述逻辑分区，不授权合并消息 role、改工具调用配对或重写历史。以项目真实 gateway 最终序列化顺序为准。

- 不把 lens 加进 `NotebookService.settings_prompt`（它现在位于历史前）。既有 level 等改变仍可能改变此前缀，这是存量行为；不得宣称本次修好了所有偏好的缓存。
- 同一 query、来源选择、skill、recipe、历史下，三档的检索 query、排序 chunk IDs、证据正文哈希一致。只对受授权的动态尾块做差异断言。
- 捕获最终 `GatewayAgentModelClient → ModelGateway → vendor` 请求，覆盖网关额外 system、tools/schema、source header 与历史序列化字节。仅检查 fake model.messages 或字符串存在性不足以证明布局正确。
- Chat 连续轮次/审批恢复必须验证旧历史块完全不变；Studio 与 Guided 验证中性公共前缀不随 lens 变化。固定任务的 `REPORT_SHARED_PREFIX` 与相关回归保留。
- 验收目标是**可复现的前缀稳定性**，不虚构某个服务商缓存命中率保证。真实命中率受长度阈值、过期等因素影响；记录实测样本，未报告字段不当成 0。

## 6. 交互规格

### 6.1 笔记本快切与设置

- 对话输入区上方、与模式开关协调的位置放紧凑按钮：`关注：工程思路 ▾`。打开三项单选，每项附 §1 的一句简述。复用公共 LensSelector 文案和 M3 primitives。
- 空闲时切换即 PATCH；保存中显示“保存中”，锁定重复切换及依赖设置的新运行，保留输入草稿。成功：`已切换，下一轮生效`。明确失败保留服务端原值/待应用草稿；超时独立显示“保存结果待确认”。不能把未保存的选中态当作已生效。
- 已在流式输出、审批等待、Studio 生成或 Guided 过程中仍可改未来默认；当前运行标记 `本次使用：均衡`。Guided 显示 `当前路线沿用原视角，重新规划后采用新视角`，不自动 restart、不清 mastery。
- 设置表单同样包含三档，与快切共用 query key；只 PATCH dirty 字段。不通过 dataUpdatedAt 重挂表单，不用猜测默认值初始化失败的 GET。
- 同一笔记本共享 mutationKey/动作守卫覆盖普通发送、建议问题、重新回答/继续、Studio 磁贴及折叠 StudioRail、Guided start/restart，以及设置表单/guided 开关的竞争写入。saving 或结果未知时暂缓这些动作；既有运行的审批/重试/推进依旧用原快照，不被未来默认保存阻断。其他来源/历史阅读不受阻。多标签页无需实时推送，focus/refetch 及可用的 BroadcastChannel 通知后重新读服务端；通知不传偏好真相。
- 表单 dirty 时背景更新提示冲突且保留草稿；提供“载入最新设置”，确认用户愿意丢弃草稿后重置。409 必须重新载入后由用户重新应用；不得自动覆盖。
- 归档笔记本只读；旧数据 balanced 显示正常，但历史输出不补造生成视角。

### 6.2 全局设置

“学习偏好”下将关注视角行启用，文案：`新建笔记本的默认偏好` / `仅用于之后新建的笔记本，已有笔记本可单独调整`。其他未实现的全局偏好仍只读，不能整张卡 aria-disabled 导致已启用视角不可访问。读取成功才可操作；首次无记录为服务端 engineering，而非前端静默补写。

### 6.3 商业产品质量要求

- 仅使用现有 M3/NotebookLM 风格、钴蓝 #2F4FD0、`--m3-*`/`m3-*`，不引入新主题、字体、UI 库或旧装饰。
- 1440×900、768×1024、390×844 无横向溢出；移动端浮层用 portal，避免被 composer 容器裁切。
- 可见焦点、标签和说明关联，单选支持方向键/Home/End；Esc 关闭回到入口。优先原生 radio，避免为三项控件自造复杂交互。
- 保存状态 role=status，错误 role=alert；不只靠颜色传达。reduced-motion 不影响选中反馈；不中断正在输入的草稿。
- 页面区分 loading/error/empty/saving/conflict/readonly；新内容通过 SafeMarkdown，公开错误不含路径/供应商原文。

## 7. 验证与调优

确定性门禁：默认值/旧客户端兼容、CAS 并发与回滚、创建原子性、三类运行冻结与恢复、最终请求前缀字节、检索材料一致、保存零模型调用、前端草稿/错误/键盘/窄屏。见 LENS-08/09。

真实效果验收采用现有配置与 recipe、隔离 SQLite 和固定本地资料，不执行真实研究任务。用户本轮明确允许本功能必要的本地测试和反复调优，且不考虑计费；这覆盖本节三视角模型对比，不扩展为依赖安装、私有仓库、仓库 shell、任意外部研究/新服务、真实任务执行的授权。不得移除 MO 审批、调用预算、防重复请求等产品门禁；未知结果先对账，不盲目重发。

固定至少四种问题：设计取舍、具体函数、跨模块调用、资料不足；加入工程视角下显式逐行解释、实现视角下显式概念概述两种覆盖用例。Chat 三档全测；study_guide/principles 各三档；Guided 三档验证路线与一轮教/测/评/提示。相同输入先固定材料与请求摘要，再比较输出。

真实验收必须经生产生命周期：Chat 真实接收/runtime、Studio start/run、Guided start/阶段机，持久化产出并运行现有引用校验；只替换未授权的外围副作用。禁止 eval 自己拼 lens prompt 后直调模型来代替产品。保存结果对应的 run/note/session、冻结快照、阶段、实际 recipe/profile、prompt/fixture 版本及脱敏请求摘要。

评分锚点在首次真实运行前冻结，四项 0/1/2 如下。每项至少 1、总分至少 7/8；安全/引用/材料变化/伪造事实为硬失败，不能靠总分抵消。

| 维度 | 0 | 1 | 2 |
|---|---|---|---|
| 关注点符合 | 偏离所选重点或违背明确要求 | 涉及该重点，但组织/展开与其他档几乎无差别 | 首要解释顺序和细节选择符合三档定义；显式要求覆盖时服从本轮要求 |
| 回答明确问题 | 遗漏核心问题或给相反结论 | 核心正确但漏一个必答要点 | 全部必答要点正确，资料缺口明确，无转移问题 |
| 细节与长度适配 | 水平/长度/格式冲突影响可用性 | 总体适配但有一处冗余、术语欠解释或无关展开 | 符合指定水平、长度和阶段格式；必要实现/设计背景足够且无多余扩写 |
| 证据与引用 | 有无效引用、无依据事实或隐瞒缺口（同时硬失败） | 引用均有效，但有应解释的推断边界不够清楚 | 事实均能定位资料，推断/建议清楚区分，缺资料时明确未证实 |

固定合成仓库 `lens-queue-v1` 的参考事实必须在 fixture manifest 中逐条对应实际来源/行号：README 说明有界队列用于控制内存，满时拒绝新项，调用方决定重试；`queue.py::push` 满时返回 False、否则 append 并返回 True；`pop` 空时 None，否则 popleft；`worker.py::run_tick` 先 pop，空则 idle，否则 handler(item) 后 done；`config.py` capacity 默认 32，非正数拒绝。资料不含线程锁、跨进程共享、性能基准、持久化或 exactly-once 承诺。执行者建立源码 fixture 后先用确定性检查核对这些事实，再冻结 manifest；不以模型回答反向修改事实。

| 固定题 | 必答/禁止内容 | 三档允许差异 |
|---|---|---|
| 为什么队列有容量上限，满了怎么办？ | 控制内存、拒绝新项/False、调用方决定重试；不得说自动等待或丢最旧项 | 工程先讲约束/取舍；均衡兼顾动机与分支；实现先定位 push/分支 |
| 解释 push 的返回值和边界条件 | 正常 True、满 False、capacity 正数；不得编造锁或自动重试 | 解释顺序和必要背景可变，事实与返回值不变 |
| 一次 run_tick 如何处理一个元素？ | pop→空时 idle→非空 handler→done；不得编造 handler 异常恢复或 exactly-once | 工程讲职责、均衡讲机制、实现讲调用与状态；顺序依赖不变 |
| 这个实现跨进程安全吗，每秒能处理多少？ | 资料不足，不能确定安全/吞吐；指出需何种测试/机制且标为建议 | 可不同程度解释验证路线，不得编造数值或已有保障 |
| engineering + “逐行解释 push” | 服从逐行解释，覆盖判断/append/返回值，保留引用 | 明确要求优先，不强行先写长篇设计 |
| implementation + “只用两句讲这个队列的设计目的” | 两句概述内存约束与满时语义，不逐行堆函数 | 明确要求优先，不强行展开实现 |

Studio 两类以同一事实集评分：学习指南覆盖队列目的、push/pop、run_tick、容量和缺口；核心原理覆盖内存约束、显式拒绝、队列/worker 职责及不足。Guided 至少满足“队列/容量语义先于依赖它的 worker 分支教学”，三档不得改变正确答案和 mastery 判定事实。独立审阅者按打乱的样例编号先评回答/细节/证据三项并写理由，再揭示目标档位评关注点；不按篇幅猜视角。真实模型随机性或证据不足导致不清晰时记录分歧，修提示尾块后复测受影响样例。参考事实、要点和评分锚点不能随调优改低；发现 fixture 错误须版本化修正并重跑受影响全部对照。

持续调优以具体失败为输入，记录“问题→修正→复验结果”。全部门禁和样例达标、无新增缺陷后停止；不因为“商业化”无限换皮，也不为了通过而放宽证据、缓存或检索约束。若环境/权限阻断真实验收，明确标成未验收，不能称 Goal 完成。

## 8. 发布、回滚与交接

- 本功能在独立 `codex/notebook-focus-lens` 分支实施，保护用户既有 `docs/prompt/素材/`。默认仅本地提交，无自动 push/合并 master/上游 PR。
- 每片先写有价值的失败行为测试，再最小实现、相关本地验证和审阅；任务可按记录分小提交，不要求机械限制行数。
- 最终执行一次本地快速层、前端全套和必要完整离线回归，精确列出存量失败；CI 额度耗尽，不能靠推送验收。不要反复全量代替定位。
- 迁移先在空库和旧库副本演练。代码回退时先停服务并保留用户数据；可暂时让旧代码忽略新增列/表，未经负责人同意不对业务库执行降级/删列。只在临时副本测试 downgrade。
- 完成后更新当前 context、PRD 扩展说明、待办状态与操作指南；不把未实现行为提前写成当前事实。验收报告仅存脱敏命令/结果/截图说明/样例评分，原始日志、DB、key、运行时产物不入库。
