"""Symbol index for the mechanism explainer.

Python files use the standard-library ``ast`` module. C and C++ use tree-sitter
when its wheel imports, and a regex fallback when it does not. Nothing here
downloads a grammar.
"""
from __future__ import annotations

import ast
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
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
    "demo",
    "demos",
    "docker",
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
    in_loop: bool = False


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
            self._loops = 0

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

        def visit_For(self, node: ast.For) -> None:
            self._loops += 1
            self.generic_visit(node)
            self._loops -= 1

        def visit_While(self, node: ast.While) -> None:
            self._loops += 1
            self.generic_visit(node)
            self._loops -= 1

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
                        in_loop=self._loops > 0,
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


def _load_cpp_parser(language: Language):
    """Return a tree-sitter parser, or None when the wheel cannot be imported."""
    try:
        import tree_sitter as ts

        if language == "c":
            import tree_sitter_c as grammar
        else:
            import tree_sitter_cpp as grammar
        return ts.Parser(ts.Language(grammar.language()))
    except Exception:
        return None


def _bytes_text(node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _declarator_name(node, source: bytes) -> tuple[str, str] | None:
    current = node
    while current is not None and current.type not in {
        "identifier",
        "field_identifier",
        "qualified_identifier",
        "destructor_name",
    }:
        current = current.child_by_field_name("declarator")
    if current is None:
        return None
    if current.type == "qualified_identifier":
        full = _bytes_text(current, source).replace(" ", "")
        name_node = current.child_by_field_name("name")
        short = _bytes_text(name_node, source) if name_node is not None else full.split("::")[-1]
        return short, full
    text = _bytes_text(current, source)
    return text, text


def _cpp_signature(node, source: bytes) -> str:
    body = node.child_by_field_name("body")
    raw = (
        source[node.start_byte : body.start_byte].decode("utf-8", errors="replace")
        if body is not None
        else _bytes_text(node, source)
    )
    text = " ".join(raw.split())
    if text.endswith("{"):
        text = text[:-1].rstrip()
    return text[:160]


def _cpp_in_loop(node) -> bool:
    current = getattr(node, "parent", None)
    while current is not None:
        if current.type in {"for_statement", "while_statement", "for_range_loop"}:
            return True
        current = getattr(current, "parent", None)
    return False


def _cpp_call(node, source: bytes) -> tuple[str | None, str | None]:
    func = node.child_by_field_name("function")
    if func is None:
        return None, None
    if func.type == "identifier":
        return _bytes_text(func, source), None
    if func.type == "template_function":
        # searchBaseLayerST<true>(...): the call target is the name before the template args.
        name_node = func.child_by_field_name("name")
        if name_node is not None:
            text = _bytes_text(name_node, source)
            return text.split("::")[-1], None
        return None, None
    if func.type == "field_expression":
        field = func.child_by_field_name("field")
        argument = func.child_by_field_name("argument")
        name = _bytes_text(field, source) if field is not None else None
        if field is not None and field.type == "template_method":
            inner = field.child_by_field_name("name")
            name = _bytes_text(inner, source) if inner is not None else name
        receiver = _bytes_text(argument, source) if argument is not None else None
        if receiver is not None and len(receiver) > 40:
            receiver = receiver[:40]
        return name, receiver
    if func.type == "qualified_identifier":
        name_node = func.child_by_field_name("name")
        if name_node is not None:
            return _bytes_text(name_node, source), None
        return _bytes_text(func, source).split("::")[-1], None
    return None, None


def _error_ratio(root, total: int) -> float:
    if total <= 0:
        return 0.0
    covered = 0

    def walk(node, inside: bool) -> None:
        nonlocal covered
        next_inside = inside
        if node.type == "ERROR":
            if not inside:
                covered += max(0, node.end_byte - node.start_byte)
            next_inside = True
        for child in node.children:
            walk(child, next_inside)

    walk(root, False)
    return covered / total


def _index_tree_sitter(path: str, text: str, language: Language, parser):
    source = text.encode("utf-8")
    tree = parser.parse(source)
    if tree.root_node.has_error and _error_ratio(tree.root_node, len(source)) > 0.30:
        # Macro-heavy files (LightGBM gbdt.cpp) confuse tree-sitter; the brace-matching
        # regex index still finds the definitions and the calls inside them.
        definitions, references, _reason = _index_regex(path, text, language)
        return definitions, references, "regex_fallback"
    definitions: list[Definition] = []
    references: list[Reference] = []
    stack: list[str] = []

    def visit(node) -> None:
        if node.type == "template_declaration":
            for child in node.children:
                visit(child)
            return
        if node.type in {"class_specifier", "struct_specifier"}:
            name_node = node.child_by_field_name("name")
            if name_node is not None:
                name = _bytes_text(name_node, source)
                qualname = f"{stack[-1]}::{name}" if stack else name
                definitions.append(
                    Definition(
                        name=name,
                        qualname=qualname,
                        kind="class",
                        path=path,
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        signature=_cpp_signature(node, source),
                        language=language,
                    )
                )
                stack.append(qualname)
                body = node.child_by_field_name("body")
                if body is not None:
                    for child in body.children:
                        visit(child)
                stack.pop()
            return
        if node.type == "function_definition":
            declarator = node.child_by_field_name("declarator")
            named = _declarator_name(declarator, source) if declarator is not None else None
            if named is not None:
                short, qual_tail = named
                if "::" in qual_tail:
                    qualname = qual_tail
                    kind = "method"
                elif stack:
                    qualname = f"{stack[-1]}::{short}"
                    kind = "method"
                else:
                    qualname = short
                    kind = "function"
                definitions.append(
                    Definition(
                        name=short,
                        qualname=qualname,
                        kind=kind,
                        path=path,
                        start_line=node.start_point[0] + 1,
                        end_line=node.end_point[0] + 1,
                        signature=_cpp_signature(node, source),
                        language=language,
                    )
                )
                stack.append(qualname)
                body = node.child_by_field_name("body")
                if body is not None:
                    for child in body.children:
                        visit(child)
                stack.pop()
            return
        if node.type == "call_expression":
            name, receiver = _cpp_call(node, source)
            if name:
                references.append(
                    Reference(
                        name=name,
                        path=path,
                        line=node.start_point[0] + 1,
                        enclosing=stack[-1] if stack else None,
                        receiver=receiver,
                        in_loop=_cpp_in_loop(node),
                    )
                )
        for child in node.children:
            visit(child)

    visit(tree.root_node)
    if tree.root_node.has_error:
        definitions, references = _patch_error_bodies(text, definitions, references)
    return definitions, references, None


_RECV_CALL_RE = re.compile(r"(?:\b(\w+)\s*(?:->|\.)\s*)?\b([A-Za-z_]\w*)\s*\(")


def _patch_error_bodies(text: str, definitions: list[Definition], references: list[Reference]):
    """Small parse errors (LightGBM's FunctionTimer macros) cut a function body short and
    drop the calls after the error (tree_learner_->Train). Re-close bodies by brace matching
    and add the calls tree-sitter missed, with their receiver."""
    lines = text.splitlines()
    seen = {(ref.name, ref.line) for ref in references}
    fixed: list[Definition] = []
    for item in definitions:
        if item.kind != "class":
            end = _brace_end(lines, item.start_line)
            if end > item.end_line and end - item.start_line < 600:
                item = replace(item, end_line=end)
        fixed.append(item)
    funcs = [item for item in fixed if item.kind != "class"]
    for item in funcs:
        inner = [other for other in funcs if other is not item
                 and item.start_line < other.start_line <= item.end_line]
        for number in range(item.start_line + 1, item.end_line + 1):
            if any(other.start_line <= number <= other.end_line for other in inner):
                continue
            for match in _RECV_CALL_RE.finditer(lines[number - 1]):
                receiver, name = match.group(1), match.group(2)
                if name in _NOT_CALLS or (name, number) in seen:
                    continue
                seen.add((name, number))
                references.append(Reference(name=name, path=item.path, line=number,
                                            enclosing=item.qualname, receiver=receiver))
    return fixed, references


_DEF_RE = re.compile(
    r"^[\t ]*(?:[\w:~*&<> ]+?)?\b([\w:~]+)\s*\([^;{}]*\)\s*(?:const)?\s*\{",
    re.M,
)
_CALL_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
_NOT_CALLS = frozenset({"if", "for", "while", "switch", "return", "sizeof"})
_CONTROL_WORDS = frozenset({"if", "for", "while", "switch", "catch", "else", "do", "return", "sizeof", "defined", "elif"})


def _brace_end(lines: list[str], start: int) -> int:
    depth = 0
    seen = False
    for number in range(start, len(lines) + 1):
        for char in lines[number - 1]:
            if char == "{":
                depth += 1
                seen = True
            elif char == "}":
                depth -= 1
                if seen and depth <= 0:
                    return number
    return len(lines) or start


def _index_regex(path: str, text: str, language: Language):
    definitions: list[Definition] = []
    references: list[Reference] = []
    lines = text.splitlines()
    defined_on: dict[int, set[str]] = {}
    for match in _DEF_RE.finditer(text):
        raw = match.group(1)
        short = raw.split("::")[-1]
        if short in _CONTROL_WORDS:
            # `if (...) {` / `for (...) {` look like definitions to the regex.
            continue
        start = text.count("\n", 0, match.start()) + 1
        signature = " ".join(match.group(0).replace("{", " ").split())[:160]
        definitions.append(
            Definition(
                name=short,
                qualname=raw,
                kind="method" if "::" in raw else "function",
                path=path,
                start_line=start,
                end_line=_brace_end(lines, start),
                signature=signature,
                language=language,
            )
        )
        defined_on.setdefault(start, set()).add(short)
    for number, line in enumerate(lines, start=1):
        for call in _RECV_CALL_RE.finditer(line):
            receiver, name = call.group(1), call.group(2)
            if name in _NOT_CALLS or name in defined_on.get(number, ()):
                continue
            owner = None
            for item in definitions:
                if item.start_line <= number <= item.end_line and (
                    owner is None or item.start_line >= owner.start_line
                ):
                    owner = item
            references.append(Reference(name, path, number, owner.qualname if owner else None, receiver))
    return definitions, references, "regex_fallback"


def _index_c_family(path: str, text: str, language: Language):
    parser = _load_cpp_parser(language)
    if parser is None:
        return _index_regex(path, text, language)
    return _index_tree_sitter(path, text, language, parser)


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
        if language == "python":
            found_definitions, found_references, reason = _index_python(path, text)
        elif language in {"c", "cpp"}:
            found_definitions, found_references, reason = _index_c_family(path, text, language)
        else:
            skipped[path] = "filtered"
            continue
        if reason == "parse_failed":
            skipped[path] = reason
            continue
        if reason:
            skipped[path] = reason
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
