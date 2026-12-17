"""Small, dependency-free statistics. The unit of analysis is the eval case."""

import math
import random

Z95 = 1.959964


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def wilson(successes: float, n: int, z: float = Z95) -> tuple[float, float]:
    if n <= 0:
        return 0.0, 1.0
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def paired_difference_ci(differences: list[float], z: float = Z95) -> tuple[float, float]:
    """Interval for mean(candidate - baseline) over the same cases.

    Agresti-Min style adjustment: one pseudo-case favouring each side is added, so
    that "no disagreements seen" never turns into a zero-width interval.
    """
    values = [*differences, 1.0, -1.0]
    n = len(values)
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / (n - 1)
    half = z * math.sqrt(variance / n)
    return max(-1.0, mean - half), min(1.0, mean + half)


def bootstrap_ratio_ci(pairs: list[tuple], statistic, rounds: int = 2000, seed: int = 0) -> tuple[float, float] | None:
    """95% percentile bootstrap over cases. `statistic` may return None (undefined)."""
    rng = random.Random(seed)
    values = []
    for _ in range(rounds):
        value = statistic([pairs[rng.randrange(len(pairs))] for _ in pairs])
        if value is not None:
            values.append(value)
    if len(values) < rounds * 0.95:
        return None
    return percentile(values, 2.5), percentile(values, 97.5)
