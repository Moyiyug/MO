# P0-06 仓库“不存在”误判复核（`git ls-remote`）

> 阶段：P0。对应：主文档 ARCH-007 的 P0 切片。前置：无。规模：S。

## 1. 目标

gitingest 失败文本被判为 `INGEST_NOT_FOUND` 时，先用 MO 自己的 `git ls-remote` 复核一次（15 秒超时）。复核证明仓库存在，就改按 `INGEST_TRANSIENT` 处理（沿用现有“一次重试”规则）；复核失败或无法判断，保持 `INGEST_NOT_FOUND`。

## 2. 背景

- 分类函数 `_classify_ingest_failure`（`apps/api/mo_api/adapters/repo_ingest/gitingest_adapter.py:248-297`）把含 “404 / not found / repository does not exist” 的文本判为 `INGEST_NOT_FOUND`（`:280-286`），这是不可重试的终态。
- 慢网络或未认证 403 限流时，公开仓库也会得到这类文本，被误判为“不存在”（主文档 §4.7，已证实）。
- 失败后处理在 `GitingestAdapter._after_failure`（`gitingest_adapter.py:543-574`）：`INGEST_TRANSIENT` 且 `attempts == 1` 且截止时间未到时重试一次 `_run_ingest`，其余直接 `_raise_coded(code, attempts)`。
- 现有测试 `apps/api/mo_api/tests/unit/test_repo_ingest_failure.py:169-183`（`test_not_found_calls_run_ingest_once`）要求 NOT_FOUND 只拉取一次；测试里 `get_settings` 被替换为 `SimpleNamespace`（`:26-31`），`urlopen` 被禁止（`:71-78`）。

## 3. 要改的文件

| 文件 | 改动 |
|---|---|
| `apps/api/mo_api/adapters/repo_ingest/gitingest_adapter.py` | 新增 `_ls_remote_exists()`；`_after_failure` 中在 NOT_FOUND 时复核 |
| `apps/api/mo_api/tests/conftest.py` | autouse fixture：默认把复核函数替换为返回 `None`，保证离线测试不访问网络 |
| `apps/api/mo_api/tests/unit/test_repo_ingest_failure.py` | 新增 3 个测试 |

## 4. 逐步修改

1. 在 `gitingest_adapter.py` 的 `_classify_ingest_failure` 之后新增：

```python
_LS_REMOTE_TIMEOUT_SECONDS = 15


async def _ls_remote_exists(repo_url: str) -> bool | None:
    """Return True if the remote answers, False if git says it is missing, None if unknown.

    Never passes a token: only public repositories can be confirmed.
    Never logs stderr: only the boolean result is used.
    """
    import asyncio
    import subprocess

    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["git", "ls-remote", "--heads", "--", repo_url],
            capture_output=True,
            timeout=_LS_REMOTE_TIMEOUT_SECONDS,
            env=env,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode == 0:
        return True
    stderr = result.stderr.decode(errors="replace").lower()
    if "repository not found" in stderr or "not found" in stderr:
        return False
    return None
```

   说明：`os` 已在模块顶部导入（确认：`rg -n "^import os" gitingest_adapter.py`）。私有仓库未带 token 时 git 也会报 “not found”，结果为 `False`，保持原行为，不会更差。

2. 修改 `_after_failure`（在 `code = _classify_ingest_failure(...)` 之后、`INGEST_CHECKOUT_INCOMPATIBLE` 分支之前插入）：

```python
        if code == "INGEST_NOT_FOUND" and attempts == 1:
            if await _ls_remote_exists(repo_url) is True:
                logger.warning("repo ingest not-found recheck: remote reachable; treating as transient")
                code = "INGEST_TRANSIENT"
```

   - 只在 `attempts == 1` 复核，避免重试链里重复执行。
   - 日志只写固定文本，不写 URL 中可能的凭据、不写 stderr。确认模块里 logger 变量名（`rg -n "logger =|_log =" gitingest_adapter.py`），没有就用 `logging.getLogger(__name__)`。
   - 之后的 `INGEST_TRANSIENT` 分支保持不变：截止时间未到才重试一次；到期则以 `INGEST_TRANSIENT` 结束（可重试类别，比误判“不存在”更准确）。

3. `tests/conftest.py` 末尾新增：

```python
@pytest.fixture(autouse=True)
def _offline_ls_remote(monkeypatch):
    """Offline tests must not spawn git ls-remote."""
    async def _unknown(repo_url: str):
        del repo_url
        return None

    monkeypatch.setattr(
        "mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists",
        _unknown,
    )
```

## 5. 不要改动

- `_classify_ingest_failure` 的映射规则（其他测试依赖）。
- `install_gitingest_clone_timeout`、`_ingest_in_process` 的环境变量处理。
- 错误对外只暴露代码这一约束（`_assert_failure` 要求 `str(exc) == code`）。
- 不要在 `ls-remote` URL 里拼接 token。

## 6. 测试

在 `test_repo_ingest_failure.py` 增加（使用文件内已有 `_install_fake_run_ingest`、`_assert_failure`）：

```python
async def test_not_found_recheck_reachable_retries_as_transient(monkeypatch) -> None:
    async def handler(repo_url, patterns):
        raise RuntimeError("404 repository does not exist")
    calls = _install_fake_run_ingest(monkeypatch, handler)
    async def _exists(repo_url):
        return True
    monkeypatch.setattr("mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists", _exists)
    with pytest.raises(RepoIngestError) as caught:
        await GitingestAdapter().ingest(_URL, deadline=time.monotonic() + 60)
    assert len(calls) == 2
    _assert_failure(caught.value, "INGEST_NOT_FOUND", 2)   # 第二次仍 404：不再复核，保持 NOT_FOUND
```

   注意：第二次失败时 `attempts == 2`，不再复核，因此最终代码是 `INGEST_NOT_FOUND`、`attempts == 2`。如果实际结果不同，按真实控制流修正断言并在提交说明中解释。

   另加：
   - `test_not_found_recheck_missing_keeps_not_found`：`_exists` 返回 `False`，断言只拉取 1 次、代码 `INGEST_NOT_FOUND`。
   - `test_not_found_recheck_reachable_after_deadline_is_transient`：`_exists` 返回 `True`，`deadline=time.monotonic() - 1`，断言拉取 1 次、代码 `INGEST_TRANSIENT`、attempts 1。
   - 原 `test_not_found_calls_run_ingest_once` 不改，靠 conftest 的 autouse fixture（返回 `None`）保持通过。

运行：

```bash
apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_repo_ingest_failure.py apps/api/mo_api/tests/unit/test_repo_ingest_adapter.py
```

再跑全量后端离线回归。

## 7. 验收清单

- [ ] 复核为存在时，NOT_FOUND 转为 TRANSIENT 并遵守原重试规则。
- [ ] 复核为不存在或未知时，行为与改动前一致。
- [ ] 离线测试不启动 `git ls-remote`（autouse fixture）。
- [ ] 日志与异常中不出现 URL、stderr、token。
- [ ] 全量后端离线回归通过。

## 8. 回滚

回退单个提交即可；无数据、无配置变化。

## 9. Grok Build 提示词

```text
你在仓库 MO。任务 P0-06：仓库 ingest 被判 INGEST_NOT_FOUND 时，用 git ls-remote 复核一次。

1. 在 apps/api/mo_api/adapters/repo_ingest/gitingest_adapter.py 的 _classify_ingest_failure 之后新增 async def _ls_remote_exists(repo_url) -> bool | None：用 asyncio.to_thread(subprocess.run, ["git","ls-remote","--heads","--",repo_url], capture_output=True, timeout=15, env=复制 os.environ 并设 GIT_TERMINAL_PROMPT=0、GIT_ASKPASS="")。returncode 0 返回 True；stderr 含 "not found" 返回 False；超时、OSError 或其他情况返回 None。不传 token，不记录 stderr。
2. 在 GitingestAdapter._after_failure 中，code 计算之后立即加：如果 code == "INGEST_NOT_FOUND" 且 attempts == 1 且 await _ls_remote_exists(repo_url) is True，则记录一条固定文本的 warning 并把 code 改为 "INGEST_TRANSIENT"。其余逻辑不变。
3. 在 apps/api/mo_api/tests/conftest.py 增加 autouse fixture，把 mo_api.adapters.repo_ingest.gitingest_adapter._ls_remote_exists 替换为返回 None 的 async 函数，保证离线测试不执行 git。
4. 在 apps/api/mo_api/tests/unit/test_repo_ingest_failure.py 用已有 _install_fake_run_ingest 和 _assert_failure 增加三个测试：复核 True 且截止未到 → 拉取 2 次；复核 False → 拉取 1 次且 INGEST_NOT_FOUND；复核 True 但截止已过 → 拉取 1 次且 INGEST_TRANSIENT。按实际控制流核对 attempts 与最终代码。
5. 不要修改 _classify_ingest_failure 的映射、环境变量处理，不要把 token 放进 URL，不要修改原有测试。
6. 运行 apps/api/.venv/bin/python -m pytest -q -p no:cacheprovider apps/api/mo_api/tests/unit/test_repo_ingest_failure.py apps/api/mo_api/tests/unit/test_repo_ingest_adapter.py，再跑全量后端离线测试。
```
