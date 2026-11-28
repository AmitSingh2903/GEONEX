"""Reproducible small-sample uncertainty and paired-comparison statistics."""

import math
import random


def wilson_interval(successes, n, z=1.959963984540054):
    if n < 0 or successes < 0 or successes > n:
        raise ValueError("Require 0 <= successes <= n")
    if n == 0:
        return None
    p = successes / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return [max(0.0, center - margin), min(1.0, center + margin)]


def paired_bootstrap_difference(left, right, *, seed=20261128, replicates=10000, confidence=0.95):
    pairs = [(bool(a), bool(b)) for a, b in zip(left, right) if a is not None and b is not None]
    if len(pairs) != len(left) or len(left) != len(right):
        raise ValueError("Paired inputs must have equal lengths and no missing observations")
    if not pairs:
        return {"n": 0, "difference": None, "interval": None, "seed": seed, "replicates": replicates}
    observed = sum(int(a) - int(b) for a, b in pairs) / len(pairs)
    rng = random.Random(seed)
    samples = []
    for _ in range(replicates):
        draw = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        samples.append(sum(int(a) - int(b) for a, b in draw) / len(draw))
    samples.sort()
    alpha = (1 - confidence) / 2
    low = samples[max(0, math.floor(alpha * replicates))]
    high = samples[min(replicates - 1, math.ceil((1 - alpha) * replicates) - 1)]
    return {"n": len(pairs), "difference": observed, "interval": [low, high],
            "seed": seed, "replicates": replicates, "confidence": confidence}


def mcnemar_exact(left, right):
    if len(left) != len(right):
        raise ValueError("Paired inputs must have equal lengths")
    if any(a is None or b is None for a, b in zip(left, right)):
        raise ValueError("McNemar test requires complete binary pairs")
    left_only = sum(bool(a) and not bool(b) for a, b in zip(left, right))
    right_only = sum(not bool(a) and bool(b) for a, b in zip(left, right))
    discordant = left_only + right_only
    if not discordant:
        p_value = 1.0
    else:
        tail = sum(math.comb(discordant, k) for k in range(min(left_only, right_only) + 1)) / (2 ** discordant)
        p_value = min(1.0, 2 * tail)
    return {"n_pairs": len(left), "left_only_correct": left_only, "right_only_correct": right_only,
            "discordant_pairs": discordant, "p_value_two_sided_exact": p_value}


def describe_errors(values):
    values = sorted(float(value) for value in values if value is not None and math.isfinite(float(value)))
    if not values:
        return {"n": 0, "mean": None, "median": None, "p95": None, "values": []}
    return {"n": len(values), "mean": sum(values) / len(values),
            "median": (values[(len(values) - 1) // 2] + values[len(values) // 2]) / 2,
            "p95": values[max(0, math.ceil(0.95 * len(values)) - 1)], "values": values}


def coordinate_sensitivity(errors_km, thresholds=(1, 5, 10, 25, 50)):
    valid = [float(value) for value in errors_km if value is not None and math.isfinite(float(value))]
    return [{"threshold_km": threshold, "correct": sum(value <= threshold for value in valid),
             "denominator": len(valid), "accuracy": sum(value <= threshold for value in valid) / len(valid)
             if valid else None} for threshold in thresholds]
