# MO 前端规范与实现上下文 v0.7

> 2026-10-21 按 master 代码核对。与 `MO_PRD.md`、`MO_Tech.md`、`MO_Backend.md` 共同约束实现。M16 时期的视觉方案（“动态研究图谱”、坐标脊柱、蓝图装饰）已被 Material 3 改版取代，相关历史记录见 `MO_DevPlan.md` 和 `MO_Process.md`，不能作为当前设计依据。

## 0. 不可违反

- 后端任务、会话、审批、证据、产物版本与报告状态是唯一真相源。
- `waiting_user` 必须阻断执行并清楚显示下一步；前端不得乐观伪造审批或完成状态。
- `fact | inference | recommendation | pending`、weak/missing evidence 与 evidence 关系不得隐藏。
- Markdown 必须经 `SafeMarkdown` sanitize（sanitizer 必须排在每条 rehype 链的第一位）；不得渲染不可信 raw HTML、raw tool arguments/result、stack、secret 或绝对路径。
- API 地址只来自 `VITE_API_BASE_URL`；UI 不显示其实际值。`VITE_*` 会进入浏览器包，不能放密钥。
- TanStack Query 保存服务端资源；Zustand（`stores/`）只保存草稿、选择、drawer 与 UI/motion 偏好。工作流事件订阅依赖稳定的 `refetch`；连接错误按 2、4、8、16、30 秒退避，成功事件后回到 2 秒。
- Agent（笔记本）与 Task 使用独立 layout、事件控制器与状态边界，只共享 primitives、typed paths 和 typed API。

## 1. 技术与路由

2026-11-11 复现实验：`/repro` 支持 Git/服务主机目录预览、导入生成计划，`/repro/:runId` 先显示来源、环境、目标命令、检查条件和预算，再分别提供批准与执行。服务端返回 `can_revise_environment` 时可用工作区虚拟环境生成新版计划，仍需重新批准。详情区分退出状态、验证结果、目标等级；数值关联执行步骤与完整日志；历史记录可读，证据缺失显示提示。Markdown 使用 `SafeMarkdown`。接口与范围见 [MO_Repro](MO_Repro.md)，本轮桌面/窄屏验收见 [验证记录](../testing/2026-11-11-repro-development.md)。

实验计划同时显示设计检查与目标验证。开题和科研产物复用设计检查组件。复现详情分别显示累计轮次时间、单条命令耗时和最近输出时间。累计计时最多依据最后一份快照推算 5 秒，之后显示「状态待同步」。规模卡需要主动选择。安装失败可打开相应步骤，历史运行可生成新的恢复计划并查看前后尝试。

开题在检查旁显示结构化的已声明条件，包括可用底库上限和计划规模。检查未完成时，可编辑契约标为草稿，避免将旧文字当作检查结果。

2026-11-13 S3 开题：顶部摘要读取服务端当前阶段和下一步；「进度」集中阶段栏与当前工作，「讨论」保留对话，「契约」集中声明条件、检查、文字草稿及冻结历史。知识地图按需打开，默认概念列表，可独立键盘选择；检查结果按提交概念归属，关闭后回到触发点。首页示例只填入想法，快速/深入采用原生单选，创建失败保留想法，未知结果先核对列表。共享路由过渡只挂载一次目标页，防止导航后立即输入被过渡结束时清除。

阶段推进或跳过的回执未知时，保留原阶段的操作保护；显式核对失败仍不能重复推进。成功读取到新阶段后，保护延续到父视图显示该阶段，防止旧界面再次推进；核对期间不自动启动下一阶段操作。该机制没有增加后端请求身份或幂等保证。

契约草稿由工作区持有，面板切换、查看先前阶段、刷新失败和迟到保存不会覆盖较新输入；显式且成功载入最新契约才替换草稿。普通文本保存不增加 `contract.version`，但已有结构化条件和检查时，后端 `_save` 将变更标记为 `DESIGN_REVIEW_STALE`，须重新核对。发布版本随真实派生产生。派生仅在最终阶段、无未保存草稿且服务端允许时开放；失败保留选择，未知结果读取真实关联任务确认，不自动重发、批准计划或执行。通用结构化条件修订仍为 S4 DEP-01，契约接口也未新增原子条件写或幂等回执能力。

React 19 + Vite 8 + TypeScript；React Router 7 对象路由 + 集中 `app/routePaths.ts`；TanStack Query v5 + Zustand；Tailwind CSS v4（`@theme inline` 在 `src/index.css`）+ Radix primitives；`@xyflow/react` + elkjs（工作流、调用路径流程图）；mermaid（调用路径导出）；`react-markdown` + `remark-gfm` + `remark-cjk-friendly` + `rehype-sanitize`；`motion`；`sonner` toast。

配置：`apps/web/.env` 的 `VITE_API_BASE_URL` 是浏览器可访问的 API origin，不带 `/api` 或尾斜杠；Vite 没有 API proxy，改环境文件后要重启 dev server 或重新 build。`api/client.ts` REST 超时默认 10 秒（`DEFAULT_API_TIMEOUT_MS`），长动作（如引导学习）单独放宽，SSE 独立处理。

路由（`app/router.tsx`，全部挂在 `GlobalShell` 导航栏下，按路由 lazy 加载）：

```text
/                         -> 重定向到 /agent
/welcome                  -> 产品展示（唯一不使用 M3 的页面）
/agent                    -> 笔记本列表（NotebookListView）
/agent/new                -> 新建笔记本（NotebookCreateView，确认后创建）
/agent/:conversationId    -> 笔记本工作区（AgentConversationView → NotebookLayout）
/proposals                -> 开题输入与最近开题
/proposals/history        -> 全部开题与搜索
/proposals/:conversationId -> 开题详情（复用同一会话查询键与事件订阅）
/repro | /repro/:runId     -> 复现准备与复现详情
/tasks                    -> 研究任务列表
/tasks/new                -> 新建任务表单（创建后 POST /plan）
/tasks/:taskId            -> 按状态重定向到对应阶段
/tasks/:taskId/plan | workflow | artifacts | evidence | comparison | basis | report
/tasks/:taskId/report/:sectionKey
/settings                 -> 设置（模型分工、API Key、权限默认、学习偏好里的关注视角）
/history 及 report/full、report/data 等旧书签 -> 显式重定向
```

详情路由先读取会话类型，旧开题链接和误入开题路径的普通笔记本通过 replace 纠正，保留查询参数及片段。创建和历史入口使用开题规范路径。开题和复现详情的全局新建入口回到相应表单并聚焦输入。设置不显示全局新建操作。

2026-11-13 S0/S1：旧地址在类型未确认时不抢先选中「笔记本」；首次临时读取失败可原地重试，有缓存时保留会话内容；401/403/404 进入对应错误页。任务的来源开题链接按持久化 proposal_id 查找会话并保留返回上下文。开题历史分别呈现读取失败、空历史、无匹配及缓存刷新失败。开题、对话及复现继续输入框保护中文组合输入与 keyCode 229；Shift+Enter 和触屏 Enter 换行。实现与设备验收边界见 [S0/S1 验收记录](../testing/2026-11-13-frontend-s0-s1.md)。

路由页只绑定参数和 feature container；复杂表单、时间线、图、reader 与多资源编排放在 `features/*`。

## 2. 视觉规范：Material 3 + NotebookLM

- **范围**：除 `/welcome` 外全站统一。欢迎页保留自己的美术方向（Three/R3F，route-split，工作台不加载 Three）。
- **令牌**：`src/styles/m3.css` 最后导入，`:root` 定义 `--m3-*` 色调令牌（seed/primary 钴蓝 `#2F4FD0`，surface 容器层级、outline、`warn/ok/error/info` 反馈面）、圆角 `--m3-r-*`、动效时长 `--m3-t*`。`src/index.css` 的 `@theme inline` 把它们暴露为 Tailwind 工具类，如 `text-m3-on-surface`、`bg-m3-warn-surface`、`border-m3-outline-variant`。
- **旧令牌桥**：`m3.css` 末尾的 “Legacy bridge” 把仍在使用的 `--mo-*` / `--ui-*` 变量和旧组件类映射到 M3 值。新代码直接用 `--m3-*` / `m3-*`，不要新增旧令牌；改旧组件时顺手迁到 M3。
- **组件**：按钮、分段按钮、菜单、对话框、加载器、骨架屏在 `components/ui/`。`menu.tsx` 的弹出层 portal 到 `document.body`，不会被滚动容器裁切；新的浮层（菜单、tooltip）同样用 portal。
- **风格规则**：浅色 surface + 色调块（tonal block）表达强调，不用左侧色条（stripe accent）、蓝图网格、编号坐标或深色卡片；字体 Figtree/Roboto + 自托管 Noto Sans SC；品牌思考标记（O-graph）用于对话等待、工具运行和 Studio 生成中。
- **动效**：短而克制（`--m3-t-fast` 等令牌）；`prefers-reduced-motion` 下压缩为近似静态；动画不能是状态变化的唯一提示；装饰层 `aria-hidden` 且不挡交互。

2026-11-13 S2：`WorkspaceHeader`、`ResponsiveWorkspace` 与 `ActionFeedback` 统一对象标题、空间分配外壳和异步反馈。正文及列表使用 16/28，代码 13/21，章节 22/30、小节 18/28，阅读宽度上限 720px 并与输入区同中心。首次错误、缓存刷新失败、提交失败、结果待核对和冲突分别呈现；缓存失败继续保留旧内容。菜单支持方向键/Home/End/Escape，Tab 按正常顺序退出，确认默认取消；分段选择用单个 Tab 入口。共享粗指针控件目标至少 48px，减少动态效果偏好继续保留状态信息。实际覆盖与设备边界见 [S2/S3 记录](../testing/2026-11-13-frontend-s2-s3.md)。

## 3. 笔记本工作区（`features/notebook`）

2026-11-13 S3 阅读：流式与最终消息共用 `NotebookMarkdown`。来源/证据和推断标记在清洗后的普通文本节点上处理，代码与已有链接不改写；相邻引用就地分组，多来源通过「另 N 处」打开。流式引用保持待核对，不提前跳转。代码工具栏在正文上方，按实际溢出提供换行；复制保留源代码空格及内部换行，宽表格在本容器滚动。上滑暂停跟随，回到最新后恢复；对话/引导模式切换重新绑定滚动容器。从对话、引导或 Studio 的引用进入来源后，返回恢复触发面板、位置和焦点，直接更换来源不继承旧返回入口。正文不逐 token 播报；完成提示等待事件与持久化消息对账，并通过初始会话详情隔离历史回放。

- `NotebookLayout`：左「来源」（`SourcesPanel`）、中对话（时间线和 `AgentComposer`）、右「Studio」（`StudioPanel`）；开题复用布局，面板名为「进度 / 讨论 / 契约」。`workspaceLayout.ts` 统一按视口和容器实际可用宽度分配空间，CSS 不再各自覆盖列数。
- 窄于 1024px 时单面板切换；1024–1439px 主栏至少 520px，最多一个辅助面板；1440px 起仅在主栏仍有至少 560px 时显示三栏。来源阅读和笔记需要额外宽度，空间不足时最近打开的辅助面板优先；容器比视口窄时继续降级。隐藏的面板保持挂载，保留来源、笔记、输入草稿和主会话控制器。
- 侧栏折叠：空间允许时保留 52px 图标栏（`NotebookRails.tsx`），不足时通过顶部「工作区面板」切换；tooltip 使用 portal。引用或引导学习从主面板打开辅助面板时记录返回焦点；缩窗隐藏当前焦点所在面板时移到相应切换按钮。
- 窄屏全局新建操作与底部导航放在正常布局中，避免盖住发送按钮；输入工具行可换行。工作区响应 visualViewport 高度变化，疑似软键盘出现时暂时隐藏底部导航。真实手机键盘、旋转和原生输入法仍待人工验收，不能据桌面模拟宣布通过。
- 来源：`AddSourceDialog`（任务 / 仓库 / 网页 / 文本 / 文件）、`SourceReader`、`RepoTreeView`（仓库文件树勾选）。`AddSourceDialog` 新增「论文」（arXiv / DOI / PDF 链接）。`DiscoverSourcesDialog`：输入目标 → 骨架加载 → 论文/仓库分组列表（角色标签、理由、原文链接，已在笔记本的项置灰不可选）→ 勾选后一次加入。最新回答下的「打开发现来源」用该问题预填目标（`agentUiStore.openDiscover`）。论文引用 chip 带页码（`S1.63·p8`），已删除来源的引用显示「来源已删除」。
- Studio：7 种产出磁贴（`studioKinds.tsx`），生成中显示阶段与停止按钮，每行的 ⋮ 菜单提供删除（带确认）；打开的笔记里可以「转为来源」和导出。`GlossaryView` 为可翻面术语卡（只看再看看、乱序、列表视图），`QuizView` 为代码自测，`callpath/` 为调用路径（步骤树 `CallPathTree` + 全屏流程图 `CallPathFlowchart`，可导出每条路径的 Mermaid）。
- 学习指南和核心原理可选择以实验材料为主，按目标、条件、已知结果和最小验证组织。其余产出沿用原有生成入口。
- 引导学习：`GuidedLearningView`，与对话共用模式切换；动作请求单独放宽超时，出错后重新拉取状态。
- 引用：`[S#.#]` 渲染为可点的引用 chip（`agentCitations.ts`），可跳到来源原文或代码位置。
- 笔记本设置（`NotebookSettingsDialog`）：学习目标、重点、关注视角、水平、对话模式（默认/导师）、回答长度。只 PATCH 改过的字段，并带打开时的 revision。草稿在后台刷新后还在；409 要用户点「载入最新设置」才丢草稿。
- 关注视角快切（`LensQuickSwitch`）：输入区上方的「关注：… ▾」，三项与设置页共用文案。保存中或结果未知时，发送、建议问题、重新回答、Studio 磁贴和收起栏、引导学习的开始/重新规划都先停住；已经在跑的审批、重试和推进不停。用户消息和进行中的一轮显示「本次使用：…」，没有快照就不显示这个标签。引导学习有进行中的路线时提示「当前路线沿用原视角，重新规划后采用新视角。」失败的 Studio 笔记用「按当前设置重新生成」另建一条笔记。
- 审批：高风险工具在消息流中显示审批卡（批准 / 拒绝 / 带评论拒绝），以服务端 `agent_approvals` 为准；Codex 式弹窗确认尚未实现（待办）。

2026-11-13 S3 笔记本：列表失败保留现有查询缓存，空列表与无匹配分别展示；新建名称可选，显式提交，结果不明先回列表核对。`NotebookTitleEditor` 统一显式保存、失败反馈和组合输入保护。添加来源在弹层打开期间保留各类型草稿，旧搜索占位项不能导入；发现来源逐项显示加入结果，成功/已有项不能再次提交。Studio 分成「创建学习材料」和「已有产出与笔记」，`useStudioGeneration` 位于工作区并由常规栏、折叠栏和引导入口共享。笔记正文草稿保存在当前工作区内存，返回 Studio、切换面板后可继续；取消未保存修改需确认，迟到保存不覆盖新输入。刷新或离开整个笔记本会结束这份内存草稿。新增独立控件在粗指针下以 48px 为目标，来源复选框放大的是实际点击区域。

来源全选汇总每项结果，整批结束才允许新的选择或删除；成功回执只更新对应来源，失败名称持续可见。发现来源在「加入」时通过现有 Query 重新核对 latest，读取失败或已选资格变化时不写入，保留可用选择。Studio 先确认当前产出列表可读，再允许生成；各类型定制草稿跨笔记往返保留，匹配的成功回执才清除。转来源的 pending/unknown 在当前工作区内保留；成功则按返回的来源 ID 核对，只有更新且成功的来源读取确认已移除后才能重新转换。接口没有转换请求回执或原子防重，界面不把未知结果猜成成功或明确失败。

S3 学习：引导学习显示当前目标、步骤、反馈和合法下一步，长目标有全文入口，完整路线默认折叠；phase、掌握度和视角快照来自服务端。开始目标与回答沿用组合输入保护，失败保留答案、不自动推进；`guidedActionRecorded` 按后端的规范化文字和提示指令核对结果。成功读取仍无法确认时可保留输入并明确继续，读取不重放写入。测验的本地对错与进度/掌握度保存分开反馈；未知进度继续后保持本轮本地练习，未知概念只停用该概念的掌握度写入。术语卡初读成功后才显示统计，等待保存时各翻页入口一致禁用；题干、选项和解释使用16/28阅读令牌。调用路径步骤列表可独立键盘阅读，全屏图关闭后回到入口；粗指针下图控制按钮也为48px。

当前笔记本内，已访问的引导学习及测验/术语笔记保留组件与请求状态：切换对话模式、返回Studio、打开其他笔记不会丢失目标/答案、本地练习状态或未知记录保护。隐藏内容不参与布局、键盘与读屏交互，停止其主动查询并关闭独立浮层；尚未结束的请求仍由原组件接收。切换笔记本会隔离这些状态；当前题目按会话、步骤与内容变化重置，替换学习材料只重置展示、不清除未确认写入。只保留访问过的学习笔记，删除笔记或离开工作区即释放；不保证刷新、跨标签或浏览器重启后的草稿恢复，也未把大规模笔记本性能计为已验收。

从引导总结明确开始新的薄弱概念复习时，术语卡以新复习集的第一张正面开始；普通笔记往返保留原位置。此展示重置不清空掌握记录的等待/未知保护，也不写入掌握度。

笔记本设置分组展开，作用范围始终可见；409与显式载入失败保留本地稿。较早保存成功或传输异常后GET核对成功均不关闭含有新修改的表单，后续保存使用已确认revision。记忆确认、拒绝、撤销有持续失败/待核对反馈，完整文字可读；全局记忆的跨对话作用范围在确认前明确。

## 4. 研究任务工作台（`features/tasks|plan|workflow|…`）

- 任务头部有横向阶段步进器；阶段可用性严格来自后端状态，每个区域只给一个主要操作并显示阻塞原因。
- 计划页（`features/plan`）：`planLoadState.ts` 把“已有计划 / 首读中 / 准备启动 / 生成中 / 偏慢（>30 s）/ 超时（>120 s）/ 失败 / 读取错误”区分开：`GET /plan` 404 后读 `GET /plan-generation`，`idle` 时只调用一次 `POST /plan-generation`，失败显示原因和重试。批准计划不会自动开始执行。
- Workflow 按单调 SSE sequence 对账；`waiting_user` 打开对应 drawer，审批 mutation 不乐观完成节点。
- Artifacts（六类 typed renderer，含版本、provenance、evidence coverage、矛盾、缺口）、Evidence（组合过滤与 `?evidence=` / `?claim=` 深链，目标被过滤时仍可见）、Comparison（权重总和门禁）、Basis（依据页）。
- Report：八章阅读面 + TOC + 证据抽屉；定向再生成明确会创建新版本。恢复按钮来自后端 `allowed_actions`，「批准本次重试」「改为有限报告」只提交恢复决定，不调用执行接口。

### 4.1 复现当前操作与反馈（2026-11-13）

- 长步骤与输出之前提供当前许可、规模确认或补充信息的直达入口；显式点击后才将焦点移至相应面板，内联许可不自动聚焦「允许一次」。全局许可弹窗初始焦点放在标题。
- 全局组件独占许可 SSE/轮询更新，复现内联卡读取同一 TanStack Query 缓存。`useKernelApprovalDecision` 与内存态 `approvalDecisionUiStore` 按许可 ID 共享提交中、结果未知和失效锁定，切换页面或另一张许可的结果不能解锁当前决定。它是临时交互状态，不替代服务端审批事实，也不持久化到磁盘。
- 读取失败、提交失败、结果未知、404 过期和 409 状态变化分别提示。结果未知必须显式 GET 核对；仍待处理时才可手动重新选择；已失效决定保持锁定。不自动重发 POST，不显示假成功。
- 继续说明仅在服务确认接受且草稿修订未改变时清空；失败或结果未知保留当前输入，迟到的成功响应不清除新写的内容。状态核对发现轮次或运行状态变化时保持禁止重发。未变化也不能证明原请求未被接收；文案明确这一限制，服务端请求去重仍属后续阶段。
- 无缓存的复现详情 404 显示「找不到这次复现」和返回列表，临时读取失败提供重新读取。受阻计划说明现有环境修订/恢复能力与通用设计编辑的限制；版本冲突可载入当前计划。批准仍绑定版本和 hash，执行是第二个明确动作。

## 5. 设置页（`features/settings`）

- 模型分工（`/api/models/capabilities` 安全白名单字段，按用途分组显示友好名称）。
- API Key（`ApiKeySettings`）：DeepSeek / 通义千问 / Kimi / Tavily 的保存、替换、清除与「测试连接」；只显示是否已配置、来源与末 4 位，输入框不回显已存值。后端只接受本机请求。
- 权限默认（`GET /api/meta/defaults`，失败时回退 `DEFAULT_PERMISSIONS`）。学习偏好里只有关注视角可改，文案是「新建笔记本的默认偏好」；水平、长度和导师模式仍只读，整张卡片不会因为这些只读项而禁用视角。

## 6. 页面状态、错误与 DoD

所有页面覆盖 loading / error / empty / success；相关页面还要覆盖 streaming、waiting_user、blocked、archived 与 retry。连接错误区分“前端未配置 API / 服务不可达 / typed API error”（`features/agent/connectionPresentation.ts`），不显示 base URL、绝对路径、stack、token 或 raw response。

前端 DoD：

- typed route / deep link / redirect / back-forward 正确；无 pathname substring page mode。
- TanStack Query / Zustand 边界未破坏；Agent / Task SSE 独立并最终与持久 API 对账。
- claim/evidence、version/quality 与 approval 语义完整；desktop/mobile 无横向溢出；键盘 focus、dialog、drawer 正确；reduced-motion 可用。
- 新 UI 使用 M3 令牌与 `components/ui` primitives，不引入旧装饰。
- 本地通过 `npm run test:contracts`、`npm run test:unit`、`npm run lint`、`npm run build`。2026-11-13 S0 基线及 S1 最终 lint 均无 error / warning；旧存量失败列表不再作为本轮豁免。交互改动补行为测试，界面改动附截图。实际次数和未完成设备项见本轮验收记录。

## 7. 读者报告与证据导航

- 工作流进入 `report_writer` 后显示独立报告进度卡：轮询只读 progress API，展示真实阶段、当前章节、已持久化完成数、已耗时和动态剩余区间。百分比要标明是阶段估算；质量复审触发定向修订时允许延长，不能伪装成线性精确进度。进度卡同时展示只读的摄取覆盖、零来源资料缺口和批准仓库未到齐。
- 模型响应超过阈值且没有恢复审批时，显示“仍在等待模型/受控重试”，并明确页面可安全离开、后台继续、返回后按服务端状态恢复。存在报告恢复审批时，进度卡改为暂停文案，冻结已用时，不显示后台继续。进度卡按钮来自后端 `allowed_actions`，不在前端再按失败码做第二套策略。`allowed_actions` 缺省时才沿用旧的失败码兼容：`EVIDENCE_INSUFFICIENT`、`RESEARCH_QUESTION_UNSATISFIED`、`APPROVED_OBJECT_COVERAGE_GAP` 和 `OPERATOR_REVIEW` 不提供「批准本次重试」。选择 `choose_bounded_report` 时，若 `requires_unknown_charge_ack` 为真，请求带上 `acknowledge_possible_duplicate_charge`；后端仍检查这份确认。`approve_retry` 在未知费用时同样带上确认。这些动作只提交恢复决定，不调用执行接口。付费动作附带 `approved_budget`：`max_logical_calls` 2、`max_transport_attempts` 2、`max_wall_seconds` 240。`request_replan` 与 `reject` 不带预算，确认字段为假。幂等键是 `recovery-${interrupt_id}`。重复问题同时展示 `required_input`，并展示后端 `next_action`。没有本次 operation 引用的已提交快照，或仍有阻断中的报告恢复时，进度不是完成，百分比低于 100。当前候选带 `blocker_reason` 时，进度卡最高显示 99%。progress API 暂时失败时只降级细粒度展示，不得宣称任务失败或停止。
- `/tasks/:taskId/report?version=:version` 以八章学习型文章为主要阅读面；标题区显示研究范围、版本、结论状态与预计阅读时间。质量和确认操作置于正文之后，详细数据不抢占文章主线。
- 文章证据入口携带 `reportVersion`、`section`，需要时再携带 `evidence`、`claim` 与 `relationship`。`/tasks/:taskId/evidence` 在历史模式只请求该版本的 evidence-index，不得把最新 Evidence API 或最新 claim 关系混入旧报告。
- 读者可见标签使用 `E01` 等稳定编号与来源标题，不显示原始 evidence/claim UUID；技术详情由显式 disclosure 控制，切换证据时默认收起。
- schema 1.0 或缺少 reader-ready 字段的快照显示兼容提示并保持可读，但属于 fallback draft，不能确认；完整读者报告可以按 `supported | conditional | insufficient` 展示。诚实且边界清楚的 `insufficient` 可以确认，兼容/不完整叙事不能。
- Markdown 一律经 `SafeMarkdown` sanitize；正文限制可读行宽并允许长文本换行，桌面使用 sticky 章节导航，移动端使用折叠菜单且不得产生横向溢出。
- loading/error/empty/fallback 都必须显式呈现；GET 查询不触发生成或迁移写入，生成、定向再生成和确认只走对应 POST。

## 2026-10-23 新增（UTC+8）

- `ApprovalModal`：Radix 阻塞式对话框。
  - 不能用 Esc 或点击外部关闭；多项审批排队，标题旁显示「1 / N」。
  - 刷新后由 `pending_approvals` 恢复；消息流只显示「等待你的审批」状态行和已处理的紧凑记录。
  - 动效 200ms，遵守 prefers-reduced-motion。
- Studio 第 7 个磁贴「工程实践拆解」（tone indigo）；S3 统一采用最小目标 240px 的自适应网格，末项遵循相同列宽。
- 设置 › 学习偏好：可保存关注视角、我的水平、回复长度、默认导师模式，每项单独 PATCH 并带 revision。
- 设置 › API Key：提供方列表由接口动态渲染，新增 rate_limited 状态。
