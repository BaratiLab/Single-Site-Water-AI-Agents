"""Dependency-free statistical estimators used by the audit CLI."""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, asdict
from typing import Iterable


@dataclass(frozen=True)
class Estimate:
    mean: float
    standard_error: float
    tau_int: float
    effective_sample_size: float
    n: int

    def as_dict(self) -> dict[str, float | int]:
        return asdict(self)


def _values(values: Iterable[float]) -> list[float]:
    result = [float(x) for x in values]
    if not result:
        raise ValueError("at least one finite value is required")
    if not all(math.isfinite(x) for x in result):
        raise ValueError("all values must be finite")
    return result


def autocorrelation(values: Iterable[float], max_lag: int | None = None) -> list[float]:
    x = _values(values)
    n = len(x)
    mean = sum(x) / n
    centered = [v - mean for v in x]
    variance = sum(v * v for v in centered) / n
    stop = min(n - 1, max_lag if max_lag is not None else n // 2)
    if variance == 0:
        return [1.0] + [0.0] * stop
    return [1.0] + [
        sum(centered[i] * centered[i + lag] for i in range(n - lag))
        / ((n - lag) * variance)
        for lag in range(1, stop + 1)
    ]


def correlated_estimate(values: Iterable[float]) -> Estimate:
    x = _values(values)
    n = len(x)
    mean = sum(x) / n
    if n == 1:
        return Estimate(mean, float("nan"), 0.5, 1.0, 1)
    mean = sum(x) / n
    centered = [value - mean for value in x]
    population_variance = sum(value * value for value in centered) / n
    # Initial-positive-sequence truncation, evaluated lazily so long adaptive
    # trajectories do not allocate or calculate unused O(n^2) lags.
    positive = []
    for lag in range(1, n // 2 + 1):
        rho = (sum(centered[i] * centered[i + lag] for i in range(n - lag)) /
               ((n - lag) * population_variance)) if population_variance else 0.0
        if rho <= 0:
            break
        positive.append(rho)
    tau = max(0.5, 0.5 + sum(positive))
    ess = min(float(n), n / (2.0 * tau))
    variance = sum((v - mean) ** 2 for v in x) / (n - 1)
    return Estimate(mean, math.sqrt(variance / ess), tau, ess, n)


def block_means(values: Iterable[float], block_size: int) -> list[float]:
    x = _values(values)
    if block_size < 1:
        raise ValueError("block_size must be positive")
    return [sum(x[i:i + block_size]) / block_size for i in range(0, len(x), block_size) if len(x[i:i + block_size]) == block_size]


def block_bootstrap_ci(values: Iterable[float], block_size: int, *, draws: int = 2000, seed: int = 0, confidence: float = 0.95) -> tuple[float, float]:
    blocks = block_means(values, block_size)
    if not blocks:
        raise ValueError("block size exceeds sample count")
    rng = random.Random(seed)
    means = sorted(sum(rng.choice(blocks) for _ in blocks) / len(blocks) for _ in range(draws))
    tail = (1.0 - confidence) / 2.0
    return means[int(tail * (draws - 1))], means[int((1.0 - tail) * (draws - 1))]
