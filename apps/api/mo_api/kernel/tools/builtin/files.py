"""File builtins: read / write / edit / grep / glob / todo, confined to the workspace.

Paths resolve against the session workspace with symlinks followed; anything outside is
OUTSIDE_WORKSPACE (reads included). Writes in a read-only session need the one-shot
grant the permission gate leaves after an approved ask."""

from __future__ import annotations

import fnmatch
import os
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ...textio import decode_bytes
from ..schema import ToolContext, ToolError, ToolSpec

SKIP_DIRS = {".git", "node_modules", ".venv", "__pycache__"}


def _root(ctx: ToolContext) -> Path:
    if not ctx.workspace:
        raise ToolError("NO_WORKSPACE", "This session has no workspace")
    return Path(ctx.workspace).resolve()


def _resolve(ctx: ToolContext, path: str) -> Path:
    root = _root(ctx)
    target = (root / path).resolve()
    if target != root and root not in target.parents:
        raise ToolError("OUTSIDE_WORKSPACE", f"{path} is outside the workspace",
                        resolution="Use a path inside the workspace")
    return target


def _check_write(ctx: ToolContext) -> None:
    state = ctx.services.get("sandbox_state")
    if state is not None and state.mode == "read-only":
        if ctx.services.get("write_grant_once") != ctx.call_id:
            raise ToolError("READ_ONLY_SESSION", "This session is read-only",
                            resolution="Ask the user to allow the write")
        ctx.services.pop("write_grant_once", None)


def _is_binary(path: Path) -> bool:
    with path.open("rb") as fh:
        head = fh.read(8192)
    if b"\0" not in head:
        return False
    # UTF-16 text (PowerShell 5.1 `>` / Tee-Object logs) is NUL-heavy but not binary
    return "\0" in decode_bytes(head[: len(head) // 2 * 2]) or decode_bytes(head) == head.decode("utf-8", "replace")


def _walk(base: Path):
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            yield Path(dirpath) / name


class ReadArgs(BaseModel):
    path: str
    offset: int = Field(1, ge=1)
    limit: int = Field(2000, ge=1, le=20000)


async def _read(ctx: ToolContext, a: ReadArgs) -> str:
    p = _resolve(ctx, a.path)
    if not p.is_file():
        raise ToolError("NOT_FOUND", f"No such file: {a.path}")
    if _is_binary(p):
        raise ToolError("BINARY_FILE", f"{a.path} is binary")
    lines = decode_bytes(p.read_bytes()).splitlines()
    chunk = lines[a.offset - 1:a.offset - 1 + a.limit]
    return "\n".join(f"{a.offset + i}\t{line}" for i, line in enumerate(chunk))


class WriteArgs(BaseModel):
    path: str
    content: str


async def _write(ctx: ToolContext, a: WriteArgs) -> dict:
    p = _resolve(ctx, a.path)
    _check_write(ctx)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = a.content.encode("utf-8")
    p.write_bytes(data)
    return {"path": p.relative_to(_root(ctx)).as_posix(), "bytes": len(data)}


class EditArgs(BaseModel):
    path: str
    old_string: str = Field(min_length=1)
    new_string: str
    replace_all: bool = False


async def _edit(ctx: ToolContext, a: EditArgs) -> dict:
    p = _resolve(ctx, a.path)
    if not p.is_file():
        raise ToolError("NOT_FOUND", f"No such file: {a.path}")
    text = decode_bytes(p.read_bytes(), "strict")  # BOM / UTF-16 (PS 5.1) aware; written back as UTF-8
    count = text.count(a.old_string)
    if count == 0:
        raise ToolError("NO_MATCH", "old_string not found", resolution="Read the file and copy the exact text")
    if count > 1 and not a.replace_all:
        raise ToolError("AMBIGUOUS", f"old_string occurs {count} times",
                        resolution="Add surrounding context or set replace_all")
    _check_write(ctx)
    p.write_text(text.replace(a.old_string, a.new_string, -1 if a.replace_all else 1), encoding="utf-8")
    return {"path": p.relative_to(_root(ctx)).as_posix(), "replacements": count if a.replace_all else 1}


class GrepArgs(BaseModel):
    pattern: str
    path: str = "."
    glob: str | None = None
    max_results: int = Field(200, ge=1, le=2000)


async def _grep(ctx: ToolContext, a: GrepArgs) -> list[str]:
    try:
        rx = re.compile(a.pattern)
    except re.error as exc:
        raise ToolError("INVALID_PATTERN", str(exc))
    base, root, out = _resolve(ctx, a.path), _root(ctx), []
    files = [base] if base.is_file() else _walk(base)
    for f in files:
        if a.glob and not fnmatch.fnmatch(f.name, a.glob):
            continue
        try:
            if _is_binary(f):
                continue
            for n, line in enumerate(decode_bytes(f.read_bytes()).splitlines(), 1):
                if rx.search(line):
                    out.append(f"{f.relative_to(root).as_posix()}:{n}:{line[:400]}")
                    if len(out) >= a.max_results:
                        return out
        except OSError:
            continue
    return out


class GlobArgs(BaseModel):
    pattern: str
    path: str = "."


async def _glob(ctx: ToolContext, a: GlobArgs) -> list[str]:
    base, root = _resolve(ctx, a.path), _root(ctx)
    hits = []
    for p in base.glob(a.pattern):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts) or not p.resolve().is_relative_to(root):
            continue
        hits.append(rel.as_posix())
    return sorted(hits)[:500]


class TodoItem(BaseModel):
    content: str
    status: Literal["pending", "in_progress", "completed"]


class TodoArgs(BaseModel):
    items: list[TodoItem]


async def _todo(ctx: ToolContext, a: TodoArgs) -> list[dict]:
    if sum(1 for i in a.items if i.status == "in_progress") > 1:
        raise ToolError("INVALID_TODO", "At most one item may be in_progress")
    items = [i.model_dump() for i in a.items]
    ctx.services.setdefault("todos", {})[ctx.session_id] = items
    return items


READ_TOOL = ToolSpec("read", "Read a text file in the workspace (numbered lines).", ReadArgs, _read, "read")
WRITE_TOOL = ToolSpec("write", "Create or overwrite a file in the workspace.", WriteArgs, _write, "write")
EDIT_TOOL = ToolSpec("edit", "Replace exact text in a workspace file.", EditArgs, _edit, "write")
GREP_TOOL = ToolSpec("grep", "Regex search over workspace files.", GrepArgs, _grep, "read")
GLOB_TOOL = ToolSpec("glob", "List workspace files matching a glob.", GlobArgs, _glob, "read")
TODO_TOOL = ToolSpec("todo", "Replace the session todo list.", TodoArgs, _todo, "read")
FILE_TOOLS = (READ_TOOL, WRITE_TOOL, EDIT_TOOL, GREP_TOOL, GLOB_TOOL, TODO_TOOL)
