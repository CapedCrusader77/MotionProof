"""A linear axis that misses its accuracy: which upgrade is worth buying?

A synthetic axis (a ram in two bushings, a 5 mm ball screw, a tool 55 mm below the ram) is imported
from STEP and toleranced: the position of the second bushing block, the lead and wobble of the
screw, the play and stiffness of the nut, friction, and a screw that warms up by 0 to 10 K. Then the
usual upgrades are compared on 500 virtual axes each:

* as drawn: rolled C7 screw, a nut with play, block B located by its screws to +-0.03 mm,
* ground screw: C3 lead, less wobble,
* preloaded nut: no play, more friction,
* linear scale: a 1 um scale on the ram closes the loop,
* block B on dowel pins: located to +-0.005 mm,
* dowel pins and linear scale together.

Run from the repository root:  uv run python examples/linear_axis/axis_study.py
Writes examples/linear_axis/results.md. The parts, tolerances and drive are invented for the
example; the numbers show the method, not a product.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from motionproof import services
from motionproof.cad.mechanism import MechanismRequest, find_pairs
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.reference.slide import write_slide_step
from motionproof.sensitivity.analysis import rank_correlation, symmetric_effects
from motionproof.statistics.robustness import summarise

HERE = Path(__file__).parent
SEAT_B = "solid_002_seat_1"
LIMIT = 0.06e-3
SAMPLES = int(sys.argv[1]) if len(sys.argv) > 1 else 500
ASSUMED = {"source": "invented for the example", "confidence": "assumed"}
C7, C3 = 52e-3 / 0.300, 8e-3 / 0.300        # mm of lead error per m of travel (ISO 3408-3)


def tolerance(tid: str, low: float, high: float, unit: str, component: str = "screw",
              **over: Any) -> dict[str, Any]:
    nominal = 0.0 if low < 0 < high else (low + high) / 2
    return {"id": tid, "component": component, "parameter": tid.replace("_", " "),
            "category": "mechanical", "nominal": nominal, "lower": low - nominal,
            "upper": high - nominal, "unit": unit,
            "distribution": {"type": "uniform", "low": low, "high": high}, **ASSUMED} | over


def import_and_build(folder: Path) -> MechanicalModel:
    """STEP file in, sliding model out. Mass, inertia and the axis come from the solids."""
    step = write_slide_step(folder / "slide.step")
    model, _ = services.import_to_directory(step, folder / "slide", "Example linear axis")
    request = yaml.safe_load((HERE / "mechanism.yaml").read_text(encoding="utf-8"))
    request["bodies"][0]["pairs"] = [p["id"] for p in find_pairs(model.inventory)]

    def save(raw: dict[str, Any]) -> MechanicalModel:
        built = MechanicalModel.from_dict(raw, model.directory)
        built.save()
        return built

    return services.apply_mechanism(model, MechanismRequest.model_validate(request), save)


def design(base: MechanicalModel, *, block: float = 0.03, lead: float = C7, wobble: float = 4.0,
           play: tuple[float, float] = (5.0, 20.0), friction: tuple[float, float] = (8.0, 15.0),
           scale: bool = False) -> MechanicalModel:
    raw = base.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    position = {"feature": SEAT_B, "category": "geometric"}
    raw |= {
        "synthetic": True,
        "tolerances": [
            tolerance("block_B_side", -block, block, "mm", "solid_002", **position,
                      characteristic="position_x"),
            tolerance("block_B_height", -block, block, "mm", "solid_002", **position,
                      characteristic="position_y"),
            tolerance("screw_lead", -lead, lead, "mm/m", characteristic="lead"),
            tolerance("screw_wobble", 0.0, wobble, "um", characteristic="lead"),
            tolerance("nut_play", *play, "um", "nut", characteristic="backlash"),
            tolerance("stiffness", 3e7, 5e7, "N/m", characteristic="stiffness"),
            tolerance("friction", *friction, "N", "bushings", characteristic="friction")],
        # what the position of block B does to the solid; the ram follows the line through both bores
        "geometry_effects": [
            {"tolerance": "block_B_side", "feature": SEAT_B, "parameter": "offset_x"},
            {"tolerance": "block_B_height", "feature": SEAT_B, "parameter": "offset_y"}],
        # what the others do to the drive train
        "effects": [{"tolerance": t, "joint": "x", "target": target, "mode": "set"} for t, target in (
            ("screw_lead", "lead_error"), ("screw_wobble", "periodic_error"),
            ("nut_play", "backlash"), ("stiffness", "stiffness"), ("friction", "friction"))],
        "drives": {"x": {
            "motor": {"continuous_torque": 0.3, "peak_torque": 0.9, "max_speed": 400.0,
                      "rotor_inertia": 2e-5, **ASSUMED},
            "gearbox": {"ratio": 1.0, "travel_per_rev": 0.005, "thermal_expansion": 11.7e-6,
                        "efficiency": 0.9, "stiffness": 4e7, "damping_ratio": 0.2, **ASSUMED},
            "controller": {"bandwidth": 80.0, **({"feedback": "output", "encoder_counts": 1_000_000}
                                                 if scale else {})}}}}
    return MechanicalModel.from_dict(raw, base.directory)


def study(model: MechanicalModel, folder: Path) -> dict[str, Any]:
    config = ExperimentConfig.model_validate({
        "name": folder.name,
        # out to the end of the stroke and back to the middle, so the nut's play shows both ways
        "task": {"type": "workspace_sweep", "poses": [{"x": 0.0}, {"x": 0.1}, {"x": 0.05}],
                 "move_time": 0.6, "settle": 0.4, "pre_settle": 0.05},
        "sampling": {"method": "monte_carlo", "samples": SAMPLES, "seed": 5},
        "operating": {"temperature_change": {"type": "uniform", "low": 0.0, "high": 10.0}},
        "constraints": [{"name": "tool", "metric": "ee_error_max", "op": "<=", "limit": LIMIT}]})
    exp = Experiment.create(model, config, folder)
    exp.run()
    x, metrics, _ = exp.metric_matrix()
    summary = summarise(exp.manifest, exp.results())
    return {"pass": summary["all_constraints"], "tool": summary["metrics"]["ee_error_max"],
            "travel": summary["metrics"]["travel_error_max"],
            "drivers": rank_correlation(exp.names, x, metrics["ee_error_max"]),
            "both_ways": symmetric_effects(exp.names, x, metrics["ee_error_max"])}


def main() -> None:
    designs: dict[str, dict[str, Any]] = {
        "as drawn": {},
        "ground C3 screw": {"lead": C3, "wobble": 1.5},
        "preloaded nut": {"play": (0.0, 0.5), "friction": (15.0, 30.0)},
        "1 um linear scale": {"scale": True},
        "block B on dowel pins": {"block": 0.005},
        "dowel pins and linear scale": {"block": 0.005, "scale": True}}
    with tempfile.TemporaryDirectory() as tmp:
        base = import_and_build(Path(tmp))
        ram = next(c for c in base.inventory["components"] if c["body"] == "ram")
        found = {name: study(design(base, **change), Path(tmp) / name.replace(" ", "_"))
                 for name, change in designs.items()}

    out = ["# A linear axis that misses its accuracy: which upgrade is worth buying?", "",
           "Generated by `axis_study.py`. The parts, tolerances and drive are invented for the "
           "example: the numbers show the method, not a product. Simulation, not hardware.", "",
           f"A ram of {ram['mass_kg'] * 1e3:.0f} g slides 100 mm in two bushings, driven by a 5 mm "
           f"ball screw; the tool sits 55 mm below it. Each design: {SAMPLES} virtual axes (Monte "
           "Carlo, seed 5) with the screw 0 to 10 K warm. An axis passes when the tool is within "
           f"{LIMIT * 1e3:g} mm of its place at the end and in the middle of the stroke, "
           "approached from both sides.", "",
           "| Design | Passes | 95 % interval | Tool error, median | 95th percentile | of which "
           "along the travel, 95th percentile |", "|---|---:|---:|---:|---:|---:|"]
    for name, r in found.items():
        p, (lo, hi) = r["pass"], r["pass"]["interval"]
        out.append(f"| {name} | {100 * p['pass_fraction']:.1f} % | {100 * lo:.1f} to "
                   f"{100 * hi:.1f} % | {1e6 * r['tool']['p50']:.0f} um "
                   f"| {1e6 * r['tool']['p95']:.0f} um | {1e6 * r['travel']['p95']:.0f} um |")
    drawn = found["as drawn"]
    size = {r["parameter"]: r["rho_size"] for r in drawn["both_ways"]}
    order = sorted(drawn["drivers"], key=lambda d: -max(abs(d["rho"]),
                                                        abs(size.get(d["parameter"], 0.0))))
    out += ["", "What drives the tool error of the axis as drawn (Spearman rank correlation, with "
            "the value and with its distance from the middle):", "",
            "| Input | with the value | with the distance from the middle |", "|---|---:|---:|"]
    out += [f"| {d['parameter'].removeprefix('op.')} | {d['rho']:+.2f} | "
            + (f"**{size[d['parameter']]:+.2f}** |" if d["parameter"] in size else "- |")
            for d in order]
    lever = (82 + 45 + 100) / 90
    out += ["", "Every upgrade of the screw, the nut or the measuring system acts along the travel. "
            "The largest error is across it: the ram follows the line through its two bushings, and "
            f"at full stroke the tool is {lever:.1f} times as far from block A as block B is, so an "
            f"error of block B arrives {lever:.1f} times larger. No encoder on the ram sees it. "
            "Locating block B costs two dowel pins. Only then does the scale pay: it takes the 95th "
            f"percentile from {1e6 * found['block B on dowel pins']['tool']['p95']:.0f} to "
            f"{1e6 * found['dowel pins and linear scale']['tool']['p95']:.0f} um.", ""]
    (HERE / "results.md").write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
