# Windows 复测提示词 · 第 3 轮（只读，给 Grok）

```
你在我的 Windows 11 真机上：只有 Windows PowerShell 5.1（没有 pwsh 7），没有 GPU，已装 uv。仓库 D:/MyProject/MO，分支 feature/agent-kernel：先 git pull --ff-only，贴出 HEAD。
只读验证：不改代码、不改 .env、不提交、不 push。每项贴命令、退出码和原始输出。后端/前端启动方式同第 2 轮。

0. 版本探测：在 apps/api 下运行
   .\.venv\Scripts\python.exe -c "from mo_api.kernel.sandbox.platform import select_shell as s;x=s('windows');print(x.kind,x.version,x.ps_major_minor)"
   预期：powershell 5.1.x (5, 1)。再直接跑 capability_report（同第 2 轮命令），notes 里应有 workspace_root 回退提示（现在会读 .env）。
1. 退出码：让 Agent 用 run_and_verify 跑
   python -c "import warnings,sys;warnings.warn('w');print('ok')" 2>&1
   预期 exit_code=0（之前是 1），verified=true。再跑 python -c "import sys;sys.exit(3)"，预期 exit_code=3。
2. 编码：让 Agent 跑 python -c "print('accuracy= 0.8340')" 2>&1 | Tee-Object -FilePath runs\enc\tee.txt; python -c "print('x')" > runs\enc\redir.txt
   （runs\enc 事先不存在，应自动创建并有说明）。然后在 PowerShell 里：
   Format-Hex runs\enc\redir.txt | Select-Object -First 1；Format-Hex runs\enc\tee.txt | Select-Object -First 1
   预期：redir.txt 以 EF BB BF（UTF-8 BOM）开头；tee.txt 在 5.1 下仍是 FF FE（Tee-Object 无法改编码），但 Agent 的 read 工具读两者都应得到正常文字（没有乱码/NUL）。
3. ls：让 Agent 跑 bash `ls -la`，应成功列出（含隐藏文件），返回里有 rewrites/note 说明「ls -la → Get-ChildItem -Force」。
4. pygcn 端到端（https://github.com/tkipf/pygcn）：预期 verdict=reproduced，对比表里有 accuracy（论文约 0.815，实测约 0.83），没有 REPEATED_CALL。如果某次 exit 0 但未验证，应看到「修正 expect」的提示，而不是把成功输出当成报错。
5. micrograd 快速检查（https://github.com/karpathy/micrograd）：跑通一个小测试（例如 python -m pytest test 或 demo 里的几步），贴出 verdict 和 exit code。
6. 原生 pwsh 工具（P2）：新建任意复现后，GET /repro/runs/<id> 或看左侧「执行命令」行：工具名应为 pwsh（不是 bash），工具调用参数里有 command 和 description。apps/api 下：
   .\.venv\Scripts\python.exe -c "from mo_api.kernel.tools.builtin.bash import shell_tool as t;x=t();print(x.name);print(x.description[:200])"
   预期：pwsh；描述以「Run a Windows PowerShell 5.1 command」开头。注意第 3 项的 ls -la 现在只作兜底改写验证（让 Agent 原样用 pwsh 跑 `ls -la`）。记录 Agent 自己写的命令里是否还有 bash 写法（ls -la、cat、grep、&&、> x.log），列出原文。
7. 步骤标签（P3）：左侧步骤 / 运行日志里的命令行，应显示 Agent 写的中文 description（例如「列出工作区文件」），悬停或展开才看到原命令。让 Agent 把同一条命令换着描述跑 3 次（例如 uv venv .venv -p 3.99），第 3 次仍应报 REPEATED_CALL（description 不参与重复判断）。
8. 失败行（P5）：失败的工具调用行右侧应出现第一行报错（红色，单行省略），并用 Playwright 读出行内隐藏状态文字（.mo-sr-only，应为「失败」/「已完成」/「运行中」）。
9. 工作区权限修复（P1）——只读部分：确认 .env 里的 MO_KERNEL_WORKSPACE_ROOT 在 D: 上且第 0 项显示 fallback=true。复现首页提示下方应有「修复原目录权限…」按钮；点击后只显示将执行的命令清单（icacls /save 备份、/grant *<SID>:(OI)(CI)F、标签验证、失败时 /restore），**不要点「确认修复」**（会改 ACL，留给我本人决定）。也可用
   Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/repro/workspace-root/repair -ContentType 'application/json' -Body '{"path":"<configured 原值>","dry_run":true}'
   贴出 plan；再用不带 confirm 的请求确认返回 400 CONFIRM_REQUIRED，用别的路径确认返回 400 PATH_MISMATCH。并贴出 icacls "<configured>" 的当前输出供我判断。
10. 重复软提醒：让 Agent 连续 3 次读同一个文件（read 同一路径），第 3 次的工具结果末尾应有 [reminder] 提示，不报错。
附注：pwsh 7 的分支（&& 不改写、无 Out-File 编码设置、7.2+ PlainText）只有单元测试覆盖，你这台机器没有 pwsh 7，写「未验证」。
```
