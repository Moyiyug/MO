"""File I/O for local evaluation records without following output aliases."""

from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def _valid(info: os.stat_result, *, directory: bool) -> bool:
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return False
    return stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _entry(path: Path, *, directory: bool) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not _valid(info, directory=directory):
        raise ValueError("evaluation output contains a linked or unexpected entry")
    return info


def checked_directory(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    if str(path).replace("\\", "/").startswith("//"):
        raise ValueError("evaluation output must be a local directory")
    for directory in (*reversed(path.parents), path):
        _entry(directory, directory=True)
    return path


def record_exists(path: Path) -> bool:
    return _entry(checked_directory(path.parent) / path.name, directory=False) is not None


@contextmanager
def open_record(path: Path, mode: str):
    path = checked_directory(path.parent) / path.name
    expected = _entry(path, directory=False)
    flags = {"r": os.O_RDONLY, "a": os.O_WRONLY | os.O_APPEND, "x": os.O_WRONLY | os.O_CREAT | os.O_EXCL}[mode]
    if mode == "a" and expected is None:
        flags |= os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
    try:
        actual = os.fstat(fd)
        current = _entry(path, directory=False)
        if (not _valid(actual, directory=False) or current is None or not os.path.samestat(current, actual)
                or (expected is not None and not os.path.samestat(expected, actual))):
            raise ValueError("evaluation output changed or became linked while opening")
        checked_directory(path.parent)
        with os.fdopen(fd, mode, encoding="utf-8", closefd=False) as handle:
            yield handle
    finally:
        os.close(fd)


def replace_record(path: Path, content: str) -> None:
    directory = checked_directory(path.parent)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / path.name
    _entry(path, directory=False)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, prefix=f".{path.name}.",
                                suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
            expected = os.fstat(handle.fileno())
        checked_directory(directory)
        _entry(path, directory=False)
        current = _entry(temporary, directory=False)
        if current is None or not os.path.samestat(expected, current):
            raise ValueError("evaluation temporary output changed while writing")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
