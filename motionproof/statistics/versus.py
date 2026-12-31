"""Two experiments side by side: did the change help, and what was changed?

Both are judged by the requirements of the second one, from their stored results; nothing is
simulated. How sure the difference is depends on how the assemblies relate:

* **The same assemblies.** Two Monte Carlo experiments with the same seed and the same list of
  dimensions build assembly *i* from the same random numbers, whatever its tolerances are. Then the
  change is counted on each assembly: how many pass now that failed, how many fail now that passed.
  The interval of the difference is Newcombe's for paired shares (1998, method 10), and an exact
  sign test on the assemblies that changed sides says whether the change may be chance.
* **Independent assemblies**: Newcombe's interval for the difference of two independent shares
  (1998, method 10), built from the two Wilson intervals.
* **Other designs** (Latin hypercube, Sobol, boundary, corners): their rows depend on each other,
  so the shares are given without an interval.

``changes`` lists what differs between the two set-ups, so that a better number can be traced to
its cause, and a comparison of apples with pears is seen as one.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

import numpy as np
from scipy.stats import binomtest

from motionproof.experiments.runner import Constraint, Experiment, ExperimentError
from motionproof.statistics.robustness import wilson_interval

MAX_CHANGES = 200


def independent_difference(k1: int, n1: int, k2: int, n2: int, confidence: float = 0.95
                           ) -> tuple[float, float]:
    """Interval of ``k2/n2 - k1/n1`` for two independent samples (Newcombe 1998, method 10)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson_interval(k1, n1, confidence)
    l2, u2 = wilson_interval(k2, n2, confidence)
    d = p2 - p1
    return (d - math.hypot(p2 - l2, u1 - p1), d + math.hypot(u2 - p2, p1 - l1))


def paired_difference(both: int, only1: int, only2: int, neither: int, confidence: float = 0.95
                      ) -> tuple[float, float]:
    """Interval of the share of the second minus that of the first when the same subjects were
    judged twice (Newcombe 1998, paired data, method 10). ``only1`` pass in the first alone."""
    n = both + only1 + only2 + neither
    k1, k2 = both + only1, both + only2
    p1, p2 = k1 / n, k2 / n
    l1, u1 = wilson_interval(k1, n, confidence)
    l2, u2 = wilson_interval(k2, n, confidence)
    # how closely the two verdicts go together
    top = float(both * neither - only1 * only2)
    if top > 0:
        top = max(0.0, top - n / 2)
    bottom = math.sqrt(k1 * (n - k1) * k2 * (n - k2))
    phi = top / bottom if bottom else 0.0

    def size(a: float, b: float) -> float:
        return math.sqrt(max(0.0, a * a - 2 * phi * a * b + b * b))
    d = p2 - p1
    return d - size(p2 - l2, u1 - p1), d + size(u2 - p2, p1 - l1)


def same_assemblies(a: Experiment, b: Experiment) -> bool:
    """Whether row *i* of both designs comes from the same random numbers."""
    x, y = a.config.sampling, b.config.sampling
    if a.names != b.names or x.method != y.method or x.seed != y.seed or x.method != "monte_carlo":
        return False
    # with replicates the rows of the second one start where the first ends
    return x.replicates == y.replicates and (x.replicates == 1 or x.samples == y.samples)


def _judged(rows: Iterable[dict[str, Any]], needs: list[Constraint]
            ) -> dict[int, dict[str, bool] | None]:
    """Verdict per requirement and ``all``, by row; ``None`` where a run gave no valid result."""
    out: dict[int, dict[str, bool] | None] = {}
    for r in rows:
        if not r["valid"]:
            out[r["index"]] = None
            continue
        v = {c.name: c.check(r["metrics"].get(c.metric, math.nan))[0] for c in needs}
        fits = not any(f["severity"] == "assembly_violation" for f in r["failures"])
        out[r["index"]] = v | {"all": fits and all(v.values())}
    return out


def _share(k: int, n: int, independent: bool) -> dict[str, Any]:
    return {"passed": k, "n": n, "pass_fraction": k / n if n else None,
            "interval": list(wilson_interval(k, n)) if n and independent else None}


def compare(before: Experiment, after: Experiment, confidence: float = 0.95) -> dict[str, Any]:
    """The second experiment against the first, judged by the requirements of the second."""
    needs = after.config.constraints
    rows = [e.results() for e in (before, after)]
    if not all(rows):
        raise ExperimentError("both experiments need results")
    known = [set.intersection(*(set(r["metrics"]) for r in rs if r["valid"]))
             if any(r["valid"] for r in rs) else set() for rs in rows]
    lacking = sorted({c.metric for c in needs} - known[0])
    if lacking:
        raise ExperimentError(
            f"{before.manifest['id']} has no {', '.join(lacking)}: the two experiments do "
            "different tasks, so the requirements of one cannot judge the other")
    if not needs:
        raise ExperimentError(f"{after.manifest['id']} has no requirement to judge by")
    a, b = (_judged(rs, needs) for rs in rows)
    independent = [bool(e.manifest["design"]["independent"]) for e in (before, after)]
    paired = same_assemblies(before, after)
    pairs = [i for i in a if a[i] is not None and b.get(i) is not None] if paired else []
    common = set(pairs)

    def one(name: str) -> dict[str, Any]:
        # the same assemblies on both sides, or else the shares and their difference disagree
        va = [v[name] for i, v in a.items() if v is not None and (not pairs or i in common)]
        vb = [v[name] for i, v in b.items() if v is not None and (not pairs or i in common)]
        out: dict[str, Any] = {"before": _share(sum(va), len(va), independent[0]),
                               "after": _share(sum(vb), len(vb), independent[1])}
        if pairs:
            first = [bool((a[i] or {})[name]) for i in pairs]
            second = [bool((b[i] or {})[name]) for i in pairs]
            both = sum(x and y for x, y in zip(first, second, strict=True))
            lost, won = sum(first) - both, sum(second) - both
            n = len(pairs)
            out |= {"difference": (won - lost) / n, "now_pass": won, "now_fail": lost,
                    "interval": list(paired_difference(both, lost, won, n - both - lost - won,
                                                       confidence)),
                    "p_value": float(binomtest(won, won + lost).pvalue) if won + lost else 1.0}
        elif va and vb:
            out["difference"] = sum(vb) / len(vb) - sum(va) / len(va)
            out["interval"] = (list(independent_difference(sum(va), len(va), sum(vb), len(vb),
                                                           confidence))
                               if all(independent) else None)
        else:
            out |= {"difference": None, "interval": None}
        return out

    shared = sorted(known[0] & known[1])
    quantiles = {}
    for m in shared:
        columns = [np.array([r["metrics"][m] for r in rs if r["valid"]], dtype=float)
                   for rs in rows]
        columns = [c[np.isfinite(c)] for c in columns]
        if all(len(c) for c in columns):
            quantiles[m] = [{"median": float(np.median(c)), "p95": float(np.quantile(c, 0.95)),
                             "p05": float(np.quantile(c, 0.05))} for c in columns]
    notes = []
    if pairs and len(pairs) < max(before.total, after.total):
        notes.append(f"compared on the {len(pairs)} assemblies that both have")
    if not all(independent):
        notes.append("at least one of the designs has rows that depend on each other: the "
                     "difference is given without an interval")
    files = [e.manifest["model"].get("geometry_fingerprint") for e in (before, after)]
    if files[0] != files[1]:
        notes.append("the two models have CAD files of their own; if the parts differ, so may "
                     "masses and lengths, which are not listed")
    if invalid := sum(v is None for v in (*a.values(), *b.values())):
        notes.append(f"{invalid} runs without a valid result are not counted")
    return {
        "before": _about(before), "after": _about(after), "paired": bool(pairs),
        "pairs": len(pairs), "confidence": confidence,
        "all": one("all"),
        "requirements": [c.model_dump() | one(c.name) for c in needs],
        "metrics": quantiles, "changes": changes(before, after), "notes": notes,
        "method": ("the same assemblies judged twice: Newcombe interval for paired shares and "
                   "an exact sign test on those that changed sides" if pairs else
                   "Newcombe interval for the difference of two independent shares"
                   if all(independent) else "shares without an interval"),
    }


def _about(e: Experiment) -> dict[str, Any]:
    m = e.manifest
    return {"id": m["id"], "name": m["name"], "created": m["created"], "scenarios": e.total,
            "model": m["model"]["name"], "seed": e.config.sampling.seed}


# ------------------------------------------------------------------------ what was changed


def _flat(value: Any, path: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out |= _flat(v, f"{path}.{k}" if path else str(k))
        return out
    return {path: value}


def _add(out: list[dict[str, Any]], kind: str, name: str, x: Any, y: Any) -> None:
    fx, fy = (_flat(v) if isinstance(v, dict) else {"": v} for v in (x, y))
    if x is None or y is None:
        out.append({"kind": kind, "name": name, "field": "", "before": x and "present",
                    "after": y and "present"})
        return
    for field in dict.fromkeys((*fx, *fy)):
        if fx.get(field) != fy.get(field):
            out.append({"kind": kind, "name": name, "field": field,
                        "before": fx.get(field), "after": fy.get(field)})


def _each(out: list[dict[str, Any]], kind: str, x: dict[str, Any], y: dict[str, Any]) -> None:
    for name in dict.fromkeys((*x, *y)):
        if x.get(name) != y.get(name):
            _add(out, kind, name, x.get(name), y.get(name))


def spec_changes(a: dict[str, Any], b: dict[str, Any], meaning_only: bool = False
                 ) -> list[dict[str, Any]]:
    """What differs between two model specifications (see ``changes``). ``meaning_only`` leaves out
    what does not act on a simulation: where values come from, features, what a tolerance acts on
    by name only."""
    out: list[dict[str, Any]] = []
    said = ("nominal", "lower", "upper", "unit", "distribution")
    tolerances = [{t["id"]: {k: t.get(k) for k in said} for t in s["tolerances"]} for s in (a, b)]
    for name in dict.fromkeys((*tolerances[0], *tolerances[1])):
        x, y = (t.get(name) for t in tolerances)
        if x != y:
            out.append({"kind": "tolerance", "name": name, "field": "", "before": x, "after": y})
    hidden = ("source", "confidence") if meaning_only else ()
    drives = [{j: {part: {k: v for k, v in d.items() if k not in hidden}
                   if isinstance(d, dict) else d for part, d in drive.items()}
               for j, drive in s.get("drives", {}).items()} for s in (a, b)]
    _each(out, "drive", *drives)
    _each(out, "gear stage", *({g["id"]: g for g in s.get("gear_stages", [])} for s in (a, b)))
    _each(out, "fit", *({f["id"]: f for f in s.get("fits", [])} for s in (a, b)))
    _each(out, "held joint", *(s.get("held_joints", {}) for s in (a, b)))
    _each(out, "reported point", *({"": s.get("end_effector") or {}} for s in (a, b)))
    if meaning_only:
        return out
    about = ("source", "confidence", "component", "parameter", "characteristic", "datum")
    kept = [{t["id"]: {k: t[k] for k in about if t.get(k) is not None} for t in s["tolerances"]}
            for s in (a, b)]
    for name in kept[0]:
        if name in kept[1] and kept[0][name] != kept[1][name]:
            _add(out, "about", name, kept[0][name], kept[1][name])
    _each(out, "feature", *({f["id"]: f for f in s.get("features", [])} for s in (a, b)))
    _each(out, "effect", *({f"{e['tolerance']} on {e['joint']}, {e['target']}": e
                            for e in s.get("effects", [])} for s in (a, b)))
    _each(out, "correlation", *({" and ".join(c["parameters"]): c
                                 for c in s.get("correlations", [])} for s in (a, b)))
    for key in ("name", "mechanism", "radial_supports", "datums", "geometry_effects",
                "joint_axes", "simulation"):
        x, y = a.get(key), b.get(key)
        if x != y:
            out.append({"kind": "model", "name": key.replace("_", " "), "field": "",
                        "before": x if key == "name" else "as before",
                        "after": y if key == "name" else "changed"})
    return out


def changes(before: Experiment, after: Experiment) -> list[dict[str, Any]]:
    """What differs between two set-ups: ``{kind, name, field, before, after}``.

    A tolerance that differs is given as a whole, since its limits are read together; of anything
    else, only the fields that differ. ``before`` or ``after`` is ``None`` where the thing does not
    exist on that side."""
    a, b = before.manifest, after.manifest
    out: list[dict[str, Any]] = []
    if a["model"]["name"] != b["model"]["name"]:
        _add(out, "model", "", a["model"]["name"], b["model"]["name"])
    out += spec_changes(a["model"]["spec"], b["model"]["spec"], meaning_only=True)
    _each(out, "fixed", a["config"].get("fixed", {}), b["config"].get("fixed", {}))
    _each(out, "operating", a["config"]["operating"], b["config"]["operating"])
    _add(out, "task", "", a["config"]["task"], b["config"]["task"])
    limits = [{c["name"]: {k: c[k] for k in ("metric", "op", "limit")}
               for c in m["config"]["constraints"]} for m in (a, b)]
    _each(out, "requirement", *limits)
    return out[:MAX_CHANGES]
