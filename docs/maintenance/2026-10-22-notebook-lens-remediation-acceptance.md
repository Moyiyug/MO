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
| `70be6a4` `8475c84` `851a2e7` | Guided 公开视图：`busy` 为任务名时继续等，课文用 conclusion/points/details |
| `138908b` `33d3e59` | 正文与末尾同一份信封保留 claims，不同答案仍拒绝 |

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

已安装的 Chromium 没有新装。这次把页面的接口指到 `http://127.0.0.1:5182`，让既有 `output/playwright/lens-review.cjs` 接到假 `/api`。结果 `passed=true`，`pageErrors=0`。视口 1440×900、768×1024、390×844。1440 弹层左边 432、右边 852、宽 420。几何写在 `output/lens-remediation/ui/metrics.json`。这只证明布局，不证明模型效果。

## 模型

本会话后来明确允许实际测试，并且不按金额停跑。隔离 API 在 `http://127.0.0.1:8765`，数据库是 `output/lens-remediation/live/mo.db`。业务库 `runtime/mo.db` 的修改时间仍是 2026-10-22 16:39:32。

先导样本：Studio study_guide 工程档写出 2419 字并带引用。Guided 工程档保存了 plan/teach/hint，实际检查题和预核准答案卡的哈希不一致，状态是 `awaiting_oracle`，没有用固定句子硬答。第一轮早先的 Chat 回答曾被收成“无法安全归类”，原因是正文后面又附了同一份信封；`33d3e59` 之后的 `round1c` 里，均衡档和实现细节档的容量题已经是 881 字和 735 字的正文。工程档那一条在 240 秒内没有等到终态，记为 `TimeoutError`。`round1c` 仍在跑，逐样例硬门禁和四维分还没有。

冻结矩阵：每轮 58 个唯一旅程，两轮 116 个。开发集是另计的 15 个，不包含在这 116 个的费用里。Studio 质量矩阵只覆盖 study_guide 和 principles，不是六种都做了真实验收。

尾句 SHA256：

| 视角 | SHA256 |
|---|---|
| engineering | `09f6cc2ea59c23c3da3da9dd819d35066dc6cf28d8a4adb59de0bd243d0e6975` |
| balanced | `b30a389dcb239017c66f9063d68edda6453088721da02b8cb1d3b444f267f986` |
| implementation | `fc0e8693a8aafaf2716b3dee8e39c9500e2b46266d260b189a6f439afcc95723` |

资料身份：queue `a4a22d8dd177689c0eabacfedb77be82a6e3008869bef9722a06bac0f4063401`，counter `aff10772cd7016431fb671d0ddb88b80806b4b91602f813faa5d547d7bc91640`，retry `fc01d672e9f9a2bbf12b02a63f9332ab47e9974ab1737d6d8878fe664c52c557`。答案卡在 `fixtures/lens/lens-quality-v2.json`。

## 请求次数上限

不按金额计。116 是旅程数，不是模型请求数。两轮矩阵的请求上限是 **700 次**模型请求：一轮按 Chat 约 2 到 8 次、Studio 约 1 到 3 次、Guided 约 3 到 4 次估算，两轮大约 280 到 664 次，700 是这个范围的上限，不是 116。开发集 15 个旅程另计，不占这 700 次。并发为 1。每项先尝试 1 次。基础设施失败核实后最多再试 1 次，并保留失败记录。质量失败不自动重试。

## 还未满足

- 第一轮 `round1c` 还没跑完，第二轮还没开始。已完成的样本还没有逐条硬门禁和四维分，也没有盲辨。
- 工程档容量题有一次 240 秒超时。
- Guided 的实际题目多数不会命中预核准答案卡，这些样本保持 `awaiting_oracle`，不能记成通过。
