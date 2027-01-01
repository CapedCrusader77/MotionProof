"""The simulated population of an experiment, and what sorting its parts would do.

``columns`` gives the stored results as columns, one entry per scenario, for figures that show every
assembly. Nothing is computed that is not in the results.

**Inspection gates.** A gate accepts a part only when one of its dimensions lies inside a band
narrower than its tolerance: 100 % inspection, or sorting. Independent Monte Carlo rows that fall
inside all bands are independent draws from exactly the population that the gates let through, so
the pass rate behind the gates follows from the scenarios that are already simulated:

    P(pass | every gated dimension inside its band) = passed inside / simulated inside

with a Wilson interval on the scenarios inside. The share of parts a gate accepts comes from the
distribution itself, not from the sample. Two things limit the method, and both are reported: the
sample behind narrow gates is small, and gates chosen on a sample look better on that sample than
they are. ``verify`` therefore simulates fresh scenarios behind the gates.

**A gauge with an error.** What a gate sees is the reading, not the dimension. With a normal error
of standard deviation ``U / 2`` (``U`` is the expanded uncertainty for a coverage factor of 2, as a
calibration certificate states it) a part of size ``x`` is accepted with a probability ``w(x)``
between 0 and 1. The stored scenarios then count with that weight,

    P(pass | accepted) = sum(w_i passed_i) / sum(w_i)

and the interval is that of ``(sum w)^2 / sum w^2`` scenarios, the effective number (Kish 1965).
Without an error every weight is 0 or 1 and this is the count above.

**Matched parts** (selective assembly). Two parts are measured, sorted into classes of equal size
and mated class by class, so that a large shaft meets a large bore. Among independent scenarios,
those whose two dimensions fall into classes that belong together are draws from that production:
the classes hold equal shares, so every pair of classes is as frequent there as here. No part is
refused, but only one scenario in ``classes`` speaks for it.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy.special import ndtr

from motionproof.core.schema import Distribution, MechanicalModelSpec
from motionproof.experiments.runner import (
    Experiment,
    ExperimentError,
    evaluate_scenario,
)
from motionproof.statistics.robustness import wilson_interval
from motionproof.tolerances import distributions as D
from motionproof.tolerances.sampling import VariableSpace

MIN_INSIDE = 10     # fewer scenarios behind the gates say next to nothing
PLAN = 20_000       # quantiles over which the share of accepted parts is averaged
MAX_DRAWS = 200_000  # rows drawn at most to fill a verification run


def _clean(values: Sequence[float | None]) -> list[float | None]:
    """Eight significant digits, and nothing where a number is missing or infinite."""
    return [None if v is None or not math.isfinite(v) else float(f"{v:.8g}") for v in values]


def columns(exp: Experiment, metrics: list[str] | None = None, values: bool = False
            ) -> dict[str, Any]:
    """Stored results as columns. ``metrics`` defaults to those the requirements judge."""
    rows = exp.results()
    wanted = metrics or list(dict.fromkeys(c.metric for c in exp.config.constraints))
    out: dict[str, Any] = {
        "ids": [r["id"] for r in rows],
        "valid": [bool(r["valid"]) for r in rows],
        "passed": [bool(r["passed"]) for r in rows],
        # an assembly that cannot be put together fails without missing any limit
        "assembles": [not any(f["severity"] == "assembly_violation" for f in r["failures"])
                      for r in rows],
        "categories": [sorted({f["category"] for f in r["failures"]}) for r in rows],
        "constraints": [c.model_dump() for c in exp.config.constraints],
        "metrics": {m: _clean([r["metrics"].get(m) if r["valid"] else None for r in rows])
                    for m in wanted},
        "independent": bool(exp.manifest["design"]["independent"]),
        "sampling": exp.config.sampling.method,
        "total": exp.total,
    }
    if values:
        design = np.array([exp.manifest["design"]["values"][r["index"]] for r in rows])
        pinned = exp.config.fixed  # drawn all the same, but every assembly was built with this
        out["values"] = {n: [pinned[n]] * len(rows) if n in pinned else
                         _clean(design[:, i].tolist()) if len(rows) else []
                         for i, n in enumerate(exp.names)}
    return out


# ---------------------------------------------------------------- inspection gates

class Gate(BaseModel):
    """Accept a part only when this dimension lies between ``low`` and ``high``; one may be open."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tolerance: str
    low: float | None = None
    high: float | None = None
    uncertainty: float = Field(default=0.0, ge=0, description="expanded uncertainty of the gauge "
                               "(coverage factor 2), in the unit of the tolerance")

    @model_validator(mode="after")
    def _order(self) -> Gate:
        if self.low is None and self.high is None:
            raise ValueError(f"the gate on {self.tolerance!r} needs a lower or an upper bound")
        if self.low is not None and self.high is not None and self.low >= self.high:
            raise ValueError(f"the gate on {self.tolerance!r}: low must be below high")
        return self


class Match(BaseModel):
    """Sort the parts by two dimensions into classes of equal size and mate class by class:
    small with small, or, ``opposed``, small with large."""

    model_config = ConfigDict(extra="forbid")
    tolerances: tuple[str, str]
    classes: int = Field(default=3, ge=2, le=10)
    opposed: bool = False

    @model_validator(mode="after")
    def _two(self) -> Match:
        if self.tolerances[0] == self.tolerances[1]:
            raise ValueError("matching needs two different dimensions")
        return self


def _seen(gate: Gate, x: NDArray[np.float64]) -> NDArray[np.float64]:
    """The probability that the gate accepts a part of this size."""
    low = -math.inf if gate.low is None else gate.low
    high = math.inf if gate.high is None else gate.high
    if gate.uncertainty == 0:
        return ((x >= low) & (x <= high)).astype(float)
    s = gate.uncertainty / 2
    out: NDArray[np.float64] = ndtr((high - x) / s) - ndtr((low - x) / s)
    return out


def _class(dist: Distribution, x: NDArray[np.float64], classes: int) -> NDArray[np.int64]:
    edges = D.ppf(dist, np.arange(1, classes) / classes)
    return np.asarray(np.searchsorted(edges, x, side="right"), dtype=np.int64)


def _equal_classes(dist: Distribution, classes: int) -> bool:
    """Whether this many classes of equal size exist: not for a handful of discrete values."""
    at = _class(dist, D.ppf(dist, (np.arange(PLAN) + 0.5) / PLAN), classes)
    share = np.bincount(at, minlength=classes) / PLAN
    return float(np.abs(share * classes - 1).max()) <= 0.05


def _mated(match: Match, spec: MechanicalModelSpec, names: list[str],
           design: NDArray[np.float64]) -> NDArray[np.bool_]:
    """The rows whose two parts would have been put together."""
    a, b = (_class(spec.tolerance(t).distribution, design[:, names.index(t)], match.classes)
            for t in match.tolerances)
    return np.asarray(a == (match.classes - 1 - b if match.opposed else b))


def _weights(gates: list[Gate], matches: list[Match], spec: MechanicalModelSpec, names: list[str],
             design: NDArray[np.float64]) -> NDArray[np.float64]:
    w = np.ones(len(design))
    for g in gates:
        w *= _seen(g, design[:, names.index(g.tolerance)])
    for m in matches:
        w *= _mated(m, spec, names, design)
    return w


def _check(gates: list[Gate], matches: list[Match], spec: MechanicalModelSpec,
           fixed: dict[str, float]) -> list[str]:
    """Refuse gates on something that is not a part's dimension; name what to keep in mind."""
    known = {t.id for t in spec.tolerances}
    names = [g.tolerance for g in gates]
    paired = [t for m in matches for t in m.tolerances]
    for n in paired:
        if n not in known:
            raise ExperimentError(f"{n!r} is not a tolerance of this model, so no part can be "
                                  "sorted by it")
        if n in fixed:
            raise ExperimentError(f"{n!r} is held at one value in this experiment")
    if len(set(paired)) != len(paired):
        raise ExperimentError("a dimension can be matched with one other only")
    if set(paired) & set(names):
        raise ExperimentError("a dimension is either gated or matched, not both: the classes hold "
                              "equal shares of all parts, not of those a gate accepts")
    for m in matches:
        for t in m.tolerances:
            if not _equal_classes(spec.tolerance(t).distribution, m.classes):
                raise ExperimentError(f"{t!r} takes too few different values to be sorted into "
                                      f"{m.classes} classes of equal size")
    for n in names:
        if n not in known:
            raise ExperimentError(f"{n!r} is not a tolerance of this model, so no part can be "
                                  "sorted by it")
        if n in fixed:
            raise ExperimentError(f"{n!r} is held at one value in this experiment")
    if len(set(names)) != len(names):
        raise ExperimentError("one gate per tolerance: join the bands of the same dimension")
    notes = []
    for c in spec.correlations:
        a, b = c.parameters
        if (a in names) != (b in names):
            gated, other = (a, b) if a in names else (b, a)
            notes.append(f"{other} is correlated with {gated}: the parts are taken to stay "
                         f"together, so the gate on {gated} also shifts {other}")
        if {a, b} & set(paired):
            notes.append(f"{a} is correlated with {b}: matching assumes that parts are drawn "
                         "independently, so this estimate is rough")
    return notes


def _accepted(gate: Gate, spec: MechanicalModelSpec) -> float:
    dist = spec.tolerance(gate.tolerance).distribution
    if gate.uncertainty > 0:
        return float(_seen(gate, D.ppf(dist, (np.arange(PLAN) + 0.5) / PLAN)).mean())
    low = -math.inf if gate.low is None else gate.low
    high = math.inf if gate.high is None else gate.high
    lo, hi = D.bounds(dist)
    # fraction_outside compares with a tolerance relative to the limits, which must be finite
    return 1.0 - D.fraction_outside(dist, max(low, lo - 10 * abs(hi - lo) - 1),
                                    min(high, hi + 10 * abs(hi - lo) + 1))


def _mistakes(gate: Gate, spec: MechanicalModelSpec) -> dict[str, float]:
    """Of all parts: the share accepted although outside the band, and refused although inside."""
    x = D.ppf(spec.tolerance(gate.tolerance).distribution, (np.arange(PLAN) + 0.5) / PLAN)
    seen, inside = _seen(gate, x), _seen(gate.model_copy(update={"uncertainty": 0.0}), x)
    return {"wrongly_accepted": float((seen * (1 - inside)).mean()),
            "wrongly_refused": float(((1 - seen) * inside).mean())}


def behind_gates(exp: Experiment, gates: list[Gate], matches: list[Match] | None = None,
                 confidence: float = 0.95) -> dict[str, Any]:
    """Pass rate of the assemblies built only from parts the gates accept, from stored results."""
    if not exp.manifest["design"]["independent"]:
        raise ExperimentError(
            f"{exp.config.sampling.method} rows are not independent draws, so a part of them is "
            "not a sample of the sorted population; use a Monte Carlo experiment")
    spec = MechanicalModelSpec.model_validate(exp.manifest["model"]["spec"])
    matches = matches or []
    notes = _check(gates, matches, spec, exp.config.fixed)
    rows = [r for r in exp.results() if r["valid"]]
    if not rows:
        raise ExperimentError("the experiment has no valid results yet")
    design = np.array([exp.manifest["design"]["values"][r["index"]] for r in rows])
    passed = np.array([bool(r["passed"]) for r in rows])
    w = _weights(gates, matches, spec, exp.names, design)
    if len(w) and w.max() < 1e-12:
        w[:] = 0.0  # a band so far from all parts that only the tail of the gauge error meets it
    total = float(w.sum())
    # the number of scenarios that carry the answer; without a gauge error those inside the bands
    effective = total**2 / float((w**2).sum()) if total > 0 else 0.0
    share = float(w[passed].sum()) / total if total > 0 else None
    n = round(effective)
    if n < MIN_INSIDE:
        notes.append(f"only {n} of {len(rows)} scenarios lie behind the gates; verify with fresh "
                     "ones before relying on this")
    shares = {g.tolerance: _accepted(g, spec) for g in gates}
    before = wilson_interval(int(passed.sum()), len(rows), confidence)
    return {
        "gates": [g.model_dump() | {"accepted": shares[g.tolerance],
                                    "unit": spec.tolerance(g.tolerance).unit}
                  | (_mistakes(g, spec) if g.uncertainty > 0 else {}) for g in gates],
        "matches": [m.model_dump(mode="json") | {"edges": {
            t: D.ppf(spec.tolerance(t).distribution, np.arange(1, m.classes) / m.classes).tolist()
            for t in m.tolerances}} for m in matches],
        "scenarios": n, "of": len(rows), "passed": 0 if share is None else round(share * n),
        "pass_fraction": share,
        "interval": None if share is None else
        list(wilson_interval(share * effective, effective, confidence)),
        "without": {"scenarios": len(rows), "passed": int(passed.sum()),
                    "pass_fraction": float(passed.mean()), "interval": list(before)},
        "confidence": confidence,
        "notes": notes,
        "method": "stored Monte Carlo scenarios, each with the probability that its parts are "
                  "accepted and mated; Wilson interval",
    }


def _best_band(dist: Distribution, x: NDArray[np.float64], passed: NDArray[np.bool_],
               accept: float) -> tuple[float, float]:
    """Of the bands that hold ``accept`` of the distribution, the one in which most pass."""
    starts = np.linspace(0.0, 1.0 - accept, 41)
    lows, highs = D.ppf(dist, starts), D.ppf(dist, starts + accept)
    lows[0], highs[-1] = -math.inf, math.inf  # the first and the last band are open at the end
    best, share = (-math.inf, math.inf), -1.0
    for low, high in zip(lows, highs, strict=True):
        inside = (x >= low) & (x <= high)
        if inside.any() and float(passed[inside].mean()) > share:
            best, share = (float(low), float(high)), float(passed[inside].mean())
    return best


def suggest(exp: Experiment, accept: float = 0.8, top: int = 8, confidence: float = 0.95
            ) -> dict[str, Any]:
    """The dimension whose inspection helps most when ``accept`` of the parts may be used.

    Every band holds that share of the distribution of its dimension. It is chosen on every second
    scenario and judged on the others, so that its gain is not flattered by the choice.
    """
    if not 0 < accept < 1:
        raise ExperimentError("the share of accepted parts must lie between 0 and 1")
    if not exp.manifest["design"]["independent"]:
        raise ExperimentError(f"{exp.config.sampling.method} rows are not independent draws; use a "
                              "Monte Carlo experiment")
    spec = MechanicalModelSpec.model_validate(exp.manifest["model"]["spec"])
    rows = [r for r in exp.results() if r["valid"]]
    if len(rows) < 4 * MIN_INSIDE:
        raise ExperimentError(f"{len(rows)} valid scenarios are too few to choose a gate; "
                              f"run at least {4 * MIN_INSIDE}")
    design = np.array([exp.manifest["design"]["values"][r["index"]] for r in rows])
    passed = np.array([bool(r["passed"]) for r in rows])
    choose, judge = np.arange(len(rows)) % 2 == 0, np.arange(len(rows)) % 2 == 1
    base = float(passed[judge].mean())
    out = []
    for t in spec.tolerances:
        if t.id in exp.config.fixed:
            continue
        x = design[:, exp.names.index(t.id)]
        if np.ptp(x) == 0:
            continue
        low, high = _best_band(t.distribution, x[choose], passed[choose], accept)
        lo, hi = D.bounds(t.distribution)
        gate = Gate(tolerance=t.id, low=None if low <= lo else low,
                    high=None if high >= hi else high) if low > lo or high < hi else None
        if gate is None:
            continue
        keep = judge & (_seen(gate, x) > 0)
        n, k = int(keep.sum()), int((passed & keep).sum())
        if n == 0:
            continue
        out.append(gate.model_dump() | {
            "unit": t.unit, "accepted": _accepted(gate, spec), "scenarios": n, "passed": k,
            "pass_fraction": k / n, "interval": list(wilson_interval(k, n, confidence)),
            "gain": k / n - base})
    out.sort(key=lambda g: -g["gain"])
    return {"accept": accept, "without": base, "judged_on": int(judge.sum()), "gates": out[:top],
            "method": "band chosen on every second scenario, judged on the others",
            "confidence": confidence}


def suggest_matches(exp: Experiment, classes: int = 3, top: int = 6, confidence: float = 0.95
                    ) -> dict[str, Any]:
    """The pairs of dimensions whose matching helps most.

    Whether equal or opposed classes belong together, and which pairs are worth a look, is found on
    every second scenario; the others judge. ``fit`` marks a shaft with its bore.
    """
    if not exp.manifest["design"]["independent"]:
        raise ExperimentError(f"{exp.config.sampling.method} rows are not independent draws; use a "
                              "Monte Carlo experiment")
    spec = MechanicalModelSpec.model_validate(exp.manifest["model"]["spec"])
    rows = [r for r in exp.results() if r["valid"]]
    if len(rows) < 4 * MIN_INSIDE * classes:
        raise ExperimentError(f"{len(rows)} valid scenarios are too few to choose a pair for "
                              f"{classes} classes; run at least {4 * MIN_INSIDE * classes}")
    design = np.array([exp.manifest["design"]["values"][r["index"]] for r in rows])
    passed = np.array([bool(r["passed"]) for r in rows])
    choose = np.arange(len(rows)) % 2 == 0
    judge = ~choose
    base = float(passed[judge].mean())
    ids, sorted_into = [], []
    for t in spec.tolerances:
        if t.id in exp.config.fixed or not _equal_classes(t.distribution, classes):
            continue
        ids.append(t.id)
        sorted_into.append(_class(t.distribution, design[:, exp.names.index(t.id)], classes))
    fits = {frozenset((f.shaft, f.bore)) for f in spec.fits}
    found = []
    for i, a in enumerate(ids):
        for j in range(i + 1, len(ids)):
            best: tuple[float, bool, NDArray[np.bool_]] | None = None
            for opposed in (False, True):
                other = classes - 1 - sorted_into[j] if opposed else sorted_into[j]
                mated = sorted_into[i] == other
                if (n := int((mated & choose).sum())) >= MIN_INSIDE:
                    gain = float(passed[mated & choose].mean()) - base
                    # by how many standard errors it helps: a small lucky group does not win
                    z = gain * math.sqrt(n)
                    if best is None or z > best[0]:
                        best = z, opposed, mated
            if best is not None and best[0] > 0:
                found.append((best[0], a, ids[j], best[1], best[2]))
    found.sort(key=lambda f: -f[0])
    out: list[dict[str, Any]] = []
    for _, a, b, opposed, mated in found[:top]:
        n, k = int((mated & judge).sum()), int((passed & mated & judge).sum())
        if n:
            out.append({"tolerances": [a, b], "classes": classes, "opposed": opposed,
                        "fit": frozenset((a, b)) in fits, "scenarios": n, "passed": k,
                        "pass_fraction": k / n, "gain": k / n - base,
                        "interval": list(wilson_interval(k, n, confidence))})
    out.sort(key=lambda g: -float(g["gain"]))
    return {"classes": classes, "without": base, "judged_on": int(judge.sum()), "matches": out,
            "tried": len(ids) * (len(ids) - 1) // 2, "confidence": confidence,
            "method": "pairs and their order chosen on every second scenario, judged on the others"}


def verify(exp: Experiment, gates: list[Gate], samples: int = 100, seed: int = 0,
           matches: list[Match] | None = None, confidence: float = 0.95,
           progress: Callable[[dict[str, Any]], None] | None = None,
           cancel: threading.Event | None = None) -> dict[str, Any]:
    """Simulate ``samples`` fresh assemblies built only from parts that the gates accept."""
    model = exp.model()
    cfg = exp.config
    matches = matches or []
    notes = _check(gates, matches, model.spec, cfg.fixed)
    # chance decides only where a gauge has an error, so that runs without one stay what they were
    unsure = any(g.uncertainty > 0 for g in gates)
    space = VariableSpace.from_model(model.spec, cfg.operating)
    # another stream than the experiment's own, whatever seed it was run with
    rng = np.random.default_rng([seed, 0x6A7E, cfg.sampling.seed])
    rows: list[NDArray[np.float64]] = []
    drawn = 0
    while len(rows) < samples:
        if drawn >= MAX_DRAWS:
            raise ExperimentError(f"the gates let only {len(rows)} of {drawn} assemblies through; "
                                  "widen them")
        block = space.transform(rng.random((min(4096, MAX_DRAWS - drawn), space.dim)))
        drawn += len(block)
        w = _weights(gates, matches, model.spec, space.names, block)
        rows.extend(block[rng.random(len(w)) < w if unsure else w > 0][:samples - len(rows)])
    k = n = invalid = 0
    status = "completed"
    for i, row in enumerate(rows):
        if cancel is not None and cancel.is_set():
            status = "cancelled"
            break
        res = evaluate_scenario(model, cfg, dict(zip(space.names, row.tolist(), strict=True)))
        if res["valid"]:
            n, k = n + 1, k + int(res["passed"])
        else:
            invalid += 1
        if progress is not None:
            progress({"done": i + 1, "total": samples, "passed": k, "failed": n - k})
    return {"status": status, "gates": [g.model_dump() for g in gates],
            "matches": [m.model_dump(mode="json") for m in matches], "scenarios": n, "passed": k,
            "invalid": invalid, "pass_fraction": k / n if n else None,
            "interval": list(wilson_interval(k, n, confidence)) if n else None,
            "confidence": confidence, "seed": seed, "notes": notes,
            "method": "fresh Monte Carlo scenarios of accepted and mated parts; "
                      "Wilson interval"}
