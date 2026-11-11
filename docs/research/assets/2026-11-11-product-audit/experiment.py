"""Small, independently checkable teaching experiments; not a CS231n submission.

Digits replaces CIFAR-10 to keep this CPU probe small. Retrieval also uses a
separate synthetic workload. Timing compares two implementations in hnswlib,
uses one thread, warms each method, rotates order, and retains every repeat.
"""
from __future__ import annotations

import os
for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"

import argparse
import hashlib
import importlib.metadata
import json
import platform
import statistics
import time
from pathlib import Path

import hnswlib
import numpy as np
from sklearn.datasets import load_digits
from sklearn.model_selection import train_test_split
from threadpoolctl import threadpool_info, threadpool_limits

SEED = 20261111


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf8")


def distances(query, base):
    return np.maximum((query * query).sum(1)[:, None] + (base * base).sum(1)[None, :] - 2 * query @ base.T, 0)


def predict(neighbors, labels):
    return np.array([np.bincount(labels[row], minlength=10).argmax() for row in neighbors])


def classification(out):
    data = load_digits()
    x = np.asarray(data.data / 16, dtype=np.float64)
    y = np.asarray(data.target, dtype=np.int64)
    ids = np.arange(len(y))
    train, rest = train_test_split(ids, test_size=.4, random_state=SEED, stratify=y)
    val, test = train_test_split(rest, test_size=.5, random_state=SEED, stratify=y[rest])
    assert not set(train) & set(val) and not set(train) & set(test) and not set(val) & set(test)
    q, base = x[val[:4]], x[train[:15]]
    naive = np.array([[sum((a - b) ** 2) for b in base] for a in q])
    vector = distances(q, base)
    assert np.allclose(naive, vector, rtol=1e-10, atol=1e-10)
    ranking = distances(x[val], x[train]).argsort(axis=1, kind="stable")[:, :9]
    candidates = [{"k": k, "validation_accuracy": float(np.mean(predict(ranking[:, :k], y[train]) == y[val]))}
                  for k in (1, 3, 5, 9)]
    chosen = max(candidates, key=lambda z: (z["validation_accuracy"], -z["k"]))["k"]
    # Test data is used once, after the choice has been frozen.
    chosen_neighbors = distances(x[test], x[train]).argsort(axis=1, kind="stable")[:, :chosen]
    prediction = predict(chosen_neighbors, y[train])
    correct = prediction == y[test]
    accuracy = float(correct.mean())
    assert accuracy >= .85
    rng = np.random.default_rng(SEED)
    bootstrap = correct[rng.integers(0, len(correct), size=(4000, len(correct)))].mean(axis=1)
    ci = np.quantile(bootstrap, [.025, .975]).tolist()
    np.savez_compressed(out / "digits-splits-and-predictions.npz", train=train, val=val, test=test,
                        y_true=y[test], y_pred=prediction)
    return {"dataset": "sklearn bundled digits, 8x8 images; not CIFAR-10", "seed": SEED,
            "rows": len(y), "dimension": x.shape[1], "split_sizes": [len(train), len(val), len(test)],
            "validation": candidates, "selected_k": chosen, "test_accuracy": accuracy,
            "test_correct": int(correct.sum()), "test_n": len(correct),
            "bootstrap_accuracy_ci95": ci, "bootstrap_replicates": 4000,
            "bootstrap_scope": "IID resampling of the held-out examples, conditional on this fitted classifier; no population or new-dataset guarantee",
            "distance_max_abs_error": float(np.max(np.abs(naive-vector)))}


def retrieval(out):
    rows = []
    rng = np.random.default_rng(SEED + 1)
    for n in (2000, 20000):
        base = rng.normal(size=(n, 32)).astype(np.float32)
        queries = rng.normal(size=(256, 32)).astype(np.float32)
        exact = hnswlib.BFIndex(space="l2", dim=32)
        exact.init_index(max_elements=n)
        exact.add_items(base, np.arange(n))
        started = time.perf_counter()
        ann = hnswlib.Index(space="l2", dim=32)
        ann.init_index(max_elements=n, ef_construction=100, M=12, random_seed=SEED)
        ann.set_num_threads(1)
        ann.add_items(base, np.arange(n), num_threads=1)
        build_s = time.perf_counter() - started
        truth, _ = exact.knn_query(queries, k=10, num_threads=1)
        check = distances(queries[:3].astype(np.float64), base.astype(np.float64)).argsort(axis=1)[:, :10]
        assert all(set(a) == set(b) for a, b in zip(truth[:3], check))
        methods = ["exact", "hnsw-10", "hnsw-30", "hnsw-100"]
        measurements = {name: [] for name in methods}
        recall = {}

        def query(name):
            if name == "exact":
                return exact.knn_query(queries, k=10, num_threads=1)[0]
            ann.set_ef(int(name.split("-")[1]))
            return ann.knn_query(queries, k=10, num_threads=1)[0]

        for name in methods:
            answer = query(name)  # warm-up outside measured repetitions
            recall[name] = float(np.mean([len(set(a) & set(b)) / 10 for a, b in zip(answer, truth)]))
        for _ in range(7):
            for name in rng.permutation(methods):
                started = time.perf_counter_ns()
                query(name)
                measurements[name].append((time.perf_counter_ns() - started) / 1e6)
        assert recall["hnsw-100"] >= .90
        ann.save_index(str(out / f"hnsw-{n}.bin"))
        exact_median = statistics.median(measurements["exact"])
        for name in methods:
            elapsed = statistics.median(measurements[name])
            savings = (exact_median - elapsed) / 1000
            rows.append({"n": n, "dimension": 32, "queries": 256, "k": 10, "threads": 1,
                         "method": name, "recall_at_10": recall[name], "batch_ms": measurements[name],
                         "median_batch_ms": elapsed, "median_ms_per_query": elapsed / 256,
                         "speedup_over_hnswlib_exact": exact_median / elapsed,
                         "index_build_s": build_s if name != "exact" else None,
                         "index_file_bytes": (out / f"hnsw-{n}.bin").stat().st_size if name != "exact" else None,
                         "break_even_query_batches_vs_zero_build_baseline": build_s / savings if savings > 0 and name != "exact" else None})
    return rows


def bandits():
    rng = np.random.default_rng(SEED + 2)
    runs, steps, arms = 200, 1000, 10
    means = rng.normal(size=(runs, arms))
    noise = rng.normal(size=(steps, runs, arms)).astype(np.float32)
    best = means.argmax(axis=1)
    curves, summaries = {}, []
    for eps in (0., .1):
        action_rng = np.random.default_rng(SEED + 3)
        counts = np.zeros((runs, arms), dtype=int)
        estimates = np.zeros((runs, arms))
        rewards = np.empty((steps, runs))
        optimal = np.empty((steps, runs), dtype=bool)
        for t in range(steps):
            tied = estimates == estimates.max(axis=1, keepdims=True)
            greedy = np.where(tied, action_rng.random((runs, arms)), -1).argmax(axis=1)
            explore = action_rng.random(runs) < eps
            random_action = action_rng.integers(0, arms, runs)
            action = np.where(explore, random_action, greedy)
            ids = np.arange(runs)
            reward = means[ids, action] + noise[t, ids, action]
            counts[ids, action] += 1
            estimates[ids, action] += (reward-estimates[ids, action]) / counts[ids, action]
            rewards[t] = reward
            optimal[t] = action == best
        curves[str(eps)] = {"mean_reward": rewards.mean(1).tolist(), "optimal_fraction": optimal.mean(1).tolist()}
        summaries.append({"epsilon": eps, "independent_bandit_problems": runs, "steps_each": steps,
                          "mean_reward_all_steps": float(rewards.mean()),
                          "last_100_mean_reward": float(rewards[-100:].mean()),
                          "last_100_optimal_action_fraction": float(optimal[-100:].mean())})
    return {"seed": SEED + 2, "environment": "synthetic stationary Gaussian 10-armed bandits",
            "paired_environment": "same per-problem means and time/action reward noise for both policies",
            "initial_values": 0, "tie_breaking": "uniform among currently maximal estimates",
            "summaries": summaries, "curves": curves}


def plots(out, result):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 3, figsize=(14, 4), layout="constrained")
    for n in (2000, 20000):
        rows = [r for r in result["retrieval"] if r["n"] == n and r["method"] != "exact"]
        axes[0].plot([r["median_ms_per_query"] for r in rows], [r["recall_at_10"] for r in rows], "o-", label=f"N={n:,}")
        for row in rows:
            axes[0].annotate(row["method"].replace("hnsw-", "ef="), (row["median_ms_per_query"], row["recall_at_10"]), fontsize=8)
    axes[0].set(xlabel="Median ms / query (batch timing)", ylabel="Recall@10", title="Retrieval trade-off; one thread")
    axes[0].legend()
    for eps, c in result["bandit"]["curves"].items():
        smooth = np.convolve(c["mean_reward"], np.ones(20)/20, mode="valid")
        axes[1].plot(np.arange(20, 1001), smooth, label=f"epsilon={eps}")
        axes[2].plot(np.arange(20, 1001), np.convolve(c["optimal_fraction"], np.ones(20)/20, mode="valid"), label=f"epsilon={eps}")
    axes[1].set(xlabel="Step", ylabel="Mean reward (20-step smoothing)", title="200 synthetic bandit problems")
    axes[2].set(xlabel="Step", ylabel="Optimal-action fraction", title="Exploration and later performance")
    axes[1].legend(); axes[2].legend()
    for ax in axes:
        ax.grid(alpha=.2)
    fig.savefig(out / "experiment-overview.png", dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=Path("results"))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with threadpool_limits(limits=1):
        result = {"protocol": "small CPU mechanism study, not full course or paper reproduction",
                  "environment": {"python": platform.python_version(), "platform": platform.platform(),
                                  "versions": {p: importlib.metadata.version(p) for p in ("numpy", "scikit-learn", "hnswlib", "scipy")},
                                  "threadpools": threadpool_info()},
                  "classification": classification(args.out), "retrieval": retrieval(args.out), "bandit": bandits()}
    save(args.out / "results.json", result)
    plots(args.out, result)
    c = result["classification"]
    small = {"classification": c, "retrieval": [{k:v for k,v in r.items() if k != "batch_ms"} for r in result["retrieval"]],
             "bandit": result["bandit"]["summaries"]}
    save(args.out / "summary.json", small)
    print(json.dumps(small, ensure_ascii=False))
    print("checks_passed=1")


if __name__ == "__main__":
    main()
