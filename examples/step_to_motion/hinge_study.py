"""From a STEP file to a design decision: why do some of these hinges bind?

A synthetic hinge of three parts (base with cheek A, cheek B screwed on, arm on two trunnions) is
imported from STEP, given a joint on its real bearing seats, and toleranced. Then three designs
are compared on 1000 virtual assemblies each:

* as drawn: 10 mm bores and trunnions with 10 to 34 um of clearance, cheek B located by its
  screws to +-0.10 mm,
* a looser fit: trunnions 10 um smaller, everything else as drawn,
* cheek B on dowel pins: located to +-0.02 mm, the fit as drawn.

Run from the repository root:  uv run python examples/step_to_motion/hinge_study.py
Writes examples/step_to_motion/results.md. The parts, tolerances and drive are invented for the
example; the numbers show the method, not a product.
"""

from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from motionproof import services
from motionproof.cad.as_made import regenerate
from motionproof.cad.mechanism import MechanismRequest, find_pairs
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.reference.hinge import write_hinge_step
from motionproof.sensitivity.analysis import rank_correlation, symmetric_effects
from motionproof.statistics.robustness import summarise

HERE = Path(__file__).parent
SEAT_A, SEAT_B = "solid_001_seat_1", "solid_002_seat_1"
JOURNAL_A, JOURNAL_B = "solid_003_journal_1", "solid_003_journal_2"
TIP_LIMIT = 0.25e-3
SAMPLES = int(sys.argv[1]) if len(sys.argv) > 1 else 1000


def tolerance(tid: str, feature: str, what: str, nominal: float, lower: float, upper: float
              ) -> dict[str, Any]:
    return {"id": tid, "component": feature[:9], "feature": feature, "parameter": tid,
            "characteristic": what, "unit": "mm", "nominal": nominal, "lower": lower,
            "upper": upper, "category": "dimensional" if what == "diameter" else "geometric",
            "distribution": {"type": "uniform", "low": nominal + lower, "high": nominal + upper},
            "source": "example drawing (invented)", "confidence": "assumed"}


def import_and_build(folder: Path) -> MechanicalModel:
    """STEP file in, moving model out. Mass, inertia and the joint axis come from the solids."""
    step = write_hinge_step(folder / "hinge.step")
    model, _ = services.import_to_directory(step, folder / "hinge", "Example hinge")
    request = yaml.safe_load((HERE / "mechanism.yaml").read_text(encoding="utf-8"))
    request["bodies"][0]["pairs"] = [p["id"] for p in find_pairs(model.inventory)]

    def save(raw: dict[str, Any]) -> MechanicalModel:
        built = MechanicalModel.from_dict(raw, model.directory)
        built.save()
        return built

    return services.apply_mechanism(model, MechanismRequest.model_validate(request), save)


def design(base: MechanicalModel, journal: float, cheek: float) -> MechanicalModel:
    raw = base.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    assumed = {"source": "invented for the example", "confidence": "assumed"}
    raw |= {
        "synthetic": True,
        "tolerances": [
            tolerance("bore_A", SEAT_A, "diameter", 10.0, 0.0, 0.015),
            tolerance("bore_B", SEAT_B, "diameter", 10.0, 0.0, 0.015),
            tolerance("trunnion_A", JOURNAL_A, "diameter", journal, -0.009, 0.0),
            tolerance("trunnion_B", JOURNAL_B, "diameter", journal, -0.009, 0.0),
            tolerance("cheek_B_x", SEAT_B, "position_x", 0.0, -cheek, cheek),
            tolerance("cheek_B_z", SEAT_B, "position_y", 0.0, -cheek, cheek)],
        # what the position tolerances do to the solid; a diameter needs no entry
        "geometry_effects": [
            {"tolerance": "cheek_B_x", "feature": SEAT_B, "parameter": "offset_x"},
            {"tolerance": "cheek_B_z", "feature": SEAT_B, "parameter": "offset_y"}],
        "fits": [{"id": "fit_A", "shaft": "trunnion_A", "bore": "bore_A"},
                 {"id": "fit_B", "shaft": "trunnion_B", "bore": "bore_B"}],
        "drives": {"elbow": {
            "motor": {"continuous_torque": 0.3, "peak_torque": 0.5, "max_speed": 300.0,
                      "rotor_inertia": 1e-5, **assumed},
            "gearbox": {"ratio": 20.0, "efficiency": 0.9, "stiffness": 5000.0, **assumed}}}}
    return MechanicalModel.from_dict(raw, base.directory)


def study(model: MechanicalModel, folder: Path) -> dict[str, Any]:
    config = ExperimentConfig.model_validate({
        "name": folder.name,
        "task": {"type": "static_hold", "pose": {"elbow": 0.0}, "duration": 0.3},
        "sampling": {"method": "monte_carlo", "samples": SAMPLES, "seed": 11},
        "constraints": [
            {"name": "turns", "metric": "min_running_gap", "op": ">=", "limit": 0.0},
            {"name": "tip", "metric": "ee_error_final", "op": "<=", "limit": TIP_LIMIT}]})
    exp = Experiment.create(model, config, folder)
    exp.run(model)
    rows = exp.results()
    x, metrics, _ = exp.metric_matrix()
    summary = summarise(exp.manifest, rows)
    gap = min(rows, key=lambda r: r["metrics"]["min_running_gap"])
    return {"rows": rows, "pass": summary["all_constraints"], "worst": gap,
            "tip": summary["metrics"]["ee_error_final"],
            "binds": sum(not r["constraints"]["turns"]["passed"] for r in rows) / len(rows),
            "off": sum(not r["constraints"]["tip"]["passed"] for r in rows) / len(rows),
            "drivers": rank_correlation(exp.names, x, metrics["min_running_gap"]),
            "both_ways": symmetric_effects(exp.names, x, metrics["min_running_gap"])}


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = import_and_build(Path(tmp))
        moving = next(c for c in base.inventory["components"] if c["body"] == "arm")
        designs = {"as drawn": (9.99, 0.10), "looser fit": (9.98, 0.10),
                   "cheek B on dowel pins": (9.99, 0.02)}
        found = {name: study(design(base, copy.copy(j), c), Path(tmp) / name.replace(" ", "_"))
                 for name, (j, c) in designs.items()}
        worst = found["as drawn"]["worst"]
        made = regenerate(design(base, *designs["as drawn"]), worst["values"]).report

    out = ["# Why do some of these hinges bind?", "",
           "Generated by `hinge_study.py`. The parts, tolerances and drive are invented for the "
           "example: the numbers show the method, not a product. Simulation, not hardware.", "",
           f"Moving mass from the STEP solid: {moving['mass_kg'] * 1e3:.1f} g. Each design: "
           f"{SAMPLES} virtual assemblies (Monte Carlo, seed 11), arm held horizontal. An "
           f"assembly passes when both trunnions can turn and the tip is within "
           f"{TIP_LIMIT * 1e3:g} mm.", "",
           "| Design | Passes | 95 % interval | Binds | Tip error above the limit | Tip error, "
           "median | 95th percentile |", "|---|---:|---:|---:|---:|---:|---:|"]
    for name, r in found.items():
        p = r["pass"]
        lo, hi = p["interval"]
        out.append(f"| {name} | {100 * p['pass_fraction']:.1f} % | {100 * lo:.1f} to "
                   f"{100 * hi:.1f} % | {100 * r['binds']:.1f} % "
                   f"| {100 * r['off']:.1f} % | {1e3 * r['tip']['p50']:.3f} mm "
                   f"| {1e3 * r['tip']['p95']:.3f} mm |")
    drawn = found["as drawn"]
    size = {r["parameter"]: r["rho_size"] for r in drawn["both_ways"]}
    out += ["", "What drives the smallest gap in the design as drawn (Spearman rank correlation, "
            "with the value and with its distance from the middle):", "",
            "| Tolerance | with the value | with the distance from the middle |",
            "|---|---:|---:|"]
    order = sorted(drawn["drivers"], key=lambda d: -max(abs(d["rho"]),
                                                       abs(size.get(d["parameter"], 0.0))))
    out += [f"| {d['parameter']} | {d['rho']:+.2f} | "
            + (f"**{size[d['parameter']]:+.2f}** |" if d["parameter"] in size else "- |")
            for d in order]
    out += ["", "The position of cheek B matters most, but an error to the left does as much harm "
            "as one to the right, so the ordinary ranking puts it last."]
    out += ["", "## The tightest assembly, on the real solids", "",
            "The parts of that one assembly, changed on the B-rep and measured:", "",
            "| Fit | Bore (mm) | Trunnion (mm) | Clearance (um) | Smallest gap (um) |",
            "|---|---:|---:|---:|---:|"]
    for f in made["fits"]:
        out.append(f"| {f['fit']} | {f['bore_mm']:.4f} | {f['shaft_mm']:.4f} "
                   f"| {1e3 * f['clearance_mm']:.1f} | {1e3 * f['gap_mm']:+.1f} |")
    seat = next(f for f in made["features"] if f["feature"] == SEAT_B)
    x_um, y_um = (1e3 * v for v in seat["measured"]["offset_mm"])
    out += ["", f"Both diameters clear, and it still binds: the bore of cheek B is "
            f"({x_um:+.0f}, {y_um:+.0f}) um off its place, which tilts the axis through the two "
            "bores against each bore. A looser fit turns more often but points no better, "
            "because the tip follows the axis. Locating cheek B fixes both.", ""]
    (HERE / "results.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
