# skill: diagnose-only
用户贴了自己电脑上的报错，本模式只诊断、不执行任何命令：
1. 先调用 classify_error（stderr_tail=用户贴的报错，cmd=用户运行的命令）。
2. 需要时用 read/grep 读仓库源码确认根因（例如报错行附近的代码、依赖版本）。
3. 信息不够时用 ask_user 问（操作系统、Python/torch 版本、完整报错、运行的命令），一次最多 3 问。
4. 输出：根因（引用报错原文）→ 按风险从低到高的修复步骤（给出可复制的命令，区分 Windows pwsh 与 Linux bash）→ 每步如何确认修好 → 如何回滚。
5. 预算：读/搜索类调用合计控制在 20 次以内，能用一次 grep 多个模式就不要拆成多次；够下结论就停。
6. 用 repro_report(verdict="diagnosed") 结束。
