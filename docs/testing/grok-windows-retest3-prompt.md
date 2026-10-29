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
附注：pwsh 7 的分支（&& 不改写、无 Out-File 编码设置、7.2+ PlainText）只有单元测试覆盖，你这台机器没有 pwsh 7，写「未验证」。
```
