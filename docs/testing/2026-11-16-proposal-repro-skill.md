# 开题调用复现工作台：验证记录

日期：2026-11-16。范围：F-017、IR-03/04/07、R-001～R-004。本次未提交或推送；用户已有的视频分镜和 pyc 改动未处理。

## 实现与使用

开题自由讨论和分阶段模式共享 `reproduction-workbench@1`，经现有 facade 调用复现服务。可准备仓库、查询历史与结果、请求启动已批准计划、创建恢复计划。对话保留工作台入口，过程折叠后仍可打开。

使用示例：“帮我准备复现这个仓库：<HTTPS 地址>，先跑 README 最小例子，只用 CPU。”准备审批通过后生成待审阅计划；在工作台批准计划，再点击开始或在开题里明确请求开始。继续问“刚才那次复现怎么样了”时，助手可查询当前开题的记录。

这次没有新增执行器、环境支持或模型供应商配置。计划批准、额外安装/下载、运行中问题仍使用原工作台。内置老虎机和覆盖率实验仍走原来的实验卡与预算。

## 最终验证

环境：Windows、Python 3.13.7、现有虚拟环境和前端依赖。模型返回由 fixture 替代；来源使用临时本地仓库，不访问真实用户目录。首次受限运行卡在 Windows asyncio 本机 socket pair；允许本机回环后完成以下离线测试，未启用真实模型。

仓库根目录执行：

```powershell
$env:PYTHONUTF8='1'
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
& 'D:/MyProject/MO/apps/api/.venv/Scripts/python.exe' -m pytest -o addopts='' -q -m 'not live_model' -p no:cacheprovider -n 2 apps/api/mo_api/tests/integration/test_proposal_repro_skill.py apps/api/mo_api/tests/integration/test_research_workspace.py apps/api/mo_api/tests/unit/kernel/test_profiles.py apps/api/mo_api/tests/unit/kernel/test_domain_tools.py apps/api/mo_api/tests/unit/test_agent_domain_tools.py apps/api/mo_api/tests/unit/test_agent_runtime.py
```

结果：**56 passed，69.72 秒，退出码 0**。覆盖：

- 两种开题模式 × 新旧 Agent 运行路径：模型可见工具；审批前不导入；审批后返回真实待审阅计划和持久入口。
- 同一次准备重放不重复建记录；清空内存后仍找回；跨会话访问、伪造归属、过期计划、未批准启动均拒绝。
- 原 Repro 批准不启动；启动领取原执行权；重复开始拒绝；恢复产生新待审批尝试。此用例替换执行体，不把它作为真实仓库执行验收。
- 用真实临时日志验证历史结果引用；更改日志后拒绝接受新的“复现成功”回答。
- 原研究讨论、两种内置实验及 Agent 证据/审批、kernel 工具与 profile 契约回归。

`apps/web` 目录执行：

```powershell
npm.cmd run test:unit -- src/features/agent/components/MessageTimeline.test.tsx src/features/agent/presentationModels.test.ts src/features/agent/agentCitations.test.tsx src/features/notebook/notebook.test.tsx
npm.cmd run test:contracts
npm.cmd run build
node.exe node_modules/eslint/bin/eslint.js src/features/agent/components/MessageTimeline.tsx src/features/agent/components/MessageTimeline.test.tsx src/features/agent/components/ToolCallCard.tsx src/features/agent/presentationModels.ts src/features/agent/toolPresentation.ts src/features/notebook/NotebookLayout.tsx src/types/agent.ts
```

结果：**50 项单测、54 项契约检查通过**，构建和改动文件 ESLint 均退出 0。新增用例检查最终回答出现、过程折叠后工作台链接仍可见。构建提示部分 chunk 大于 500 kB，未做打包拆分。

根目录 `git diff --check` 通过。同步了 Tech、PRD、Backend、Frontend、Repro 上下文及本次计划。

## 未验证范围

没有真实 API / 付费模型调用、联网仓库端到端执行或浏览器人工点击验收。不能据此宣称模型自主选择工具的命中率、复杂仓库复现成功率或所有环境兼容性已提升。未运行全量后端 CI 或全站 ESLint；本次受影响测试没有遗留失败。
