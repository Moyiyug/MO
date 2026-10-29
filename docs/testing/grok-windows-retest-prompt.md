# Windows 复测提示词（推送后给 Grok，只读）

```
你在我的 Windows 11 真机上（Windows PowerShell 5.1，无 pwsh，无 GPU，已装 uv）。仓库 Moyiyug/MO，分支 feature/agent-kernel，先 git pull 到最新。只读验证，不改代码、不 push、不提交。每一项都贴命令、退出码和原始 stdout/stderr。

1. 按平时的方式启动后端（uvicorn --reload）。新建一个 pygcn 复现，确认“读仓库定计划”里的 list files / test shell 步骤成功，不再出现 NotImplementedError。
2. 在 apps/api 下用项目 venv 的 python 跑：
   python -c "import asyncio,sys;from mo_api.kernel.sandbox.runner import run_confined;from mo_api.kernel.sandbox.policy import SandboxPolicy;from mo_api.kernel.sandbox.seam import SandboxProvider;l=asyncio.SelectorEventLoop();print(l.run_until_complete(run_confined(['cmd','/c','echo ok'],SandboxPolicy('danger-full-access','.'),SandboxProvider([]))))"
   结果应为 outcome='ok'，stdout 为 ok。
3. 沙箱里依次跑 uv venv .venv -p 3.11 和 uv pip install numpy：确认缓存落在工作区 .cache\uv、%TEMP% 指向 .cache\tmp；若需下载 python，应只出现一次网络放行卡（releases.astral.sh 应已默认放行）。
4. 让 Agent 跑 `echo a && echo b`：应输出 a、b，不再报 && 语法错误。
5. 故意让 Agent 运行一条一定失败的命令（例如 uv venv .venv -p 3.99），确认：
   - 第 3 次被拒绝，报 REPEATED_CALL 并附上次的报错；
   - 左侧步骤显示错误原因，并折叠成“×2”；
   - 所在阶段显示红 × 或黄 ⚠，而不是绿 ✓。
6. 跑 python -c "import time; time.sleep(999)"，timeout_s=5：5 秒后应超时，并且 Get-Process python 里没有残留进程。
7. 端到端跑完 pygcn 和 micrograd 两个复现，给出：
   - 每个阶段的状态
   - 最终 verdict 和指标
   - 是否有同一命令重复 3 次以上
8. 汇报：用“验证项 | 通过/失败 | 证据”表格，新问题附完整 stderr。
```
