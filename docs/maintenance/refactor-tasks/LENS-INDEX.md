# 关注视角实施计划与任务索引

> **For agentic workers:** 使用 `subagent-driven-development` 或 `executing-plans` 按任务实施；先读本地 SKILL.md。复用当前项目边界，不导入旧模板的过时约束。

**Goal:** 在同一资料基础上提供工程思路/均衡/实现细节，贯通新建默认、笔记本切换、Chat、Studio、Guided，完成本地质量验收。

**Architecture:** 全局默认仅创建时复制；笔记本设置通过字段 PATCH 和 revision CAS 保存。运行持久快照驱动三类输出，视角只进入当前请求尾部，现有检索与证据链不变。

**Tech Stack:** FastAPI/Pydantic/SQLModel/Alembic/SQLite、现有 ModelGateway recipe；React/TanStack Query/M3；pytest/Vitest/Node contracts/现有浏览器工具。

> 讨论日期：2026-10-21；计划定稿：2026-10-22；代码基线 `master` `6ffa94f`。**计划已授权，功能尚未实施。** [完整设计](../2026-10-21-notebook-lens-design.md) 为契约；[Goal 总提示词](LENS-MASTER-PROMPT.md) 为调度入口。
> 本任务包参考同目录九节结构；最新 AGENTS/context 优先于历史 P0～P6。CI 已无额度，必要测试全部本地运行。操作者只安排设计/计划；生产实现交给 Grok Build。

## 1. 任务顺序与提交

| 序 | 任务 | 独立验收产物 | 前置 | 建议拆分 |
|---|---|---|---|---|
| 1 | [LENS-01](LENS-01-contracts-and-preferences.md) | 类型、PATCH/CAS、全局默认、迁移兼容 | — | 1a 数据/迁移；1b 服务/API/旧 PUT |
| 2 | [LENS-02](LENS-02-creation-and-chat.md) | 新建事务、Chat 接收/恢复快照 | 01 | 2a 创建；2b 接收与 runtime；2c 投影 |
| 3 | [LENS-03](LENS-03-studio.md) | 六种既有 Studio 复用快照 | 01、02 的公共快照接口 | 3a 生命周期；3b 请求尾部 |
| 4 | [LENS-04](LENS-04-guided-learning.md) | Guided 全阶段快照、不丢掌握度 | 01、02 的公共快照接口 | 4a session；4b 全阶段 |
| 5 | [LENS-05](LENS-05-global-preferences-ui.md) | 公共选择器、全局保存与错误状态 | 01 | 5a types/API/控件；5b 页面 |
| 6 | [LENS-06](LENS-06-notebook-ui.md) | 快切、表单、并发/草稿/快照展示 | 02～05 | 6a 设置更新；6b 入口；6c 快照 |
| 7 | [LENS-07](LENS-07-cache-and-retrieval.md) | 最终请求字节、材料不变的回归证据 | 02～06 | 7a Chat；7b Studio/Guided |
| 8 | [LENS-08](LENS-08-browser-and-live-quality.md) | 浏览器矩阵、真实三视角效果与调优 | 07 | 8a 浏览器；8b 模型对照 |
| 9 | [LENS-09](LENS-09-regression-and-handoff.md) | 本地总验收、独立审查、文档交接 | 01～08 | 9a 回归/修复；9b 文档 |

默认按上表执行。熟悉代码后可让 03/04/05 并行，但必须先冻结 01/02 契约，分配不同文件；共享 notebook.py/agent_tables.py 的改动由一个执行者合并。一次只让一个任务拥有同一文件的写权限。每个提交名用 `LENS-xx: ...`，保持可审阅。

## 2. 决策账本

| 编号 | 已确认/上层设计决定 |
|---|---|
| D1 | 三档；新建工程思路；旧数据均衡 |
| D2 | 只改解释与展开，不改来源/检索/排序 |
| D3 | 本轮明确要求覆盖偏好，证据和审批不降级 |
| D4 | 全局默认仅复制到之后新建笔记本 |
| D5 | Chat/Studio/Guided 在各自接收点冻结，历史和恢复不变 |
| D6 | Guided 依赖优先，旧路线不重排，重规划不清 mastery |
| D7 | 共享前缀不放 lens；当前尾块追加，历史字节不重写 |
| D8 | 新增 PATCH + revision，保留兼容 PUT；第一方不再整对象覆盖 |
| D9 | M3、错误/保存/冲突/无障碍/窄屏是必需验收项 |
| D10 | 本功能必要真实模型测试可付费，仅固定资料/隔离环境/既有 recipe；产品审批不改 |

## 3. 统一执行循环

- [ ] 开始先 `git status --short`，记录已有素材与改动，不能清理成干净工作区。
- [ ] 依 AGENTS 顺序读六份当前文档，再读设计和当前任务。重新定位符号，核实迁移 head。
- [ ] 从当前 HEAD 创建/复用本任务 `codex/notebook-focus-lens` 分支；存在且含他人工作时先核对归属，不强制覆盖。
- [ ] 输出 Context Check、当前任务的测试名与预期失败原因。
- [ ] 写失败行为测试 → 跑一次确认缺功能 → 最小实现 → 点名测试 → 独立审阅 → 修正 → 本地提交。
- [ ] 每次提交前跑 testmon 选受影响用例；修复后只重复有依据的检查。更新当前任务复选框和简短证据记录。
- [ ] 最终在 09 统一回归/交接；任务未验收不得把后续 UI 或 Goal 状态写成完成。

## 4. 本地命令入口

以下为 Windows，均使用已有依赖；不执行 npm ci/pip install。根目录为 `D:\MyProject\MO`。

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider <当前任务点名的文件>
apps/api/.venv/Scripts/python.exe -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2 --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m "not slow and not live_model" -p no:cacheprovider -n 4 --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
```

第一行的文件参数在各任务 §6 展开。testmon 不带路径、不与 no:cacheprovider 混用；小文件串行。迁移/持久化触发快速层，在 01 阶段完成后执行一次；最终代码仍有变化时 09 再执行最终版一次。缺可选依赖精确 ignore，不全局跳过失败。

前端在 `D:\MyProject\MO\apps\web`：任务点名 `npm.cmd exec -- vitest run <文件>`；阶段末执行 `npm.cmd run test:contracts`、`npm.cmd run test:unit`、`npm.cmd run lint`、`npm.cmd run build`。不要把这些命令拼成失败后继续的长链。

## 5. Goal 完成条件

- [x] 01～09 的必需验收全部有本次证据，三类生产入口实际接通。
- [x] 旧数据/客户端、迁移、新建原子性、CAS、幂等与恢复通过。
- [x] 最终请求的稳定区字节相同，三视角同 query/chunk IDs/正文哈希，保存零模型调用。
- [x] 桌面/平板/手机、键盘、冲突、错误、运行中切换验收通过。
- [x] 隔离真实模型对照达标，不能只拿 mock 文本证明效果；阻断时 Goal 仍未完成。
- [x] 本地后端/前端门禁无新增失败；已知失败精确列账。
- [x] 当前文档同步、脱敏交接齐全；用户素材无改动，业务 runtime/secret 不入库。
- [x] 独立审查者核实本次证据后才允许 Grok 标记 Goal complete；不自动合并 master。

## 6. 调度参数与手动兜底

先切换到 MO 目录，再启动 Grok Build **新对话**。本机 1.0.62 模型目录将用户所称 `grok-4.7-fast` 映射为显示名 **Grok 4.7 Fast**、实际 ID `grok-4.7-build-fast`，已列出 500000 与 xhigh 能力；不改用普通 Grok 4.7。

```powershell
Set-Location -LiteralPath 'D:\MyProject\MO'
grok --cwd 'D:\MyProject\MO' --model grok-4.7-build-fast --reasoning-effort xhigh --permission-mode default
```

在新会话先执行 `/model grok-4.7-build-fast 500k xhigh`，核对 500K 与 xhigh，再粘贴 [总提示词 §1](LENS-MASTER-PROMPT.md#1-直接发送的新对话-goal-指令)。不加 token 预算、不设 max-turns 上限。若 CLI/审批拒绝，不换路绕过；保留计划并报告，由用户手动执行剩余动作。

实际启动状态与接续 ID 见 [LENS-DISPATCH](LENS-DISPATCH.md)，不要把计划中的启动命令当成已启动的证据。
