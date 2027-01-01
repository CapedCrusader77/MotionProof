"""What simulated assemblies say about a batch that is to be built.

Expected values are written down by hand where they exist, and the interval is checked for what it
promises: it holds the number of bad machines in at least 95 % of the cases, whatever the true pass
rate is."""

from __future__ import annotations

import math

import numpy as np
import pytest

from motionproof.statistics.batch import assemblies_for, of_experiment, predict, to_build
from motionproof.statistics.robustness import wilson_interval


def test_one_machine_fails_with_the_mean_of_the_posterior() -> None:
    # Beta(70.5, 30.5): P(the next one fails) = 30.5 / 101
    r = predict(70, 100, 1)
    assert r["expected_failures"] == pytest.approx(30.5 / 101)
    assert r["all_good"] == pytest.approx(70.5 / 101)
    assert r["distribution"]["probability"] == pytest.approx([70.5 / 101, 30.5 / 101])


def test_two_machines_by_hand() -> None:
    # both good: a (a + 1) / ((a + b) (a + b + 1)) with a = 8.5, b = 2.5
    assert predict(8, 10, 2)["all_good"] == pytest.approx(8.5 * 9.5 / (11 * 12))


def test_with_many_assemblies_it_is_a_binomial() -> None:
    r = predict(900_000, 1_000_000, 40)
    p = [math.comb(40, x) * 0.1**x * 0.9**(40 - x) for x in range(41)]
    got = dict(zip(r["distribution"]["failures"], r["distribution"]["probability"], strict=True))
    assert all(got[x] == pytest.approx(p[x], rel=2e-3) for x in range(1, 9))
    assert r["expected_failures"] == pytest.approx(4.0, abs=1e-3)


def test_the_interval_keeps_its_promise() -> None:
    rng = np.random.default_rng(0)
    for truth in (0.5, 0.74, 0.95):
        k = rng.binomial(200, truth, 3000)
        bad = rng.binomial(30, 1 - truth, 3000)
        inside = []
        table = {x: predict(int(x), 200, 30)["failures"] for x in np.unique(k)}
        for x, b in zip(k, bad, strict=True):
            lo, hi = table[x]
            inside.append(lo <= b <= hi)
        assert np.mean(inside) >= 0.945  # 0.95 less two standard errors of 3000 trials
        # the pass rate alone, taken as certain, would be too narrow only slightly here, but the
        # interval must not be uselessly wide either
        lo, hi = predict(round(200 * truth), 200, 30)["failures"]
        assert hi - lo <= 2 * 1.96 * math.sqrt(30 * truth * (1 - truth) * 1.15) + 2


def test_how_many_to_build() -> None:
    n = to_build(739, 1000, 50)
    assert n is not None

    def sure(m: int) -> float:  # by drawing machines instead of by formula
        rng = np.random.default_rng(1)
        p = rng.beta(739.5, 261.5, 400_000)
        return float(np.mean(rng.binomial(m, p) >= 50))

    assert sure(n) > 0.95 - 0.002 and sure(n - 1) < 0.95 + 0.002
    assert to_build(1, 1000, 100) is None  # hopeless
    assert to_build(10**6, 10**6, 7) == 7   # nothing fails


def test_a_large_batch_is_drawn_with_few_bars() -> None:
    d = predict(600, 1000, 10_000)["distribution"]
    assert len(d["failures"]) <= 80
    assert sum(d["probability"]) == pytest.approx(1.0, abs=2e-3)


def test_assemblies_for_a_precision() -> None:
    n = assemblies_for(700, 1000, 0.02)
    assert n is not None
    # the normal approximation: 1.96^2 p q / w^2 = 2017
    assert n == pytest.approx(2017, rel=0.01)
    lo, hi = wilson_interval(round(0.7 * n), n)
    assert (hi - lo) / 2 <= 0.02
    assert assemblies_for(1, 2, 1e-5) is None


def test_what_cannot_be_asked() -> None:
    with pytest.raises(ValueError, match="simulated assemblies"):
        predict(0, 0, 5)
    with pytest.raises(ValueError, match="1 to 10000"):
        predict(5, 10, 0)
    with pytest.raises(ValueError, match="precision"):
        assemblies_for(5, 10, 0.0)
    design = {"design": {"independent": False},
              "config": {"sampling": {"method": "latin_hypercube"}}}
    with pytest.raises(ValueError, match="latin hypercube rows"):
        of_experiment(design, [], 5)
