"""Prepare, bind and interpret built-in research experiments without executing model code."""

from __future__ import annotations

import ast
from difflib import unified_diff
import hashlib
from importlib.metadata import PackageNotFoundError, version
from math import ceil
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, StringConstraints

from .prepared.protocol import (
    BANDIT_WORK_LIMIT, COVERAGE_WORK_LIMIT, ENTRY_FILES, HOLDOUT_NOTE, METHODS, METRICS, POPULATION_MEAN,
    REWARD_MEANS, SETTINGS_LABELS, check_settings, encode, fingerprint, metric_for, protocol_conditions, seed_preview,
)
from .prepared.variant_source import VARIANT_FILE, VARIANT_SOURCE_FILES, method_settings, render_variant
from .results import read_result


Scalar = Annotated[StrictStr, StringConstraints(max_length=160)] | StrictBool | StrictInt | StrictFloat
MethodId = Annotated[str, StringConstraints(max_length=80)]


class StudySpec(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)

    domain: Literal["bandit", "coverage"]
    title: str = Field(min_length=1, max_length=180)
    question: str = Field(min_length=1, max_length=800)
    method: MethodId | None = None
    baseline: MethodId | None = None
    purpose: Literal["exploration", "evaluation"] = "exploration"
    settings: dict[Annotated[str, StringConstraints(max_length=50)], Scalar] = Field(default_factory=dict, max_length=16)
    rationale: str = Field(default="", max_length=1200)
    references: list[Annotated[str, StringConstraints(max_length=200)]] = Field(default_factory=list, max_length=12)


EXAMPLES = {
    "bandit": {
        "domain": "bandit", "title": "环境突变后，窗口是否有帮助？",
        "question": "在一次突变的三臂合成环境中，固定窗口能否降低累计动态伪遗憾？",
        "method": "fixed_window", "baseline": "cumulative_epsilon", "purpose": "exploration",
        "settings": {"rounds": 480, "change_point": 240, "repeats": 16, "seed": 42,
                     "epsilon": 0.12, "window": 60, "metric": "dynamic_pseudo_regret"},
        "rationale": "演示预设。两种策略采用相同探索概率，先检查有限历史是否有助于应对突变。",
    },
    "coverage": {
        "domain": "coverage", "title": "偏态总体里的均值区间，覆盖率如何？",
        "question": "从均值为 1 的偏态总体中重复抽样时，正态近似与百分位 Bootstrap 的区间覆盖率是否接近标称水平？",
        "method": "percentile_bootstrap", "baseline": "normal_interval", "purpose": "exploration",
        "settings": {"draws": 240, "sample_size": 14, "bootstrap_resamples": 199, "confidence": 0.95,
                     "seed": 42, "distribution": "exponential"},
        "rationale": "演示预设。两个方法共享每一个外层样本，内层重采样只使用该次样本。",
    },
}

SOURCE_DIR = Path(__file__).resolve().parent / "prepared"
PROGRAM_FILES = (*ENTRY_FILES, *VARIANT_SOURCE_FILES)
SOURCE_FILES = (*PROGRAM_FILES, "README.md")
TIMEOUT_SECONDS = 35


def _installed_versions(methods: set[str | None]) -> tuple[dict[str, str], bool]:
    try:
        release = version("mabwiser")
    except PackageNotFoundError:
        return {}, False
    return ({"mabwiser": release} if "mabwiser_epsilon" in methods else {}), True


def _file_hashes() -> dict[str, str]:
    return {name: hashlib.sha256((SOURCE_DIR / name).read_bytes()).hexdigest() for name in SOURCE_FILES}


def _evaluate_conditions(spec: StudySpec, settings: dict) -> dict:
    if spec.domain == "bandit":
        return {
            "environment": "三臂 Bernoulli 奖励，按时间先后经历一次突变。",
            "ordering": "每轮先选择动作，再收到该动作的奖励。改变均值发生在指定轮结束后。",
            "feedback": "策略只收到已选动作和奖励。评估器保存真实均值和完整公共奖励表。",
            "held_constant": "同一重复中，两种方法使用同一份按轮与动作索引的奖励表及相同的探索概率。",
            "reward_means": [list(row) for row in REWARD_MEANS], "change_point": settings.get("change_point"),
            "limitation": "合成突变的结果限于当前均值、种子和规模，不能代表真实场景的表现。",
        }
    return {
        "environment": "均值为 1 的指数分布，代表一个右偏合成总体。",
        "ordering": "每次外层模拟先独立抽样，然后分别构造区间，再由评估器核对覆盖。",
        "feedback": "方法只得到当前样本。总体均值由评估器用于检查覆盖情况。",
        "held_constant": "两种方法共享每个外层样本。Bootstrap 在样本内重采样，使用独立随机流。",
        "population_mean": POPULATION_MEAN, "nominal_confidence": settings.get("confidence"),
        "limitation": "覆盖率仅适用于当前总体和样本量。解释覆盖率时同时检查区间宽度和 Monte Carlo 波动。",
    }


def review(spec: StudySpec) -> dict:
    """Review a candidate and derive the frozen protocol only from declared conditions."""
    settings, blockers = check_settings(spec.domain, spec.settings, spec.method, spec.baseline)
    dependency_versions, has_mabwiser = _installed_versions({spec.baseline, spec.method})
    methods = {key: {**item, "available": key != "mabwiser_epsilon" or has_mabwiser}
               for key, item in METHODS[spec.domain].items()}
    for key, label in ((spec.baseline, "基线"), (spec.method, "待比较方法")):
        if key not in methods:
            blockers.append(f"请选择经审查的{label}。")
        elif not methods[key]["available"]:
            blockers.append("服务环境未发现 MABWiser。可使用参考实现，或另行准备含 MABWiser 的环境。")
    if spec.method is not None and spec.method == spec.baseline:
        blockers.append("基线和待比较方法需为不同方法。")

    file_hashes = _file_hashes()
    evaluator_hash = fingerprint({file: file_hashes[file] for file in ("evaluator.py", "protocol.py")})
    metric = metric_for(spec.domain, settings)
    approved = None
    evaluation_seeds = []
    estimated_seconds = None
    if not blockers:
        method_ids = [spec.baseline, spec.method]
        entry_hashes = {file: file_hashes[file] for file in PROGRAM_FILES}
        variant_text = render_variant(spec.domain, spec.method, settings)
        file_hashes[VARIANT_FILE] = hashlib.sha256(variant_text.encode("utf-8")).hexdigest()
        conditions = protocol_conditions(spec.domain, spec.purpose, settings, evaluator_hash, spec.baseline,
                                         entry_hashes, dependency_versions)
        baseline_settings = method_settings(spec.domain, spec.baseline, settings)
        conditions["baseline_settings"] = baseline_settings
        full_spec = {**conditions, "settings": settings, "methods": method_ids,
                     "dependency_versions": dependency_versions, "variant_hash": file_hashes[VARIANT_FILE]}
        approved = {**full_spec, "protocol_hash": fingerprint(conditions), "spec_hash": fingerprint(full_spec)}
        evaluation_seeds = seed_preview(spec.domain, spec.purpose, settings)
        if spec.domain == "bandit":
            work = settings["repeats"] * settings["rounds"]
            speed = 700 if "mabwiser_epsilon" in method_ids else 15_000
            estimated_seconds = max(1, ceil(work / speed))
        else:
            work = settings["draws"] * settings["sample_size"] * settings["bootstrap_resamples"]
            estimated_seconds = max(1, ceil(work / 600_000))

    return {"blockers": list(dict.fromkeys(blockers)), "status": "needs_input" if blockers else "ready",
            "domain": spec.domain, "purpose": spec.purpose, "metric": metric, **METRICS.get(metric, {}),
            "settings": settings, "settings_labels": SETTINGS_LABELS[spec.domain], "estimated_seconds": estimated_seconds,
            "methods": methods, "choices": [{"id": key, **item} for key, item in methods.items()],
            "conditions": _evaluate_conditions(spec, settings), "holdout_note": HOLDOUT_NOTE,
            "evaluation_seeds": evaluation_seeds, "protocol_hash": approved["protocol_hash"] if approved else None,
            "spec_hash": approved["spec_hash"] if approved else None, "evaluator_hash": evaluator_hash,
            "dependency_versions": dependency_versions, "source_hashes": file_hashes, "protocol": approved}


def _function_ref(path: str, name: str | None) -> str | None:
    for item in ast.parse((SOURCE_DIR / path).read_text(encoding="utf-8")).body:
        if isinstance(item, ast.FunctionDef) and item.name == name:
            return f"{path}:{item.lineno}-{item.end_lineno}"
    return None


def describe_preparation(spec: StudySpec, *, assessment: dict | None = None) -> dict:
    assessment = assessment if assessment is not None else review(spec)
    path = "policies.py" if spec.domain == "bandit" else "intervals.py"
    baseline_ref = _function_ref(path, spec.baseline)
    method_ref = _function_ref(path, spec.method)
    evaluation_ref = _function_ref("evaluator.py", "evaluate") or "evaluator.py"
    generated = {}
    difference = ""
    if not assessment["blockers"]:
        settings = assessment["settings"]
        baseline_source = render_variant(spec.domain, spec.baseline, settings)
        candidate_source = render_variant(spec.domain, spec.method, settings)
        generated[VARIANT_FILE] = candidate_source
        method_ref = f"{VARIANT_FILE}:1-{len(candidate_source.splitlines())}"
        difference = "".join(unified_diff(baseline_source.splitlines(keepends=True), candidate_source.splitlines(keepends=True),
                                          fromfile=f"baseline ({spec.baseline})", tofile=f"{VARIANT_FILE} ({spec.method})"))
    return {"status": assessment["status"], "files": [*SOURCE_FILES, *generated], "generated_files": generated,
            "source_hash": fingerprint(assessment["source_hashes"]), "source_hashes": assessment["source_hashes"],
            "evaluator_hash": assessment["evaluator_hash"], "diff": difference,
            "entrypoint": "evaluator.py", "method_file": VARIANT_FILE if generated else path, "source_ref": evaluation_ref,
            "baseline_ref": baseline_ref, "method_ref": method_ref,
            "budget": {"device": "CPU", "estimated_seconds": assessment["estimated_seconds"], "timeout_seconds": TIMEOUT_SECONDS,
                       "max_attempts_per_approval": 1, "coverage_work_limit": COVERAGE_WORK_LIMIT,
                       "bandit_work_limit": BANDIT_WORK_LIMIT, "network": False},
            "changes": "以已审查模板和本次参数生成候选代码，固定基线、执行参数和评估器版本。",
            "validation": "运行前核对候选代码、固定参数和评估文件的哈希。结果校验要求有完整观测。"}


def prepare(spec: StudySpec) -> dict:
    assessment = review(spec)
    if assessment["blockers"]:
        raise ValueError(assessment["blockers"][0])
    protocol = assessment["protocol"]
    preparation = describe_preparation(spec, assessment=assessment)
    flags = ["-B", "-E", "-s"]
    if not protocol["dependency_versions"]:
        flags.append("-S")
    target = {
        "kind": "test_suite", "description": "运行已审阅的固定合成实验，并核对结构化记录。",
        "argv": ["python", *flags, "evaluator.py", "--protocol", encode(protocol)],
        "cwd": ".", "source_ref": preparation["source_ref"], "source_files": preparation["files"],
        "stdout_regex": (
            rf'^MO_RESEARCH_RESULT (?=\{{"domain":"{spec.domain}",)(?=[^\r\n]*"evaluator_hash":"{protocol["evaluator_hash"]}")'
            rf'(?=[^\r\n]*"spec_hash":"{protocol["spec_hash"]}")(?=[^\r\n]*"variant_hash":"{protocol["variant_hash"]}")'
            r'(?=[^\r\n]*"methods":\[)\{[^\r\n]{100,59980}\}\r?$'
        ),
    }
    return {"source_dir": SOURCE_DIR, "target": target, "review": assessment, "preparation": preparation,
            "generated_files": preparation["generated_files"]}


__all__ = ["EXAMPLES", "METHODS", "SETTINGS_LABELS", "TIMEOUT_SECONDS", "StudySpec", "describe_preparation", "prepare", "read_result", "review"]
