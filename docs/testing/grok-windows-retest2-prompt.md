# Windows 复测提示词 · 第 2 轮（只读，给 Grok）

```
你在我的 Windows 11 真机上：Windows PowerShell 5.1，没有 pwsh，没有 GPU，已装 uv。账户是未提升的管理员（Medium）。仓库在 D:/MyProject/MO，分支 feature/agent-kernel，先 git pull --ff-only，再贴出 HEAD。

只读验证：不改代码、不改 .env、不提交、不 push。每一项都贴出命令、退出码，以及原始 stdout/stderr。

0. 启动方式改了，后端请用：
   apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --reload-dir apps/api/mo_api --host 127.0.0.1 --port 8000 --app-dir apps/api
   前端照旧（apps/web 下 npm.cmd run dev）。
   然后 GET http://127.0.0.1:8000/repro/runs，贴出 workspace_root 字段（configured / effective / fallback / note）。
   预期：如果 .env 配的是 D:\MyProject\MO\runtime\kernel-workspaces，effective 应为 %LOCALAPPDATA%\MO\kernel-workspaces，fallback=true，note 里有「拒绝访问」；复现首页应显示这条提示。
1. 对 effective 根做 icacls 检查：
   $r = "<effective>"; icacls $r
   New-Item -ItemType Directory "$r\icacls-check" | Out-Null; icacls "$r\icacls-check" /setintegritylevel "(OI)(CI)low"; "exit=$LASTEXITCODE"; icacls "$r\icacls-check"; Remove-Item -Recurse "$r\icacls-check"
   预期 exit=0，且有 Mandatory Label\Low。再对 configured 根跑同样的检查，作为对照（预期 exit=5）。
   再在 apps/api 下跑：
   .\.venv\Scripts\python.exe -c "from mo_api.kernel.sandbox.platform import capability_report as c;print(c().to_dict())"
   贴出 backend、available 和 notes。
2. 新建一个 pygcn 复现（https://github.com/tkipf/pygcn）。确认：「读仓库定计划」里 bash 的 ls 成功；没有 NotImplementedError，也没有 cannot label；克隆位置在 effective 根下；uvicorn 日志里没有 WatchFiles detected changes / Reloading。
3. 让 Agent 跑 `echo a && echo b`，应输出 a 和 b。
4. 让 Agent 把一条必失败的命令原样调用 3 次（例如 uv venv .venv -p 3.99）。确认：
   - 第 3 次报 REPEATED_CALL，并附上上次报错；
   - 左侧步骤显示原因，并折叠成「×2」或「×3」；
   - 所在阶段是红 × 或黄 ⚠。
   附加：如果出现 INFRA_BROKEN，看消息里的路径是否保持原样（不应出现 repro-#fd#ac# 这种 #）。
5. 阶段状态（用 Playwright 读 data-state）：
   - bash 全失败时，「读仓库定计划」应为 failed；
   - 运行以 blocked 结束、且停在「探测环境」时，该阶段应为 warn，不应是 done。
   如果这次运行很顺利，没有遇到上述情况，就写「未触发」。
6. 在 effective 根下的工作区，用 workspace-write 跑 python -c "import time; time.sleep(999)"，timeout_s=5。贴出：
   - ExecResult；
   - 墙钟时间（之前是 10.25 s，预期明显变短，约 5–8 s）；
   - 之后命令行含 sleep 的 python 进程列表（应为空）。
7. 端到端跑完 pygcn 和 micrograd，给出：
   - 各阶段 data-state；
   - verdict 与指标；
   - 同一命令实际执行次数是否超过 3；
   - 是否发生过重载。
8. 汇报用「验证项 | 通过/失败 | 证据」表格；新问题附完整 stderr。
```
