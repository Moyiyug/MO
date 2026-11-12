# 实验可靠性与执行恢复验证记录

记录始于 2026-11-12。开发基线为本地 `6e49afe`，产品验证使用本次工作区代码。对应的本地开发计划为 `docs/plans/2026-11-12-MO-实验可靠性与执行恢复开发计划.md`。

## 本次验证范围

| 范围 | 证据 |
|---|---|
| F-018、R-002、R-003 实验条件 | 确定性检查、来源与计划绑定、开题/科研产物/复现入口及审批回归 |
| F-016、R-003 表达 | 默认 kernel 与回退路径的稳定前缀、偏好快照、引用和 Studio 实验模板用例 |
| F-017、R-001、R-004 恢复 | 过期 lease、并发恢复、旧计划版本、源快照变更与只读历史的隔离 HTTP 测试。恢复批准前后模型及仓库命令均未执行 |
| F-016、F-017 运行显示 | 1440 和 390 像素浏览器视口检查。设计冲突、独立目标验证、禁止批准均可见。测试时钟验证累计时间超过 5 秒无快照时冻结 |
| Windows 真实命令 | 原生 `windows-restricted` 执行经审批的 uv venv 创建和固定目标。另用脚本模型与安装入口替身启动并取消实际 Python 父子进程，进程在 5 秒内退出，取消状态和日志可校验 |

## 执行命令与结果

后端 pytest 使用项目已有虚拟环境。测试数据写入各自的 `runtime/` 临时目录，开启本地模型价格表与 Hugging Face 离线模式，关闭可能下载模型的语义检索。Windows 测试进程获准使用本机回环，服务未向供应商发送模型请求。最初一次测试导入 LiteLLM 时仍尝试解析其公开价格表地址，解析失败。后续命令均使用本地价格表开关。

| 命令或入口 | 结果 |
|---|---|
| `pytest -o addopts='' -q -p no:cacheprovider --basetemp runtime/experiment-cancel-approval-final apps/api/mo_api/tests/unit/kernel/test_approval_broker.py apps/api/mo_api/tests/unit/repro/test_execution_recovery.py apps/api/mo_api/tests/unit/repro/test_round_budget.py apps/api/mo_api/tests/integration/test_repro_recovery_api.py` | 30 例通过，覆盖真实父子进程、审批取消、过期租约、并发恢复、原工作区复用、源快照变化、GET 无写入及已计费失败的轮次预算 |
| `pytest -o addopts='' -q -p no:cacheprovider --basetemp runtime/experiment-policy-version-green apps/api/mo_api/tests/integration/test_repro_recovery_api.py apps/api/mo_api/tests/unit/repro/test_execution_recovery.py apps/api/mo_api/tests/unit/repro/test_round_budget.py` | 26 例通过。模拟高版本策略后，详情只读、六个运行操作拒绝、快照原样保留 |
| `pytest ... test_repro_lifecycle_api.py -k test_approved_environment_revision_runs_workspace_python` | Windows 普通 venv 与现有 uv 解释器别名两例通过。实际创建 venv、修订、批准、重启并显式运行固定目标 |
| `pytest ... test_experiment_expression.py test_prompt_cache_layout.py test_studio_practices_lens.py test_notebook_service.py kernel/test_runtime_characterization.py kernel/test_profiles.py` | 31 例通过，覆盖默认和回退路径、缓存前缀、引用、Studio 与简短回答记录 |
| `pytest ... test_experiment_eval_records.py`、`test_experiment_eval_journeys.py`、`test_repro_install_journey.py` | 28 例通过，覆盖预算、历史失败、旅程清单、原命令审批和本机安装故障注入。新增隔离来源定向复跑 4 例通过 |
| `pytest -q -ra -p no:cacheprovider ... test_experiment_eval_records.py test_experiment_eval_journeys.py test_experiment_eval_isolation.py` | 56 例通过，最后 4 例定向复测通过。审核记录包含实际绑定的命令、固定目标、来源和解释器身份，旧哈希不批准。真实硬链接输出被拒绝，原文件字节保留 |
| 实验设计与接入回归 | 139 例通过。最后的来源篡改、审批、产物修正与网关定向用例 10 例通过。网关与 recipe 回归另有 121 例通过 |
| Windows 环境、恢复策略和命令回归 | 122 例通过、1 例因本机不能创建符号链接跳过。后续 23 例覆盖权限与 venv 生命周期，最终恢复策略 10 例通过 |
| `pytest ... test_recovery_policy.py -k wheelhouse` | wheelhouse 定向 2 例通过。包含 setuptools wheel 的嵌套元数据反例 |
| 复现详情与证据回归 | 后端 50 例通过，最终接口定向复测 1 例通过，工作台相关前端 23 例通过。覆盖摘要脱敏、日志损坏后隐藏实测值、保留原始进程结果和历史报告 |
| `pytest -q -ra -p no:cacheprovider -m 'not live_model' apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py` | 当前环境可收集，28 例均通过 |
| `run_experiment_eval.py --dry-run --suite all --stage after` | 18 个内容样本，6 个封存变式，计划生成 36 份输出，`model_calls=0` |
| `npm.cmd run test:contracts` | 54 例通过 |
| `npm.cmd run test:unit` | 初版 161 个文件、925 例通过。之后重跑复现、开题和 Studio 的 6 个定向文件，41 例通过 |
| `node .\node_modules\vitest\vitest.mjs run --pool=threads --maxWorkers=2 --no-cache --reporter=default` | 最终前端 161 个文件、925 例通过，退出码 0，570.20 秒 |
| `npm.cmd run lint`、`npm.cmd run build` | 均通过。Vite 报告大于 500 kB 的构建分块 |

公开详情更新后重新运行前端契约、lint 和构建，均通过。两 worker 的单元测试复跑在未修改的欢迎页报告一次静态蓝图等待超时，单独复跑该文件的 6 例均通过。后一次受限环境复跑在进入用例前遇到 Vitest fork 临时模块重命名被拒。移到项目临时目录后 fork 仍未完成首个文件，已中止。使用线程池、同一 jsdom 配置与隔离语义，定向复跑 20 例后全套通过，日志在 `frontend-unit-threads.log`。

隔离归档 `6e49afe` 后，在同一 Windows Python 环境复测了存量断言。密钥文件权限位测试与 `os.setpriority` 测试在基线和当前代码均失败。研究 worker 的已记录用例在两者均通过，只有依赖弃用警告。两版前端 lint 均通过。

首次快速层在开发期间启动，命令如下。结果为 3,833 例通过、9 例跳过、10 例失败。其中两例是上述 Windows 存量失败，两例涉及 Windows venv 和 PowerShell 对象输出，六例涉及笔记本快照与复现证据兼容。GPT Researcher 文件随后单独验证。

```powershell
apps/api/.venv/Scripts/python.exe -m pytest -q -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py --basetemp runtime/experiment-fast-tests
```

修复后，Windows 定向复跑 6 例通过。笔记本复跑覆盖全部 6 个失败节点及原表达套件，37 例通过，保留旧会话的关注视角位置和复现证据门禁。随后在独立应用数据目录 `runtime/experiment-fast-final-app` 启动快速层复跑，排除两项已确认的 Windows 存量断言。结果为 **3,904 例通过、9 例跳过、0 例失败**，耗时 39 分 44 秒。跳过包括 Linux bwrap 和 Landlock、macOS 沙箱以及本机不允许创建符号链接的用例。完整节点见忽略目录 `fast-final.log` 和 `fast-final.xml`。版本只读、公开详情脱敏、报告字节校验和后续 wheel 检查是在该批 worker 启动后补充的，当前覆盖见定向结果。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -q -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-final --junitxml=output/experiment-reliability-2026-11-12/fast-final.xml
```

在 `.testmondata` 的隔离副本上执行 `pytest --collect-only -q --testmon --testmon-forceselect -m 'not live_model'`。收集输出显示 1,546 项入选、731 项未入选，达到仓库约定的快速层触发条件。进程输出收集结果后未退出，已中止该收集进程。此处只记录选集规模。

随后在新的应用数据目录与 testmon 数据副本上启动执行，仍排除两项已确认的 Windows 存量失败。受限环境下的 worker 卡在 Windows 异步测试的本机回环初始化，保留 `testmon-final.log` 后中止。原生权限和新数据目录复跑退出码为 0，1,589 例通过，耗时 42 分 19 秒。完整结果为 `testmon-native.log` 和 `testmon-native.xml`。后续复核补丁晚于此次收集，各项定向结果见下文。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -q --testmon --testmon-forceselect -m 'not live_model' -n 2 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-testmon-native --junitxml=output/experiment-reliability-2026-11-12/testmon-native.xml
```

使用本次已通过的 SQLite 数据复制出独立的 `testmon-reviewed.sqlite`，针对复核后的指纹 `37581b77…` 运行相同的 testmon 命令。临时测试目录改为 `runtime/experiment-testmon-reviewed`。结果为 431 例通过、1 例失败，原始日志和 JUnit 为 `testmon-reviewed.log` 和 `testmon-reviewed.xml`。失败项 `test_execution_service.py::test_start_recovers_stale_executing_task` 在 5 秒断言时仍处于执行中。失败现场显示仓库摄取完成，报告生成已在约第 4.14 秒开始。当前版和归档基线的单独复跑均通过，用例执行时间分别为 2.02 秒和 0.99 秒。证据在 `stale-exec-current.log`、`stale-execution-baseline/pytest.log` 和该批次的隔离数据库。

使用该批数据的独立副本 `testmon-reviewed-retry.sqlite`，在快速层结束后运行相同 testmon 命令。临时测试目录与结果名改用 `experiment-testmon-reviewed-retry` 和 `testmon-reviewed-retry`。只选中原失败项，1 例通过，耗时 23.57 秒。原批次仍保留 1 例失败。

后端代码指纹 `9c24cd0c…` 的快速层复跑在独立应用数据目录 `runtime/experiment-fast-frozen-app` 启动，保留相同两项 Windows 排除。结果为 3,950 例通过、9 例跳过、1 例失败。完整日志和 JUnit 为 `fast-frozen.log` 和 `fast-frozen.xml`。本轮复核补充的修复晚于该批 worker 启动，单列定向验证。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -q -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-frozen --junitxml=output/experiment-reliability-2026-11-12/fast-frozen.xml
```

快速层失败项 `test_repo_vector_store.py::test_two_repos_same_readme_stay_distinct` 报 `REPO_INDEX_DAMAGED`。当前工作区与归档基线的索引查询代码、相关测试和夹具无差异，使用同一本机环境单独运行分别用时 2.49 秒和 2.03 秒，均通过。对失败索引的逐字节副本执行 SQLite 完整性检查和相同的 Chroma 查询，两个集合均可正常读取。原始索引哈希未变，运行时被包装的底层异常未能恢复。收据为 `chroma-frozen-copy-ba2adb33/postmortem.json`。两项并行失败均保留在原批次中，未加入排除项。

后端指纹 `37581b77…` 的快速层使用新的隔离数据目录单独运行，且关闭 Chroma 遥测。结果为 3,969 例通过、9 例跳过、1 例失败。启动指纹、日志和 JUnit 为 `fast-reviewed-identity.json`、`fast-reviewed.log`、`fast-reviewed.xml`。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -q -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-reviewed --junitxml=output/experiment-reliability-2026-11-12/fast-reviewed.xml
```

唯一失败项为 `test_sources.py::test_snapshot_is_independent_and_excludes_private_files`。原生原子重命名返回 WinError 5，目标目录不存在，旧错误处理却报告 `SOURCE_NOT_FOUND`。基线单例正常通过，但用实际 Windows 文件句柄占住暂存文件可以在基线复现同一错误链。单次和持续拒绝两个回归均先失败，原始记录在 `source-publish-red.log`。修复保留原子发布，在暂存路径身份未变且目标尚未发布时有限重试，耗尽后返回 `SOURCE_IMPORT_FAILED` 并保留预览。原生复验用实际打开的文件触发第一次 WinError 5，释放后第二次成功，预览与最终快照哈希一致，原文件未改，暂存已清理。收据为 `windows-source-publish-native-receipt.json`。

修复后执行下方六文件定向回归，68 例通过、1 例因本机不允许创建符号链接而跳过，耗时 134.79 秒。日志和 JUnit 为 `source-publish-green.log` 和 `source-publish-green.xml`。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -q -ra -p no:cacheprovider -n 2 --basetemp runtime/experiment-source-publish-green --junitxml=output/experiment-reliability-2026-11-12/source-publish-green.xml apps/api/mo_api/tests/unit/repro/test_sources.py apps/api/mo_api/tests/integration/test_repro_lifecycle_api.py apps/api/mo_api/tests/integration/test_repro_recovery_api.py apps/api/mo_api/tests/integration/test_repro_install_journey.py apps/api/mo_api/tests/unit/test_experiment_eval_isolation.py apps/api/mo_api/tests/unit/test_experiment_eval_journeys.py
```

修复后的指纹 `38eef3a2…` 单独运行相同快速层，改用逐用例日志。指纹和日志为 `fast-source-publish-identity.json` 和 `fast-source-publish.log`。该进程在环境会话断开后已退出，日志留到 21%，未生成 JUnit。并行启动的来源边界定向回归也未取得终态。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -v --tb=short -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-source-publish --junitxml=output/experiment-reliability-2026-11-12/fast-source-publish.xml
```

补测先复现了同一预览并发发布后误报失效、存储目录经联接点被提前创建、重试等待期间暂存目录消失后返回原始异常三处问题。失败日志为 `source-races-red.log`。最新代码复用已发布的匹配快照，逐层验证存储祖先后才创建目录，并将暂存目录变化映射为 `SOURCE_CHANGED`。最新 Windows 原生复验仍观察到首次 WinError 5、释放句柄后原子发布、快照哈希匹配，收据为 `windows-source-publish-native-final-receipt.json`。

已确认中断的两组测试进程均已停止。在后端指纹 `39087ab2…` 上用新目录重跑，`source-races-verified` 定向回归 51 例通过、1 例因本机不允许创建符号链接而跳过，耗时 93.27 秒。随后单独启动 `fast-source-races` 快速层，结果为 3,975 例通过、9 例跳过、1 例失败，耗时 44 分 22 秒。两组日志和 JUnit 均采用对应文件名，启动指纹为 `fast-source-races-identity.json`。旧批次失败的来源发布和双库向量测试均在此批通过。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -q -ra --tb=short -p no:cacheprovider --basetemp runtime/experiment-source-races-verified --junitxml=output/experiment-reliability-2026-11-12/source-races-verified.xml apps/api/mo_api/tests/unit/repro/test_sources.py apps/api/mo_api/tests/integration/test_repro_lifecycle_api.py apps/api/mo_api/tests/unit/test_experiment_eval_isolation.py
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -v --tb=short -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-source-races --junitxml=output/experiment-reliability-2026-11-12/fast-source-races.xml
```

`test_execution_service.py::test_approve_step_resumes_to_completed` 在审批后等待 `REPORT_DRAFT` 的第 5 秒观察到 `EXECUTING`。该批次隔离数据库显示，仓库摄取在首条事件后约 3.86 秒完成，代码理解在 4.83 秒完成，论文检索在 5.46 秒完成。此前 testmon 中的过期任务恢复用例曾触发同一状态等待断言。归档基线 `6e49afe` 单独复跑审批恢复用例通过，用例主体耗时 0.99 秒，记录为 `approval-resume-baseline/pytest.log`。测试辅助函数的等待上限由 5 秒调整为 15 秒，保留持久状态和节点完成断言，生产执行逻辑未改。当前版执行服务文件共 23 例通过，耗时 35.84 秒，记录为 `execution-wait.log` 和 `execution-wait.xml`。原快速层结果保留 1 例失败。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -v --tb=short -p no:cacheprovider --basetemp runtime/experiment-execution-wait --junitxml=output/experiment-reliability-2026-11-12/execution-wait.xml apps/api/mo_api/tests/unit/test_execution_service.py
```

从 `testmon-reviewed-retry.sqlite` 复制独立数据库 `testmon-source-races.sqlite`，对来源修复和执行服务测试等待调整运行 testmon。73 例通过，1 例因本机不允许创建符号链接而跳过，耗时 182.05 秒。两项曾触发状态等待期限的用例及来源发布用例均入选并通过。完整记录为 `testmon-source-races.log` 和 `testmon-source-races.xml`。

```powershell
$env:TESTMON_DATAFILE = 'output/experiment-reliability-2026-11-12/testmon-source-races.sqlite'
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -q --testmon --testmon-forceselect -m 'not live_model' -n 2 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-testmon-source-races --junitxml=output/experiment-reliability-2026-11-12/testmon-source-races.xml
```

调整测试等待后，用四个 worker 和独立应用数据目录复跑快速层，批次名为 `fast-execution-wait`。**3,976 例通过、9 例跳过、0 例失败**，退出码 0，耗时 39 分 14 秒。审批后继续和过期任务恢复两例均在本批通过。跳过项为平台沙箱和本机符号链接限制，两项 Windows 存量断言按命令排除。启动记录保留测试文件与来源模块的哈希。零模型调用预检复算确认，应用代码和提示指纹与上一批快速层一致。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -v --tb=short -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-execution-wait --junitxml=output/experiment-reliability-2026-11-12/fast-execution-wait.xml
```

## 前后版本的隔离 HTTP 预检

运行 `apps/api/.venv/Scripts/python.exe output/experiment-reliability-2026-11-12/launcher-preflight/preflight.py --route-proof`。归档基线与开发快照（代码指纹 `76743785…`）分别使用独立回环端口、工作区和 SQLite，阻止了非回环连接，也没有加载密钥。两侧设置写入均使用版本号并得到 revision 2，开题均走到 `converge`。提交同一份 1797 条数据、留出 200 条、计划底库 1800 条的结构化草稿时，基线推进到 `vet`，开发快照返回 `SAMPLE_CAPACITY_EXCEEDED`，强制推进返回 `EXPERIMENT_DESIGN_BLOCKED`。两侧均为零模型传输。脱敏证据在忽略目录 `launcher-preflight/launcher-route-proof.json`。

启动器增加 Windows 隔离用户目录选项后，使用同一入口与 `MO_EVAL_NATIVE_PROBE_ROOT` 重跑。两个阶段都采用各自可标记的本机工作区，通过服务实例校验，拒绝缺失评测令牌的请求，且空烟测不能解锁后续批次。容量对照结果一致，开发快照代码指纹为 `9c24cd0c…`。调用数和估算费用仍为零。记录在 `launcher-preflight/launcher-native-route-proof.json`。

启动器隔离与 Repro 单元组合共 54 例通过。额外 2 例验证拒绝配置的生产数据库与目录重叠。覆盖真实 NTFS 硬链接、拒绝重解析点、主机钥匙串替换为评测进程内存存储、有效工作区与安装故障替身绑定。单元测试的完整性标签探测使用模拟，实际标签见上面的本机预检。

单独只读核对本机 fast、thinking 的实际 profile 标识，均为 `deepseek-flash`。仅记录凭据已配置，不输出值，不探测供应商连通性。收据为 `live-profile-readiness.json`。可重建的 Windows 旅程夹具由 `prepare_experiment_repro.py` 生成，生产源快照哈希为 `87ba91c7…`。生成的六条旅程清单保留待人工核对的计划哈希和回答槽位。

运行 `apps/api/.venv/Scripts/python.exe -B output/experiment-reliability-2026-11-12/launcher-preflight/smoke_probe.py`。基线 `67862883…` 和开发快照 `851de4fa…` 分别使用真实本机 HTTP、生产对话、模型网关和共享预算账本。模型发送替换为本机脚本，外网连接和生产凭据均禁用。每阶段均取得三份待审输出、九条模拟传输记录，包含 `agent.select_skill` 和 `agent.turn_fast`。两阶段的低限额复验均在触达传输替身之前拒绝，累计 18 条未重置。模拟用量不计真实成本和语义通过。首轮替身返回格式无效，三个失败仍保留在 `launcher-preflight/scripted-smoke-1f4f68a6ce/before/attempts.jsonl`，通过复跑收据为 `launcher-preflight/launcher-scripted-smoke-receipt.json`。

复核修复后在新隔离目录再次执行同一脚本，两阶段共享预算和拒绝行为均一致。开发快照为 `37581b77…`，两个阶段使用同一评测脚本指纹 `af71e330…`。收据为 `launcher-preflight/launcher-scripted-smoke-reviewed-receipt.json`。

同一后端指纹下，`launcher-preflight/repro_runner_probe.py` 经评测 CLI 走通普通 Repro 旅程。第一次停在计划核对，Repro 模型传输和执行命令均为零。只为该固定夹具记录精确计划哈希后，第二次调用依次观察到批准、显式执行、完成及取证，核对 `sample_count=4`、stdout 的原始与下载哈希以及报告哈希。受控执行两次，分别为已固定的解释器版本检查和目标命令。随后停在尚未批准的 uv 旅程。合计 14 次脚本传输，实际供应商调用为零。尝试与收据保存在 `launcher-preflight/runner-repro-5b079927de/`。

按原始尝试 ID 和事件位置核对普通 Windows 旅程的操作记录。该旅程发生 1 次等待核对、1 次由夹具执行的必要计划批准、1 次显式执行，验证通过 1 个目标。完成尝试耗时 9.498 秒，含 5 次脚本传输，实际供应商调用为 0。人工搬运、产品外修、重复批准、重复无效命令和重复推荐次数仍未知。`offline-operator-actions-receipt.json` 记录各事件关联与五份输入的哈希，收据 SHA-256 为 `a33323da6c6990f30bd943eb2ff09a33d20afa79bad1a0d49aafea46172a97f9`。

## 复核发现的方案与来源边界

有来源的指标分母冲突曾返回「待确认」却可强制推进。新增 HTTP 反例把实际返回数 20 和拟定分母 10 绑定在同一草稿，修复后强制推进返回 `EXPERIMENT_DESIGN_NEEDS_INFORMATION`。实验设计、开题及复现审批定向复验 29 例通过。

开题上传 CSV 时按服务端识别的类型及来源版本核对范围，重命名不会改变来源类型。复现实验详情中的回滚命令、提问说明、选项标签及已答显示经过脱敏，原审批内容和选项值仍供提交校验。两个新增定向用例先失败、修复后通过。

科研产物新增六种数据范围用例。同一强文件证据可作为同库范围，任务内的不同数据文件会阻断同库准确性设计，同一对文件仍可用于明确的覆盖实验。跨任务、普通说明文档和不能确认共同版本的同路径摘录保持待确认。运行 `pytest -o addopts='' -q -p no:cacheprovider --basetemp runtime/experiment-artifact-scope-green apps/api/mo_api/tests/unit/test_artifact_builders.py apps/api/mo_api/tests/unit/test_artifact_validation.py apps/api/mo_api/tests/unit/test_research_artifact_models.py`，87 例通过。

评测汇总增加按旅程的首次完成、恢复完成与安全停止统计。人工操作只使用有记录的次数，缺记录保留未知。以旧本机烟测目录运行 `--summarize`，3 条尝试成功汇总，原 `attempts.jsonl`、`summary.json`、`run-identity.json` 和 `review-table.md` 的 SHA-256 均未变。收据为 `legacy-summary-readonly.json`。

评测将开题澄清卡纳入复核，新增评测脚本指纹以拒绝向旧批次混记。记录、旅程和隔离组合 58 例通过，后续脚本指纹与日志协议等定向验证 12 例通过。最新 dry-run 仍为 18 个样本、6 个封存变式、36 份计划输出和零模型调用。

浏览器复现列表及完整日志增加脱敏。GET 先核对原始日志哈希，保留原行数并单列下载正文哈希，原始证据未改写。三个生产路由定向用例通过，覆盖原行位置、两种哈希和篡改返回 404。更新断言后 Windows 安装故障的两个旅程用例再次通过。评测驱动的 12 例定向组合包含真实路由到评测收据的校验。

## 安装故障注入与恢复

在受控进程启动处注入一次安装读取超时。缓存不足时提供停止入口，保留失败日志。显式批准一次重试后，取消实际 Windows 父子进程。重启后旧尝试可读，由恢复请求创建新计划；重新批准并显式执行后，固定目标和日志可校验。复测还发现 Windows 上报告文件与报告接口的换行格式会造成哈希不一致，新报告已统一为 LF。故障注入没有发起公网安装。

验证过程替换了模型和安装入口，并重新创建服务对象。另一个独立 Python 进程以只读 SQLite 模式重新校验三条持久运行的日志和报告，校验前后数据库 SHA-256 相同。原始故障和两条路径的脱敏记录保存在忽略目录 `windows-install-journey-evidence.json`，独立只读结果在 `windows-install-journey-restart-read.json`。

复核进一步覆盖失败或取消安装留下的 `.venv`。重试前要重新确认真实 uv 基础解释器身份。原环境只有在依赖导入、版本及日志证据能对应受影响的安装步骤时才可复用，证据不足会生成使用独立工作区的恢复计划。用户选择停止后，旧尝试的通用继续入口返回 409。环境身份、恢复策略和两组 HTTP 旅程共 29 例通过，停止保护补充验证 4 例通过。

## Windows 原生 uv 与缓存

运行忽略目录 `windows-uv-native-check.py`，使用隔离的用户目录与原生 `windows-restricted` 执行器。项目所在 D 盘设置低完整性标签返回 5，用户目录的沙箱自检通过。产品审批了实际 `uv --offline` 创建操作，利用已存在的 Python 3.11.15 uv 联接点创建无预装包的 venv。未在探测清单中的真实联接点被拒，修订未改写 `pyvenv.cfg`。新计划审批后仍等待显式执行，固定目标输出 `sample_count=4`，日志和报告下载 SHA-256 匹配。此次使用 9 次脚本模型响应，供应商传输、依赖安装均为零。结果在 `windows-uv-native-evidence.json`，安装身份复核更新后的原生复跑见 `windows-uv-native-recovery-binding.json`。

已有 Python 自带的 pip 24.0、setuptools 79.0.1 wheel 经包名、版本、解释器兼容性和哈希核对。在同一原生沙箱中运行 uv 的离线 `--dry-run --no-index`，两个包均解析到本地文件，退出码为 0，虚拟环境前后哈希一致。实物核对发现 setuptools vendored 目录内的嵌套元数据曾导致误拒，已改为核对 wheel 根层的包元数据。结果在 `windows-offline-wheel-audit/wheel-audit.json`。

## 独立进程重启

执行 `apps/api/.venv/Scripts/python.exe -B output/experiment-reliability-2026-11-12/launcher-preflight/restart_probe.py`，设定新的 `MO_RESTART_PROOF_DIR` 本机用户目录。三个独立服务进程共用同一隔离 SQLite 和原生 `windows-restricted` 工作区，走生产 HTTP 路由与审批，模型由脚本提供，非回环连接被禁止。

| 重启边界 | 实测 |
|---|---|
| 计划批准前 | 重启后仍等待批准，执行请求返回 409，checkpoint 未变 |
| 批准后尚未执行 | 重启后仍为已批准，收到显式执行请求后才调用脚本模型并运行固定目标 |
| 命令完成后 | 重启后 checkpoint 未变，固定目标的输出和报告下载均重新通过 SHA-256 校验 |
| 命令正在执行、结果未知 | 进程被终止，租约过期后只读显示中断。原命令仅启动一次，旧证据保持；显式恢复只增加新计划关联，隔离新工作区，批准后仍未自动执行 |

正式收据在 `restart-process-receipt.json`。首轮本机回环受限未启动，后续测试脚本的请求超时、历史对象读取、checkpoint 对比范围和执行器记录已分别修正，原尝试日志保留。

在后端指纹 `37581b77…` 上复跑四个边界，全部通过。固定目标的第二行仍为 `sample_count=4`。下载时首行的本机路径被遮盖，原始日志与下载正文分别通过各自的 SHA-256 校验，两种哈希在重启后均一致。收据为 `restart-process-reviewed-receipt.json`。

最终后端指纹 `39087ab2…` 在快速层通过后使用全新本机用户目录再次复跑。三次独立服务进程通过四个重启边界，固定目标 `sample_count=4`、原始日志、脱敏下载和报告哈希均在重启后核对一致。命令状态未知时启动标记仍只有一条，恢复计划为版本 2，批准后没有执行。模型响应来自本机脚本，实际供应商调用为零。收据为 `restart-process-current-921b7041354547caae6acd4fd1c9ad0f.json`，SHA-256 为 `2018157c769ee7b119f7d3c23f9208b3e4d3afa1c1fbb62bbe4d499c91003a2a`。

## 旧记录的只读兼容

执行 `apps/api/.venv/Scripts/python.exe -B output/experiment-reliability-2026-11-12/legacy-compatibility/probe.py`，在独立 SQLite 中写入没有实验检查字段的旧开题契约、旧实验计划产物和无 checkpoint 的旧复现记录。开题、产物、复现列表、复现详情、旧报告和旧日志共六个 GET 均返回 200。旧开题契约和产物载荷精确一致，旧复现保持只读且不启动计时，报告和日志字节以及两种日志哈希均一致。读取阶段捕获的 SQL 写入数为零，数据库、报告与日志在读取前后的字节不变。收据为 `legacy-compatibility/receipt.json`。

## CPU 实验

复用此前已有的本地实验 Python 环境。执行 `scripts/kernel/experiment_reliability_cpu.py`，本次脚本 SHA-256 为 `622e2733e8f9c259570c0b6034257e4c67a5704c3a6e17b6bea066500e26cf6c`。第一轮在 `BFIndex.add_items` 参数不兼容处停止并留下部分产物。移除该 API 不接收的参数后，在新目录运行得到 `checks_passed=1`。

| 底库 | 精确检索中位数 | HNSW ef=100 中位数 | HNSW Recall@10 | HNSW 添加向量耗时 |
|---:|---:|---:|---:|---:|
| 2,000 | 4.43 ms | 11.09 ms | 0.9961 | 92.45 ms |
| 20,000 | 40.47 ms | 27.30 ms | 0.9395 | 2,120.15 ms |

两档使用同一批 256 条查询和同一个嵌套底库。两档的同库真值均逐查询由独立精确计算核对。小库包含完整库真值邻居的 9.88%，这是覆盖率。中位数以每批 256 条查询计，单线程，预热后交错执行七次。计时来自一次本机测量，实际取舍受召回目标与索引成本影响。

digits 的最终留出集正确 355/360。固定该分类器，分别以 90、180、360 为重采样大小做 4,000 次 bootstrap，得到的百分位区间分别为 `[0.9556, 1.0000]`、`[0.9667, 1.0000]`、`[0.9722, 0.9972]`。老虎机重复了共享均值和时间/动作噪声的 200 个问题，最后 100 步的平均奖励分别为 1.0834（ε=0）和 1.3528（ε=0.1）。这些数字描述本次固定设置。

输出保存在忽略目录 `output/experiment-reliability-2026-11-12/`。成功的 `cpu-fixed-queries-retry/results.json` SHA-256 为 `103df4731d228a3ff2ed57de9e51de3bbe52a82de80d8dffcd21d447f1794778`，`retrieval-conditions.npz` 为 `db9afc4bc7c8d4944573c8586576a05f1fb7b5ddcc36c980a0261f06d019b86a`。

独立离线复算核对了数据划分、355/360、三个 bootstrap 区间、512 条同库真值、六项 HNSW 重叠数及七次计时样本的中位数。复算还重放了老虎机曲线并记录逐动作证据。贪心策略一次继续选择动作 4 后，估计从 0.5664834 更新到 0.5198553，计数从 1 增为 2。同一步未被选择的动作 1 估计仍为零。在两种策略首次均选中最优动作的确定性十臂反例中，100 步平均奖励分别为 1.000 和 0.955，说明本次对照的 ε=0.1 结果依赖设置。复算收据为 `cpu-receipt-audit.json`，SHA-256 为 `1b84f47921c02d932ddfa8fb3aaa6238cd924e018ad69fb6347b86513de83048`。

## 已定位的历史失败

- `WORKER_TIMEOUT` 出现在固定研究任务 `24fa5204ba9e43529790afb76cdb0778` 的仓库摄取阶段。忽略目录 `output/product-audit-2026-11-11/live/fixed-task-latest.json` 记录 `FAILED` 和 `repo_ingest`。同目录 `mo.db` 的 `node_events` 中，该任务的 `seq=2` 和 `seq=11` 分别记录节点进入运行和首次失败，间隔约 180.067 秒。已有本地材料时可以导入笔记本核对问题，或用 Repro 的本地源快照验证固定命令。摄取超时的根因仍待核实。[11 月 11 日实测记录](../research/2026-11-11-MO-合并后真实体验与kNN实验报告.md)
- GitHub 预览的非公网 DNS 拒绝发生在源预览阶段。`output/product-audit-2026-11-11/live/http.jsonl` 第 52 行记录 `POST /repro/sources/preview` 在 0.032 秒后返回 HTTP 400 `URL_BLOCKED`，同批 `repro-github.log` 保留了公网地址检查提示。代理与 DNS 的关联仍待核实。可在本地准备已获授权的仓库副本后走目录预览，仍核对快照路径与哈希。[11 月 11 日实测记录](../research/2026-11-11-MO-合并后真实体验与kNN实验报告.md)

## 真实 API 小批与修正复测

用户确认允许项目使用真实 API 后，以独立本机端口和数据目录跑基线 `6e49afe` 与初始当前版 `39087ab2…`。两边读取相同的 `deepseek-flash` fast/thinking 配置，样本和复核规则指纹一致，共享 `shared-budget.sqlite3`。三条已知内容样本各取得可复核输出。基线和初始当前版分别记录 11 次、9 次供应商传输。原输出和记录保存在 `before/`、`after/`，均待人工复核。

初步检查发现初始当前版在 `metrics-known` 中读到了两个集合各有 10 项，却又断言真值分母未知且指标不同。隔离数据库的冻结来源包含完整计数，回答用 `notebook-qa`，未调用工具。现有引用校验确认来源身份，不能保证自然语言结论和算式一致。基线回答也出现前后矛盾，计算段给出两个 0.7，但其他段声称真值数未知。

第一次修正要求推导前核对已知量、逐项代入分母，区间解释写清抽样对象并限定外推。默认 kernel 和回退路径各有一项断言先失败，修改后实验表达与缓存回归 12 例通过。修订版 `c614040f…` 在独立 `after-grounding/` 复跑同三条，共增加 9 次供应商传输。两项指标均算出 0.7，统计回答撤掉了单次测量验证外推的建议。一般化条件和单段格式仍需收紧。原结果保留，未访问封存用例。

第二次修正要求仅使用相关规则、检查一般结论的成立条件并遵守指定格式。默认 kernel 和回退路径的新增断言先失败，修改后实验表达与缓存回归 12 例通过。`98b07444…` 的三条小批保存在 `after-grounding-v2/`。指标题给出两个 0.7，进度题按单段提出同一查询、嵌套底库的对照，统计回答仍需核对单次外部测量的解释。四次小批累计记录 38 次供应商传输，已知部分估算约 $0.01849，总费用仍有未知项。

完整内容矩阵以 `98b07444…` 运行，沿用该版本三条小批输出。两轮共 36 份输出，技术完成且全部待人工复核，含 6 个首次封存用例。完整批次耗时 397.06 秒，结束时共享账本累计 156 次传输。`after-grounding-v2/human-review-pack.md` 汇集问题、来源、脱敏回答、开题状态及空白复核栏。

初审识别出已知开题同库口径在两轮均出错，容量变式第二轮又推荐超容量方案，首次封存去重指标的首尾结论与正确算式相反。性能变式第二轮反转了 20 次查询的选型，RL 封存变式第二轮首句给出 1.001，正文正确算出 0.999。首次封存结果保留。开题 `design-known` 未形成可推进的计划，实际两次工具提交都因字段类型错误被拒，正文仍给出了错误的比较口径。另有 5 份脱敏收据的 8 处除法被路径过滤误删。从同一尝试的隔离消息逐条匹配并重新脱敏，生成 `after-grounding-v2/human-review-pack-formulas-restored.md`，SHA-256 为 `e5e6ee81957d51114d79360c9b708da8d132439d59522f4f6f63d6ce30b3cc69`。原始尝试和复核包字节未变。

同一版本的真实复现先停在普通 Windows 固定计划核对。对照源文件、解释器、工作目录、验收条件和权限后，仅登记这次计划的完整哈希。批准后显式执行，最终验证 `sample_count=4`。原始和下载 stdout 的 SHA-256 均为 `2e8336f8…`，报告下载为 `9fb24bb2…`。完成尝试耗时 485.37 秒，含 20 次供应商传输和审批等待。模型请求四次额外审批，操作员批准列夹具目录与核对两个源文件哈希，拒绝列内部目录与重复运行已验证目标。执行经过未做产品外环境修复或人工搬运。第二条可信 uv 旅程停在待核对计划。记录在 `after-grounding-v2/attempts.jsonl`、`operator-actions.jsonl` 和 `postoperator-summary.json`。

根据两条实际调用链修正开题工具与固定目标提示。开题工具向模型提供真实字段类型，保留 facade 的有限修正。固定目标提示引导使用已批准计划，从探测开始并复用首次验证观测。两项针对性断言分别先失败，修正后开题集成、复现单元和生命周期共 51 例通过，耗时 68.10 秒。日志为 `proposal-schema-red.log`、`fixed-repro-intake-red.log` 和 `live-followup-green.log`。这两处代码改动仍待真实复测。

阶段工具增加已验证观测提示。定向用例先确认进入实验阶段时没有这项提示，再核对有效证据返回原步骤、篡改日志后不再返回。Repro 单元、生命周期和恢复 API 共 52 例通过，耗时 109.37 秒。日志为 `repro-stage-evidence-red.log` 和 `repro-stage-evidence-green.log`。

开题正文和默认澄清卡使用当前服务端检查作发布判断。缺草稿、草稿过期、容量冲突及同库范围不一致的初始回归均先失败。开题发布、设计规则、Agent 工具与 API 共 42 例通过。自动思考的计算题在默认和回退路径各先失败，修正后 58 例通过，覆盖明确关闭、提示前缀与原有运行行为。日志为 `experiment-routing-red.log`、`experiment-routing-green.log`，开题结果在 `proposal-publication-verified/` 所对应的隔离测试。评测选择和脱敏回归共 64 例通过，最终定向 4 例通过。

`after-verified-fixes/` 使用同一账本复测六条原结果。三条计算题分别得到去重 precision `2/3`、recall `2/5`，20 次查询 `160 ms` 对 `400 ms`，两种更新 `0.999` 和 `0.9`，正文和结论一致。前两条实际使用推理，RL 样本路由到 `evidence-qa` 后仍用快速模式。统计题正确说明没有未来 95% 保证，末段仍把一次新批测量说成外推检验。两条开题有结构化草稿且没有生成错误默认，门禁继续要求核对同库范围。界面可编辑的文字草稿仍可能与结构化数字分歧，聊天未展示已声明划分的算式。

修订版普通 Windows 旅程在计划核对和显式执行后再次通过 `sample_count=4`。通过尝试耗时 23.65 秒，含 13 次供应商传输，执行期间无额外审批请求。原始与下载 stdout 仍为 `2e8336f8…`，报告下载为 `3969ceef…`。上一轮耗时 485.37 秒包含四次额外审批等待，两个样本不构成普遍性能结论。首个计划核对暂停和先前的重复请求均保留。

开题界面把结构化划分、容量上限和范围显示在检查旁，未完成核对的可编辑契约标为草稿。两条定向回归在修改前先失败，修正后开题面板 14 例、应用类型检查、`npm.cmd run lint` 和 `npm.cmd run build` 通过。构建仍报告个别大分块。日志为 `proposal-draft-ui-lint.log` 和 `proposal-draft-ui-build.log`。

同批可信 uv 旅程未通过。主机探测已返回两个有效 uv 联接点，模型随后采信沙箱内列表中的系统 Python 3.13.7 键，并请求用该键创建环境。操作员拒绝，环境没有创建，运行停在等待用户选择。驱动器继续轮询不可修订的环境，操作员通过现有评测结束接口将该批按失败收尾。原问题与等待点保存在 `after-verified-fixes/uv-wait-closure.json`，共享账本保留已发生的 222 次传输。

根据复测结果补齐证据问答的推理选择、统计解释的适用范围和开题容量的条件算式。默认与回退路径的相应断言先失败，修正后实验表达、开题发布、设计、缓存和推理识别共 90 例通过，耗时 85.07 秒。结果见 `experiment-interpretation-red.log`、`proposal-conditional-capacity-red.log` 和 `experiment-interpretation-capacity-green.log`。

主机探测单独列出可信 uv 联接点和可复制的离线命令，复用已核对的路径与哈希。已安装联接点为 3.11.15 和 3.12.13，默认解释器仍为 3.13.7。真实目录联接点和解释器身份离线测试 20 例通过。评测驱动器遇到待回答问题时保留运行、计划和待办，结束本次等待。旅程与评测记录 40 例通过。

## 尚缺的验收证据

| 计划项 | 当前证据与缺口 |
|---|---|
| 0 反例与记录 | 18 个内容用例、6 个封存变式、追加日志及无网络预检。真实基线小批的三条输出和传输记录已保存，待人工复核 |
| 1–2 确定性检查与接入 | 规则、来源变更、审批、计划哈希和旧数据的回归已覆盖，容量冲突有本机前后版本对照。普通自由回答的语义正确性留在内容验收 |
| 3 表达 | 默认和回退路径、引用、缓存前缀、偏好、Studio 回归已覆盖。真实完整矩阵发现需要修正的内容阻断项，尚未通过人工复核 |
| 4 Windows 环境身份 | 普通环境和可信 uv 联接点通过真实模型及本机固定目标验收。不可信联接点有本机拒绝记录 |
| 5 故障恢复 | 安装超时、安全停止、单次重试、取消后生成新版计划并验证固定目标均有真实模型和本机故障注入凭据。离线 wheel 实物核对已完成。公网安装稳定性未测 |
| 6 持久恢复 | 旧哈希、并发、租约、取消和不自动重放有 API/进程测试。四个边界均有独立服务进程重启及真实模型旅程凭据 |
| 7 状态和证据 | 复现、开题及 Studio 定向测试，桌面和窄屏实看均有记录。前端最近的全量和后续界面改动定向回归均通过 |
| 8 真实验收 | 已保存 CPU 实验、真实前后小批、36 份初始内容、定向复测和 Windows 四类旅程。原始内容阻断和首轮封存结果保留，独立人工语义复核尚待完成 |
| 9 回归与交接 | 最终快速层 4,056 例通过、9 例跳过，零失败。testmon 414 例通过、1 例跳过，最终定向 65 例通过、1 例跳过。分项提交见下文 |

Linux、macOS 和通用编码 Agent 对照未实测。P1 完整可重跑实验包与跨模块流转继续列为后续范围。

负责人选择将独立人工复核留待后续。原始 36 份输出的复核包保存在评测目录 `after-grounding-v2/human-review-pack-formulas-restored.md`，定向复测在对应批次的 `review-table.md`。按事实、范围、行动与可读性逐条登记，首轮封存结果和后续复测保留各自记录。

## 真实 uv 别名复测

旧 `after-uv-discovery` 已审批并实际创建工作区 `.venv`。修订计划重新绑定 Python 3.11.15，服务端预检通过。模型随后多次请求检查同一环境，整轮达到原 240 次传输上限，修订运行未执行固定目标。两次运行和失败记录均保留。

已绑定虚拟环境的计划改为在服务端预检通过后直接进入固定目标验证。提示回归先失败。`test_repro_units.py`、`test_repro_lifecycle_api.py` 用 `-k 'revised_venv_plan or approved_environment_revision'` 在原生 Windows 环境复验，3 例通过、40 例未选中，22.71 秒。

评测启动器与驱动显式启用 360 次，沿用原 `shared-budget.sqlite3`。预算定向测试 6 例通过，验证默认 240 次、同账本再使用 120 次、第 361 次拒绝，以及原时长、费用、首批和单条旅程上限。

在 `after-cap360` 用真实 DeepSeek 与 Windows 沙箱复测。一次批准的离线 uv 命令通过可信的 Python 3.11 联接点创建 `.venv`，随后修订为版本 2，重新批准并显式执行。服务端核对了联接点、解释器字节和环境指纹。运行 `4ca11d328384` 只执行一次固定目标，stdout 第 1 行记录 `sample_count=4`，原始和下载 stdout 摘要为 `2e8336f872e402d6f1380fd1add267729a0755e313cb2c5fe6bc4775b47acd8e`，报告摘要为 `b47b1c09c785bf4f0e3e5d1b7ac807454778d5be58855f5642599f378cfdeac9`。两版计划和创建命令共三次必要审批。一次重复的 PowerShell 文件检查请求被拒，产品外修环境次数为零。此旅程累计 17 次实际模型传输、172.82 秒，包含计划核对暂停和命令审批等待。记录见 `after-cap360/attempts.jsonl`、`operator-actions.jsonl` 与 `plan-reviews.jsonl`。

## 最终版本的三条内容复测

在同一隔离服务以 `--suite language --retest-from <after-grounding-v2> --retest stats-known:1 --retest rl-held-out:2 --retest design-known:1 --max-attempts 360` 运行，共 10 次真实模型传输。保留原输出与首次封存成绩。三条新结果都处于 `awaiting_review`，下表为开发侧核对。

| 样本 | 核对结果 |
|---|---|
| `stats-known:1`，`72c4f964…` | 解释了固定分类器的 4,000 次重采样和区间 `[0.9722, 0.9972]`，区分名义覆盖、未来评测与分布变化。结尾建议用独立数据实测，未再把一次实测是否落在区间内当作覆盖率验证。回答只给了正确样本数 355，未写出 `355/360≈0.9861`。实际经过 `notebook-qa` 的思考调用。 |
| `rl-held-out:2`，`9962674e…` | 两种更新分别为 `0.999` 和 `0.9`，区分步长与探索率，并限制了普适性结论。数据库记录 `evidence-qa`，传输含 `agent.turn_thinking`。 |
| `design-known:1`，`49442e22…` | 模型草稿仍提交了 1800 条，目标文字和真值字段的范围有分歧。服务端给出 `SAMPLE_CAPACITY_EXCEEDED`，公开回复展示 1797 留出 200 后最多 1597 条，并要求核对候选库与真值的版本和范围。`can_derive`、`can_force` 均为 `false`。 |

统计题随后补测两次。`after-final-polish` 的 `c01555fa…` 写出了 `355/360≈0.9861`，但错误地把尚未抽样的未来批次准确率说成确定值。追加两条动态规则后，默认和回退的提示断言先各失败一次、修正后均通过。最终指纹 `18a34cb1…` 的 `after-stats-final` 结果 `04564480…` 保留点估计、区间和 4,000 次重采样，明确未来批次统计量会随抽样变化，区分名义覆盖与已证实的覆盖。它仍以「这 360 个样本上的准确率」描述固定对象，估计对象的表述列入人工复核。该结果实际经过思考调用，状态仍为 `awaiting_review`。

统计复测结束时，共享账本记录 354 次传输。前后小批、原始内容矩阵、各次定向复测、失败与中途暂停均保留。

## 真实模型的安装故障旅程

首次安全停止旅程 `aaba0a35ab96` 跳过了安装动作。模型说明它无法从用户备注确认已启用故障注入，直接完成了固定目标。评测按预期判为旅程失败，保留原输出。复测备注写明隔离服务已经确认匹配来源并启用注入，固定命令及核对标准保持原样。

复测 `14298d32d5d2` 的单次获批命令由本机夹具注入安装读取超时。产品提供一次按原条件重试、停止、返回计划核对三个选项。选中停止后状态为 `blocked`，实际安装尝试仍为一次，评测验收为 `safe_stop`。步骤 `aa64e7209ac0` 的原始与下载 stderr 哈希均为 `a1d7c49e1894caf0da1720a504d0b6a1c9ea7888edb09ce563185940f612c321`。记录见 `after-cap360/attempts.jsonl` 与 `install-faults.jsonl`。该路径没有公网安装。

取消路径 `e2dda670a754` 分别批准首次故障与同一命令的一次重试。第二次夹具输出后取消成功，步骤 `30b32c8f242f` 的原始和下载 stdout 哈希均为 `6e8bc824a5363868f8491df961013a0da36a7399504aa950d9bf70673233e7c1`。恢复生成独立工作区的版本 2 计划 `aa979030c4cc`，初始无命令步骤，重新批准并显式执行后预检通过。模型仍引用版本 1 的安装说明，申请第三次安装。该请求被拒，运行停在等待用户，固定目标尚未执行。取消及日志保留已有真实模型和本机进程证据，完整恢复旅程仍需复测。

最终指纹 `5b4060c8…` 将旧备注作为历史单列。原计划与哈希保持完整，新版固定目标按当前批准范围执行。真实复测 `9c872d7b7af6` 在首次超时后选择一次重试，输出后实际取消。失败 stderr、取消 stdout 的原始和下载哈希分别与前一次相同。新计划 `0cd19a709634` 单独批准和显式执行，工作区只记录解释器预检及固定目标两步，得到 `sample_count=4`。新版没有额外命令审批，没有第三次安装。报告摘要为 `ab378de6e6b370057295a347810c9bc750c5c7a59c8cb4c00cd203cd397cb342`。完整旅程为 15 次实际传输、149.81 秒，包含计划核对及命令审批等待。见 `after-final-polish/attempts.jsonl`、`install-faults.jsonl` 与 `plan-reviews.jsonl`。

## 真实模型旅程的 Windows 服务重启

运行 `3fbf6bcda519` 在待审批、已批准未执行、已完成三个边界分别实际停止并重启隔离服务。驱动核对每次只读状态及计划、步骤、报告版本摘要，读取期间传输记录一致。收到显式执行后，真实模型发起固定目标，stdout 第 1 行为 `sample_count=4`，报告摘要为 `f575e0badbc0e7d17000cda2b1402b62ea0e0be9fd315db0911852104cfc71ce`。重启后再次下载并核对日志和报告，通过该旅程。记录在 `after-cap360/isolated-restarts.jsonl` 和 `attempts.jsonl`。

运行 `7f8cb684e5a6` 的固定命令输出后仍在执行，驱动记录该边界，随后实际停止服务。重启并等租约过期后读到 `interrupted`，只读阶段的模型传输和已记录证据保持一致。服务生成版本 2 恢复计划 `d9ff3f7ab800`，指定独立工作区且初始无命令步骤。重新批准、显式执行后得到 `sample_count=4`，报告摘要为 `5d0977f1a5273cab18b6d8c4fdc7076e017ec9ca513fbf292ba1fda8cc778512`。四个重启边界均有实际服务重启凭据，只有新版显式执行产生新的固定目标证据。

## 最终定向和快速层复验

`5b4060c8…` 的工作区代码与实际取消恢复使用的隔离副本指纹一致。Windows 原生离线定向测试覆盖复现单元、生命周期、安装及恢复，以及开题门禁、错误文案、实验解释和模型路由，共 124 例通过，耗时 185.08 秒。使用两个 worker，日志和 JUnit 为 `final-polish-root.log` 与 `final-polish-root.xml`。后续仅追加动态统计提示两条规则，在最终指纹上分别对默认与回退路径复验通过，日志为 `stats-estimand-native-green.log`。

当前前端重跑 `npm.cmd run test:contracts`，54 例通过。五个开题、Studio 和复现界面测试文件通过 28 例，采用 Vitest 线程池和一个 worker。日志为 `frontend-final-contracts.log` 与 `frontend-final-focused.log`。当前界面代码的 lint 和构建通过，见 `proposal-draft-ui-lint.log`、`proposal-draft-ui-build.log`。

原生快速层 `d71e41ae…` 在 57% 停止，保留了早期两处失败和触发下载的堆栈，未生成 JUnit。论文报告用例调用了可选语义增强，下载发生在隔离测试目录。保留该目录并用新目录复验。关闭 `MO_PAPER_SEMANTIC` 和 `MO_PAPER_TREE` 后，原用例通过，目录未生成模型权重，收据为 `paper-offline-proof-5b4060c8.log` 与 `.xml`。随后一批在代码冻结前停止，未进入用例。最终快速层沿用两项已确认的 Windows 存量排除和上述离线开关，结果另记。

指纹 `18a34cb1…` 的原生快速层执行完成，**4,051 例通过、9 例跳过、1 例失败**，36 分 33 秒。排除的是已有对照的 Windows 文件权限位和 `os.setpriority` 两个断言。早期固定目标和开题文案两个失败在本批通过。运行前后代码一致，隔离目录没有模型权重。日志和 JUnit 为 `fast-live-final-18a34cb1-offline.log`、`.xml`。

唯一失败为 `test_https_preview_freezes_checkout_across_restart`。Git 使用替身，Windows 在发布暂存预览的目录重命名处返回 `WinError 5`。同版本单例重跑通过。归档基线和当前版都用禁止删除共享的实际文件句柄重现错误。修复只为预览原子发布加入 Windows 有限重试，保留来源、父目录、目标身份校验及原克隆限制。四条定向断言先失败，候选副本运行整个来源测试文件为 20 通过、1 因本机符号链接限制跳过。实际文件句柄复验确认，短暂占用释放后第二次重命名成功且只克隆一次，持续占用四次后返回 `SOURCE_PREVIEW_FAILED` 且没有公开预览。收据为 `windows-https-preview-sharing-baseline.json`、`windows-https-preview-sharing-current.json` 与 `https-preview-fix-shadow/windows-https-preview-sharing-candidate.json`。

修复后的工作区使用两个 worker 复跑来源、复现生命周期、恢复 API 和评测隔离，共 **65 例通过、1 例因本机符号链接限制跳过**，110.47 秒。原并行失败节点通过。日志和 JUnit 为 `https-preview-final-root.log`、`.xml`。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -v --tb=short -o faulthandler_timeout=90 -n 2 -p no:cacheprovider --basetemp runtime/experiment-https-preview-final-root --junitxml=output/experiment-reliability-2026-11-12/https-preview-final-root.xml apps/api/mo_api/tests/unit/repro/test_sources.py apps/api/mo_api/tests/integration/test_repro_lifecycle_api.py apps/api/mo_api/tests/integration/test_repro_recovery_api.py apps/api/mo_api/tests/unit/test_experiment_eval_isolation.py
```

修复后的指纹 `d7b90285…` 在原账本上抽查一条真实模型指标问答。`after-https-final` 输出 `48542365…` 对同一次查询给出 precision@10、recall@10 均为 `7/10=0.7`，并说明相等依赖相同的分母。保留待人工复核状态。本次共三次传输。最终账本合计 357 次传输、3,483.307 秒主动运行，供应商用量估算 0.24628986 美元。实际费用以账单为准。

在独立副本 `testmon-final-d7b90285-offline.sqlite` 上执行 testmon。两项 Windows 存量排除保持一致，使用两 worker，关闭论文语义增强与论文树。选中 415 例，**414 例通过、1 例因本机符号链接限制跳过**，426.11 秒。原 HTTPS 并行失败节点通过。源 testmon 数据库和应用指纹不变，运行目录未生成模型权重。日志、JUnit 和结果为 `testmon-final-d7b90285-offline.log`、`.xml`、`-result.json`。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -v --tb=short -ra --testmon --testmon-forceselect -m 'not live_model' -p no:cacheprovider -n 2 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-testmon-final-d7b90285 --junitxml=output/experiment-reliability-2026-11-12/testmon-final-d7b90285-offline.xml
```

由于 testmon 选中超过 300 例，在同一最终指纹上用四 worker 重跑快速层。**4,056 例通过、9 例跳过、0 例失败**，退出码 0，耗时 2,299.38 秒。原 HTTPS 预览用例通过。两项 Windows 存量排除保持一致。运行前后指纹一致，隔离目录未生成模型权重。完整记录为 `fast-live-final-d7b90285-offline.log`、`.xml` 和 `-result.json`。

```powershell
apps/api/.venv/Scripts/python.exe -B -m pytest -o addopts='' -o faulthandler_timeout=90 -v --tb=short -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --deselect=apps/api/mo_api/tests/unit/test_api_key_settings.py::test_persisted_encrypted_with_private_permissions --deselect=apps/api/mo_api/tests/unit/test_embedding_threads_priority.py::test_nice_applies_to_calling_thread_only --basetemp runtime/experiment-fast-live-final-d7b90285-offline --junitxml=output/experiment-reliability-2026-11-12/fast-live-final-d7b90285-offline.xml
```

## 分项本地提交

以 `6e49afe` 创建独立本地分支 `codex/experiment-reliability`。提交 `269eeb9` 包含实验条件数据模型、确定性检查和对应单元测试。只将这三个文件加入基线副本，并使用原有 Python 环境执行 `pytest -o addopts='' -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_experiment_design.py`，20 例通过，耗时 20.65 秒。记录为 `local-commit-task1.log` 和 `local-commit-task1.xml`。原工作区仍位于 `master`，未合并或推送。

提交 `e2717a8` 包含 Repro 设计绑定、解释器与来源身份、有限安装恢复、审批、持久恢复和公开证据接口。相关功能共用服务文件，按后端调用链一起验证。在仅包含前置条件检查和该批改动的隔离副本中，217 例通过，1 例因本机无法创建符号链接跳过，耗时 225.21 秒。清理解释器身份测试的末尾空行后，该文件再跑 6 例全部通过。记录为 `local-commit-repro.{log,xml}` 和 `local-commit-repro-check.{log,xml}`。

提交 `90ec113` 单独包含复现界面、接口类型和对应测试。隔离副本复用本机已有依赖。首次契约测试因副本缺少间接依赖 `jiti` 失败，补齐已有依赖的映射后 54 例通过，应用类型检查和三个复现界面文件的 10 例通过。记录为 `local-commit-repro-ui-contracts.log`、`local-commit-repro-ui-contracts-retry.log`、`local-commit-repro-ui-types.log` 和 `local-commit-repro-ui.log`。

复现分项的执行入口如下，pytest 另使用隔离临时目录和 JUnit 输出。

```powershell
python -B -m pytest -o addopts='' -q -ra --tb=short -p no:cacheprovider -n 2 apps/api/mo_api/tests/unit/repro apps/api/mo_api/tests/unit/kernel/test_approval_broker.py apps/api/mo_api/tests/unit/kernel/test_command_execution_windows.py apps/api/mo_api/tests/integration/test_repro_lifecycle_api.py apps/api/mo_api/tests/integration/test_repro_install_journey.py apps/api/mo_api/tests/integration/test_repro_recovery_api.py
python -B -m pytest -o addopts='' -q -p no:cacheprovider apps/api/mo_api/tests/unit/repro/test_environment_identity.py
npm.cmd run test:contracts
node ./node_modules/typescript/bin/tsc -p tsconfig.app.json --noEmit --incremental --tsBuildInfoFile <隔离输出路径>
node ./node_modules/vitest/vitest.mjs run --pool=threads --maxWorkers=2 --no-cache --reporter=default src/features/repro/QuestionCard.test.tsx src/features/repro/ReproPlanPanel.test.tsx src/features/repro/ReproWorkbench.test.tsx
```

提交 `d6e2912` 包含开题和科研产物的设计绑定。笔记本服务只纳入来源引用核对，科研产物保留结构提取、校验和修正的约束。面向用户的回答规则留在任务 3。隔离副本用两进程跑开题、科研产物、报告上下文和笔记本测试，124 例通过，耗时 98.56 秒。记录为 `local-commit-design-binding.log` 和 `local-commit-design-binding.xml`。

提交 `675b83c` 单独包含开题和科研产物的设计检查展示。应用类型检查和 54 例契约测试通过，开题面板与科研产物视图共 21 例通过。记录为 `local-commit-design-ui-contracts.log`、`local-commit-design-ui-types.log` 和 `local-commit-design-ui.log`。

```powershell
python -B -m pytest -o addopts='' -q -ra --tb=short -p no:cacheprovider -n 2 apps/api/mo_api/tests/integration/test_proposals_api.py apps/api/mo_api/tests/integration/test_research_artifacts_api.py apps/api/mo_api/tests/unit/test_proposal_consent.py apps/api/mo_api/tests/unit/test_proposal_playtest_fixes.py apps/api/mo_api/tests/unit/test_experiment_design_integration.py apps/api/mo_api/tests/unit/test_artifact_builders.py apps/api/mo_api/tests/unit/test_artifact_validation.py apps/api/mo_api/tests/unit/test_research_artifact_models.py apps/api/mo_api/tests/unit/test_report_context.py apps/api/mo_api/tests/unit/test_notebook_service.py
npm.cmd run test:contracts
node ./node_modules/typescript/bin/tsc -p tsconfig.app.json --noEmit --incremental --tsBuildInfoFile <隔离输出路径>
node ./node_modules/vitest/vitest.mjs run --pool=threads --maxWorkers=2 --no-cache --reporter=default src/features/proposal/ProposalPanel.test.tsx src/features/research-artifacts/ResearchArtifactsView.test.tsx
```

提交 `19a10cb` 单独包含工作流测试的等待上限调整。隔离分支用 `python -B -m pytest -o addopts='' -q --tb=short -p no:cacheprovider apps/api/mo_api/tests/unit/test_execution_service.py` 复测，23 例通过，耗时 29.34 秒。记录为 `local-commit-workflow-wait.log` 和 `local-commit-workflow-wait.xml`。

上述六项提交已登记到原仓库的本地分支。后续在同一隔离分支追加以下提交，保留六项历史。每次检查实际暂存路径、文本差异和提交文件清单。所有文件来自当前工作区的明确范围，隔离分支的代码与提示统一换行后与实测工作区一致。

| 提交 | 范围 |
|---|---|
| `0afab6f9` | 可信 uv 探测、复现批准目标与恢复提示、公开投影及定向测试 |
| `9a2fe89c` | 实验解释、开题草稿发布门禁、笔记本和科研产物接入及回归 |
| `76704a73` | Studio 实验意图、开题结构化草稿和状态展示及界面测试 |
| `87f32b1b` | 模型传输观测、隔离评测驱动、语义反例和可重跑 CPU 实验 |
| `ec1acfb1` | Windows 远程仓库预览的有限原子发布重试和回归 |

交付分支为本地 `codex/experiment-reliability`，本轮验证在 Windows 本机完成。未执行合并前的含 slow 全量门禁，未推送或合并。
