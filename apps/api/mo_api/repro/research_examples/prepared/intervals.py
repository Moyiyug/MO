"""Two confidence interval constructions that receive only their sampled observations."""

from __future__ import annotations

from math import sqrt
from random import Random
from statistics import NormalDist, mean, stdev


def normal_interval(sample: list[float], settings: dict, seed: int) -> tuple[float, float]:
    avg = mean(sample)
    critical = NormalDist().inv_cdf((1 + settings["confidence"]) / 2)
    error = critical * stdev(sample) / sqrt(len(sample))
    return avg - error, avg + error


def percentile_bootstrap(sample: list[float], settings: dict, seed: int) -> tuple[float, float]:
    rng = Random(seed)
    n = len(sample)
    means = sorted(sum(rng.choices(sample, k=n)) / n for _ in range(settings["bootstrap_resamples"]))

    def quantile(p):
        position = p * (len(means) - 1)
        i = int(position)
        return means[i] + (means[i + 1] - means[i]) * (position - i)

    alpha_half = (1 - settings["confidence"]) / 2
    return quantile(alpha_half), quantile(1 - alpha_half)


INTERVALS = {
    "normal_interval": normal_interval,
    "percentile_bootstrap": percentile_bootstrap,
}
