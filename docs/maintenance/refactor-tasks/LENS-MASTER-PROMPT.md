# Grok Build 关注视角 Goal 总提示词

> 日期：2026-10-22。这是本次授权功能的执行输入，**不是已完成记录**。[设计](../2026-10-21-notebook-lens-design.md)、[任务索引](LENS-INDEX.md)。必须从 `D:\MyProject\MO` 的新对话执行。

## 1. 直接发送的新对话 Goal 指令

先执行 `/model grok-4.7-build-fast 500k xhigh` 并核对界面，再完整发送以下指令。不要把普通 prompt 中一句“使用 Goal”当成模式已启用的证据。

```text
/goal 在 D:\MyProject\MO 完成关注视角功能：严格遵守 docs/maintenance/2026-10-21-notebook-lens-design.md，按 docs/maintenance/refactor-tasks/LENS-INDEX.md 的 LENS-01～09 逐任务实施、审阅与本地验收，达到该索引 §5 的全部完成条件。先读 docs/maintenance/refactor-tasks/LENS-MASTER-PROMPT.md 全文、AGENTS.md 及其规定的六份当前 context/待办文档。采用 Grok 4.7 Fast、500k、xhigh，在本次新对话持续执行；不设额外 token/计费上限。用户已批准共享规则、本计划实施及本功能必要本地真实模型测试与反复调优。按本文件 §2～5 的范围、技能、测试、权限和完成标准执行；核心验收或真实效果未通过不得标记完成。开始先核对 cwd、工作树、模型/上下文/effort、Goal 状态，然后执行 LENS-01。
```

## 2. 授权与范围

- 用户要求由上层设计者安排计划，Grok Build 实现前后端；本文件是具体执行授权，无需再询问“是否开始实现”。使用独立 `codex/notebook-focus-lens` 分支；保护已有未跟踪的 `docs/prompt/素材/`，不清理/回滚用户工作。
- 只做 engineering/balanced/implementation。新本工程、旧本均衡、全局仅创建时复制。修改解释重点与展开，保持检索材料；本轮明确要求与证据/审批优先；三类运行持久冻结；变量仅当前尾部，历史/共享前缀不改。
- 同时完成商业产品所需的字段 PATCH/CAS、草稿/冲突/晚提交对账、保存门控、运行快照展示、三端 M3 与无障碍。不要只做一个按钮或 prompt 字符串。
- 本功能必要本地测试与隔离真实模型对比已获授权，费用不作为停止理由。使用既有 recipe 与配置，固定 fixture、临时数据库；不把这扩成任意研究/下载/私有访问/新依赖/新服务的授权。MO 原有审批、模型角色、调用预算、防重复机制保持。
- 不 push、不合并 master、不 force push、不向上游提 PR；不读取/打印 .env/key/token，不把 DB/runtime/log 入库。程序按已有安全配置读取 key 可以，不能展示或复制。

## 3. 技能使用

先确认技能实际存在并读取其 SKILL.md，不仅在报告列名字。用户与最新 AGENTS 约束优先；不存在某技能就选择已安装的同用途技能，不能为了技能安装依赖。

| 工作 | 技能与路径/用法 |
|---|---|
| 任务执行 | `C:/Users/Admin/.codex/skills/subagent-driven-development/SKILL.md` 或 `executing-plans/SKILL.md`；契约先行，每片独立审阅 |
| 模块接口 | `C:/Users/Admin/.grok/skills/codebase-design/SKILL.md`；复用服务/仓储边界，小接口，避免泛化偏好框架 |
| 功能实现 | `C:/Users/Admin/.codex/skills/test-driven-development/SKILL.md`；写行为失败测试再实现 |
| 前端 | `C:/Users/Admin/.grok/skills/frontend-design/SKILL.md`、`vercel-react-best-practices/SKILL.md`；既有 M3/NotebookLM 约束优先，不重建颜色/字体/设计系统 |
| UI 审查 | `C:/Users/Admin/.grok/skills/web-design-guidelines/SKILL.md`；按其方式读最新指导，结合本地浏览器实际检查 |
| 质量评估 | `C:/Users/Admin/.codex/skills/evaluation/SKILL.md`；需要 judge 时再读 `advanced-evaluation/SKILL.md`，保留确定性门禁和盲序理由 |
| 缓存 | `C:/Users/Admin/.codex/skills/context-optimization/SKILL.md`；以最终序列化字节和检索不变量为准，不顺带迁移其他偏好 |
| 故障/完成 | `systematic-debugging/SKILL.md`、`verification-before-completion/SKILL.md`，均位于同一 Codex skills 根目录 |

可并行委派 Studio/Guided/UI，但先冻结 01/02 契约，禁止共享文件并发写。实现者和审阅者分离；审阅者要看实际 diff/测试证据。每项进展在 Grok 对话中简短报告，不把中间失败藏起来。

## 4. 本地验证与调优循环

1. 每项读任务全文→核对调用链→写有价值的失败行为测试→最小实现→点名本地测试→独立审阅→修正→提交。不要绕过 facade、recipe、SSRF、SafeMarkdown、DB 短事务或状态机。
2. 每步只跑任务 §6；每次提交前根目录 testmon。01 迁移后与最终版各按触发条件跑快速层；09 执行本计划要求的一次完整离线回归。前端全套放最终门禁；受影响行为每片测。全部使用已有依赖，不依赖 CI。
3. 存量失败精确单列：research_worker 指定用例；缺 langchain_classic 的 gpt_researcher_adapter 收集；Composer effect lint 与 TaskListView warnings。不要删断言/全局 skip/禁用 lint 制造通过。本次触及处仍需排除新增回归。
4. 07 必须捕获最终 gateway/vendor 请求，证明共享 system/tools/来源头部/历史字节不变、三档 query/chunk IDs/正文哈希相同。不要只测 helper 或 contains。
5. 08 用隔离资料/数据库完成三端浏览器矩阵和必要真实三档效果；当前请求明确覆盖问题、证据缺口和 Guided 依赖要验证。按 0/1/2 四维评估，每项≥1且总分≥7/8；硬失败不可抵消。
6. 具体缺陷驱动持续调优，不考虑费用；每轮记问题/原因/修正/复验。满足标准后停止，不为审美无限改；未通过则继续定位，不能降低标准。未知请求先对账，不盲目付费重发。
7. 权限/环境阻断必须报告准确动作、原因和剩余工作；不能绕过拒绝、擅自安装或伪报 Goal 完成。按用户最新指示，若启动/授权调用被拒绝，保留完整计划交给用户手动处理。

## 5. 完成与交接

最终交付：已接通的生产功能、完整本地证据、三端截图说明、真实样例评分/调优记录、迁移副本记录、最新 context/待办/API/types 与独立审查结论。acceptance 文件只写脱敏摘要，原始本地证据留在忽略目录。

交接列出实际分支/提交、改动与 PRD 映射、实际命令/通过失败跳过范围、存量问题、真实验收范围、限制及回滚步骤。没有 run log 不声称真实成功；没有实测不声称缓存命中率提升。Goal 的独立证据复核确认 INDEX 全部完成条件后才标 complete。

## 6. 启动失败时的手动操作

```powershell
Set-Location -LiteralPath 'D:\MyProject\MO'
grok --cwd 'D:\MyProject\MO' --model grok-4.7-build-fast --reasoning-effort xhigh --permission-mode default
```

然后输入 `/model grok-4.7-build-fast 500k xhigh`，再复制 §1 的 `/goal ...`。本机实际 ID 与用户的 Fast 名称对应关系见 INDEX；若模型目录变化，核实显示名/能力，不能静默换普通模型。

本机启动/Goal 状态由调度者在实际操作后填写独立记录，本文不预先声称已启动。
