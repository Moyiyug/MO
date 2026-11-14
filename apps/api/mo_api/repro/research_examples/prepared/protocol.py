"""The shared, offline schema for the reviewed command and its evaluator."""

from __future__ import annotations

import hashlib
import json


PROTOCOL_VERSION = 1
ENTRY_FILES = ("evaluator.py", "protocol.py", "policies.py", "intervals.py")
RESULT_PREFIX = "MO_RESEARCH_RESULT "
REWARD_MEANS = ((0.68, 0.36, 0.23), (0.23, 0.71, 0.38))
POPULATION_MEAN = 1.0
COVERAGE_WORK_LIMIT = 4_000_000
BANDIT_WORK_LIMIT = 4_000_000
RESULT_LIMIT = 60_000

METHODS = {
    "bandit": {
        "cumulative_epsilon": {"label": "全历史 ε-greedy（参考实现）", "description": "持续累计已见反馈。"},
        "fixed_window": {"label": "固定窗口 ε-greedy", "description": "仅使用最近固定轮数的反馈。"},
        "adaptive_window": {"label": "自适应窗口 ε-greedy", "description": "观察到历史反馈偏移时缩短窗口。"},
        "mabwiser_epsilon": {"label": "MABWiser EpsilonGreedy", "description": "通过 MABWiser 的 partial_fit 累计反馈，需已有依赖。"},
    },
    "coverage": {
        "normal_interval": {"label": "正态近似区间", "description": "用样本均值和样本标准误构造区间。"},
        "percentile_bootstrap": {"label": "百分位 Bootstrap", "description": "用样本内重采样均值的分位数构造区间。"},
    },
}

SETTINGS_LABELS = {
    "bandit": {
        "rounds": "决策轮数", "change_point": "突变前轮数", "repeats": "重复种子数", "seed": "根种子",
        "epsilon": "探索概率 ε", "window": "历史窗口轮数", "short_window": "缩短后窗口轮数",
        "drift_threshold": "反馈偏移阈值", "metric": "主指标",
    },
    "coverage": {
        "draws": "外层模拟次数", "sample_size": "每次样本量", "bootstrap_resamples": "每次内层重采样次数",
        "confidence": "标称置信水平", "seed": "根种子", "distribution": "总体分布",
    },
}

METRICS = {
    "dynamic_pseudo_regret": {
        "metric_label": "累计动态伪遗憾", "unit": "奖励", "direction": "lower",
        "metric_definition": "各轮当前最大期望奖励减去所选动作期望奖励，再求和。",
    },
    "reward": {
        "metric_label": "累计实际奖励", "unit": "奖励", "direction": "higher",
        "metric_definition": "逐轮实际收到的奖励求和。",
    },
    "coverage": {
        "metric_label": "均值区间覆盖率", "unit": "%", "direction": "target",
        "metric_definition": "覆盖总体真实均值的区间占全部外层样本区间的百分比。",
    },
}

HOLDOUT_NOTE = "评估与探索使用不同的种子流。看过评估结果后继续调参会失去未见评估的含义。"


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprint(value: object) -> str:
    return hashlib.sha256(encode(value).encode("ascii")).hexdigest()


def _number(value: object, low: float, high: float) -> bool:
    return type(value) in {int, float} and low <= value <= high


def _integer(value: object, low: int, high: int) -> bool:
    return type(value) is int and low <= value <= high


def check_settings(domain: str, settings: dict, method: str | None, baseline: str | None) -> tuple[dict, list[str]]:
    labels = SETTINGS_LABELS[domain]
    checked = {name: value for name, value in settings.items() if name in labels}
    blockers = ["方案含未经审查的参数，请以当前实验提供的设置为准。"] if len(checked) != len(settings) else []
    active_methods = {method, baseline}

    def integer(name: str, low: int, high: int) -> None:
        if not _integer(checked.get(name), low, high):
            blockers.append(f"请给出 {low} 至 {high} 之间的{labels[name]}（整数）。")

    def number(name: str, low: float, high: float) -> None:
        if not _number(checked.get(name), low, high):
            blockers.append(f"请给出 {low:g} 至 {high:g} 之间的{labels[name]}。")
        else:
            checked[name] = float(checked[name])

    integer("seed", 0, 2**31 - 1)
    if domain == "bandit":
        integer("rounds", 30, 2_000)
        integer("change_point", 10, 1_990)
        integer("repeats", 4, 24)
        number("epsilon", 0, 1)
        if checked.get("metric") not in ("dynamic_pseudo_regret", "reward"):
            blockers.append("请选择累计动态伪遗憾或累计实际奖励作为主指标。")
        if active_methods & {"fixed_window", "adaptive_window"}:
            integer("window", 5, 160)
        if "adaptive_window" in active_methods:
            integer("short_window", 4, 159)
            number("drift_threshold", 0.05, 1)
        rounds, change = checked.get("rounds"), checked.get("change_point")
        if _integer(rounds, 30, 2000) and _integer(change, 10, 1990) and not 10 <= change <= rounds - 10:
            blockers.append("变化点前后至少各需要 10 轮。")
        if not blockers:
            window = checked.get("window", 0)
            if window and active_methods & {"fixed_window", "adaptive_window"} and window > rounds:
                blockers.append("历史窗口不能大于总轮数。")
            if "adaptive_window" in active_methods and 2 * checked["short_window"] > window:
                blockers.append("缩短后窗口不能超过历史窗口的一半，便于比较前后两段反馈。")
            if "mabwiser_epsilon" in active_methods and checked["repeats"] * rounds > 7_200:
                blockers.append("MABWiser 路径每个方法最多 7200 次在线决策，请缩小规模。")
            if checked["repeats"] * rounds * max(window, 1) > BANDIT_WORK_LIMIT:
                blockers.append("在线决策与历史窗口的组合超出预算，请缩小规模。")
    else:
        integer("draws", 40, 800)
        integer("sample_size", 5, 80)
        integer("bootstrap_resamples", 99, 399)
        number("confidence", 0.8, 0.99)
        if checked.get("distribution") != "exponential":
            blockers.append("请确认演示条件为均值 1 的指数分布。")
        if not blockers and checked["draws"] * checked["sample_size"] * checked["bootstrap_resamples"] > COVERAGE_WORK_LIMIT:
            blockers.append("外层模拟、样本量与内层重采样的组合超出预算，请缩小规模。")

    if domain == "bandit" and not blockers:
        if "adaptive_window" not in active_methods:
            checked = {name: value for name, value in checked.items() if name not in {"short_window", "drift_threshold"}}
        if not active_methods & {"fixed_window", "adaptive_window"}:
            checked.pop("window", None)
    return checked, blockers


def protocol_conditions(domain: str, purpose: str, settings: dict, evaluator_hash: str, baseline: str,
                        entry_hashes: dict, dependency_versions: dict) -> dict:
    shared = {key: settings[key] for key in (
        ("rounds", "change_point", "repeats", "seed", "epsilon", "metric") if domain == "bandit" else
        ("draws", "sample_size", "confidence", "seed", "distribution")
    )}
    return {"domain": domain, "purpose": purpose, "settings": shared, "evaluator_hash": evaluator_hash,
            "baseline": baseline, "entry_hashes": entry_hashes, "version": PROTOCOL_VERSION,
            "dependency_versions": dependency_versions if baseline == "mabwiser_epsilon" else {}}


def run_seed(domain: str, purpose: str, root_seed: int, stream: str, index: int) -> int:
    # Derive substreams from stable inputs. Reserve opposite parity for exploration/evaluation.
    number = int(fingerprint([PROTOCOL_VERSION, domain, purpose, root_seed, stream, index])[:12], 16)
    return number * 2 + int(purpose == "evaluation")


def seed_preview(domain: str, purpose: str, settings: dict) -> list[int]:
    repeats = settings["repeats"] if domain == "bandit" else settings["draws"]
    return [run_seed(domain, purpose, settings["seed"], "environment", i) for i in range(min(repeats, 24))]


def chart_positions(total: int, change: int | None = None) -> list[int]:
    anchors = {1, total}
    if change is not None:
        anchors.update((change, change + 1))
    return sorted({round(i * total / 24) for i in range(1, 24)} | anchors)


def metric_for(domain: str, settings: dict) -> str:
    if domain == "bandit":
        metric = settings.get("metric")
        return metric if metric in ("dynamic_pseudo_regret", "reward") else ""
    return "coverage"
