"""Propose one bounded, asserted Python test file without importing repository code."""
from __future__ import annotations

import ast
import os
from collections import deque
from itertools import islice
from pathlib import Path

from .source_analysis import inspect_sources, module_files


_MAX_ENTRIES = 1024
_MAX_DEPTH = 4
_MAX_CANDIDATES = 128
_MAX_CODE_BYTES = 32_000
_MAX_TESTS = 50
_MAX_SOURCE_FILES = 32
_EXCLUDED = {"__pycache__", "node_modules", "venv", "env", "build", "dist"}
_UNITTEST_ASSERTIONS = {
    "assertEqual", "assertNotEqual", "assertTrue", "assertFalse", "assertIs", "assertIsNot",
    "assertIsNone", "assertIsNotNone", "assertIn", "assertNotIn", "assertIsInstance",
    "assertNotIsInstance", "assertRaises", "assertRaisesRegex", "assertWarns",
    "assertWarnsRegex", "assertLogs", "assertNoLogs", "assertAlmostEqual",
    "assertNotAlmostEqual", "assertGreater", "assertGreaterEqual", "assertLess",
    "assertLessEqual", "assertRegex", "assertNotRegex", "assertCountEqual",
    "assertMultiLineEqual", "assertSequenceEqual", "assertListEqual", "assertTupleEqual",
    "assertSetEqual", "assertDictEqual",
}
_NUMPY_ASSERTIONS = {
    "assert_", "assert_equal", "assert_allclose", "assert_array_equal", "assert_almost_equal",
    "assert_array_almost_equal", "assert_array_less", "assert_approx_equal", "assert_raises",
    "assert_raises_regex", "assert_array_max_ulp", "assert_array_almost_equal_nulp",
}


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix else ""
    return ""


def _imports(tree: ast.Module) -> dict[str, str]:
    names = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                names[alias.asname or alias.name.split(".")[0]] = alias.name if alias.asname else alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                names[alias.asname or alias.name] = f"{node.module}.{alias.name}"
    return names


def _ordinary(path: Path, root: Path) -> bool:
    return not path.is_symlink() and not path.is_junction() and path.resolve().is_relative_to(root)


def _candidates(project: Path) -> tuple[list[Path], list[str]]:
    remaining = _MAX_ENTRIES
    found: list[Path] = []
    warnings: list[str] = []
    pending = deque([(project, 0, False)])
    while pending and remaining > 0 and len(found) < _MAX_CANDIDATES:
        directory, depth, test_directory = pending.popleft()
        try:
            with os.scandir(directory) as scanner:
                entries = [Path(entry.path) for entry in islice(scanner, remaining + 1)]
            if len(entries) > remaining:
                warnings.append("测试目录条目超过静态扫描上限，未继续展开该目录。")
                break
            remaining -= len(entries)
            for path in sorted(entries, key=lambda item: item.name):
                if path.name.startswith(".") or path.name in _EXCLUDED or not _ordinary(path, project):
                    continue
                if (test_directory or depth == 0) and path.is_file() and path.suffix == ".py" and (
                    path.name.startswith("test_") or path.name.endswith("_test.py")
                ):
                    found.append(path)
                    if len(found) == _MAX_CANDIDATES:
                        warnings.append("测试候选已达到静态扫描上限，只比较已检查的文件。")
                        break
                elif path.is_dir() and depth < _MAX_DEPTH:
                    is_tests = test_directory or path.name in {"tests", "test"}
                    is_package = (path / "__init__.py").is_file() or directory.name == "src"
                    if is_tests or is_package or (depth == 0 and path.name == "src"):
                        pending.append((path, depth + 1, is_tests))
        except OSError:
            warnings.append("部分测试目录无法读取。")
    return found, warnings


def _read_tree(path: Path) -> tuple[ast.Module, int]:
    with path.open("rb") as stream:
        content = stream.read(_MAX_CODE_BYTES + 1)
    if len(content) > _MAX_CODE_BYTES:
        raise ValueError("test source exceeds inspection limit")
    return ast.parse(content), len(content)


def _unittest_classes(project: Path, script: Path, tree: ast.Module) -> set[str]:
    modules = {script: tree}

    def resolve(path: Path, name: str, seen: set[tuple[Path, str]]) -> bool:
        key = (path, name)
        if not name or key in seen or len(seen) >= _MAX_SOURCE_FILES:
            return False
        seen = seen | {key}
        current = modules[path]
        classes = {node.name: node for node in current.body if isinstance(node, ast.ClassDef)}
        if name in classes:
            return any(resolve(path, _dotted(base), seen) for base in classes[name].bases)
        imports = _imports(current)
        for node in current.body:
            if isinstance(node, ast.ImportFrom) and node.level:
                base = project / "src" if path.is_relative_to(project / "src") else project
                package = list(path.parent.relative_to(base).parts)
                if node.level > len(package):
                    continue
                prefix = [*package[:len(package) - node.level + 1], *([node.module] if node.module else [])]
                for alias in node.names:
                    imports[alias.asname or alias.name] = ".".join([*prefix, alias.name])
        head, _, tail = name.partition(".")
        if head not in imports:
            return False
        expanded = ".".join([imports[head], *([tail] if tail else [])])
        if expanded == "unittest.TestCase":
            return True
        module, _, symbol = expanded.rpartition(".")
        files = module_files(project, module, script_dir=path.parent)
        if not files:
            return False
        imported = files[-1].resolve()
        if not _ordinary(imported, project):
            return False
        if imported not in modules:
            if len(modules) >= _MAX_SOURCE_FILES:
                return False
            modules[imported], _ = _read_tree(imported)
        return resolve(imported, symbol, seen)

    return {node.name for node in tree.body if isinstance(node, ast.ClassDef) and resolve(script, node.name, set())}


def _asserted(function: ast.FunctionDef | ast.AsyncFunctionDef, unittest: bool, imports: dict[str, str]) -> bool:
    arguments = function.args.posonlyargs + function.args.args
    receiver = arguments[0].arg if arguments else None
    pending = list(function.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            parts = _dotted(node.func).split(".")
            expanded = ".".join([imports.get(parts[0], ""), *parts[1:]])
            if expanded.startswith("numpy.testing.") and expanded.removeprefix("numpy.testing.") in _NUMPY_ASSERTIONS:
                return True
        if (unittest and isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == receiver
                and node.func.attr in _UNITTEST_ASSERTIONS):
            return True
        pending.extend(ast.iter_child_nodes(node))
    return False


def _tests(tree: ast.Module, unittest_classes: set[str]) -> tuple[str | None, int, str | None]:
    imports = _imports(tree)
    uses_pytest = False
    for node in tree.body:
        if isinstance(node, ast.Import):
            uses_pytest |= any(alias.name == "pytest" for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            uses_pytest |= node.module == "pytest"
    test_count = 0
    asserted_nodes: list[str] = []
    pytest_test = False
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            test_count += 1
            pytest_test = True
            if _asserted(node, False, imports):
                asserted_nodes.append(node.name)
        elif isinstance(node, ast.ClassDef):
            is_unittest = node.name in unittest_classes
            if not is_unittest and (not node.name.startswith("Test") or any(
                isinstance(member, ast.FunctionDef) and member.name in {"__init__", "__new__"}
                for member in node.body
            )):
                continue
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)) and member.name.startswith("test_"):
                    test_count += 1
                    pytest_test |= not is_unittest
                    if _asserted(member, is_unittest, imports):
                        asserted_nodes.append(f"{node.name}::{member.name}")
    if not asserted_nodes:
        return None, test_count, None
    if test_count > _MAX_TESTS:
        return "pytest", test_count, min(asserted_nodes)
    return "pytest" if pytest_test or uses_pytest else "unittest", test_count, None


def _support_files(root: Path, script: Path, framework: str) -> list[Path]:
    files = []
    for parent in [script.parent, *script.parent.parents]:
        if not parent.is_relative_to(root):
            break
        names = ("__init__.py", "conftest.py") if framework == "pytest" else ("__init__.py",)
        for name in names:
            path = parent / name
            if path.is_file() and _ordinary(path, root):
                files.append(path)
    return files


def propose_tests(root: Path, project_dir: str) -> tuple[dict, dict | None]:
    """Bind a single test file and its static source evidence for later approval."""
    empty = {"status": "needs_input", "inputs": [], "reason":
             "未在有界扫描内找到含实际断言的小型 Python 测试文件。请补充测试入口和通过条件。"}
    root = root.resolve()
    project = root / project_dir
    try:
        if not _ordinary(project, root) or not project.is_dir():
            return empty, None
        project = project.resolve()
        candidates, warnings = _candidates(project)
    except OSError:
        return empty, None
    ranked = []
    for script in candidates:
        try:
            tree, size = _read_tree(script)
            framework, count, node = _tests(tree, _unittest_classes(project, script, tree))
            relative = script.relative_to(project).as_posix()
            if framework is None:
                continue
            if framework == "unittest" and not all(part.isidentifier() for part in Path(relative).with_suffix("").parts):
                continue
            ranked.append((count, size, relative, script, tree, framework, node))
        except (OSError, ValueError, SyntaxError):
            continue
    for _, _, relative, script, tree, framework, node in sorted(ranked, key=lambda item: item[:3]):
        try:
            files, dependencies, source_warnings = inspect_sources(project, tree, script)
            sources = {script, *files}
            dependencies = set(dependencies)
            source_warnings = list(source_warnings)
            for support in _support_files(root, script, framework):
                support_tree, _ = _read_tree(support)
                support_project = project if support.is_relative_to(project) else root
                extra, imports, notes = inspect_sources(support_project, support_tree, support)
                sources.update([support, *extra])
                dependencies.update(imports)
                source_warnings.extend(notes)
            if len(sources) > _MAX_SOURCE_FILES or any(not _ordinary(path, root) for path in sources):
                continue
        except (OSError, ValueError, SyntaxError):
            continue
        source_ref = script.relative_to(root).as_posix()
        selection = f"{relative}::{node}" if node else relative
        argv = ["python", "-m", framework, selection]
        if framework == "pytest":
            argv.extend(["-q", "--color=no", "-o", "addopts="])
            dependencies.add("pytest")
        inputs = ["执行前需要确认兼容的 Python、项目导入路径及测试所需的环境和数据；静态发现尚未运行测试。"]
        inputs.extend(f"需要在批准后的环境准备中核对依赖 {name} 的可用性。" for name in sorted(dependencies))
        proposal = {
            "status": "proposed", "inputs": inputs,
            "expected_output": [f"{framework} 正常退出，所选范围至少有 1 项测试通过，且没有失败或错误；全部跳过不算通过。"],
            "reason": f"{relative} 含可识别测试及实际断言；按测试数量、文件大小和路径顺序选择一个文件。",
        }
        if node:
            proposal["reason"] += f"该文件测试较多，本次仅选择 {node}；参数化可能展开为多项用例。"
        all_warnings = list(dict.fromkeys([*warnings, *source_warnings]))
        if all_warnings:
            proposal["warnings"] = all_warnings
            inputs.extend(all_warnings)
        if framework == "pytest":
            inputs.append("已清空 pytest 的默认附加参数；仓库的 conftest 和插件仍可能影响收集与运行，需要审阅。")
        return proposal, {
            "kind": "test_suite", "description": f"仅运行 {selection} 中的测试；通过仅代表所选范围的检查通过。",
            "source_ref": source_ref,
            "source_files": sorted(path.relative_to(root).as_posix() for path in sources),
            "argv": argv, "cwd": project_dir, "test_framework": framework,
        }
    if warnings:
        empty["warnings"] = warnings
    return empty, None
