"""Build a reviewable Python validation target from static repository evidence."""
from __future__ import annotations

import ast
import io
import re
import shlex
import tokenize
from pathlib import Path

from .planner import readme_of
from .source_analysis import inspect_sources, module_files, read_code


_FENCE = re.compile(r"(?mi)^ {0,3}```([\w-]*)[ \t]*\n(.*?)^ {0,3}```[ \t]*$", re.S)
_PRINTS = re.compile(r"#\s*(?:prints?|outputs?|输出)\s*[:：]?\s+(.+)", re.I)
_EXPLANATION = re.compile(r"(?<=[\d\"'])\s*,\s+(?=(?:i\.e\.|the\s|rounded\b))", re.I)
_MAX_INLINE_CHARS = 6_000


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


def _script_command(project: Path, contents: str) -> tuple[list[str], Path]:
    command = contents.strip().removeprefix('$ ').strip()
    if '\n' in command or re.search(r'[;&|<>$`]', command):
        raise ValueError('not a literal single command')
    lexer = shlex.shlex(command, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ''
    lexer.escape = ''  # Keep Windows path separators; parse literal quoted arguments.
    argv = list(lexer)
    if len(argv) < 2 or argv[0] not in {'python', 'python3', 'python.exe'}:
        raise ValueError('not a python entrypoint')
    argv[0] = 'python'
    if argv[1] == '-m' and len(argv) >= 3:
        files = module_files(project, argv[2])
        if not files:
            raise ValueError('module not found in repository')
        script = files[-1]
        if script.name == '__init__.py':
            script = script.with_name('__main__.py')
    else:
        relative = Path(argv[1].replace('\\', '/'))
        if relative.anchor or ':' in argv[1] or '..' in relative.parts or relative.suffix != '.py':
            raise ValueError('not a repository script')
        script = project / relative
    script = script.resolve()
    if not script.is_relative_to(project.resolve()) or not script.is_file():
        raise ValueError('entrypoint not found')
    return argv, script


def _following_output(readme: str, block) -> tuple[list[str], int | None]:
    following = _FENCE.search(readme, block.end())
    if following is None or following[1].lower() not in {'', 'text', 'plaintext', 'output'}:
        return [], None
    heading = readme[block.end():following.start()].strip()
    if len(heading) > 120 or not re.fullmatch(r'[\s#*]*(?:(?:expected\s+)?outputs?|输出|预期输出|运行结果)\s*[:：]?[\s*]*', heading, re.I):
        return [], None
    outputs = following[2].strip('\n').splitlines()
    if not outputs or len(outputs) > 20 or sum(map(len, outputs)) > 800:
        return [], None
    return outputs, readme.count('\n', 0, following.end()) + 1


def propose(root: Path, project_dir: str) -> tuple[dict, dict | None]:
    """Propose documented examples first, then an asserted repository test file."""
    root = root.resolve()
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
                argv, script = _script_command(readme_base, contents)
                code = read_code(script)
            tree = ast.parse(code)
            files, missing, warnings = inspect_sources(readme_base, tree, script)
            dependencies.update(missing)
            outputs, output_end = _following_output(readme, block)
            outputs = outputs or _documented_output(code, tree)
        except (OSError, ValueError, SyntaxError, tokenize.TokenError):
            continue
        if not outputs:
            continue
        readme_path = (readme_base / name).relative_to(root).as_posix()
        start = readme.count("\n", 0, block.start(2)) + 1
        end = output_end or start + len(contents.splitlines()) - 1
        sources = list(dict.fromkeys([readme_path, *(path.relative_to(root).as_posix() for path in files)]))
        expected = r"\A" + r"\r?\n".join(re.escape(value) for value in outputs) + r"\r?\n?\Z"
        return {"status": "proposed", "inputs": ["兼容的 Python 与当前仓库快照；执行前核对依赖和数据条件。",
                *[f"需在执行环境中核对或准备导入模块 {name}，此处尚未验证可用性。" for name in missing], *warnings],
                "expected_output": outputs}, {
            "kind": "readme_example", "description": "运行 README 中带有明确预期输出的 Python 示例",
            "source_ref": f"{readme_path}:{start}-{end}", "source_files": sources,
            "argv": argv, "cwd": readme_base.relative_to(root).as_posix(), "stdout_regex": expected,
        }
    from .test_validation import propose_tests

    proposal, target = propose_tests(root, project_dir)
    if target is not None:
        return proposal, target
    return {"status": "needs_input", "inputs": [f"需要核对依赖 {name} 的可用性。" for name in sorted(dependencies)[:8]],
            "reason": "暂未找到有明确输出的 README 示例或包含断言的 Python 测试。请说明想验证什么结果，AI 可继续查找入口和依据；也可先做只诊断。"}, None
