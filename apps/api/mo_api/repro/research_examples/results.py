"""Validate observations read from a verified run's fixed stdout evidence."""

from __future__ import annotations

import json
from math import isclose, sqrt
from statistics import fmean, stdev
from typing import TYPE_CHECKING

from .prepared.protocol import METRICS, RESULT_LIMIT, RESULT_PREFIX, chart_positions, check_settings, metric_for

if TYPE_CHECKING:
    from . import StudySpec


_STUDENT_T_95 = (3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179,
                  2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069)


def _within(data: object, upper: float) -> bool:
    return type(data) in {int, float} and 0 <= data <= upper


def _spread(values: list[float]) -> dict:
    mean, sd = fmean(values), stdev(values)
    critical = _STUDENT_T_95[len(values) - 4] if 4 <= len(values) <= 24 else 1.96
    margin = critical * sd / sqrt(len(values))
    return {"mean": mean, "sd": sd, "interval_95_approx": [mean - margin, mean + margin]}


def _wilson(mean_percent: float, repeats: int) -> list[float]:
    probability, critical = mean_percent / 100, 1.96
    adjustment = critical**2 / repeats
    midpoint = (probability + adjustment / 2) / (1 + adjustment)
    margin = critical * sqrt((probability * (1 - probability) + adjustment / 4) / repeats) / (1 + adjustment)
    return [100 * max(0.0, midpoint - margin), 100 * min(1.0, midpoint + margin)]


def _measure_methods(raw: list, ids: list, repeats: int, maximum: int, domain: str, labels: dict) -> list | None:
    if not isinstance(raw, list) or len(raw) != 2:
        return None
    measured = []
    for item, expected_id in zip(raw, ids):
        if not isinstance(item, dict) or item.get("id") != expected_id:
            return None
        values = item.get("values")
        if (not isinstance(values, list) or len(values) != repeats or not all(_within(x, maximum) for x in values)
                or not _within(item.get("elapsed_seconds"), 300)):
            return None
        if domain == "coverage" and (not all(x in (0, 100) for x in values)
                                     or not _within(item.get("mean_interval_width"), 200)):
            return None
        summary = _spread(values)
        if not all(_within(item.get(key), maximum * 2) and isclose(item[key], summary[key], abs_tol=1e-9)
                   for key in ("mean", "sd")):
            return None
        if domain == "coverage":
            summary["interval_95_approx"] = _wilson(summary["mean"], repeats)
            summary["mean_interval_width"] = item["mean_interval_width"]
        measured.append({"id": expected_id, "label": labels[expected_id]["label"], "values": values,
                         "elapsed_seconds": item["elapsed_seconds"], **summary})
    return measured


def _read_chart(raw: list, measured: list, total: int, change: int | None, domain: str) -> list | None:
    positions = chart_positions(total, change)
    if not isinstance(raw, list) or len(raw) != len(positions):
        return None
    method_ids = {method["id"] for method in measured}
    samples = []
    for index, point in zip(positions, raw):
        if not isinstance(point, dict) or type(point.get("x")) is not int or point["x"] != index:
            return None
        values = point.get("values")
        if not isinstance(values, dict) or set(values) != method_ids:
            return None
        for method in measured:
            name = method["id"]
            value = values[name]
            if domain == "coverage":
                if not _within(value, 100) or not isclose(value, fmean(method["values"][:index]), abs_tol=1e-9):
                    return None
            elif (not _within(value, index) or (samples and value + 1e-9 < samples[-1]["values"][name])
                  or (index == total and not isclose(value, method["mean"], abs_tol=1e-9))):
                return None
        samples.append({"x": index, "values": values})
    return samples


def _compare(measured: list[dict], direction: str, purpose: str, target: float | None) -> dict:
    baseline, variant = measured
    paired = _spread([variant_value - baseline_value for baseline_value, variant_value in zip(
        baseline["values"], variant["values"], strict=True,
    )])
    lower, upper = paired["interval_95_approx"]
    outcome, difference = "uncertain", "当前重复中的波动还不足以区分两个方法。"
    uncertainty = "配对差的近似 95% t 区间，依据重复之间的波动。"
    if target is not None:
        variant_error, baseline_error = abs(variant["mean"] - target), abs(baseline["mean"] - target)
        comparison = "更接近" if variant_error < baseline_error else "比基线更偏离" if variant_error > baseline_error else "与基线同样接近"
        difference = f"这次测得的待比较方法覆盖率{comparison}标称值。结合区间宽度和模拟波动解读。"
        outcome = "descriptive"
        uncertainty = "覆盖率的不确定性按 Wilson 区间显示，百分点差的近似区间使用同一次抽样的配对覆盖结果。"
    elif (direction == "lower" and upper < 0) or (direction == "higher" and lower > 0):
        outcome, difference = "favors_variant", "在本次合成设置中，待比较方法的配对观测更有利。"
    elif (direction == "lower" and lower > 0) or (direction == "higher" and upper < 0):
        outcome, difference = "favors_baseline", "在本次合成设置中，待比较方法的配对观测没有改善。"
    return {"delta": paired["mean"], "interval_95_approx": [lower, upper], "outcome": outcome,
            "summary": difference, "nominal_target": target,
            "uncertainty": uncertainty, "delta_unit": "百分点" if target is not None else "奖励",
            "scope": "探索种子上的结果。" if purpose == "exploration" else "专用评估种子上的结果。"}


def read_result(stdout: str, spec: StudySpec, *, expected: dict | None = None) -> dict | None:
    """Use frozen hashes for an older run, so updating evaluator code never relabels its evidence."""
    from . import review

    if len(stdout) > RESULT_LIMIT * 2:
        return None
    lines = [(index, line) for index, line in enumerate(stdout.splitlines(), 1) if line.startswith(RESULT_PREFIX)]
    if len(lines) != 1 or len(lines[0][1]) > RESULT_LIMIT:
        return None
    evidence_line, payload = lines[0]
    try:
        result = json.loads(payload[len(RESULT_PREFIX):])
    except (ValueError, RecursionError):
        return None
    if not isinstance(result, dict):
        return None
    expected = expected if expected is not None else review(spec)
    if not all(expected.get(key) and result.get(key) == expected[key]
               for key in ("spec_hash", "protocol_hash", "evaluator_hash")):
        return None
    variant_hash = (expected.get("source_hashes") or {}).get("variant.py")
    if variant_hash and result.get("variant_hash") != variant_hash:
        return None
    domain, purpose = spec.domain, spec.purpose
    settings, blockers = check_settings(domain, spec.settings, spec.baseline, spec.method)
    metric = metric_for(domain, settings)
    if blockers or not metric or result.get("domain") != domain or result.get("purpose") != purpose:
        return None
    if result.get("metric") != metric or result.get("unit") != METRICS[metric]["unit"]:
        return None
    if (not _within(result.get("elapsed_seconds"), 300) or spec.baseline not in expected["methods"]
            or spec.method not in expected["methods"]):
        return None
    total = settings["rounds"] if domain == "bandit" else settings["draws"]
    repeats = settings["repeats"] if domain == "bandit" else total
    if type(result.get("repeats")) is not int or result["repeats"] != repeats:
        return None
    measured = _measure_methods(result.get("methods"), [spec.baseline, spec.method], repeats,
                                total if domain == "bandit" else 100, domain, expected["methods"])
    if not measured:
        return None
    samples = _read_chart(result.get("samples"), measured, total, settings.get("change_point"), domain)
    if not samples:
        return None
    target = settings["confidence"] * 100 if domain == "coverage" else None
    return {
        "domain": domain, "purpose": purpose, "metric": metric, **METRICS[metric],
        "protocol_hash": expected["protocol_hash"], "spec_hash": expected["spec_hash"],
        "evaluator_hash": expected["evaluator_hash"], "variant_hash": variant_hash,
        "repeats": repeats, "methods": measured, "samples": samples,
        "elapsed_seconds": result["elapsed_seconds"], "comparison": _compare(measured, METRICS[metric]["direction"], purpose, target),
        "axis_label": "决策轮数" if domain == "bandit" else "外层模拟次数", "change_point": settings.get("change_point"),
        "settings": settings, "conditions": expected["conditions"], "evidence_line": evidence_line,
    }
