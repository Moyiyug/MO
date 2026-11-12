"""``env_probe``: read-only host facts, cross-platform. Runs on the API side (no sandbox
needed: it only reads versions), never asks the user what it can detect itself."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

from .sources import SourceError, _local_root, _open_source_file, _reject_link

ALL_CHECKS = ("os", "python", "gpu", "disk", "compilers", "tools", "memory")
_UV_WINDOWS_ALIAS = re.compile(r"cpython-(3\.\d+)(t|\+\w+)?(-windows-\w+-\w+)\Z")


def _run(argv: list[str], timeout: float = 8.0) -> str | None:
    try:
        out = subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    data = out.stdout or out.stderr
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").strip()


def local_python_path(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts or path.as_posix().startswith("//"):
        raise ValueError("expected a local, absolute Python path")
    return path


def python_binary_identity(path: Path) -> tuple[Path, str]:
    canonical = local_python_path(local_python_path(path).resolve(strict=True))
    _local_root(canonical.parent)
    info = canonical.lstat()
    _reject_link(info)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("expected a regular Python executable")
    with _open_source_file(canonical) as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return canonical, digest


def _uv_pythons(which) -> list[Path]:
    uv = which("uv")
    if not uv:
        return []
    install_dir = _run([uv, "--offline", "--no-config", "python", "dir"], timeout=3)
    if not install_dir:
        return []
    try:
        root = _local_root(Path(install_dir))
        candidates = sorted(root.iterdir())
    except (OSError, SourceError):
        return []
    name = re.compile(r"cpython-3\.\d+(?:\.\d+(?:[a-z]+\d+)?)?[+\w-]*-\w+-.+\Z")
    relative = "python.exe" if os.name == "nt" else "bin/python3"
    paths = []
    for directory in candidates:
        if not name.fullmatch(directory.name):
            continue
        path = directory / relative
        try:
            if path.resolve(strict=True).is_relative_to(root):
                paths.append(path)
        except (OSError, RuntimeError):
            continue
        if len(paths) == 24:
            break
    return paths


def _uv_alias_record(path: Path, canonical: Path, version: str, sha256: str) -> dict | None:
    match = _UV_WINDOWS_ALIAS.fullmatch(path.parent.name)
    if (match is None or match[1] != version.rsplit(".", 1)[0] or canonical.parent.parent != path.parent.parent
            or canonical.parent.name != f"cpython-{version}{match[2] or ''}{match[3]}"
            or canonical.name.casefold() != "python.exe"):
        return None
    try:
        if not path.parent.is_junction() or path.parent.resolve(strict=True) != canonical.parent:
            return None
    except (OSError, RuntimeError):
        return None
    return {"path": str(path), "canonical_path": str(canonical), "version": version, "sha256": sha256,
            "venv_argv": ["uv", "--offline", "--no-config", "venv", "--no-python-downloads",
                          "--python", str(path), ".venv"]}


def _pythons(which=shutil.which) -> tuple[list[dict], list[dict]]:
    names = [*(f"python3.{minor}" for minor in range(15, 7, -1)), "python3", "python"]
    paths = [sys.executable, getattr(sys, "_base_executable", sys.executable), *(which(name) for name in names)]
    launcher = which("py") if os.name == "nt" else None
    if launcher:
        listing = _run([launcher, "-0p"]) or ""
        for line in listing.splitlines():
            match = re.search(r"([A-Za-z]:[\\/].+?\.exe)\s*$", line, re.I)
            if match:
                paths.append(match[1])
    uv_paths = _uv_pythons(which)
    paths.extend(uv_paths)
    uv_candidates = set(uv_paths)
    seen: set[str] = set()
    matches = []
    aliases = []
    code = ("import json, platform, struct, sys, sysconfig; "
            "print(json.dumps({'path':sys.executable, 'base_path':getattr(sys, '_base_executable', sys.executable),"
            " 'version':platform.python_version(),"
            " 'implementation':platform.python_implementation(), 'arch':platform.machine(), 'bits':struct.calcsize('P')*8,"
            " 'wheel_abi': 'cp%d%d%s' % (*sys.version_info[:2], 't' if sysconfig.get_config_var('Py_GIL_DISABLED') else '')}))")
    for path in paths:
        if not path:
            continue
        absolute = os.path.abspath(path)
        key = os.path.normcase(absolute)
        if key in seen or "windowsapps" in Path(absolute).as_posix().lower().split("/"):
            continue
        seen.add(key)
        try:
            canonical, sha256 = python_binary_identity(Path(absolute))
        except (OSError, RuntimeError, ValueError):
            continue
        result = _run([absolute, "-I", "-S", "-c", code], timeout=6 if key in {
            os.path.normcase(os.path.abspath(sys.executable)),
            os.path.normcase(os.path.abspath(getattr(sys, "_base_executable", sys.executable))),
        } else 3)
        if not result:
            continue
        try:
            data = json.loads(result)
        except ValueError:
            continue
        if not (isinstance(data, dict) and isinstance(data.get("version"), str)
                and re.fullmatch(r"\d+\.\d+\.\d+(?:[a-z0-9]+)?", data["version"])
                and isinstance(data.get("path"), str) and Path(data["path"]).is_absolute()):
            continue
        try:
            if (Path(data["path"]).resolve(strict=True) != canonical
                    or python_binary_identity(Path(absolute)) != (canonical, sha256)):
                continue
            base_path = Path(data["base_path"])
            base_canonical, base_sha256 = ((canonical, sha256) if base_path == Path(absolute)
                                          else python_binary_identity(base_path))
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            continue
        matches.append({**data, "path": absolute, "canonical_path": str(canonical), "sha256": sha256,
                        "base_canonical_path": str(base_canonical), "base_sha256": base_sha256})
        if (os.name == "nt" and Path(absolute) in uv_candidates and data.get("implementation") == "CPython"
                and base_canonical == canonical and base_sha256 == sha256):
            if alias := _uv_alias_record(Path(absolute), canonical, data["version"], sha256):
                aliases.append(alias)
    return matches, aliases


def _gpu(which=shutil.which) -> list[dict]:
    smi = which("nvidia-smi")
    if not smi:
        return []
    out = _run([smi, "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"]) or ""
    head = _run([smi]) or ""
    cuda = re.search(r"CUDA Version:\s*([\d.]+)", head)
    gpus = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3:
            gpus.append({"name": parts[0], "vram_mb": int(float(parts[1])) if parts[1].replace(".", "").isdigit() else None,
                         "driver": parts[2], "cuda": cuda.group(1) if cuda else None})
    return gpus


def _memory_gb() -> float | None:
    try:
        if sys.platform.startswith("linux"):
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    return round(int(line.split()[1]) / 1024 / 1024, 1)
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong),
                            ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
            ms = MS(); ms.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))  # type: ignore[attr-defined]
            return round(ms.ullTotalPhys / 1024 ** 3, 1)
        if sys.platform == "darwin":
            raw = _run(["sysctl", "-n", "hw.memsize"])
            return round(int(raw) / 1024 ** 3, 1) if raw and raw.isdigit() else None
    except Exception:  # noqa: BLE001
        return None
    return None


def _shell_kind(is_win: bool) -> str | None:
    """The shell commands really run in (Windows: often Windows PowerShell 5.1, no `&&`)."""
    from ..kernel.sandbox.platform import select_shell

    spec = select_shell("windows" if is_win else "linux")
    return spec.kind if spec else None


def probe(workspace: str | None, checks: list[str] | None = None, which=shutil.which) -> dict:
    want = set(checks or ALL_CHECKS)
    out: dict = {}
    is_win = os.name == "nt"
    if "os" in want:
        out["os"] = {"system": platform.system().lower(), "release": platform.release(), "arch": platform.machine(),
                     "shell": _shell_kind(is_win),
                     "venv_bin": "Scripts" if is_win else "bin",
                     "venv_python": r".venv\Scripts\python.exe" if is_win else ".venv/bin/python",
                     "cpu_count": os.cpu_count()}
    if "python" in want:
        interpreters, aliases = _pythons(which)
        if is_win:
            out["trusted_uv_aliases"] = aliases
        out["python"] = interpreters
    if "gpu" in want:
        gpus = _gpu(which)
        out["gpu"] = gpus
        out["gpu_summary"] = ("none: no NVIDIA GPU / nvidia-smi; use CPU and scale down" if not gpus else
                              f"{gpus[0]['name']} {gpus[0].get('vram_mb')}MB CUDA {gpus[0].get('cuda')}")
        if sys.platform == "darwin" and platform.machine() == "arm64":
            out["gpu_summary"] += " (Apple Silicon: torch 'mps' device may work)"
    if "disk" in want:
        target = workspace or os.getcwd()
        try:
            out["disk_free_gb"] = round(shutil.disk_usage(target).free / 1024 ** 3, 1)
        except OSError:
            out["disk_free_gb"] = None
    if "memory" in want:
        out["memory_gb"] = _memory_gb()
    if "compilers" in want:
        out["compilers"] = {name: bool(which(name)) for name in (("cl", "gcc", "cmake") if is_win else ("gcc", "g++", "make", "cmake"))}
    if "tools" in want:
        out["tools"] = {name: bool(which(name)) for name in ("git", "uv", "conda", "pip", "wget", "curl", "unzip")}
    return out
