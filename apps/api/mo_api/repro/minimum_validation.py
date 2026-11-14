"""Build a reviewable Python validation target from static repository evidence."""
from __future__ import annotations

import ast
import io
import re
import sys
import tokenize
from pathlib import Path

from .planner import readme_of


_FENCE = re.compile(r"(?mi)^ {0,3}```(python(?:3)?|py|bash|sh|shell|console|powershell)?[ \t]*\n(.*?)^ {0,3}```[ \t]*$", re.S)
_SCRIPT = re.compile(r"(?:\$ +)?python(?:3)? +([\w./-]+\.py)", re.I)
_PRINTS = re.compile(r"#\s*(?:prints?|outputs?|输出)\s*[:：]?\s+(.+)", re.I)
_EXPLANATION = re.compile(r"(?<=[\d\"'])\s*,\s+(?=(?:i\.e\.|the\s|rounded\b))", re.I)
_EXTERNAL_MODULES = {"ctypes", "ftplib", "http", "importlib", "multiprocessing", "os", "socket", "subprocess", "urllib"}
_UNSUPPORTED_CALLS = {"__import__", "breakpoint", "eval", "exec", "input", "open"}
_MAX_CODE_BYTES = 32_000
_MAX_INLINE_CHARS = 6_000
_MAX_SOURCE_FILES = 24


def _read_code(path: Path) -> str:
    with path.open(encoding="utf-8") as stream:
        code = stream.read(_MAX_CODE_BYTES + 1)
    if len(code) > _MAX_CODE_BYTES:
        raise ValueError("source exceeds inspection limit")
    return code


def _documented_output(code: str, tree: ast.Module) -> list[str]:
    prints = [node.lineno for statement in tree.body if isinstance(statement, ast.Expr)
              for node in [statement.value] if isinstance(node, ast.Call)
              and isinstance(node.func, ast.Name) and node.func.id == "print"]
    comments = {token.start[0]: _PRINTS.fullmatch(token.string)
                for token in tokenize.generate_tokens(io.StringIO(code).readline) if token.type == tokenize.COMMENT}
    if not prints or len(prints) > 8 or any(not comments.get(line) for line in prints):
        return []
    outputs = [_EXPLANATION.split(comments[line][1], maxsplit=1)[0].strip() for line in prints]
    return outputs if all(value and len(value) <= 100 for value in outputs) else []


def _module_files(project: Path, name: str) -> list[Path]:
    parts = name.split(".")
    base = project.joinpath(*parts)
    files = [project.joinpath(*parts[:index], "__init__.py") for index in range(1, len(parts))]
    package = base / "__init__.py"
    files.append(package if package.is_file() else base.with_suffix(".py"))
    return [path for path in files if path.is_file()] if files[-1].is_file() else []


def _check_sources(project: Path, tree: ast.Module, script: Path | None) -> tuple[list[Path], list[str]]:
    inspected = {script} if script else set()
    unresolved: set[str] = set()
    pending = [tree]
    while pending:
        for node in ast.walk(pending.pop()):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _UNSUPPORTED_CALLS:
                raise ValueError("example needs a runtime input or dynamic code")
            if isinstance(node, ast.ImportFrom) and (node.level or not node.module):
                raise ValueError("relative import needs manual inspection")
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                modules = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module]
                for name in modules:
                    base = name.split(".")[0]
                    if base in _EXTERNAL_MODULES:
                        raise ValueError("environment or network access needs review")
                    local = _module_files(project, name)
                    if not local and base not in sys.stdlib_module_names:
                        unresolved.add(name)
                    for path in local:
                        if path not in inspected:
                            if len(inspected) >= _MAX_SOURCE_FILES:
                                raise ValueError("source graph exceeds inspection limit")
                            inspected.add(path)
                            pending.append(ast.parse(_read_code(path)))
    return sorted(inspected), sorted(unresolved)


def propose(root: Path, project_dir: str) -> tuple[dict, dict | None]:
    """Use an inline documented example or an existing script with explicit expected stdout."""
    project = root / project_dir
    readme_base = project
    name, readme = readme_of(project)
    if name is None and project != root:
        readme_base = root
        name, readme = readme_of(root)
    dependencies: set[str] = set()
    for block in _FENCE.finditer(readme):
        language, contents = block.groups()
        script = None
        try:
            if (language or "").lower() in {"python", "python3", "py"}:
                code = contents.strip("\n")
                if len(code) > _MAX_INLINE_CHARS:
                    continue
                argv = ["python", "-c", code]
            else:
                match = _SCRIPT.fullmatch(contents.strip())
                if match is None:
                    continue
                relative = Path(match[1])
                if relative.anchor or ".." in relative.parts or relative.parts[0].startswith("-"):
                    continue
                script = (readme_base / relative).resolve()
                if not script.is_relative_to(readme_base.resolve()):
                    continue
                code = _read_code(script)
                argv = ["python", match[1]]
            tree = ast.parse(code)
            files, missing = _check_sources(script.parent if script else readme_base, tree, script)
            dependencies.update(missing)
            outputs = _documented_output(code, tree)
        except (OSError, ValueError, SyntaxError, tokenize.TokenError):
            continue
        if not outputs or missing:
            continue
        readme_path = (readme_base / name).relative_to(root).as_posix()
        start = readme.count("\n", 0, block.start(2)) + 1
        end = start + len(contents.splitlines()) - 1
        sources = list(dict.fromkeys([readme_path, *(path.relative_to(root).as_posix() for path in files)]))
        expected = r"\A" + r"\r?\n".join(re.escape(value) for value in outputs) + r"\r?\n?\Z"
        return {"status": "proposed", "inputs": ["兼容的 Python 与当前仓库快照。", "静态检查未发现需要用户提供的额外输入。"],
                "expected_output": outputs}, {
            "kind": "readme_example", "description": "运行 README 中带有明确预期输出的 Python 示例",
            "source_ref": f"{readme_path}:{start}-{end}", "source_files": sources,
            "argv": argv, "cwd": readme_base.relative_to(root).as_posix(), "stdout_regex": expected,
        }
    return {"status": "needs_input", "inputs": [f"需要核对依赖 {name} 的可用性。" for name in sorted(dependencies)[:8]],
            "reason": "暂未找到能从 README 和代码核实输入、依赖及预期输出的最小示例。可补充一条已知命令和通过条件，或改用只诊断模式。"}, None
