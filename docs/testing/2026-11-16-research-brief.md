# 第一优先级交付与验证

日期：2026-11-16。对应 IR-03/04/07、R-001/R-003；本次用户明确授权完成后直接集成并推送 master，验证集中于核心流程。

## 已交付

- 开题顶栏新增“研究简报”：汇集研究问题、已有认识与资料、验证方法、实际结果、结论与局限、下一步；逐节编辑、恢复自动内容、导出 Markdown。
- 自动整理保留人工修改；没有运行证据时明确写待验证。已有运行的比较结论附运行引用与适用限制，不把预测当作结果。
- 入门实验可补齐建议参数，保留已有值，避免相同方法互相比；运行细节默认收起。
- 实验卡可先看方法和指标、提出可跳过的预测，或请 AI 示范思考。当前方案就地说明影响，减少一次确认；批准与开始仍分开。
- 同时集成上一轮开题调用复现工作台技能。该部分原始验证见 [技能接入记录](2026-11-16-proposal-repro-skill.md)。没有扩展执行器或宣称提高所有仓库的兼容性。

## 本次实际验证

Windows、Python 3.13、已有依赖；未安装新依赖，未调用付费模型。根目录执行：

```powershell
$env:PYTHONUTF8='1'
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
& 'D:/MyProject/MO/apps/api/.venv/Scripts/python.exe' -m pytest -o addopts='' -q -m 'not live_model' -p no:cacheprovider apps/api/mo_api/tests/integration/test_research_brief.py apps/api/mo_api/tests/integration/test_research_workspace.py
```

**10 passed，33.51 秒，退出码 0**。包括两个已有 CPU 实验（老虎机比较、统计覆盖率）的真实子进程执行，随后生成有运行引用的简报；还覆盖版本冲突、人工修订保留、证据失效提示、工作台链接编辑保存。模型返回使用 fixture。

`apps/web` 执行：

```powershell
npm.cmd run test:unit -- src/features/proposal/ResearchBriefPanel.test.tsx src/features/proposal/ResearchStudyEditor.test.tsx src/features/proposal/ResearchStudyCard.test.tsx
npm.cmd run build
node.exe node_modules/eslint/bin/eslint.js src/features/proposal/ResearchBriefPanel.tsx src/features/proposal/ResearchStudyEditor.tsx src/features/proposal/ResearchStudyLearning.tsx src/features/proposal/ResearchStudyCard.tsx src/features/notebook/NotebookLayout.tsx src/api/researchBrief.ts
```

**10 项前端测试通过，构建、改动文件 ESLint 通过**。构建保留大 chunk 提示。构建后仅修正了一个 React 列表 key，页面重新加载检查通过。

浏览器使用独立临时数据库及本地服务，创建“环境变化后，只记住近期反馈会更好吗？”开题与实验方案，实际打开简报、编辑下一步、保存并下载 Markdown；导出的文字与人工修改一致。页面截图保存在本机 `output/brief-priority1-preview.png`。这个浏览器案例未点击执行；实际实验执行验证来自上述集成用例。`git diff --check` 通过。

## 验收边界

按用户要求未跑全量 CI、全站测试或真实模型对话。上述结果说明当前内置案例和页面链路可用，不证明真实模型的教学质量、自动选工具命中率或任意仓库复现成功率。无关视频分镜及已存在的 pyc 改动不纳入提交。
