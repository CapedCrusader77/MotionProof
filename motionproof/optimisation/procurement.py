"""Parts choice: which combination of catalogue options is the cheapest that still meets a
motion target in simulation?

An options file lists, per slot (for example ``bearings`` and ``gearbox``), the parts that can
be bought: each with a cost per assembly, the tolerance spreads it implies (``scales``, as in
tolerance allocation: < 1 is tighter) and, optionally, a supplier's batch measurements (CSV,
see ``manufacturing.measurements``) that replace the assumed distributions.

Every affordable combination is simulated on the same seeded scenarios (common random
numbers: each scenario uses the same uniform draws, mapped through each option's
distributions), and gets a verdict from the Wilson interval of its pass rate on the target:

Options change tolerances by ``scales`` (narrower or wider about the same centre) or by
``distributions`` (what the part actually delivers, for example a smaller clearance class),
and the drive train by ``drives`` (an output encoder, a stronger motor, a stepper instead of a
servo), so parts of different kinds compete on the same scenarios.

* QUALIFIES: the lower bound is at least the target pass rate;
* FAILS: the upper bound is below it;
* UNDECIDED: the interval straddles it; more scenarios are needed before deciding.

The recommendation is the cheapest QUALIFIES combination within budget. When there is none,
the result says so; it never falls back to the best of the rest. Simulations that do not
complete count as failures. Costs are whatever the file gives: ``costs_are_synthetic`` must be
stated so reports can label them.
"""

from __future__ import annotations

import hashlib
import itertools
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

import motionproof
from motionproof.core.schema import MechanicalModelSpec
from motionproof.experiments.runner import ExperimentConfig, evaluate_scenario
from motionproof.manufacturing import measurements
from motionproof.model import MechanicalModel
from motionproof.optimisation.allocation import scaled_spec
from motionproof.statistics.robustness import wilson_interval
from motionproof.tolerances.sampling import VariableSpace

Verdict = Literal["QUALIFIES", "FAILS", "UNDECIDED", "OVER BUDGET"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PartOption(_M):
    name: str
    cost: float = Field(ge=0, description="cost per assembly for this part choice")
    scales: dict[str, float] = Field(default_factory=dict)
    distributions: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="tolerance id -> distribution this part delivers "
        "(replaces the model's; for a grade that shifts values, not only narrows them)")
    measurements: str | None = Field(None, description="CSV of a supplier batch; relative "
                                     "paths are taken from the options file's folder")
    drives: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="joint -> drive fields this part changes, merged "
        "into the model's drive (for example an output encoder: "
        "{shoulder: {controller: {feedback: output}}} or another motor)")
    note: str = ""

    @model_validator(mode="after")
    def _positive(self) -> PartOption:
        bad = [k for k, v in self.scales.items() if v <= 0]
        if bad:
            raise ValueError(f"{self.name}: scales must be > 0 ({', '.join(bad)})")
        return self


class Target(_M):
    constraint: str = Field("bidirectional_positioning",
                            description="constraint of the experiment, or 'all'")
    min_pass: float = Field(0.95, gt=0, lt=1)
    confidence: float = Field(0.95, gt=0.5, lt=1)


class ProcurementConfig(_M):
    name: str
    costs_are_synthetic: bool
    currency: str = "cost units"
    budget: float | None = Field(None, ge=0, description="maximum cost per assembly")
    target: Target = Field(default_factory=lambda: Target.model_validate({}))
    samples: int = Field(200, ge=10, le=100000)
    seed: int = 0
    slots: dict[str, list[PartOption]]

    @model_validator(mode="after")
    def _slots(self) -> ProcurementConfig:
        if not self.slots or any(not v for v in self.slots.values()):
            raise ValueError("every slot needs at least one option")
        for slot, opts in self.slots.items():
            names = [o.name for o in opts]
            if len(set(names)) != len(names):
                raise ValueError(f"slot {slot!r}: option names must be unique")
        return self


def combinations(cfg: ProcurementConfig) -> list[dict[str, PartOption]]:
    slots = list(cfg.slots)
    return [dict(zip(slots, c, strict=True))
            for c in itertools.product(*(cfg.slots[s] for s in slots))]


def combo_spec(spec: MechanicalModelSpec, combo: dict[str, PartOption],
               base: Path) -> MechanicalModelSpec:
    """The model as built from these parts: spreads scaled first, then any measured batch
    replaces the distributions of the tolerances it measured."""
    scales: dict[str, float] = {}
    for slot, opt in combo.items():
        for tid, k in opt.scales.items():
            spec.tolerance(tid)  # unknown tolerance ids fail here
            if tid in scales:
                raise ValueError(f"tolerance {tid!r} is scaled by more than one slot "
                                 f"(second: {slot}/{opt.name})")
            scales[tid] = k
    out = scaled_spec(spec, scales) if scales else spec
    dists: dict[str, dict[str, Any]] = {}
    for slot, opt in combo.items():
        for tid, d in opt.distributions.items():
            spec.tolerance(tid)
            if tid in scales or tid in dists:
                raise ValueError(f"tolerance {tid!r} is set by more than one option "
                                 f"(second: {slot}/{opt.name})")
            dists[tid] = d
    if dists:
        data = out.model_dump(mode="json", by_alias=True)
        for t in data["tolerances"]:
            if t["id"] in dists:
                t["distribution"] = dists[t["id"]]
        out = MechanicalModelSpec.model_validate(data)
    for opt in combo.values():
        if opt.measurements:
            rows = measurements.load(base / opt.measurements, out)
            out = measurements.apply(out, rows, source=f"{opt.name} batch ({opt.measurements})")
    patches = [(slot, opt) for slot, opt in combo.items() if opt.drives]
    if patches:
        data = out.model_dump(mode="json", by_alias=True)
        owner: dict[tuple[str, ...], str] = {}
        for slot, opt in patches:
            for joint, patch in opt.drives.items():
                if joint not in data["drives"]:
                    raise ValueError(f"{slot}/{opt.name}: joint {joint!r} has no drive")
                for path in _leaves(patch, (joint,)):
                    if path in owner:
                        raise ValueError(f"drive field {'.'.join(path)} is set by more than "
                                         f"one option ({owner[path]} and {slot}/{opt.name})")
                    owner[path] = f"{slot}/{opt.name}"
                merge_patch(data["drives"][joint], patch)
        out = MechanicalModelSpec.model_validate(data)
    return out


def _leaves(d: dict[str, Any], prefix: tuple[str, ...]) -> list[tuple[str, ...]]:
    out: list[tuple[str, ...]] = []
    for k, v in d.items():
        out += _leaves(v, (*prefix, k)) if isinstance(v, dict) else [(*prefix, k)]
    return out


def merge_patch(base: dict[str, Any], patch: dict[str, Any]) -> None:
    """Merge ``patch`` into ``base`` in place: nested dicts merge, other values replace."""
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            merge_patch(base[k], v)
        else:
            base[k] = v


def _passed(res: dict[str, Any], constraint: str) -> bool:
    if not res["valid"]:
        return False                       # an incomplete simulation is not a pass
    if constraint == "all":
        return bool(res["passed"])
    return bool(res["constraints"][constraint]["passed"])


def evaluate_combo(spec: MechanicalModelSpec, directory: Path, experiment: ExperimentConfig,
                   target: Target, samples: int, seed: int) -> dict[str, Any]:
    model = MechanicalModel(spec, directory)
    space = VariableSpace.from_model(model.spec, experiment.operating)
    design = space.design("monte_carlo", samples, seed)
    metric = next((c.metric for c in experiment.constraints if c.name == target.constraint),
                  None)
    passes, invalid, values = 0, 0, []
    per_constraint = {c.name: 0 for c in experiment.constraints}
    for row in design.values:
        res = evaluate_scenario(model, experiment, dict(zip(space.names, row.tolist(),
                                                            strict=True)))
        passes += _passed(res, target.constraint)
        if not res["valid"]:
            invalid += 1
            continue
        for name, chk in res["constraints"].items():
            per_constraint[name] += chk["passed"]
        if metric is not None:
            values.append(res["metrics"][metric])
    lo, hi = wilson_interval(passes, samples, target.confidence)
    verdict: Verdict = ("QUALIFIES" if lo >= target.min_pass
                        else "FAILS" if hi < target.min_pass else "UNDECIDED")
    out: dict[str, Any] = {
        "verdict": verdict, "scenarios": samples, "passed": passes, "invalid": invalid,
        "pass_rate": passes / samples, "interval": [lo, hi],
        "constraint_pass_rate": {k: v / samples for k, v in per_constraint.items()}}
    if values:
        out["metric"] = {"name": metric, "mean": float(np.mean(values)),
                         "p95": float(np.quantile(values, 0.95)),
                         "max": float(np.max(values))}
    return out


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(cfg: ProcurementConfig, model: MechanicalModel, experiment: ExperimentConfig,
        base: Path, workers: int = 1,
        progress: Callable[[str], None] | None = None,  # called as each combination ends
        cancel: threading.Event | None = None) -> dict[str, Any]:
    """Evaluate every combination; returns the full, reproducible record (``status``
    ``cancelled`` and no decision if ``cancel`` is set before the last combination)."""
    if cfg.target.constraint != "all" and cfg.target.constraint not in {
            c.name for c in experiment.constraints}:
        raise ValueError(f"target constraint {cfg.target.constraint!r} is not a constraint "
                         "of the experiment")
    combos = combinations(cfg)
    rows: list[dict[str, Any]] = []
    jobs: list[tuple[int, MechanicalModelSpec]] = []
    for i, combo in enumerate(combos):
        cost = float(sum(o.cost for o in combo.values()))
        row: dict[str, Any] = {"parts": {s: o.name for s, o in combo.items()}, "cost": cost}
        if cfg.budget is not None and cost > cfg.budget:
            row |= {"verdict": "OVER BUDGET", "note": "not simulated"}
        else:
            jobs.append((i, combo_spec(model.spec, combo, base)))
        rows.append(row)
    args = [(spec, model.directory, experiment, cfg.target, cfg.samples, cfg.seed)
            for _, spec in jobs]
    cancelled = {"name": cfg.name, "status": "cancelled", "recommended": None,
                 "decision": "Cancelled before every option was simulated."}
    results: list[dict[str, Any]] = []
    if workers > 1 and len(args) > 1:
        from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

        with ProcessPoolExecutor(min(workers, len(args))) as ex:
            futures = [ex.submit(evaluate_combo, *a) for a in args]
            pending = set(futures)
            while pending:
                finished, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
                if cancel is not None and cancel.is_set():
                    for f in pending:
                        f.cancel()
                    return cancelled
                for f in finished:
                    if progress:
                        progress(" + ".join(rows[jobs[futures.index(f)][0]]["parts"].values()))
            results = [f.result() for f in futures]
    else:
        for (i, _), a in zip(jobs, args, strict=True):
            if cancel is not None and cancel.is_set():
                return cancelled
            results.append(evaluate_combo(*a))
            if progress:
                progress(" + ".join(rows[i]["parts"].values()))
    for (i, _), r in zip(jobs, results, strict=True):
        rows[i] |= r
    ok = [r for r in rows if r["verdict"] == "QUALIFIES"]
    best = min(ok, key=lambda r: (r["cost"], -r["interval"][0])) if ok else None
    undecided = [r for r in rows if r["verdict"] == "UNDECIDED"]
    if best:
        decision = (f"Cheapest option that meets the target in simulation: "
                    f"{' + '.join(best['parts'].values())} at {best['cost']:g} "
                    f"{cfg.currency} per assembly.")
    else:
        decision = "No option meets the target in simulation."
        if undecided:
            decision += (f" {len(undecided)} option(s) are undecided: rerun with more "
                         "scenarios before choosing.")
    files = {o.measurements: _sha(base / o.measurements)
             for opts in cfg.slots.values() for o in opts if o.measurements}
    return {
        "name": cfg.name, "status": "completed", "decision": decision,
        "recommended": best["parts"] if best else None,
        "target": cfg.target.model_dump(), "budget": cfg.budget, "currency": cfg.currency,
        "costs_are_synthetic": cfg.costs_are_synthetic,
        "options": rows, "slot_effects": slot_effects(cfg, rows),
        "config": cfg.model_dump(mode="json"),
        "reproduce": {"motionproof": motionproof.__version__, "seed": cfg.seed,
                      "scenarios": cfg.samples, "model": model.spec.name,
                      "model_sha256": hashlib.sha256(model.spec.model_dump_json().encode())
                      .hexdigest(), "measurement_files_sha256": files,
                      "experiment": experiment.model_dump(mode="json")},
        "method": ("Monte Carlo with common random numbers across options; Wilson "
                   f"{cfg.target.confidence:.0%} interval on the target pass rate; incomplete "
                   "simulations count as failures; simulation results, not hardware tests"),
    }


def slot_effects(cfg: ProcurementConfig, rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per slot, the mean pass rate of each option over the choices of the other slots for
    which every option of this slot was simulated (a paired comparison: options over budget
    with some partners do not bias the others)."""
    out: dict[str, Any] = {}
    for slot, opts in cfg.slots.items():
        ctx: dict[tuple[tuple[str, str], ...], dict[str, float]] = {}
        for x in rows:
            if "pass_rate" in x:
                key = tuple(sorted((s, n) for s, n in x["parts"].items() if s != slot))
                ctx.setdefault(key, {})[x["parts"][slot]] = x["pass_rate"]
        full = [c for c in ctx.values() if len(c) == len(opts)]
        eff = {o.name: float(np.mean([c[o.name] for c in full])) if full else None
               for o in opts}
        vals = [v for v in eff.values() if v is not None]
        out[slot] = {"mean_pass_rate": eff, "compared_over": len(full),
                     "spread": float(max(vals) - min(vals)) if len(vals) > 1 else 0.0}
    return out


__all__ = ["PartOption", "ProcurementConfig", "Target", "combinations", "combo_spec",
           "evaluate_combo", "run", "slot_effects"]
