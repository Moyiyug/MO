# Windows 11 只读复测 · 第 3 轮（2026-10-30）

分支 `feature/agent-kernel`。`git pull --ff-only` 退出码 0，`Updating 7508809..8be80bc`，Fast-forward。HEAD：

```text
8be80bc826108cb301cc0d7305f1fe56b55de27b
8be80bc eval: pwsh dialect + cache sanity on DeepSeek flash (0% bashisms, 96.8% cache); docs: deep-dive round 2, retest3 items 6-10
```

只读验证：没有改产品代码，没有改 `.env`，没有提交，没有 push。机器：Windows 11，只有 Windows PowerShell 5.1，无 pwsh 7，无 NVIDIA GPU，已装 uv。

后端：

```text
apps/api/.venv/Scripts/python.exe -m uvicorn mo_api.main:app --reload --reload-dir apps/api/mo_api --host 127.0.0.1 --port 8000 --app-dir apps/api
```

启动日志：`Will watch for changes in these directories: ['D:\\MyProject\\MO\\apps\\api\\mo_api']`，`Started reloader process [28380] using WatchFiles`，`Started server process [19728]`，`Application startup complete.`

前端：`apps/web` 下 `npm.cmd run dev`，`http://localhost:5173/`。

pwsh 7 分支（`&&` 不改写、无 Out-File 编码设置、7.2+ PlainText）：这台机器没有 pwsh 7。未验证。

## 验证表

| 验证项 | 通过/失败 | 证据 |
|---|---|---|
| 0. `select_shell` 为 powershell 5.1.x `(5, 1)`；capability_report notes 含工作区回退 | 通过 | `powershell 5.1.26100.9711 (5, 1)`。notes 第一条是 D: 根 `icacls exit 5: …拒绝访问`，并写明改用 `%LOCALAPPDATA%\MO\kernel-workspaces`。 |
| 1. 警告命令 exit 0 且 verified；`sys.exit(3)` 的 exit_code=3 | 通过 | 运行 `0902ac9fda7a`。第一条 `exit_code=0`，`verified=true`，`outcome=ok`。第二条 `exit_code=3`，`verified=true`。stderr 仍有 NativeCommandError 包装。 |
| 2. `redir.txt` 以 EF BB BF 开头；`tee.txt` 在 5.1 下为 FF FE；read 两者都是正常文字；目录自动创建 | 失败 | `runs/enc` 自动创建，note 含「已自动创建：runs/enc」。read 得到 `accuracy= 0.8340` 和 `x`。`redir.txt` 以 `EF BB BF` 开头。`tee.txt` 也是 `EF BB BF`，不是 `FF FE`。 |
| 3. `ls -la` 成功并列出隐藏文件，返回里有改写说明 | 通过 | pwsh 退出码 0。stdout 含 `.git`、`.gitignore`。`rewrites` 为 `` `ls -la` → `Get-ChildItem -Force` ``。 |
| 4. pygcn verdict=reproduced，对比表有 accuracy，无 REPEATED_CALL | 通过 | 运行 `b1e640872826`。verdict `reproduced`。accuracy paper 0.815、实测 0.809、within_tol true。`REPEATED_CALL` 0 次。exit 0 未验证时出现「修正 expect」。 |
| 5. micrograd 跑通一个小测试 | 通过 | 运行 `134ae2138e7f`。README 示例 exit 0，输出 24.7041 / 138.8338 / 645.5773。`python -m pytest -q` exit 0。verdict `partially_reproduced`（notebook 按说明未跑）。 |
| 6. 复现首页和详情页是 Google 风格，工具行有 ✓/✗ | 通过 | 首页底色 `rgb(240, 243, 249)`，`--m3-primary` 为 `#2F4FD0`。详情页成功行是对勾路径 `M20 6 9 17l-5-5`，失败行是叉。截图见 `.playwright-mcp/reverify3-home.png` 与 `reverify3-run-calls.png`。 |

## 0. 版本与 capability

在 `apps/api` 下：

```text
.\.venv\Scripts\python.exe -c "from mo_api.kernel.sandbox.platform import select_shell as s;x=s('windows');print(x.kind,x.version,x.ps_major_minor)"
```

退出码 0。stdout：

```text
powershell 5.1.26100.9711 (5, 1)
```

stderr 空。

```text
.\.venv\Scripts\python.exe -c "from mo_api.kernel.sandbox.platform import capability_report as c;print(c().to_dict())"
```

退出码 0。stdout：

```text
{'os': 'windows', 'backend': 'windows-restricted', 'available': True, 'enforcement': 'partial', 'shell': 'powershell', 'landlock_abi': 0, 'notes': ['MO_KERNEL_WORKSPACE_ROOT=D:\\MyProject\\MO\\runtime\\kernel-workspaces 无法设置低完整性标签（icacls exit 5: D:\\MyProject\\MO\\runtime\\kernel-workspaces\\.mo-label-probe-6b3ea3e5: 拒绝访问。 已成功处理 0 个文件; 处理 1 个文件时失败），沙箱在那里不能写；已改用 C:\\Users\\Admin\\AppData\\Local\\MO\\kernel-workspaces（沙箱照常生效）。要用原目录，请让当前用户对它有完全控制权限。', 'Windows restricted-token backend is best effort; reads unconfined, hard links ungoverned'], 'effective_default_mode': 'workspace-write'}
```

stderr 空。这条进程没有事先设置环境变量，回退说明来自仓库 `.env` 里的 `MO_KERNEL_WORKSPACE_ROOT`。

## 1. 退出码

Agent 运行 `0902ac9fda7a`（说明要求逐字执行，然后 `repro_report` diagnosed）。

`run_and_verify`：`python -c "import warnings,sys;warnings.warn('w');print('ok')" 2>&1`

```text
{"verified": true, "checks": {"exit_code": true}, "exit_code": 0, "outcome": "ok", "metrics": {}, "stdout_tail": "ok\n", "stderr_tail": "python : <string>:1: UserWarning: w\nAt line:1 char:391\n+ ... TCODE=$null;python -c \"import warnings,sys;warnings.warn('w');print(' ...\n+                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~\n    + CategoryInfo          : NotSpecified: (<string>:1: UserWarning: w:String) [], RemoteException\n    + FullyQualifiedErrorId : NativeCommandError\n \n"}
```

`run_and_verify`：`python -c "import sys;sys.exit(3)"`，expect.exit_code=3

```text
{"verified": true, "checks": {"exit_code": true}, "exit_code": 3, "outcome": "failed", "metrics": {}, "stdout_tail": "", "stderr_tail": ""}
```

## 2. 编码

同一运行里的命令：

```text
python -c "print('accuracy= 0.8340')" 2>&1 | Tee-Object -FilePath runs\enc\tee.txt; python -c "print('x')" > runs\enc\redir.txt
```

```text
{"verified": true, "checks": {"exit_code": true}, "exit_code": 0, "outcome": "ok", "stdout_tail": "accuracy= 0.8340\n", "stderr_tail": "", "notes": ["重定向目标目录不存在，已自动创建：runs/enc"]}
```

read `runs/enc/tee.txt` 正文：`accuracy= 0.8340`。read `runs/enc/redir.txt` 正文：`x`。没有 NUL，没有乱码。

工作区 `C:\Users\Admin\AppData\Local\MO\kernel-workspaces\repro-3adfd96600ce`。PowerShell：

```text
Format-Hex runs\enc\redir.txt | Select-Object -First 1
Format-Hex runs\enc\tee.txt | Select-Object -First 1
```

整段脚本退出码 0。`Format-Hex` 是 cmdlet，`$LASTEXITCODE` 为空。

redir.txt：

```text
00000000   EF BB BF 78 0D 0A                                ???x..
```

tee.txt：

```text
00000000   EF BB BF 61 63 63 75 72 61 63 79 3D 20 30 2E 38  ???accuracy= 0.8
```

`78 0D 0A` 是 `x\r\n`。`61 63…` 是 `accuracy= 0.8`。两者都以 UTF-8 BOM `EF BB BF` 开头。

## 3. ls -la

工具名是 `pwsh`，参数 `{"command": "ls -la", "description": "原样执行 ls -la"}`。

退出码 0，`outcome=ok`。stdout 目录为 `repro-3adfd96600ce`，含 `.cache`、`.git`（Mode `d--h--`）、`.mo`、`.gitignore`、`data`、`pygcn`、`runs`。

```text
rewrites ['`ls -la` → `Get-ChildItem -Force`']
note PowerShell 5.1.26100.9711: 已自动改写 `ls -la` → `Get-ChildItem -Force`
```

## 4. pygcn

`POST /repro/runs`，仓库 `https://github.com/tkipf/pygcn`。运行 `b1e640872826`，驱动退出码 0。

status `done`，verdict `reproduced`（已复现），stage `report`，stop `final`，active 824.4 s，¥0.105 / $0.014578。JSON 里 `REPEATED_CALL` 出现 0 次。

对比表：

```json
{"rows": [{"metric": "accuracy", "paper": 0.815, "ours": 0.809, "setting": "Cora, 200 epochs, seed 42, CPU, 默认超参", "delta": -0.006, "rel_delta": -0.0074, "tolerance": 0.04, "within_tol": true}], "within_tol": 1, "compared": 1, "summary": "1/1 项在容差内"}
```

正式实验 stdout 含 `Test set results: loss= 0.7754 accuracy= 0.8090`，该步 `exit_code=0`，`verified=true`。

冒烟有一次 exit 0 但 `verified=false`（regex 没过，metrics 抓到 accuracy 0.309）。同一条工具结果里：

```text
"unverified_success": true, "notes": ["命令本身成功（exit 0），没通过的是验证条件 ['regex']：不要原样重跑。看 stdout_tail 里真实的输出格式，修正 expect.regex / expect.metrics / expect.files 后再验证（例如 `Test set results: loss= 0.7166 accuracy= 0.8340` 用 metrics=['accuracy']）；日志若在文件里，用 read 读（UTF-16/BOM 会自动解码）"]
```

随后改了 expect，5 epoch 与 200 epoch 都 `verified=true`。页面 `http://localhost:5173/repro/b1e640872826`。

## 5. micrograd

`https://github.com/karpathy/micrograd`，运行 `134ae2138e7f`，驱动退出码 0。

status `done`，verdict `partially_reproduced`（部分复现），stage `report`，stop `final`，active 765.4 s，¥0.0841 / $0.011685。

`python -c "exec(open('.mo/readme_example.py').read())"`：

```text
{"verified": true, "checks": {"exit_code": true, "regex": true}, "exit_code": 0, "outcome": "ok", "stdout_tail": "24.7041\n138.8338\n645.5773\n", "stderr_tail": ""}
```

`python -m pytest -q`：`exit_code=0`，`verified=true`，stdout 含 `2 passed`。对比表 3/3：g.data 24.7041、a.grad 138.8338、b.grad 645.5773，delta 都是 0。

前面两次 `python .mo\readme_example.py` 退出码 1：

```text
ModuleNotFoundError: No module named 'micrograd'
```

脚本放在 `.mo\` 下，`sys.path[0]` 不含仓库根。换成在仓库根 `exec` 之后通过。verdict 是部分复现，因为说明里要求不跑 notebook。页面 `http://localhost:5173/repro/134ae2138e7f`。

## 6. 界面

Playwright 打开 `http://localhost:5173/repro`。`document.body` 背景 `rgb(240, 243, 249)`，`--m3-primary` 为 `#2F4FD0`。页面是浅底、圆角卡片、左侧图标导航、钴蓝主按钮。首页有工作区回退提示和「修复原目录权限…」。截图 `.playwright-mcp/reverify3-home.png`。

详情页 `http://localhost:5173/repro/0902ac9fda7a`。工具行在 `.repro-call`。成功行 `.mo-sr-only` 为「已完成」，图标路径 `M20 6 9 17l-5-5`（对勾）。`sys.exit(3)` 那一行 `data-outcome=failed`，`.mo-sr-only` 为「失败」，图标是两条线的叉。展开后截图 `.playwright-mcp/reverify3-run-calls.png` 里，成功行是绿色对勾，`sys.exit(3)` 那一行是红色叉。这条调用的 `verified` 仍是 true，红叉跟的是 `outcome=failed`，不是验证失败。

## 问题

### Tee-Object 写出了 UTF-8 BOM

5.1 的预期是 `tee.txt` 以 `FF FE` 开头。这次磁盘上的文件头是 `EF BB BF 61 63 63 75 72 61 63 79`，和 `>` 重定向一样。`redir.txt` 符合预期。read 工具两边都读出了正常文字。prelude 把 `Out-File:Encoding` 设成了 `utf8`；这台 5.1.26100.9711 上 `Tee-Object` 跟着写成了带 BOM 的 UTF-8。代码注释仍写 Tee-Object 在 5.1 无法改编码、始终是 UTF-16LE。

### 警告不再改退出码，stderr 仍是错误记录

`warnings.warn` 的进程退出码是 0，`verified=true`。stderr 仍是：

```text
python : <string>:1: UserWarning: w
At line:1 char:391
+ ... TCODE=$null;python -c "import warnings,sys;warnings.warn('w');print(' ...
    + CategoryInfo          : NotSpecified: (<string>:1: UserWarning: w:String) [], RemoteException
    + FullyQualifiedErrorId : NativeCommandError
```

### 验证通过的非零退出码在界面上是红叉

`sys.exit(3)` 的 expect 就是 3，`verified=true`，`outcome=failed`。工具行图标是红叉，屏幕阅读文字是「失败」。

## 运行索引

| 运行 | 用途 | 页面 |
|---|---|---|
| `0902ac9fda7a` | 退出码、编码、ls | http://localhost:5173/repro/0902ac9fda7a |
| `b1e640872826` | pygcn | http://localhost:5173/repro/b1e640872826 |
| `134ae2138e7f` | micrograd | http://localhost:5173/repro/134ae2138e7f |
