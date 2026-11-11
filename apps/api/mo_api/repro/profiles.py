"""Deterministic capability profiles for Python source snapshots."""

from __future__ import annotations

import re
import shlex
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

ML_PACKAGES = {"torch", "torchvision", "torchaudio", "tensorflow", "jax", "scikit-learn", "xgboost"}
GPU_ONLY_PACKAGES = {"apex", "flash-attn", "deepspeed", "bitsandbytes", "triton"}


def _readme_script(root: Path, commands: list[str]) -> list[str] | None:
    for command in commands:
        if re.search(r"[;&|<>$`]", command):
            continue
        try:
            argv = shlex.split(command, posix=False)
        except ValueError:
            continue
        if len(argv) < 2 or argv[0] not in {"python", "python3"}:
            continue
        args = [arg.strip("'\"") for arg in argv[1:]]
        script = args[0].replace("\\", "/")
        path = PurePosixPath(script)
        if path.is_absolute() or ":" in script or ".." in path.parts or path.suffix != ".py":
            continue
        candidate = root / path
        if candidate.is_file() and candidate.resolve().is_relative_to(root.resolve()):
            return ["{python}", path.as_posix(), *args[1:]]
    return None


def profile_for(
    root: Path, requirements: Iterable[str], entrypoints: list[str], has_tests: bool, commands: list[str],
) -> dict:
    packages = set(requirements)
    gpu_packages = sorted(packages & GPU_ONLY_PACKAGES)
    ml = bool(packages & ML_PACKAGES or gpu_packages)
    scripts = [entry for entry in entrypoints if not PurePosixPath(entry).name.startswith("test")]
    if has_tests:
        template = ["{python}", "-m", "pytest", "-q"]
        verification = "explicit_test_assertions"
    else:
        template = _readme_script(root, commands) or (["{python}", scripts[0]] if scripts else None)
        verification = "explicit_output_assertions"
    profile = "python-ml-cpu" if ml else "python-tests" if has_tests else "python-readme"
    unsupported = []
    if gpu_packages:
        unsupported.append("CPU 配置无法确认 GPU 专用依赖：" + ", ".join(gpu_packages))
    if template is None:
        unsupported.append("未找到 Python 脚本或测试；需要确认 README 中的运行目标。")
    return {"id": profile, "project_dir": root.name, "argv_template": template,
            "verification": verification, "unsupported": unsupported}
