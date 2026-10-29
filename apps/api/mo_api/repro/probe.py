"""``env_probe``: read-only host facts, cross-platform. Runs on the API side (no sandbox
needed: it only reads versions), never asks the user what it can detect itself."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ALL_CHECKS = ("os", "python", "gpu", "disk", "compilers", "tools", "memory")


def _run(argv: list[str], timeout: float = 8.0) -> str | None:
    try:
        out = subprocess.run(argv, capture_output=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    data = out.stdout or out.stderr
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace").strip()


def _pythons(which=shutil.which) -> list[dict]:
    seen: dict[str, dict] = {}
    names = ["python3.13", "python3.12", "python3.11", "python3.10", "python3.9", "python3", "python", "py"]
    for name in names:
        path = which(name)
        if not path:
            continue
        real = os.path.realpath(path)
        if real in seen:
            continue
        argv = [path, "-3", "--version"] if name == "py" else [path, "--version"]
        ver = _run(argv) or ""
        m = re.search(r"(\d+\.\d+(?:\.\d+)?)", ver)
        seen[real] = {"path": path, "version": m.group(1) if m else None}
    uv = which("uv")
    managed = []
    if uv:
        listing = _run([uv, "python", "list", "--only-installed"], timeout=10) or ""
        managed = sorted({m.group(1) for m in re.finditer(r"cpython-(\d+\.\d+)\.\d+", listing)})
    return [*seen.values(), *([{"path": "uv-managed", "versions": managed}] if managed else [])]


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
        out["python"] = _pythons(which)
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
