# Windows 11 只读复测（2026-10-29）

分支 `feature/agent-kernel`，`git pull --ff-only` 后 HEAD 为 `b966510f79556442af6af8cfb013247e3917e22c`（`b966510 docs: Windows audit updated with real-machine root cause`）。只读验证，没有改产品代码，没有提交，没有 push。

机器：Windows 11，Windows PowerShell 5.1，无 pwsh，无 NVIDIA GPU，已装 uv。当前用户 `laptop-3fp6qm91\admin`，完整性级别 Medium。`BUILTIN\Administrators` 在令牌里是「只用于拒绝的组」（未提升）。

后端按平时方式启动后仍在跑：

```text
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --host 127.0.0.1 --port 8000 --app-dir apps/api
```

启动日志：`Uvicorn running on http://127.0.0.1:8000`，`Started reloader process [15192]`，`Started server process [5540]`，`Application startup complete.`

`GET http://127.0.0.1:8000/health` → HTTP 200，正文 `{"status":"ok","kernel":"on"}`。

`GET http://127.0.0.1:8000/repro/runs` → HTTP 200，`workspace_root_configured` 为 true。工作区根是 `D:/MyProject/MO/runtime/kernel-workspaces`。

前端：`npm.cmd run dev`（在 `apps/web`），`http://localhost:5173/`。

## 验证表

| 验证项 | 通过/失败 | 证据 |
|---|---|---|
| 1. pygcn「读仓库定计划」里 list files / test shell 成功，且不再出现 NotImplementedError | 失败 | glob 列文件成功。bash（`ls` / `ls -la`）在进程启动前失败，错误是 `SANDBOX_RUNNER_FAILED` / `mo-lowbox: cannot label ... low-integrity`，不是 NotImplementedError。页面正文也没有 NotImplementedError。运行 `8f0cfcd72232`。 |
| 2. SelectorEventLoop 上 `run_confined(['cmd','/c','echo ok'], danger-full-access)` | 通过 | 退出码 0。`outcome='ok'`，`stdout='ok\n'`，`stderr=''`。 |
| 3. 沙箱里 `uv venv .venv -p 3.11` 与 `uv pip install numpy`，缓存进工作区 `.cache\uv`，`%TEMP%` 指向 `.cache\tmp`，下载 Python 时最多一张网络放行卡 | 失败（配置的工作区）；同一条沙箱路径在能打标签的临时目录上通过 | 配置在 `D:\MyProject\MO\runtime\...` 的工作区，三条命令都在打标签时失败，缓存目录没有 uv 内容，放行卡 0 张。改到 `%TEMP%` 下的工作区后：TEMP/TMP/UV_CACHE_DIR 都在该工作区 `.cache` 下，venv 与 numpy 成功，放行卡 0 张。本机已有 CPython 3.11.15，没有访问 `releases.astral.sh`。 |
| 4. Agent 跑 `echo a && echo b`，输出 a 和 b | 失败（Agent / 配置的工作区）；沙箱改写本身通过 | 复现 Agent 调用了该命令，返回 `INFRA_BROKEN`，没有 stdout。在能打标签的临时工作区里走同一条 `bash_handler`：改写成 `echo a; if ($?) { echo b }`，stdout 为 `a\nb\n`，退出码 0。 |
| 5. 必失败命令第 3 次被拒绝，报 `REPEATED_CALL` 并附上次报错；左侧步骤显示原因并折叠成「×2」；阶段是红 × 或黄 ⚠ | 失败 | 三次 `uv venv .venv -p 3.99` 的工具结果都是 `INFRA_BROKEN`，全文里没有 `REPEATED_CALL`。这三次没有写入左侧步骤（步骤数为 0），所以没有「×2」。装环境阶段是黄 ⚠（`data-state=warn`），不是绿 ✓。另一次干净的 micrograd 运行里，两条相同失败步骤折叠成了「×2」，所在阶段是红 ×，但拒绝码仍是 `SANDBOX_RUNNER_FAILED` / `INFRA_BROKEN`，不是 `REPEATED_CALL`。 |
| 6. `python -c "import time; time.sleep(999)"`，`timeout_s=5`，5 秒后超时，且没有残留 python | 失败（配置的工作区）；能打标签的临时工作区上通过 | D: 工作区 1.191 秒就 `runner_failure`，进程没启动，谈不上 5 秒超时。临时工作区：`outcome='timeout'`，`stderr='timed out after 5s'`，退出码 124。干净重跑墙钟 10.252 秒（含启动），之后命令行含 `sleep` 的 python 为空。 |
| 7. pygcn 与 micrograd 端到端跑完：阶段、verdict、指标、同一命令是否超过 3 次 | 失败（都停在受阻，没有实验指标） | 见下方「端到端」。两条正式复现的 verdict 都是 `blocked`。没有同一条命令被真正执行超过 3 次。`echo hello` 与 `python -c "print('ok')"` 在时间线里各出现 3 次，其中一部分在进工具前就被 `INFRA_BROKEN` 挡下。 |

## 1. 读仓库定计划

新建 pygcn：`POST /repro/runs`，`repo_url=https://github.com/tkipf/pygcn`，`mode=reproduce`。运行 id `8f0cfcd72232`，页面 `http://localhost:5173/repro/8f0cfcd72232`。

列文件（glob）成功，原始结果：

```text
["pygcn/__init__.py", "pygcn/layers.py", "pygcn/models.py", "pygcn/train.py", "pygcn/utils.py", "setup.py"]
["data", "data/cora", "data/cora/README", "data/cora/cora.cites", "data/cora/cora.content"]
```

测 shell 失败。`bash` 参数 `{"command": "ls -la; echo ---; cat README.md"}` 与 `{"command": "ls"}` 的工具结果相同，stderr/消息全文：

```text
{"ok": false, "error": {"code": "SANDBOX_RUNNER_FAILED", "message": "Sandbox runner failed before the command ran: mo-lowbox: cannot label D:\\MyProject\\MO\\runtime\\kernel-workspaces\\repro-078fd0ac7354 low-integrity", "resolution": "This is an infrastructure problem, not a command error: retrying the same command will fail the same way; tell the user (ask_user) instead", "retryable": false}}
```

第三次 `bash`（`ls -R data 2>&1 | head -20`）被内核直接拒绝，没有再启动进程：

```text
{"ok": false, "error": {"code": "INFRA_BROKEN", "message": "The last 2 command tools failed inside the runtime before any process started (SANDBOX_RUNNER_FAILED: Sandbox runner failed before the command ran: mo-lowbox: cannot label D:\\MyProject\\MO\\runtime\\kernel-workspaces\\repro-#fd#ac# low-integrity); further commands will fail the same way and were not run.", "resolution": "Stop running commands. Tell the user the execution environment is broken, quoting the error, and ask them (ask_user) to fix or restart it.", "retryable": false}}
```

页面上「读仓库定计划」是绿 ✓（`data-state=done`）。glob/read 成功，失败的 bash 没有记成左侧步骤，所以这一阶段看起来是完成的。页面正文搜索不到 `NotImplementedError`。

## 2. SelectorEventLoop 上的 run_confined

工作目录 `D:\MyProject\MO\apps\api`。命令：

```text
.\.venv\Scripts\python.exe -c "import asyncio,sys;from mo_api.kernel.sandbox.runner import run_confined;from mo_api.kernel.sandbox.policy import SandboxPolicy;from mo_api.kernel.sandbox.seam import SandboxProvider;l=asyncio.SelectorEventLoop();print(l.run_until_complete(run_confined(['cmd','/c','echo ok'],SandboxPolicy('danger-full-access','.'),SandboxProvider([]))))"
```

退出码 0。stdout：

```text
ExecResult(exit_code=0, stdout='ok\n', stderr='', outcome='ok', detail=None, enforcement=None, backend=None, mode='danger-full-access')
```

stderr 为空。这条命令在 `apps/api\.cache\tmp` 建了一个空目录（`danger-full-access` 仍会把临时目录指进工作区）。验证结束后已删掉该目录。

## 3. uv 缓存、TEMP、网络放行卡

### 3.1 配置的工作区（失败）

`PYTHONPATH=D:\MyProject\MO\apps\api`，工作区 `D:\MyProject\MO\runtime\kernel-workspaces\verify-item3`，`workspace-write` + `windows-restricted` + 出站代理。脚本退出码 0（脚本自己接住了工具异常）。三条命令的工具异常相同，完整消息：

```text
mo_api.kernel.tools.schema.ToolError: Sandbox runner failed before the command ran: mo-lowbox: cannot label D:\MyProject\MO\runtime\kernel-workspaces\verify-item3 low-integrity
```

`EGRESS_ALLOWED []`，`EGRESS_DENIED []`，`APPROVAL_COUNT 0`。`.cache\uv` 不存在，`.cache\tmp` 存在但没有 `x.txt`，`.venv\Scripts\python.exe` 不存在。第一条耗时 2.61 秒，后两条 0.22 / 0.20 秒。

直接对同一目录执行 `icacls <dir> /setintegritylevel (OI)(CI)low`，退出码 5。stderr：

```text
D:\MyProject\MO\runtime\kernel-workspaces\verify-item3: 拒绝访问。
```

stdout：`已成功处理 0 个文件; 处理 1 个文件时失败`。

同样的 `icacls /setintegritylevel` 在 `D:\MyProject`、`D:\MyProject\MO\runtime`、`D:\MyProject\MO\runtime\kernel-workspaces` 以及新建的 `label-probe-fresh` 上都是退出码 5、stderr `拒绝访问。`。这些目录的 DACL 里，`BUILTIN\Administrators` 与 `SYSTEM` 是完全控制，`Authenticated Users` 是修改；当前未提升令牌不在可写 DACL 的 Administrators 里。

`C:\Users\Admin\AppData\Local\Temp\mo-label-probe` 上同一条 icacls 退出码 0。该目录继承了 `LAPTOP-3FP6QM91\Admin:(I)(OI)(CI)(F)`。`self_probe()` 用的是 `tempfile`（落在这个 Temp 上），所以后端报告 `available: true`，真正的复现工作区在 D: 上却打不上标签。

### 3.2 能打标签的临时工作区（同一条沙箱路径）

`MO_VERIFY_WS=C:\Users\Admin\AppData\Local\Temp\mo-verify-item3`。脚本退出码 0。

命令 1 stdout：

```text
TEMP=C:\Users\Admin\AppData\Local\Temp\mo-verify-item3\.cache\tmp
TMP=C:\Users\Admin\AppData\Local\Temp\mo-verify-item3\.cache\tmp
UV_CACHE_DIR=C:\Users\Admin\AppData\Local\Temp\mo-verify-item3\.cache\uv
UV_PYTHON_INSTALL_DIR=C:\Users\Admin\AppData\Local\Temp\mo-verify-item3\.cache\uv-python
TEMP_FILE_OK
```

退出码 0，`outcome=ok`，stderr 空。`.cache\tmp\x.txt` 存在。

命令 2 `uv venv .venv -p 3.11`，退出码 0，`outcome=ok`，stdout 空。stderr：

```text
Using CPython 3.11.15 interpreter at: C:\Users\Admin\AppData\Roaming\uv\python\cpython-3.11-windows-x86_64-none\python.exe
Creating virtual environment at: .venv
Activate with: .venv\Scripts\activate
```

没有下载 Python。`EGRESS_ALLOWED []`。`.venv\Scripts\python.exe` 存在。

命令 3 `uv pip install numpy`，退出码 0，`outcome=ok`。stderr：

```text
Resolved 1 package in 1.35s
Downloading numpy (12.0MiB)
 Downloaded numpy
Prepared 1 package in 2.98s
Installed 1 package in 698ms
 + numpy==2.4.6
```

`EGRESS_ALLOWED ["pypi.org", "files.pythonhosted.org"]`，`EGRESS_DENIED []`，`APPROVAL_COUNT 0`。`.cache\uv` 有 1075 个文件。没有出现网络放行卡。`releases.astral.sh` 这次没有被访问，因为 3.11 已经装在本机。

## 4. `echo a && echo b`

Agent（运行 `0cae141f11f2`）确实调用了 `bash`，参数 `{"command": "echo a && echo b", "timeout_s": 30}`。结果是 `INFRA_BROKEN`，没有 `a` / `b`。当时前面的 bash 已经把基础设施失败计数打满，这条命令没有启动进程。

同一条 `bash_handler`，工作区改到 `C:\Users\Admin\AppData\Local\Temp\mo-verify-item4`（能打标签）。脚本退出码 0。

```text
SHELL ShellSpec(kind='powershell', argv_prefix=('C:\\windows\\System32\\WindowsPowerShell\\v1.0\\powershell.EXE', ...))
REWRITTEN echo a; if ($?) { echo b }
```

stdout：

```text
a
b
```

`exit_code=0`，`outcome=ok`，`stderr=""`，`backend=windows-restricted`。PowerShell 5.1 下 `&&` 被改写成了 `; if ($?) { ... }`，两条都打出来了。

## 5. 重复失败与左侧步骤

验证运行 `0cae141f11f2`（micrograd，说明里要求把 `uv venv .venv -p 3.99` 原样调用三次）。时间线里该命令出现 3 次。三次工具结果都是 `INFRA_BROKEN`，消息里带有上一次的 `mo-lowbox: cannot label ... low-integrity`，但错误码不是 `REPEATED_CALL`。保存的运行 JSON 里搜不到 `REPEATED_CALL`。

原因：前两次 bash 已经在进程启动前失败，内核在 `_infra >= 2` 时对后续所有 `effect=exec` 的工具直接返回 `INFRA_BROKEN`，不会进入 `run_and_verify` 的处理函数。复现服务的 `REPEATED_CALL` 包在那个处理函数上，所以这次没有被调用。左侧 `steps` 长度为 0，没有错误行，也没有「×2」。

页面 `http://localhost:5173/repro/0cae141f11f2`（Playwright 读 `data-state`）：

| 阶段 | data-state |
|---|---|
| 接收 | done |
| 读仓库定计划 | done |
| 探测环境 | skipped |
| 装环境 | warn |
| 冒烟 / 实验 / 对照 / 报告 | todo |

装环境是黄 ⚠，不是绿 ✓。`[data-testid=repro-step-repeat]` 与 `[data-testid=repro-step-error]` 都是空的。

干净的 micrograd `1b1cbec7ab4b` 上，两条相同的 `run_and_verify`（`python -c "print('ok')"`）记成了步骤，页面「读仓库定计划」为 `failed`（红 ×），步骤文案含 `×2` 和 `SANDBOX_RUNNER_FAILED: ... cannot label ... low-integrity`。这证明折叠和红 × 的界面在「步骤真的写出来」时是生效的。第 3 次相同意图的调用仍然是 `INFRA_BROKEN`，不是 `REPEATED_CALL`。

pygcn `8f0cfcd72232` 的装环境是红 ×，两条步骤命令不同（`uv venv .venv -p 3.11` 与 `echo hello`），所以没有折叠。两条都显示了 `SANDBOX_RUNNER_FAILED` 原因。

## 6. 超时与残留进程

### 6.1 配置的工作区

`MO_VERIFY_WS` 未改，工作区 `D:\MyProject\MO\runtime\kernel-workspaces\verify-item6`。脚本在补上 `PYTHONPATH` 后退出码 0。结果：

```text
ELAPSED 1.191
ExecResult(exit_code=125, stdout='', stderr='mo-lowbox: cannot label D:\\MyProject\\MO\\runtime\\kernel-workspaces\\verify-item6 low-integrity\n', outcome='runner_failure', detail='mo-lowbox: cannot label D:\\MyProject\\MO\\runtime\\kernel-workspaces\\verify-item6 low-integrity', enforcement='partial', backend='windows-restricted', mode='workspace-write')
```

`BORN_DURING` 与 `LEFTOVER_BORN` 都是空。没有 sleep 子进程，因为进程没启动。这不是 5 秒超时。

第一次没设 `PYTHONPATH` 时脚本退出码 1，stderr：

```text
ModuleNotFoundError: No module named 'mo_api'
```

那次没有跑到沙箱。

### 6.2 能打标签的临时工作区

第一次（与第 3 项并行，PID 快照被别的 python 污染）：`ELAPSED 5.983`，`exit_code=124`，`stderr='timed out after 5s'`，`outcome='timeout'`。

干净重跑，工作区 `C:\Users\Admin\AppData\Local\Temp\mo-verify-item6b`，只统计命令行含 `sleep` 的 python。退出码 0。

```text
===== SLEEPERS before exit=0 =====

ELAPSED 10.252
ExecResult(exit_code=124, stdout='', stderr='timed out after 5s', outcome='timeout', detail=None, enforcement='partial', backend='windows-restricted', mode='workspace-write')
===== SLEEPERS after exit=0 =====
```

超时文案是 5 秒。墙钟 10.252 秒，多出来的时间在受限进程启动和 `taskkill` 之后的等待里。超时之后没有命令行含 `sleep` 的 python。uvicorn 自己的 python 还在，那不是这次 sleep 的子进程。

## 7. 端到端

三次运行都没有实验指标（`comparison` 为 null）。没有同一条命令的实际执行次数大于 3。时间线里「调用了 3 次」的命令，多出来的那次是 `INFRA_BROKEN`，没有启动进程。

### pygcn `8f0cfcd72232`

页面 `http://localhost:5173/repro/8f0cfcd72232`。

| 阶段 | 界面 | 说明 |
|---|---|---|
| 接收 | done | |
| 读仓库定计划 | done（绿） | glob/read 成功；bash 失败但没记成步骤 |
| 探测环境 | done | `env_probe`：Windows 11，shell=powershell，GPU 无，uv 有 |
| 装环境 | failed（红） | 两条步骤都失败 |
| 冒烟 / 实验 / 对照 / 报告 | todo | 没进入 |

- status `done`，stage `setup`，visited `intake, plan, probe, setup`
- verdict `blocked` / 受阻，stop `final`，error null
- rounds 4，active_s 56.2，cost ¥0.0692（$0.009609），23 次请求，缓存命中率 0.958
- 步骤：`uv venv .venv -p 3.11` 与 `echo hello`，都是 `outcome=SANDBOX_RUNNER_FAILED`，`exit_code=null`，tail 为 `cannot label D:\MyProject\MO\runtime\kernel-workspaces\repro-078fd0ac7354 low-integrity`
- 时间线命令次数：`echo hello` 3，`uv venv .venv -p 3.11` 2，其余各 1。没有大于 3 的。
- 回答过三张沙箱卡（验证脚本选了「已修复 / 再试 / 继续尝试」）。Agent 重试后仍是同一条标签错误，然后出了受阻报告。没有数值指标。

### micrograd 正式复现 `1b1cbec7ab4b`

`POST /repro/runs`，`https://github.com/karpathy/micrograd`，说明仅为「无 GPU，按 README 用 CPU」。页面 `http://localhost:5173/repro/1b1cbec7ab4b`。

| 阶段 | 界面 |
|---|---|
| 接收 | done |
| 读仓库定计划 | failed（红），步骤「×2」，错误原因为 `SANDBOX_RUNNER_FAILED: ... repro-34a0944af05a low-integrity` |
| 探测环境 | done（绿） |
| 装环境及之后 | todo |

- status `done`，stage `probe`，visited `intake, plan, probe`
- verdict `blocked` / 受阻，stop `final`，error null
- rounds 3，active_s 36.5，cost ¥0.0514，17 次请求，缓存命中率 0.9477
- 两条步骤都是 `python -c "print('ok')"`，purpose 不同，命令相同，所以折叠成 ×2
- 时间线里该命令出现 3 次；没有命令出现 4 次或更多
- 没有 accuracy / loss 一类指标。报告写明 README 期望值（g.data=24.7041 等）一个都没跑到

探测环境在命令全部失败的情况下仍是绿 ✓。它不是命令阶段，又没有自己的失败步骤，运行结束时当前阶段被标成 done。

### 带验证说明的 micrograd `0cae141f11f2`

这不是一份干净的 README 复现，说明文字要求按固定命令走到 `repro_report(blocked)`。结果仍然是沙箱标签失败，不是 3.99 这个 Python 版本不存在。

- verdict `blocked`，stage `setup`，装环境界面为 warn（黄 ⚠）
- rounds 1，active_s 32.0，cost ¥0.0456
- steps 0
- `uv venv .venv -p 3.99` 在时间线里 3 次，全部 `INFRA_BROKEN`
- 无指标

## 分类问题

### 沙箱：低完整性标签在复现工作区上被拒绝

现象：凡是 `workspace-write` 的命令，在 `MO_KERNEL_WORKSPACE_ROOT`（D: 上的 `runtime\kernel-workspaces`）里都走不到用户命令。stderr 固定为：

```text
mo-lowbox: cannot label <工作区绝对路径> low-integrity
```

`win_launch.py` 的 `_label` 只看 `icacls /setintegritylevel` 的退出码，不把 icacls 的 stderr 附上去。本机 icacls 的 stderr 是 `拒绝访问。`，退出码 5。

原因（本机观测，不是改过的代码）：未提升的 Medium 令牌里 Administrators 只用于拒绝。D:\MyProject 上用户没有完全控制，只有 Authenticated Users 的修改权限，改不了强制标签。`%TEMP%` 上用户有完全控制，icacls 退出码 0。`WindowsRestrictedBackend.available()` 的自检在 Temp 里打标签，所以自检通过，真正的工作区随后失败。

`self_probe` 因此报 `{'backend': 'windows-restricted', 'available': True, ...}`，和真实复现命令的结果相反。

### 重复调用防护被 INFRA_BROKEN 挡住

连续两次命令在进程启动前失败之后，内核不再调用工具函数，直接回 `INFRA_BROKEN`。复现侧要等处理函数运行才会计次并在第 3 次抛 `REPEATED_CALL`。这次三次相同的 `uv venv .venv -p 3.99` 都停在 `INFRA_BROKEN`，左侧没有步骤，也就没有「×2」。

`INFRA_BROKEN` 的消息里夹了上一句 `SANDBOX_RUNNER_FAILED`，路径中的十六进制字符被写成了 `#`（例如 `repro-#fd#ac#`）。

### 界面

- 失败步骤如果真的写入了，会显示错误原因；连续相同命令会折叠成「×2」；该阶段是红 ×。micrograd `1b1cbec7ab4b` 的「读仓库定计划」就是这样。
- 命令阶段一个步骤都没有、运行却结束了，阶段是黄 ⚠ 而不是绿 ✓。验证运行的「装环境」是这样。
- bash 失败不记步骤。pygcn 的「读仓库定计划」里 shell 全失败，阶段仍是绿 ✓。
- 停在「探测环境」且该阶段没有失败步骤时，探测环境是绿 ✓，即使整个运行是受阻。`1b1cbec7ab4b` 是这样。

### uvicorn --reload 会盯上工作区

启动日志：

```text
WARNING:  WatchFiles detected changes in 'runtime\kernel-workspaces\repro-078fd0ac7354\pygcn\__init__.py', ... 'runtime\kernel-workspaces\repro-bcb5da80bf1c\micrograd\engine.py', ... Reloading...
```

这次没有出现第二次 `Application startup complete`，服务器进程 5540 一直在应答，三次运行都在同一个进程里收完。reload 警告已经打出。若重载真的换成新进程，内存里的复现运行会变成只读的 stale，端到端会在克隆刚写完文件时被掐断。

### 网络与缓存（仅在进程真的启动之后）

能打标签时，`UV_CACHE_DIR` 与 `TEMP`/`TMP` 落在工作区 `.cache\uv` 和 `.cache\tmp`。`uv pip install numpy` 只访问了已在白名单里的 `pypi.org` 和 `files.pythonhosted.org`，没有放行卡。本机已有 CPython 3.11.15，这次没有走到 `releases.astral.sh`，所以「下载 Python 时是否只出现一张卡」没有被触发。

### 超时

进程能启动时，`timeout_s=5` 的结果是退出码 124、`timed out after 5s`，sleep 进程不残留。墙钟可以到约 10 秒。进程不能启动时（D: 工作区）不会进入这段逻辑。

### 已不再出现的旧问题

`NotImplementedError`（uvicorn `--reload` 的 Selector 循环不能 `create_subprocess_exec`）在这次的工具结果、运行 JSON 和三个页面正文里都没有出现。第 2 项在显式 `SelectorEventLoop` 上 `outcome=ok`。

## 本次运行索引

| 运行 | 仓库 | 页面 |
|---|---|---|
| `8f0cfcd72232` | pygcn | http://localhost:5173/repro/8f0cfcd72232 |
| `1b1cbec7ab4b` | micrograd（正式复现说明） | http://localhost:5173/repro/1b1cbec7ab4b |
| `0cae141f11f2` | micrograd（固定命令验证说明） | http://localhost:5173/repro/0cae141f11f2 |
