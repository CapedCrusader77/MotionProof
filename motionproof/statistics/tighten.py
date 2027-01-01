"""What closer tolerances would do to the pass rate, from the assemblies already simulated.

The assemblies of a Monte Carlo experiment are drawn from the density ``f`` of today's tolerances.
With closer ones they would come from another density ``g`` that lies within the same zones. An
assembly ``x`` then is as likely as before times ``w(x) = g(x) / f(x)``, so the stored assemblies,
each counted with that weight, stand for the new production (importance sampling)::

    P(pass | g) = sum(w_i passed_i) / sum(w_i)

Nothing is simulated. The price is paid in certainty: assemblies that the closer tolerances rule out
do not count any more, and what is left speaks for ``(sum w)^2 / sum w^2`` assemblies (Kish 1965),
which the interval uses. Closing one uniform zone to 80 % leaves 80 % of them, closing five leaves a
third.

Tolerances that are correlated keep their Gaussian copula: the density of a scaled dimension changes
at the same point of the copula as when a new experiment is drawn. Wider tolerances cannot be judged
this way, because nothing was simulated outside today's zones.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy import stats
from scipy.special import ndtri

from motionproof.core.schema import (
    Distribution,
    LogNormal,
    MechanicalModelSpec,
    Normal,
    TruncatedNormal,
    Uniform,
)
from motionproof.experiments.runner import Experiment, ExperimentError
from motionproof.optimisation.allocation import scaled_spec
from motionproof.statistics.robustness import wilson_interval
from motionproof.tolerances.sampling import VariableSpace

MIN_EFFECTIVE = 30  # below this the result is said to be weak
Arr = NDArray[np.float64]


def _log_density(d: Distribution, x: Arr) -> Arr:
    if isinstance(d, Uniform):
        # the ends belong to the zone, whatever rounding does to them
        slack = 1e-12 * max(abs(d.low), abs(d.high), d.high - d.low)
        inside = (x >= d.low - slack) & (x <= d.high + slack)
        return np.where(inside, -math.log(d.high - d.low), -np.inf)
    if isinstance(d, Normal):
        return np.asarray(stats.norm.logpdf(x, d.mean, d.std))
    if isinstance(d, TruncatedNormal):
        a, b = (d.low - d.mean) / d.std, (d.high - d.mean) / d.std
        return np.asarray(stats.truncnorm.logpdf(x, a, b, d.mean, d.std))
    raise ExperimentError(f"{d.type} distributions cannot be made closer")


def _score(d: Distribution, x: Arr) -> Arr:
    """Where a value lies in its distribution, as a standard normal deviate."""
    if isinstance(d, Uniform):
        u = (x - d.low) / (d.high - d.low)
    elif isinstance(d, Normal):
        return (x - d.mean) / d.std
    elif isinstance(d, LogNormal):
        return (np.log(x) - d.mu) / d.sigma
    elif isinstance(d, TruncatedNormal):
        a, b = (d.low - d.mean) / d.std, (d.high - d.mean) / d.std
        u = stats.truncnorm.cdf(x, a, b, d.mean, d.std)
    else:
        raise ExperimentError(f"{d.type} distributions cannot be made closer")
    out: Arr = ndtri(np.clip(u, 1e-12, 1 - 1e-12))
    return out


class _Population:
    def __init__(self, exp: Experiment):
        if not exp.manifest["design"]["independent"]:
            raise ExperimentError(
                f"{exp.config.sampling.method.replace('_', ' ')} rows are not independent draws; "
                "use a Monte Carlo experiment")
        self.exp = exp
        self.spec = MechanicalModelSpec.model_validate(exp.manifest["model"]["spec"])
        self.rows = [r for r in exp.results() if r["valid"]]
        if not self.rows:
            raise ExperimentError("the experiment has no valid results yet")
        self.x = np.array([exp.manifest["design"]["values"][r["index"]] for r in self.rows])
        self.passed = np.array([bool(r["passed"]) for r in self.rows])
        space = VariableSpace.from_model(self.spec, exp.config.operating)
        self.tied: set[str] = set()
        if space.correlation is not None:
            self.tied = {n for i, n in enumerate(space.names)
                         if np.abs(np.delete(space.correlation[i], i)).max() > 0}
            order = [n for n in space.names if n in self.tied]
            at = [space.names.index(n) for n in order]
            self.order = order
            self.pull = np.linalg.inv(space.correlation[np.ix_(at, at)]) - np.eye(len(at))
            # a discrete or measured value stands for a range of scores, so its own is not known
            self.unknown = {space.names[i] for i in at if not isinstance(
                space.variables[i].distribution, Uniform | Normal | TruncatedNormal | LogNormal)}
            self.scores = np.column_stack([
                np.zeros(len(self.x)) if space.names[i] in self.unknown
                else _score(space.variables[i].distribution, self.x[:, i]) for i in at])

    def _judged(self, t: str) -> bool:
        """Whether the weight of closing this zone is known: not when the dimension hangs together
        with one whose place in its distribution cannot be told from its value."""
        if t not in self.tied or not self.unknown:
            return True
        reached, waiting = {t}, [t]
        while waiting:
            i = self.order.index(waiting.pop())
            for j in np.flatnonzero(np.abs(self.pull[i]) > 1e-12):
                n = self.order[int(j)]
                if n not in reached:
                    reached.add(n)
                    waiting.append(n)
        return not reached & self.unknown

    def may_change(self) -> list[str]:
        """The tolerances that vary here and whose distribution has a width to close."""
        out = []
        for t in self.spec.tolerances:
            if t.id in self.exp.config.fixed or not isinstance(
                    t.distribution, Uniform | Normal | TruncatedNormal):
                continue
            if np.ptp(self.x[:, self.exp.names.index(t.id)]) > 0 and self._judged(t.id):
                out.append(t.id)
        return out

    def weights(self, scales: dict[str, float]) -> Arr:
        """Relative likelihood of every stored assembly under the closer tolerances, mean 1 in
        expectation."""
        new = scaled_spec(self.spec, scales)
        log = np.zeros(len(self.x))
        scores = self.scores.copy() if self.tied & set(scales) else None
        for t in scales:
            x = self.x[:, self.exp.names.index(t)]
            log += _log_density(new.tolerance(t).distribution, x) - _log_density(
                self.spec.tolerance(t).distribution, x)
            if scores is not None and t in self.tied:
                scores[:, self.order.index(t)] = _score(new.tolerance(t).distribution, x)
        if scores is not None:
            log += -0.5 * (np.einsum("ij,jk,ik->i", scores, self.pull, scores)
                           - np.einsum("ij,jk,ik->i", self.scores, self.pull, self.scores))
        out: Arr = np.exp(log)
        return out


def _estimate(w: Arr, flags: NDArray[np.bool_], confidence: float) -> dict[str, Any]:
    total = float(w.sum())
    if total <= 0:
        return {"pass_fraction": None, "interval": None, "effective": 0.0}
    n = total**2 / float((w**2).sum())
    p = float(w[flags].sum()) / total
    return {"pass_fraction": p, "interval": list(wilson_interval(p * n, n, confidence)),
            "effective": n}


def _quantile(values: Arr, w: Arr, q: float) -> float | None:
    if w.sum() <= 0:
        return None
    order = np.argsort(values)
    reached = np.cumsum(w[order]) / w.sum()
    return float(values[order][min(len(values) - 1, int(np.searchsorted(reached, q)))])


def tighter(exp: Experiment, scales: dict[str, float], confidence: float = 0.95) -> dict[str, Any]:
    """The pass rates when the zones of ``scales`` are closed to that share of their width."""
    pop = _Population(exp)
    can = pop.may_change()
    for t, k in scales.items():
        if t not in can:
            raise ExperimentError(f"{t!r} has no width that could be closed in this experiment, or "
                                  "it is correlated with a discrete or measured dimension")
        if not 0.01 <= k <= 1.0:
            raise ExperimentError(f"{t!r}: a share of 1 to 100 % of today's width can be judged; "
                                  "nothing was simulated outside today's zones")
    w = pop.weights({t: k for t, k in scales.items() if k < 1.0})
    ones = np.ones(len(w))
    out = {"scales": scales, "scenarios": len(w), "confidence": confidence,
           "without": _estimate(ones, pop.passed, confidence),
           **_estimate(w, pop.passed, confidence), "requirements": [], "notes": []}
    for c in exp.config.constraints:
        ok = np.array([bool(r["constraints"][c.name]["passed"]) for r in pop.rows])
        v = np.array([r["metrics"][c.metric] for r in pop.rows], dtype=float)
        q = 0.95 if c.op == "<=" else 0.05
        out["requirements"].append(c.model_dump() | {
            "before": _estimate(ones, ok, confidence), "after": _estimate(w, ok, confidence),
            "quantile": q, "value_before": _quantile(v, ones, q),
            "value_after": _quantile(v, w, q)})
    if out["effective"] < MIN_EFFECTIVE:
        out["notes"].append(f"only as sure as {out['effective']:.0f} assemblies make it: make the "
                            "experiment longer, or close fewer zones")
    out["method"] = ("stored Monte Carlo assemblies weighted by how likely they are with the "
                     "closer tolerances; Wilson interval for their effective number")
    return out


def rank(exp: Experiment, factor: float = 0.8, confidence: float = 0.95) -> dict[str, Any]:
    """What closing each zone alone to ``factor`` of its width would gain, the best first.

    The gain compares the same assemblies with and without their weights, so most of the luck in
    the draw cancels; its interval follows from the influence of every assembly on the difference.
    Among many dimensions some look good by luck alone, so ``sure`` asks for more than an interval
    without zero: the confidence is shared among all that were tried (Bonferroni).
    """
    if not 0.01 <= factor < 1:
        raise ExperimentError("the width must be closed to a share between 1 and 100 %")
    pop = _Population(exp)
    y = pop.passed.astype(float)
    n, p0 = len(y), float(pop.passed.mean())
    z = float(stats.norm.ppf(0.5 + confidence / 2))
    rows: list[dict[str, Any]] = []
    can = pop.may_change()
    strict = float(stats.norm.ppf(1 - (1 - confidence) / 2 / max(1, len(can))))
    for t in can:
        w = pop.weights({t: factor})
        if w.sum() <= 0:
            continue
        w = w / w.mean()
        p1 = float((w * y).mean())
        pull = w * (y - p1) - (y - p0)
        se = float(np.std(pull, ddof=1)) / math.sqrt(n) if n > 1 else math.inf
        spec = pop.spec.tolerance(t)
        rows.append({"tolerance": t, "component": spec.component, "unit": spec.unit,
                     "width": spec.upper - spec.lower, "gain": p1 - p0,
                     "interval": [p1 - p0 - z * se, p1 - p0 + z * se],
                     "pass_fraction": p1,
                     "sure": abs(p1 - p0) > strict * se > 0})
    rows.sort(key=lambda r: -r["gain"])
    return {"factor": factor, "without": p0, "scenarios": n, "tolerances": rows,
            "confidence": confidence,
            "method": "importance weights on the stored assemblies, each zone closed alone"}
