"""Symbol index for the mechanism explainer.

Python files are indexed with the standard-library ``ast`` module. C and C++
indexing is added in the following commit.
"""
from __future__ import annotations

import ast
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from ...models.mechanism import Language
from .source import RepoSource, language_of

SKIP_DIR_PARTS = (
    "test",
    "tests",
    "testing",
    "benchmark",
    "benchmarks",
    "bench",
    "examples",
    "example",
    "third_party",
    "thirdparty",
    "contrib",
    "external",
    "vendor",
    "gpu",
    "cuda",
    "docs",
    "doc",
)
MAX_FILE_BYTES = 400_000
_SOURCE_SUFFIXES = {
    ".py",
    ".pyx",
    ".pyi",
    ".c",
    ".h",
    ".hh",
    ".hpp",
    ".cc",
    ".cpp",
    ".cxx",
}


@dataclass(frozen=True)
class Definition:
    name: str
    qualname: str
    kind: Literal["function", "method", "class"]
    path: str
    start_line: int
    end_line: int
    signature: str
    language: Language


@dataclass(frozen=True)
class Reference:
    name: str
    path: str
    line: int
    enclosing: str | None
    receiver: str | None


@dataclass
class SymbolIndex:
    definitions: list[Definition]
    references: list[Reference]
    by_name: dict[str, list[Definition]]
    skipped: dict[str, str] = field(default_factory=dict)

    def defs_in(self, path: str) -> list[Definition]:
        return [item for item in self.definitions if item.path == path]

    def calls_from(self, qualname: str) -> list[Reference]:
        return [item for item in self.references if item.enclosing == qualname]

    def enclosing_def(self, path: str, line: int) -> Definition | None:
        """Return the tightest definition that covers ``line``."""
        candidates = [
            item
            for item in self.definitions
            if item.path == path and item.start_line <= line <= item.end_line
        ]
        if not candidates:
            return None
        return min(candidates, key=lambda item: (item.end_line - item.start_line, -item.start_line))


def is_trace_candidate(path: str) -> bool:
    """Source file outside tests, benches, vendored trees, and CUDA."""
    normalized = path.replace("\\", "/").lstrip("/")
    parts = [part for part in normalized.split("/") if part]
    if not parts:
        return False
    filename = parts[-1]
    if filename.lower().endswith(".cu") or filename.startswith("test_"):
        return False
    suffix = ""
    if "." in filename:
        suffix = "." + filename.rsplit(".", 1)[1].lower()
    if suffix not in _SOURCE_SUFFIXES:
        return False
    return all(part.lower() not in SKIP_DIR_PARTS for part in parts)


def _module_name(path: str) -> str:
    normalized = path.replace("\\", "/").lstrip("/")
    for suffix in (".py", ".pyx", ".pyi"):
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)]
            break
    return normalized.replace("/", ".")


def _signature(node: ast.AST, source: str) -> str:
    lines = source.splitlines()
    start = getattr(node, "lineno", None)
    end = getattr(node, "end_lineno", None)
    if not isinstance(start, int) or start < 1 or start > len(lines):
        return ""
    stop = end if isinstance(end, int) else start
    pieces: list[str] = []
    for number in range(start, min(stop, start + 7) + 1):
        if number > len(lines):
            break
        pieces.append(lines[number - 1].strip())
        if pieces[-1].endswith(":"):
            break
    text = " ".join(" ".join(pieces).split())
    if text.endswith(":"):
        text = text[:-1].rstrip()
    return text[:160]


def _index_python(path: str, source: str) -> tuple[list[Definition], list[Reference], str | None]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], [], "parse_failed"
    module = _module_name(path)
    definitions: list[Definition] = []
    references: list[Reference] = []

    class _Visitor(ast.NodeVisitor):
        def __init__(self) -> None:
            self._stack: list[tuple[str, str]] = []

        def _qualname(self, name: str) -> str:
            if self._stack:
                return f"{self._stack[-1][0]}.{name}"
            if module:
                return f"{module}.{name}"
            return name

        def visit_ClassDef(self, node: ast.ClassDef) -> None:
            qualname = self._qualname(node.name)
            definitions.append(
                Definition(
                    name=node.name,
                    qualname=qualname,
                    kind="class",
                    path=path,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    signature=_signature(node, source),
                    language="python",
                )
            )
            self._stack.append((qualname, "class"))
            self.generic_visit(node)
            self._stack.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._visit_function(node)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._visit_function(node)

        def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
            parent_kind = self._stack[-1][1] if self._stack else ""
            qualname = self._qualname(node.name)
            definitions.append(
                Definition(
                    name=node.name,
                    qualname=qualname,
                    kind="method" if parent_kind == "class" else "function",
                    path=path,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    signature=_signature(node, source),
                    language="python",
                )
            )
            self._stack.append((qualname, "function"))
            self.generic_visit(node)
            self._stack.pop()

        def visit_Call(self, node: ast.Call) -> None:
            name, receiver = _call_name(node)
            if name:
                enclosing = self._stack[-1][0] if self._stack else None
                references.append(
                    Reference(
                        name=name,
                        path=path,
                        line=node.lineno,
                        enclosing=enclosing,
                        receiver=receiver,
                    )
                )
            self.generic_visit(node)

    _Visitor().visit(tree)
    return definitions, references, None


def _call_name(node: ast.Call) -> tuple[str | None, str | None]:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id, None
    if isinstance(func, ast.Attribute):
        try:
            receiver = ast.unparse(func.value)
        except Exception:
            receiver = None
        if receiver is not None and len(receiver) > 40:
            receiver = receiver[:40]
        return func.attr, receiver
    return None, None


def build_symbol_index(
    src: RepoSource, *, paths: Iterable[str] | None = None
) -> SymbolIndex:
    selected = list(src.files) if paths is None else list(paths)
    definitions: list[Definition] = []
    references: list[Reference] = []
    skipped: dict[str, str] = {}
    for path in selected:
        if not is_trace_candidate(path):
            skipped[path] = "filtered"
            continue
        text = src.files.get(path)
        if text is None:
            skipped[path] = "filtered"
            continue
        if len(text.encode("utf-8")) > MAX_FILE_BYTES:
            skipped[path] = "too_large"
            continue
        language = language_of(path)
        if language != "python":
            skipped[path] = "filtered"
            continue
        found_definitions, found_references, reason = _index_python(path, text)
        if reason:
            skipped[path] = reason
            continue
        definitions.extend(found_definitions)
        references.extend(found_references)
    by_name: dict[str, list[Definition]] = defaultdict(list)
    for item in definitions:
        by_name[item.name].append(item)
    return SymbolIndex(
        definitions=definitions,
        references=references,
        by_name=dict(by_name),
        skipped=skipped,
    )
