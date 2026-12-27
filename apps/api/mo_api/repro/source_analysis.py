"""Bounded static import discovery, not an execution or availability check."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

MAX_SOURCE_FILES = 24
MAX_SOURCE_CHARS = 128_000


def read_code(path: Path) -> str:
    with path.open(encoding='utf-8-sig') as stream:
        code = stream.read(MAX_SOURCE_CHARS + 1)
    if len(code) > MAX_SOURCE_CHARS:
        raise ValueError('source exceeds inspection limit')
    return code


def module_files(project: Path, name: str, *, script_dir: Path | None = None) -> list[Path]:
    if not name or not all(part.isidentifier() for part in name.split('.')):
        return []
    parts = name.split('.')
    for base in dict.fromkeys([script_dir or project, project, project / 'src']):
        location = base.joinpath(*parts)
        package = location / '__init__.py'
        leaf = package if package.is_file() else location.with_suffix('.py')
        if not leaf.is_file():
            continue
        files = [base.joinpath(*parts[:index], '__init__.py') for index in range(1, len(parts))]
        return [p for p in [*files, leaf] if p.is_file()]
    return []


def inspect_sources(project: Path, tree: ast.Module, script: Path | None = None) -> tuple[list[Path], list[str], list[str]]:
    project = project.resolve()
    script = script.resolve() if script else None
    inspected: set[Path] = set()
    dependencies: set[str] = set()
    warnings: set[str] = set()
    pending: list[tuple[ast.Module, Path | None]] = [(tree, script)]
    if script:
        inspected.add(script)

    def enqueue(files):
        for path in files:
            path = path.resolve()
            if not path.is_relative_to(project):
                raise ValueError('import outside project')
            if path not in inspected:
                if len(inspected) >= MAX_SOURCE_FILES:
                    raise ValueError('source graph exceeds inspection limit')
                inspected.add(path)
                pending.append((ast.parse(read_code(path)), path))

    # Running a package module also executes its package initializers.
    if script:
        parent = script.parent
        while parent != project and parent.is_relative_to(project):
            if (parent / '__init__.py').is_file():
                enqueue([parent / '__init__.py'])
            parent = parent.parent

    while pending:
        current, path = pending.pop()
        for node in ast.walk(current):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'input':
                warnings.add('代码含交互输入，运行前需核对本次入口是否需要输入。')
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                prefix = node.module or ''
                if node.level:
                    if path is None:
                        raise ValueError('inline relative import has no package context')
                    base = project / 'src' if path.is_relative_to(project / 'src') else project
                    package = list(path.parent.relative_to(base).parts)
                    if node.level > len(package):
                        raise ValueError('relative import outside package')
                    prefix = '.'.join([*package[:len(package) - node.level + 1], *([prefix] if prefix else [])])
                names = [prefix] if prefix else []
                # `from package import child` may name a submodule rather than a symbol.
                for alias in node.names:
                    child = f'{prefix}.{alias.name}' if prefix else alias.name
                    enqueue(module_files(project, child, script_dir=script.parent if script else None))
            for name in names:
                local = module_files(project, name, script_dir=script.parent if script else None)
                if local:
                    enqueue(local)
                elif name.split('.')[0] not in sys.stdlib_module_names:
                    dependencies.add(name.split('.')[0])
    if any(path.is_relative_to(project / 'src') for path in inspected):
        warnings.add('仓库采用 src 布局，运行前需在工作区环境中安装本地项目；此处尚未安装。')
    return sorted(inspected), sorted(dependencies), sorted(warnings)
