"""Static inspection of an already prepared workspace virtual environment."""
from __future__ import annotations

import hashlib
import os
import platform
import re
import stat
import sys
from pathlib import Path

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from .sources import SourceError, SourceStore, _local_root, _open_source_file, _reject_link
from .verification import digest

_CONFIG_LIMIT = 16 * 1024


def candidate_path(workspace: Path) -> Path | None:
    root = workspace / ".venv"
    folder = root / ("Scripts" if os.name == "nt" else "bin")
    candidate = folder / ("python.exe" if os.name == "nt" else "python")
    try:
        for path in (workspace, root, folder, candidate, root / "pyvenv.cfg"):
            info = path.lstat()
            _reject_link(info)
            expected = stat.S_ISREG if path in {candidate, root / "pyvenv.cfg"} else stat.S_ISDIR
            if not expected(info.st_mode):
                return None
        if os.name != "nt" and not os.access(candidate, os.X_OK):
            return None
    except (OSError, SourceError):
        return None
    return candidate


def _base_python(values: dict[str, str], version: str, host_python: list[dict]) -> dict:
    home = _local_root(Path(values.get("home", "")))
    known = [{"path": getattr(sys, "_base_executable", sys.executable), "version": platform.python_version()},
             *host_python]
    trusted = {
        Path(item["path"]).resolve()
        for item in known if item.get("version") == version and item.get("path")
    }
    if os.name == "nt":
        # The Windows venv launcher uses home/python.exe instead of embedding Python.
        expected = home / "python.exe"
    elif values.get("executable"):
        expected = Path(values["executable"])
    else:
        expected = next((path for path in sorted(trusted) if path.parent == home), None)
    if expected is None or not expected.is_absolute():
        raise ValueError("venv has no trusted base interpreter")
    binary = expected.resolve(strict=True)
    if binary not in trusted or binary.parent != home or not binary.is_file():
        raise ValueError("venv base interpreter was not probed")
    return {"executable": str(binary), "version": version, "sha256": digest(binary)}


def inspect_workspace_environment(store: SourceStore, workspace: Path, requirement: str | None = None,
                                  *, host_python: list[dict]) -> dict:
    """Read metadata and hash files. The candidate process is never started here."""
    candidate = candidate_path(workspace)
    if candidate is None:
        raise SourceError("WORKSPACE_ENV_UNAVAILABLE",
                          "找不到可安全核对的工作区 .venv。请在工作区创建使用普通文件的虚拟环境。")
    try:
        manifest = store.workspace_environment_manifest(workspace)
        entries = {entry["path"]: entry for entry in manifest["entries"]}
        if entries.get("lib64", {}).get("type") == "link" and entries.get("lib", {}).get("type") != "directory":
            raise ValueError("venv library alias is unresolved")
        with _open_source_file(workspace / ".venv" / "pyvenv.cfg") as config:
            data = config.read(_CONFIG_LIMIT + 1)
        if len(data) > _CONFIG_LIMIT or hashlib.sha256(data).hexdigest() != entries["pyvenv.cfg"]["sha256"]:
            raise ValueError("venv configuration changed")
        values = {k.strip().casefold(): v.strip() for line in data.decode("utf-8").splitlines()
                  if "=" in line for k, v in (line.split("=", 1),)}
        if values.get("include-system-site-packages", "false").casefold() != "false":
            raise ValueError("environment uses system packages")
        version = values.get("version") or values.get("version_info")
        if not version or not re.fullmatch(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?", version):
            raise ValueError("missing interpreter version")
        base_python = _base_python(values, version, host_python)
        relative = candidate.relative_to(workspace / ".venv").as_posix()
        executable = entries[relative]
        if executable["type"] != "file":
            raise ValueError("invalid executable")
    except (OSError, KeyError, ValueError) as exc:
        raise SourceError("WORKSPACE_ENV_UNAVAILABLE",
                          "无法核对工作区 .venv。解释器、环境版本或隔离配置无效，或环境超出核对范围。") from exc
    try:
        if requirement and not SpecifierSet(requirement).contains(version, prereleases=True):
            raise SourceError("WORKSPACE_ENV_INCOMPATIBLE", "工作区 Python 版本不符合项目的版本要求。")
    except InvalidSpecifier as exc:
        raise SourceError("WORKSPACE_ENV_INCOMPATIBLE", "无法确认项目声明的 Python 版本要求。") from exc
    return {
        "python": {"executable": str(candidate), "version": version, "sha256": executable["sha256"]},
        "workspace_venv": {**{key: manifest[key] for key in ("manifest_hash", "entry_count", "total_bytes")},
                           "base_python": base_python},
    }
