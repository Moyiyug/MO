"""API keys entered in Settings (local, server-side only).

Model and search clients read their key from the process environment at call
time (``ProfileStore.resolve_api_key``, the Qwen embedding client, PaperQA, the
web-search adapters). This store keeps the keys a user saves in the UI and
applies them to ``os.environ`` so a change takes effect on the next call with
no restart.

Precedence: a key saved in Settings wins over the value from ``.env`` / the
launch environment. Clearing it restores the environment value captured when
the store first touched that variable (or unsets it if there was none).

Storage: ``<runtime_dir>/secrets/api_keys.enc`` (Fernet, AES-128-CBC + HMAC)
with the data key in ``<runtime_dir>/secrets/store.key``; directory 0700,
files 0600. ``runtime/`` is git-ignored. The data key sits next to the store,
so this protects against the store file being copied or read on its own, not
against someone with full access to the runtime directory. Keys never leave
this module except through ``os.environ`` and an explicit ``test`` probe: the
public view carries only configured / source / last four characters.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("mo_api.api_keys")

SECRETS_DIR_ENV = "MO_SECRETS_DIR"
_STORE_FILE = "api_keys.enc"
_KEY_FILE = "store.key"
_MIN_LEN = 8
_MAX_LEN = 512


@dataclass(frozen=True)
class KeyProvider:
    id: str
    label: str
    env_var: str
    purpose: str
    required: bool
    testable: bool
    console_url: str


PROVIDERS: tuple[KeyProvider, ...] = (
    KeyProvider(
        id="deepseek",
        label="DeepSeek",
        env_var="DEEPSEEK_API_KEY",
        purpose="对话、研究任务、报告、Studio 和引导学习的全部文本模型调用",
        required=True,
        testable=True,
        console_url="https://platform.deepseek.com/api_keys",
    ),
    KeyProvider(
        id="qwen",
        label="通义千问（阿里云百炼）",
        env_var="QWEN_API_KEY",
        purpose="仓库与论文的向量检索（embedding）；不填时退回关键词检索",
        required=False,
        testable=True,
        console_url="https://bailian.console.aliyun.com/",
    ),
    KeyProvider(
        id="kimi",
        label="Kimi（月之暗面）",
        env_var="KIMI_API_KEY",
        purpose="备用的看图模型（视觉）",
        required=False,
        testable=True,
        console_url="https://platform.moonshot.cn/console/api-keys",
    ),
    KeyProvider(
        id="tavily",
        label="Tavily",
        env_var="TAVILY_API_KEY",
        purpose="网页搜索（研究任务里的 Web 调研）",
        required=False,
        testable=False,
        console_url="https://app.tavily.com/",
    ),
    KeyProvider(
        id="github",
        label="GitHub Token",
        env_var="GITHUB_TOKEN",
        purpose="搜索与克隆 GitHub 仓库（发现候选仓库、读取仓库来源）；不填时每分钟只能搜索约 10 次，且读不了私有仓库",
        required=False,
        testable=True,
        console_url="https://github.com/settings/tokens",
    ),
    KeyProvider(
        id="semantic_scholar",
        label="Semantic Scholar",
        env_var="SEMANTIC_SCHOLAR_API_KEY",
        purpose="论文检索与引用关系（文献补证、发现论文）；不填也能用，但容易被限流",
        required=False,
        testable=True,
        console_url="https://www.semanticscholar.org/product/api#api-key-form",
    ),
    KeyProvider(
        id="openalex",
        label="OpenAlex",
        env_var="OPENALEX_API_KEY",
        purpose="论文元数据检索（文献补证、发现论文）；不填也能用，填写后配额更高",
        required=False,
        testable=True,
        console_url="https://openalex.org/settings/api",
    ),
)
_BY_ID = {p.id: p for p in PROVIDERS}


class ApiKeyError(ValueError):
    """Validation / lookup failure. Messages are fixed copy and never echo the key."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def provider(provider_id: str) -> KeyProvider:
    found = _BY_ID.get(provider_id)
    if found is None:
        raise ApiKeyError("unknown_provider", "不支持的服务商。", 404)
    return found


def mask(value: str) -> str:
    tail = value[-4:] if len(value) >= _MIN_LEN else ""
    return f"••••{tail}"


def normalize_key(raw: str) -> str:
    value = (raw or "").strip()
    if not value:
        raise ApiKeyError("empty_key", "请输入 API Key。")
    if len(value) < _MIN_LEN or len(value) > _MAX_LEN:
        raise ApiKeyError("invalid_key_format", "API Key 长度不对，请确认复制完整。")
    if any(ch.isspace() or not ch.isprintable() or ord(ch) > 126 for ch in value):
        raise ApiKeyError("invalid_key_format", "API Key 里有空格或非法字符，请重新复制。")
    return value


def _default_dir() -> Path:
    override = os.environ.get(SECRETS_DIR_ENV, "").strip()
    if override:
        return Path(override)
    from ..config import get_settings

    return Path(get_settings().runtime_dir) / "secrets"


def _write_private(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


class ApiKeyStore:
    def __init__(self, directory: Path | None = None) -> None:
        self._dir = Path(directory) if directory is not None else _default_dir()
        self._lock = threading.RLock()
        self._entries: dict[str, dict[str, str]] | None = None
        # Environment value per variable before this store overrode it.
        self._baseline: dict[str, str | None] = {}

    # ── persistence ───────────────────────────────────────────
    def _ensure_dir(self) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._dir, 0o700)
        except OSError:
            pass

    def _fernet(self, create: bool) -> Fernet | None:
        key_path = self._dir / _KEY_FILE
        if key_path.exists():
            return Fernet(key_path.read_bytes().strip())
        if not create:
            return None
        self._ensure_dir()
        _write_private(key_path, Fernet.generate_key())
        return Fernet(key_path.read_bytes().strip())

    def _load(self) -> dict[str, dict[str, str]]:
        if self._entries is not None:
            return self._entries
        entries: dict[str, dict[str, str]] = {}
        store_path = self._dir / _STORE_FILE
        if store_path.exists():
            try:
                fernet = self._fernet(create=False)
                if fernet is None:
                    raise InvalidToken
                payload = json.loads(fernet.decrypt(store_path.read_bytes()))
                for pid, entry in (payload.get("keys") or {}).items():
                    if pid in _BY_ID and isinstance(entry, dict) and entry.get("value"):
                        entries[pid] = {
                            "value": str(entry["value"]),
                            "updated_at": str(entry.get("updated_at") or ""),
                        }
            except (InvalidToken, ValueError, OSError):
                # Unreadable store: ignore it (environment keys still work) and say so once.
                logger.warning("API key store unreadable; saved keys ignored")
                entries = {}
        self._entries = entries
        return entries

    def _save(self) -> None:
        self._ensure_dir()
        fernet = self._fernet(create=True)
        assert fernet is not None
        body = json.dumps({"version": 1, "keys": self._entries or {}}).encode()
        _write_private(self._dir / _STORE_FILE, fernet.encrypt(body))

    # ── environment ───────────────────────────────────────────
    def _remember_baseline(self, item: KeyProvider) -> None:
        if item.env_var not in self._baseline:
            self._baseline[item.env_var] = os.environ.get(item.env_var)

    def _apply(self, item: KeyProvider) -> None:
        self._remember_baseline(item)
        entry = self._load().get(item.id)
        if entry:
            os.environ[item.env_var] = entry["value"]
            return
        base = self._baseline.get(item.env_var)
        if base is None:
            os.environ.pop(item.env_var, None)
        else:
            os.environ[item.env_var] = base

    def apply_all(self) -> None:
        """Overlay saved keys on the environment (called at startup)."""
        with self._lock:
            for item in PROVIDERS:
                self._apply(item)

    # ── public API ────────────────────────────────────────────
    def set(self, provider_id: str, raw_key: str) -> None:
        item = provider(provider_id)
        value = normalize_key(raw_key)
        with self._lock:
            self._remember_baseline(item)
            entries = self._load()
            previous = entries.get(item.id)
            entries[item.id] = {
                "value": value,
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            try:
                self._save()
            except OSError:
                if previous is None:
                    entries.pop(item.id, None)
                else:
                    entries[item.id] = previous
                raise ApiKeyError("store_write_failed", "保存失败：无法写入本地密钥文件。", 500)
            self._apply(item)
        logger.info("api key saved for provider=%s", item.id)

    def clear(self, provider_id: str) -> None:
        item = provider(provider_id)
        with self._lock:
            self._remember_baseline(item)
            entries = self._load()
            if entries.pop(item.id, None) is not None:
                try:
                    self._save()
                except OSError:
                    raise ApiKeyError("store_write_failed", "清除失败：无法写入本地密钥文件。", 500)
            self._apply(item)
        logger.info("api key cleared for provider=%s", item.id)

    def effective_key(self, provider_id: str) -> str:
        item = provider(provider_id)
        with self._lock:
            entry = self._load().get(item.id)
            if entry:
                return entry["value"]
        return os.environ.get(item.env_var, "").strip()

    def status(self, provider_id: str) -> dict[str, object]:
        item = provider(provider_id)
        with self._lock:
            self._remember_baseline(item)
            entry = self._load().get(item.id)
            env_value = (self._baseline.get(item.env_var) or "").strip()
        if entry:
            source, value, updated = "settings", entry["value"], entry.get("updated_at") or None
        elif env_value:
            source, value, updated = "env", env_value, None
        else:
            source, value, updated = "none", "", None
        return {
            "provider": item.id,
            "label": item.label,
            "purpose": item.purpose,
            "required": item.required,
            "testable": item.testable,
            "console_url": item.console_url,
            "configured": bool(value),
            "source": source,
            "masked": mask(value) if value else None,
            "updated_at": updated,
            "env_fallback": bool(env_value),
        }

    def statuses(self) -> list[dict[str, object]]:
        return [self.status(item.id) for item in PROVIDERS]


_STORE: ApiKeyStore | None = None
_STORE_LOCK = threading.Lock()


def get_api_key_store() -> ApiKeyStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = ApiKeyStore()
        return _STORE


def reset_api_key_store() -> None:
    global _STORE
    with _STORE_LOCK:
        _STORE = None
