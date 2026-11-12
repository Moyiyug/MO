"""Read and pin a compatible, self-contained set of local wheel files."""
from __future__ import annotations

import hashlib
import itertools
import os
import shlex
import stat
from collections import deque
from email.parser import BytesHeaderParser
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from packaging.markers import default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.tags import compatible_tags, cpython_tags, platform_tags
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from .planner import INCLUDE, _requirement_lines
from .sources import SourceError, _local_root, _open_source_file, _reject_link

_WHEEL_DIRS = ("wheelhouse", ".cache/wheels", ".cache/pip/wheels")
_MAX_ENTRIES = 512
_MAX_METADATA = 256 * 1024
_MAX_WHEEL_BYTES = 128 * 1024**2
_MAX_REQUIREMENT_FILES = 32
_INSTALL_VALUE_OPTIONS = {"-i", "--index-url", "--extra-index-url", "--index", "--default-index", "-f",
                          "--find-links", "-p", "--python", "--timeout", "--retries", "--progress-bar", "--only-binary"}
_INSTALL_FLAGS = {"--no-cache-dir", "--no-cache", "--no-index", "--offline", "--no-config", "--quiet",
                  "--verbose", "-q", "-v", "--disable-pip-version-check"}


def _regular(path: Path):
    info = path.lstat()
    _reject_link(info)
    if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_WHEEL_BYTES:
        raise ValueError("not a bounded regular file")
    return info


def _relative(workspace: Path, name: str) -> Path:
    path = Path(name)
    if path.anchor or ".." in path.parts:
        raise ValueError("path must be workspace relative")
    path = workspace / path
    _local_root(path.parent)
    return path


def install_requirements(workspace: Path, argv: list[str], *, cwd: str = ".") -> tuple[list[Requirement], list[Requirement]]:
    if cwd != ".":
        workspace = _local_root(_relative(workspace, cwd))
    if "install" not in argv:
        return [], []
    args = iter(argv[argv.index("install") + 1:])
    requirements: list[Requirement] = []
    constraints: list[Requirement] = []
    seen: set[tuple[Path, bool]] = set()

    def collect(path: Path, constraint: bool, stack: tuple[Path, ...] = ()) -> None:
        key = path, constraint
        if path in stack or len(seen) >= _MAX_REQUIREMENT_FILES:
            raise ValueError("unresolved requirement include")
        if key in seen:
            return
        seen.add(key)
        _regular(path)
        with _open_source_file(path) as file:
            data = file.read(_MAX_METADATA + 1)
        if len(data) > _MAX_METADATA:
            raise ValueError("requirements file exceeds inspection limit")
        target = constraints if constraint else requirements
        for _, line in _requirement_lines(data.decode("utf-8-sig")):
            if include := INCLUDE.fullmatch(line):
                parts = shlex.split(include[3], posix=False)
                if len(parts) != 1:
                    raise ValueError("ambiguous requirement include")
                child = Path(parts[0].strip("'\""))
                if child.anchor:
                    raise ValueError("absolute requirement include")
                rel = path.parent.relative_to(workspace) / child
                collect(_relative(workspace, rel.as_posix()), constraint or bool(include[2]), (*stack, path))
            else:
                target.append(Requirement(line))

    for arg in args:
        name, separator, value = arg.partition("=")
        if name in _INSTALL_VALUE_OPTIONS:
            if not separator:
                next(args)
        elif name in _INSTALL_FLAGS:
            continue
        elif name in {"-r", "--requirement", "-c", "--constraint"}:
            path = _relative(workspace, value if separator else next(args))
            collect(path, name in {"-c", "--constraint"})
        else:
            requirements.append(Requirement(arg))
    if any(req.url for req in [*requirements, *constraints]):
        raise ValueError("direct reference requires a separate review")
    return requirements, constraints


def _wheel_paths(workspace: Path):
    queue = deque(workspace / directory for directory in _WHEEL_DIRS)
    visited = 0
    while queue and visited < _MAX_ENTRIES:
        directory = queue.popleft()
        try:
            _local_root(directory)
            entries = sorted(itertools.islice(directory.iterdir(), _MAX_ENTRIES - visited))
        except (OSError, SourceError):
            continue
        for path in entries:
            visited += 1
            try:
                info = path.lstat()
                _reject_link(info)
            except (OSError, SourceError):
                continue
            if stat.S_ISDIR(info.st_mode):
                queue.append(path)
            elif stat.S_ISREG(info.st_mode) and path.suffix == ".whl" and info.st_size <= _MAX_WHEEL_BYTES:
                yield path


def _metadata(path: Path, name: str, version: Version) -> tuple[str, list[Requirement], str]:
    before = _regular(path)
    with _open_source_file(path) as file, ZipFile(file) as wheel:
        current = os.fstat(file.fileno())
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (current.st_ino, current.st_size, current.st_mtime_ns):
            raise ValueError("wheel changed while opening")
        entries = [entry for entry in wheel.infolist()
                   if entry.filename.count("/") == 1 and entry.filename.endswith(".dist-info/METADATA")]
        if len(entries) != 1 or entries[0].file_size > _MAX_METADATA:
            raise ValueError("wheel has no unique bounded metadata")
        headers = BytesHeaderParser().parsebytes(wheel.read(entries[0]))
        file.seek(0)
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if canonicalize_name(headers["Name"] or "") != name or Version(headers["Version"] or "") != version:
        raise ValueError("wheel filename and metadata disagree")
    return headers["Requires-Python"] or "", [Requirement(item) for item in headers.get_all("Requires-Dist", [])], digest


def inspect_wheelhouse(workspace: Path, argv: list[str], *, version: str, constraints: list[str],
                       cwd: str = ".", abi: str | None = None) -> dict:
    """A conservative resolution: ambiguity or unsupported requirements keep the option unavailable."""
    workspace = workspace.absolute()
    try:
        requirements, declared_limits = install_requirements(workspace, argv, cwd=cwd)
        limits = [*declared_limits, *(Requirement(value) for value in constraints)]
    except (OSError, ValueError, StopIteration, InvalidRequirement):
        return {"files": [], "missing": ["安装命令中的依赖约束无法静态核对"]}
    if not requirements:
        return {"files": [], "missing": ["缺少可核对的依赖清单"]}
    major, minor = (int(part) for part in version.split(".")[:2])
    marker_env = {**default_environment(), "python_version": f"{major}.{minor}", "python_full_version": version}
    python_version = (major, minor)
    platforms = list(platform_tags())
    supported = {*cpython_tags(python_version, abis=[abi] if abi else None, platforms=platforms),
                 *compatible_tags(python_version, f"cp{major}{minor}", platforms=platforms)}
    candidates = {}
    for path in _wheel_paths(workspace):
        try:
            name, wheel_version, _, wheel_tags = parse_wheel_filename(path.name)
        except InvalidWheelFilename:
            continue
        if wheel_tags & supported:
            candidates.setdefault(name, []).append((wheel_version, path))
    pending = deque((req, "") for req in requirements)
    selected = {}
    expanded = set()
    evidence = {}
    while pending:
        req, parent_extra = pending.popleft()
        if req.marker and not req.marker.evaluate({**marker_env, "extra": parent_extra}):
            continue
        name = canonicalize_name(req.name)
        specs = [req.specifier, *(limit.specifier for limit in limits if canonicalize_name(limit.name) == name
                                  and (not limit.marker or limit.marker.evaluate({**marker_env, "extra": ""})))]
        compatible = sorted(((v, p) for v, p in candidates.get(name, []) if all(
            spec.contains(v, prereleases=True) for spec in specs)), reverse=True)
        if req.url or not compatible:
            return {"files": [], "missing": [name + str(req.specifier)]}
        chosen = selected.setdefault(name, compatible[0])
        if chosen not in compatible:
            return {"files": [], "missing": [name + str(req.specifier)]}
        v, path = chosen
        try:
            if path not in evidence:
                evidence[path] = _metadata(path, name, v)
            python, transitive, _ = evidence[path]
            if not SpecifierSet(python).contains(version, prereleases=True):
                return {"files": [], "missing": [name + str(req.specifier)]}
        except (OSError, ValueError, BadZipFile, InvalidRequirement, InvalidSpecifier, InvalidVersion):
            return {"files": [], "missing": [name + str(req.specifier)]}
        for extra in req.extras | {""}:
            if (name, extra) in expanded:
                continue
            expanded.add((name, extra))
            pending.extend((child, extra) for child in transitive)
    files = [{"path": path.relative_to(workspace).as_posix(), "sha256": evidence[path][2]}
             for _, path in sorted(selected.values())]
    return {"files": files, "missing": []}


def _digest(path: Path) -> str:
    before = _regular(path)
    with _open_source_file(path) as file:
        current = os.fstat(file.fileno())
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (current.st_ino, current.st_size, current.st_mtime_ns):
            raise ValueError("wheel changed while opening")
        return hashlib.file_digest(file, "sha256").hexdigest()


def wheelhouse_intact(workspace: Path, files: list[dict]) -> bool:
    try:
        return bool(files) and all(_digest(_relative(workspace, item["path"])) == item["sha256"] for item in files)
    except (OSError, ValueError):
        return False
