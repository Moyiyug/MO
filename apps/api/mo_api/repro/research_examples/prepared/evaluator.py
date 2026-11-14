"""Run a bounded synthetic protocol using only the two reviewed method registries."""

from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
from random import Random
from statistics import fmean, stdev
from time import perf_counter

from intervals import INTERVALS
from policies import BANDIT_POLICIES
from protocol import (
    ENTRY_FILES, METHODS, METRICS, POPULATION_MEAN, PROTOCOL_VERSION, RESULT_LIMIT, RESULT_PREFIX, REWARD_MEANS,
    chart_positions, check_settings, encode, fingerprint, metric_for, protocol_conditions, run_seed,
)
from variant_source import VARIANT_FILE, VARIANT_SOURCE_FILES, method_settings, render_variant


def _bandit(protocol: dict, method_ids: tuple[str, str], run_candidate) -> tuple[list[dict], list[dict]]:
    settings, purpose = protocol["settings"], protocol["purpose"]
    rounds, change, repeats = (settings[key] for key in ("rounds", "change_point", "repeats"))
    metric = metric_for("bandit", settings)
    positions = chart_positions(rounds, change)
    points = set(positions)
    totals = {m: [] for m in method_ids}
    trace = {p: {m: 0.0 for m in method_ids} for p in positions}
    seconds = {m: 0.0 for m in method_ids}
    baseline = method_ids[0]
    baseline_params = method_settings("bandit", baseline, settings)
    arm_count = len(REWARD_MEANS[0])
    for index in range(repeats):
        env_seed = run_seed("bandit", purpose, settings["seed"], "environment", index)
        policy_seed = run_seed("bandit", purpose, settings["seed"], "exploration", index)
        env = Random(env_seed)
        # The evaluator creates the full reward table once for each repeat. Giving the same
        # seed to independently advancing simulators would not establish this equality.
        probabilities = [REWARD_MEANS[step >= change] for step in range(rounds)]
        rewards = [tuple(int(env.random() < mean) for mean in means) for means in probabilities]
        for method in method_ids:
            start = perf_counter()
            if method == baseline:
                choose, observe = BANDIT_POLICIES[baseline](baseline_params, arm_count, policy_seed)
            else:
                choose, observe = run_candidate(arm_count, policy_seed)
            score = 0.0
            for step, (means, row) in enumerate(zip(probabilities, rewards), 1):
                action = choose()
                reward = row[action]
                observe(action, reward)
                score += max(means) - means[action] if metric == "dynamic_pseudo_regret" else reward
                if step in points:
                    trace[step][method] += score / repeats
            totals[method].append(score)
            seconds[method] += perf_counter() - start
    return ([{"id": m, "values": totals[m], "elapsed_seconds": seconds[m]} for m in method_ids],
            [{"x": step, "values": trace[step]} for step in positions])


def _coverage(protocol: dict, method_ids: tuple[str, str], run_candidate) -> tuple[list[dict], list[dict]]:
    settings, purpose = protocol["settings"], protocol["purpose"]
    draws, sample_size = settings["draws"], settings["sample_size"]
    positions = chart_positions(draws)
    hits = {m: [] for m in method_ids}
    seconds = {m: 0.0 for m in method_ids}
    widths = {m: 0.0 for m in method_ids}
    baseline = method_ids[0]
    baseline_params = method_settings("coverage", baseline, settings)
    for draw in range(draws):
        env = Random(run_seed("coverage", purpose, settings["seed"], "environment", draw))
        sample = [env.expovariate(1 / POPULATION_MEAN) for _ in range(sample_size)]
        inner_seed = run_seed("coverage", purpose, settings["seed"], "resample", draw)
        for method in method_ids:
            start = perf_counter()
            if method == baseline:
                lo, hi = INTERVALS[baseline](sample.copy(), baseline_params, inner_seed)
            else:
                lo, hi = run_candidate(sample.copy(), inner_seed)
            seconds[method] += perf_counter() - start
            widths[method] += hi - lo
            hits[method].append(100 if lo <= POPULATION_MEAN <= hi else 0)
    return ([{"id": m, "values": hits[m], "elapsed_seconds": seconds[m],
              "mean_interval_width": widths[m] / draws} for m in method_ids],
            [{"x": n, "values": {m: sum(hits[m][:n]) / n for m in method_ids}} for n in positions])


def _validate(candidate: object) -> dict:
    if not isinstance(candidate, dict) or set(candidate) != {
        "domain", "purpose", "settings", "methods", "evaluator_hash", "spec_hash", "protocol_hash",
        "version", "dependency_versions", "entry_hashes", "baseline", "variant_hash", "baseline_settings",
    }:
        raise ValueError("invalid study protocol")
    domain, purpose = candidate["domain"], candidate["purpose"]
    if (not isinstance(domain, str) or domain not in METHODS or purpose not in ("exploration", "evaluation")
            or candidate["version"] != PROTOCOL_VERSION or not isinstance(candidate["settings"], dict)):
        raise ValueError("unsupported study protocol")
    methods = candidate["methods"]
    if (not isinstance(methods, list) or len(methods) != 2 or not all(isinstance(m, str) and m in METHODS[domain] for m in methods)
            or methods[0] == methods[1] or methods[0] != candidate["baseline"]):
        raise ValueError("the approved comparison requires two distinct reviewed methods")
    settings, blockers = check_settings(domain, candidate["settings"], *methods)
    if blockers or settings != candidate["settings"]:
        raise ValueError("study settings were not canonical")
    actual_versions = {"mabwiser": version("mabwiser")} if "mabwiser_epsilon" in methods else {}
    if candidate["dependency_versions"] != actual_versions:
        raise ValueError("the approved dependency version changed")
    entry_hashes = candidate["entry_hashes"]
    required_files = (*ENTRY_FILES, *VARIANT_SOURCE_FILES)
    if not isinstance(entry_hashes, dict) or set(entry_hashes) != set(required_files):
        raise ValueError("the approved entry hashes are incomplete")
    root = Path(__file__).parent
    digest = {file: hashlib.sha256((root / file).read_bytes()).hexdigest() for file in required_files}
    if digest != entry_hashes or candidate["evaluator_hash"] != fingerprint({
        "evaluator.py": digest["evaluator.py"], "protocol.py": digest["protocol.py"],
    }):
        raise ValueError("the approved evaluator source changed")
    expected_source = render_variant(domain, methods[1], settings).encode("utf-8")
    variant_hash = hashlib.sha256(expected_source).hexdigest()
    if (not (root / VARIANT_FILE).is_file() or (root / VARIANT_FILE).read_bytes() != expected_source
            or candidate["variant_hash"] != variant_hash):
        raise ValueError("the approved generated variant source changed")
    conditions = protocol_conditions(domain, purpose, settings, candidate["evaluator_hash"], methods[0],
                                     entry_hashes, actual_versions)
    conditions["baseline_settings"] = method_settings(domain, methods[0], settings)
    actual_hash = fingerprint(conditions)
    full_spec = {**conditions, "methods": methods, "settings": settings, "dependency_versions": actual_versions,
                 "variant_hash": variant_hash}
    if (candidate["baseline_settings"] != conditions["baseline_settings"] or candidate["protocol_hash"] != actual_hash
            or candidate["spec_hash"] != fingerprint(full_spec)):
        raise ValueError("study fingerprint mismatch")
    return candidate


def evaluate(approved: dict) -> dict:
    start = perf_counter()
    protocol = _validate(approved)
    domain, settings = protocol["domain"], protocol["settings"]
    methods = tuple(protocol["methods"])
    # Load the fixed module name only after exact text and approved hash checks.
    import variant

    if ((variant.DOMAIN, variant.METHOD_ID) != (domain, methods[1])
            or variant.PARAMETERS != method_settings(domain, methods[1], settings)):
        raise ValueError("compiled candidate did not match the approved method")
    summaries, samples = (_bandit if domain == "bandit" else _coverage)(protocol, methods, variant.candidate)
    metric = metric_for(domain, settings)
    for item in summaries:
        item.update(label=METHODS[domain][item["id"]]["label"], mean=fmean(item["values"]), sd=stdev(item["values"]))
    return {
        "domain": domain, "purpose": protocol["purpose"], "metric": metric, "unit": METRICS[metric]["unit"],
        "evaluator_hash": protocol["evaluator_hash"], "protocol_hash": protocol["protocol_hash"],
        "spec_hash": protocol["spec_hash"], "variant_hash": protocol["variant_hash"], "methods": summaries, "samples": samples,
        "repeats": len(summaries[0]["values"]), "elapsed_seconds": perf_counter() - start,
    }


def main() -> None:
    command = argparse.ArgumentParser()
    command.add_argument("--protocol", required=True)
    args = command.parse_args()
    if len(args.protocol) > 6_000:
        command.error("study protocol exceeds its input budget")
    try:
        line = RESULT_PREFIX + encode(evaluate(json.loads(args.protocol)))
    except (ValueError, ImportError, OSError) as exc:
        command.error(str(exc))
    if len(line) > RESULT_LIMIT:
        command.error("study evidence exceeds its output budget")
    print(line)


if __name__ == "__main__":
    main()
