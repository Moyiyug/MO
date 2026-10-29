"""Per-OS facts the sandbox and shell tools need (dsh sandbox-local / shell seams, reimplemented).

Pure functions take the platform explicitly so Windows/macOS semantics are testable on
Linux CI. Nothing here grants permission; it only normalizes and reports.
"""

from __future__ import annotations

import ctypes
import locale
import ntpath
import os
import posixpath
import shutil
import sys
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Literal

OS = Literal["linux", "darwin", "windows", "other"]


def current_os(platform: str | None = None) -> OS:
    p = platform or sys.platform
    if p.startswith("linux"):
        return "linux"
    if p == "darwin":
        return "darwin"
    if p.startswith("win") or p == "cygwin":
        return "windows"
    return "other"


# ---------------------------------------------------------------- paths

def normalize_path(path: str, os_name: OS) -> str:
    """Canonical comparison key. Windows: forward slashes → backslashes, drive letter
    upper-cased, case-folded, ``\\\\?\\`` long-path and ``\\\\?\\UNC\\`` prefixes removed,
    trailing separator dropped (except a drive/UNC root). POSIX: normpath only (case-sensitive;
    macOS default APFS is case-insensitive but we keep exact case and rely on realpath)."""
    if os_name != "windows":
        out = posixpath.normpath(path)
        return out if out != "." else path
    p = path.replace("/", "\\")
    if p.startswith("\\\\?\\UNC\\"):
        p = "\\\\" + p[8:]
    elif p.startswith("\\\\?\\") or p.startswith("\\\\.\\"):
        p = p[4:]
    p = ntpath.normpath(p)
    drive, rest = ntpath.splitdrive(p)
    if len(drive) == 2 and drive[1] == ":":
        drive = drive.upper()
    p = (drive + rest).casefold()
    root = ntpath.splitdrive(p)[0] + "\\"
    if p.endswith("\\") and p != root:
        p = p.rstrip("\\")
    return p


def is_within(child: str, root: str, os_name: OS) -> bool:
    """Lexical containment on normalized keys; callers must realpath first so symlinks
    (and Windows junctions, which realpath resolves on Python ≥3.8) cannot escape."""
    c, r = normalize_path(child, os_name), normalize_path(root, os_name)
    sep = "\\" if os_name == "windows" else "/"
    return c == r or c.startswith(r.rstrip(sep) + sep)


def long_path(path: str, os_name: OS) -> str:
    """Windows paths ≥ 248 chars need the ``\\\\?\\`` prefix for Win32 APIs (MAX_PATH)."""
    if os_name != "windows" or len(path) < 248 or path.startswith("\\\\?\\"):
        return path
    p = path.replace("/", "\\")
    return "\\\\?\\UNC\\" + p[2:] if p.startswith("\\\\") else "\\\\?\\" + p


def is_unc(path: str) -> bool:
    p = path.replace("/", "\\")
    return p.startswith("\\\\") and not p.startswith("\\\\?\\") or p.startswith("\\\\?\\UNC\\")


# ---------------------------------------------------------------- shell / encoding / env

@dataclass(frozen=True)
class ShellSpec:
    kind: Literal["bash", "pwsh", "powershell", "sh"]
    argv_prefix: tuple[str, ...]

    def argv(self, command: str) -> list[str]:
        return [*self.argv_prefix, command]


def select_shell(os_name: OS, which=shutil.which) -> ShellSpec | None:
    """POSIX: bash, else sh. Windows: pwsh (7+), else Windows PowerShell 5.1; bash (Git
    Bash/WSL) is not chosen by default because its path and quoting rules differ."""
    if os_name == "windows":
        for exe, kind in (("pwsh", "pwsh"), ("powershell", "powershell")):
            path = which(exe)
            if path and is_app_alias(path):
                # Store/winget pwsh is a WindowsApps app-execution alias (0-byte reparse point):
                # CreateProcessAsUser with the restricted Low-integrity token cannot launch it,
                # so every confined command would fail before running.
                path = None
            if path is None and kind == "powershell":
                root = os.environ.get("SYSTEMROOT") or os.environ.get("SystemRoot") or "C:\\Windows"
                cand = ntpath.join(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
                path = cand if os.path.exists(cand) else None
            if path:
                # UTF-8 output regardless of the console code page (often 936/GBK on zh-CN).
                prelude = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
                           "$OutputEncoding=[System.Text.Encoding]::UTF8;")
                return ShellSpec(kind, (path, "-NoLogo", "-NoProfile", "-NonInteractive",
                                        "-Command", prelude))  # command appended after prelude
        return None
    for exe, kind in (("bash", "bash"), ("sh", "sh")):
        path = which(exe)
        if path:
            return ShellSpec(kind, (path, "-c") if kind == "sh" else (path, "-lc"))
    return None


def is_app_alias(path: str) -> bool:
    """WindowsApps app-execution aliases (Store python/pwsh stubs)."""
    return "\\windowsapps\\" in path.replace("/", "\\").lower()


def ps51_chain(command: str) -> str:
    """Windows PowerShell 5.1 has no `&&` / `||` (pwsh 7 does; the real Windows 11 box only had
    5.1). Rewrite top-level chains outside quotes/braces: `a && b` -> `a; if ($?) { b }`,
    `a || b` -> `a; if (-not $?) { b }`. Anything ambiguous is left untouched."""
    parts, ops, buf, quote, depth, i = [], [], [], None, 0, 0
    while i < len(command):
        ch = command[i]
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
            buf.append(ch)
        elif ch in "({":
            depth += 1
            buf.append(ch)
        elif ch in ")}":
            depth -= 1
            buf.append(ch)
        elif depth == 0 and command[i:i + 2] in ("&&", "||"):
            parts.append("".join(buf).strip())
            ops.append(command[i:i + 2])
            buf = []
            i += 2
            continue
        else:
            buf.append(ch)
        i += 1
    parts.append("".join(buf).strip())
    if not ops or quote or depth != 0 or not all(parts):
        return command
    out = parts[-1]
    for part, op in zip(reversed(parts[:-1]), reversed(ops)):
        cond = "$?" if op == "&&" else "-not $?"
        out = f"{part}; if ({cond}) {{ {out} }}"
    return out


def shell_argv(spec: ShellSpec, command: str) -> list[str]:
    if spec.kind == "powershell":
        command = ps51_chain(command)
    if spec.kind in ("pwsh", "powershell"):
        *head, prelude = spec.argv_prefix
        return [*head, prelude + command]
    return spec.argv(command)


def decode_output(data: bytes, os_name: OS, fallback: str | None = None) -> str:
    """UTF-8 first; on failure use the console/ANSI code page (GBK/cp936 on zh-CN Windows),
    then replace. CRLF → LF so diffs and edits are stable."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        enc = fallback or (_windows_ansi() if os_name == "windows" else locale.getpreferredencoding(False))
        try:
            text = data.decode(enc or "utf-8")
        except (UnicodeDecodeError, LookupError):
            text = data.decode("utf-8", "replace")
    return text.replace("\r\n", "\n")


def _windows_ansi() -> str:
    try:
        return f"cp{ctypes.windll.kernel32.GetACP()}"  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return "gbk"


SAFE_ENV_POSIX = ("PATH", "HOME", "LANG", "LC_ALL", "TERM", "USER", "SHELL", "TZ")
SAFE_ENV_WINDOWS = ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "USERPROFILE",
                    "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
                    "PROGRAMFILES(X86)", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "USERNAME")
SECRET_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "COOKIE")


def child_env(environ: dict[str, str], os_name: OS, tmp: str | None = None) -> dict[str, str]:
    """Pass a minimal environment: no API keys/tokens reach sandboxed commands. Windows env
    names are case-insensitive, so matching is upper-cased there."""
    keep = SAFE_ENV_WINDOWS if os_name == "windows" else SAFE_ENV_POSIX
    out = {}
    for k, v in environ.items():
        key = k.upper() if os_name == "windows" else k
        if key in keep and not any(h in key.upper() for h in SECRET_HINTS):
            out[k] = v
    out.setdefault("LANG", "C.UTF-8") if os_name != "windows" else None
    if os_name == "windows":
        out["PYTHONIOENCODING"] = "utf-8"
    if tmp:
        for k in (("TEMP", "TMP") if os_name == "windows" else ("TMPDIR",)):
            out[k] = tmp
    return out


# ---------------------------------------------------------------- Landlock

LANDLOCK_CREATE_RULESET_VERSION = 1 << 0
_SYS_LANDLOCK_CREATE_RULESET = {"x86_64": 444, "aarch64": 444, "arm64": 444}
LANDLOCK_FULL_ABI = 3  # ABI 3 adds TRUNCATE; earlier ABIs leave truncate/refer ungoverned


def landlock_abi() -> int:
    """Landlock ABI via ``landlock_create_ruleset(NULL, 0, VERSION)``; 0 = unsupported."""
    if current_os() != "linux":
        return 0
    nr = _SYS_LANDLOCK_CREATE_RULESET.get(os.uname().machine)
    if nr is None:
        return 0
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        res = libc.syscall(nr, None, ctypes.c_size_t(0), ctypes.c_uint32(LANDLOCK_CREATE_RULESET_VERSION))
        return int(res) if res > 0 else 0
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------- capability report

@dataclass
class Capability:
    os: str
    backend: str | None
    available: bool
    enforcement: str | None
    shell: str | None
    landlock_abi: int = 0
    notes: list[str] = field(default_factory=list)
    effective_default_mode: str = "read-only"

    def to_dict(self) -> dict:
        return asdict(self)


@lru_cache(maxsize=1)
def capability_report() -> Capability:
    from .seam import default_provider

    os_name = current_os()
    provider = default_provider()
    backend = provider.backend
    shell = select_shell(os_name)
    notes: list[str] = []
    enforcement = None
    abi = landlock_abi() if os_name == "linux" else 0
    if backend is not None:
        enforcement = getattr(backend, "enforcement", "full")
    if os_name == "linux":
        notes.append(f"landlock ABI {abi}" if abi else "landlock unavailable")
        if backend is None:
            notes.append("bwrap missing or user namespaces disabled; commands fail closed")
    elif os_name == "windows":
        from .windows import self_probe

        ok, why = self_probe()
        try:
            from ..workspace_root import resolve as _root

            if _root().note:
                notes.append(_root().note)
        except Exception:  # noqa: BLE001
            pass
        if ok:
            notes.append("Windows restricted-token backend is best effort; reads unconfined, "
                         "hard links ungoverned")
        else:
            notes.append(f"Windows restricted-token self-probe failed ({why}); "
                         + ("using fallback backend" if backend is not None
                            else "no sandbox: commands fail closed, default read-only with approval"))
    elif os_name == "darwin":
        notes.append("Seatbelt (sandbox-exec) is deprecated by Apple but still shipped")
    return Capability(os_name, backend.name if backend else None, backend is not None, enforcement,
                      shell.kind if shell else None, abi, notes,
                      "workspace-write" if backend is not None else "read-only")
