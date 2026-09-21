# MO_BUGS — 已知问题与待办清单

> 来源：Cursor 调试会话 `ad3abb`（2026-06-11）。  
> 状态标记：`已修` = 代码已落地，待 UI/集成复测；`待办` = 未修或需验证；`运维` = 非代码缺陷。

## 2026-09-21 当前核对入口

下面旧会话日志保留历史身份；当前模块状态以 Tech/DevPlan 为准。近期发现/网关问题编号继续见 [环境配置与网关核查](../MO_环境配置与网关核查.md)，当时的密钥/额度状态本轮未复测。

| 编号 | 状态 | 当前证据 | 后续方向 |
|---|---|---|---|
| CFG-001 | 待定方案 | `config.py` 的 `DEFAULT_ALLOW_*`、`WEB_SEARCH_RETRIEVER` 无生产读取；任务默认来自 TaskPermissions/前端常量 | 决定接线或去除字段；本轮先校正说明 |
| CFG-002 | 实现边界 | `main.py`/`repo_discovery.py` 只局部处理 DemoMode；TaskVectorStore 未使用 embedding 角色槽 | 不宣称全局离线/统一向量化；后续独立切片 |
| DOC-001 | 本轮已校正 | AGENTS/Tech/Process 的 M14–M16 状态、README 旧路由绑定和 env 说明已对齐代码 | 持续按日期保存当前验证，历史计划标清范围 |
| TEST-001 | 本轮已落地 | §3 10 个重复用例已删、§4 弱断言已修，对照见 [测试审计](../maintenance/2026-09-21-test-suite-audit.md) §8 | 未抽跨文件 factory；耗时需另开性能审计 |
| OPS-001 | 待维护 | Python 依赖多数未锁版本；`git ls-files runtime` 仍列出历史运行时文件 | 可复现部署与 Git 清理分别处理，不回滚用户改动 |

---

## 待执行清单（优先）

| ID | 状态 | PRD | 问题 | 证据 / 备注 | 下一步 |
|----|------|-----|------|-------------|--------|
| BUG-001 | ✅ 已修 | F-004 | **uvicorn 下执行仍可能瞬间失败**（`NotImplementedError: repo ingest failed`，~150ms） | 根因：Windows 上 `asyncio.create_subprocess_exec` 在 uvicorn 内部不可靠，即使设置 `ProactorEventLoopPolicy` 也无效。详见 FIX-011 | ✅ 全链路 UI 复测通过（2026-06-16），`POST /execute` 返回 200 EXECUTING |
| BUG-002 | 待办 | F-010 | **失败原因在前端不易发现** | 计划审阅页无 FAILED 横幅；工作流需点节点才见 `error_message` | PlanReviewPage / WorkflowPage 在 `FAILED` 时展示最近 node_events 错误摘要 |
| BUG-003 | 待办 | F-004 | **`_fail_task` 日志误导** | 所有失败都写 `node {node} rejected by user` | `execution_service._fail_task` 按真实原因写 logs |
| BUG-004 | 待办 | F-010 | **执行失败事件重复发布** | 同任务 seq 5/6/7 连续三条 `failed` | 梳理 `repo_ingest` raise → `_stream_graph` except → `_fail_task` 去重 |
| BUG-005 | 待办 | — | **全链路 E2E 未回归** | `_dbg_astream.py` 跑 12min 无输出后被 kill；astream+optuna+nni 未验证 | 用集成测试或 CI 跑单仓库 happy path（mock LLM） |
| BUG-006 | 运维 | — | **必须用 venv 启动 API** | 系统 Python 启动报 `No module named 'sqlmodel'` | 操作指南强调 `apps\api\.venv` + `--app-dir apps/api` |
| BUG-007 | 运维 | — | **`--reload` 中断进行中执行** | 写入调试文件触发 WatchFiles reload，ASGI 未完成响应 | 调试时避免改 `apps/api` 下文件；或关 reload |
| BUG-008 | 运维 | R-003 | **`DEEPSEEK_API_KEY` 未配置时 RepoCard LLM 字段弱** | 日志 `LLM inference failed for repo_card`；摄取仍成功 | `.env` 配置 key 或降级为纯确定性字段并标 `pending` |
| BUG-009 | ✅ 已修 | F-006 | **`schannel` SSL 与 HTTP 代理冲突，部分仓库 git clone 失败** | `gitingest_adapter.py` 设置 `GIT_SSL_BACKEND=openssl` 强制 git 用 OpenSSL | — |
| BUG-010 | ✅ 已修 | F-006 | **gpt-researcher 默认 LLM 配置硬编码 `openai:gpt-4.1`，DeepSeek API 拒绝** | `gpt_researcher_adapter.py` 设置 `SMART_LLM/FAST_LLM/STRATEGIC_LLM` 为 DeepSeek 模型 | — |
| BUG-011 | ✅ 已修 | F-006 | **Git LFS 仓库 git checkout 时报 smudge error** | `gitingest_adapter.py` 设置 `GIT_LFS_SKIP_SMUDGE=1` 跳过 LFS 文件下载 | — |

---

## 本会话已修（待 UI 复测）

| ID | 状态 | PRD | 问题 | 修复摘要 |
|----|------|-----|------|----------|
| FIX-001 | 已修 | F-004 | gitingest 新版返回 `tuple[str,str,str]`，第三项为拼接字符串非 dict | `gitingest_adapter._parse_gitingest_content()`；单测 `test_ingest_parses_string_content_blob` |
| FIX-002 | 已修 | F-015 | 候选仓库 description 极长导致 UI 乱码 | 后端截断 240 字 + 前端 `line-clamp-2` |
| FIX-003 | 已修 | F-004 | `REPO_INGEST_INCLUDE_PATTERNS=.md` 白名单误配 | `_normalize_glob_pattern()` → `*.md` |
| FIX-004 | 已修 | R-003 | 摄取全失败仍生成空报告 | `repo_urls` 非空且 `repo_cards` 为空时节点 FAILED |
| FIX-005 | 已修 | F-003 | `FAILED` / 报告后无法「重新生成」计划 | 状态机 + `plan_service` + `PlanReviewPage` |
| FIX-006 | 已修 | — | `AsyncSqliteSaver.from_conn_string()` 当实例用 | `aiosqlite.connect` + `AsyncSqliteSaver(conn)` |
| FIX-007 | 已修 | — | `graph.get_state()` 同步调用异步 saver | 改为 `await graph.aget_state()` |
| FIX-008 | 已修 | F-004 | `repo_ingest` except 中 `errors` 未初始化 | 循环前 `errors = list(...)` |
| FIX-009 | 已修 | — | 摄取错误信息过于模糊 | `_format_ingest_error()` 保留异常类型 |
| FIX-010 | 已修 | — | `main.py` CORS 调试中间件写 `debug-d1682d.log` | 已移除（会话 `d1682d` 埋点） |
| FIX-011 | 已修 | F-004, F-005 | **Windows `asyncio.create_subprocess_exec` 在 uvicorn 下抛 `NotImplementedError`** — 导致 `preflight_service.check_git_available()` 和 `sandbox/runner.run()` 全部失败，execute 永远 409 | 全部改用 `asyncio.to_thread(subprocess.run/Popen, ...)` 替代 asyncio 原生子进程 API。详见下文 §BUG-001 根因分析 |

---

## 已排除（非缺陷）

| 项 | 说明 |
|----|------|
| 候选仓库乱码来自调试埋点 | 埋点只写 `debug-ad3abb.log`，不进入 API/UI；根因是 GitHub `description` 过长 |
| 大仓库 ingest 耗时长 | optuna/nni 各需数十秒，属正常；非「瞬间失败」场景 |

---

## 调试产物清理记录（2026-06-11）

- [x] 移除 `gitingest_adapter` / `repo_ingest` / `plan_service` / `github_search_adapter` 中 `#region agent log`
- [x] 删除 `apps/api/_dbg_astream.py`、`apps/api/_dbg_exec_run.py`
- [ ] 可选删除根目录 `debug-ad3abb.log`、`debug-d1682d.log`（历史日志，不入库）

---

## 建议复测步骤（关闭 BUG-001）

1. `cd D:\MyProject\MO` → 激活 `apps\api\.venv`
2. `uvicorn mo_api.main:app --reload --port 8000 --app-dir apps/api`
3. 新建任务，选手动仓库 `https://github.com/pallets/click`
4. 批准 → 执行 → 确认 `repo_ingest` 完成且任务进入 `REPORT_DRAFT` 或后续状态
5. 报告生成后点「重新生成」，确认非 409

---

## BUG-001 根因分析（2026-06-16）

### 现象

```
POST /api/tasks/{id}/execute → 409 Conflict
{"detail":{"code":"preflight_failed","errors":["无法检查 git 可用性：NotImplementedError: "]}}
```

任务创建→计划→批准全流程正常（200），唯独执行时报 409，且 plan 生成的 LLM 调用也正常。

### 排查过程

1. **初始怀疑**：网络/代理问题。Clash Verge TUN 模式下 LiteLLM 价目表拉取报 SSL 错误，但 LLM 调用正常 → 排除网络。
2. **怀疑 git 未安装**：`shutil.which("git")` 返回正常路径，排除。
3. **怀疑事件循环**：`main.py` 加 `WindowsProactorEventLoopPolicy`，uvicorn 下仍无效。
4. **独立测试**：`python -c "asyncio.run(...)"` 直接跑 subprocess 成功 → 确认是 uvicorn 特定问题。
5. **最终确认**：`asyncio.create_subprocess_exec` 在 Windows uvicorn worker 进程内不可靠，
   即使 `set_event_loop_policy(WindowsProactorEventLoopPolicy())` 已执行也无效
   （uvicorn 的 loop 创建时机早于 app import 或受 `--reload` worker fork 影响）。

### 修复策略

**放弃 `asyncio.create_subprocess_exec`**，全部改用 `asyncio.to_thread` + 同步 `subprocess`：

| 文件 | 改前 | 改后 |
|------|------|------|
| `services/preflight_service.py` | `await asyncio.create_subprocess_exec("git", "--version", ...)` | `await asyncio.to_thread(subprocess.run, [git_path, "--version"], capture_output=True, timeout=10)` |
| `adapters/sandbox/runner.py` | `await asyncio.create_subprocess_exec(*args, ...)` + `asyncio.wait_for(proc.communicate(), timeout=...)` + `proc.kill()` | `await asyncio.to_thread(_execute)` 内部 `subprocess.Popen` + `communicate(timeout=...)` + `TimeoutExpired` 时 kill |

### 影响范围

- `preflight_service.check_git_available()` — 修复后 execute 正常返回 200
- `sandbox/runner.run()` — 修复后执行模式中白名单命令可正常运行
- `main.py` 中的 `WindowsProactorEventLoopPolicy` — 保留作为保险，但已非必要

### 相关测试修复

| 文件 | 改动 |
|------|------|
| `tests/unit/test_preflight_service.py` | mock 从 `asyncio.create_subprocess_exec` 改为 `subprocess.run` + `shutil.which` |
| `tests/unit/test_sandbox_guard.py` | mock 从 `asyncio.create_subprocess_exec` 改为 `subprocess.Popen` |

### 经验教训

- Windows 上异步子进程管理优先用 `asyncio.to_thread(func)` 包同步 `subprocess`，不依赖 `asyncio.create_subprocess_exec`
- 超时控制用 `subprocess.Popen.communicate(timeout=N)` → `TimeoutExpired` → `kill()` → `communicate()`，与 asyncio 语义等价
- `shutil.which("git")` 比裸传 `"git"` 更可靠（返回完整路径，避免 Windows PATH 歧义）
