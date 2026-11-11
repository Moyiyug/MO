# 2026-11-11 合并验收记录

用户明确要求把上一轮任务合并到 master，并进行真实功能体验。本次未推送远端。对应 R-001～R-004、F-007、F-009；保留无关的用户文档。

## 合并前修正

- bwrap/Docker 接收独立执行目录，子目录目标不会回到仓库根目录运行，授权范围仍是原工作区。
- 复现同一轮的提醒、收尾和模型异常恢复共用次数、费用估算与时间额度。费用依据响应 usage 记账，不能保证单次响应不跨过估算停线。
- 当前进程的列表投影保留验证目标及范围，与历史列表一致。
- 记忆状态组件与 Hook 分开导出，消除当前前端 lint 错误，不改变交互行为。
- lens 评测夹具规定 LF 换行；恢复与原 manifest 相符的字节，不修改预期 hash 或答案。
- slot 报告离线重放直接隔离 notebook embedder。此前仅隔离 load_paper_embedder，遗漏了 targeted rewrite 的直接下载路径。

前三项经过先失败、再通过的定向用例检查，并由独立只读审查复核通过。后续未修改学习或报告提示词来迎合真实体验样本。

## 本次实际结果

首次全量（含 slow、不含 live_model）在修正收尾前启动，结果为 **3828 passed、9 skipped、4 个断言失败、1 个工作进程中断**，耗时 2775.98 秒。不能称全绿。

- 两个断言失败是已记录的 Windows 限制：POSIX 0600 文件模式与 os.setpriority。
- 两个 lens 夹具失败由 CRLF 造成；LF 内容与既有 hash 一致，后续定向套件已通过。
- 一个 slot 报告用例卡在 HTTP 下载 ONNX 模型。单独运行、30 秒堆栈采样确认调用链为 `report_targeted.pool_vectors → notebook_paper.embedder → download_model → httpx`。终止该工作进程后全量收尾；这项中断没有算通过。隔离后整个 slot 文件 **8 passed / 12.27 秒**。
- 修正后的 kernel、repro 和 lens 定向套件：**380 passed、9 skipped**。跳过项为本机不提供的 bwrap 等能力。
- 前端：契约 **54 passed**；单元 **161 个文件、920 passed**；修正组件导出后 lint/build 通过，会话页面关联用例 **37 passed**。

功能提交 `39f09fb` 前 testmon：**188 passed、1 个依赖弃用警告，278.06 秒**；显式排除上述两项已知 Windows 限制。原始 XML、日志和差异快照位于本机忽略目录 `output/product-audit-2026-11-11/regression/`。各次套件有重叠，不累计为独立用例数。该次 `git diff --cached --check` 通过。

## 实际命令与环境

均在仓库根目录运行；Python 3.13.7。设置 `PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`，数据库、runtime 和 checkpoint 指向本次忽略目录。后续离线复测额外使用 `MO_PAPER_SEMANTIC=0`，防止离线用例触发下载。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -ra -m 'not live_model' --testmon --testmon-noselect -n 4 --junitxml=output/product-audit-2026-11-11/regression/full.xml
apps/api/.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/kernel apps/api/mo_api/tests/unit/repro apps/api/mo_api/tests/unit/test_lens_eval_quality.py
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_slot_pipeline.py --junitxml=output/product-audit-2026-11-11/regression/slot-fixed.xml
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -q -ra --testmon --testmon-forceselect -m 'not live_model' -n 2 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --junitxml=output/product-audit-2026-11-11/regression/commit.xml
```

前端在 `apps/web` 运行 `npm.cmd run test:contracts`、`npm.cmd run test:unit`、`npm.cmd run lint`、`npm.cmd run build`；组件导出修正后重跑 lint/build，以及 `npm.cmd run test:unit -- --maxWorkers=2 src/features/agent/AgentConversationView.test.tsx`。精确运行日志保存在上面的 regression 目录。

## 尚未因此消除的风险

真实产品的首次语义模型下载仍可能等待较久。本次只修离线测试隔离，没有把下载逻辑改成后台任务或增加总时长限制。后续体验复用本机已有模型缓存，并明确记录这一准备条件。Linux/Docker 的目录传递经过命令构造测试，未在当前 Windows 主机上实际启动这两种运行环境。

## 最终合并与回归：3c1384f

本地 master 还与已记录的 origin/master 分叉：后者有 `cecc949`、`201eafb`、`798defa` 三条既有 Windows 修正。真实模型体验完成后合并这三条提交，最终代码提交为 `3c1384f81223bdd86b706c3761cdf6d2359edbc6`，未推送。

- 保留 NativeCommandError 文本清理，以及子目录脚本的工作区 PYTHONPATH；Landlock 启动器同时保留 `-I`，不让工作区路径影响隔离前的启动器导入。
- 两处冲突保留本轮的目标证据与显示逻辑。明确预期非零退出时，`verified=True` 和原始 `outcome=failed` 可以共存；前端按 verified 显示验证结果。适配远端新增用例的旧存储替身和断言，没有削弱目标检查。
- 独立只读审查复核通过，未解决冲突为空，暂存差异检查通过。

最终快速层 **3805 passed、9 skipped、5 warnings，1620.93秒**。9项跳过来自 Windows 缺少 bwrap、Linux/macOS 专属能力及符号链接权限；5条警告为 langchain-community 和 SQLite datetime adapter 弃用提示。两项已知 Windows 平台断言显式排除。此前启动的串行 kernel/repro 定向运行中止，改由更广的快速层覆盖；该次中止不记为通过。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts= -o faulthandler_timeout=60 -q -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --junitxml=output/product-audit-2026-11-11/regression/merge-fast.xml
```

仍设 UTF-8、不写字节码和 `MO_PAPER_SEMANTIC=0`；runtime、数据库与两个 checkpoint 分别指向本次 `regression/merge-fast-*` 隔离路径。原始输出为 `regression/merge-fast.log`。前端在 `apps/web` 运行 `npm.cmd run test:unit -- --maxWorkers=2 src/features/repro/reproView.test.ts`，**15 passed**；生产前端冲突保留原实现，未以此声称另跑了一次全套前端检查。

在同一合并代码上重启隔离 API 后，复现运行 `137aca079593` 的终态、验收目标、报告与当前列表保持一致；逐项读取日志，内容与记录的 SHA-256 一致，历史为只读，没有新增模型调用。真实模型体验以 `39f09fb` 为基准，完整发现见[体验与实验报告](../research/2026-11-11-MO-合并后真实体验与kNN实验报告.md)，没有重跑整套模型旅程。
