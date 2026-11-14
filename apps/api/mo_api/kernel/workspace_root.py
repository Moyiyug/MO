"""Effective ``MO_KERNEL_WORKSPACE_ROOT`` for kernel runs and repro workspaces.

Windows (real Windows 11 retest, 2026-10-29): the root was configured under the repo
(``D:\\MyProject\\MO\\runtime\\kernel-workspaces``). There an unelevated Medium token (Administrators
deny-only, user only has *Authenticated Users: Modify*) cannot set a mandatory label —
``icacls /setintegritylevel`` → exit 5 「拒绝访问」 — so every workspace-write command died with
``mo-lowbox: cannot label``. Under the user profile (``%LOCALAPPDATA%``) the user has Full
control and labelling works. So on Windows:

* not configured → ``%LOCALAPPDATA%\\MO\\kernel-workspaces``;
* configured but not labelable → fall back to that location and *say so* (``note``), never drop
  enforcement silently; if neither is labelable keep the configured root and the sandbox
  self-probe reports unavailable with icacls' own error.

The location under the profile is also outside the repo, so ``uvicorn --reload`` no longer
watches cloned repos (it reloaded mid-run on the retest box).

Elsewhere the configured value is used unchanged (unset → None, as before).
"""

from __future__ import annotations

import json
import logging
import os
import stat
import sys
import tempfile
import threading
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class RootInfo:
    configured: str | None
    effective: str | None
    fallback: bool
    note: str | None

    def to_dict(self) -> dict:
        return asdict(self)


_lock = threading.Lock()
_cache: dict[tuple[str | None, str], RootInfo] = {}
_auto_repair_lock = threading.Lock()
_auto_repair_attempts: set[tuple[str, str]] = set()
_logger = logging.getLogger(__name__)


class AutoRepairError(ValueError):
    """The configured Windows workspace cannot be authorized for automatic repair."""


def _is_windows() -> bool:
    return sys.platform.startswith("win")


def default_windows_root(env: dict | None = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return Path(base) / "MO" / "kernel-workspaces"


REPO_ENV = Path(__file__).resolve().parents[4] / ".env"


def dotenv_root(path: Path = REPO_ENV) -> str | None:
    """MO_KERNEL_WORKSPACE_ROOT from the repo .env (only this key is read). The API loads .env
    at startup; tools run directly (`python -m ...capability_report`) do not, which made their
    root differ from the server's (Windows retest2 item 6)."""
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and k.strip().removeprefix("export ").strip() == "MO_KERNEL_WORKSPACE_ROOT":
                return v.split(" #")[0].strip().strip("'\"") or None
    except OSError:
        pass
    return None


def _configured_value(env, *, read_dotenv: bool) -> str | None:
    raw = (env.get("MO_KERNEL_WORKSPACE_ROOT") or "").strip() or None
    if raw is None and read_dotenv and "MO_KERNEL_WORKSPACE_ROOT" not in env:
        raw = dotenv_root()
    return raw


def resolve(*, windows: bool | None = None, labelable=None, env: dict | None = None) -> RootInfo:
    """Cached per (configured value, platform). ``labelable(path) -> (ok, detail)`` is injectable for tests.
    Process env wins; with no value there (and env not injected) the repo .env is consulted."""
    injected = env is not None
    env = os.environ if env is None else env
    windows = _is_windows() if windows is None else windows
    raw = _configured_value(env, read_dotenv=not injected)
    ck = (raw, "win" if windows else "posix")
    with _lock:
        if ck in _cache:
            return _cache[ck]
    info = _resolve(raw, windows, labelable, env)
    with _lock:
        _cache[ck] = info
    return info


def _resolve(raw: str | None, windows: bool, labelable, env) -> RootInfo:
    if not windows:
        return RootInfo(raw, str(Path(raw).resolve()) if raw else None, False, None)
    if labelable is None:
        from .sandbox.windows import root_labelable as labelable
    fallback = default_windows_root(env)
    if raw is None:
        return RootInfo(None, str(fallback), False, None)
    configured = Path(raw).resolve()
    ok, why = labelable(str(configured))
    if ok:
        return RootInfo(raw, str(configured), False, None)
    ok2, why2 = labelable(str(fallback))
    if ok2:
        return RootInfo(raw, str(fallback), True,
                        f"MO_KERNEL_WORKSPACE_ROOT={configured} 无法设置低完整性标签（{why}），沙箱在那里不能写；"
                        f"已改用 {fallback}（沙箱照常生效）。要用原目录，请让当前用户对它有完全控制权限。")
    return RootInfo(raw, str(configured), False,
                    f"工作区根 {configured} 与 {fallback} 都无法设置低完整性标签（{why}；{why2}），"
                    "Windows 沙箱不可用，命令会被拒绝。")


def effective_root() -> Path | None:
    eff = resolve().effective
    return Path(eff) if eff else None


def _consent_path(root: Path) -> Path:
    from ..config import get_settings
    from .sandbox.win_acl_repair import reparse_on_path

    override = os.environ.get("MO_SECRETS_DIR", "").strip()
    directory = Path(override) if override else Path(get_settings().runtime_dir) / "secrets"
    path = directory.absolute() / "repro-workspace-auto-repair.json"
    if reparse_on_path(str(path)):
        raise AutoRepairError("自动修复设置目录不可用。")
    canonical = path.resolve()
    if any(canonical.is_relative_to(workspace.resolve()) for workspace in (root, default_windows_root())):
        raise AutoRepairError("自动修复设置必须存放在复现工作区之外。")
    return path


def _configured_repair_root() -> Path:
    raw = _configured_value(os.environ, read_dotenv=True)
    root = Path(raw or "")
    if (not _is_windows() or not root.is_absolute() or root == Path(root.anchor)
            or ".." in root.parts or str(root).startswith(("\\\\", "//"))):
        raise AutoRepairError("当前配置没有可授权自动修复的 Windows 工作区。")
    return root


def _repair_consent(root: Path) -> dict:
    from .sandbox import win_acl_repair

    identity = win_acl_repair.repair_target_identity(str(root))
    if identity is None:
        raise AutoRepairError("自动修复需要现有的本地目录，目录及上级不能是链接。")
    canonical = root.resolve(strict=True)
    if win_acl_repair.repair_target_identity(str(canonical)) != identity:
        raise AutoRepairError("工作区已变化，请重新确认。")
    sid = win_acl_repair.current_user_sid()
    if not sid:
        raise AutoRepairError("无法确认服务的 Windows 账号。")
    return {"version": 1, "root": str(canonical), "sid": sid, "identity": list(identity)}


def _active_consent() -> dict | None:
    try:
        root = _configured_repair_root()
        path = _consent_path(root)
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 4096:
            return None
        with path.open(encoding="utf-8") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                return None
            stored = json.loads(stream.read(4097))
        if not isinstance(stored, dict) or stored.get("version") != 1:
            return None
        current = _repair_consent(root)
        return current if stored == current else None
    except (OSError, ValueError, RuntimeError):
        return None


def auto_repair_enabled() -> bool:
    """Read the exact consent for this configured workspace and Windows account."""
    return _active_consent() is not None


def set_auto_repair(enabled: bool, path: str) -> bool:
    """Save or revoke consent for the currently configured root. Never edit its ACL here."""
    from .sandbox.win_acl_repair import reparse_on_path

    with _auto_repair_lock:
        try:
            root = _configured_repair_root()
            supplied = Path(path)
            if supplied != root and supplied != root.resolve():
                raise AutoRepairError("只能设置当前配置的工作区。")
            consent_path = _consent_path(root)
            if not enabled:
                consent_path.unlink(missing_ok=True)
                return False
            consent = _repair_consent(root)
            consent_path.parent.mkdir(parents=True, exist_ok=True)
            if reparse_on_path(str(consent_path.parent)):
                raise AutoRepairError("自动修复设置目录不可用。")
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=consent_path.parent,
                                                 prefix=".auto-repair-", delete=False) as stream:
                    temporary = Path(stream.name)
                    json.dump(consent, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, consent_path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        except (OSError, RuntimeError) as exc:
            raise AutoRepairError("无法保存工作区自动修复设置。") from exc
        return True


def initialize_auto_repair() -> None:
    """Repair a previously approved Windows workspace once at service startup if needed."""
    from .sandbox import win_acl_repair, windows

    with _auto_repair_lock:
        consent = _active_consent()
        if consent is None:
            return
        root, sid = consent["root"], consent["sid"]
        key = (os.path.normcase(root), sid)
        if key in _auto_repair_attempts:
            return
        _auto_repair_attempts.add(key)
        try:
            if not windows.root_labelable(root)[0]:
                result = win_acl_repair.repair(root, sid=sid, expected_identity=tuple(consent["identity"]))
                if not result.ok:
                    _logger.warning("Windows workspace auto-repair did not pass verification")
        except Exception:  # the normal resolver retains the protected fallback on startup failure
            _logger.warning("Windows workspace auto-repair could not finish")


def reset_cache() -> None:
    with _lock:
        _cache.clear()
    try:
        from .sandbox import windows as _w

        _w.reset_probe()
    except Exception:  # noqa: BLE001
        pass
