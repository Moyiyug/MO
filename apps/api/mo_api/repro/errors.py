"""Rules-first error classifier (zero model cost). Unmatched → ``unknown`` and the agent
judges itself. Categories follow plan §1.3; every rule cites the lines it matched."""

from __future__ import annotations

import re
from dataclasses import dataclass

CATEGORIES = ("dep_conflict", "missing_pkg", "cuda_driver_mismatch", "no_gpu", "oom", "missing_data",
              "missing_weights", "auth_required", "path_encoding", "toolchain_missing",
              "readme_outdated", "network", "permission_denied", "python_version", "timeout",
              "distribution_unavailable", "build_failed", "unknown")


@dataclass(frozen=True)
class Rule:
    category: str
    pattern: re.Pattern
    fixes: tuple[dict, ...]
    confidence: float = 0.85


def _r(cat: str, pat: str, *fixes: tuple[str, str, str], conf: float = 0.85) -> Rule:
    return Rule(cat, re.compile(pat, re.I | re.M),
                tuple({"action": a, "risk": r, "rollback": b} for a, r, b in fixes), conf)


RULES: tuple[Rule, ...] = (
    _r("timeout", r"\b(TOOL_TIMEOUT|timed out after|outcome\": \"timeout)",
       ("缩小规模（更少 epoch/样本）或提高 timeout_s 后重跑", "low", "无")),
    _r("permission_denied", r"(Permission denied|EACCES|Access is denied|拒绝访问|Read-only file system|outcome\": \"denied)",
       ("把输出/缓存路径改到工作区内（如 --output_dir ./out，HF_HOME=./.cache）", "low", "无"),
       ("确需写工作区外时，向用户申请一次性提权", "medium", "无"), conf=0.8),
    _r("no_gpu", r"(Torch not compiled with CUDA enabled|Found no NVIDIA driver|no CUDA GPUs are available|"
                 r"CUDA is not available|cuda\.is_available\(\) *(is|returned) False|"
                 r"Attempting to deserialize object on a CUDA device)",
       ("加 map_location='cpu' / --device cpu / CUDA_VISIBLE_DEVICES= 走 CPU", "low", "还原参数"),
       ("按 scale-down skill 缩小规模并在报告中注明", "low", "无")),
    _r("cuda_driver_mismatch", r"(CUDA driver version is insufficient|no kernel image is available|"
                               r"libcudart\.so[.\d]*: cannot open|CUDA error: invalid device function|nvcc.*not found)",
       ("按 nvidia-smi 的 CUDA 版本重装对应 torch（--index-url https://download.pytorch.org/whl/cuXXX）", "medium",
        "pip install 回原版本")),
    _r("oom", r"(CUDA out of memory|OutOfMemoryError|MemoryError|Killed\s*$|std::bad_alloc|"
              r"Unable to allocate [\d.]+ ?[GM]iB)",
       ("减小 batch_size / 序列长度 / 模型尺寸", "low", "还原参数")),
    _r("python_version", r"(requires a different Python|Requires-Python|SyntaxError: .*(match|walrus)|"
                         r"No matching distribution found for .*python_version)",
       ("用 uv 创建与 README 要求一致的 Python 版本 venv（uv venv -p 3.10）", "low", "删除 .venv 重建")),
    _r("dep_conflict", r"(ResolutionImpossible|conflicting dependencies|Cannot install .* because these package versions have conflicting|"
                       r"pip's dependency resolver does not currently take into account|"
                       r"ImportError: cannot import name ['\"]?\w+['\"]? from ['\"]?[\w.]+|"
                       r"AttributeError: module ['\"][\w.]+['\"] has no attribute|has no attribute ['\"](np\.)?(float|int|bool|object)['\"])",
       ("放宽或固定冲突包的版本（README 年代对应的版本），逐个安装定位", "medium", "pip install 回原版本"),
       ("API 被新版本移除时：固定旧版本，或最小改动源码适配并 fix_log 记录", "medium", "git checkout -- <file>"),
       conf=0.75),
    _r("missing_pkg", r"(No module named ['\"]?([\w.]+))",
       ("pip install 缺失的包（注意导入名与包名不同：cv2→opencv-python, sklearn→scikit-learn, PIL→pillow, yaml→pyyaml）",
        "low", "pip uninstall 该包")),
    _r("toolchain_missing", r"(Microsoft Visual C\+\+ 14\.0 or greater is required|error: command '(gcc|cl\.exe|g\+\+)' failed|"
                            r"gcc: (error|command not found)|cmake: (command )?not found|Rust compiler)",
       ("优先找预编译 wheel（换版本/换镜像），避免本地编译", "low", "无"),
       ("确需编译时请用户安装编译工具链（Windows: VS Build Tools）", "medium", "无"), conf=0.7),
    _r("auth_required", r"(401 Client Error|403 Client Error|GatedRepoError|Repository Not Found for url|"
                        r"Access to model .* is restricted|Invalid user token|requires authentication|HF_TOKEN)",
       ("向用户请求凭据（ask_user secret 卡片，只保存凭据引用）", "low", "无")),
    _r("missing_weights", r"(\.(pth|pt|ckpt|bin|safetensors|h5)['\"]?\b.*(No such file|not found|does not exist)|"
                          r"(No such file|FileNotFoundError).*\.(pth|pt|ckpt|bin|safetensors|h5)\b|"
                          r"OSError: .*(checkpoint|pretrained|weights))",
       ("用 fetch_asset 下载权重（先报大小，经用户确认）或询问本地路径", "low", "删除下载文件")),
    _r("missing_data", r"((FileNotFoundError|No such file or directory|does not exist).*\b(data|dataset|\.csv|\.json|\.npy|\.txt|\.parquet)|"
                       r"\b(data|dataset)\b.*(not found|No such file))",
       ("用 fetch_asset 下载数据集或问用户本地路径；无法获得时用合成/子集数据并在报告注明", "low", "删除下载文件")),
    _r("network", r"(ConnectionError|Connection refused|Temporary failure in name resolution|Name or service not known|"
                  r"Read timed out|ProxyError|SSLError|Max retries exceeded|network_blocked|Could not resolve host)",
       ("改用国内镜像（pip -i https://pypi.tuna.tsinghua.edu.cn/simple, HF_ENDPOINT=https://hf-mirror.com）", "low", "无"),
       ("目标不在白名单时会弹审批，用户拒绝则不要重试", "low", "无"), conf=0.8),
    _r("distribution_unavailable", r"(No matching distribution found|No compatible wheels? (?:found|available)|"
                                    r"Could not find a version that satisfies the requirement)",
       ("核对已批准的包索引、版本约束以及 Python 和平台对应的分发文件", "low", "无")),
    _r("build_failed", r"(Failed building wheel for|Failed to build installable wheels|subprocess-exited-with-error)",
       ("检查构建日志首个错误，核对编译器和构建依赖；重试安装前先确认变更", "low", "无")),
    _r("path_encoding", r"(UnicodeDecodeError|UnicodeEncodeError|'gbk' codec|codec can't (de|en)code|"
                        r"The filename, directory name, or volume label syntax is incorrect|path too long|WinError 206)",
       ("open(..., encoding='utf-8') / 设 PYTHONUTF8=1；Windows 长路径换短目录", "low", "git checkout -- <file>")),
    _r("readme_outdated", r"(unrecognized arguments|error: argument|No such file or directory: ['\"][\w./-]+\.(py|sh)['\"]|"
                          r"can't open file .*\.py|usage: .*error)",
       ("对照 --help 和源码修正 README 中过时的命令/参数，fix_log 记录", "low", "无"), conf=0.7),
)

_MISSING = re.compile(r"No module named ['\"]?([\w.]+)")
_IMPORT_TO_PIP = {"cv2": "opencv-python", "sklearn": "scikit-learn", "PIL": "pillow", "yaml": "pyyaml",
                  "skimage": "scikit-image", "bs4": "beautifulsoup4", "Crypto": "pycryptodome",
                  "dotenv": "python-dotenv", "attr": "attrs", "google.protobuf": "protobuf",
                  "tensorboardX": "tensorboardX", "jieba": "jieba"}


def classify(text: str, cmd: str = "") -> dict:
    """Return ``{category, confidence, evidence_lines, suggested_fixes, matched_rule, extra}``."""
    body = text or ""
    lines = body.splitlines()
    for idx, rule in enumerate(RULES):
        m = rule.pattern.search(body)
        if not m:
            continue
        hit = body[:m.start()].count("\n")
        evidence = [ln.strip() for ln in lines[max(0, hit - 1):hit + 2] if ln.strip()][:3]
        extra: dict = {}
        if rule.category == "missing_pkg":
            mm = _MISSING.search(body)
            if mm:
                mod = mm.group(1)
                top = mod.split(".")[0]
                extra = {"module": mod, "pip_name": _IMPORT_TO_PIP.get(mod, _IMPORT_TO_PIP.get(top, top))}
        return {"category": rule.category, "confidence": rule.confidence, "evidence_lines": evidence,
                "suggested_fixes": list(rule.fixes), "matched_rule": f"r{idx}:{rule.category}", "extra": extra}
    tail = [ln.strip() for ln in lines if ln.strip()][-3:]
    return {"category": "unknown", "confidence": 0.0, "evidence_lines": tail, "suggested_fixes": [],
            "matched_rule": None, "extra": {},
            "note": "规则库未命中：请结合完整日志自行判断根因，并在 fix_log 里记录"}
