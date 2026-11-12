"""Read-only manifest inspection and reproduction environment planning."""

from __future__ import annotations

import configparser
import hashlib
import json
import re
import shlex
import tomllib
from pathlib import Path

from packaging.markers import Marker, default_environment
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from .profiles import GPU_ONLY_PACKAGES, profile_for

DEP_FILES = ("requirements.txt", "requirements-dev.txt", "requirements/base.txt", "setup.py",
             "setup.cfg", "pyproject.toml", "environment.yml", "environment.yaml", "Pipfile",
             "Dockerfile", "conda.yaml")
README_NAMES = ("README.md", "README.rst", "README.txt", "README", "readme.md", "README_zh.md",
                "README_CN.md", "README.zh-CN.md")
GPU_HINT = re.compile(r"\b(cuda|nvidia|gpu|cudnn|apex|deepspeed|flash[-_]?attn|bitsandbytes|triton|nccl|A100|V100|RTX)\b", re.I)
CPU_SUPPORT = re.compile(
    r"\b(?:no\s+(?:a\s+)?(?:nvidia\s+)?(?:gpu|cuda)\b|without\s+(?:an?\s+)?(?:nvidia\s+)?(?:gpu|cuda)\b|"
    r"(?:does|do|did)\s+not\s+require\s+(?:an?\s+)?(?:nvidia\s+)?(?:gpu|cuda)\b|"
    r"(?:gpu|cuda)\s+(?:(?:is|are)\s+)?(?:optional|not\s+required)|cpu[- ]only|"
    r"(?:runs?|works?|running|works\s+fine)\s+on\s+(?:the\s+)?cpu|cpu\s+(?:is\s+)?supported|supports?\s+cpu)\b|"
    r"(?:无需|不需要)\s*(?:GPU|CUDA)|(?:支持|可用)\s*CPU|CPU\s*(?:可运行|可用|可选)", re.I)
GPU_REQUIRED = re.compile(
    r"\b(?:(?:requires?|needs?|must\s+have)\s+(?:an?\s+)?(?:nvidia\s+)?(?:gpu|cuda)\b|"
    r"(?:gpu|cuda)\s+(?:(?:is|are)\s+)?(?:required|mandatory|only)\b|gpu[- ]only\b)|"
    r"(?:必须|需要)\s*(?:NVIDIA\s+)?(?:GPU|CUDA)|(?:GPU|CUDA)\s*(?:必需|必选)", re.I)
DATA_HINT = re.compile(r"(?:download|下载|dataset|数据集|data/)[^\n]{0,160}", re.I)
WEIGHT_HINT = re.compile(r"(?:pretrained|checkpoint|weights?|权重|\.pth|\.ckpt|\.safetensors)[^\n]{0,160}", re.I)
URL = re.compile(r"https?://[^\s)\]>\"'`]+")
CODE_BLOCK = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.S)
CMD_LINE = re.compile(r"^\s*(?:\$\s*)?((?:python3?|bash|sh|pip|conda|make|torchrun|accelerate|uv|jupyter)\b[^\n]*)", re.M)
README_PYTHON = re.compile(r"\bpython\s*(>=|==|<=|>|<|=|版本)?\s*(3\.\d+(?:\.\d+)?)", re.I)
INCLUDE = re.compile(r"^(?:(-r|--requirement)|(-c|--constraint))(?:\s+|=|(?<=-r)|(?<=-c))(.+)$")
MAX_MANIFEST_BYTES = 256 * 1024
MAX_MANIFEST_FILES = 128


def _gpu_support(readme: str, dependency_names: set[str]) -> str:
    cpu = gpu = False
    for statement in re.split(r"[\n。；;.!?]+", readme):
        remaining, cpu_count = CPU_SUPPORT.subn(" ", statement)
        cpu = cpu or bool(cpu_count)
        # Remove CPU phrases so “No GPU required” cannot also imply a GPU requirement.
        gpu = gpu or bool(GPU_REQUIRED.search(remaining))
    if cpu and (gpu or dependency_names & GPU_ONLY_PACKAGES):
        return "conflicting"
    if gpu:
        return "gpu_required"
    return "cpu_supported" if cpu else "unknown"


def _read(path: Path, limit: int = 60_000) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            return stream.read(limit)
    except OSError:
        return ""


def readme_of(root: Path) -> tuple[str | None, str]:
    for name in README_NAMES:
        path = root / name
        if path.is_file():
            return name, _read(path)
    for path in sorted(root.glob("README*")):
        if path.is_file():
            return path.name, _read(path)
    return None, ""


def _record_requirement(text: str, source: str) -> dict:
    req = Requirement(text)
    specs = sorted(req.specifier, key=str)
    single = specs[0] if len(specs) == 1 else None
    return {
        "name": canonicalize_name(req.name), "specifier": str(req.specifier),
        "op": single.operator if single else None, "version": single.version if single else None,
        "extras": sorted(req.extras), "marker": str(req.marker) if req.marker else None,
        "direct_reference": req.url is not None, "source": source,
    }


def parse_requirements(text: str) -> list[dict]:
    """Parse standalone PEP 508 requirement lines."""
    records = []
    for _, line in _requirement_lines(text):
        try:
            records.append(_record_requirement(line, "requirements"))
        except InvalidRequirement:
            continue
    return records


def _requirement_lines(text: str):
    pending = ""
    start = 0
    for number, raw in enumerate(text.splitlines(), 1):
        if not pending:
            start = number
        line = re.sub(r"(?:^|\s+)#.*$", "", raw).strip()
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        if line or pending:
            yield start, (pending + line).strip()
        pending = ""
    if pending:
        yield start, pending + "\\"


def _requirements_for_project(root: Path, project: Path) -> dict:
    requirements: list[dict] = []
    constraints: list[dict] = []
    optional: dict[str, list[dict]] = {}
    unresolved: list[dict] = []
    hashes: dict[str, str] = {}
    python_specs: list[str] = []
    parsed: set[tuple[Path, bool]] = set()

    def issue(path: str, reason: str, line: int | None = None) -> None:
        issue_data = {"source": path, "reason": reason}
        if line is not None:
            issue_data["line"] = line
        if issue_data not in unresolved:
            unresolved.append(issue_data)

    def relative(path: Path) -> str:
        return path.relative_to(root).as_posix()

    def metadata(path: Path) -> str | None:
        label = relative(path)
        if label not in hashes and len(hashes) >= MAX_MANIFEST_FILES:
            issue(label, "manifest_limit")
            return None
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_MANIFEST_BYTES + 1)
            if len(data) > MAX_MANIFEST_BYTES:
                issue(label, "manifest_too_large")
                return None
            hashes[label] = hashlib.sha256(data).hexdigest()
            return data.decode("utf-8-sig")
        except (OSError, UnicodeError):
            issue(label, "manifest_unreadable")
            return None

    def add_python(value, label: str) -> None:
        if not isinstance(value, str):
            issue(label, "invalid_python_specifier")
            return
        try:
            SpecifierSet(value)
        except InvalidSpecifier:
            issue(label, "invalid_python_specifier")
            return
        if value.strip():
            python_specs.append(value)

    def add_items(items, target: list[dict], label: str, line: int | None = None) -> None:
        if not isinstance(items, list):
            issue(label, "dynamic_or_invalid_dependencies", line)
            return
        for item in items:
            if not isinstance(item, str):
                issue(label, "invalid_requirement", line)
                continue
            try:
                record = _record_requirement(item, label)
            except InvalidRequirement:
                issue(label, "invalid_or_unsupported_requirement", line)
                continue
            if record["direct_reference"]:
                issue(label, "direct_reference_requires_review", line)
            target.append(record)

    def requirement_file(path: Path, constraint: bool, stack: tuple[Path, ...] = ()) -> None:
        label = relative(path)
        if path in stack:
            issue(label, "include_cycle")
            return
        if len(stack) >= 32:
            issue(label, "manifest_limit")
            return
        key = path, constraint
        if key in parsed:
            return
        parsed.add(key)
        text = metadata(path)
        if text is None:
            return
        target = constraints if constraint else requirements
        for line_number, line in _requirement_lines(text):
            match = INCLUDE.fullmatch(line)
            if match:
                try:
                    values = shlex.split(match[3], posix=False)
                    if len(values) != 1:
                        raise ValueError
                    name = values[0].strip("'\"")
                    if ":" in name or not name or name.startswith(("/", "\\")):
                        raise ValueError
                    candidate = (path.parent / name).resolve()
                    if not candidate.is_relative_to(project):
                        raise ValueError
                except (ValueError, OSError):
                    issue(label, "invalid_include", line_number)
                    continue
                requirement_file(candidate, constraint or bool(match[2]), (*stack, path))
                continue
            if line.startswith("-"):
                issue(label, "pip_option_requires_review", line_number)
                continue
            if re.search(r"\s+--hash=", line):
                line = re.split(r"\s+--hash=", line, maxsplit=1)[0]
                issue(label, "hash_options_require_review", line_number)
            add_items([line], target, label, line_number)

    for filename in (*DEP_FILES, *sorted(p.name for p in project.glob("requirements*.txt") if p.name not in DEP_FILES)):
        path = project / filename
        if not path.is_file():
            continue
        if path.resolve() != path:
            issue(relative(path), "invalid_manifest_path")
            continue
        label = relative(path)
        if path.suffix == ".txt":
            if (path, True) not in parsed or (path, False) in parsed:
                requirement_file(path, False)
            continue
        text = metadata(path)
        if text is None:
            continue
        if filename == "pyproject.toml":
            try:
                parsed_toml = tomllib.loads(text)
                info = parsed_toml.get("project", {})
                if not isinstance(info, dict):
                    raise ValueError
                if "requires-python" in info:
                    add_python(info["requires-python"], label)
                add_items(info.get("dependencies", []), requirements, label)
                extras = info.get("optional-dependencies", {})
                if isinstance(extras, dict):
                    for name, items in extras.items():
                        add_items(items, optional.setdefault(name, []), label)
                else:
                    issue(label, "dynamic_or_invalid_dependencies")
                build = parsed_toml.get("build-system", {})
                if isinstance(build, dict) and build.get("requires"):
                    issue(label, "build_dependencies_require_review")
                if info.get("dynamic") or ("project" not in parsed_toml and parsed_toml.get("tool")):
                    issue(label, "dynamic_or_tool_specific_metadata")
            except (ValueError, TypeError):
                issue(label, "invalid_pyproject")
        elif filename == "setup.cfg":
            try:
                config = configparser.ConfigParser(interpolation=None)
                config.read_string(text)
                python = config.get("options", "python_requires", fallback=None)
                if python is not None:
                    add_python(python, label)
                lines = config.get("options", "install_requires", fallback="")
                add_items([line for line in lines.splitlines() if line.strip()], requirements, label)
                if config.has_section("options.extras_require"):
                    for name, lines in config.items("options.extras_require"):
                        add_items([line for line in lines.splitlines() if line.strip()],
                                  optional.setdefault(name, []), label)
            except configparser.Error:
                issue(label, "invalid_setup_cfg")
        else:
            issue(label, "dynamic_setup_py" if filename == "setup.py" else "unsupported_manifest")

    manifest = [{"path": path, "sha256": sha} for path, sha in sorted(hashes.items())]
    payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {"requirements": requirements, "constraints": constraints, "optional_dependencies": optional,
            "unresolved": unresolved, "deps_files": list(hashes), "manifest": manifest,
            "manifest_hash": hashlib.sha256(payload.encode()).hexdigest(), "python_specs": python_specs}


def _projects(root: Path) -> list[Path]:
    """Recognize immediate project folders and conventional examples/packages nesting."""
    projects = [root]
    direct = [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")
              and p.name not in {"venv", "env", "node_modules", "__pycache__"} and p.resolve() == p]
    nested = [p for parent in direct if parent.name in {"examples", "packages", "projects"}
              for p in parent.iterdir() if p.is_dir() and p.resolve() == p and not p.name.startswith(".")]
    for candidate in sorted([*direct, *nested]):
        if any((candidate / name).is_file() for name in DEP_FILES):
            projects.append(candidate)
    return projects


def plan(root: Path, *, project_dir: str | None = None) -> dict:
    root = root.resolve()
    projects = _projects(root)
    if project_dir is not None:
        project = (root / project_dir).resolve()
        if project not in projects:
            raise ValueError("未找到指定的项目子目录。")
    else:
        project = projects[0]
        if len(projects) == 2 and not any((root / name).is_file() for name in DEP_FILES):
            project = projects[1]
    name, readme = readme_of(project)
    if name is None and project != root:
        name, readme = readme_of(root)
    metadata = _requirements_for_project(root, project)
    python_specs = metadata.pop("python_specs")
    python_hint = README_PYTHON.search(readme)
    python_req = ",".join(python_specs) if python_specs else None
    if not python_req and python_hint:
        operator = python_hint[1]
        if operator in (">", "<", ">=", "<=", "=="):
            python_req = f"{operator}{python_hint[2]}"
        else:
            python_req = python_hint[2]
    blocks = "\n".join(CODE_BLOCK.findall(readme))
    commands = list(dict.fromkeys(m[1].strip() for m in CMD_LINE.finditer(blocks or readme)))
    entrypoints = [p.name for p in sorted(project.glob("*.py"))
                   if re.match(r"(main|train|run|demo|test|eval|example|inference|predict)", p.name)]
    notebooks = [p.relative_to(root).as_posix() for p in sorted(project.glob("*.ipynb"))][:10]
    has_tests = (project / "tests").is_dir() or (project / "test").is_dir() or any(
        entry.startswith("test") for entry in entrypoints)
    all_text = readme + "\n" + "\n".join(_read(root / f) for f in metadata["deps_files"])
    gpu_lines = list(dict.fromkeys(line.strip()[:300] for line in all_text.splitlines()
                                   if GPU_HINT.search(line) or CPU_SUPPORT.search(line)))[:8]
    gpu_support = _gpu_support(readme, {r["name"] for r in metadata["requirements"] if not r["marker"]})
    urls = URL.findall(readme)
    data_urls = [u for u in urls if re.search(r"(drive\.google|zenodo|kaggle|dropbox|huggingface\.co/datasets|"
                                               r"\.zip|\.tar|\.gz|data)", u, re.I)][:8]
    weight_urls = [u for u in urls if re.search(r"(\.pth|\.pt|\.ckpt|\.safetensors|huggingface\.co/(?!datasets)|"
                                                 r"releases/download|weights|checkpoint)", u, re.I)][:8]
    open_questions = []
    if gpu_support == "conflicting":
        open_questions.append("CPU 支持说明与 GPU 要求或依赖存在冲突，请核对本次目标和安装条件。")
    elif gpu_lines and gpu_support == "unknown":
        open_questions.append("资料提到 GPU/CUDA，但没有明确本次目标的 CPU/GPU 要求。")
    if data_urls or DATA_HINT.search(readme):
        open_questions.append("请确认运行所需数据集及其来源。")
    if weight_urls or WEIGHT_HINT.search(readme):
        open_questions.append("请确认运行所需预训练权重及其来源。")
    if not commands and not entrypoints and not has_tests:
        open_questions.append("请确认要运行的 README 命令、入口或测试。")
    if metadata["unresolved"]:
        open_questions.append("部分依赖声明尚未解析，需要检查 unresolved 条目。")
    if project == root and len(projects) > 2 and not metadata["deps_files"]:
        open_questions.append("发现多个项目子目录，请确认本次目标的项目目录。")
    windows_risks = [{"pkg": package, "why": "需要核对 Windows 分发文件、驱动和 CPU 支持。"}
                     for package in sorted({r["name"] for r in metadata["requirements"]} & GPU_ONLY_PACKAGES)]
    return {**metadata, "readme": name, "readme_chars": len(readme), "python_req": python_req,
            "python_requires_declared": bool(python_specs),
            "readme_commands": commands[:25], "entrypoints": entrypoints, "notebooks": notebooks,
            "has_tests": has_tests, "project_dir": project.relative_to(root).as_posix(),
            "project_dirs": [p.relative_to(root).as_posix() for p in projects],
            "layout": "src" if (project / "src").is_dir() else "flat", "gpu_mentions": gpu_lines,
            "gpu_support": gpu_support,
            "data_urls": data_urls, "weight_urls": weight_urls, "windows_risks": windows_risks,
            "open_questions": open_questions}


def _choose_python(candidates: list[dict], python_req: str | None) -> list[dict]:
    if python_req and re.fullmatch(r"3\.\d+(?:\.\d+)?", python_req):
        python_req = f"=={python_req}.*"
    specifier = SpecifierSet(python_req or "")
    matched = []
    for candidate in candidates:
        version, path = candidate.get("version"), candidate.get("path")
        if not isinstance(version, str) or not isinstance(path, str) or not path:
            continue
        try:
            if specifier.contains(Version(version), prereleases=True):
                matched.append(candidate)
        except InvalidVersion:
            continue
    return matched


def _declared_conflicts(requirements: list[dict], constraints: list[dict]) -> list[dict]:
    by_package: dict[str, list[dict]] = {}
    for row in [*requirements, *constraints]:
        if row["active"] is True and row["specifier"]:
            by_package.setdefault(row["name"], []).append(row)
    conflicts = []
    for requirement in requirements:
        pin = requirement["version"]
        if requirement["active"] is not True or requirement["op"] != "==" or not pin or "*" in pin:
            continue
        # A public version pin can also match a local build (+tag); retain that distinction.
        version = Version(pin)
        for other in by_package.get(requirement["name"], []):
            specifier = SpecifierSet(other["specifier"])
            if specifier.contains(version, prereleases=True):
                continue
            if not version.local and any("+" in spec.version for spec in specifier):
                continue
            conflicts.append({
                "pkg": requirement["name"],
                "reason": f"{requirement['specifier']} 与 {other['specifier']} 不兼容。",
                "sources": [requirement["source"], other["source"]],
            })
    return conflicts


def resolve(root: Path, *, python: str | None, os_name: str, has_gpu: bool,
            cuda: str | None = None, python_candidates: list[dict] | None = None,
            extras: tuple[str, ...] = (), project_dir: str | None = None) -> dict:
    project = plan(root, project_dir=project_dir)
    reqs = [*project["requirements"]]
    requested_extras = {canonicalize_name(extra) for extra in extras}
    available_extras = {canonicalize_name(name): rows for name, rows in project["optional_dependencies"].items()}
    for extra in sorted(requested_extras & available_extras.keys()):
        reqs.extend(available_extras[extra])
    unknown_extras = requested_extras - available_extras.keys()
    matched = _choose_python(python_candidates or [], project["python_req"])
    selected = matched[0] if matched else None
    selected_version = selected["version"] if selected else python if python_candidates is None else None
    marker_env = default_environment()
    marker_env.update(sys_platform={"windows": "win32", "darwin": "darwin", "linux": "linux"}.get(os_name, os_name),
                      os_name="nt" if os_name == "windows" else "posix",
                      platform_system={"windows": "Windows", "darwin": "Darwin", "linux": "Linux"}.get(os_name, os_name))
    if selected_version:
        marker_env.update(python_version=".".join(selected_version.split(".")[:2]),
                          python_full_version=selected_version)

    def active(record: dict) -> bool | None:
        if not record["marker"]:
            return True
        if not selected_version:
            return None
        marker = Marker(record["marker"])
        return any(marker.evaluate({**marker_env, "extra": extra}) for extra in requested_extras | {""})

    reqs = [{**record, "active": active(record)} for record in reqs]
    constraints = [{**record, "active": active(record)} for record in project["constraints"]]
    names = {record["name"] for record in reqs if record["active"] is not False}
    project_path = root / project["project_dir"]
    _, readme = readme_of(project_path)
    gpu_support = _gpu_support(readme, names)
    profile = profile_for(project_path, names, project["entrypoints"], project["has_tests"],
                          project["readme_commands"])
    profile["project_dir"] = project["project_dir"]
    venv_py = r".venv\Scripts\python.exe" if os_name == "windows" else ".venv/bin/python"
    unsupported = list(profile["unsupported"])
    if gpu_support == "gpu_required" and not has_gpu:
        unsupported.append("文档声明需要 GPU，当前没有探测到对应设备，请核对本次目标。")
    elif gpu_support == "conflicting":
        unsupported.append("CPU 支持说明与 GPU 要求或依赖冲突，需核对本次目标。")
    if python_candidates is not None and not selected:
        unsupported.append("没有符合项目 Python 版本约束的可运行解释器。")
    if unknown_extras:
        unsupported.append("未声明的可选依赖组：" + ", ".join(sorted(unknown_extras)))
    conflicts = _declared_conflicts(reqs, constraints)
    if conflicts:
        unsupported.append("依赖的精确版本与已声明约束冲突。")
    steps = []
    if selected:
        steps.append("用选定的 Python 在运行目录建立隔离虚拟环境。")
    if reqs or project["deps_files"]:
        steps.append("核对包索引与分发文件，解析成功后再申请安装授权。")
    return {
        "strategy": "uv-venv", "venv_python": venv_py,
        "python_wanted": project["python_req"], "selected_python": selected, "matching_python": matched,
        "manifest_hash": project["manifest_hash"], "lock_plan": steps,
        "conflicts": conflicts, "windows_risks": project["windows_risks"] if os_name == "windows" else [],
        "gpu_only": sorted(names & GPU_ONLY_PACKAGES), "profile": profile, "unsupported": unsupported,
        "gpu_support": gpu_support, "gpu_mentions": project["gpu_mentions"],
        "environment": {
            "manifest_hash": project["manifest_hash"], "python": selected, "platform": os_name,
            "has_gpu": has_gpu, "cuda": cuda, "package_indexes": [], "gpu_support": gpu_support,
            "resolution_status": "declared_conflict" if conflicts else "unchecked",
            "requirements": reqs, "constraints": constraints, "unresolved": project["unresolved"],
            "lock": None,
        },
        "note": "静态依赖画像。包索引、分发文件与安装结果需要单独验证。",
    }
