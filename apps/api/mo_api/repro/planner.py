"""``repo_plan`` and ``dep_resolve``: static reads of README / dependency files.

Deterministic first pass (no model call). The agent refines it with the readme-to-plan skill;
``open_questions`` lists what cannot be detected and may become ``ask_user`` cards."""

from __future__ import annotations

import re
from pathlib import Path

DEP_FILES = ("requirements.txt", "requirements-dev.txt", "requirements/base.txt", "setup.py", "setup.cfg",
             "pyproject.toml", "environment.yml", "environment.yaml", "Pipfile", "Dockerfile", "conda.yaml")
README_NAMES = ("README.md", "README.rst", "README.txt", "README", "readme.md", "README_zh.md", "README_CN.md",
                "README.zh-CN.md")
GPU_HINT = re.compile(r"\b(cuda|nvidia|gpu|cudnn|apex|deepspeed|flash[-_]?attn|bitsandbytes|triton|nccl|\.cuda\(\)|A100|V100|RTX)\b", re.I)
DATA_HINT = re.compile(r"(?:download|下载|dataset|数据集|data/)[^\n]{0,160}", re.I)
WEIGHT_HINT = re.compile(r"(?:pretrained|checkpoint|weights?|权重|\.pth|\.ckpt|\.safetensors)[^\n]{0,160}", re.I)
URL = re.compile(r"https?://[^\s)\]>\"'`]+")
CODE_BLOCK = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.S)
CMD_LINE = re.compile(r"^\s*(?:\$\s*)?((?:python3?|bash|sh|sh\s|pip|conda|make|torchrun|accelerate|uv|jupyter)\b[^\n]*)", re.M)
PY_REQ = re.compile(r"(?:python_requires\s*=\s*['\"]([^'\"]+)|requires-python\s*=\s*['\"]([^'\"]+)|"
                    r"python\s*(?:==|>=|版本)?\s*(3\.\d+)|python=(3\.\d+))", re.I)
NO_WIN_WHEELS = {"bitsandbytes": "官方 Windows 轮子有限（新版本才有）", "triton": "无 Windows 官方轮子",
                 "deepspeed": "Windows 安装需编译", "flash-attn": "需要 CUDA 编译", "flash_attn": "需要 CUDA 编译",
                 "apex": "需要 CUDA 编译", "pycocotools": "旧版本需编译（可用 pycocotools-windows 或新版）",
                 "fairseq": "Windows 编译困难", "horovod": "不支持 Windows", "jax": "Windows 仅 CPU"}
PIN = re.compile(r"^\s*([A-Za-z0-9_.\-\[\]]+)\s*(==|>=|<=|~=|>|<)?\s*([\w.*+\-]+)?", re.M)


def _read(path: Path, limit: int = 60_000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def readme_of(root: Path) -> tuple[str | None, str]:
    for name in README_NAMES:
        p = root / name
        if p.is_file():
            return name, _read(p)
    for p in sorted(root.glob("README*")):
        if p.is_file():
            return p.name, _read(p)
    return None, ""


def parse_requirements(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "git+", "http")):
            if line.startswith(("git+", "http")):
                out.append({"name": line, "op": None, "version": None, "vcs": True})
            continue
        line = line.split(";", 1)[0].strip()
        m = PIN.match(line)
        if m:
            out.append({"name": m.group(1).lower(), "op": m.group(2), "version": m.group(3)})
    return out


def plan(root: Path) -> dict:
    name, readme = readme_of(root)
    deps_files = [f for f in DEP_FILES if (root / f).is_file()]
    deps_files += sorted(str(p.relative_to(root)) for p in root.glob("requirements*.txt")
                         if str(p.relative_to(root)) not in deps_files)
    blocks = "\n".join(CODE_BLOCK.findall(readme))
    commands = []
    for m in CMD_LINE.finditer(blocks or readme):
        cmd = m.group(1).strip()
        if cmd not in commands:
            commands.append(cmd)
    py_files = sorted(p.name for p in root.glob("*.py"))
    entrypoints = [f for f in py_files if re.match(r"(main|train|run|demo|test|eval|example|inference|predict)", f)]
    nb = sorted(str(p.relative_to(root)) for p in root.rglob("*.ipynb") if ".venv" not in p.parts)[:10]
    reqs = []
    for f in deps_files:
        if f.endswith(".txt"):
            reqs += parse_requirements(_read(root / f))
    all_text = readme + "\n" + "\n".join(_read(root / f) for f in deps_files)
    py_req = None
    for m in PY_REQ.finditer(all_text):
        py_req = next((g for g in m.groups() if g), None)
        if py_req:
            break
    gpu_lines = sorted({ln.strip()[:140] for ln in all_text.splitlines() if GPU_HINT.search(ln)})[:8]
    urls = URL.findall(readme)
    data_urls = [u for u in urls if re.search(r"(drive\.google|zenodo|kaggle|dropbox|huggingface\.co/datasets|"
                                               r"\.zip|\.tar|\.gz|data)", u, re.I)][:8]
    weight_urls = [u for u in urls if re.search(r"(\.pth|\.pt|\.ckpt|\.safetensors|huggingface\.co/(?!datasets)|"
                                                 r"releases/download|weights|checkpoint)", u, re.I)][:8]
    win_risks = [{"pkg": r["name"], "why": NO_WIN_WHEELS[r["name"]]} for r in reqs if r["name"] in NO_WIN_WHEELS]
    open_q = []
    if gpu_lines:
        open_q.append("README/依赖提到 GPU/CUDA：先用 env_probe 判断本机有无 GPU；没有则按 scale-down 走 CPU，并在报告注明")
    if data_urls or DATA_HINT.search(readme):
        open_q.append("需要数据集：先查工作区是否已有；否则 fetch_asset（报大小、经确认）或 ask_user 要本地路径")
    if weight_urls or WEIGHT_HINT.search(readme):
        open_q.append("可能需要预训练权重：fetch_asset 或 ask_user")
    if not commands and not entrypoints:
        open_q.append("README 没有可直接运行的命令：从源码入口（__main__、tests/、examples/）推断最小命令")
    return {"readme": name, "readme_chars": len(readme), "deps_files": deps_files, "python_req": py_req,
            "requirements": reqs[:80], "readme_commands": commands[:25], "entrypoints": entrypoints,
            "notebooks": nb, "has_tests": (root / "tests").is_dir() or (root / "test").is_dir(),
            "gpu_mentions": gpu_lines, "data_urls": data_urls, "weight_urls": weight_urls,
            "windows_risks": win_risks, "open_questions": open_q}


def resolve(root: Path, *, python: str | None, os_name: str, has_gpu: bool, cuda: str | None = None) -> dict:
    p = plan(root)
    reqs = p["requirements"]
    names = {r["name"] for r in reqs}
    venv_py = r".venv\Scripts\python.exe" if os_name == "windows" else ".venv/bin/python"
    want_py = None
    if p["python_req"]:
        m = re.search(r"3\.(\d+)", p["python_req"])
        want_py = f"3.{m.group(1)}" if m else None
    old_pins = [r for r in reqs if r["op"] == "==" and r["version"]]
    risky = []
    for r in old_pins:
        if r["name"] in ("numpy",) and r["version"].startswith("1.") and int(r["version"].split(".")[1] or 0) < 22:
            risky.append({"pkg": r["name"], "reason": f"numpy=={r['version']} 没有新 Python 的 wheel，会触发源码编译",
                          "fix": "用 README 年代的 Python（uv venv -p 3.8/3.9）或放宽到 numpy<2"})
        if r["name"] in ("torch", "tensorflow", "scipy", "pandas", "scikit-learn") and r["version"]:
            risky.append({"pkg": r["name"], "reason": f"{r['name']}=={r['version']} 是老版本，可能无当前 Python 的 wheel",
                          "fix": f"匹配 Python 版本，或放宽 {r['name']} 的版本并记录 fix_log"})
    torch_note = None
    if names & {"torch", "torchvision", "torchaudio"} or "torch" in " ".join(p["readme_commands"]):
        torch_note = ("无 GPU：pip install torch --index-url https://download.pytorch.org/whl/cpu（体积小很多）"
                      if not has_gpu else f"有 GPU：按 CUDA {cuda or '?'} 选 https://download.pytorch.org/whl/cuXXX")
    steps = [f"uv venv .venv -p {want_py or python or '3.11'}  # 或 python -m venv .venv",
             f"uv pip install -p {venv_py} -r requirements.txt" if "requirements.txt" in p["deps_files"]
             else (f"uv pip install -p {venv_py} -e ." if {"setup.py", "pyproject.toml"} & set(p["deps_files"]) else
                   "（无依赖文件：按 import 语句逐个安装）")]
    if torch_note:
        steps.insert(1, torch_note)
    return {"strategy": "uv-venv", "venv_python": venv_py, "python_wanted": want_py, "lock_plan": steps,
            "conflicts": risky, "windows_risks": p["windows_risks"] if os_name == "windows" else [],
            "gpu_only": [r["name"] for r in reqs if r["name"] in ("apex", "flash-attn", "flash_attn", "deepspeed", "bitsandbytes", "triton")],
            "note": "只给方案；安装请用 bash/run_and_verify 执行，每装一步看退出码"}
