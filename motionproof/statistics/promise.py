"""What value of a metric one could promise for the machines that are going to be built.

A data sheet says "better than 2.4 mm". From ``n`` simulated assemblies the promise that holds for
a share ``p`` of all machines can be read without assuming any distribution. The ``r``-th smallest
of ``n`` independent values lies above the ``p`` quantile of the population with probability

    P(Binomial(n, p) <= r - 1),

so the smallest ``r`` for which this reaches the wanted confidence gives an upper tolerance limit
(Wilks 1941; the one-sided limit of ISO 16269-6). For a metric that must be large the same is done
from the other end. An assembly that cannot be simulated counts as the worst value there is.

When even the largest value is not enough, there are too few assemblies for such a promise;
``ln(1 - confidence) / ln(p)`` of them are needed at least.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy import stats


def needed(share: float, confidence: float = 0.95) -> int:
    """The fewest assemblies from which a promise for this share of the machines can be read."""
    n = math.ceil(math.log(1 - confidence) / math.log(share))
    return n if 1 - share**n >= confidence else n + 1  # rounding of the logarithms


def limit(values: list[float], share: float, confidence: float = 0.95, upper: bool = True
          ) -> float | None:
    """The value that at least ``share`` of all machines stay below (``upper``) or above, with this
    confidence. Nothing when there are too few values; infinite when the worst ones decide."""
    if not (0.5 <= share < 1 and 0.5 <= confidence < 1):
        raise ValueError("share and confidence must lie between 0.5 and 1")
    v = np.sort(np.asarray(values, dtype=float))
    n = len(v)
    if n < needed(share, confidence):
        return None
    r = int(stats.binom.ppf(confidence, n, share)) + 1  # P(Binom <= r - 1) >= confidence
    return float(v[r - 1] if upper else v[n - r])


def of_experiment(manifest: dict[str, Any], results: list[dict[str, Any]], share: float = 0.95,
                  confidence: float = 0.95) -> dict[str, Any]:
    """The promise for every metric that a requirement judges."""
    if not manifest["design"]["independent"]:
        raise ValueError(f"{manifest['config']['sampling']['method'].replace('_', ' ')} rows are "
                         "not independent draws, so nothing can be promised from them; use a "
                         "Monte Carlo experiment")
    if not results:
        raise ValueError("the experiment has no results yet")
    rows = []
    for c in manifest["config"]["constraints"]:
        upper = c["op"] == "<="
        worst = math.inf if upper else -math.inf
        v = [r["metrics"].get(c["metric"], worst) if r["valid"] else worst for r in results]
        found = limit(v, share, confidence, upper)
        rows.append({"name": c["name"], "metric": c["metric"], "op": c["op"], "limit": c["limit"],
                     "promise": found if found is not None and math.isfinite(found) else None,
                     "holds": found is not None and (found <= c["limit"] if upper
                                                     else found >= c["limit"])})
    return {"share": share, "confidence": confidence, "assemblies": len(results),
            "needed": needed(share, confidence), "promises": rows,
            "method": "distribution-free one-sided tolerance limit from order statistics"}
