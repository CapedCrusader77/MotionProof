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
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, model_validator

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
        out["values"] = {n: _clean(design[:, i].tolist()) if len(rows) else []
                         for i, n in enumerate(exp.names)}
    return out


# ---------------------------------------------------------------- inspection gates

class Gate(BaseModel):
    """Accept a part only when this dimension lies between ``low`` and ``high``; one may be open."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    tolerance: str
    low: float | None = None
    high: float | None = None

    @model_validator(mode="after")
    def _order(self) -> Gate:
        if self.low is None and self.high is None:
            raise ValueError(f"the gate on {self.tolerance!r} needs a lower or an upper bound")
        if self.low is not None and self.high is not None and self.low >= self.high:
            raise ValueError(f"the gate on {self.tolerance!r}: low must be below high")
        return self


def _inside(gates: list[Gate], names: list[str], design: NDArray[np.float64]
            ) -> NDArray[np.bool_]:
    keep = np.ones(len(design), dtype=bool)
    for g in gates:
        x = design[:, names.index(g.tolerance)]
        if g.low is not None:
            keep &= x >= g.low
        if g.high is not None:
            keep &= x <= g.high
    return keep


def _check(gates: list[Gate], spec: MechanicalModelSpec, fixed: dict[str, float]) -> list[str]:
    """Refuse gates on something that is not a part's dimension; name what to keep in mind."""
    known = {t.id for t in spec.tolerances}
    names = [g.tolerance for g in gates]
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
    return notes


def _accepted(gate: Gate, spec: MechanicalModelSpec) -> float:
    dist = spec.tolerance(gate.tolerance).distribution
    low = -math.inf if gate.low is None else gate.low
    high = math.inf if gate.high is None else gate.high
    lo, hi = D.bounds(dist)
    # fraction_outside compares with a tolerance relative to the limits, which must be finite
    return 1.0 - D.fraction_outside(dist, max(low, lo - 10 * abs(hi - lo) - 1),
                                    min(high, hi + 10 * abs(hi - lo) + 1))


def behind_gates(exp: Experiment, gates: list[Gate], confidence: float = 0.95) -> dict[str, Any]:
    """Pass rate of the assemblies built only from parts the gates accept, from stored results."""
    if not exp.manifest["design"]["independent"]:
        raise ExperimentError(
            f"{exp.config.sampling.method} rows are not independent draws, so a part of them is "
            "not a sample of the sorted population; use a Monte Carlo experiment")
    spec = MechanicalModelSpec.model_validate(exp.manifest["model"]["spec"])
    notes = _check(gates, spec, exp.config.fixed)
    rows = [r for r in exp.results() if r["valid"]]
    if not rows:
        raise ExperimentError("the experiment has no valid results yet")
    design = np.array([exp.manifest["design"]["values"][r["index"]] for r in rows])
    passed = np.array([bool(r["passed"]) for r in rows])
    keep = _inside(gates, exp.names, design)
    n, k = int(keep.sum()), int((passed & keep).sum())
    if n < MIN_INSIDE:
        notes.append(f"only {n} of {len(rows)} scenarios lie behind the gates; verify with fresh "
                     "ones before relying on this")
    shares = {g.tolerance: _accepted(g, spec) for g in gates}
    before = wilson_interval(int(passed.sum()), len(rows), confidence)
    return {
        "gates": [g.model_dump() | {"accepted": shares[g.tolerance],
                                    "unit": spec.tolerance(g.tolerance).unit} for g in gates],
        "scenarios": n, "of": len(rows), "passed": k,
        "pass_fraction": k / n if n else None,
        "interval": list(wilson_interval(k, n, confidence)) if n else None,
        "without": {"scenarios": len(rows), "passed": int(passed.sum()),
                    "pass_fraction": float(passed.mean()), "interval": list(before)},
        "confidence": confidence,
        "notes": notes,
        "method": "stored Monte Carlo scenarios whose gated dimensions lie inside the bands; "
                  "Wilson interval",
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
        keep = judge & _inside([gate], exp.names, design)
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


def verify(exp: Experiment, gates: list[Gate], samples: int = 100, seed: int = 0,
           confidence: float = 0.95, progress: Callable[[dict[str, Any]], None] | None = None,
           cancel: threading.Event | None = None) -> dict[str, Any]:
    """Simulate ``samples`` fresh assemblies built only from parts that the gates accept."""
    model = exp.model()
    cfg = exp.config
    notes = _check(gates, model.spec, cfg.fixed)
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
        rows.extend(block[_inside(gates, space.names, block)][:samples - len(rows)])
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
    return {"status": status, "gates": [g.model_dump() for g in gates], "scenarios": n, "passed": k,
            "invalid": invalid, "pass_fraction": k / n if n else None,
            "interval": list(wilson_interval(k, n, confidence)) if n else None,
            "confidence": confidence, "seed": seed, "notes": notes,
            "method": "fresh Monte Carlo scenarios whose gated dimensions lie inside the bands; "
                      "Wilson interval"}
