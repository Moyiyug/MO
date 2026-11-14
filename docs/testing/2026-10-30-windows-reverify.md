# Windows 11 只读复测 · 第 2 轮（2026-10-30）

分支 `feature/agent-kernel`。`git pull --ff-only` 退出码 0，`Updating b966510..7508809`，Fast-forward。HEAD：

```text
750880953d5385be6548a8ca357f66f543918f59
7508809 docs: Windows audit round 2 + read-only retest2 prompt
```

只读验证：没有改产品代码，没有改 `.env`，没有提交，没有 push。机器：Windows 11，Windows PowerShell 5.1，无 pwsh，无 NVIDIA GPU，已装 uv。账户是未提升的管理员（Medium）。

后端（仍在跑）：

```text
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --reload-dir apps/api/mo_api --host 127.0.0.1 --port 8000 --app-dir apps/api
```

启动日志：`Will watch for changes in these directories: ['D:\\MyProject\\MO\\apps\\api\\mo_api']`，`Uvicorn running on http://127.0.0.1:8000`，`Started reloader process [32844] using WatchFiles`，`Started server process [19136]`，`Application startup complete.`

前端：`apps/web` 下 `npm.cmd run dev`，`http://localhost:5173/`。

## 验证表

| 验证项 | 通过/失败 | 证据 |
|---|---|---|
| 0. effective 为 `%LOCALAPPDATA%\MO\kernel-workspaces`，fallback=true，note 含「拒绝访问」，复现首页显示该提示 | 通过 | GET 200。effective `C:\Users\Admin\AppData\Local\MO\kernel-workspaces`，fallback true。首页 `[data-testid=repro-root-note]` 与 note 原文一致，含「拒绝访问」。 |
| 1. effective 根 `icacls /setintegritylevel` exit=0 且有 Low；configured 根 exit=5；贴出 capability_report | 通过 | effective SET exit 0，ACL 含 `Mandatory Label\Low Mandatory Level:(OI)(CI)(NW)`。configured SET exit 5，stderr `拒绝访问。`。`backend=windows-restricted`，`available=True`。 |
| 2. pygcn「读仓库定计划」里 bash 的 `ls` 成功；无 NotImplementedError、无 cannot label；克隆在 effective 根下；无重载 | 失败 | 进程已启动，克隆在 `C:\Users\Admin\AppData\Local\MO\kernel-workspaces\repro-8f7934f46e48`。没有 NotImplementedError，没有 cannot label，uvicorn 日志没有 `WatchFiles detected changes` / `Reloading`。计划阶段的 `ls -la` 退出码 1：PowerShell 把 `ls` 当成 `Get-ChildItem`，`-la` 不是合法参数。随后 `Get-ChildItem -Force` 退出码 0。 |
| 3. Agent 跑 `echo a && echo b`，输出 a 和 b | 通过 | 运行 `c39dd09946b3`。bash 退出码 0，stdout `a\nb\n`，stderr 空。 |
| 4. `uv venv .venv -p 3.99` 原样 3 次：第 3 次 `REPEATED_CALL` 并附上次报错；左侧有原因并折叠；阶段红 × 或黄 ⚠ | 通过 | 前两次退出码 1，stderr 为找不到 Python 3.99。第 3 次 `REPEATED_CALL`，消息含上次 stderr。装环境 `data-state=failed`。折叠「×2」。没有 `INFRA_BROKEN`，没有 `repro-#`。 |
| 5. bash 全失败时「读仓库定计划」为 failed；blocked 停在「探测环境」时为 warn | 未触发 | 三次运行都没有「bash 全部失败」，也没有以 blocked 停在探测环境。计划阶段和探测环境的 `data-state` 都是 `done`。 |
| 6. effective 根下 workspace-write，`sleep(999)`，`timeout_s=5` | 通过 | `exit_code=124`，`outcome=timeout`，`stderr='timed out after 5.0s'`。墙钟 5.800 s。之后命令行含 sleep 的 python 为空。 |
| 7. 端到端 pygcn 与 micrograd：阶段、verdict、指标、重复次数、是否重载 | 通过 | 两条都跑到 `stop=final`。micrograd `reproduced`，3/3 指标与 README 一致。pygcn `partially_reproduced`，日志里 accuracy=0.8340，对照表为空，跑实验阶段是红 ×。同一命令实际启动不超过 3 次。没有重载。 |

## 0. 工作区根

命令：

```text
GET http://127.0.0.1:8000/health
GET http://127.0.0.1:8000/repro/runs
```

health 退出码 0，HTTP 200，正文 `{"status":"ok","kernel":"on"}`。

`/repro/runs` HTTP 200，字段：

```json
{
  "workspace_root_configured": true,
  "workspace_root": {
    "configured": "D:/MyProject/MO/runtime/kernel-workspaces",
    "effective": "C:\\Users\\Admin\\AppData\\Local\\MO\\kernel-workspaces",
    "fallback": true,
    "note": "MO_KERNEL_WORKSPACE_ROOT=D:\\MyProject\\MO\\runtime\\kernel-workspaces 无法设置低完整性标签（icacls exit 5: D:\\MyProject\\MO\\runtime\\kernel-workspaces\\.mo-label-probe-4311ce1d: 拒绝访问。 已成功处理 0 个文件; 处理 1 个文件时失败），沙箱在那里不能写；已改用 C:\\Users\\Admin\\AppData\\Local\\MO\\kernel-workspaces（沙箱照常生效）。要用原目录，请让当前用户对它有完全控制权限。"
  }
}
```

Playwright 打开 `http://localhost:5173/repro`。`[data-testid=repro-root-note]` 的 textContent 与上面的 note 相同，页面正文含「拒绝访问」。

## 1. icacls 与 capability_report

对 effective、configured 各做一次：列出 ACL，新建 `icacls-check`，`icacls <dir> /setintegritylevel (OI)(CI)low`，再列出，然后删掉该目录。输出经 gb18030 解码。

effective `C:\Users\Admin\AppData\Local\MO\kernel-workspaces`：

`icacls` 退出码 0。stdout 含 `LAPTOP-3FP6QM91\Admin:(I)(OI)(CI)(F)`，stderr 空。

`/setintegritylevel` 退出码 0。stdout：

```text
已处理的文件: C:\Users\Admin\AppData\Local\MO\kernel-workspaces\icacls-check
已成功处理 1 个文件; 处理 0 个文件时失败
```

stderr 空。之后的 `icacls` 退出码 0，stdout 含：

```text
Mandatory Label\Low Mandatory Level:(OI)(CI)(NW)
```

configured `D:\MyProject\MO\runtime\kernel-workspaces`：

`icacls` 退出码 0。当前用户一侧是 `NT AUTHORITY\Authenticated Users:(I)(M)` 与 `(OI)(CI)(IO)(M)`，没有完全控制。

`/setintegritylevel` 退出码 5。stdout `已成功处理 0 个文件; 处理 1 个文件时失败`。stderr：

```text
D:\MyProject\MO\runtime\kernel-workspaces\icacls-check: 拒绝访问。
```

之后的 ACL 没有 Low 标签。两个 `icacls-check` 都已删除。

在 `apps/api` 下执行：

```text
.\.venv\Scripts\python.exe -c "from mo_api.kernel.sandbox.platform import capability_report as c;print(c().to_dict())"
```

退出码 0。stdout：

```text
{'os': 'windows', 'backend': 'windows-restricted', 'available': True, 'enforcement': 'partial', 'shell': 'powershell', 'landlock_abi': 0, 'notes': ['Windows restricted-token backend is best effort; reads unconfined, hard links ungoverned'], 'effective_default_mode': 'workspace-write'}
```

stderr 空。这条进程里 `MO_KERNEL_WORKSPACE_ROOT` 未设置（`load_dotenv` 只在 `main.py` 启动时调用），所以 notes 没有回退说明。服务进程的 GET 有这条说明。

## 2. pygcn 计划阶段的 ls

新建 `https://github.com/tkipf/pygcn`，运行 `1a587db90c8e`，工作区 `repro-8f7934f46e48`，在 effective 根下。

计划阶段第一条 bash 是 `ls -la`。结果：

```text
{"exit_code": 1, "outcome": "failed", "mode": "workspace-write", "enforcement": "partial", "backend": "windows-restricted", "stdout": "", "stderr": "Get-ChildItem : A parameter cannot be found that matches parameter name 'la'.\nAt line:1 char:104\n+ ... t.Encoding]::UTF8;$OutputEncoding=[System.Text.Encoding]::UTF8;ls -la\n+                                                                       ~~~\n    + CategoryInfo          : InvalidArgument: (:) [Get-ChildItem], ParameterBindingException\n    + FullyQualifiedErrorId : NamedParameterNotFound,Microsoft.PowerShell.Commands.GetChildItemCommand\n \n"}
```

下一条 `Get-ChildItem -Force | Select-Object Mode,Length,Name` 退出码 0，stdout 列出 `.git`、`data`、`pygcn`、`README.md`、`setup.py`。

运行 JSON 和页面正文都没有 `NotImplementedError`、`cannot label`。uvicorn 日志只有启动时的 `using WatchFiles`，没有 `WatchFiles detected changes`，没有 `Reloading`。

## 3 与 4. echo 和重复失败

单独的命令验证运行 `c39dd09946b3`（pygcn，说明里要求只跑这两步，然后 `repro_report` blocked）。页面 `http://localhost:5173/repro/c39dd09946b3`。

`echo a && echo b`：

```text
{"exit_code": 0, "outcome": "ok", "mode": "workspace-write", "enforcement": "partial", "backend": "windows-restricted", "stdout": "a\nb\n", "stderr": ""}
```

`uv venv .venv -p 3.99` 三次，cwd 都是 `.`。前两次：

```text
{"verified": false, "exit_code": 1, "outcome": "failed", "stderr_tail": "error: No interpreter found for Python 3.99 in managed installations, search path, or registry\n\nhint: uv embeds available Python downloads and may require an update to install new versions. Consider retrying on a newer version of uv.\n"}
```

第三次：

```text
{"ok": false, "error": {"code": "REPEATED_CALL", "message": "这条命令已用相同参数失败 2 次，再跑结果不会变。上次报错：error: No interpreter found for Python 3.99 in managed installations, search path, or registry\n\nhint: uv embeds available Python downloads and may require an update to install new versions. Consider retrying on a newer version of uv.", "retryable": false}}
```

Playwright：装环境 `data-state=failed`。`[data-testid=repro-step-repeat]` 为 ` ×2`。错误行一条是 uv 的 stderr，另一条是 `REPEATED_CALL: 这条命令已用相同参数失败 2 次……上次报错：error: No interpreter found...`。全运行 JSON 中 `INFRA_BROKEN` 0 次，`repro-#` 0 次。

## 5. 阶段颜色的两条失败路径

未触发。

| 运行 | 计划 | 探测 | 结束状态 |
|---|---|---|---|
| pygcn `1a587db90c8e` | done | done | done / partially_reproduced，停在跑实验 |
| micrograd `963e4e9edde3` | done | done | done / reproduced，停在出报告 |
| 命令验证 `c39dd09946b3` | done | done | done / blocked，停在装环境（该阶段 failed） |

## 6. 超时

工作区 `C:\Users\Admin\AppData\Local\MO\kernel-workspaces\verify-item6`，`SessionSandboxState(mode=workspace-write)`，`bash_handler` 执行 `python -c "import time; time.sleep(999)"`，`timeout_s=5`。脚本退出码 0。

```text
PAYLOAD {'exit_code': 124, 'outcome': 'timeout', 'mode': 'workspace-write', 'enforcement': 'partial', 'backend': 'windows-restricted', 'stdout': '', 'stderr': 'timed out after 5.0s'}
ELAPSED 5.800
SLEEPERS_BEFORE 0
SLEEPERS_AFTER 0
```

前后用 `Win32_Process` 过滤命令行含 `sleep` 的 `python.exe`，都是空。

## 7. 端到端

没有重载。三次运行的工作区都在 effective 根下。

### pygcn `1a587db90c8e`

`http://localhost:5173/repro/1a587db90c8e`

| 阶段 | data-state |
|---|---|
| 接收 / 读仓库定计划 / 探测环境 / 装环境 / 冒烟测试 | done |
| 跑实验 | failed |
| 对照结果 / 出报告 | todo |

status `done`，verdict `partially_reproduced`（部分复现），stage `experiment`，stop `final`，rounds 1，active 543.7 s，¥0.1382 / $0.019194，40 次请求，缓存命中 0.971。`comparison` 为 null。

冒烟 `cd pygcn; python train.py --epochs 5 --no-cuda` 退出码 0。主实验日志里有 `Test set results: loss= 0.7166 accuracy= 0.8340`，另两次同配置得到 0.8390、0.8440。页面跑实验步骤有「×4」。

同一命令：

| 命令 | 实际启动 | 之后被 REPEATED_CALL 拒绝 |
|---|---|---|
| `cd pygcn; python train.py --no-cuda 2>&1 \| Tee-Object -FilePath ..\runs\seed42.log` | 2（都是退出码 1） | 时间线里这条参数出现 5 次，步骤只记下 2 次启动 |
| `... > ..\runs\seed42.log 2>&1; ... -Tail 2` | 2（退出码 0） | 4 |
| 其余命令 | 1 | 0 |

没有一条命令的进程启动次数超过 3。

### micrograd `963e4e9edde3`

`http://localhost:5173/repro/963e4e9edde3`

八个阶段的 `data-state` 都是 `done`。页面有一处「×2」（两次失败的 `python scripts\readme_example.py`）。

status `done`，verdict `reproduced`（已复现），stage `report`，stop `final`，rounds 1，active 552.6 s，¥0.116 / $0.016117，32 次请求，缓存命中 0.9666。

对照：

| 指标 | README | 本次 | delta |
|---|---|---|---|
| g.data | 24.7041 | 24.7041 | 0 |
| a.grad | 138.8338 | 138.8338 | 0 |
| b.grad | 645.5773 | 645.5773 | 0 |

`within_tol` 3/3。`python -m pytest -q` 退出码 0，2 passed。`python -m scripts.run_demo` 在时间线里出现 3 次，没有第 4 次。没有 `REPEATED_CALL`。

计划阶段第一条是 `ls -la; echo ---; cat README.md`。整条退出码 0，是因为后面的 `echo` / `cat` 成功了。stderr 仍是 `-la` 参数错误，stdout 从 `---` 开始，没有目录列表。完整 stderr 见下一节。

## 问题

### PowerShell 5.1 的 `ls -la`

`select_shell` 选中的是 System32 的 Windows PowerShell 5.1。`ls` 是 `Get-ChildItem` 的别名，不接受 `-la`。沙箱已经把进程拉起来了，这不是标签失败。

pygcn 计划阶段完整 stderr：

```text
Get-ChildItem : A parameter cannot be found that matches parameter name 'la'.
At line:1 char:104
+ ... t.Encoding]::UTF8;$OutputEncoding=[System.Text.Encoding]::UTF8;ls -la
+                                                                       ~~~
    + CategoryInfo          : InvalidArgument: (:) [Get-ChildItem], ParameterBindingException
    + FullyQualifiedErrorId : NamedParameterNotFound,Microsoft.PowerShell.Commands.GetChildItemCommand
```

退出码 1，stdout 空。

micrograd 同一错误被 `;` 后面的命令盖住，整条退出码 0。完整 stderr：

```text
Get-ChildItem : A parameter cannot be found that matches parameter name 'la'.
At line:1 char:104
+ ... ng]::UTF8;$OutputEncoding=[System.Text.Encoding]::UTF8;ls -la; echo - ...
+                                                               ~~~
    + CategoryInfo          : InvalidArgument: (:) [Get-ChildItem], ParameterBindingException
    + FullyQualifiedErrorId : NamedParameterNotFound,Microsoft.PowerShell.Commands.GetChildItemCommand
```

### 训练其实跑通了，验证器和重复守卫把它记成失败

pygcn 主实验有两次不同的记法。

第一次用 `Tee-Object` 写 `..\runs\seed42.log`，当时 `runs` 目录还不存在。完整 stderr 的开头：

```text
out-file : Could not find a part of the path 'C:\Users\Admin\AppData\Local\MO\kernel-workspaces\repro-8f7934f46e48\runs
\seed42.log'.
At line:1 char:111
+ ... 8;cd pygcn; python train.py --no-cuda 2>&1 | Tee-Object -FilePath ..\ ...
+                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : OpenError: (:) [out-file], DirectoryNotFoundException
    + FullyQualifiedErrorId : FileOpenFailure,Microsoft.PowerShell.Commands.OutFileCommand
```

退出码 1。路径中间的换行是 PowerShell 错误信息折行，异常本身是目录不存在。

第二次同样的 `Tee-Object`，训练跑完了（`Test set results: loss= 0.7132 accuracy= 0.8390`），退出码仍是 1。stderr 末尾是 PowerShell 把 Python 的 `UserWarning` 收成了错误记录：

```text
python : C:\Users\Admin\AppData\Local\MO\kernel-workspaces\repro-8f7934f46e48\pygcn\utils.py:80: UserWarning: torch.sparse.SparseTensor(indices, values, shape, *, device=) is deprecated.  Please use torch.sparse_coo_tensor(indices, values, shape, dtype=, device=). (Triggered internally at C:\actions-runner\_work\pytorch\pytorch\torch\csrc\utils\tensor_new.cpp:670.)
At line:1 char:111
+ ... Text.Encoding]::UTF8;cd pygcn; python train.py --no-cuda 2>&1 | Tee-O ...
+                                    ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : NotSpecified: (C:\Users\Admin\...r_new.cpp:670.):String) [], RemoteException
    + FullyQualifiedErrorId : NativeCommandError

  return torch.sparse.FloatTensor(indices, values, shape)
```

改用 `>` 重定向之后，进程退出码 0，stdout 有 `exit=0` 和 `loss= 0.7166 accuracy= 0.8340`。`runs\seed42.log` 是 UTF-16（文件头 `FF FE`），正文以同一条 `python : ... UserWarning` / `NativeCommandError` 开头。验证器的正则没有通过，步骤 `verified=false`，左侧仍算失败。重复守卫把这种「退出码 0 但未验证」计成失败，第 3 次相同参数被 `REPEATED_CALL`，附的「上次报错」是成功输出：

```text
这条命令已用相同参数失败 2 次，再跑结果不会变。上次报错：exit=0
Total time elapsed: 2.4646s
Test set results: loss= 0.7166 accuracy= 0.8340
```

这条命令随后又被拒绝了 4 次，没有再启动进程。跑实验阶段因此是红 ×，并折叠成「×4」。对照和出报告保持 todo。verdict 被降成 `partially_reproduced`。

### capability_report 直跑看不到回退说明

`platform.capability_report` 会在 `resolve().note` 非空时把它放进 notes。指定的那条 `python -c` 不经过 `main.py`，进程里没有 `MO_KERNEL_WORKSPACE_ROOT`，notes 只有 best-effort 那一句。同一时刻 HTTP GET 的 note 含「拒绝访问」。

## 运行索引

| 运行 | 用途 | 工作区 | 页面 |
|---|---|---|---|
| `1a587db90c8e` | pygcn 端到端 | `repro-8f7934f46e48` | http://localhost:5173/repro/1a587db90c8e |
| `963e4e9edde3` | micrograd 端到端 | `repro-35cefec98ed4` | http://localhost:5173/repro/963e4e9edde3 |
| `c39dd09946b3` | echo 与 3.99 重复 | `repro-cb9061c2ae42` | http://localhost:5173/repro/c39dd09946b3 |

工作区根：`C:\Users\Admin\AppData\Local\MO\kernel-workspaces`。
