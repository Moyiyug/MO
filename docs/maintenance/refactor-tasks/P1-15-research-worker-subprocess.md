# P1-15 网页研究改为子进程执行（不再改写父进程环境变量）

> 阶段：P1。对应：主文档 ARCH-014 §4.14。前置：P0-10（`ALLOW_PRIVATE_URLS`）、P1-02（`RETRIEVER`）——它们往交换字典里加的键会自然传给子进程。规模：M（3 个提交）。
> 新开关默认**关闭**；默认行为与现在完全相同。

## 1. 目标

`GPTResearcherAdapter.research` 目前在父进程里 `os.environ` 上做“交换→运行→恢复”，用全局 `asyncio.Lock` 串行化。这会：(1) 让同一进程里其它代码在研究期间看到被改写的环境变量；(2) 所有任务的网页研究串行。

本任务：

1. 把研究主体提取为不碰环境变量的函数 `_conduct_research`。
2. 新增子进程入口 `mo_api.adapters.paper_research.research_worker`：从 stdin 读请求，调用 `_conduct_research`，把结果 JSON 写到 stdout。
3. 新增父进程客户端：用**显式构造的环境字典**启动子进程，有超时与取消时的进程组清理。
4. 开关 `web_research_isolated_worker: bool = False`；开启后不再使用全局锁和 `_swap_env`。

## 2. 背景

- 适配器：`adapters/paper_research/gpt_researcher_adapter.py`（503 行）。
  - `_swap_env` / `_restore_env`：`:150-164`；全局锁 `_env_swap_lock()`：`:166-175`。
  - `research()`：`:423-503`。`:438-449` 计算 `fast_llm/thinking_llm` 与 `embedding_updates` 并交换环境；`:450-491` 运行 `GPTResearcher`，处理嵌入失败/无来源/无上下文，`sys.stdout` 临时替换为 `_EncodingSafeStream`；`:493-503` 组装 `WebResearchResult`。
  - 嵌入 key 的环境变量名：`:51-66` `_EMBEDDING_KEY_ENV`、`_EMBEDDING_BASE_ENV`。
- 结果模型：`adapters/paper_research/base.py:29` `WebResearchResult`（pydantic，可 `model_dump_json`）。
- 可复用的子进程模式：`adapters/repo_ingest/worker_client.py`
  - `_CHILD_ENV_KEYS`（`:58-81`）：系统/代理/证书变量白名单；`_child_env`（`:367-389`）从**空字典**开始构造环境；
  - `_kill_posix_group`（`:134`）；`_spawn`（`:391`）在 POSIX 用 `start_new_session=True`；`_api_root()`（`:173`）。
  - 子进程入口：`adapters/repo_ingest/worker.py:269` `main()` 从 stdin 读取请求。
- 调用方：`services/execution_service.py:1060` `web_adapter=GPTResearcherAdapter()`。
- 现有测试：`tests/unit/test_gpt_researcher_adapter.py`。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/adapters/paper_research/gpt_researcher_adapter.py` | 提取 `_conduct_research`；`research()` 按开关分流 |
| 新建 `apps/api/mo_api/adapters/paper_research/research_worker.py` | 子进程入口 |
| 新建 `apps/api/mo_api/adapters/paper_research/research_worker_client.py` | 父进程客户端 |
| `apps/api/mo_api/config.py` | `web_research_isolated_worker`、`web_research_worker_timeout_seconds` |
| `.env.example` | 注释 |
| 新建 `apps/api/mo_api/tests/unit/test_research_worker.py` | 测试 |

## 4. 逐步修改

### 提交 1：纯重构，提取 `_conduct_research`

把 `research()` 中 `:450`（`dashscope_api_key = _remember_dashscope_api_key()`）到 `:503`（`return WebResearchResult(...)`）的逻辑搬进模块级函数，**不包含**锁和 `_swap_env/_restore_env`：

```python
async def _conduct_research(query: str, report_type: str) -> WebResearchResult:
    """Run gpt-researcher with the current process environment. Never edits os.environ."""
    from gpt_researcher import GPTResearcher

    dashscope_api_key = _remember_dashscope_api_key()
    previous_stdout = sys.stdout
    safe_stdout = _EncodingSafeStream(previous_stdout)
    sys.stdout = safe_stdout
    researcher = None
    observer: _EmbeddingCallObserver | None = None
    try:
        try:
            ... 原 :457-482 的 try 主体与 except 分支，原样搬过来 ...
        finally:
            sys.stdout = previous_stdout
    finally:
        _restore_dashscope_api_key(dashscope_api_key)
    codes = ["LOG_ENCODING_FAILED"] if safe_stdout.failed else []
    return WebResearchResult(... 原 :494-503 ...)
```

`research()` 变成：

```python
    async def research(self, query: str, *, report_type: str = "research_report") -> WebResearchResult:
        try:
            import gpt_researcher  # noqa: F401
        except ImportError as exc:
            raise PaperResearchError(
                "gpt-researcher is not installed; add gpt-researcher to requirements"
            ) from exc
        updates = self._env_updates()
        async with _env_swap_lock():
            previous_env = _swap_env(updates)
            try:
                return await _conduct_research(query, report_type)
            finally:
                _restore_env(previous_env)

    def _env_updates(self) -> dict[str, str]:
        fast_llm, thinking_llm = self._role_llm_env()
        supported = _supported_embedding_providers()
        embedding_updates = _embedding_env_updates(self._embedding_profile(), supported)
        return {
            "FAST_LLM": fast_llm,
            "SMART_LLM": thinking_llm,
            "STRATEGIC_LLM": thinking_llm,
            **embedding_updates,
            # P0-10 / P1-02 若已合入，它们新增的 ALLOW_PRIVATE_URLS、RETRIEVER 也放在这里
        }
```

注意：原来 `return` 在 `finally: _restore_env` 之后执行；重构后 `return await ...` 在 `finally` 之前求值，效果相同（恢复发生在函数返回前）。现有测试若 monkeypatch 了 `GPTResearcher`（`rg -n "GPTResearcher" tests/unit/test_gpt_researcher_adapter.py`），确认它们 patch 的是 `gpt_researcher.GPTResearcher`（函数内导入，patch 模块属性仍生效）。**这个提交后全部现有测试必须原样通过。**

### 提交 2：子进程入口与客户端

`research_worker.py`：

```python
"""Child entry: python -m mo_api.adapters.paper_research.research_worker

Reads {"query","report_type"} JSON from stdin; writes one result JSON line to the
original stdout. Library logs go to stderr so they never corrupt the result.
"""

from __future__ import annotations

import asyncio
import json
import sys

_MAX_REQUEST = 64 * 1024


def main() -> int:
    result_stream = sys.stdout
    sys.stdout = sys.stderr            # gpt-researcher prints progress; keep stdout clean
    raw = sys.stdin.read(_MAX_REQUEST + 1)
    if len(raw) > _MAX_REQUEST:
        result_stream.write(json.dumps({"error": "RESEARCH_WORKER_BAD_REQUEST"}) + "\n")
        return 2
    try:
        request = json.loads(raw)
        query = str(request["query"])
        report_type = str(request.get("report_type") or "research_report")
    except (ValueError, KeyError, TypeError):
        result_stream.write(json.dumps({"error": "RESEARCH_WORKER_BAD_REQUEST"}) + "\n")
        return 2

    from .base import PaperResearchError
    from .gpt_researcher_adapter import _conduct_research, _sanitize_error

    try:
        result = asyncio.run(_conduct_research(query, report_type))
    except PaperResearchError as exc:
        result_stream.write(json.dumps({"error": _sanitize_error(str(exc))}) + "\n")
        return 1
    except Exception as exc:  # noqa: BLE001
        result_stream.write(json.dumps({"error": _sanitize_error(str(exc))}) + "\n")
        return 1
    result_stream.write(json.dumps({"result": json.loads(result.model_dump_json())}) + "\n")
    result_stream.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

（`PaperResearchError` 的实际定义位置用 `rg -n "class PaperResearchError" apps/api/mo_api` 确认，按实际路径导入。）

`research_worker_client.py`：

```python
"""Spawn the research worker with an explicit env dict. The parent os.environ is never written."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys

from ..repo_ingest.worker_client import _CHILD_ENV_KEYS, _api_root, _kill_posix_group
from .base import PaperResearchError, WebResearchResult

WORKER_MODULE = "mo_api.adapters.paper_research.research_worker"
# Provider credentials and endpoints gpt-researcher / langchain read from the environment.
_PASS_THROUGH_PREFIXES = (
    "OPENAI_", "DEEPSEEK_", "DASHSCOPE_", "QWEN_", "TAVILY_", "AZURE_OPENAI_",
    "OLLAMA_", "OPENROUTER_", "VOYAGE_", "AIMLAPI_", "MINIMAX_", "ANTHROPIC_",
    "SEARX_", "SERPER_", "SERPAPI_", "SEARCHAPI_", "BING_", "GOOGLE_", "BRAVE_", "EXA_",
)
_MAX_STDOUT = 2 * 1024 * 1024


def child_env(updates: dict[str, str]) -> dict[str, str]:
    env: dict[str, str] = {}
    for name in _CHILD_ENV_KEYS:
        if name in os.environ:
            env[name] = os.environ[name]
    for name, value in os.environ.items():
        if name.startswith(_PASS_THROUGH_PREFIXES):
            env[name] = value
    env["PYTHONPATH"] = _api_root()
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(updates)
    return env


class ResearchWorkerClient:
    def __init__(self, *, argv: list[str] | None = None, timeout_seconds: float = 900.0) -> None:
        self._argv = argv or [sys.executable, "-m", WORKER_MODULE]
        self._timeout = timeout_seconds

    async def run(self, query: str, report_type: str, updates: dict[str, str]) -> WebResearchResult:
        payload = json.dumps({"query": query, "report_type": report_type}).encode("utf-8")
        proc = subprocess.Popen(
            self._argv,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            shell=False, env=child_env(updates), cwd=_api_root(),
            **({} if sys.platform == "win32" else {"start_new_session": True}),
        )
        try:
            stdout, _stderr = await asyncio.to_thread(proc.communicate, payload, self._timeout)
        except subprocess.TimeoutExpired:
            self._kill(proc)
            raise PaperResearchError("RESEARCH_WORKER_TIMEOUT") from None
        except BaseException:              # includes asyncio.CancelledError
            self._kill(proc)
            raise
        return self._parse(stdout)

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        if sys.platform == "win32":
            proc.kill()
        else:
            _kill_posix_group(proc)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    @staticmethod
    def _parse(stdout: bytes | None) -> WebResearchResult:
        if not stdout or len(stdout) > _MAX_STDOUT:
            raise PaperResearchError("RESEARCH_WORKER_FAILED")
        try:
            data = json.loads(stdout.decode("utf-8").strip().splitlines()[-1])
        except (ValueError, IndexError, UnicodeDecodeError):
            raise PaperResearchError("RESEARCH_WORKER_FAILED") from None
        if "error" in data:
            raise PaperResearchError(str(data["error"])[:500])
        return WebResearchResult.model_validate(data["result"])
```

客户端代码（`child_env`、并发两次 `run` 父进程环境不变、错误、非 JSON、超时）已用假 worker 离线验证通过。

注意：
- 取消时 `asyncio.to_thread` 里的 `communicate` 线程仍在阻塞，`_kill` 让子进程退出后它会自然返回；不要等待它。
- Windows 上没有进程组清理（gpt-researcher 若启动浏览器类孙进程可能残留）；开关默认关闭，Windows 下启用前需验证，或复用 `worker_client.py` 的 Job Object 代码（`_job_create/_job_assign`）。
- `_kill_posix_group` 的签名以 `worker_client.py:134` 为准。

### 提交 3：开关接线

`config.py`：

```python
    web_research_isolated_worker: bool = False
    web_research_worker_timeout_seconds: int = Field(default=900, ge=30, le=3600)
```

`research()` 在 `updates = self._env_updates()` 之后：

```python
        if bool(getattr(get_settings(), "web_research_isolated_worker", False)):
            client = ResearchWorkerClient(
                timeout_seconds=float(getattr(get_settings(), "web_research_worker_timeout_seconds", 900))
            )
            return await client.run(query, report_type, updates)
```

（`get_settings` 若未导入则 `from ...config import get_settings`；用 `getattr` 是因为部分测试用简化的 settings 桩，见 P0-10。）`.env.example` 加：`# WEB_RESEARCH_ISOLATED_WORKER=false  # true: run gpt-researcher in a child process with an explicit env`。P1-01 的配置消费测试会自动覆盖新字段（它们在代码中被读取）。

## 5. 不要改动

- `_swap_env/_restore_env/_env_swap_lock`（关闭开关时仍使用）。
- `_embedding_env_updates`、`_role_llm_env` 的逻辑与返回值。
- `repo_ingest/worker_client.py`（只导入，不修改）。
- 不在测试中调用真实 gpt-researcher、真实模型或网络。
- 不把任何密钥写入日志、错误信息或测试快照；子进程错误一律经 `_sanitize_error`。

## 6. 测试

`test_research_worker.py`（全部离线；用 `[sys.executable, "-c", 脚本]` 作为假 worker）：

1. `child_env`：父进程设 `OPENAI_API_KEY=x`、`UNRELATED_SECRET=y`（monkeypatch.setenv），结果含前者、不含后者；`updates` 覆盖同名键。
2. 成功路径：假 worker 读取 stdin 并输出 `{"result": {"report":"r","sources":[{"url":"https://example.com"}],"status":"complete"}}`（`WebSource` 字段按 `base.py` 实际定义调整），`run()` 返回 `status=="complete"`。
3. 子进程看到交换值：假 worker 输出 `os.environ["FAST_LLM"]` 放在 `report` 中，断言等于传入值。
4. **父进程环境不变**：用 `asyncio.gather` 并发两个 `run()`（不同 `FAST_LLM`），期间和之后断言 `os.environ.get("FAST_LLM")` 与开始前相同，且两个结果各自正确。
5. 错误：假 worker 输出 `{"error":"boom"}` → `PaperResearchError("boom")`；输出非 JSON → `RESEARCH_WORKER_FAILED`。
6. 超时：假 worker `time.sleep(30)`，`timeout_seconds=0.5` → `RESEARCH_WORKER_TIMEOUT`，且进程已退出（`proc.poll() is not None`，可通过包装 `subprocess.Popen` 记录实例）。
7. worker 入口：monkeypatch `gpt_researcher_adapter._conduct_research` 为返回固定结果的协程，monkeypatch `sys.stdin`/`sys.stdout` 为 `io.StringIO`，调用 `research_worker.main()`，断言输出一行 JSON 且返回 0。
8. 适配器分流：开关为 True 时 monkeypatch `ResearchWorkerClient.run` 并断言被调用、`_swap_env` 未被调用；开关为 False 时行为同现有测试。

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_research_worker.py apps/api/mo_api/tests/unit/test_gpt_researcher_adapter.py
apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
```

（第一条是第 0 级，每一步都跑；第二条是第 1 级，每次提交前跑。本任务不满足第 2 级触发条件，快速层与全量由 CI 负责。）

## 7. 验收清单

- [ ] 提交 1 后现有测试零改动全部通过。
- [ ] 开关关闭：行为与改动前一致。
- [ ] 开关开启：父进程 `os.environ` 在研究期间与之后都不变（并发测试证明）；不再获取全局锁。
- [ ] 无关环境变量不会传给子进程。
- [ ] 超时与取消会结束子进程。
- [ ] 真实联网验证（需用户授权付费调用）列为后续事项，不在本任务执行。

## 8. 回滚

`WEB_RESEARCH_ISOLATED_WORKER=false`（默认）即回到进程内路径；或回退提交 3/2。提交 1 是纯重构，可单独保留。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P1-15：网页研究可选在子进程中执行，父进程不再改写 os.environ。默认关闭。
完整代码在 docs/maintenance/refactor-tasks/P1-15-research-worker-subprocess.md §4。

第 1 步（纯重构）：在 adapters/paper_research/gpt_researcher_adapter.py 中，把 research() 里交换环境之后的研究主体提取为模块级 async def _conduct_research(query, report_type) -> WebResearchResult（不碰 os.environ），把环境字典的计算提取为 self._env_updates()。research() 仍然 加锁→_swap_env→await _conduct_research→_restore_env。现有测试必须一字不改全部通过。提交。
第 2 步：新建 research_worker.py（子进程入口：stdout 先重定向到 stderr，最后把一行 {"result":...} 或 {"error":...} JSON 写到原 stdout）和 research_worker_client.py（child_env 从空字典构造：系统白名单 + 供应商前缀 + updates；Popen + asyncio.to_thread(communicate, timeout)；超时/取消时杀进程组）。写 tests/unit/test_research_worker.py 用例 1–7（用 sys.executable -c 的假 worker，不联网）。提交。
第 3 步：config.py 加 web_research_isolated_worker=False 与 web_research_worker_timeout_seconds=900；research() 在开关为 True 时调用 ResearchWorkerClient.run 并直接返回。补用例 8，更新 .env.example。提交。

约束：不修改 _swap_env/_restore_env/_env_swap_lock、_embedding_env_updates、repo_ingest/worker_client.py；不调用真实 gpt-researcher 或网络；错误信息必须经过 _sanitize_error，不得输出密钥。
每一步只运行 test_research_worker.py 与 test_gpt_researcher_adapter.py；每次提交前运行：apps/api/.venv/bin/python -m pytest -q --testmon --testmon-forceselect -m "not live_model" -n 2
```
