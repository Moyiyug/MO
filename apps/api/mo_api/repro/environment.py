"""Static inspection of an already prepared workspace virtual environment."""
from __future__ import annotations

import hashlib
import os
import re
import stat
from pathlib import Path

from packaging.specifiers import InvalidSpecifier, SpecifierSet

from .probe import local_python_path, python_binary_identity
from .sources import SourceError, SourceStore, _local_root, _open_source_file, _reject_link

_CONFIG_LIMIT = 16 * 1024
_LAUNCHER_LIMIT = 128 * 1024**2
_FULL_VERSION = re.compile(r"\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?\Z")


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


def resolve_trusted_base(home: Path, *, version: str, host_python: list[dict]) -> dict:
    home = local_python_path(home)
    identified = [record for record in host_python if record.get("canonical_path") and record.get("sha256")]
    if not identified:
        raise SourceError("HOST_PYTHON_REPROBE_REQUIRED", "主机解释器探测缺少身份指纹，请重新探测后生成新版计划。")
    for record in sorted(identified, key=lambda record: Path(record["path"]).parent != home):
        actual_version = record.get("version") or ""
        if not _FULL_VERSION.fullmatch(actual_version) or (
            actual_version != version and not (version.count(".") == 1 and actual_version.startswith(version + "."))
        ):
            continue
        binary = local_python_path(Path(record["canonical_path"]))
        probed = local_python_path(Path(record["path"]))
        if home not in {binary.parent, probed.parent}:
            continue
        # Only the final component of a host-probed home may be an alias. The source and
        # workspace rules still reject links, including in all ancestors of this alias.
        _local_root(home.parent)
        if home.resolve(strict=True) != binary.parent:
            raise ValueError("venv home no longer matches its probed directory")
        path = home / ("python.exe" if os.name == "nt" else binary.name)
        if python_binary_identity(path) != (binary, record["sha256"]):
            raise ValueError("venv base interpreter changed since host probe")
        if python_binary_identity(probed) != (binary, record["sha256"]):
            raise ValueError("probed interpreter path has changed")
        return {"executable": str(binary), "version": actual_version, "sha256": record["sha256"],
                "probed_path": str(probed), "configured_home": str(home)}
    raise ValueError("venv base interpreter was not probed")


def _base_python(values: dict[str, str], version: str, host_python: list[dict]) -> dict:
    home = Path(values.get("home", ""))
    executable = values.get("executable")
    # On Windows the launcher uses home/python.exe. `executable` records the
    # creator, which can itself be a different virtual-environment launcher.
    if executable and os.name != "nt":
        candidate = local_python_path(Path(executable))
        # Resolve only under a recorded host path, never under an arbitrary config-supplied directory.
        known_dirs = {Path(record[key]).parent for record in host_python for key in ("path", "canonical_path")
                      if record.get(key)}
        if candidate.parent not in known_dirs:
            raise ValueError("venv executable was not probed")
        canonical = local_python_path(candidate.resolve(strict=True))
        host_python = [record for record in host_python
                       if not record.get("canonical_path") or Path(record["canonical_path"]) == canonical]
    return resolve_trusted_base(home, version=version, host_python=host_python)


def _read_config(path: Path) -> bytes:
    with _open_source_file(path) as config:
        if not stat.S_ISREG(os.fstat(config.fileno()).st_mode):
            raise ValueError("invalid venv configuration")
        data = config.read(_CONFIG_LIMIT + 1)
    if len(data) > _CONFIG_LIMIT:
        raise ValueError("venv configuration exceeds size limit")
    return data


def _configured_base(data: bytes, host_python: list[dict]) -> dict:
    values = {k.strip().casefold(): v.strip() for line in data.decode("utf-8").splitlines()
              if "=" in line for k, v in (line.split("=", 1),)}
    if values.get("include-system-site-packages", "false").casefold() != "false":
        raise ValueError("environment uses system packages")
    version = values.get("version") or values.get("version_info") or ""
    uv_minor_only = not values.get("version") and values.get("uv") and re.fullmatch(r"\d+\.\d+", version)
    if not _FULL_VERSION.fullmatch(version) and not uv_minor_only:
        raise ValueError("missing interpreter version")
    return _base_python(values, version, host_python)


def workspace_python_identity(workspace: Path, *, host_python: list[dict]) -> dict | None:
    """Attest the interpreter before an install without hashing installed packages."""
    root = workspace / ".venv"
    try:
        root.lstat()
    except FileNotFoundError:
        return None
    launcher = candidate_path(workspace)
    if launcher is None:
        raise ValueError("venv has no trustworthy launcher")
    data = _read_config(root / "pyvenv.cfg")
    base_python = _configured_base(data, host_python)
    with _open_source_file(launcher) as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LAUNCHER_LIMIT:
            raise ValueError("invalid venv launcher")
        launcher_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"launcher_sha256": launcher_sha256, "config_sha256": hashlib.sha256(data).hexdigest(),
            "base_python": base_python}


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
        data = _read_config(workspace / ".venv" / "pyvenv.cfg")
        if hashlib.sha256(data).hexdigest() != entries["pyvenv.cfg"]["sha256"]:
            raise ValueError("venv configuration changed")
        base_python = _configured_base(data, host_python)
        version = base_python["version"]
        relative = candidate.relative_to(workspace / ".venv").as_posix()
        executable = entries[relative]
        if executable["type"] != "file":
            raise ValueError("invalid executable")
    except SourceError as exc:
        if exc.code == "HOST_PYTHON_REPROBE_REQUIRED":
            raise
        raise SourceError("WORKSPACE_ENV_UNAVAILABLE",
                          "无法核对工作区 .venv。请使用已探测解释器的普通路径重新准备环境。") from exc
    except (OSError, KeyError, RuntimeError, ValueError) as exc:
        raise SourceError("WORKSPACE_ENV_UNAVAILABLE",
                          "无法核对工作区 .venv。解释器、环境版本或隔离配置无效，或环境超出核对范围。") from exc
    try:
        if requirement and re.fullmatch(r"\d+\.\d+(?:\.\d+)?", requirement):
            requirement = f"=={requirement}.*"
        if requirement and not SpecifierSet(requirement).contains(version, prereleases=True):
            raise SourceError("WORKSPACE_ENV_INCOMPATIBLE", "工作区 Python 版本不符合项目的版本要求。")
    except InvalidSpecifier as exc:
        raise SourceError("WORKSPACE_ENV_INCOMPATIBLE", "无法确认项目声明的 Python 版本要求。") from exc
    return {
        "python": {"executable": str(candidate), "version": version, "sha256": executable["sha256"]},
        "workspace_venv": {**{key: manifest[key] for key in ("manifest_hash", "entry_count", "total_bytes")},
                           "base_python": base_python},
    }
