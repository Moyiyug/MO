"""gitingest 仓库摄取适配器（MO_Backend §7.2）。"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time

import httpx
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from ...config import get_settings
from ...models.repo import RepoDigest
from .base import RepoIngestAdapter

logger = logging.getLogger(__name__)


class RepoIngestError(Exception):
    """仓库摄取失败。分类失败的公开文本只有安全代码。"""

    code = "INGEST_FAILED"
    attempts = 1

    def __init__(
        self,
        message: str = "",
        *,
        code: str | None = None,
        attempts: int | None = None,
    ) -> None:
        if code is not None:
            self.code = code
        if attempts is not None:
            self.attempts = attempts
        super().__init__(message or self.code)


class _CodedIngestError(RepoIngestError):
    def __init__(self, *, attempts: int = 1) -> None:
        super().__init__(self.code, attempts=attempts)


class RepoIngestTimeout(_CodedIngestError):
    """网络或 clone 超时。不再发起第二次拉取。"""

    code = "INGEST_TIMEOUT"


class RepoIngestSizeLimit(_CodedIngestError):
    """内容超过体积上限。不再发起第二次拉取。"""

    code = "INGEST_CONTENT_LIMIT"


class RepoIngestNotFound(_CodedIngestError):
    code = "INGEST_NOT_FOUND"


class RepoIngestForbidden(_CodedIngestError):
    code = "INGEST_FORBIDDEN"


class RepoIngestInvalid(_CodedIngestError):
    code = "INGEST_INVALID"


class RepoIngestTransient(_CodedIngestError):
    code = "INGEST_TRANSIENT"


class RepoIngestCheckoutIncompatible(_CodedIngestError):
    code = "INGEST_CHECKOUT_INCOMPATIBLE"


class RepoIngestResultUnknown(_CodedIngestError):
    code = "INGEST_RESULT_UNKNOWN"


_CLONE_ORIGINAL = None
_RUN_ORIGINAL = None
_INSTALLED_CLONE_TIMEOUT: int | None = None


class _ProxiedHttpx:
    """httpx facade for gitingest whose AsyncClient picks up the saved network settings."""

    def __getattr__(self, name: str):
        return getattr(httpx, name)

    @staticmethod
    def AsyncClient(*args, **kwargs):  # noqa: N802 - mirrors httpx API
        from ...services import network_config

        return httpx.AsyncClient(*args, **network_config.httpx_kwargs(**kwargs))


def install_gitingest_clone_timeout(seconds: int) -> None:
    """Replace gitingest's import-time 60s clone wait and its 300s git command cap."""
    global _CLONE_ORIGINAL, _RUN_ORIGINAL, _INSTALLED_CLONE_TIMEOUT

    seconds = int(seconds)
    if _INSTALLED_CLONE_TIMEOUT == seconds:
        return
    import gitingest.clone as clone_mod
    import gitingest.entrypoint as entry_mod
    import gitingest.utils.git_utils as git_utils
    from gitingest.utils.timeout_wrapper import async_timeout

    if _CLONE_ORIGINAL is None:
        original = clone_mod.clone_repo
        while getattr(original, "__wrapped__", None) is not None:
            original = original.__wrapped__
        _CLONE_ORIGINAL = original
    if _RUN_ORIGINAL is None:
        _RUN_ORIGINAL = git_utils.run_command

    wrapped = async_timeout(seconds)(_CLONE_ORIGINAL)
    clone_mod.clone_repo = wrapped
    entry_mod.clone_repo = wrapped

    async def run_command(*args: str) -> tuple[bytes, bytes]:
        import asyncio
        import subprocess

        from ...services import network_config

        argv = list(args)
        if argv and argv[0] == "git":
            # Settings → 网络: same proxy for clone/fetch as for the httpx clients.
            argv = ["git", *network_config.git_config_args(), *argv[1:]]
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                argv,
                capture_output=True,
                timeout=seconds,
                env=network_config.subprocess_env(),
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Command timed out after {seconds} seconds") from exc
        if result.returncode != 0:
            detail = result.stderr.decode(errors="replace").strip()
            raise RuntimeError(f"Command failed: {detail}")
        return result.stdout, result.stderr

    git_utils.run_command = run_command
    clone_mod.run_command = run_command
    git_utils.httpx = _ProxiedHttpx()  # check_repo_exists: honour Settings → 网络 proxy
    _INSTALLED_CLONE_TIMEOUT = seconds


_FAILURE_TYPES: dict[str, type[_CodedIngestError]] = {
    "INGEST_TIMEOUT": RepoIngestTimeout,
    "INGEST_CONTENT_LIMIT": RepoIngestSizeLimit,
    "INGEST_NOT_FOUND": RepoIngestNotFound,
    "INGEST_FORBIDDEN": RepoIngestForbidden,
    "INGEST_INVALID": RepoIngestInvalid,
    "INGEST_TRANSIENT": RepoIngestTransient,
    "INGEST_CHECKOUT_INCOMPATIBLE": RepoIngestCheckoutIncompatible,
    "INGEST_RESULT_UNKNOWN": RepoIngestResultUnknown,
}
_STATUS_CODE = re.compile(r"\b(401|403|404|502|503|504)\b")


def _raise_coded(code: str, attempts: int) -> None:
    logger.warning("repo ingest failed code=%s", code)
    failure = _FAILURE_TYPES.get(code, RepoIngestResultUnknown)
    raise failure(attempts=attempts) from None


class RepoIngestWorkerError(RepoIngestError):
    """父进程可见的 worker 失败。消息只有安全代码，不含 stderr 或路径。"""

    def __init__(self, code: str) -> None:
        super().__init__(code, code=code)


def _normalize_glob_pattern(pattern: str) -> str:
    """将 `.md` 规范为 `*.md`，避免白名单误配导致摄取为空。"""
    p = pattern.strip()
    if not p or "*" in p:
        return p
    if p.startswith("."):
        return f"*{p}"
    return p


_FILE_BLOCK_RE = re.compile(
    r"={40,}\s*\nFILE:\s*(.+?)\s*\n={40,}\s*\n",
    re.MULTILINE,
)

_RAW_FALLBACK_FILES: tuple[str, ...] = (
    "README.md",
    "README.rst",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "requirements.txt",
    "package.json",
    "LICENSE",
    "LICENSE.md",
    "docs/index.md",
    "docs/docs/index.md",
)

_RAW_FALLBACK_BRANCHES: tuple[str, ...] = ("main", "master")
_RAW_FALLBACK_FILE_BYTES = 250_000


def _parse_gitingest_content(raw: str | dict[str, str]) -> dict[str, str]:
    """兼容 gitingest 新版（content 为拼接字符串）与旧版（path→text 字典）。"""
    if isinstance(raw, dict):
        return dict(raw)
    if not isinstance(raw, str) or not raw.strip():
        return {}

    parts = _FILE_BLOCK_RE.split(raw)
    if len(parts) < 3:
        return {"_ingest.txt": raw.strip()}

    files: dict[str, str] = {}
    i = 1
    while i + 1 < len(parts):
        path = parts[i].strip()
        body = parts[i + 1].strip()
        if path:
            files[path] = body
        i += 2
    return files or {"_ingest.txt": raw.strip()}


def _format_ingest_error(exc: BaseException, token: str | None = None) -> str:
    msg = str(exc).strip()
    if not msg:
        # 无消息异常（如 NotImplementedError()）— 保留类型名加建议
        msg = (
            f"{type(exc).__name__}（无详细消息）。"
            "可能是底层依赖缺失（如 git 未安装）或网络不通。"
            "请确认：1) git 已安装且在 PATH 中；2) 可以正常访问 GitHub；"
            "3) DEEPSEEK_API_KEY 已配置（若模型调用需要）。"
        )
    return _sanitize_error(msg, token)


def _sanitize_error(message: str, token: str | None = None) -> str:
    text = message or "repo ingest failed"
    if token:
        text = text.replace(token, "[REDACTED]")
    text = re.sub(
        r"(?i)Authorization:\s*Basic\s+[A-Za-z0-9+/=]+",
        "Authorization: Basic [REDACTED]",
        text,
    )
    text = re.sub(r"ghp_[A-Za-z0-9]+", "[REDACTED]", text)
    text = re.sub(r"github_pat_[A-Za-z0-9_]+", "[REDACTED]", text)
    text = re.sub(r"(?i)(token|api[_-]?key)\s*[:=]\s*\S+", r"\1=[REDACTED]", text)
    return text[:500]


# Large repos (llama.cpp: ~89 MB, 40 MB of it docs/ops/*.csv) exceed the byte budget.
# Instead of failing the whole repo, drop low-value material first so the core source
# paths stay indexed. Over budget, all tier-3 files (docs/vendor/data) are dropped. Tier 0 is kept last; returns None only when tier 0 alone overflows.
_LOW_VALUE_DIRS = frozenset({
    "docs", "doc", "documentation", "vendor", "third_party", "thirdparty", "3rdparty",
    "external", "extern", "deps", "datasets", "data", "assets", "media", "models",
    "site", "website", "dist", "build", ".github",
})
_AUX_DIRS = frozenset({
    "tests", "test", "testing", "benches", "bench", "benchmark", "benchmarks",
    "examples", "example", "demo", "demos", "samples", "scripts", "tools", "ci",
})
_DATA_EXT = (
    ".csv", ".tsv", ".json", ".jsonl", ".txt", ".svg", ".ipynb", ".lock", ".gguf",
    ".bin", ".dat", ".log", ".html", ".xml", ".yaml", ".yml", ".pdf",
)
_KEEP_ROOT = ("readme", "license", "setup.py", "pyproject.toml", "cmakelists.txt")
_SINGLE_FILE_SOFT_CAP = 1_000_000
# First line of RepoDigest.summary when the budget fit dropped files; read by the explainer.
TRIM_MARKER = "MO_TRIMMED:"


def _content_tier(path: str, size: int) -> int:
    lower = path.replace("\\", "/").lower()
    parts = lower.split("/")
    name = parts[-1]
    if len(parts) == 1 and name.startswith(_KEEP_ROOT):
        return 0
    if (len(parts) > 1 and parts[0] in _LOW_VALUE_DIRS) or name.endswith(_DATA_EXT):
        return 3
    if size > _SINGLE_FILE_SOFT_CAP:
        return 3
    if len(parts) > 1 and parts[0].startswith("."):
        return 3
    if (
        (len(parts) > 1 and parts[0] in _AUX_DIRS)
        or any(p in _AUX_DIRS or p in _LOW_VALUE_DIRS for p in parts[1:-1])
        or name.startswith("test_")
    ):
        return 2
    if name.endswith((".md", ".rst", ".cfg", ".toml", ".ini", ".cmake")):
        return 1
    return 0


def fit_content_to_budget(
    content: dict[str, str], max_bytes: int
) -> tuple[dict[str, str], int] | None:
    sizes = {k: len(v.encode("utf-8", errors="ignore")) for k, v in content.items()}
    total = sum(sizes.values())
    if total <= max_bytes:
        return dict(content), 0
    # Drop highest tier first; inside a tier, largest files first.
    order = sorted(content, key=lambda k: (-_content_tier(k, sizes[k]), -sizes[k], k))
    dropped: set[str] = set()
    for path in order:
        # Once over budget, all tier-3 material goes, not just enough to squeeze under.
        if total <= max_bytes and _content_tier(path, sizes[path]) < 3:
            break
        if _content_tier(path, sizes[path]) == 0:
            break
        dropped.add(path)
        total -= sizes[path]
    if total > max_bytes:
        # Last resort: core files of minority top-level dirs (vLLM: rust/, csrc/)
        # go before the main package; the largest top-level dir is never cut.
        by_top: dict[str, int] = {}
        for k in content:
            if k not in dropped:
                top = k.split("/")[0] if "/" in k else ""
                by_top[top] = by_top.get(top, 0) + sizes[k]
        main_top = max(by_top, key=lambda t: by_top[t])
        for top in sorted(by_top, key=lambda t: by_top[t]):
            if total <= max_bytes:
                break
            if top in ("", main_top):
                continue
            for k in content:
                if k not in dropped and k.startswith(top + "/"):
                    dropped.add(k)
                    total -= sizes[k]
    if total > max_bytes:
        return None
    kept = {k: v for k, v in content.items() if k not in dropped}
    if not any(_content_tier(k, sizes[k]) <= 1 for k in kept):
        return None
    return kept, len(dropped)


# The worker publishes the digest as canonical JSON and the client rejects a
# candidate above max_bytes + 2 MiB (WORKER_RESULT_INVALID). JSON escaping of code
# (newlines, quotes, backslashes) adds ~5-10%, so a digest fitted to exactly
# max_bytes of raw text (vLLM: 50MB) was rejected after ingest. Fit to the envelope.
ENVELOPE_SLACK_BYTES = 2_097_152


def _serialized_size(content: dict[str, str], summary: str, tree: str) -> int:
    import json as _json

    body = _json.dumps(
        {"content": content, "summary": summary, "tree": tree},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return len(body.encode("utf-8", errors="ignore")) + 1024


def fit_digest_to_envelope(
    content: dict[str, str], max_bytes: int, summary: str = "", tree: str = ""
) -> tuple[dict[str, str], int] | None:
    limit = max_bytes + ENVELOPE_SLACK_BYTES
    target = max_bytes
    for _ in range(6):
        fitted = fit_content_to_budget(content, target)
        if fitted is None:
            return None
        kept, _dropped = fitted
        marker = f"{TRIM_MARKER} kept={len(kept)} dropped={len(content) - len(kept)}\n"
        if _serialized_size(kept, marker + summary, tree) <= limit:
            return kept, len(content) - len(kept)
        target = int(target * 0.9)
    return None


def _deadline_open(deadline: float | None) -> bool:
    if isinstance(deadline, bool) or not isinstance(deadline, (int, float)):
        return False
    return time.monotonic() < float(deadline)


def _classify_ingest_failure(message: str) -> str:
    """Map an upstream sentence to one safe code. The sentence is not returned."""
    lower = (message or "").lower()
    if any(
        marker in lower
        for marker in (
            "cannot create directory",
            "filename too long",
            "path too long",
            "long path",
        )
    ):
        return "INGEST_CHECKOUT_INCOMPATIBLE"
    if "exceeds max size" in lower:
        return "INGEST_CONTENT_LIMIT"
    if any(
        marker in lower
        for marker in (
            "empty url",
            "invalid repository",
            "invalid repo",
            "invalid input",
        )
    ):
        return "INGEST_INVALID"
    statuses = set(_STATUS_CODE.findall(lower))
    if (
        "401" in statuses
        or "403" in statuses
        or "access denied" in lower
        or "forbidden" in lower
    ):
        return "INGEST_FORBIDDEN"
    if (
        "404" in statuses
        or "not found" in lower
        or "repository does not exist" in lower
    ):
        return "INGEST_NOT_FOUND"
    if statuses & {"502", "503", "504"}:
        return "INGEST_TRANSIENT"
    if "timed out" in lower or "timeout" in lower:
        return "INGEST_TIMEOUT"
    if (
        "connection reset" in lower
        or "temporary dns" in lower
        or "temporary failure in name resolution" in lower
    ):
        return "INGEST_TRANSIENT"
    return "INGEST_RESULT_UNKNOWN"


_LS_REMOTE_TIMEOUT_SECONDS = 15


async def _ls_remote_exists(repo_url: str) -> bool | None:
    """Return True if the remote answers, False if git says it is missing, None if unknown.

    Never passes a token: only public repositories can be confirmed.
    Never logs stderr: only the boolean result is used.
    """
    import asyncio
    import subprocess

    from ...services import network_config

    env = network_config.subprocess_env()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_ASKPASS"] = ""
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["git", *network_config.git_config_args(), "ls-remote", "--heads", "--", repo_url],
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


def _owner_repo(repo_url: str) -> tuple[str, str] | None:
    parsed = urlparse(repo_url)
    if parsed.netloc.lower() != "github.com":
        return None
    parts = parsed.path.strip("/").removesuffix(".git").split("/")
    if len(parts) < 2:
        return None
    return parts[0], parts[1]


def _open_url(request: Request, timeout: float):
    """urlopen honouring Settings → 网络 (http(s) proxies; direct mode ignores env proxies)."""
    from urllib.request import ProxyHandler, build_opener

    from ...services import network_config

    proxy = network_config.effective_proxy()
    if proxy and proxy.startswith(("http://", "https://")):
        return build_opener(ProxyHandler({"http": proxy, "https": proxy})).open(request, timeout=timeout)
    if network_config.current().mode == "direct":
        return build_opener(ProxyHandler({})).open(request, timeout=timeout)
    return urlopen(request, timeout=timeout)


def _fetch_raw_file(url: str, token: str | None = None) -> str | None:
    headers = {"User-Agent": "MO-repo-ingest"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    with _open_url(request, timeout=20) as response:
        status = getattr(response, "status", 200)
        if status >= 400:
            return None
        data = response.read(_RAW_FALLBACK_FILE_BYTES + 1)
    if not data:
        return None
    return data[:_RAW_FALLBACK_FILE_BYTES].decode("utf-8", errors="replace")


async def _raw_github_fallback_digest(
    repo_url: str,
    *,
    token: str | None = None,
    max_bytes: int,
) -> RepoDigest | None:
    owner_repo = _owner_repo(repo_url)
    if owner_repo is None:
        return None

    owner, repo = owner_repo
    for branch in _RAW_FALLBACK_BRANCHES:
        content: dict[str, str] = {}
        for path in _RAW_FALLBACK_FILES:
            url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
            try:
                text = await asyncio.to_thread(_fetch_raw_file, url, token)
            except Exception:
                continue
            if text:
                content[path] = text

            total_size = sum(
                len(value.encode("utf-8", errors="ignore"))
                for value in content.values()
            )
            if total_size >= max_bytes:
                break

        if content:
            tree = "\n".join(sorted(content))
            summary = (
                "Raw GitHub fallback ingest; fetched key public files after "
                "git checkout failed on local filesystem paths. "
                f"Branch: {branch}; files: {', '.join(sorted(content))}."
            )
            return RepoDigest(
                summary=summary,
                tree=tree,
                content=content,
                source_uri=repo_url,
            )

    return None


def _isolated_worker_enabled() -> bool:
    from .worker_client import isolated_worker_enabled

    return isolated_worker_enabled()


class GitingestAdapter(RepoIngestAdapter):
    def __init__(
        self,
        *,
        max_bytes: int | None = None,
        exclude_patterns: str | None = None,
        include_patterns: str | None = None,
    ) -> None:
        # A complete request already carries the limits. Do not reload .env.
        resolved_max = max_bytes
        resolved_exclude = exclude_patterns
        resolved_include = include_patterns
        if (
            resolved_max is None
            or resolved_exclude is None
            or resolved_include is None
        ):
            settings = get_settings()
            if resolved_max is None:
                resolved_max = settings.repo_ingest_max_bytes
            if resolved_exclude is None:
                resolved_exclude = settings.repo_ingest_exclude_patterns
            if resolved_include is None:
                resolved_include = getattr(
                    settings, "repo_ingest_include_patterns", ""
                )
        self._max_bytes = resolved_max
        patterns = resolved_exclude or ""
        self._exclude_patterns = [
            _normalize_glob_pattern(p)
            for p in patterns.split(",")
            if p.strip()
        ]
        include_raw = resolved_include or ""
        self._include_patterns = (
            [
                _normalize_glob_pattern(p)
                for p in include_raw.split(",")
                if p.strip()
            ]
            if include_raw
            else []
        )

    async def ingest(
        self,
        repo_url: str,
        *,
        token: str | None = None,
        attempt_dir: str | None = None,
        settings_snapshot: dict | None = None,
        deadline: float | None = None,
        task_id: str | None = None,
        snapshot_base: str | None = None,
        worker_client: object | None = None,
    ) -> RepoDigest:
        # 显式 worker 或开关打开时走子进程。默认开关关闭，节点仍走进程内路径。
        # 进程内路径会改子进程才该碰的 Git 环境；不要把这段丢进父进程线程池。
        if worker_client is not None or _isolated_worker_enabled():
            return await self._ingest_via_worker(
                repo_url,
                token=token,
                attempt_dir=attempt_dir,
                settings_snapshot=settings_snapshot,
                deadline=deadline,
                task_id=task_id,
                snapshot_base=snapshot_base,
                worker_client=worker_client,
            )
        return await self._ingest_in_process(
            repo_url, token=token, deadline=deadline
        )

    async def _ingest_via_worker(
        self,
        repo_url: str,
        *,
        token: str | None,
        attempt_dir: str | None,
        settings_snapshot: dict | None,
        deadline: float | None,
        task_id: str | None,
        snapshot_base: str | None,
        worker_client: object | None,
    ) -> RepoDigest:
        from ...storage.repo_snapshot_store import RepoSnapshotStore
        from .worker_client import RepoIngestWorkerClient

        if (
            attempt_dir is None
            or settings_snapshot is None
            or deadline is None
            or not task_id
            or snapshot_base is None
            or (worker_client is None and not _isolated_worker_enabled())
        ):
            raise RepoIngestWorkerError("WORKER_BAD_REQUEST")
        client = worker_client or RepoIngestWorkerClient(
            task_id=task_id,
            snapshot_base=snapshot_base,
        )
        ref = await client.ingest(
            repo_url,
            attempt_dir,
            settings_snapshot,
            deadline,
            token=token,
            extra_env=None,
        )
        return RepoSnapshotStore(snapshot_base).load(task_id, ref)

    async def _run_ingest(
        self,
        repo_url: str,
        include_patterns: list[str],
        token: str | None = None,
    ) -> tuple[str, str, str | dict[str, str]]:
        try:
            from gitingest import ingest_async
        except ImportError:
            _raise_coded("INGEST_RESULT_UNKNOWN", 1)

        kwargs: dict = {"exclude_patterns": set(self._exclude_patterns)}
        if include_patterns:
            kwargs["include_patterns"] = set(include_patterns)
        if token:
            kwargs["token"] = token
        # A fresh clone holds only tracked files, so .gitignore filtering removes nothing
        # useful; gitingest's matcher also mis-applies anchored rules (LightGBM's
        # "/lightgbm" + "!/python-package/lightgbm/") and drops the whole Python package.
        try:
            import inspect

            if "include_gitignored" in inspect.signature(ingest_async).parameters:
                kwargs["include_gitignored"] = True
        except (TypeError, ValueError):
            pass
        timeout = getattr(self, "_clone_timeout_seconds", None)
        if isinstance(timeout, int) and not isinstance(timeout, bool) and getattr(
            ingest_async, "__module__", ""
        ).startswith("gitingest."):
            install_gitingest_clone_timeout(timeout)
        prev_ssl = os.environ.get("GIT_SSL_BACKEND")
        prev_lfs = os.environ.get("GIT_LFS_SKIP_SMUDGE")
        prev_cfg_count = os.environ.get("GIT_CONFIG_COUNT")
        prev_cfg_key_0 = os.environ.get("GIT_CONFIG_KEY_0")
        prev_cfg_value_0 = os.environ.get("GIT_CONFIG_VALUE_0")
        os.environ["GIT_SSL_BACKEND"] = "openssl"
        os.environ["GIT_LFS_SKIP_SMUDGE"] = "1"
        os.environ["GIT_CONFIG_COUNT"] = "1"
        os.environ["GIT_CONFIG_KEY_0"] = "core.longpaths"
        os.environ["GIT_CONFIG_VALUE_0"] = "true"
        try:
            return await ingest_async(repo_url, **kwargs)
        finally:
            if prev_ssl is None:
                os.environ.pop("GIT_SSL_BACKEND", None)
            else:
                os.environ["GIT_SSL_BACKEND"] = prev_ssl
            if prev_lfs is None:
                os.environ.pop("GIT_LFS_SKIP_SMUDGE", None)
            else:
                os.environ["GIT_LFS_SKIP_SMUDGE"] = prev_lfs
            if prev_cfg_count is None:
                os.environ.pop("GIT_CONFIG_COUNT", None)
            else:
                os.environ["GIT_CONFIG_COUNT"] = prev_cfg_count
            if prev_cfg_key_0 is None:
                os.environ.pop("GIT_CONFIG_KEY_0", None)
            else:
                os.environ["GIT_CONFIG_KEY_0"] = prev_cfg_key_0
            if prev_cfg_value_0 is None:
                os.environ.pop("GIT_CONFIG_VALUE_0", None)
            else:
                os.environ["GIT_CONFIG_VALUE_0"] = prev_cfg_value_0

    async def _after_failure(
        self,
        repo_url: str,
        token: str | None,
        deadline: float | None,
        exc: BaseException,
        attempts: int,
    ) -> tuple[str, str, str | dict[str, str]] | RepoDigest:
        # 分类只用上游句子。公开异常和日志只有安全代码。
        code = _classify_ingest_failure(_format_ingest_error(exc, token))
        if code == "INGEST_NOT_FOUND" and attempts == 1:
            if await _ls_remote_exists(repo_url) is True:
                logger.warning(
                    "repo ingest not-found recheck: remote reachable; treating as transient"
                )
                code = "INGEST_TRANSIENT"
        if code == "INGEST_CHECKOUT_INCOMPATIBLE":
            fallback = await _raw_github_fallback_digest(
                repo_url,
                token=token,
                max_bytes=self._max_bytes,
            )
            if fallback is not None:
                return fallback
            _raise_coded(code, attempts)
        if code == "INGEST_TRANSIENT" and attempts == 1 and _deadline_open(deadline):
            try:
                return await self._run_ingest(
                    repo_url, list(self._include_patterns), token
                )
            except RepoIngestError:
                raise
            except Exception as retry_exc:
                return await self._after_failure(
                    repo_url, token, deadline, retry_exc, 2
                )
        _raise_coded(code, attempts)
        raise AssertionError(code)

    async def _ingest_in_process(
        self,
        repo_url: str,
        token: str | None = None,
        deadline: float | None = None,
        clone_timeout_seconds: int | None = None,
    ) -> RepoDigest:
        # 读取 GITHUB_TOKEN（参数优先，其次 env）
        effective_token = token
        if effective_token is None:
            effective_token = os.environ.get("GITHUB_TOKEN", "").strip() or None
        if clone_timeout_seconds is None:
            from ...config import get_settings

            clone_timeout_seconds = int(get_settings().repo_ingest_clone_timeout_seconds)
        self._clone_timeout_seconds = int(clone_timeout_seconds)

        # BUG-009: Windows schannel 与代理冲突 → 强制 git 用 OpenSSL
        # BUG-011: LFS 仓库 smudge 失败 → 跳过 LFS 文件
        _prev_ssl = os.environ.get("GIT_SSL_BACKEND")
        _prev_lfs = os.environ.get("GIT_LFS_SKIP_SMUDGE")
        _prev_cfg_count = os.environ.get("GIT_CONFIG_COUNT")
        _prev_cfg_key_0 = os.environ.get("GIT_CONFIG_KEY_0")
        _prev_cfg_value_0 = os.environ.get("GIT_CONFIG_VALUE_0")
        os.environ["GIT_SSL_BACKEND"] = "openssl"
        os.environ["GIT_LFS_SKIP_SMUDGE"] = "1"
        os.environ["GIT_CONFIG_COUNT"] = "1"
        os.environ["GIT_CONFIG_KEY_0"] = "core.longpaths"
        os.environ["GIT_CONFIG_VALUE_0"] = "true"

        try:
            try:
                summary, tree, raw_content = await self._run_ingest(
                    repo_url, list(self._include_patterns), effective_token
                )
            except RepoIngestError:
                raise
            except Exception as exc:
                recovered = await self._after_failure(
                    repo_url, effective_token, deadline, exc, 1
                )
                if isinstance(recovered, RepoDigest):
                    return recovered
                summary, tree, raw_content = recovered
        finally:
            # 恢复环境变量
            if _prev_ssl is None:
                os.environ.pop("GIT_SSL_BACKEND", None)
            else:
                os.environ["GIT_SSL_BACKEND"] = _prev_ssl
            if _prev_lfs is None:
                os.environ.pop("GIT_LFS_SKIP_SMUDGE", None)
            else:
                os.environ["GIT_LFS_SKIP_SMUDGE"] = _prev_lfs
            if _prev_cfg_count is None:
                os.environ.pop("GIT_CONFIG_COUNT", None)
            else:
                os.environ["GIT_CONFIG_COUNT"] = _prev_cfg_count
            if _prev_cfg_key_0 is None:
                os.environ.pop("GIT_CONFIG_KEY_0", None)
            else:
                os.environ["GIT_CONFIG_KEY_0"] = _prev_cfg_key_0
            if _prev_cfg_value_0 is None:
                os.environ.pop("GIT_CONFIG_VALUE_0", None)
            else:
                os.environ["GIT_CONFIG_VALUE_0"] = _prev_cfg_value_0

        content = _parse_gitingest_content(raw_content)
        if not content:
            _raise_coded("INGEST_RESULT_UNKNOWN", 1)

        total_size = sum(
            len(v.encode("utf-8", errors="ignore")) for v in content.values()
        )
        if total_size > self._max_bytes:
            fitted = fit_digest_to_envelope(
                content, self._max_bytes, summary or "", tree or ""
            )
            if fitted is None:
                _raise_coded("INGEST_CONTENT_LIMIT", 1)
            content, dropped = fitted
            summary = f"{TRIM_MARKER} kept={len(content)} dropped={dropped}\n" + (summary or "")
            logger.warning(
                "repo ingest over budget: kept %d files, dropped %d low-priority files",
                len(content),
                dropped,
            )

        return RepoDigest(
            summary=summary or "",
            tree=tree or "",
            content=content,
            source_uri=repo_url,
        )
