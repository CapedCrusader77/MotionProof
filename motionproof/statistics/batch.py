"""What the simulated assemblies say about a batch of machines that is going to be built.

A pass rate belongs to endless production. Somebody who builds ten machines wants to know how many
of the ten will miss a requirement. Two things make that number uncertain: the pass rate is only
known from ``n`` simulated assemblies, and ten machines are a small draw from it. Both are in the
posterior predictive distribution of a binomial proportion under the Jeffreys prior,

    p | data ~ Beta(k + 1/2, n - k + 1/2)
    good machines out of m | data ~ BetaBinomial(m, k + 1/2, n - k + 1/2)

It holds for independent machines. Parts from one lot share its errors, so real batches scatter more
than this; ``motionproof.process`` models that. Like every result here it is a prediction of the
model, not of a production that somebody has seen.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.special import betaln, gammaln

from motionproof.statistics.robustness import wilson_interval

MAX_BATCH = 10_000
MAX_PLANNED = 1_000_000


def _shape(passed: int, n: int) -> tuple[float, float]:
    if n < 1 or not 0 <= passed <= n:
        raise ValueError("a prediction needs simulated assemblies: 0 <= passed <= n, n >= 1")
    return passed + 0.5, n - passed + 0.5


def _pmf(m: int, a: float, b: float) -> NDArray[np.float64]:
    """Beta-binomial probabilities of 0 to ``m`` successes."""
    x = np.arange(m + 1.0)
    choose = gammaln(m + 1.0) - gammaln(x + 1.0) - gammaln(m - x + 1.0)
    p = np.exp(choose + betaln(x + a, m - x + b) - betaln(a, b))
    out: NDArray[np.float64] = p / p.sum()
    return out


def predict(passed: int, n: int, size: int, confidence: float = 0.95) -> dict[str, Any]:
    """How many of ``size`` machines will miss a requirement, given ``passed`` of ``n``."""
    if not 1 <= size <= MAX_BATCH:
        raise ValueError(f"the batch must have 1 to {MAX_BATCH} machines")
    a, b = _shape(passed, n)
    p = _pmf(size, b, a)  # of 0, 1, 2, ... machines that miss a requirement
    below = np.cumsum(p)

    def quantile(q: float) -> int:
        return min(size, int(np.searchsorted(below, q)))

    tail = (1 - confidence) / 2
    # what is drawn: the counts that are worth a bar, joined when there are too many
    first, last = quantile(0.0005), quantile(0.9995)
    step = max(1, math.ceil((last - first + 1) / 80))
    counts = list(range(first, last + 1, step))
    share = [float(p[c:c + step].sum()) for c in counts]
    return {"size": size, "of": n, "passed": passed,
            "expected_failures": size * b / (a + b),
            "failures": [quantile(tail), quantile(1 - tail)],
            "all_good": float(p[0]), "confidence": confidence,
            "distribution": {"failures": counts, "step": step, "probability": share},
            "method": "posterior predictive (beta-binomial, Jeffreys prior); machines independent "
                      "of each other"}


def to_build(passed: int, n: int, good: int, confidence: float = 0.95) -> int | None:
    """The fewest machines to build so that ``good`` of them meet every requirement with this
    confidence. Nothing if more than ``MAX_BATCH`` would be needed."""
    if not 1 <= good <= MAX_BATCH:
        raise ValueError(f"ask for 1 to {MAX_BATCH} good machines")
    a, b = _shape(passed, n)

    def enough(m: int) -> bool:
        return m >= good and float(_pmf(m, a, b)[good:].sum()) >= confidence

    if not enough(MAX_BATCH):
        return None
    lo, hi = good - 1, MAX_BATCH  # lo is not enough, hi is
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if enough(mid) else (mid, hi)
    return hi


def assemblies_for(passed: int, n: int, within: float, confidence: float = 0.95) -> int | None:
    """How many assemblies to simulate until the interval of the pass rate is ``within`` to both
    sides, if the pass rate stays what it is. Nothing if more than a million would be needed."""
    if not 0 < within < 0.5:
        raise ValueError("the wanted precision must lie between 0 and 0.5")
    if n < 1:
        raise ValueError("this needs a first estimate: run some assemblies")
    p = passed / n

    def half(m: int) -> float:
        lo, hi = wilson_interval(round(p * m), m, confidence)
        return (hi - lo) / 2

    if half(MAX_PLANNED) > within:
        return None
    lo, hi = 0, MAX_PLANNED
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if half(mid) <= within else (mid, hi)
    return hi


def of_experiment(manifest: dict[str, Any], results: list[dict[str, Any]], size: int,
                  good: int | None = None, confidence: float = 0.95) -> dict[str, Any]:
    """``predict`` from the stored results of a Monte Carlo experiment; ``good`` asks how many
    machines to build for that many good ones."""
    if not manifest["design"]["independent"]:
        raise ValueError(f"{manifest['config']['sampling']['method'].replace('_', ' ')} rows are "
                         "not independent draws, so they do not predict a batch; use a Monte Carlo "
                         "experiment")
    valid = [r for r in results if r["valid"]]
    if not valid:
        raise ValueError("the experiment has no valid results yet")
    passed = sum(bool(r["passed"]) for r in valid)
    out = predict(passed, len(valid), size, confidence)
    if good is not None:
        out |= {"good": good, "to_build": to_build(passed, len(valid), good, confidence)}
    return out
