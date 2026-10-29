# dsh 深入研读（2026-10-30）

- 源码：https://github.com/deepseek-ai/deepseek-harness ，浅克隆到 `/workspace/ref/dsh`，commit `f3803c96974ad4a94195fb97e5c637e9c2a3afe3`（2026-10-28 02:17 UTC+8），与 `dsh-mapping.md` 的基线 `f3803c9` 相同。
- 许可：MIT。本文只用自己的话描述思路，没有复制代码。下文路径都相对 `packages/`。

## (a) Windows shell

| 主题 | dsh 怎么做 | 出处 |
|---|---|---|
| 选 shell | 按顺序找 `%ProgramFiles%\PowerShell\7\pwsh.exe`、PATH 里每一项的 `pwsh.exe`（包括 Store 的执行别名，用 lstat 判断，因为 stat 会被 ACL 拒绝），最后才用 `System32\WindowsPowerShell\v1.0\powershell.exe`（5.1）。配置里写了路径就直接用。 | `shell/pwsh-local/src/resolve.ts:21-79` |
| 独立的 pwsh 工具 | Windows 用单独的 `pwsh` 工具，要求模型直接写 PowerShell：原生 `C:\` 路径、`$env:NAME`、用 `workdir` 参数代替 `cd`、不能给 `$HOME` 等自动变量赋值。**dsh 不改写 `&&`，也不改写 `ls -la`。** | `shell/tool-pwsh/src/index.ts:1-21, 121-150` |
| 调用方式 | `pwsh -NoLogo -NoProfile -NonInteractive -Command <前置语句+命令>`，整条命令作为一个 argv 元素传入。 | `shell/pwsh-local/src/index.ts:3-11, 194` |
| 前置语句 / 编码 | 只设 `[Console]::OutputEncoding` 和 `$OutputEncoding` 为无 BOM 的 UTF-8，并放在第 1 行，这样报错行号不会错位。不设 ErrorActionPreference，也不处理 `>` 重定向的编码。 | `shell/pwsh-local/src/index.ts:40-49` |
| 退出码 | 非零退出码只作为结果标记 `[exit code: N]` 报告，不当成工具错误，由模型自己判断。强制结束的进程在 Windows 上退出码是 1、没有信号标记，工具描述里专门告诉模型“这是被中断，不是命令失败”。 | `shell/tool-pwsh/src/render.ts:1-70`；`shell/shell/src/render.ts:37-43`；`tool-pwsh/src/index.ts:127` |
| 原生 stderr | stderr 走独立的管道，渲染成单独的 `[stderr]` 段，不在 PowerShell 里合并成 ErrorRecord。 | `shell/tool-pwsh/src/render.ts:53-60` |
| 超时 / 结束进程树 | 用 `taskkill /PID <pid> /T /F`，失败了也不抛错。沙箱子进程还包在 kill-on-close 的 Job 对象里。先发 SIGTERM，宽限期过后再强杀。 | `subprocess/subprocess-local/src/spawn.ts:64-130`；`sandbox/sandbox-windows-acl/src/index.ts:115` |
| Windows 沙箱 | 用 WRITE_RESTRICTED 受限令牌，并降到 Low 完整性。每个授权目录在**一次** SetNamedSecurityInfoW 调用里加上三样：能力 SID 的允许 ACE、对 Everyone 的 FILE_DELETE_CHILD 拒绝 ACE、Low no-write-up 标签。工作区 SID 由工作区路径确定性生成，授权长期保留，跨会话复用；temp 目录每个会话单独一个 SID，结束时撤销。get-merge-set 全程持有 LockFileEx 锁。只读模式运行在 ConstrainedLanguage 下。 | `sandbox/sandbox-windows-acl/README.md`；`src/acl.ts:1-60`；`src/index.ts:1-60`；`src/workspace-sid.ts`；`src/token.ts` |
| 失败处理 | `init()` 碰到任何 Win32 失败都会抛错，绝不在不受限的情况下启动。runner 在执行前失败时打印 `windows-acl-run: <detail>`，并以 exit 127 退出，seam 把它归为“沙箱坏了”而不是“拒绝”。 | `sandbox-windows-acl/README.md`（Failures and recovery） |
| **打标签被拒（对应 D: 问题）** | dsh 也会遇到这个问题：授权需要对目录链有 WRITE_DAC。它自带一个 `diagnose-windows-sandbox-acl` 技能（PowerShell 脚本），一次运行完成诊断和修复：为目录链上缺 WRITE_DAC/WRITE_OWNER 的目录加上当前用户的完全控制 ACE，删除显式的 package ACE，每处改动前备份 DACL 并回读验证，失败时倒序回滚。只改 `-AllowRoot` 及其内部，拒绝处理 reparse 路径。**dsh 不会悄悄换一个工作区。** | `sandbox-windows-acl/README.md`；`assets/diagnose-windows-sandbox-acl/SKILL.md` |
| 沙箱的边界 | 受限令牌下无法打开命名管道，所以 `spawn(stdio:'pipe')` 会报 EPERM。工具描述里写明这是已知边界，模型不要换方式重试，应该申请一次提权或者改写命令。 | `tool-pwsh/src/index.ts:139-149` |

## (b) 运行与工具调用的界面

- `client/ui-tool/src/client/tool/components/ToolRow.tsx:1-394`：每次工具调用占一行，有 preparing / running / done / error / stopped 几种状态。
  - 摘要优先用模型给的 `description`（bash 和 pwsh 都要求先写 `description`，再写 `command`）。
  - 命令行以退出码徽章收尾（`ExitCodeBadge`）。没有退出码的失败，摘要显示结果的第一行错误。
  - 颜色之外还有一个隐藏的 a11y 状态标签（`stateStatus`，108-113）。
  - 输入 JSON 只在展开后才格式化（174-179）。
- 各工具有专门的行视图（`toolviews/`）：bash、读文件、搜索、文件修改（diff 统计）、todo、提问、web。
- 前台调用超时后可以转为后台 job，`promoteOnTimeout`（`tool-pwsh/src/index.ts:216-280`）。

## (c) 重复检测、压缩、记忆

- **重复提醒** `guard/repeat-tool-reminder/src/index.ts:1-240`：
  - 用“工具名 + 键排序后的规范化参数 JSON”作为链的键，统计**连续**相同调用的次数，成功和失败都算。
  - 次数到 3、5、8 时插入提醒，**不否决、不改写调用**。第一次提醒语气温和，之后详细列出工具名、连续次数和参数（参数过长会截断）。
  - 可以配置“透明”工具，这些工具既不计数也不打断链。
- **压缩** `compaction/compaction-basic`：用 thresholdRatio、headroomTokens、retainRatio/retainTokens 控制什么时候触发、保留多少尾部，摘要由辅助模型生成。另外还有几个组件：
  - `compaction-tool-result-pruner`：裁掉工具结果的中段，标记为 `[... tool result middle pruned ...]`，不调用模型；
  - `compaction-image-offload`：卸载图片；
  - `command-compact`：`/compact` 命令。

## 与 MO 对照（按影响排序）

1. **工作区打不上标签（D: 拒绝访问）。** MO 会自动退回 `%LOCALAPPDATA%`（5eed20af）。dsh 的做法是诊断并修复 ACL 链，不换目录。
   - MO 的退回能用，但用户配置的目录被悄悄换掉了。
   - 建议：把 dsh 式的“一键修复”做成复现首页的按钮。它会给当前用户在该目录上加完全控制 ACE，改动前备份 DACL，失败时回滚，执行前需要用户确认。见提案 P1。
2. **PS5.1 NativeCommandError、UTF-16 重定向、`ls -la`。** dsh 不让 bash 语法跑在 PowerShell 上，而是给一个原生的 pwsh 工具，并在描述里讲清方言。
   - MO 用的是改写加清洗（5d525354、9ec39dac），偏防御性，已经修好。
   - 根本差别在于 MO 的工具叫 `bash`，模型自然会写 unix 命令。见 P2。
   - NativeCommandError 的根源是在 PS 内部用 `2>&1` 合并原生 stderr。dsh 让 stderr 走独立管道，从不在 PS 内合并。MO 的 runner 也是分开管道的；现在剩下的噪音来自模型自己写的 `2>&1`，已由 textio 清洗。
3. **退出码语义。** dsh：非零退出码只是标记，强杀时 exit 1 表示被中断。MO 之前没有告诉模型这一点。→ **已实现**：bash 工具描述里加了 Windows 方言说明。
4. **重复检测。** MO 只有硬拦截，同一调用失败 3 次就拒绝（REPEATED_FAILING_CALL），成功但原地打转（比如反复 `ls`、反复读同一文件）时没有提示。→ **已实现**：dsh 式的软提醒。
5. **界面。** dsh 的行摘要用模型写的 `description`。MO 的 bash 没有 `description` 参数，步骤行只能显示命令本身。见 P3。
6. **工具结果裁中段（不调模型）。** MO 用 spill 写文件加截断，已经覆盖。没有差距。

## 本次实现

- `kernel/loop.py`：连续相同调用的软提醒（`_remind_repeat`），次数到 3、5、8 时附在工具结果末尾。
  - 附在结果末尾，所以不动前缀缓存。
  - 失败的调用交给原有的硬拦截，这里只处理成功调用的打转。
  - `todo` 和 `ask_user` 是透明工具。
  - 测试：`tests/unit/kernel/test_loop.py` 新增 2 个。
- `kernel/tools/builtin/bash.py`：工具描述加入 Windows PowerShell 方言说明：原生路径、`$env:`、不要给自动变量赋值、强杀 exit 1 表示中断、沙箱拒绝后不要换方式重试。

## 提案（未实现）

- **P1：ACL 修复向导（影响大，风险中）。** 复现首页显示退回提示时，加一个“修复原目录权限”按钮。
  - 点击后用当前用户身份执行：`icacls <root> /grant "%USERNAME%:(OI)(CI)F"`，执行前先用 `icacls /save` 备份；
  - 再回读验证，然后重新探测标签；失败时用 `/restore` 回滚。
  - 需要用户在界面上确认。只允许用户配置的根目录，拒绝 reparse 点。
- **P2：Windows 上把工具改名或拆分为 `pwsh` 工具（影响大，风险中高）。** 模型直接写 PowerShell，改写层逐步退为兜底。
  - 会改变工具 schema 和缓存前缀，需要重跑 eval。
- **P3：bash 增加可选的 `description` 参数（影响中，风险低到中）。** 用作步骤行和阶段里的标签。
  - 计算重复键时要排除 `description`，否则模型改一下描述就能绕过拦截。
  - 前端 `ToolRow` 优先显示它。
- **P4：前台调用超时后转为后台 job（影响中，风险中）。** 对应 dsh 的 `promoteOnTimeout`，长时间训练不必被硬杀。
- **P5：失败时在行摘要显示结果的首行错误，并加隐藏的 a11y 状态标签（影响低，风险低）。**

## 第二轮实现（2026-10-30 01:27 之后）

| 提案 | 提交 | 内容 |
|---|---|---|
| P3+P5 | cfbd7386 | bash/pwsh 增加可选的 `description`（放在 command 之前），用作步骤和行的标签。kernel `_call_key` 和 repro 重复键都不含它。失败行显示第一行报错（`callError`），并加了隐藏状态文字 `.mo-sr-only`（运行中/已完成/失败）。图标改为 aria-hidden。 |
| P2 | cd6e7209 | Windows 上暴露原生 `pwsh` 工具（`shell_tool()`）。优先 PowerShell 7：PATH 里的版本，或 `%ProgramFiles%\PowerShell\7\pwsh.exe`（参照 dsh 的查找顺序）；没有就用 5.1。描述按版本写方言要点（5.1：`&&`、`>` 写出 UTF-16、curl/ls 别名）。POSIX 上 `bash` 不变（Linux 的工具 schema 和缓存前缀完全不变）。`ps_rewrite` 留在底下兜底。拒绝/询问规则也覆盖 pwsh，另加了 Format-Volume 拒绝、RunAs 询问。repro 的重复拦截和失败步骤都认 pwsh。 |
| P1 | 053ab24f | `kernel/sandbox/win_acl_repair.py` + `POST /repro/workspace-root/repair`。dry_run 返回将执行的命令；必须带 `confirm:true`，路径也必须等于已配置的根。流程：拒绝 reparse 点 → `icacls /save` 备份到 `%LOCALAPPDATA%\MO\acl-backups` → `/grant *<SID>:(OI)(CI)F`（只改根目录本身）→ 按沙箱的方式打标签验证 → 失败时 `/restore` 回滚。成功后清空 root 和探针缓存，新的复现回到原目录；修复成功之前一直用回退目录。复现首页提示里有「修复原目录权限…」，分两步：先看清单，再确认。 |

**缓存前缀：** 只有 Windows 会话的前缀变了（工具名、描述、system prompt 里的 "Use pwsh only"）。P3 给 bash 的 schema 多加了一个可选字段，Linux 的前缀也跟着变了一次，之后保持稳定。

**DeepSeek flash 校验**（`scripts/kernel/eval_pwsh_dialect.py`，结果在 `evals/kernel/pwsh/pwsh-dialect-20261030-0138.json`）：
- 模拟 Windows PowerShell 5.1 的环境，8 个任务产生 9 条命令，**bash 写法占比 0%**。用的都是 Get-ChildItem -Force、`; if ($?) {...}`、Get-Content -Tail、Test-Path、`$env:` 这类原生写法，每条都带 description。
- 8 轮正常多轮会话共 21 次调用，除第一次外的缓存命中率 **96.8%**。
- 共 13.8 万输入 token（其中命中 13.07 万）、1.1 万输出 token，约 ¥0.03。
