# MO 下一轮四项优化：方案（待用户拍板）

- 基线：`/workspace/MO-agent` · `feature/agent-nearterm` @ **5c880e6**。本文只做方案：没有改代码，没有提交。
- 现状截图（2026-10-21 01:2x 北京时间，1440×900，Vite :5176 + API :8000）：`/workspace/p5/plans/next4/shots/`
  - `agent-notebook.png`、`agent-list.png`：风格基准（Agent/笔记本页）
  - `tasks-list.png`、`tasks-list-full.png`、`tasks-new.png`、`tasks-new-full.png`
  - `task-overview.png`（会跳到报告页）、`task-plan.png`、`task-workflow.png`、`task-report.png`、`task-evidence.png`、`task-comparison.png`
  - `settings.png`、`settings-full.png`
  - 截图脚本：`cap.py`（只打开页面，不点击任何按钮）
- 相关材料：缓存报告 `/workspace/p5/research/cache-hit/REPORT.md`；设计审计 `/workspace/p5/design-audit/AUDIT.md`；NotebookLM 参考 `/workspace/p5/notebooklm-ref/REFERENCE.md`（Discover sources 弹窗是 L22/L80）。

---

## 0. 总览：要你拍板的事和推荐顺序

| # | 事项 | 推荐 | 工作量（含真实前端实测） |
|---|---|---|---|
| 1 | 关注视角（对话 + Studio 核心原理/学习指南 + 引导学习 + 「工程实践拆解」） | 设成三档视角；视角说明放在请求末尾，不进入共享前缀 | 3–4 天 |
| 2 | 研究任务页和设置页重构 | 先抽公共组件，再按 6 个阶段逐页替换；设置页从“只读能力展示”改成真正可以设置的页面 | 7–9 天 |
| 3 | 论文作为 Agent 来源 | 新增 `paper` 来源类型；入库按页切块，复用 materialize 和论文缓存；PaperQA 做成可选的深读工具 | 4–5 天 |
| 4 | Agent 模式的来源自动发现 | 做一个 NotebookLM 式的「发现来源」弹窗：仓库复用现有 repo discovery，论文新增一个按目标检索的薄封装；结果不进对话前缀 | 3–4 天 |

**推荐顺序：1 → 3 → 4，2 与它们并行。**
- 第 1 项最小，也是你之前已经同意的方向。它决定 Studio 和对话提示的结构，3 和 4 新增的论文内容要在这个结构上写。
- 第 4 项要依赖第 3 项：发现的论文必须能作为 `paper` 来源导入。
- 第 2 项基本只改前端，和 1、3、4 改的文件交集很小。它的第 0 阶段（公共组件）放最前，后面逐页替换可以和 1、3、4 并行。只有 `SourcesPanel` 和 `AddSourceDialog` 这两个文件 3、4 要改，第 2 项不碰它们。
- 设置页会新增「笔记本默认视角」和「论文来源偏好」，分别依赖第 1 项和第 3 项的字段，所以排在第 2 项的最后阶段。

**需要你决定的关键问题**（每项的“待决定”小节有完整选项）：
1. 视角分几档，新笔记本默认哪一档。推荐三档：工程思路 / 均衡 / 实现细节。新建笔记本默认「工程思路」，已有笔记本保持「均衡」。
2. 视角对 Studio 的影响范围。推荐只改写作要求，不改检索：缓存零损失。
3. 「工程实践拆解」是做成第 7 个 Studio 磁贴，还是在「核心原理」切到工程视角时自动变成它。推荐单独做第 7 个磁贴。
4. 任务详情页的布局。推荐三栏，和笔记本页同构：左侧阶段导航，中间内容，右侧依据抽屉。
5. 设置页是否新增后端「全局偏好」表（需要一次迁移）。推荐新增。
6. 论文来源的检索方式。推荐 v1 做按页切块、和代码共用检索，v2 再加 PaperQA 深读工具。
7. 发现来源时，论文是否需要审批卡。推荐不用审批卡：只检索，不写台账，不花多少钱；导入是用户自己点的。

---

## 1. 关注视角（工程思路 vs 实现细节）+ Studio 描述倾向

### 1.1 现状
- **对话设置**：`NotebookSettings`（`apps/api/mo_api/models/notebook.py`）有 `goal / level / focus / chat_mode / response_length / guided` 六个字段，**还没有视角字段**。设置以 JSON 存在 `NotebookSettingsTable.settings`（`storage/agent_tables.py:184`），所以加字段不用迁移。前端入口是 `features/notebook/NotebookSettingsDialog.tsx`，里面是 level、chat_mode、response_length 三个分段按钮。
- **对话提示**：`NotebookService.settings_prompt()`（`services/notebook_service.py:884-908`）生成一段英文 "Notebook configuration"。`AgentRuntime._model_messages()`（`agents/runtime.py:1366+`）把它作为 **稳定头部里的第 3/4 条 system 消息**，放在历史之前。所以只要改任何一项设置，下一轮从这条消息开始就全部未命中。缓存报告 §8 也记了这一点。
- **Studio 提示**（`services/notebook_studio.py`）
  - `_SYSTEM` 第 4 条规定：“提到代码时写出具体文件路径、函数/类名和行号范围”。
  - `KINDS["study_guide"]` 要求每一步以 `### 第 N 步：<要读的文件或函数>` 开头，并给出文件路径和行号。`KINDS["principles"]` 每个机制都要有“代码在哪：文件路径 + 函数名 + 行号”。**两者都偏实现细节**，这正是你说的“函数名级别”的来源。
  - 请求是两条消息：`[system=_SYSTEM]`，然后 `[user=来源片段（共享核心 64k 字符 + 本类型补充）+ 任务说明 + 定制]`。定制部分包括读者水平、学习目标、重点、本次要求和薄弱概念，都在**最后**。
  - `collect_context()` 里，共享核心的打分用到了 `focus`，也就是 `meta.focus + settings.focus + settings.goal`（`notebook_studio.py:136-137, 553-556`）。所以**任何进入 focus 字符串的东西都会改变共享前缀**。
- **引导学习**：`notebook_guided.py:641` 的 PLAN 提示规定“每步只讲一个概念（一个函数/类/参数/机制）”，同样偏实现。请求排布是“先来源、后任务”（`_ask`，L623），任务文字在末尾。
- **「工程实践拆解」**：还没做。Word 导出已经有了：`POST /notebooks/{id}/notes/{note_id}/export?format=docx`（`routers/notebooks.py:418-435`，用 `services/docx_writer.markdown_to_docx`）。新产物可以直接复用。

### 1.2 方案
**视角字段**：在 `NotebookSettings` 里加 `lens: Literal["engineering", "balanced", "implementation"] = "balanced"`。
- **工程思路**：讲问题是怎么拆的、模块怎么划分、为什么这样设计、有哪些取舍、有哪些可以迁移到别处的工程手法（缓存、分层、批处理、懒加载、配置驱动……）。函数名每节最多出现 1–2 个，作为“去哪看”的锚点；行号放进折叠的细节里。
- **均衡**：保持现在的写法。
- **实现细节**：保持或加强现在的走读写法，包括行号、数据形状和关键代码。

视角说明只维护 **3 段固定文本**，放在 `services/notebook_lens.py` 一个文件里，对话、Studio 和引导学习共用。视角只决定“写作倾向”，**检索不变**。

**对话（缓存零损失）**
- `settings_prompt()` **不包含视角**，稳定头部保持不变。
- 视角作为一轮的冻结上下文。在 `_turn_model_state()` 里，如果本轮视角和上一轮冻结记录的视角不同（第一轮视为不同），就往本轮 `blocks` 里加一句视角说明，再把 `model_context.lens` 写进该轮的 continuation。之后每次请求都按原样重放。这和 dsh “system prompt 改变时在历史里追加一条新的 system 消息”是同一个思路（REPORT §2）。
- 结果：切换视角时，**只多出约 80 token 的新增未命中**，历史前缀全部命中。
- 顺带可选：把 level、chat_mode、response_length 也迁到同一机制，这样以后改任何设置都不会让头部失效。这一步可以放到 1.6 的 Q4 再决定。

**Studio：核心原理和学习指南按视角写**
- `_SYSTEM` 第 4 条改成不偏向任何视角的写法：“需要指明代码位置时写文件路径和符号；细节程度按任务里的『视角』要求”。这会让 system 前缀**一次性**失效，只在部署后第一次生成时发生。
- `KINDS[*].instruction` 不再是单一字符串，改成按视角取变体：`instruction_by_lens = {"engineering": ..., "balanced": 现有文本, "implementation": ...}`。工程思路下的两个产物结构如下：
  - **学习指南（工程思路）**：
    - `## 你将学会什么`：能说清的设计思路，而不是“能说清某个函数”。
    - `## 理解路线`：4–6 个设计问题，按“问题 → 方案 → 取舍”展开，每步写“在哪看”，只写文件或模块。
    - `## 可迁移的工程手法`
    - `## 容易卡住的地方`
  - **核心原理（工程思路）**：
    - `## 一句话原理`
    - `## 设计拆解`：每个机制写“要解决的问题 / 朴素做法为什么不行 / 本仓库的做法 / 代价”，代码位置收进细节。
    - `## 关键参数背后的取舍`
    - `## 常见误解`
- **视角不进入 `collect_context` 的 focus**，共享核心和类型补充都不因视角变化。视角说明进**定制段**（在请求最末），产物的 `meta` 里记下 `lens`，前端显示“工程视角”标签。
- Studio 每次生成仍然可以单独指定视角：磁贴上的 ✏ 定制里有“本次视角”。它写进 `StudioRequest.lens`（可选），默认跟随笔记本设置。

**新增 Studio 产物「工程实践拆解」**（`kind="practices"`，第 7 个磁贴）
- **结构**：
  - `## 这个仓库在解决什么工程问题`
  - `## N 个值得学的工程实践`（4–7 个）：每条写“问题 → 做法 → 为什么有效 → 什么时候不适用 → 去哪看（文件/模块）”
  - `## 如果你要在自己项目里用`
  - `## 和同类做法的比较`：有论文或网页来源时才写。
- **引用规则放宽**：每个实践一节，**节末统一给 1–2 个引用**，不要求逐句对应。`validate_output()` 对这个产物不出“缺少引用”的警告，改成“每节至少 1 个引用”的检查。
- **导出**：产物详情的 `导出 ▾` 菜单里有 DOCX，直接复用现有导出接口，不用改后端。
- **通俗**：在指令里写明“面向懂编程但没读过这个仓库的人；先打比方再讲术语”。

**引导学习**
- PLAN 提示的末尾（任务段）加视角说明。工程思路下每一步是“一个设计决策 / 机制”，`concept` 可以是设计名（如“分层图 + 贪心下降”），`anchors` 仍然必须是片段标签。
- TEACH 和 CHECK 的问题改成“为什么这样设计 / 换成 X 会怎样”，不问“这个函数第几行做了什么”。
- 路线生成时冻结视角，写进 `NotebookLearningSessionTable` 的 JSON。学习途中切换视角不会重做路线，只会在下次「再学一轮」时生效。

### 1.3 界面
- **对话面板 ⋮ → 配置对话**（`NotebookSettingsDialog`）：最上面新增一行分段控件「关注视角：工程思路 · 均衡 · 实现细节」，下方一行灰字解释当前这一档。
- **输入框底部**：在「N 个来源 ▾」旁边加一个 28px 的胶囊「工程思路 ▾」，点开是 3 个选项，可以快速切换，不用进对话框。切换后对话中插入一条轻量分隔「· 之后按工程思路回答 ·」。这条分隔只在前端显示，后端靠冻结块实现。
- **Studio**：
  - 磁贴网格从 2×3 改成 2×4，第 7 格是「工程实践」（用齿轮/扳手类线性图标，新色相 indigo），第 8 格留空，或者放「研究操作」。
  - 产物列表每条显示视角小标签。
  - ✏ 定制弹窗加「本次视角」。

### 1.4 后端和前端改动清单
- **后端**：
  - `models/notebook.py`：`NotebookSettings.lens`、`StudioKind += "practices"`、`StudioRequest.lens`
  - 新文件 `services/notebook_lens.py`：三段文本，加上 `lens_note(lens)`
  - `services/notebook_service.py`：从 `settings_prompt` 中排除 lens
  - `agents/runtime.py`：`_turn_model_state` 在视角变化时冻结视角说明
  - `services/notebook_studio.py`：`_SYSTEM` 第 4 条、`KINDS` 按视角取指令、新增 practices、`validate_output` 的分产物规则、`meta.lens`
  - `services/notebook_guided.py`：PLAN、TEACH、CHECK 提示末尾加视角
- **前端**：
  - `types/notebook.ts`
  - `NotebookSettingsDialog.tsx`
  - `AgentComposer.tsx`：视角胶囊
  - `studioKinds.tsx`：第 7 种 + 图标 + 色相
  - `StudioPanel.tsx`：网格、标签、定制里的视角
  - `GuidedLearningView.tsx`：标题栏显示视角
- **数据和迁移**：无。settings 和 note.meta 都是 JSON 列，旧数据缺字段时用默认值 `balanced`。

### 1.5 缓存影响（按 REPORT §5 的实测量级估算）
| 场景 | 推荐方案 | 如果把视角放进头部或 focus |
|---|---|---|
| 对话里切换视角 | 新增未命中 ≈ 视角说明约 80 token，命中率基本不变（约 85%） | 历史全部未命中：第 6 轮约 15–20k token，每切一次约 $0.003（闲时）；切换后那一轮命中率会掉到 30% 左右 |
| Studio 切换视角重新生成同一种产物 | system + 共享核心约 28k token 照常命中；只有末尾的指令和定制（约 0.5–1k token）未命中 | 视角进 focus 会改变共享核心的排序，整次未命中（约 28k token） |
| Studio 不同产物之间 | 和现在一样共享约 28k token 的前缀 | 同上 |
| 部署当天 | `_SYSTEM` 改写会让每个笔记本的第一次 Studio 生成整次未命中，之后恢复 | — |
| 引导学习 | 任务段本来就在末尾，没有影响 | — |

需要验证的指标：用 `/workspace/p5/cache/flows.py` 新增一个 `lens_switch` 流程：对话 4 轮，第 3 轮切换视角，再生成同一种 Studio 产物两次（两种视角各一次）。要求 `agent.turn_fast` 第 2 轮起的命中率 ≥ 85%，`notebook.studio` 第二次的命中 token ≥ 27k。

### 1.6 风险
- 工程视角写得太虚：没有锚点就变成空话。缓解：每节至少一个“去哪看”（文件或模块）和一个引用。`_BANNED` 套话检查照旧。
- 「工程实践拆解」和「核心原理（工程视角）」内容重叠。缓解：两者分工写进指令。核心原理讲“这个算法为什么成立”，工程实践讲“这些工程手法能不能搬到别处”。
- 术语卡片和自测天然偏实现，视角对它们只做轻微调整：工程视角下自测题多出“设计取舍”类的题。

### 1.7 测试（在真实前端上跑）
1. 单测：`test_prompt_cache_layout.py` 新增两条。一条验证切换视角时第 N+1 次请求仍然只追加。另一条验证 Studio 两种视角下 `messages[1]` 前 64k 字符完全一致。
2. 在 :8000 上，用 hnswlib 和 ultralytics 两个笔记本，分别生成「核心原理」「学习指南」两种视角各一份，以及「工程实践拆解」并导出 DOCX。截图对比；统计函数名在全文中的密度（反引号数量 ÷ 段落数），工程视角目标是降低 50% 以上。
3. 对话问同一个问题（“HNSW 为什么要分层”），分别在两种视角下回答，截图对比。
4. 引导学习在工程视角下走完一轮。
5. 用 `MO_CACHE_LOG` 收集命中率，和 REPORT 的 after2 对比。

### 1.8 工作量
约 3–4 天：后端 1.5 天，提示调优和真实对比 1 天，前端 0.5–1 天，测试和截图 0.5 天。

### 1.9 待决定
- **Q1 分几档？**
  - A：两档（工程思路 / 实现细节）
  - B：三档（再加“均衡”）
  - **推荐 B**。“均衡”就是现在的写法，旧笔记本可以零变化迁过来。
- **Q2 默认视角？**
  - A：全部默认工程思路
  - B：全部默认均衡
  - C：新建笔记本默认工程思路，旧笔记本保持均衡
  - **推荐 C**
- **Q3「工程实践拆解」的形态？**
  - A：独立的第 7 个磁贴
  - B：核心原理在工程视角下自动变成它
  - C：作为核心原理的一个子选项
  - **推荐 A**。A 结构最清楚，也方便单独导出 Word。
- **Q4 其他设置是否一起迁到“冻结说明”机制？**
  - A：只迁视角
  - B：level、chat_mode、response_length 也一起迁
  - **推荐 B**，大约多 0.5 天，以后改任何设置都不会让缓存失效。

---

## 2. 研究任务页和设置页重构

### 2.1 现状审计（对照 `shots/`）
**风格分裂的量化**：统计各目录 tsx 中的 ds.css 设计系统类名（`ui-*`）和 Tailwind 原始色类（`text|bg|border-<color>-<n>`）：
| 目录 | 原始色类 | ui-* 类 | font-mono/原生 select | 行数 |
|---|---:|---:|---:|---:|
| features/notebook（基准） | 0 | 150 | 1 | 4383 |
| features/evidence | 41 | **0** | 9 | 607 |
| features/research-artifacts | 50 | **0** | 11 | 547 |
| features/report | 40 | 17 | 5 | 1714 |
| features/workflow | 21 | 18 | 0 | 1078 |
| features/plan | 12 | **0** | 2 | 725 |
| features/tasks | 11 | 8 | 5 | 766 |
| features/comparison | 9 | 0 | 2 | 156 |
| features/settings | 0 | 2 | 0 | 135 |

另外，`index.css`（3130 行）里还留着 1190 条旧的 `.mo-*` 规则（“blueprint”时期），和 `styles/app.css` 里的新规则互相覆盖。

**问题清单**
| # | 页面 | 问题 | 证据 |
|---|---|---|---|
| T1 | 任务头部 | 阶段条上「3 报告」**不在当前页时也是一块实心钴蓝平行四边形**。原因是 `index.css:480` 的旧规则 `.mo-task-stage-link[data-stage-progress='current']`：`background: var(--mo-blueprint-blue)` 加 `clip-path`，盖过了 `app.css:892` 的新下划线样式。审计 A2 说过要去掉，但没改干净。 | `task-plan.png`、`task-workflow.png`、`task-evidence.png` |
| T2 | 任务头部 | 标题条是 kicker「研究任务」+ 整段 goal 大标题 + 右上角状态点，和 Agent 页“全局顶栏里只有一行标题”的结构不一致；在笔记本页，标题放在全局头部的 slot 里，任务页没有用这个 slot。 | `task-report.png` |
| T3 | 任务列表 | 每一行都是全宽的大卡片，留白很大，一屏只能放 4 条。看不到仓库、论文、进度，只有一个状态小点。卡片样式和笔记本列表的网格卡片对不上。 | `tasks-list.png` vs `agent-list.png` |
| T4 | 新建任务 | 顶部是带插画的横幅，里面就有「创建并开始规划」按钮，排在表单之前，**用户还没填就有提交按钮**。表单上方有一条 1px 的黑色粗线。输入框是原生 textarea 加灰边框。右侧「受控启动」说明栏的字号和间距是另一套。「高级设置」是方角的折叠条。 | `tasks-new-full.png` |
| T5 | 计划 | 三个方角的手风琴卡片，加上原生 `<details>` 的 ▶ 三角，再加一块白底横条里的单个按钮，三种容器混在一起。窄列居中，右边留了大片空白。 | `task-plan.png` |
| T6 | 进度 | 纯列表，副标题是 10px 灰字，下面全是空白；没有用 Studio 已有的阶段条（`.mo-stage`）、`ui-status`、呼吸点这些现成元素。 | `task-workflow.png` |
| T7 | 依据 | 页面顶部是蓝色粗线 + 等宽字体的「证据索引 · 关联」；`E-01` 也是等宽钴蓝字；标签是方框描边；4 个**原生 select** 横排；右栏又有一层边框，正文里还嵌着框（`EvidenceView.tsx` 里有 `border-t-2 border-blue-700`、`font-mono text-xs uppercase text-blue-700` 等）。 | `task-evidence.png` |
| T8 | 报告 | 整体最好，但「第 01 章」是等宽蓝字，质量提示是红色描边胶囊，「约 22% 的句子…」是脚注灰字，阅读页和笔记本的 NotebookMarkdown 排版也不一致。 | `task-report.png` |
| T9 | 对比/产物/依据 | 原生 select、等宽 ID 和方角表格。 | `task-comparison.png` |
| S1 | 设置 | 页面是“设置与能力”，**没有一项可以设置**，全是只读的模型 profile 和权限指南（`SettingsView.tsx` 只有 24 行）。 | `settings-full.png` |
| S2 | 设置 | 路由表直接显示后端键名（`report_outline`、`report_grounding`、`report_pedagogy`），用户看不懂。`deepseek-flash` 出现了两张同名卡片。 | 同上 |
| S3 | 设置 | 和笔记本相关的偏好（默认水平、默认视角、论文来源、云端向量化开关）分散在笔记本的对话框里或环境变量里，没有一个总入口。 | — |

### 2.2 设计原则（从 Agent 页抽出来的规范）
- **布局沿用笔记本页**：页面背景 `--ui-bg`，内容放在 20px 圆角的 `ui-panel` 里，面板之间留 12px，三栏可以收起。
- **只用 ds.css 的 token**，见 `styles/ds.css`：
  - 颜色：`--ui-*` 和 Studio 六色 `--tone-*`
  - 6 级字号，最小 12px
  - 4 种圆角：8 / 12 / 16 / 20，加上胶囊
  - 3 级阴影：`--ui-sh-1` 到 `--ui-sh-3`
  - 动效：`--ui-ease-out`、`--ui-ease-spring`
- **组件只用现有的 ui-***：
  - 按钮：`ui-btn` 的 primary / secondary / ghost / tint / ink / link / icon 变体
  - 容器和标签：`ui-card`、`ui-chip`、`ui-tag`、`ui-status`、`ui-callout`
  - 交互：`ui-seg`、`ui-menu`、`ui-dialog`、`ui-field`
  - 加载和动效：`ui-skel`、`ui-loader`、`ui-phase`、`ui-reveal`
- **新任务页禁止使用**：Tailwind 原始色类、font-mono（代码除外）、原生 select、方角边框容器。用一个 lint 脚本保证：`rg` 扫描 `features/{tasks,plan,workflow,evidence,comparison,report,research-artifacts,settings}`，在 CI 本地脚本和 `npm run lint:ds` 里执行。

### 2.3 公共组件（第 0 阶段先抽出来）
放进 `components/ds/`。来源说明：组件都从笔记本页现有实现里抽取，不是新写一套。
| 组件 | 来源 | 用途 |
|---|---|---|
| `PageHeader`（标题 + 一行说明 + 主按钮 + ⋮） | `NotebookListView` 页头 | 任务列表、设置 |
| `HeaderTitleSlot` | `app/layouts/headerSlot.tsx`（笔记本标题已经在用） | 任务详情把标题放进全局顶栏 |
| `Panel`（标题栏 + 收起按钮 + 内容） | `NotebookLayout` 的三栏 | 任务详情三栏 |
| `Select`（基于 ui-menu，替换原生 select） | 笔记本列表的「最近更新 ▾」 | 依据、对比、任务列表的筛选 |
| `SearchField` | 笔记本列表搜索框 | 各列表 |
| `StatusPill`（统一状态色：运行中呼吸点 / 等待审批琥珀 / 完成绿 / 失败玫红） | `ui-status` | 任务状态、步骤状态 |
| `Stepper`（横向或纵向，带动画） | Studio 生成中的 `.mo-stage`（`app.css:418-426`） | 任务阶段、进度页 |
| `ItemCard`（左侧色条 + 标题 + 一行说明 + 元信息 + ⋮） | 术语卡片的列表视图、来源行 | 证据、产物、任务行 |
| `EmptyState` / `Skeleton` | `ui-skel`、`ui-loader-block` | 所有页面 |
| `CitationChip`（灰色小数字，悬停预览） | `agentCitations.ts` 和笔记本里的引用 | 报告、证据 |
| `ApprovalBar`（一个主按钮 + 次按钮 + 更多 ▾） | 审计 F4 的规范 | 计划、进度里的审批 |

### 2.4 新的信息架构和布局
**A. 任务列表 `/tasks`**（`TaskListView.tsx`、`components/TaskListItem.tsx`、`TaskFilters.tsx`）
- 和笔记本列表同构：`PageHeader`「研究任务 · ＋ 新建任务」，下面一行是搜索框、状态 `Select`、排序 `Select` 和网格/列表切换。
- **列表视图（默认）**：每行 72px，内容依次是：
  - 状态点和状态文字
  - 标题（一行截断）
  - 第二行灰字：仓库数 · 论文数 · 最近活动
  - 右侧：迷你进度（4 段小条：计划 / 进度 / 报告 / 依据）和 ⋮
- **网格视图**：和笔记本卡片一样，卡片头部用该任务模板的色相。
- **分组**：「进行中 / 待你处理（等待审批、计划待确认）/ 已完成」。「待你处理」放在最上面。

**B. 新建任务 `/tasks/new`**（`TaskCreateView.tsx`）
- 去掉横幅，改成单列居中、最大宽度 720px 的「对话式输入」，和 `AgentNewView` 的 composer 同构：
  - 一个大输入框，写研究目标，24px 圆角，带毛玻璃
  - 下面一排示例胶囊
  - 「＋ 仓库」「＋ 论文」两个胶囊点开后各是一个小输入行，替换掉现在的两个大 textarea
  - 「高级设置 ⌄」改成 ghost 链接，点开是 `ui-dialog`
  - 右下角只有一个主按钮「开始规划」
- 「先计划，再执行」的三步说明改成输入框下方一行灰色的 3 段说明。

**C. 任务详情**（`TaskLayout.tsx` + 各 Route）
推荐三栏，和笔记本页同构：
```
┌全局顶栏：O · [任务标题（slot）] · 状态胶囊 ······· 笔记本 研究任务 设置┐
├──────────┬──────────────────────────────────┬────────────────┤
│ 阶段导航 │ 主内容 Panel                      │ 依据抽屉（可收起）│
│ ● 计划 ✓ │ （计划 / 进度 / 报告 / 对比 / 产物）  │ 选中句子的证据    │
│ ● 进度 ✓ │                                  │ 论文页码 chip     │
│ ● 报告 ◐ │                                  │ 「在笔记本中打开」 │
│   └ 8 章 │                                  │                │
│ ● 依据   │                                  │                │
│ ─────── │                                  │                │
│ 在笔记本中学习 → │                          │                │
└──────────┴──────────────────────────────────┴────────────────┘
```
- **左栏**用纵向 `Stepper`，报告下面展开章节目录，替代现在报告页内嵌的目录。这样修掉 T1 和 T2，并删除 `index.css` 中 `.mo-task-stage-*` 的旧规则。
- **计划**：一张 `ui-card` 写摘要；澄清 / 仓库 / 权重三项改成同一种 `ItemCard`，做成可展开的行；「计划步骤」用 `Stepper` 预览；底部是 `ApprovalBar`。
- **进度**：纵向 `Stepper`。当前步骤的节点呼吸，连接线是流动虚线（审计 §4.1）。每一步可以展开看产物摘要。右上角只放一个「查看报告」主按钮。
- **报告**：保留阅读排版，章节号改成正文字体，质量提示改成一张 `ui-callout--warning`，引用改成 `CitationChip`；版本选择用 `Select`。
- **依据**：
  - 顶部用 `SearchField`，再加 3 个 `Select`：来源、强度、论断。
  - 列表用 `ItemCard`：左侧色条表示强度，`E01` 改成普通字体的灰色小号，标签改成无边框的 `ui-tag`。
  - 右侧关系面板并入右栏的依据抽屉，不再单独占一栏。
- **对比 / 产物 / 依据（basis）**：表格统一成 `DataTable` 的新皮肤（12px 圆角，表头 `--ui-surface-2`），去掉等宽 ID。

**D. 设置 `/settings`**（`SettingsView.tsx` + `components/*`）
改成左侧分类导航、右侧表单，和 macOS 系统设置的结构一样：
| 分类 | 内容 | 数据来源 |
|---|---|---|
| 学习偏好 | 新建笔记本的默认关注视角、水平、回答长度、是否默认开导师模式 | 新增 `app_preferences`（见 2.5） |
| 论文与来源 | 论文来源开关（arXiv/OpenAlex/S2/Crossref）、发现来源时每次最多候选数；仓库向量化方式「本地（默认）/ 云端 Qwen（代码会离开本机）」，选云端时要二次确认 | 偏好表；对应 `config.py` 的 `repo_embedding_provider`，**运行时覆盖，不改 .env** |
| 模型 | 一张卡展示当前对话、报告、向量化分别用哪个模型（中文用途名，替换 `report_outline` 这类键名）；同名 profile 合并成一张；“待配置”的放进折叠 | 现有 `useModelCapabilities` |
| 权限默认 | 新建任务时的默认权限开关（联网、克隆仓库、冒烟测试……），现在只是只读指南，改成真正保存 | 偏好表 → 由 `TaskCreateView` 读取默认值 |
| 用量与缓存（可选） | 最近 7 天的 DeepSeek 命中率、费用估算 | `MO_CACHE_LOG` 的汇总；没开日志时隐藏 |
| 关于 | 版本、提交号 | 现有 meta API |

### 2.5 数据模型和迁移
- 新增 alembic `0009_app_preferences.py`：建表 `app_preferences(key TEXT PK, value JSON, updated_at)`，单用户，只存一行 `key="default"`。
- API：`GET/PUT /api/preferences`，Pydantic 模型 `AppPreferences`。`NotebookService.create` 用它作为新笔记本 `NotebookSettings` 的初始值，`TaskCreateView` 用它作为默认权限。
- 向量化方式的覆盖：在 `get_settings()` 的调用点合并偏好，只覆盖 `repo_embedding_provider`。**不写 .env，不打印 key**，选云端前提示用户代码会被发到外部服务。
- 任务页本身不需要迁移。

### 2.6 分阶段落地（每个阶段都可以单独合并）
| 阶段 | 内容 | 天数 |
|---|---|---|
| P0 | `components/ds/` 公共组件（2.3）、`lint:ds` 脚本、删除 `index.css` 里和任务阶段条冲突的旧规则 | 1 |
| P1 | 任务列表 + 新建任务 | 1 |
| P2 | 任务详情外壳（三栏、标题放进 slot、纵向阶段条）+ 计划 + 进度 | 1.5 |
| P3 | 报告页小修 + 依据页重写 + 对比 / 产物 / 依据表格换皮 | 2 |
| P4 | 设置页（偏好表 + 迁移 + 5 个分类）。依赖第 1 项的 lens 和第 3 项的论文偏好 | 1.5 |
| P5 | 动效补齐（进入、悬停、阶段切换）、1280/1440/移动端截图回归、无障碍检查 | 1 |
合计 7–9 天。

### 2.7 风险
- 任务页测试多（`TaskLayout.test.tsx` 有 330 行，还有各 View 的测试），不少断言依赖 DOM 结构，改版时要同步更新快照和查询，这部分大约多花 20% 时间。
- 删除 `index.css` 旧规则可能影响欢迎页和报告页。每个阶段都要全站截图对比，复用 `cap.py`。
- 三栏布局在 1280 宽度下很挤。规则是右栏默认收起，选中句子时再滑出。
- 设置页的“云端向量化”开关涉及代码外发，要保留默认关闭和二次确认。

### 2.8 测试
- 每个阶段：`npm run build`、vitest 全量、`lint:ds` 结果为 0。
- `cap.py` 截 1440/1280/390 三种宽度，前后对比。
- 真实走一遍完整流程：新建任务 → 计划审批 → 执行 → 报告 → 依据，每页截图。
- 设置里改默认视角后新建笔记本，确认视角生效。

### 2.9 待决定
- **Q5 任务详情的布局？**
  - A：三栏，和笔记本同构
  - B：保留顶部横向阶段条，只换皮
  - **推荐 A**。B 改得少，但和 Agent 页仍然不像。
- **Q6 设置页是否新增偏好表（需要迁移）？**
  - A：新增，设置页变成真的可以设置
  - B：只换皮，保持只读
  - **推荐 A**
- **Q7 「用量与缓存」页要不要做？**
  - A：做（需要默认打开 `MO_CACHE_LOG`）
  - B：先不做
  - **推荐 B**，先放进后续。
- **Q8 是否先出样稿？**
  - A：先做 3 张静态样稿（任务列表、任务详情、设置），确认后再写代码
  - B：直接实现，按阶段截图给你看
  - **推荐 A**，大约 0.5 天，能避免大改后返工。

---

## 3. 论文作为 Agent 模式的来源

### 3.1 现状
- **来源类型**：`SourceKind = task | repo | url | text | file | note`（`models/notebook.py:11`）。`NotebookSourceCreate.kind` 只接受 `task | repo | url | text`，文件走 `POST /sources/upload`。`NotebookSourceTable.kind` 是普通字符串，`meta` 是 JSON，**加新类型不需要迁移**。
- **论文现在进入笔记本的方式**：
  - **间接**：添加任务或者「复用分析」的仓库时，`notebook_repo.py:336-356` 会把该任务台账里 `source_type=="paper"` 的证据，按每 4 条一组拼成 `section="paper"` 的分块（最多 12 条）。这是**论文证据摘要**，不是论文原文。
  - **当作普通文件或网页**：用户可以上传 PDF，或者添加 arXiv 链接作为 url 来源。`parse_pdf()`（`notebook_ingest.py:375`）把所有页拼成一整段文字，**页码丢了**，切块也不知道章节。所以引用里看不到页码，也不知道它是论文。
- **论文管线**（任务侧）：
  - `services/papers/materialize.py`：`parse_paper_url` 能识别 arXiv、OpenReview、PDF 直链和论文网页；`materialize_paper` 下载后缓存到 `paper_index_dir/files`，并带上 citation 和元数据。
  - `services/papers/deep_read.py`：`deep_read_gap` 用 PaperQA 精读 1–2 篇全文，每段证据带页码或章节定位。
  - `adapters/paper_research/paperqa_adapter.py`：`query_papers(doc_paths, question, task_id=…)`，索引目录按 `task_id` 区分。
  - 元数据缓存：`PaperRecordTable` 和 `PaperCardTable`（`storage/tables.py:545-578`），主键是 `paper_key`（`arxiv:…` 或 DOI）。
  - 规范化函数：`models/paper.py` 里的 `normalize_arxiv_id` 和 `normalize_doi`。
- **对话检索**：
  - `NotebookService.search()`（`notebook_service.py:776`）用 `rank_chunks` 做词法排序，所有来源的分块混在一起排。
  - `build_context_parts` 先给稳定部分（导读摘录），再按问题检索 top-14。
  - 引用格式 `[S{n}.{k}]`，前端 `agentCitations.ts` 负责解析。
  - 报告页已经有 `components/common/PaperExcerpt.tsx`：中文摘要在前，下面是定位 chip，原文折叠起来。

### 3.2 方案：新增 `paper` 来源类型
**三种添加方式**（`AddSourceDialog` 新增「论文」入口）
1. **从研究任务里选**：新接口 `GET /notebooks/{id}/paper-options?q=`，列出这些论文：
   - 已绑定任务的 `paper_urls`
   - 这些任务的 scout 结果（`PaperScoutResultTable` 里的 picks 和 cards）
   - 台账里已经精读过的论文

   每条显示标题、年份、角色（原始论文 / 综述 / 基准……）和“已有全文 / 仅摘要”，可以多选后添加。
2. **arXiv / DOI / 链接**：粘贴 arXiv、DOI、OpenReview 或 PDF 链接。链接解析用 `parse_paper_url`，DOI 走 Crossref 或 OpenAlex 拿元数据，有开放全文时再下载。
3. **上传 PDF**：上传接口 `POST /sources/upload` 增加参数 `as_paper=true`，或者自动识别：PDF 首页有 Abstract 或 arXiv 标记时，提示「按论文导入？」。

**入库**（新文件 `services/notebook_paper.py`）
- 统一走 `materialize_paper`，复用全局缓存 `paper_index_dir/files`，同一篇论文只下载一次。
- 解析时**保留页码**：新增 `parse_pdf_pages()`，返回 `[(page_no, text)]`。旧的 `parse_pdf` 保留不动，给其他来源用。按页切块（每块不超过 `CHUNK_CHARS`），每块的 `meta = {"section": "paper_text", "page": 5, "heading": "4.2 Search", "paper_key": "arxiv:1603.09320"}`。
- 来源行：`kind="paper"`，`url` 填规范链接，`meta = {paper_key, title, authors, year, venue, role?, fulltext: "pdf|arxiv_html|abstract_only", task_ids: [...]}`。
- **只有摘要**的论文也可以添加。它只有一个摘要块，来源栏显示“仅摘要”。
- 再写两个导读块，会进入稳定部分：
  - 「摘要 + 贡献」：从摘要和引言中抽取。
  - 「方法章节标题列表」：页码大致对应的章节目录。

**去重**
- **笔记本内部**：按 `meta.paper_key` 唯一。重复添加时返回已有来源，并提示“已在来源中”。
- **和任务来源之间**：
  - 先添加任务、再添加同一篇论文时：任务来源里 `section="paper"` 的证据摘要块保留，因为它是任务视角的总结；论文来源在 `meta.overlaps_task` 里记下任务。
  - 检索时，如果同一个 `paper_key` 的论文全文块和任务证据块同时命中，优先保留全文块（带页码），任务证据块降权。
  - 在「从任务里选」的列表里，已添加过的论文显示 ✓。
- **和任务台账之间**：笔记本论文来源**不写入任务台账**，两者互不影响。用户要补证据时，仍然走 literature-scout，写进台账。这样不会和报告的证据门禁冲突。

**检索路由**（代码块和论文段落）
- `search_sources` 增加可选参数 `scope: "all" | "code" | "paper"`，默认 `all`。这个参数在 tool schema 里，部署后会让每个会话的第一次请求整次未命中，之后恢复。
- `build_context_parts` 的检索部分（top-14）加**配额**：笔记本里有论文来源时，至少给论文 3 块、给代码 3 块，剩下的按分数排。问题里出现“论文、原理、为什么、证明、实验、复杂度”等词时，论文配额提到 6。这个判断复用现有正则（`runtime.py:394` 的 literature 正则）。
- Studio 的 `KINDS` 原本就有 `paper` 这个 section 的优先级（core 打分里用到）。把 `paper_text` 映射成和 `paper` 相同的优先级即可：核心原理 5，术语 4，FAQ 3。

**引用格式**
- 引用标签仍然是 `[S3.12]`，模型的写法不变。
- 前端解析出引用后，如果那个分块的 `meta.page` 存在，引用 chip 显示 `3·p5`；悬停预览里显示论文标题、页码、章节和原文。前端复用 `PaperExcerpt` 的样式。
- 导出 Word 时，引用写成「（Malkov 2018, p.5）」。

**工具和技能**
- `notebook-qa.response_rules` 加一条：“论文类来源的内容要说明是‘论文报告’还是‘代码实现’，二者冲突时都写出来。”这和 PaperQA 现在对比表的「论文报告」标签保持一致。
- **v2（可选）**：新增工具 `source_read.ask_papers(question)`，对笔记本里有全文的论文来源调用 `PaperQAAdapter.query_papers`，索引目录用 `paper_index_dir/nb-<notebook_id>`。返回的每段证据映射回对应的 `S{n}.{k}`（按页码和原文匹配）。风险等级低，不需要审批，但慢（20–60 秒）而且要花钱，所以只在 notebook-qa 判断“检索片段不够”时才调用。

### 3.3 界面
- **来源栏**：论文行使用「论文」图标（`sourceIcons.tsx`），第二行是“作者 · 年份 · 全文 N 页 / 仅摘要”。展开后是章节列表，可以勾选，复用 `RepoTreeView` 的“节点开关”。
- **`SourceReader`**：论文按页显示，左侧是页码导航，点击引用会跳到对应页并高亮。
- **AddSourceDialog**：第一屏的类型菜单里加「论文」。点进去有三个分段：从任务中选 / 链接或 DOI / 上传 PDF。

### 3.4 改动清单
- **后端**：
  - `models/notebook.py`：`SourceKind += "paper"`；`NotebookSourceCreate.kind += "paper"`，并增加 `paper_key / doi` 字段
  - 新文件 `services/notebook_paper.py`
  - `notebook_ingest.parse_pdf_pages`
  - `notebook_service.py`：`add_source` 分支、`build_context_parts` 配额、`search(scope=)`
  - `routers/notebooks.py`：`paper-options` 接口，上传接口的 `as_paper`
  - `agents/tools/domain_tools.py`：`SearchSourcesArgs.scope`
  - `agents/skills/catalog.py`：notebook-qa 规则
  - `notebook_studio.py`：section 映射
- **前端**：
  - `types/notebook.ts`
  - `api/notebooks.ts`：`usePaperOptions`
  - `AddSourceDialog.tsx`：PaperForm
  - `SourcesPanel.tsx`、`SourceReader.tsx`、`sourceIcons.tsx`
  - `agentCitations.ts`：页码 chip
- **迁移**：不需要。

### 3.5 缓存影响
- 添加论文会改变稳定头部（来源列表 + 导读块），下一轮对话整次未命中，这一点和添加其他来源一样（REPORT §8）。每次大约 15–25k token，约 $0.003（闲时）。建议**多选后一次性导入**，只失效一次，这也是第 4 项弹窗的默认做法。
- 论文的导读块要控制在 1.5k 字符以内，避免稳定部分超过 14k 字符后被迫换成“导读摘录”模式。
- Studio：共享核心按 section 打分，论文进来以后共享核心会变，这是新内容必然带来的；不同 Studio 产物之间的共享不受影响。

### 3.6 风险
- PDF 版式解析质量参差（双栏、公式），pypdf 抽出的文字可能乱序。缓解：arXiv 优先用 `arxiv_html`（fulltext_chain 已经支持），PDF 只做兜底。
- 2/4 的 scout 源会失败（已知问题），这会影响 DOI 元数据。缓解：元数据失败时用 PDF 首页标题。
- 论文很长（50 页以上）会撑大来源。限制每篇最多 60 页或 200k 字符，超出部分不入库并提示。
- SSRF：下载必须走 `fetch_bytes`，它带 SSRF 防护、大小上限和超时。不新开下载通道。

### 3.7 测试
- 单测：`parse_pdf_pages` 的页码；`paper_key` 去重；检索配额；引用到页码的映射。
- 在真实前端上：
  1. hnswlib 笔记本添加 HNSW 论文（arXiv 1603.09320），问“论文里 M 的推荐值和代码默认值一致吗”，截图要看到代码引用和论文 p.x 引用同时出现。
  2. 从任务里选 YOLO 两篇论文，确认和任务来源不重复。
  3. 上传一份本地 PDF。
  4. 生成「核心原理」，要看到“论文依据”一节带页码。

### 3.8 工作量
4–5 天。v1 约 3.5 天；v2 的 PaperQA 工具再加 1–1.5 天。

### 3.9 待决定
- **Q9 论文的检索方式？**
  - A：v1 按页切块，和代码共用词法检索，再加配额
  - B：直接用 PaperQA 做论文检索
  - C：A，之后再加 B 作为深读工具
  - **推荐 C**。A 便宜、可以缓存、Studio 也能直接用；PaperQA 每次都要花钱，而且慢。
- **Q10 仅摘要的论文允许添加吗？**
  - A：允许，并标注“仅摘要”
  - B：不允许
  - **推荐 A**
- **Q11 笔记本论文要不要同步进任务台账？**
  - A：不同步
  - B：用户手动点「加入任务证据」时才同步
  - **推荐 A**，B 可以以后再加。

---

## 4. Agent 模式的来源自动发现

### 4.1 现状
- **Agent 模式里没有面向目标的来源发现。**
  - `literature-scout` 技能（`agents/skills/catalog.py:129`）**必须绑定一个任务**：它的规则写着“scout_papers only for the bound task”。它的风险等级是 high，需要审批（`domain_tools.py:250`），结果写进任务台账，用途是补报告证据，不是给笔记本加来源。
  - `research_read.search_repositories` 只是一次 GitHub 搜索，返回的 URL 用来创建任务，没有“添加为来源”的入口。
  - 来源栏的 `AddSourceDialog` 只能输入 GitHub 链接，或者从“MO 已分析的仓库”里选，**没有搜索和推荐**。
- **可以复用的能力**：
  - **仓库**：`workflows/nodes/repo_discovery.py:426 discover_candidates(goal, repo_urls, adapter, gateway)`。它包括 GitHub 搜索（`adapters/repo_discovery/github_search_adapter.py`，最低 star 数 `repo_discovery_min_stars=200`）、`discovery.brief` 和 `discovery.rerank` 两个模型配方、按名称去重，以及 DemoMode 的离线候选。任务计划页已经通过 `GET /plans/{task_id}/repo-candidates` 在用。
  - **论文**：`run_paper_scout` 以仓库为中心（从 README 构造 `QueryContext`），需要 task_id，还会写台账，**不适合直接用**。但它下面的零件可以复用：
    - `papers/queries.py` 的 `fill_queries`：用模型生成检索词
    - `adapters/paper_sources/registry.py` 的 arXiv、OpenAlex、Semantic Scholar、Crossref 搜索，以及 `merge.py` 的合并
    - `papers/select.py` 的 `select_papers` 和 `build_reason`：一句话说明为什么选这篇
    - `PaperRecordTable` 缓存
- **NotebookLM 参考**：Discover sources 弹窗（`notebooklm-ref/REFERENCE.md` L22、L80-82）。每条结果显示标题、一句关联说明和外链，可以多选，底部有「Load more」和「N sources selected · Import」。

### 4.2 方案
**主对话只用已有来源回答，发现在弹窗里做。**

**后端**
- 新文件 `services/notebook_discover.py`。新接口 `POST /notebooks/{id}/discover`，请求体 `{goal, kinds:["repo","paper"], limit:8}`，返回 202 和 `run_id`。查询接口 `GET /notebooks/{id}/discover/{run_id}`，返回状态和分阶段结果，前端轮询；也可以复用现有的事件流。
  - **仓库**：`discover_candidates(goal, repo_urls=[已有仓库来源])`，返回 `RepoCandidate`（名称、star、简介、推荐理由），标出“已在来源中”和“MO 已分析过（离线可用）”。后者通过 `repo-options` 判断。
  - **论文**：新写一个薄封装 `discover_papers(goal, context_terms)`：
    1. `fill_queries` 生成 3–4 个检索词，种子是笔记本里的仓库名和已有论文标题。
    2. 用 registry 并发搜索。
    3. `merge`。
    4. 用 `select_papers` 的打分排序，因为没有仓库，只用相关度、引用数和年份三项。
    5. `build_reason` 写一句话理由。
    6. 返回标题、作者、年份、出处、是否有全文、`paper_key`、理由和链接。
    7. 已在来源中的标 ✓。
  - **不写台账，不 materialize**，只读元数据。结果存在新表 `notebook_discovery_runs`（`id, conversation_id, goal, status, result JSON, created_at`）里，刷新页面后还能看到上次的结果。
- 新接口 `POST /notebooks/{id}/sources/batch`，请求体 `[{kind:"repo", url}, {kind:"paper", paper_key|url}]`。它一次性添加多个来源，逐个异步入库，复用第 3 项的论文入库和现有的仓库入库，每条单独返回成功或失败。
- **对话里的入口**（可选，第二阶段）：notebook-qa 发现来源不够、或者用户说“帮我找些相关论文/仓库”而笔记本没有绑定任务时，回答末尾带一个动作「打开发现来源 · 预填目标」。这个动作由前端解析成按钮，不增加工具，所以 tools 列表不变、缓存不受影响。也可以把它做成工具 `source_discover.suggest(goal)`，在对话里返回候选卡片，但要多一个工具，并且要调整技能路由。

**前端**：新文件 `features/notebook/DiscoverSourcesDialog.tsx`。
```
┌ 发现来源 ───────────────────────────────── ✕ ┐
│ 你想学什么？                                    │
│ [ 例如：HNSW 的分层图为什么能加速近邻搜索      ] [发现] │
│ 范围： (●仓库) (●论文)    已基于：hnswlib, 1 篇论文 │
│ ───────────────────────────────────────────── │
│ 仓库 · 4                                        │
│ ☐ nmslib/hnswlib   ★4.3k   已在来源中 ✓         │
│ ☑ facebookresearch/faiss ★31k  离线可用           │
│    多种 ANN 索引的工业实现，可对比 IVF 与 HNSW ↗   │
│ 论文 · 6                                        │
│ ☑ Efficient and robust ANN search using HNSW (2018)│
│    原始论文 · 有全文 · 提出本仓库实现的算法 ↗      │
│ ☐ ANN-Benchmarks (2018) · 基准 · 有全文 ↗         │
│ [加载更多]                                       │
│ ───────────────────────────────────────────── │
│ 已选 3 个来源                     [取消] [导入 3 个] │
└───────────────────────────────────────────────┘
```
- **入口**：
  - 来源栏顶部「＋ 添加来源」旁边加一个「✦ 发现」胶囊。
  - 空笔记本的引导页里，「发现来源」是主入口。
  - `AgentNewView` 新建笔记本时，填完目标可以直接选「帮我找来源」。
- **加载状态**用分阶段提示，复用 `ui-phase`：“生成检索词 → 搜索 GitHub → 搜索论文库 → 排序”。结果出来一批就显示一批，仓库通常比论文快。
- 导入后，来源栏逐条出现，每条带一个入库进度；同时在对话里插入一条前端提示“已添加 3 个来源”，这条提示不进模型上下文。

### 4.3 改动清单
- **后端**：
  - 新文件 `services/notebook_discover.py`
  - `routers/notebooks.py`：discover 两个接口 + `sources/batch`
  - `storage/agent_tables.py`：`NotebookDiscoveryRunTable`
  - alembic `0010_notebook_discovery.py`（如果第 2 项的偏好表一起做，就是 0009 和 0010）
  - `services/papers/` 新增 `discover_papers`，只组合现有函数
  - recipes 新增 `discovery.paper_queries`，复用 `fill_queries` 的提示
- **前端**：
  - 新文件 `DiscoverSourcesDialog.tsx`
  - `api/notebooks.ts`：`useDiscover`、`useBatchAddSources`
  - `SourcesPanel.tsx`：入口
  - `AgentNewView.tsx`：「帮我找来源」
  - 可选：在 `MessageTimeline` 里把“打开发现来源”的动作渲染成按钮

### 4.4 缓存影响
- 发现过程用的是独立的调用点（`discovery.*`），**不进入对话请求**，对对话缓存没有任何影响。
- 批量导入只让稳定头部失效一次（见 3.5）。如果一条一条导入，每条都会失效一次，这是批量接口的主要价值。
- 发现本身每次约 2–4 次模型调用（生成检索词、仓库 brief 和 rerank），闲时约 $0.002。

### 4.5 风险
- **GitHub 搜索限速**：未认证时每分钟 10 次。应该使用已有配置；如果没有 token，就降级为“只返回 MO 已分析过的仓库 + 论文”，并提示。**不要在代码里读或打印 token**。
- **论文源失败**：Semantic Scholar 常被限速。只要任一来源成功就返回结果，并显示“部分来源暂时不可用”。
- **同名误判**：比如 YOLO 有很多同名项目。复用 scout 的同名过滤和 `discovery.rerank`。
- 用户可能以为发现完就自动加进来了：在界面上写清楚“选中后才会加入”。

### 4.6 测试
- 单测：`discover_papers` 的合并、打分和去重（mock registry）；批量导入时部分失败；“已在来源中”的标注。
- 在真实前端上：
  1. 空笔记本，目标“HNSW 的分层图为什么快”，截图候选；导入 1 个仓库和 2 篇论文，然后在对话里问问题，确认引用来自新来源。
  2. 已有 hnswlib 的笔记本再做一次发现，确认 hnswlib 标 ✓，并且出现 faiss 这类对比仓库。
  3. YOLO 目标，检查同名过滤。
  4. 断网或限速时的降级提示。
  5. 用 `MO_CACHE_LOG` 确认批量导入后只出现一次整次未命中。

### 4.7 工作量
3–4 天：后端 1.5 天，前端 1–1.5 天，实测 0.5–1 天。

### 4.8 待决定
- **Q12 发现论文时要不要审批卡？**
  - A：不要
  - B：要
  - **推荐 A**。它只读元数据，花费很小，导入也是用户自己点的。现在的 scout 要审批，是因为它会写台账、成本更高，用途不同。
- **Q13 对话里的入口？**
  - A：只在弹窗里发现
  - B：回答末尾带「打开发现来源」按钮，不加工具
  - C：新增工具，在对话里返回候选卡
  - **推荐 B**。它对缓存和路由都没有影响。
- **Q14 添加尚未分析过的 GitHub 仓库时怎么处理？**
  - A：直接在线读取（现在 repo 来源就有 `origin="github"` 的在线读取）
  - B：提示“建议先建研究任务做完整分析”
  - **推荐 A**，并在来源上标注“在线读取，未做调用路径分析”。

---

## 5. 依赖和排期（单线程估算，可以把第 2 项交给第二个执行者并行）
```
第 1 项 视角 ─┬─> 第 3 项 论文来源 ──> 第 4 项 发现来源
              │
第 2 项 P0–P3 ─┴─(并行)───────────────────> P4 设置页（需要 1 的 lens 和 3 的论文偏好）──> P5
```
- 关键路径：1（约 3.5 天）→ 3（约 4.5 天）→ 4（约 3.5 天）≈ 11–12 天。第 2 项并行做 7–9 天，最后 1.5 天和关键路径合流。
- 合并策略：每一项都在 `feature/agent-nearterm` 上分成小提交推送。每项完成后发截图和缓存数据，等你确认后再进行下一项。合并到 master 要你批准。
- 并行时的文件边界：第 2 项不改 `features/notebook/*`、`features/agent/*` 和 `services/notebook_*`。第 1、3、4 项不改 `features/{tasks,plan,workflow,evidence,comparison,report,research-artifacts,settings}`。两边共享的只有 `styles/ds.css`、`components/ds/` 和 `types/notebook.ts`，由第 2 项的 P0 先合入。

---

## 决定记录（2026-10-23）

- Q9 → **C**：v1 用按页切块 + 词法/向量混合召回；PaperQA 以后作为深读工具。另加可选章节树检索 `MO_PAPER_TREE`（实测命中 12/16 → 16/16，每问 +~1 s、+~2k token，默认关）。
- Q10 → **A**：仅摘要的论文允许添加，标「仅摘要」。
- Q11 → **A**：笔记本论文不同步任务台账。
- Q12 → **A**：发现来源不出审批卡。
- Q13 → **B**：最新回答下的「打开发现来源」按钮，不新增工具。
- Q14 → **A**：未分析的 GitHub 仓库直接在线读取。
