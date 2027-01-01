"""Engineering reports: JSON, Markdown, CSV and PDF, all from stored experiment data."""

from __future__ import annotations

import csv
import io
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from motionproof.core.display import metric_text, metric_unit
from motionproof.experiments.runner import Experiment
from motionproof.sensitivity.analysis import analyse
from motionproof.statistics import batch, promise
from motionproof.statistics.robustness import summarise

log = logging.getLogger(__name__)
REPORT_VERSION = "motionproof.report/1"

LIMITATIONS = [
    "Results are model predictions conditional on the supplied geometry, tolerance "
    "distributions, drive-train parameters and task. They are not a certification.",
    "Rigid multibody dynamics (MuJoCo) with a reduced-order drive train: no gear-tooth "
    "contact, bearing contact, structural deformation, thermal or fatigue effects.",
    "Backlash is a lost-motion relation derived from centre distance and clearance; "
    "tooth-profile errors are not modelled.",
    "Friction is a stick/slip switch without pre-sliding displacement; a slow reversal loses about "
    "90 % of backlash + 2 friction / stiffness.",
    "Parts do not touch each other: collisions and contacts are not simulated.",
    "Values marked 'assumed' are placeholders and carry no evidential weight.",
]


SHARES = (0.9, 0.95, 0.99)  # of all machines, for what could be promised
BATCH = 20                  # machines, for what to expect of a batch


def outlook(manifest: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What could be promised and what a batch would bring; nothing for probes of the limits."""
    if not manifest["design"]["independent"] or not manifest["config"]["constraints"] \
            or not any(r["valid"] for r in results):
        return None
    said = {p: promise.of_experiment(manifest, results, p) for p in SHARES}
    rows = []
    for i, c in enumerate(manifest["config"]["constraints"]):
        rows.append({k: c[k] for k in ("name", "metric", "op", "limit")} | {
            "values": [said[p]["promises"][i]["promise"] for p in SHARES]})
    return {"shares": list(SHARES), "needed": [said[p]["needed"] for p in SHARES],
            "assemblies": len(results), "promises": rows,
            "batch": batch.of_experiment(manifest, results, BATCH, BATCH)}


def build(experiment: Experiment, sensitivity_metric: str | None = None) -> dict[str, Any]:
    m = experiment.manifest
    results = experiment.results()
    summary = summarise(m, results)
    spec = m["model"]["spec"]
    sens = None
    if sensitivity_metric is None and m["config"]["constraints"]:
        sensitivity_metric = m["config"]["constraints"][0]["metric"]
    if sensitivity_metric:
        x, metrics, _ = experiment.metric_matrix()
        if len(x) >= 8 and sensitivity_metric in metrics:
            sens = analyse(experiment.names, x, metrics, sensitivity_metric)
    failures = []
    for r in results:
        for i, f in enumerate(r["failures"], start=1):
            failures.append({"id": f"F-{r['id']}-{i}", "scenario": r["id"], **f,
                             "operating": r["operating"], "seed": m["config"]["sampling"]["seed"],
                             "replicate": r["replicate"]})
    extras = {}
    for name in ("worst_case", "allocation", "calibration", "comparison", "sobol", "budget",
                 "gates", "procurement"):
        p = experiment.directory / f"{name}.json"
        if p.is_file():
            extras[name] = json.loads(p.read_text(encoding="utf-8"))
            if name == "worst_case":
                extras[name].pop("history", None)
                extras[name].get("confirmation", {}).pop("trace", None)
    return {
        "report_version": REPORT_VERSION,
        "generated": datetime.now(UTC).isoformat(timespec="seconds"),
        "experiment": {"id": m["id"], "name": m["name"], "created": m["created"]},
        "model": {k: m["model"][k] for k in ("name", "synthetic", "fingerprint",
                                             "geometry_fingerprint", "fidelity")},
        "synthetic_notice": "SYNTHETIC REFERENCE DESIGN - not measured hardware"
        if m["model"]["synthetic"] else None,
        "assumptions": spec.get("assumptions", []),
        "task": m["config"]["task"],
        "sampling": {**m["config"]["sampling"], "scenarios": len(m["design"]["values"]),
                     "independent_draws": m["design"]["independent"],
                     "notes": m["design"]["notes"]},
        "tolerances": [{k: t.get(k) for k in ("id", "component", "parameter", "nominal",
                                               "lower", "upper", "unit", "distribution",
                                               "source", "confidence", "verification")}
                       for t in spec["tolerances"]],
        "correlations": spec.get("correlations", []),
        "drives": [drive_summary(j, d) for j, d in spec.get("drives", {}).items()],
        "operating": m["config"]["operating"],
        "constraints": m["config"]["constraints"],
        "summary": summary,
        "outlook": outlook(m, results),
        "sensitivity": sens,
        "failures": failures[:500],
        "failure_count": len(failures),
        "analyses": extras,
        "versions": m["versions"],
        "limitations": LIMITATIONS,
        "reproduce": f"motionproof experiment replay {m['id']} <scenario id>",
    }


def drive_summary(joint: str, d: dict[str, Any]) -> dict[str, Any]:
    """The drive train an experiment ran with, in words, so a report states its physics."""
    motor, gb, ctl = d["motor"], d["gearbox"], d.get("controller", {})
    travel = gb.get("travel_per_rev")
    load, pos = ("N", "m") if travel else ("N*m", "rad")
    if ctl.get("kind") == "stepper":
        control = f"open-loop stepper, {ctl.get('pole_pairs', 50)} pole pairs"
        if ctl.get("microsteps"):
            control += f", {ctl['microsteps']} microsteps"
        if ctl.get("detent_torque"):
            control += f", detent {ctl['detent_torque']:g} N*m"
    else:
        control = ("servo, motor and output encoders (dual loop)"
                   if ctl.get("feedback") == "output" else "servo, motor encoder")
        control += f", bandwidth {ctl.get('bandwidth', 40.0):g} rad/s"
        if ctl.get("encoder_counts"):
            control += (f", {ctl['encoder_counts']} counts/"
                        + ("m" if travel and ctl.get("feedback") == "output" else "rev"))
    friction = f"Coulomb {d.get('friction', 0.0):g} {load}"
    if d.get("static_friction") is not None:
        friction += (f", breakaway {d['static_friction']:g} {load} "
                     f"(Stribeck {d.get('stribeck_velocity', 0.01):g} {pos}/s)")
    if d.get("bearing_friction_arm"):
        friction += (f", guide friction coefficient {d['bearing_friction_arm']:g}" if travel else
                     f", bearing friction arm {d['bearing_friction_arm'] * 1e3:g} mm")
    electrical = [f"{label} {motor[k]:g} {unit}" for k, label, unit in (
        ("torque_constant", "kt", "N*m/A"), ("winding_resistance", "R", "ohm"),
        ("winding_inductance", "L", "H"), ("supply_voltage", "V", "V"),
        ("thermal_resistance", "Rth", "K/W"),
        ("thermal_time_constant", "thermal time constant", "s"),
        ("max_winding_temperature", "winding up to", "degC")) if motor.get(k) is not None]
    limits = d.get("limits")
    return {
        "joint": joint, "motor": motor.get("model") or "motor",
        "motor_confidence": motor.get("confidence"),
        "gearbox": f"{gb['ratio']:g}:1, "
                   + (f"{travel * 1e3:g} mm of travel per turn, " if travel else "")
                   + f"efficiency {gb['efficiency']:g}, stiffness {gb['stiffness']:g} {load}/{pos}",
        "gearbox_confidence": gb.get("confidence"),
        "control": control, "friction": friction,
        "end_stops": (f"{limits[0]:g} to {limits[1]:g} {pos}" if limits else "none"),
        "electrical": ", ".join(electrical) or "not modelled",
    }


def to_csv(experiment: Experiment) -> str:
    results = experiment.results()
    buf = io.StringIO()
    if not results:
        return ""
    metric_keys = sorted({k for r in results for k in r["metrics"]})
    op_keys = sorted({k for r in results for k in r["operating"]})
    cons = [c["name"] for c in experiment.manifest["config"]["constraints"]]
    w = csv.writer(buf)
    w.writerow(["scenario", "replicate", "valid", "passed", "failure_categories",
                *[f"value:{n}" for n in experiment.names if not n.startswith("op.")],
                *[f"operating:{k}" for k in op_keys], *[f"metric:{k}" for k in metric_keys],
                *[f"margin:{c}" for c in cons]])
    for r in results:
        w.writerow([r["id"], r["replicate"], r["valid"], r["passed"],
                    "|".join(sorted({f["category"] for f in r["failures"]})),
                    *[r["values"].get(n, "") for n in experiment.names
                      if not n.startswith("op.")],
                    *[r["operating"].get(k, "") for k in op_keys],
                    *[r["metrics"].get(k, "") for k in metric_keys],
                    *[r["constraints"].get(c, {}).get("margin", "") for c in cons]])
    return buf.getvalue()


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def to_markdown(rep: dict[str, Any]) -> str:
    s = rep["summary"]
    sc = s["scenarios"]
    lines = [f"# Engineering report: {rep['experiment']['name']}", ""]
    if rep["synthetic_notice"]:
        lines += [f"> **{rep['synthetic_notice']}**", ""]
    lines += [
        f"- Experiment `{rep['experiment']['id']}`, generated {rep['generated']}",
        f"- Model: {rep['model']['name']} (fingerprint `{rep['model']['fingerprint']}`, "
        f"fidelity {rep['model']['fidelity']})",
        f"- Sampling: {rep['sampling']['method']}, {rep['sampling']['scenarios']} scenarios, "
        f"seed {rep['sampling']['seed']}, {rep['sampling']['replicates']} replicate(s)",
        f"- Task: `{rep['task']['type']}`", "",
        "## Result", "",
        f"{sc['completed']} of {sc['total']} scenarios completed: {sc['passed']} passed, "
        f"{sc['failed']} failed, {sc['invalid']} invalid simulations, {sc['out_of_spec']} with "
        "at least one dimension outside its specification limits.", "",
    ]
    a = s["all_constraints"]
    iv = a.get("interval")
    lines.append(f"All constraints satisfied simultaneously: {_pct(a.get('pass_fraction'))}"
                 + (f" (interval {_pct(iv[0])} to {_pct(iv[1])}, {a['interval_method']})"
                    if iv else f" ({a.get('note', 'no interval')})"))
    if a.get("note") and iv:
        lines.append(f"Note: {a['note']}.")
    lines += ["", "| Constraint | Requirement | Pass fraction | Interval | Min margin |",
              "|---|---|---|---|---|"]
    for name, c in s["constraints"].items():
        civ = c.get("interval")
        lines.append(f"| {name} | {c['metric']} {c['op']} "
                     f"{metric_text(c['metric'], c['limit'])} | "
                     f"{_pct(c.get('pass_fraction'))} | "
                     f"{_pct(civ[0]) + ' to ' + _pct(civ[1]) if civ else 'not available'} | "
                     f"{c['min_margin']:.3f} |" if c["min_margin"] is not None
                     else f"| {name} | {c['metric']} {c['op']} "
                          f"{metric_text(c['metric'], c['limit'])} | n/a | n/a | n/a |")
    lines += ["", "### Failure categories", ""]
    lines += [f"- {k}: {v} scenarios" for k, v in s["failure_categories"].items()] or ["- none"]
    lines += ["", "## Performance distributions", "",
              "| Metric | Unit | Mean | 5% | Median | 95% | Max |", "|---|---|---|---|---|---|---|"]
    for k, v in s["metrics"].items():
        factor, unit = metric_unit(k)
        lines.append(f"| {k} | {unit or '-'} | " + " | ".join(
            f"{v[q] * factor + 0.0:.5g}" for q in ("mean", "p05", "p50", "p95", "max")) + " |")
    out = rep.get("outlook")
    if out:
        lines += ["", "## What could be promised", "",
                  "The value that a share of all machines will keep, with 95 % confidence "
                  "(distribution-free tolerance limits).", "",
                  "| Constraint | Required | " + " | ".join(
                      f"{100 * p:g} % of the machines" for p in out["shares"]) + " |",
                  "|---|---|" + "---|" * len(out["shares"])]
        lines += [f"| {r['name']} | {r['op']} {metric_text(r['metric'], r['limit'])} | "
                  + " | ".join("too few assemblies" if out["assemblies"] < n else "nothing"
                               if v is None else f"{r['op']} {metric_text(r['metric'], v)}"
                               for v, n in zip(r["values"], out["needed"], strict=True)) + " |"
                  for r in out["promises"]]
        b = out["batch"]
        lines += ["", f"Of {b['size']} machines that are built, {b['failures'][0]} to "
                      f"{b['failures'][1]} will miss a requirement (95 % confidence). For "
                      f"{b['good']} good ones build "
                      f"{b['to_build'] or 'more than 10,000'}."]
    if rep["sensitivity"]:
        sens = rep["sensitivity"]
        lines += ["", f"## Sensitivity of `{sens['metric']}`", "",
                  f"Method: {sens['rank_correlation']['method']}. "
                  f"{sens['rank_correlation']['caveat']}.", "",
                  "| Parameter | Spearman rho | 95% interval | Direction |", "|---|---|---|---|"]
        for r in sens["rank_correlation"]["rows"][:10]:
            lines.append(f"| {r['parameter']} | {r['rho']:+.2f} | {r['interval'][0]:+.2f} to "
                         f"{r['interval'][1]:+.2f} | {r['direction']} |")
        both = sens.get("symmetric", {}).get("rows", [])
        if both:
            lines += ["", "Understated in this table, because they matter by the size of their "
                          "deviation, whichever its sign (correlation with the distance from the "
                          "median): " + ", ".join(f"{r['parameter']} ({r['rho_size']:+.2f})"
                                                  for r in both[:8]) + "."]
        r2 = sens["regression"].get("r_squared")
        if r2 is not None:
            lines += ["", f"Linear regression explains R² = {r2:.2f} of the variance; "
                          "standardised coefficients are a variance share only as far as "
                          "that fit holds."]
    wc = rep["analyses"].get("worst_case")
    if wc:
        lines += ["", "## Worst-case search", "",
                  f"{wc['algorithm']}, {wc['evaluations']} evaluations, seed {wc['seed']}: "
                  f"`{wc['metric']}` {wc['direction']}d to "
                  f"{metric_text(wc['metric'], wc['confirmed_value'])} "
                  f"(nominal {metric_text(wc['metric'], wc['nominal_value'])}). "
                  "Confirmed by a fresh simulation: "
                  f"{'yes' if wc['confirmation_matches'] else 'NO'}; violates a constraint: "
                  f"{'yes' if wc['is_failure'] else 'no'}. {wc['note']}."]
    budget = rep["analyses"].get("budget")
    if budget and budget.get("mechanisms"):
        lines += ["", "## Error budget by mechanism", "",
                  f"{budget['scenarios']} assemblies, {_pct(budget['pass_fraction'])} pass. "
                  "Each is compared with itself, with one mechanism at a time taken out.", "",
                  "| Taken out | Would pass | Interval | Now pass | Now fail | What helps |",
                  "|---|---|---|---|---|---|"]
        lines += [f"| {r['title']} | {_pct(r['pass_fraction'])} | {_pct(r['interval'][0])} to "
                  f"{_pct(r['interval'][1])} | {r['fixed']} | {r['broken']} | {r['cure']} |"
                  for r in budget["mechanisms"]]
    gates = rep["analyses"].get("gates")
    if gates and (gates.get("gates") or gates.get("matches")) and gates.get("interval"):
        lines += ["", "## Inspection gates", "",
                  f"{gates['passed']} of {gates['scenarios']} fresh assemblies made of accepted "
                  f"parts pass: {_pct(gates['pass_fraction'])} (interval "
                  f"{_pct(gates['interval'][0])} to {_pct(gates['interval'][1])}).", "",
                  ]
        if gates["gates"]:
            lines += ["| Dimension | Accept from | to | Gauge, U (k = 2) |", "|---|---|---|---|"]
        lines += [f"| {g['tolerance']} | " + " | ".join(
            "no limit" if g[k] is None else f"{g[k]:g}" for k in ("low", "high"))
            + f" | {g.get('uncertainty') or 'exact'} |" for g in gates["gates"]]
        lines += [f"\nParts are sorted by {m['tolerances'][0]} and {m['tolerances'][1]} into "
                  f"{m['classes']} classes and mated large with "
                  f"{'small' if m['opposed'] else 'large'}."
                  for m in gates.get("matches") or []]
    lines += ["", "## Manufacturing inputs", "",
              "| Tolerance | Nominal | Limits | Unit | Distribution | Confidence |",
              "|---|---|---|---|---|---|"]
    for t in rep["tolerances"]:
        lines.append(f"| {t['id']} | {t['nominal']:g} | {t['lower']:+g} / {t['upper']:+g} | "
                     f"{t['unit']} | {t['distribution']['type']} | {t['confidence']} |")
    if rep.get("drives"):
        lines += ["", "## Drive trains", "",
                  "| Joint | Motor | Gearbox | Control | Friction | End stops | Electrical |",
                  "|---|---|---|---|---|---|---|"]
        for d in rep["drives"]:
            lines.append(f"| {d['joint']} | {d['motor']} ({d['motor_confidence']}) | "
                         f"{d['gearbox']} ({d['gearbox_confidence']}) | {d['control']} | "
                         f"{d['friction']} | {d['end_stops']} | {d['electrical']} |")
    lines += ["", "## Assumptions", ""] + [f"- {x}" for x in rep["assumptions"]]
    lines += ["", "## Limitations", ""] + [f"- {x}" for x in rep["limitations"]]
    lines += ["", "## Reproducibility", "",
              f"- Seed {rep['sampling']['seed']}; the full design matrix is stored in the "
              "experiment manifest.", f"- Replay: `{rep['reproduce']}`",
              "- Software: " + ", ".join(f"{k} {v}" for k, v in rep["versions"].items()), ""]
    return "\n".join(lines)


def to_pdf(rep: dict[str, Any], experiment: Experiment, path: str | Path) -> Path:
    """The report as A4 sheets, laid out in ``motionproof.reporting.pdf``."""
    from motionproof.reporting import pdf

    return pdf.write(rep, experiment.manifest, experiment.results(), path, machine(experiment))


def machine(experiment: Experiment) -> list[Any]:
    """The machine as a drawing; none when its files are gone or cannot be drawn: a report does
    not fail for want of a picture."""
    from motionproof.reporting.drawing import views

    try:
        return list(views(experiment.model()))
    except Exception:  # whatever a mesh file may hold
        log.warning("no drawing of the machine in the report of %s", experiment.manifest["id"],
                    exc_info=True)
        return []


def sheets(rep: dict[str, Any], experiment: Experiment) -> tuple[str, int]:
    """Pictures of the sheets of the PDF, kept beside it: (key, how many)."""
    from motionproof.reporting import pdf

    return pdf.preview(rep, experiment.manifest, experiment.results(),
                       experiment.directory / "report" / "sheets",
                       machine=lambda: machine(experiment))


def write_all(experiment: Experiment, directory: str | Path | None = None) -> dict[str, str]:
    out = Path(directory) if directory else experiment.directory / "report"
    out.mkdir(parents=True, exist_ok=True)
    rep = build(experiment)
    (out / "report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    (out / "report.md").write_text(to_markdown(rep), encoding="utf-8")
    (out / "scenarios.csv").write_text(to_csv(experiment), encoding="utf-8", newline="")
    to_pdf(rep, experiment, out / "report.pdf")
    return {k: str(out / f) for k, f in (("json", "report.json"), ("markdown", "report.md"),
                                         ("csv", "scenarios.csv"), ("pdf", "report.pdf"))}
