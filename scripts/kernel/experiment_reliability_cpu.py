"""Local CPU measurements for the experiment reliability acceptance, without downloads."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

AUDIT = Path(__file__).resolve().parents[2] / "docs/research/assets/2026-11-11-product-audit"
sys.path.insert(0, str(AUDIT))

from experiment import SEED, bandits, classification, distances  # noqa: E402
import hnswlib  # noqa: E402
import numpy as np  # noqa: E402
from threadpoolctl import threadpool_limits  # noqa: E402


def elapsed_ms(function):
    before = time.perf_counter_ns()
    result = function()
    return result, (time.perf_counter_ns() - before) / 1_000_000


def retrieval(out: Path) -> dict:
    rng = np.random.default_rng(SEED + 1)
    base = rng.normal(size=(20_000, 32)).astype(np.float32)
    queries = rng.normal(size=(256, 32)).astype(np.float32)
    rows, targets = [], {}
    for n in (2_000, len(base)):
        ids = np.arange(n)
        exact = hnswlib.BFIndex(space="l2", dim=32)
        exact.init_index(max_elements=n)
        _, exact_build = elapsed_ms(lambda: exact.add_items(base[:n], ids))
        ann = hnswlib.Index(space="l2", dim=32)
        ann.init_index(max_elements=n, ef_construction=100, M=12, random_seed=SEED)
        ann.set_num_threads(1)
        _, ann_build = elapsed_ms(lambda: ann.add_items(base[:n], ids, num_threads=1))
        truth, _ = exact.knn_query(queries, k=10, num_threads=1)
        expected = distances(queries.astype(np.float64), base[:n].astype(np.float64)).argsort(axis=1)[:, :10]
        assert all(set(actual) == set(reference) for actual, reference in zip(truth, expected, strict=True))
        targets[str(n)] = truth
        variants = {"exact": None, "hnsw-10": 10, "hnsw-30": 30, "hnsw-100": 100}

        def search(method: str):
            ef = variants[method]
            if ef is None:
                return exact.knn_query(queries, k=10, num_threads=1)[0]
            ann.set_ef(ef)
            return ann.knn_query(queries, k=10, num_threads=1)[0]

        recall = {}
        for name in variants:
            neighbors = search(name)
            assert all(len(set(row)) == 10 for row in neighbors)
            recall[name] = float(np.mean([len(set(a) & set(b)) / len(b)
                                         for a, b in zip(neighbors, truth, strict=True)]))
        assert recall["exact"] == 1.0 and recall["hnsw-100"] >= .90
        times: dict[str, list[float]] = {name: [] for name in variants}
        for _ in range(7):
            for name in rng.permutation(tuple(variants)):
                _, duration = elapsed_ms(lambda: search(name))
                times[name].append(duration)
        for name, samples in times.items():
            build = exact_build if name == "exact" else ann_build
            rows.append({"base": n, "method": name, "recall_at_10": recall[name], "index_build_ms": build,
                         "batch_ms": samples, "batch_ms_median": statistics.median(samples)})
    np.savez_compressed(out / "retrieval-conditions.npz", base=base, queries=queries,
                        truth_2000=targets["2000"], truth_20000=targets["20000"])
    coverage = float(np.mean(np.count_nonzero(targets["20000"] < 2_000, axis=1) / 10))
    return {"query_count": len(queries), "dimensions": queries.shape[1], "k": 10, "threads": 1,
            "fixed_queries_sha256": hashlib.sha256(queries.tobytes()).hexdigest(),
            "full_corpus_truth_coverage_by_small_corpus": coverage, "rows": rows}


def bootstrap(out: Path) -> list[dict]:
    with np.load(out / "digits-splits-and-predictions.npz") as predictions:
        correctness = predictions["y_true"] == predictions["y_pred"]
    rng = np.random.default_rng(SEED + 4)
    return [
        {"resample_size": size, "replicates": 4000,
         "percentile_interval": np.quantile(correctness[rng.integers(0, len(correctness), (4000, size))].mean(axis=1),
                                            [.025, .975]).tolist()}
        for size in (90, 180, len(correctness))
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=False)
    with threadpool_limits(limits=1):
        result = {"classification": classification(out), "retrieval": retrieval(out), "bootstrap": bootstrap(out),
                  "bandits": bandits()}
    (out / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print("checks_passed=1")


if __name__ == "__main__":
    main()
