# 2026-10-22 关注视角整改验收

记录时间：2026-10-22。分支 `codex/notebook-focus-lens`。本说明不覆盖 `docs/maintenance/2026-10-22-notebook-lens-acceptance.md`，也不覆盖 2026-10-21 的设计说明。

离线通过，真实效果待验收。

没有独立审阅者。下面是实施者对照本次命令输出做的自审，不能当成第二人签字。没有推送，没有合并 master。

## 代码

整改提交在 `41ac6f2` 之后：

| 提交 | 内容 |
|---|---|
| `14eac84` | R01：非法快照在领取已批准工具前阻断 |
| `b9b4b0a` | R02a：唯一信封保留正文和 claims |
| `53dafba` | R02b：无 run log 的复现成功在改 pending 前失败 |
| `d6603ce` | R03：保存 Guided 公开字段，追加每次尝试 |
| `09deb15` | R04：事实门禁和 58/116 矩阵 |
| `8f45ef5` | R05：尾句按证据范围表述保证 |

对应产品约束是 R-003（无证据不下结论）和 R-004（高风险动作先审批）。工作区里原有的前端布局修改、`docs/prompt/素材/`、复核和计划文档都还在，没有 reset 或 clean。

## 离线命令

这些数字来自本次运行，不沿用以前的测试数。重叠的套件没有加总。

| 命令 | 退出码 | 计数 |
|---|---:|---|
| R01 审批恢复相关五组用例 | 0 | 证据在 `r01-resume.txt` |
| R02 协议 + runtime/policy | 0 | 协议 23；notebook runtime 18 + agent runtime 19 + policy 7 = 44 |
| R03 采集与账本，连跑两次 | 0 / 0 | 两次输出一致；dry-run 退出码 0，`model_calls=0` |
| R04 质量测试 + dry-run 两次 | 0 | 两次 dry-run 一致；每轮 58，两轮 116 |
| R05 偏好、请求不变量、笔记本、引导、Studio、两套缓存布局 | 0 | 三档前缀 SHA256 `284476f287361aa79270079706c31479319055a5fe01443c3367b56e56121e08`，第一次差异在第 37106 字节 |
| testmon `-n 2`，排除 live_model 和 gpt-researcher | 1 | gw0/gw1 收集到的用例不一致，没有形成通过数。这是已知的 xdist 收集差异，不是新的产品失败 |
| 快速层 `-n 4`，`not slow and not live_model`，忽略 gpt-researcher | 1 | 2 failed，3127 passed，1 warning，1268.71s |
| `npm run test:contracts` | 0 | 54 pass，0 fail |
| `npm run test:unit` | 0 | 135 files，818 tests |
| `npm run lint` | 1 | 5 errors，2 warnings |
| `npm run build` | 0 | 仅有 chunk 体积警告 |

快速层的 2 个失败是存量：Windows 文件模式 438 对 `0o600`（`test_persisted_encrypted_with_private_permissions`），以及没有 `os.setpriority`（`test_nice_applies_to_calling_thread_only`）。那条 warning 是 `test_research_worker.py` 里 langchain-community 的弃用提示，用例本身通过。gpt-researcher 适配器按约定忽略，没有当成失败。lint 的 5 个 error 和 2 个 warning 与 `AGENTS.md` 列出的存量位置一致，包括 `AgentComposer.tsx` 第 294 行。没有新增失败。

## 浏览器

已安装的 Chromium 没有新装。临时 Vite 在 `127.0.0.1:5182`。既有 `output/playwright/lens-review.cjs` 等不到关注按钮，接口出现 `ERR_CONNECTION_REFUSED`。没有得到视口几何和 pageerror 通过记录。组件单测在 `npm run test:unit` 里通过。这不证明页面几何，也不证明模型效果。

## 模型

本会话没有授权这次整改的真实模型调用。历史文档里的「不限费用」和上一轮功能开发的授权都不算。本次真实调用数是 0。没有逐样例的模型硬门禁或四维分。116 个旅程都未运行，因此都不可评分。

冻结矩阵：每轮 58 个唯一旅程，两轮 116 个。开发集是另计的 15 个，不包含在这 116 个的费用里。Studio 质量矩阵只覆盖 study_guide 和 principles，不是六种都做了真实验收。

尾句 SHA256：

| 视角 | SHA256 |
|---|---|
| engineering | `09f6cc2ea59c23c3da3da9dd819d35066dc6cf28d8a4adb59de0bd243d0e6975` |
| balanced | `b30a389dcb239017c66f9063d68edda6453088721da02b8cb1d3b444f267f986` |
| implementation | `fc0e8693a8aafaf2716b3dee8e39c9500e2b46266d260b189a6f439afcc95723` |

资料身份：queue `a4a22d8dd177689c0eabacfedb77be82a6e3008869bef9722a06bac0f4063401`，counter `aff10772cd7016431fb671d0ddb88b80806b4b91602f813faa5d547d7bc91640`，retry `fc01d672e9f9a2bbf12b02a63f9332ab47e9974ab1737d6d8878fe664c52c557`。答案卡在 `fixtures/lens/lens-quality-v2.json`。

## 真实运行前的预算申请

还不能启动。下面是申请，不是授权。

拟用 `.env.example` 里的角色槽：THINKING 和 FAST 都是 `deepseek-flash`，EMBEDDING 是 `qwen-embedding-vision-flash`。正式运行前要核对当时的环境，不能把示例名当成已经选中的账单对象，也不能打印密钥。来源入库如果触发 embedding，费用另计，当前价格未知。

并发为 1。每个旅程第一次尝试 1 次。基础设施失败在核实后最多显式重试 1 次，并且保留失败记录。质量失败不自动重试。默认超时 30 秒；Studio 240 秒，tutor_plan 180 秒，tutor 120 秒。单次输出上限：select_skill 512，turn_fast 6144，turn_thinking 65536，studio 16384，tutor_plan 8192，tutor 4096。这些是上限，不是实际用量。

116 是旅程数，不是请求数，也不是费用。一轮 58 个旅程的模型请求大约是：Chat 28 个至少各 2 次（选技能加回答），工具往返时按最多约 8 次估；Studio 12 个至少各 1 次，连引用核对按最多约 3 次估；Guided 18 个在提交答案时约 4 次，只采集检查题约 3 次。一轮大约 140 到 332 次请求。两轮大约 280 到 664 次。这还不包含 embedding、开发集 15 项，以及失败后的那一次显式重试。没有单价，所以费用未知。建议先只授权第一轮 58 个旅程，并另设一个金额上限；审完采集完整性再决定第二轮。未批准前不发请求。

## 还未满足

- 116 个旅程没有真实回答，没有逐样例硬门禁，没有四维分，没有盲辨。
- 浏览器几何检查没有在假接口上跑通。
- 费用上限还没有人批准。
- 隔离数据库和 trace 目录还没有为真实运行建好。业务库不能用。
