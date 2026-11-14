# 交互式研究工作台联调记录

2026-11-14，Windows。本次受测工作区基于 `86dc487`，包含三批开题代码改动。产品条目见 [MO PRD](../context/MO_PRD.md#22-交互式研究开题)。本机预载结果可在 [桌面开题预览](http://127.0.0.1:5188/proposals/50137735763d4a898accc5fb147f118c) 查看，该实例关闭外部模型传输。使用自己配置的模型继续对话时，按 [项目启动说明](../../README.md#3-启动与首次使用) 启动实际服务。

| 范围 | 已验证内容 |
|---|---|
| 第一批 · IR-01～04、07 | 摘要编辑、建议与版本冲突，实验提案、代码审阅、明确批准和独立开始，结果回到原讨论，日志哈希被篡改时收回结果展示。 |
| 第二批 · IR-05～07 | 工作台显示研究辅导入口。浏览器核对解释偏好的添加、编辑和忘记。后端用例覆盖项目范围、带证据的学习记录、纠正与忘记在下一轮生效。 |
| 第三批 · IR-03～04、08 | 浏览器修改实验方法、保存新版本，重走批准后启动。比较视图在协议一致时展示描述性差值，协议不同则提示核对条件。 |
| IR-09 | 两道合成题和通用 Agent 工程对照的观测一致。学生参与的耗时、理解和成本记录待补。见 [同题对照](2026-11-14-interactive-research-paired-acceptance.md)。 |

## 计划核对

| PRD | 实现及验收证据 |
|---|---|
| IR-01 | 真实 DeepSeek 保存用户明确说出的条件。PC 实测编辑和固定；定向用例核对推测保留为建议，撤销只影响原修订。 |
| IR-02 | 两个数据库会话先读同一修订的合并用例、迟到模型变更用例，以及运行协议和日志内记录的方案指纹。 |
| IR-03 | 真实模型提案经独立的准备、批准和开始步骤进入原生 Repro。恢复用例检查候选计划只建立一次、重新审批以及累计预留。 |
| IR-04 | DeepSeek 实测引用运行证据。PC 点击结果解读绑定当前运行，失败仍能读数据与日志。旧或被篡改证据不能拿来展示新结论。 |
| IR-05 | 新手角色问题与实测讲解，PC 方法说明卡与可选预测、即时反馈。用户可以从讨论或样例直接推进。 |
| IR-06 | 项目学习记录、跨项目隔离和压缩后不复活由定向测试覆盖。真实 DeepSeek 在重开后的两次请求中分别读取修改后的偏好和忘记后的状态。 |
| IR-07 | 1540 × 950 与 1280 × 800 浏览器核对首屏和工作台，审阅与批准在卡片内，证据返回后恢复原实验标题与侧栏。 |
| IR-08 | 内置脚本差异、冻结评估、种子复用限制和同协议比较。窗口变体得到负结果；MABWiser 真库小样本保留未决结论；统计样例迁移走同一流程。 |
| IR-09 | 与通用 Agent 的两个同题工程样例及原始结果可重查。观察范围是流程和结论一致性，面向学生的效率与理解结论仍无参与者证据。 |

## PC 浏览器与项目 API

Chromium，1540 × 950。使用 Vite 和本地 FastAPI，连接隔离 SQLite，运行三个实际 Python 实验。开题 `50137735763d4a898accc5fb147f118c`。从首屏打开偏态样例时另建开题 `1f5993e62a284f44aed61efde5e987c9`，该开题只有提案，运行次数为 0。主开题首次批准后尝试计数仍为 0，明确开始三次后计数为 3。浏览器未报页面异常。另在 1280 × 800 核对两栏首屏和分步入口。

| 方法 | 观测 | 运行及证据步骤 |
|---|---|---|
| 固定窗口 | 全历史参考实现 84.38，固定窗口 32.66，累计动态伪遗憾越低越好。 | `da14647bbbe5` / `f246d8351538` |
| 自适应窗口 | 同一评估协议下平均值为 33.64，比固定窗口高 0.98。差值仅作描述。 | `526f03484344` / `0d4fc3d0be57` |
| 百分位 Bootstrap | 正态近似的覆盖率为 89.17%，百分位 Bootstrap 为 85.83%。 | `947e80a12915` / `c7b79c59120f` |

[首屏](../../output/playwright/interactive-research/01-entry.png) · [工作台](../../output/playwright/interactive-research/02-discussion.png) · [学习与记忆](../../output/playwright/interactive-research/03-learning.png) · [代码审阅](../../output/playwright/interactive-research/03-review.png) · [运行结果](../../output/playwright/interactive-research/04-result.png) · [同协议比较](../../output/playwright/interactive-research/05-compare.png) · [不同协议提示](../../output/playwright/interactive-research/06-protocol-mismatch.png)

浏览器和集成用例用隔离数据库及只允许固定样例命令的测试传输，保留生产申请、审批、运行记录、子进程和证据校验逻辑。

### Windows 原生隔离复验

`apps/api/.venv/Scripts/python.exe -B runtime/ir_native_windows_acceptance.py` 以正常 Windows 用户令牌执行，退出 0。使用项目的 `windows-restricted` 后端（`partial`）和独立临时目录。经应用 API 创建并审阅偏态总体样例。批准前启动返回 409，批准后运行次数为 0。显式开始后运行一次，正态近似和百分位 Bootstrap 的覆盖率为 89.17% 和 85.83%。运行 `d33e306e3557`，证据步骤 `bcef81714545`，原始和下载日志的 SHA-256 一致。模型调用为 0。[验收收据](../../output/interactive-research-smoke/native-windows-acceptance.json)

受管理的开发会话里，`D:` 验收目录低完整性标签写入被拒绝。最小只读探测也在命令启动前返回 `CreateRestrictedToken 87`。原生通过范围限于正常 Windows 用户令牌和本次临时工作区，默认工作区仍待单独核对。

经授权从官方 PyPI 将 MABWiser 2.7.4 及所需 seaborn 0.13.2 装入单独的临时验证环境。`runtime/ir-mabwiser-acceptance/isolated/Scripts/python.exe -B -E -s runtime/ir_mabwiser_native_acceptance.py` 退出 0。原生 Windows 隔离验证了真实 MABWiser 基线，批准后计数仍为 0，显式开始后完成一次 CPU 实验，模型调用为 0。120 轮、4 个配对种子下，MABWiser 为 26.5875，固定窗口为 12.425，配对差 −14.1625，近似 95% 区间 [−33.3121, 4.9871]。应用保留「当前重复中的波动还不足以区分两个方法」的结论。运行 `c2bca77846e3`，日志步骤 `3697e7d0df53` 的记录哈希与客户端下载哈希一致。项目自身的依赖与配置无变更。[MABWiser 原生验收收据](../../output/interactive-research-smoke/mabwiser-native-acceptance.json)

## 新手角色模拟与真实 DeepSeek

模拟初次接触多臂老虎机的学生，先问窗口和动态伪遗憾的含义，再给出老师的 CPU 练习条件，请助手保存可编辑提案。使用 `apps/api/.venv/Scripts/python.exe -B runtime/ir_deepseek_acceptance.py` 通过应用 API 发起，有调用与时长上限。发送内容为隔离合成案例和应用的开题提示，未使用项目资料或用户文件。

- **首轮**：5 次收到回复，共 29,577 tokens。固定窗口的讲解误写成每个臂各保留 60 次。提案用显示名填写基线，导致准备条件未齐，改用同项目里的已审阅预设完成后续验证。真实结果解释的终值、配对区间和所引曲线节点与日志一致。[首测记录](../../output/interactive-research-smoke/deepseek-4a258988/acceptance.json)
- **修复及复测**：工具参数列出固定方法 ID。开题上下文提供实现的观察边界，说明所有臂共享最近 60 轮、每个臂只用其实际被选中时的反馈，并引导入门练习使用探索种子流。5 次收到回复，共 31,015 tokens。助手根据原话更新摘要并保存可直接准备的提案。使用原生隔离，在审批且明确开始后完成这份提案，无需替换预设或手工修改方法。实测累计动态伪遗憾为 84.38 和 32.66，配对差为 −51.72，约 95% 区间为 [−64.54, −38.90]。解释附 `research-run:4cba8286594c:cd3a45195d37`，抽核的曲线节点与运行快照一致。[复测记录](../../output/interactive-research-smoke/deepseek-cbf4d740/acceptance.json)
- **体验观察**：讲解的首轮回复偏长，未附来源的背景知识被标为待核实，响应格式发生一次纠正重试。将动态伪遗憾解释为“剥掉随机性”范围过宽，策略选择仍能随随机种子变化。此处是一次合成任务的工程角色模拟，正式学生实验仍待开展。
- **隔会话接续**：重新打开同一合成开题的数据库副本后，通过项目记忆接口添加并修改讲解偏好，再提问。真实 DeepSeek 请求的记忆部分只含修改后的偏好，回答实际使用了新偏好中的天平类比。忘记后发送的下一轮上下文里没有这两条测试偏好，回复仍能接续原实验。3 次收到回复，共 28,477 tokens，没有重跑 CPU 实验。聊天中明确偏好的自动记录由定向测试另行覆盖。[记忆复测记录](../../output/interactive-research-smoke/deepseek-3c59bd93/acceptance.json)

桌面浏览器另外确认了从结果卡到已校验 stdout 行的直接导航、该行获得焦点，以及学习输入在切换侧栏时保留。[日志定位截图](../../output/playwright/interactive-research/07-evidence-line.png)

补测短问题「我刚入门：什么叫固定窗口？请用一个简短例子。」两次 DeepSeek 都正确说明所有臂共享同一个时间窗口，两次均未返回可绑定的教学引用。教学引用门禁由定向测试覆盖。工作台可以从学习区直接展开三项内置的方法说明。相关问题的助手消息也可附独立的「相关方法」入口，提示与原回复的证据标签分开。PC 浏览器实测了加载、展开示例、任选预测题及关闭后焦点返回。从原始日志返回开题也恢复了实验侧栏和标题位置。[实际短问答](../../output/interactive-research-smoke/deepseek-eee0e222/acceptance.json) · [方法说明截图](../../output/playwright/interactive-research/08-guide.png)

可重复演示时，从「开题工作台」填写一个自拟问题或打开内置样例。新手可以先说「我没做过多臂老虎机，窗口是什么？为什么不能只看总奖励？请先举个例子」，再提供 [同题对照](2026-11-14-interactive-research-paired-acceptance.md#同一份输入) 中的条件，请助手保存提案。依次点「准备执行方案」「批准方案」「确认批准」「开始实验」。结果出现后点「AI 解读结果」和「查看证据」，最后从「学习」修改一次偏好并追问。用偏态覆盖率样例检验同一流程能否迁移。

PC 浏览器点击自适应窗口的「AI 解读结果」时，请求绑定到对应运行 `526f03484344`。在禁止模型出站的验证环境中，解读失败后原图表及证据入口仍可打开，实验尝试计数保持 3。重新解读只提交讨论问题。[结果操作截图](../../output/playwright/interactive-research/09-explain-result.png)

用 `apps/api/.venv/Scripts/python.exe -B runtime/ir_deepseek_acceptance.py --existing-result` 从同一隔离演示备份读取运行及校验过的原始日志，调用已配置的 DeepSeek。两次请求收到回复，最终回复引用 `research-run:526f03484344:0d4fc3d0be57`，终值 84.38 和 33.64、配对差 −50.74 及区间与结果一致。中间第 240 轮的概括有偏差，实际两值为 12.45 和 17.37。实验尝试计数仍为 3。[复测记录](../../output/interactive-research-smoke/deepseek-fbda1fd5/acceptance.json)

重做比较弹窗后以 Chromium 1440 × 900 检查键盘打开实验选择、更换方案、同协议显示差值、不同协议显示提醒、参数展开。学习页保留侧栏本身作为滚动容器，移除了内容区套用的第二个侧栏边框。[比较弹窗](../../output/playwright/interactive-research/11-compare-result.png) · [学习侧栏](../../output/playwright/interactive-research/12-learning-rail.png)

## 已执行检查

| 命令 | 结果 |
|---|---|
| `apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-final apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/integration/test_proposals_api.py apps/api/mo_api/tests/unit/repro/test_research_examples.py apps/api/mo_api/tests/unit/test_research_draft.py apps/api/mo_api/tests/unit/memory/test_research_memory.py apps/api/mo_api/tests/unit/kernel/test_profiles.py` | 31 通过。运行时设置了 `LITELLM_LOCAL_MODEL_COST_MAP=True`。 |
| `npm.cmd run test:contracts` | 54 通过。 |
| `npm.cmd run test:unit -- src/features/proposal/ProposalListView.test.tsx src/features/proposal/ProposalPanel.test.tsx src/features/agent/AgentConversationView.test.tsx` | 73 通过。 |
| `npm.cmd run test:unit -- src/features/notebook/guided.test.tsx src/features/proposal/ResearchStudyCard.test.tsx src/features/repro/ReproRunRecord.test.tsx` | 36 通过。 |
| `npm.cmd run test:unit -- src/features/proposal/ResearchStudyCard.test.tsx src/features/notebook/guided.test.tsx` | 28 通过。包含结果解释入口与开题返回位置。 |
| `npm.cmd run test:unit -- src/features/proposal/ResearchStudyCard.test.tsx src/features/notebook/guided.test.tsx` | 两处 UI 调整后 29 通过。 |
| `npm.cmd run test:unit -- src/features/proposal/ResearchStudyCard.test.tsx src/features/notebook/guided.test.tsx src/features/proposal/ProposalListView.test.tsx` | 最后核对 43 通过。不同协议的结果只能发起条件差异解读。 |
| `apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-novice-local apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/unit/kernel/test_profiles.py apps/api/mo_api/tests/unit/repro/test_research_examples.py` | 12 通过。覆盖结果引用、评估种子复用和工具参数。 |
| `apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-complete apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/unit/memory/test_research_memory.py apps/api/mo_api/tests/unit/test_agent_runtime.py` | 27 通过。覆盖内置方法引用、相关方法、格式重试和原有 Agent 行为。 |
| `apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-recovery-green --durations=4 apps/api/mo_api/tests/integration/test_repro_recovery_api.py::test_interrupted_research_attempt_keeps_its_plan_and_budget apps/api/mo_api/tests/integration/test_repro_recovery_api.py::test_restart_recovery_fences_expired_attempt_and_keeps_history` | 3 通过。中断后继续展示旧尝试与证据，新尝试需重新审批，开始时才追加累计预算。 |
| `apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-audit-ir01-ir08 apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/unit/test_research_draft.py apps/api/mo_api/tests/unit/memory/test_research_memory.py apps/api/mo_api/tests/unit/repro/test_research_examples.py` | 最后核对 20 通过。覆盖研究状态、模型工具、记忆、固定协议和实际脚本输出。 |
| `apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-migration-green apps/api/mo_api/tests/unit/test_db_d1_upgrade.py apps/api/mo_api/tests/unit/test_mechanism_persistence.py apps/api/mo_api/tests/unit/test_migrations.py apps/api/mo_api/tests/unit/test_paper_repository.py` | 28 通过。已有实验表时保留数据并补齐查询索引。 |
| `npm.cmd run lint` 和 `npm.cmd run build` | 均退出 0。构建仍有大分块提示。 |
| `apps/api/.venv/Scripts/python.exe -B runtime/ir_smoke_server.py --reviewed-test-transport`，随后 `node runtime/ir_browser_smoke.cjs` | 浏览器主流程和两类比较通过。命令文件是仅用于本地联调的忽略文件。 |
| `git diff --check` | 通过。 |

## 结果引导讨论（IR-04～IR-06）

- 1440 × 900 浏览器检查打开实验结果、显示图表与读数滑块、用键盘进入观察输入框。研究讨论无视角快切和视角标签，结果区无横向溢出。截图为 `output/playwright/interactive-research/14-result-reading.png`。
- `npm.cmd run test:unit -- src/features/proposal/ResearchStudyCard.test.tsx src/features/notebook/guided.test.tsx src/features/notebook/notebookSettings.test.tsx src/features/agent/AgentConversationView.test.tsx` 81 通过。`node_modules/.bin/tsc.cmd -b --pretty false` 退出 0。
- `apps/api/.venv/Scripts/python.exe -B -m pytest -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-guide-observe-green apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/unit/kernel/test_profiles.py apps/api/mo_api/tests/unit/test_prompt_cache_tools.py` 11 通过。覆盖选定运行、精确图点、默认和旧版运行时拒绝执行工具以及已核对的实验日志。
- 真实 DeepSeek 用同一合成结果核对新手的观察。首次回答错引第 240 轮图点。默认讨论改用汇总，指定图点时只提供服务端核验的一组读数。一次真实调用复测正确报告了两种方法的均值 **84.38 / 33.64** 和配对差 **−50.74**，引用同一运行证据并请用户自己滑动查看。实验尝试、摘要与学习记忆没有增加或更改。记录为 `output/interactive-research-smoke/deepseek-c261576d/acceptance.json`。

## 自定义问题的新手完整实测（IR-03～IR-05）

- 使用空白开题模拟夜班工单时长。每次只能抽 9 张单，目标是比较两种标称 90% 的均值区间。模拟选用均值为 1 的指数分布，流程未调用样例创建接口，也未手填 AI 建议的参数。
- 首轮 DeepSeek 把外层次数填为 1000，超出 40–800 的限额，未执行实验。保存前核对模型提案的完整参数，能向模型返回具体限制，使其在同轮提交修正。对照记录 `output/interactive-research-smoke/novel-novice-a814e47a/acceptance.json`。
- 第二轮 DeepSeek 先问「覆盖优先还是宽度优先」。确认覆盖优先后，模型建议并保存外层 400 次、内层 199 次、种子 `20240611`。共收到 6 次真实模型响应，包含格式修复。准备、批准、开始分别执行，原生 Windows 隔离环境只跑 1 次 CPU 实验。正态近似覆盖率 82.75%、平均宽度 0.999；百分位 Bootstrap 覆盖率 80.25%、平均宽度 0.924。日志证据 `research-run:8226f186dd31:4aede1822164`。模型用该证据回应「更窄是否应直接推荐」并指出真实工单仍缺验证，实验、摘要和记忆没有写入。记录 `output/interactive-research-smoke/novel-novice-67c62658/acceptance.json`。
- 模型在开题时把某种方法的宽度先说成一般规律，在结果讨论中把重采样次数和覆盖率不足过早关联。后续提示词要求区分未检验的预测、标称水平和实测覆盖率，以及未单独变化的参数，并让追问优先回到当前结果。上述完整实测只覆盖这个合成案例。
- `apps/api/.venv/Scripts/python.exe -B -m pytest -q -x -m 'not live_model' -p no:cacheprovider --basetemp=runtime/pytest-ir-novice-novel-final apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/unit/kernel/test_profiles.py apps/api/mo_api/tests/unit/test_prompt_cache_tools.py` 14 通过，含本轮超范围校验与同轮修正。
- `npm.cmd run test:unit -- src/features/proposal/ResearchStudyCard.test.tsx src/features/notebook/guided.test.tsx` 31 通过。TypeScript 检查退出 0。

### 最新提示词复测

`apps/api/.venv/Scripts/python.exe -B runtime/ir_novel_novice.py` 使用独立空白开题和真实 DeepSeek，从原问题完整重走。5 次模型响应，1 次显式开始后的 Windows CPU 实验。首轮讲清按同样本比较实际覆盖率与宽度，未保存提案，但结尾只提出帮忙草拟，没有主动给出比较标准的选择题。委托后填入 400 次外层模拟、199 次内层重采样和种子 `20240611`。结果仍为正态近似 82.75% / 0.999、百分位 Bootstrap 80.25% / 0.924，配对覆盖差 −2.50 个百分点，近似 95% 区间 −4.18 至 −0.82。运行证据 `research-run:a2809fd139f7:ac92b5fbdeeb`，完整记录 `output/interactive-research-smoke/novel-novice-bb2d6fcc/acceptance.json`。

结果答复纠正「更窄就该推荐」，明确无法把覆盖率不足归因于 199 次重采样，也无法直接用于真实夜班。实际跟读仍有缺口。结尾没有指向图表位置，而是要求用户在宽度与偏态两种可能成因之间选择，单次结果无法回答。提案里「若覆盖差异成立就说明波动被低估」也超出比较设计可支持的结论。流程和证据检查通过，读图与因果表达仅部分达标。

## 待验收范围

- 默认入口窗口样例使用内置 ε-greedy 参考实现。真实库基线在独立验证环境通过，日常服务要选择该方法仍要求自己的 Python 环境已提供 MABWiser。
- 本地验证集中在改动范围。后端全量 CI 和正式学生对照未开展。
