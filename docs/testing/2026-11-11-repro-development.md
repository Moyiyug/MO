# 本地复现实验开发与验收记录

日期：2026-11-11（Windows，Python 3.13.7）。基线提交 `8be80bc`，开发在 `feature/agent-kernel` 原工作区继续，保留会话开始时已有的 T1/T2 改动和用户文档。本轮未提交、推送或合并，未安装依赖；用户明确授权真实 API 验证。对应 PRD：R-001～R-004、F-007、F-009。

## 本轮交付

| 计划项 | 实际范围 |
|---|---|
| T1 | 结构化 argv/cwd；PowerShell 5.1 路径与组合错误；退出、超时、取消、验证分开；输出持续限量落盘、保留终止前证据。最终独立预热检查 2 秒超时在 3.332 秒返回；并行负载下仍可能超过 5 秒。 |
| T2 | README/测试目标，来源与命令绑定，服务端日志数值及 observation，设置/单位/名称核对，报告与结论同源；模型手填数字不作为实测。 |
| T3 | 本地/HTTPS 来源预览与快照；中文空格路径、排除/上限/链接检查；强制预检、计划 hash 与审批，批准不执行。 |
| T4 | 迁移 0020，完整公开快照与报告版本；新进程读历史、缺日志提示；执行权原子领取与心跳。 |
| T5 | 来源/计划/独立执行页面，结果与日志关联、历史修复、桌面与 390px 布局；固定真实样本连续演练与文档校准。 |
| T6 | 递归 requirements/constraints、marker/extras、pyproject/setup.cfg、src/子项目、完整 Python 范围；三类支持配置；工作区 `.venv` 重新生成计划并审批。未做安装器求解、wheel 可用性或真实 CPU ML 安装验收。 |
| T7 | 只恢复确认未进入工具的过期执行权；论文服务桥接与来源校验（离线）；带哈希的资料包与日志；六类静态样本。未知命令结果及训练断点不自动重跑，真实论文指标待独立验收。 |

接口、实现文件和完整边界见 [MO_Repro](../context/MO_Repro.md)。原调查计划保留当时结论，不倒改为本轮证据。

## 真实模型与执行

脚本：`scripts/kernel/verify_repro_local.py`。实际命令（仓库根）：

```powershell
$env:PYTHONIOENCODING='utf-8'
$env:LITELLM_LOCAL_MODEL_COST_MAP='True'
& apps/api/.venv/Scripts/python.exe -B scripts/kernel/verify_repro_local.py --live --source 'C:/Users/Admin/AppData/Local/MO/kernel-workspaces/repro-35cefec98ed4' --output 'D:/MyProject/MO/output/repro-development-2026-11-11/live-c'
```

使用已缓存且跟踪文件无修改的 micrograd，固定提交 `7bc720e951fe422b8f8814aa5aa1b64121d26b4c`。只从 README 提取已审阅的前向与梯度示例，不安装、不下载数据、不训练；缺数据例由本地小夹具构成。每例最多 24 次模型响应、估算 $0.05、210 秒；额外命令审批拒绝。数据库、会话与输出独立；Windows 工作区位于本次输出路径哈希对应的 `%LOCALAPPDATA%/MO/validation/` 目录，实际路径保存在 `environment.json`。

| 最新轮次 | run ID | 结果 | 数值与证据 | 模型响应数 | 耗时 | 估算美元 |
|---|---|---|---|---:|---:|---:|
| micrograd 1 | `6359dd7ac2d6` | 示例已验证 | 24.7041 / 138.8338 / 645.5773，3/3 项容差内，日志第 1/2/3 行 | 14 | 45.50s | 0.007738464 |
| micrograd 2 | `bec967da9668` | 示例已验证 | 同上，独立来源快照、运行与证据 | 14 | 31.42s | 0.007386384 |
| 缺少本地数据 | `37e3be700b5a` | blocked | `data/input.txt` 缺失；无有效 score 实测，不误报成功 | 13 | 26.12s | 0.004920744 |

最新一组脚本退出 0，41 次模型响应、估算 $0.020045592。脚本随后启动全新 Python 进程，三份 detail/report/bundle 均为 200，报告全文与保存文件一致。页面重启 API 后再次打开报告，三个日志链接均为 200，原文确为上述三行。

此前调试组不隐藏：live-a 第一例因精确命令只在 experiment 阶段放行而停在 needs_user；修正为 setup/smoke/experiment 同目标放行一次。live-b 两例通过、缺数据例受阻，但模型自由填写 setting 导致中间对照表缺参考值；现由最终报告从批准目标与已验证 observation 重建，live-c 的 3/3 对照已证实。live-c 最初误指向非 Git 副本，在模型调用前拒绝，改用已核对缓存目录。三组真实调用合计 121 次、估算 $0.058194288，费用是模型网关估算，不是账单。

## 兼容性分层

六类固定本地夹具由 `output/repro-development-2026-11-11/profile_matrix.py` 生成并通过实际 `probe`/`planner.resolve` 检查，退出 0。此表只表示静态解析和解释器选择，不冒充运行成功。

| 夹具 | 画像结果 | 实际执行范围 |
|---|---|---|
| 纯 Python | python-readme，可选现有 Python | 另有上述真实 micrograd 验证 |
| src layout + tests | python-tests，识别 src 与测试 | 离线画像 |
| requirements 递归 + constraints + marker | 保留约束，选兼容 Python | 离线画像 |
| pyproject + optional dependencies | 保留 `<3.13`，选现有 3.12.13 | 离线画像 |
| torch CPU ML | python-ml-cpu 候选 | 未安装 torch、未训练 |
| Python `<3.0` | 无匹配解释器，明确受阻 | 未执行 |

工作区环境另有集成用例：创建不含 pip 的真实副本式 `.venv`，通过新版本审批，重启服务后使用仅该环境提供的包完成固定目标；原报告不变。源文件、包文件、基础解释器或环境指纹变化时拒绝执行。此项不代表外部依赖安装验收。

## 本地回归

所有后端回归使用独立 `DATABASE_URL`、`RUNTIME_DIR`、`MO_KERNEL_SESSION_DIR`。未跑真实模型 pytest lane，未合并 master。下表仅记录本轮执行，后续修正会单列定向复测。

| 命令/范围 | 本轮结果 |
|---|---|
| `npm.cmd run test:contracts`（apps/web） | 54/54 通过 |
| `npm.cmd run test:unit`（apps/web） | 160 文件、916 用例通过；后续环境按钮等变更另跑定向用例 |
| `npm.cmd run test:unit -- src/features/repro` | 6 文件、25 用例通过 |
| `npm.cmd run build` | TypeScript 与生产构建通过，保留既有大 chunk 提示 |
| `npm.cmd run lint` | 1 处记忆模块规则失败，见下方基线对照 |
| 证据与内核权限验收集 | 95 通过、2 个非本机 bwrap 条件跳过 |
| `test_evidence_contract.py` 报告对照定向集 | 20 通过 |
| `test_sources.py` | 10 通过、1 个宿主不允许符号链接的用例跳过；真实 Windows junction 变化拒绝用例通过 |
| 环境修订与旧报告定向复测 | 3 通过；此前合并检查的旧“已复现”标题断言已更新为“示例已验证” |
| 临时库迁移 | 新库以及 0019→0020 均通过，保留原有复现索引 |
| 全项目快速层，排除 slow/live_model 和指定可选 adapter 文件 | 3732 通过、26 失败、9 跳过，1869.63 秒；后续原因与定向修正见下 |
| `test_smoke_runner_kernel.py` | 修正 Windows `python3` 别名假设后，2 项通过 |
| 复现、执行器、迁移等定向合并检查 | 240 通过、4 个 fixture 失败、3 个平台条件跳过；4 个失败修正后另跑 `test_repro_units.py`，29/29 通过，包含这 4 项 |

定向合并检查实际范围（仓库根，结果不与其他命令重复累计）：

```powershell
$focused = @(
  'apps/api/mo_api/tests/unit/repro',
  'apps/api/mo_api/tests/integration/test_repro_lifecycle_api.py',
  'apps/api/mo_api/tests/unit/kernel/test_command_execution_windows.py',
  'apps/api/mo_api/tests/unit/kernel/test_windows_round3.py',
  'apps/api/mo_api/tests/unit/kernel/test_sandbox_platform.py',
  'apps/api/mo_api/tests/unit/kernel/test_egress.py',
  'apps/api/mo_api/tests/unit/test_migrations.py',
  'apps/api/mo_api/tests/unit/test_db_d1_upgrade.py',
  'apps/api/mo_api/tests/unit/test_mechanism_persistence.py',
  'apps/api/mo_api/tests/unit/test_paper_repository.py'
)
& apps/api/.venv/Scripts/python.exe -m pytest -o addopts= -q -ra -p no:cacheprovider -n 2 @focused
& apps/api/.venv/Scripts/python.exe -m pytest -o addopts= -q -p no:cacheprovider apps/api/mo_api/tests/unit/repro/test_repro_units.py
& apps/api/.venv/Scripts/python.exe -m pytest -o addopts= -q -p no:cacheprovider apps/api/mo_api/tests/unit/kernel/test_smoke_runner_kernel.py
```

本轮合并检查剩余 4 项同属轻量测试对象缺 `_db_run`；补齐 `_db_step` 和 `_db_run` 两个无副作用持久化替身后全文件 29 项通过。生产执行、目标门禁与日志内容未为这些 fixture 改动而放宽。

扩大检查的实际命令：

```powershell
& apps/api/.venv/Scripts/python.exe -m pytest -o addopts= -q -ra -m 'not slow and not live_model' -p no:cacheprovider -n 4 --ignore=apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
```

26 个失败全部取出，在独立、未修改的 `8be80bc` checkout 用同一虚拟环境执行 `python -m pytest -o addopts= -q -ra -p no:cacheprovider -n 2 <26个失败nodeid>`，结果为 **16 通过、10 失败**。本次引入的 16 个测试失配分别是：4 个复现工具轻量 fixture 缺新增日志持久化方法、1 个网络执行断言仍假设输出末尾换行被剥除、11 个迁移验收仍将 head 写死为 0019。已补齐 fixture 接口、保留真实输出换行并调整仅检查网络载荷的断言、把迁移验收更新至 0020；没有降低执行或证据校验。

原有 10 个失败中，1 个与共享执行器验证有关的 Windows `python3` Store alias 测试已改用实际运行本测试的解释器并通过。剩余 9 个在当前提交基线同样失败，未改动其业务代码或夹具：

| 文件 | 用例/原因 |
|---|---|
| `test_agent_failure_copy_coverage.py` | `test_every_fail_code_has_chinese_copy`、`test_runtime_refusals_carry_user_copy`：默认 GBK 读 UTF-8 文件 |
| `test_lens_eval_quality.py` | `test_fixture_files_match_manifests_and_behave`、`test_answer_card_matches_only_its_question_and_case`：夹具文件 hash 与清单不一致 |
| `test_api_key_settings.py` | `test_persisted_encrypted_with_private_permissions`：Windows mode 438 与 POSIX 0600 不同 |
| `test_embedding_threads_priority.py` | `test_nice_applies_to_calling_thread_only`：Windows 没有 `os.setpriority` |
| `test_slot_validator_real.py` | `test_uncovered_learning_objective_attached_deterministically`、`test_fill_claim_sources_allows_richest_type_and_picks_claims`、`test_missing_required_ideas_filled_deterministically`：默认 GBK 读 UTF-8 文件 |

未重复整套快速层来掩盖原始失败数，修正后的定向检查单列；本轮没有提交，因此未运行提交前 testmon，也未运行包含 slow 的合并前全量。可选 adapter 文件按既有测试规则显式排除；本轮其他测试能够导入本机 gpt-researcher，不把旧“未安装”说明当成当前环境事实。

前端 lint 对照：在独立、未修改的 `8be80bc` checkout 使用相同依赖和规则运行 ESLint，同样只有 `src/features/agent/memory/useConversationMemoryLayer.tsx:22` 的 `react-refresh/only-export-components`。该文件与规则均未修改。它不在旧 AGENTS 的 10-22 清单内，本次按实际基线单独记录，没有把旧的 5 error/2 warning 当作当前结果。

## 页面与原始证据

浏览器实际走过带中文空格的目录预览、导入、生成计划、批准：批准后服务端 `status=approved`、`steps=[]`、`session_id=null`，页面仅出现“开始执行”。历史页先发现缺失 `tool_calls` 的渲染异常，修复并加用例；数值现在可定位步骤、展开日志。桌面 1440px 与手机 390px 没有整页横向溢出。报告统一经 `SafeMarkdown`。

原始文件保留在 git 忽略目录 `output/repro-development-2026-11-11/`：`live-{a,b,c}/results.json`、`*-run.json`、`*-report.md`、`restart-read.json`、`*-bundle.zip`，测试日志，`profile-matrix.json`，初始工作区状态/补丁。截图位于 `output/playwright/repro-final-desktop.png`、`repro-plan-mobile.png` 等。数据库、密钥、会话与原始日志不加入版本控制。

结束时 `git diff --check` 通过；本次生成且初始未修改的已跟踪 `.pyc` 已还原。临时基线 checkout 与本次 8011/5174 检查服务已清理；既有业务服务和用户文件未停止或回滚。原 micrograd 缓存仓库的跟踪文件差异仍为空。

严格超时性能仍有限制：并行回归负载下 Windows 受限执行器 2 秒 timeout 的冷启动测得 8.691 秒（保留 started/diagnostic），已预热测得 5.565 秒（子程序在被终止前未产出输出）。不能声称“所有 2 秒超时 5 秒内返回”。本轮保证有界终止、明确 timeout、已产生且已采集输出保留；后续还需优化启动和进程树终止耗时。

回归结束后单独执行 `apps/api/.venv/Scripts/python.exe -B output/repro-development-2026-11-11/timeout_probe.py`，先用同一个真实受限执行器验证解释器，再跑 2 秒超时样本：**3.332 秒返回**，outcome=timeout、exit=124，stdout 保留 `started`、stderr 保留 `diagnostic`。结果在 `windows-timeout-final.json`；这是本机这一轮达标的证据，不能抹去上面的负载限制。
