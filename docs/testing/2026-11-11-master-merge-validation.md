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

最终提交前 testmon：**188 passed、1 个依赖弃用警告，278.06 秒**；显式排除上述两项已知 Windows 限制。原始 XML、日志和差异快照位于本机忽略目录 `output/product-audit-2026-11-11/regression/`。各次套件有重叠，不累计为独立用例数。最终 `git diff --cached --check` 通过。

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
