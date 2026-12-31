"""Promises against published sample sizes and against what they claim."""

from __future__ import annotations

import math

import numpy as np
import pytest

from motionproof.statistics.promise import limit, needed, of_experiment


def test_the_smallest_samples_are_the_published_ones() -> None:
    # Wilks: 59 values for 95 % / 95 %, 90 for 95 % / 99 %, 299 for 99 % / 95 %, 22 for 90 % / 90 %
    assert needed(0.95, 0.95) == 59 and needed(0.95, 0.99) == 90
    assert needed(0.99, 0.95) == 299 and needed(0.90, 0.90) == 22
    v = list(range(59))
    assert limit(v, 0.95) == 58 and limit(v[:58], 0.95) is None
    # the second largest does from 93 values on, the third largest from 124 (NUREG/CR-6823)
    assert limit(list(range(92)), 0.95) == 91 and limit(list(range(93)), 0.95) == 91
    assert limit(list(range(123)), 0.95) == 121 and limit(list(range(124)), 0.95) == 121


def test_a_promise_holds_as_often_as_it_says() -> None:
    rng = np.random.default_rng(0)
    for share in (0.9, 0.95):
        true = -math.log(1 - share)  # the quantile of an exponential distribution
        for upper in (True, False):
            sign = 1 if upper else -1
            kept = [sign * limit((sign * rng.exponential(size=200)).tolist(), share, 0.95, upper)
                    >= true for _ in range(3000)]
            assert 0.945 <= np.mean(kept) <= 0.985  # never less; a little more, r is whole


def test_what_cannot_be_simulated_counts_as_the_worst() -> None:
    manifest = {"design": {"independent": True}, "config": {
        "sampling": {"method": "monte_carlo"}, "constraints": [
            {"name": "e", "metric": "error", "op": "<=", "limit": 50.0},
            {"name": "g", "metric": "gap", "op": ">=", "limit": 0.0}]}}
    rows = [{"valid": True, "metrics": {"error": float(i), "gap": float(i)}} for i in range(100)]
    good = of_experiment(manifest, rows)
    assert good["promises"][0]["promise"] == 98.0 and not good["promises"][0]["holds"]
    assert good["promises"][1]["promise"] == 1.0 and good["promises"][1]["holds"]
    bad = of_experiment(manifest, [r | {"valid": i >= 5} for i, r in enumerate(rows)])
    assert [p["promise"] for p in bad["promises"]] == [None, None]
    few = of_experiment(manifest, rows[:20])
    assert few["promises"][0]["promise"] is None and few["needed"] == 59
    with pytest.raises(ValueError, match="not independent"):
        of_experiment(manifest | {"design": {"independent": False}}, rows)
    with pytest.raises(ValueError, match="between 0.5 and 1"):
        limit([1.0], 1.0)
