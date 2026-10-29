# 给 Windows 11 真机上的 Grok 的验证提示词（直接粘贴）

```
你在我的 Windows 11 真机上工作（无 GPU，已装 uv）。仓库 https://github.com/Moyiyug/MO ，分支 feature/agent-kernel（先 git pull 到最新，确认包含提交 "repeat guard counts raised failures" 和 "runner-failure rule no longer swallows child errors"）。
目标：验证复现 Agent 的 Windows 适配，并端到端跑通 pygcn 和 micrograd 两个复现，所有结论都要附原始 stderr/输出作为证据，不要只说“成功/失败”。

一、环境信息（原样贴输出）
1. `$PSVersionTable.PSVersion`；`Get-Command pwsh,powershell -All | Format-List Source`（看 pwsh 是否在 ...\WindowsApps\ 下）
2. `uv --version`；`uv python list`；`uv python find 3.11`；`py -0p`
3. `reg query HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled`
4. `chcp`；`whoami /groups | findstr Mandatory`

二、沙箱后端自检（在 apps/api 下用项目 venv 的 python）
1. `python -c "from mo_api.kernel.sandbox import windows as w; print(w.self_probe())"` → 贴 (ok, 原因)。
2. `python -c "from mo_api.kernel.sandbox.platform import capability_report as c; print(c().to_dict())"`
3. 若 self_probe 为 False：贴原因，并手动跑 `python -I apps\api\mo_api\kernel\sandbox\win_launch.py workspace-write <一个临时目录> -- <上面选中的 powershell 路径> -NoProfile -Command "Set-Content probe.txt ok"`，贴 stdout/stderr/退出码。
4. 在一个 workspace-write 跑完后用 `icacls <该目录>` 检查完整性标签已恢复（不应残留 Mandatory Label\Low）。

三、逐项验证（每项给：命令、退出码、stderr 原文、结论）
1. 低完整性进程能否写 %TEMP%：沙箱里跑 `$env:TEMP; New-Item -ItemType File "$env:TEMP\x.txt"`（应指向工作区 .cache\tmp 且成功）。
2. `uv venv .venv -p 3.11` 在沙箱里：成功？失败的话完整 stderr；需要下载 python 时是否弹出网络放行卡片，放行后能否成功。
3. 循环防护：故意让 Agent 用同一条必失败命令（例如 `uv venv .venv -p 3.99`）——第 3 次应被拒绝（REPEATED_CALL，带上次报错），界面左侧步骤应显示错误原因并折叠成“×2”，所在阶段显示红色 ×，不是绿色 ✓。
4. Windows PowerShell 5.1 下 `a && b` 是否报错并出现 `;` 改写提示。
5. 超时杀进程树：跑一个 `python -c "import time; time.sleep(999)"`，timeout_s=5，确认 5 秒后进程树被清掉（任务管理器/`Get-Process python`）。
6. 中文输出编码：`python -c "print('中文')"` 和 `cmd /c echo 中文` 在界面上不乱码。
7. 长路径：若 LongPathsEnabled=0，观察 uv 下载的 python 在 .cache\uv-python 下是否报路径过长。

四、端到端复现
1. 在 MO 里新建复现：pygcn（https://github.com/tkipf/pygcn），CPU，按卡片默认选项；跑到出报告。记录：每个阶段状态、失败步骤的错误原因、最终 verdict 和 accuracy 数值、总耗时。
2. 同样跑 micrograd（https://github.com/karpathy/micrograd）。
3. 任何一步失败：贴该步骤的完整 stderr、Agent 的下一步动作，以及是否出现了同一命令重复 3 次以上。

五、汇报格式
- 表格：验证项 | 结果(通过/失败) | 证据（原始输出片段）
- 两个复现各自的阶段时间线截图 + 报告结论
- 新发现的问题：现象、复现步骤、stderr、你判断的原因
不要修改代码、不要 push；只做验证和汇报。
```
