"""Which physics makes the error: an error budget by mechanism.

Sensitivity ranks the *dimensions* of a machine. This module asks for the *mechanisms* behind
them: is it the dead band of the gears, the windup of the gearbox, friction, a joint axis that
lies elsewhere, or the lead of a screw? The answer decides between a preloaded gear pair, a
stiffer gearbox, a better bearing seat and an encoder on the output.

Every mechanism of the drive-train model can be taken out of a machine while all else stays as it
is. Two numbers are given for each:

``without``  the same task without it, and with all others: what is gained by curing it alone;
``alone``    the same task with it alone in an otherwise ideal drive train.

They agree where mechanisms add up, and differ where they act together: friction needs the spring
of the gearbox to turn into lost motion. So the shares of a budget need not add up to the whole,
and no rest is spread over them. ``ideal`` is what stays when all of them are taken out: the
tracking error of the controller and the limits of the motor.

All but one can be taken out exactly. Windup cannot: the gearbox is made ``RIGID`` times as stiff,
and a tenth of the windup is left. A much stiffer one is no cure to compare with. Its flanks hit
harder when the load changes sides (the peak torque grows with the root of the stiffness): at 100
times the stiffness, 23 of 34 assemblies of the reference design that met every requirement missed
the one on the motor torque, with their position errors unchanged.

**One run may say little.** Where gravity does not hold the gears on one side, as in an arm that
stands upright, the output stops somewhere in the dead band, and small things decide where: the
direction error of the reference design at 90 degrees lies between 0.2 and 2.4 mm for moves that
hardly differ, and below 0.05 mm at 75 degrees. Every case is therefore run at five paces, up to a
tenth slower and faster, and the budget gives the middle result with the range of all five.

``over_population`` asks the same of a finished experiment: how many of its assemblies would meet
the requirements without a mechanism. Each assembly is compared with itself, so the result rests on
those that change sides, and an exact sign test on them says whether the change may be chance.
"""

from __future__ import annotations

import copy
import math
import threading
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from typing import Any

from scipy.stats import binomtest

from motionproof.experiments.runner import (
    _WORKER,
    MIN_PARALLEL,
    Experiment,
    ExperimentConfig,
    _worker_init,
    default_workers,
    evaluate_scenario,
)
from motionproof.manufacturing.variants import JointVariant, Variant
from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import StaticHold, _Task
from motionproof.statistics.robustness import wilson_interval

RIGID = 10.0
PACES = (0.9, 0.95, 1.0, 1.05, 1.1)  # the time a move takes, as a multiple of the one asked for
Progress = Callable[[dict[str, Any]], None] | None
Measure = tuple[str, float, str]  # what it is, how much, unit
Range = dict[str, list[float]]  # the smallest and the greatest value of every metric


@dataclass(frozen=True)
class Mechanism:
    key: str
    title: str
    cure: str  # what an engineer does about it
    measures: Callable[[JointVariant], list[Measure]]  # how much of it a joint has
    ideal: Callable[[JointVariant], JointVariant]


def _angle(jv: JointVariant) -> str:
    return "m" if jv.slides else "rad"


def _torque(jv: JointVariant) -> str:
    return "N" if jv.slides else "N*m"


def _friction(jv: JointVariant) -> list[Measure]:
    out: list[Measure] = [
        ("friction", jv.friction, _torque(jv)),
        ("breakaway friction", jv.static_friction or 0.0, _torque(jv)),
        ("loss under load", 1.0 - jv.efficiency, ""),
        ("bearing friction arm", jv.bearing_friction_arm, "-" if jv.slides else "m"),
        ("viscous damping", jv.damping, "N*s/m" if jv.slides else "N*m*s/rad")]
    return [m for m in out if m[1] > 0.0]


def _axis(jv: JointVariant) -> list[Measure]:
    out: list[Measure] = [("tilt", math.hypot(jv.tilt_x, jv.tilt_y), "rad"),
                          ("offset", math.hypot(*jv.offset), "m"),
                          ("carriage tilt", abs(jv.carriage_tilt), "rad")]
    return [m for m in out if m[1] > 0.0]


def _transmission(jv: JointVariant) -> list[Measure]:
    out: list[Measure] = [("transmission error", sum(abs(a) for a, _, _ in jv.te), _angle(jv)),
                          ("lead error", abs(jv.lead_error), "m/m"),
                          ("periodic error", abs(jv.periodic_error), "m")]
    return [m for m in out if m[1] > 0.0]


MECHANISMS: tuple[Mechanism, ...] = (
    Mechanism("backlash", "Backlash", "preload the gears, or measure position at the output",
              lambda j: [("dead band", j.backlash, _angle(j))] if j.backlash > 0.0 else [],
              lambda j: replace(j, backlash=0.0)),
    Mechanism("windup", "Windup", "a stiffer gearbox or screw, or less load",
              lambda j: [("stiffness", j.stiffness, f"{_torque(j)}/{_angle(j)}")],
              lambda j: replace(j, stiffness=j.stiffness * RIGID)),
    Mechanism("friction", "Friction and losses", "other bearings, seals or lubrication",
              _friction,
              lambda j: replace(j, friction=0.0, static_friction=None, efficiency=1.0,
                                bearing_friction_arm=0.0, damping=0.0)),
    Mechanism("axis", "Position of the axis", "closer bearing seats and bores", _axis,
              lambda j: replace(j, tilt_x=0.0, tilt_y=0.0, offset=(0.0, 0.0, 0.0),
                                carriage_tilt=0.0)),
    Mechanism("transmission", "Error of the transmission",
              "a better gear or screw class, or a correction table", _transmission,
              lambda j: replace(j, te=[], lead_error=0.0, periodic_error=0.0)),
    Mechanism("zero", "Zero offset", "a homing run against a better reference",
              lambda j: [("offset", abs(j.zero_offset), _angle(j))] if j.zero_offset else [],
              lambda j: replace(j, zero_offset=0.0)),
)
BY_KEY = {m.key: m for m in MECHANISMS}
Part = tuple[str, str]  # (mechanism, joint)


def without(variant: Variant, parts: Iterable[Part]) -> Variant:
    """A copy of the variant with some mechanisms of some joints taken out."""
    out = copy.copy(variant)
    out.joints, out.axes = dict(variant.joints), dict(variant.axes)
    for key, joint in parts:
        if joint in out.joints:
            out.joints[joint] = BY_KEY[key].ideal(out.joints[joint])
        if key == "axis":
            out.axes.pop(joint, None)  # an axis that the features of the parts carry
    return out


def present(variant: Variant) -> dict[str, dict[str, list[Measure]]]:
    """How much of each mechanism each joint has; mechanisms that no joint has are left out."""
    out: dict[str, dict[str, list[Measure]]] = {}
    for m in MECHANISMS:
        of = {name: got for name, jv in variant.joints.items() if (got := m.measures(jv))}
        if m.key == "axis":
            for name, shift in variant.axes.items():
                offset, tilt = shift.size()
                if offset > 0.0 or tilt > 0.0:
                    of[name] = [*of.get(name, []), ("offset", offset, "m"), ("tilt", tilt, "rad")]
        if of:
            out[m.key] = of
    return out


def _described(found: dict[str, list[Measure]]) -> dict[str, list[dict[str, Any]]]:
    return {j: [{"name": n, "value": v, "unit": u} for n, v, u in ms] for j, ms in found.items()}


def paced(task: _Task) -> list[_Task]:
    """The task at every pace. Holding still and a stepped sine have none: just the task."""
    field = next((f for f in ("move_time", "duration") if f in type(task).model_fields
                  and not isinstance(task, StaticHold)), None)
    if field is None:
        return [task]
    return [task.model_copy(update={field: getattr(task, field) * p}) for p in PACES]


def error_budget(model: MechanicalModel, task: _Task, values: dict[str, float] | None = None,
                 progress: Progress = None, cancel: threading.Event | None = None
                 ) -> dict[str, Any]:
    """The budget of one machine: the nominal design, or the one with ``values``.

    Every result is the middle one of the runs at all ``PACES``; the entries named ``range`` hold
    the smallest and the greatest."""
    variant = model.variant(values or {})
    found = present(variant)
    every: list[Part] = [(k, j) for k, of in found.items() for j in of]
    joints = [j for j in variant.joints if any(j == part[1] for part in every)]
    several = len(joints) > 1
    notes: list[str] = []
    tasks = paced(task)
    total = len(tasks) * (2 + 2 * len(found) + (2 * len(joints) if several else 0))
    done = 0

    def run(parts: Iterable[Part], what: str) -> tuple[dict[str, float] | None, Range | None]:
        nonlocal done
        made, runs, failed = without(variant, parts), [], ""
        for t in tasks:
            if cancel is not None and cancel.is_set():
                return None, None
            res = model.engine.run(made, t)
            done += 1
            if progress is not None:
                progress({"done": done, "total": total})
            if res.valid:
                runs.append(res.metrics)
            failed = failed or ("" if res.valid else res.message)
        if failed:
            notes.append(f"{what} could not be simulated"
                         + (f" at {len(tasks) - len(runs)} of {len(tasks)} paces" if runs else "")
                         + f": {failed}")
        if not runs:
            return None, None
        names = [k for k in runs[0] if all(k in r for r in runs)]
        # with an even number of runs left, the lower of the two in the middle: a real result
        return ({k: sorted(r[k] for r in runs)[(len(runs) - 1) // 2] for k in names},
                {k: [min(r[k] for r in runs), max(r[k] for r in runs)] for k in names})

    def both(cured: Iterable[Part], name: str, left: Iterable[Part], other: str) -> dict[str, Any]:
        (lacking, a), (alone, b) = run(cured, name), run(left, other)
        return {"without": lacking, "alone": alone, "range": {"without": a, "alone": b}}

    full, full_range = run([], "the machine")
    if full is None:
        return {"status": "cancelled" if not notes else "invalid", "notes": notes}
    ideal, ideal_range = run(every, "the ideal machine")
    rows = [{
        "key": key, "title": BY_KEY[key].title, "cure": BY_KEY[key].cure,
        "joints": _described(of),
        **both([(key, j) for j in of], f"the machine without {BY_KEY[key].title.lower()}",
               [p for p in every if p[0] != key], f"{BY_KEY[key].title.lower()} alone"),
    } for key, of in found.items()]
    by_joint = [{
        "joint": j,
        **both([p for p in every if p[1] == j], f"the machine with an ideal {j}",
               [p for p in every if p[1] != j], f"{j} alone"),
    } for j in joints] if several else []
    return {
        "status": "cancelled" if cancel is not None and cancel.is_set() else "completed",
        "task": task.model_dump(mode="json"), "values": values or {},
        "metrics": full, "ideal": ideal, "mechanisms": rows, "joints": by_joint, "notes": notes,
        "range": {"metrics": full_range, "ideal": ideal_range}, "runs": len(tasks),
        "note": f"windup is not taken out but cut to a tenth, by a gearbox {RIGID:g} times as "
                "stiff; mechanisms act together, so the shares need not add up",
    }


Job = tuple[dict[str, float], str]  # (design row, mechanism to take out)


def _judge(model: MechanicalModel, config: ExperimentConfig, job: Job) -> dict[str, Any]:
    row, key = job
    return evaluate_scenario(model, config, row, adjust=lambda v: without(
        v, [(key, j) for j in {*v.joints, *v.axes}]))


def _worker_judge(job: Job) -> dict[str, Any]:
    return _judge(_WORKER["model"], _WORKER["config"], job)


def _judged(exp: Experiment, model: MechanicalModel, jobs: list[Job], workers: int,
            cancel: threading.Event | None) -> Iterator[dict[str, Any]]:
    """The jobs in order, in worker processes when there are enough of them; stops on cancel."""
    if workers <= 1 or len(jobs) < MIN_PARALLEL:
        for job in jobs:
            if cancel is not None and cancel.is_set():
                return
            yield _judge(model, exp.config, job)
        return
    snap = exp.manifest["model"]
    with ProcessPoolExecutor(max_workers=workers, initializer=_worker_init,
                             initargs=(snap["spec"], snap["directory"],
                                       exp.manifest["config"])) as pool:
        for start in range(0, len(jobs), 4 * workers):
            if cancel is not None and cancel.is_set():
                return
            yield from pool.map(_worker_judge, jobs[start:start + 4 * workers])


def over_population(exp: Experiment, samples: int = 60, progress: Progress = None,
                    cancel: threading.Event | None = None,
                    workers: int | None = None) -> dict[str, Any]:
    """How many assemblies of an experiment would pass without each mechanism.

    Uses the first ``samples`` valid scenarios as they are stored and simulates each again without
    one mechanism at a time."""
    model, config = exp.model(), exp.config
    stored = [r for r in exp.results() if r["valid"]][:samples]
    if not stored:
        raise ValueError("the experiment has no valid scenario yet")
    independent = bool(exp.manifest["design"]["independent"])
    # a mechanism counts when any of the assemblies has it
    keys = [m.key for m in MECHANISMS if any(
        m.key in present(model.variant({**r["values"], **config.fixed})) for r in stored)]
    metrics = sorted({c.metric for c in config.constraints})
    jobs = [(exp.row(r["index"]), key) for r in stored for key in keys]
    results: dict[str, list[dict[str, Any] | None]] = {k: [] for k in keys}
    for done, res in enumerate(_judged(
            exp, model, jobs, default_workers() if workers is None else workers, cancel)):
        results[jobs[done][1]].append(res if res["valid"] else None)
        if progress is not None:
            progress({"done": done + 1, "total": len(jobs)})
    stopped = sum(map(len, results.values())) < len(jobs)
    # only assemblies that were simulated without every mechanism are compared
    n = min((len(v) for v in results.values()), default=0)
    stored = stored[:n]
    before = [bool(r["passed"]) for r in stored]

    def quantiles(values: list[float]) -> dict[str, float]:
        v = sorted(values)
        return {"median": v[len(v) // 2], "p95": v[min(len(v) - 1, math.ceil(0.95 * len(v)) - 1)]}

    rows = []
    for key in keys:
        pairs = [(b, s, r) for b, s, r in zip(before, stored, results[key][:n], strict=True)
                 if r is not None]
        k, m = sum(r["passed"] for _, _, r in pairs), len(pairs)
        fixed = sum(not b and r["passed"] for b, _, r in pairs)
        broken = sum(b and not r["passed"] for b, _, r in pairs)
        rows.append({
            "key": key, "title": BY_KEY[key].title, "cure": BY_KEY[key].cure,
            "scenarios": m, "passed": k, "pass_fraction": k / m if m else None,
            "interval": wilson_interval(k, m) if m and independent else None,
            "fixed": fixed, "broken": broken,
            "p_value": float(binomtest(fixed, fixed + broken, 0.5).pvalue)
            if fixed + broken else 1.0,
            "invalid": n - m,
            "metrics": {c: quantiles([r["metrics"][c] for _, _, r in pairs
                                      if c in r["metrics"]]) for c in metrics} if m else {},
        })
    passed = sum(before)
    return {
        "status": "cancelled" if stopped else "completed", "scenarios": n, "passed": passed,
        "pass_fraction": passed / n if n else None,
        "interval": wilson_interval(passed, n) if n and independent else None,
        "metrics": {c: quantiles([r["metrics"][c] for r in stored]) for c in metrics} if n else {},
        "mechanisms": rows,
        "note": "every assembly is compared with itself; the p value is an exact sign test on the "
                f"assemblies that change sides; windup is cut to a tenth ({RIGID:g} times the "
                "stiffness)",
    }
