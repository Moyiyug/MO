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

import os
import sys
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


def resolve(*, windows: bool | None = None, labelable=None, env: dict | None = None) -> RootInfo:
    """Cached per (configured value, platform). ``labelable(path) -> (ok, detail)`` is injectable for tests.
    Process env wins; with no value there (and env not injected) the repo .env is consulted."""
    injected = env is not None
    env = os.environ if env is None else env
    windows = _is_windows() if windows is None else windows
    raw = (env.get("MO_KERNEL_WORKSPACE_ROOT") or "").strip() or None
    if raw is None and not injected and "MO_KERNEL_WORKSPACE_ROOT" not in env:
        raw = dotenv_root()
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


def reset_cache() -> None:
    with _lock:
        _cache.clear()
    try:
        from .sandbox import windows as _w

        _w.reset_probe()
    except Exception:  # noqa: BLE001
        pass
