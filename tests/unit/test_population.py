"""The population of an experiment as columns, and inspection gates on it.

The gates are checked against a pass rate that can be written down: one uniform dimension, and an
assembly that passes when that dimension is below a limit. Sorting then changes the pass rate from
the share of the zone below the limit to the share of the band below it.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.experiments.runner import Experiment, ExperimentConfig, ExperimentError
from motionproof.model import MechanicalModel
from motionproof.statistics import population
from motionproof.statistics.population import (
    Gate,
    Match,
    behind_gates,
    suggest,
    suggest_matches,
    verify,
)
from tests.conftest import single_joint_dict


def made_up(tmp_path: Path, design: np.ndarray, names: list[str], ok: np.ndarray,
            spec: dict[str, Any], method: str = "monte_carlo") -> Experiment:
    """An experiment with these rows and verdicts: only the statistics are under test here."""
    manifest = {
        "schema": "motionproof.experiment/1", "id": "EXP_T", "name": "made up", "created": "",
        "model": {"name": "m", "synthetic": True, "fingerprint": "", "fidelity": "", "spec": spec,
                  "directory": str(tmp_path)},
        "config": {"name": "made up", "task": {"type": "static_hold", "pose": {}},
                   "sampling": {"method": method, "samples": len(design)},
                   "constraints": [{"name": "error", "metric": "ee_error_final", "op": "<=",
                                    "limit": 1.0}]},
        "design": {"names": names, "values": design.tolist(), "replicate": [0] * len(design),
                   "independent": method == "monte_carlo", "notes": []}}
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    rows = [{"id": f"S{i + 1:06d}", "index": i, "replicate": 0, "valid": True, "passed": bool(p),
             "failures": [] if p else [{"category": "positioning", "severity": "x"}],
             "metrics": {"ee_error_final": 0.5 if p else 2.0}, "values": {}, "out_of_spec": [],
             "constraints": {"error": {"passed": bool(p)}}}
            for i, p in enumerate(ok)]
    (tmp_path / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return Experiment.open(tmp_path)


def tolerance(name: str, low: float, high: float, dist: dict[str, Any] | None = None
              ) -> dict[str, Any]:
    mid = (low + high) / 2
    return {"id": name, "component": "part", "parameter": name, "characteristic": "other",
            "category": "mechanical", "nominal": mid, "lower": low - mid, "upper": high - mid,
            "unit": "mm", "distribution": dist or {"type": "uniform", "low": low, "high": high},
            "source": "test", "confidence": "assumed"}


@pytest.fixture()
def spec() -> dict[str, Any]:
    return single_joint_dict() | {
        "effects": [], "tolerances": [tolerance("x", 0.0, 1.0), tolerance("y", 0.0, 1.0)]}


def test_a_gate_gives_the_pass_rate_of_the_parts_it_lets_through(tmp_path: Path, spec) -> None:
    # passes when x <= 0.7: 70 % of the zone, and 0.7 / 0.8 = 87.5 % of a band from 0 to 0.8
    rng = np.random.default_rng(1)
    design = rng.random((20_000, 2))
    exp = made_up(tmp_path, design, ["x", "y"], design[:, 0] <= 0.7, spec)
    out = behind_gates(exp, [Gate(tolerance="x", high=0.8)])
    assert out["without"]["pass_fraction"] == pytest.approx(0.70, abs=0.01)
    assert out["pass_fraction"] == pytest.approx(0.875, abs=0.01)
    lo, hi = out["interval"]
    assert lo < 0.875 < hi and hi - lo < 0.02
    # what the gate accepts comes from the distribution, not from the sample
    assert out["gates"][0]["accepted"] == pytest.approx(0.8, abs=1e-9)
    # a gate on a dimension that has nothing to do with it changes nothing
    other = behind_gates(exp, [Gate(tolerance="y", low=0.25, high=0.75)])
    assert other["pass_fraction"] == pytest.approx(0.70, abs=0.02)
    assert other["scenarios"] == int(np.sum((design[:, 1] >= 0.25) & (design[:, 1] <= 0.75)))


def test_gates_are_counted_on_the_rows_and_join(tmp_path: Path, spec) -> None:
    grid = np.array([[a, b] for a in np.linspace(0.05, 0.95, 10)
                     for b in np.linspace(0.05, 0.95, 10)])
    exp = made_up(tmp_path, grid, ["x", "y"], grid.sum(axis=1) <= 1.0, spec)
    gates = [Gate(tolerance="x", low=0.1, high=0.5), Gate(tolerance="y", high=0.6)]
    out = behind_gates(exp, gates)
    inside = (grid[:, 0] >= 0.1) & (grid[:, 0] <= 0.5) & (grid[:, 1] <= 0.6)
    assert out["scenarios"] == int(inside.sum())
    assert out["passed"] == int((inside & (grid.sum(axis=1) <= 1.0)).sum())
    assert not out["notes"]


def test_the_accepted_share_follows_the_distribution(tmp_path: Path, spec) -> None:
    normal = {"type": "normal", "mean": 0.5, "std": 0.1}
    raw = spec | {"tolerances": [tolerance("x", 0.0, 1.0, normal), tolerance("y", 0.0, 1.0)]}
    exp = made_up(tmp_path, np.random.default_rng(0).random((50, 2)), ["x", "y"],
                  np.ones(50, dtype=bool), raw)
    one = behind_gates(exp, [Gate(tolerance="x", low=0.4, high=0.6)])["gates"][0]
    assert one["accepted"] == pytest.approx(math.erf(1 / math.sqrt(2)), abs=1e-9)  # one sigma
    half = behind_gates(exp, [Gate(tolerance="x", low=0.5)])["gates"][0]
    assert half["accepted"] == pytest.approx(0.5, abs=1e-9)


def test_a_suggested_gate_is_judged_on_scenarios_it_was_not_chosen_on(tmp_path: Path, spec
                                                                       ) -> None:
    rng = np.random.default_rng(3)
    design = rng.random((4000, 2))
    exp = made_up(tmp_path, design, ["x", "y"], design[:, 0] <= 0.7, spec)
    out = suggest(exp, accept=0.7)
    best = out["gates"][0]
    assert best["tolerance"] == "x" and best["low"] is None
    assert best["high"] == pytest.approx(0.7, abs=0.02)
    assert best["pass_fraction"] == pytest.approx(1.0, abs=0.02)
    assert best["gain"] == pytest.approx(0.3, abs=0.03)
    # verdicts that have nothing to do with the dimensions: no gate may look useful. Judged on the
    # scenarios it was chosen on, the best band of 200 would gain about 8 points.
    (tmp_path / "n").mkdir()
    noise = made_up(tmp_path / "n", rng.random((400, 2)), ["x", "y"], rng.random(400) < 0.7, spec)
    gains = [g["gain"] for g in suggest(noise, accept=0.6)["gates"]]
    assert all(abs(g) < 0.08 for g in gains)


def test_what_cannot_be_sorted_is_refused(tmp_path: Path, spec) -> None:
    design = np.random.default_rng(0).random((60, 2))
    ok = np.ones(60, dtype=bool)
    exp = made_up(tmp_path, design, ["x", "y"], ok, spec)
    with pytest.raises(ExperimentError, match="not a tolerance"):
        behind_gates(exp, [Gate(tolerance="op.payload_mass", high=0.2)])
    with pytest.raises(ExperimentError, match="one gate per tolerance"):
        behind_gates(exp, [Gate(tolerance="x", high=0.5), Gate(tolerance="x", low=0.1)])
    with pytest.raises(ValueError, match="low must be below high"):
        Gate(tolerance="x", low=0.5, high=0.5)
    with pytest.raises(ValueError, match="needs a lower or an upper bound"):
        Gate(tolerance="x")
    narrow = behind_gates(exp, [Gate(tolerance="x", low=0.5, high=0.55)])
    assert "verify with fresh" in narrow["notes"][0]
    (tmp_path / "l").mkdir()
    lhs = made_up(tmp_path / "l", design, ["x", "y"], ok, spec, "latin_hypercube")
    with pytest.raises(ExperimentError, match="not independent draws"):
        behind_gates(lhs, [Gate(tolerance="x", high=0.5)])


def test_correlated_dimensions_are_named(tmp_path: Path, spec) -> None:
    raw = spec | {"correlations": [{"parameters": ["x", "y"], "coefficient": 0.6,
                                    "basis": "assumed"}]}
    exp = made_up(tmp_path, np.random.default_rng(0).random((60, 2)), ["x", "y"],
                  np.ones(60, dtype=bool), raw)
    note = behind_gates(exp, [Gate(tolerance="x", high=0.9)])["notes"][0]
    assert "y is correlated with x" in note
    both = [Gate(tolerance="x", high=0.9), Gate(tolerance="y", high=0.9)]
    assert not behind_gates(exp, both)["notes"]


def test_a_dimension_held_at_one_value_is_shown_with_it(tmp_path: Path, spec) -> None:
    exp = made_up(tmp_path, np.random.default_rng(0).random((12, 2)), ["x", "y"],
                  np.ones(12, dtype=bool), spec)
    exp.manifest["config"]["fixed"] = {"x": 0.25}
    exp = Experiment(tmp_path, exp.manifest)
    values = population.columns(exp, values=True)["values"]
    assert values["x"] == [0.25] * 12 and len(set(values["y"])) == 12


def test_columns_hold_every_scenario(tmp_path: Path, spec) -> None:
    design = np.random.default_rng(0).random((12, 2))
    ok = design[:, 0] <= 0.5
    exp = made_up(tmp_path, design, ["x", "y"], ok, spec)
    out = population.columns(exp, values=True)
    assert out["ids"][0] == "S000001" and len(out["ids"]) == 12
    assert out["passed"] == ok.tolist()
    assert out["metrics"] == {"ee_error_final": [0.5 if p else 2.0 for p in ok]}
    assert out["values"]["x"] == pytest.approx(design[:, 0], rel=1e-7)
    assert out["categories"][int(np.argmin(ok))] == ["positioning"]


def test_fresh_scenarios_confirm_what_the_stored_ones_say(single_joint: Any, tmp_path: Path) -> None:
    """Backlash is uniform from 0 to 20 mrad and must stay below 10: half pass. A gate at 12.5 mrad
    lets 10 / 12.5 = 80 % pass, by the stored scenarios and by new simulations."""
    model: MechanicalModel = single_joint()
    config = ExperimentConfig.model_validate({
        "name": "gate", "task": {"type": "static_hold", "pose": {"j": 0.0}, "duration": 0.05},
        "sampling": {"samples": 60, "seed": 4},
        "constraints": [{"name": "play", "metric": "backlash", "op": "<=", "limit": 0.010}]})
    exp = Experiment.create(model, config, tmp_path / "exp")
    exp.run(workers=1)
    gate = [Gate(tolerance="backlash_tol", high=0.0125)]
    stored, fresh = behind_gates(exp, gate), verify(exp, gate, samples=60, seed=1)
    assert fresh["status"] == "completed" and fresh["scenarios"] == 60
    for out in (stored, fresh):
        lo, hi = out["interval"]
        assert lo < 0.8 < hi
    assert stored["without"]["interval"][0] < 0.5 < stored["without"]["interval"][1]
    # the fresh ones are other scenarios than the stored ones, and the same again on request
    assert verify(exp, gate, samples=60, seed=1)["passed"] == fresh["passed"]
    with pytest.raises(ExperimentError, match="widen them"):
        verify(exp, [Gate(tolerance="backlash_tol", low=0.01, high=0.01 + 1e-9)], samples=20)


def test_the_motion_of_a_run_shows_the_lost_motion(single_joint: Any) -> None:
    """The actual body is turned against the nominal one by exactly the error that the trace holds.
    Friction brings the output to rest inside the dead band, so the error at the end stands."""
    model: MechanicalModel = single_joint(gravity=False, friction=0.05)
    variant = model.variant({"backlash_tol": 0.02})
    from motionproof.simulation.tasks import PointToPoint

    res = model.engine.run(variant, PointToPoint(start={"j": 0.0}, target={"j": 1.0}, duration=0.4,
                                                    settle=1.5),
                           keep_trace=True)
    out = model.engine.motion(variant, res.trace, frames=50)
    assert len(out["t"]) == 50 and out["t"][-1] == res.trace["t"][-1]

    def angle(which: str, i: int) -> float:
        w, _, y, _ = out[which]["bodies"]["arm"]["quat"][i]
        return -2 * math.atan2(y, w)  # the joint turns about -y
    assert angle("nominal", -1) == pytest.approx(1.0, abs=1e-6)
    assert angle("actual", -1) == pytest.approx(res.trace["q_out"][-1], abs=1e-6)
    tool = np.array(out["actual"]["tool"][-1]) - np.array(out["nominal"]["tool"][-1])
    assert np.linalg.norm(tool) == pytest.approx(res.trace["ee_error"][-1], rel=1e-4)
    assert np.linalg.norm(tool) > 1e-3  # millimetres, not rounding


def _phi(z: float) -> float:
    return math.exp(-z * z / 2) / math.sqrt(2 * math.pi)


def _area(z: float) -> float:
    """The integral of the normal distribution function from minus infinity to z."""
    return z * 0.5 * (1 + math.erf(z / math.sqrt(2))) + _phi(z)


def test_a_gauge_with_an_error_by_formula(tmp_path: Path, spec) -> None:
    """Parts uniform from 0 to 1, good up to 0.7, and a gate exactly there. A part of size x is
    accepted with probability F((0.7 - x) / s), whose integrals are known."""
    s = 0.05
    design = np.random.default_rng(1).random((40_000, 2))
    exp = made_up(tmp_path, design, ["x", "y"], design[:, 0] <= 0.7, spec)
    out = behind_gates(exp, [Gate(tolerance="x", high=0.7, uncertainty=2 * s)])
    accepted = s * (_area(0.7 / s) - _area(-0.3 / s))
    good = s * (_area(0.7 / s) - _area(0.0))
    gate = out["gates"][0]
    assert gate["accepted"] == pytest.approx(accepted, abs=1e-4)
    assert gate["wrongly_accepted"] == pytest.approx(accepted - good, abs=1e-4)
    assert gate["wrongly_refused"] == pytest.approx(0.7 - good, abs=1e-4)
    assert good / accepted == pytest.approx(0.9716, abs=1e-3)
    assert out["pass_fraction"] == pytest.approx(good / accepted, abs=0.003)
    assert out["interval"][0] < good / accepted < out["interval"][1]
    # the effective number: (sum w)^2 / sum w^2, where the integral of F^2 is 0.7 - s / sqrt(pi)
    assert out["scenarios"] == pytest.approx(
        40_000 * 0.7**2 / (0.7 - s / math.sqrt(math.pi)), rel=0.01)
    exact = behind_gates(exp, [Gate(tolerance="x", high=0.7)])
    assert exact["pass_fraction"] == 1.0 and "wrongly_accepted" not in exact["gates"][0]


def test_a_band_far_from_all_parts_holds_none(tmp_path: Path, spec) -> None:
    exp = made_up(tmp_path, np.random.default_rng(1).random((50, 2)), ["x", "y"],
                  np.ones(50, dtype=bool), spec)
    # the last one leaves weights whose sum is not zero but whose squares are
    for low, error in ((3.0, 0.0), (3.0, 0.02), (2.0, 0.055)):
        out = behind_gates(exp, [Gate(tolerance="x", low=low, uncertainty=error)])
        assert out["scenarios"] == 0 and out["pass_fraction"] is None and out["interval"] is None


def test_matched_classes_by_geometry(tmp_path: Path, spec) -> None:
    """Shaft and bore uniform over the same zone, good when they differ by at most a third of it.
    At random 1 - (2/3)^2 = 5/9 are. In three classes, like with like, all are. Mated the wrong way
    round only the middle class is good: one third."""
    design = np.random.default_rng(2).random((20_000, 2))
    exp = made_up(tmp_path, design, ["x", "y"], np.abs(design[:, 0] - design[:, 1]) <= 1 / 3, spec)
    alike = behind_gates(exp, [], [Match(tolerances=("x", "y"), classes=3)])
    assert alike["without"]["pass_fraction"] == pytest.approx(5 / 9, abs=0.01)
    assert alike["pass_fraction"] == 1.0
    assert alike["scenarios"] == pytest.approx(20_000 / 3, rel=0.03)
    assert alike["matches"][0]["edges"]["x"] == pytest.approx([1 / 3, 2 / 3])
    wrong = behind_gates(exp, [], [Match(tolerances=("x", "y"), classes=3, opposed=True)])
    assert wrong["pass_fraction"] == pytest.approx(1 / 3, abs=0.02)


def test_the_pair_that_matters_is_found_with_its_order(tmp_path: Path, spec) -> None:
    raw = spec | {"tolerances": [tolerance(n, 0.0, 1.0) for n in "xyzw"]}
    design = np.random.default_rng(3).random((3000, 4))
    # x and z add up; y and w have nothing to do with it
    exp = made_up(tmp_path, design, list("xyzw"), design[:, 0] + design[:, 2] <= 4 / 3, raw)
    out = suggest_matches(exp, 3)
    best = out["matches"][0]
    assert best["tolerances"] == ["x", "z"] and best["opposed"] and not best["fit"]
    assert best["pass_fraction"] == 1.0 and out["without"] == pytest.approx(7 / 9, abs=0.03)
    assert all(abs(m["gain"]) < 0.09 for m in out["matches"][1:])
    with pytest.raises(ExperimentError, match="too few"):
        suggest_matches(made_up(tmp_path, design[:100], list("xyzw"), np.ones(100, bool), raw), 3)


def test_what_cannot_be_matched_is_refused(tmp_path: Path, spec) -> None:
    raw = spec | {"tolerances": [
        tolerance("x", 0.0, 1.0), tolerance("y", 0.0, 1.0),
        tolerance("d", 0.0, 1.0, {"type": "discrete", "values": [0.0, 1.0]})]}
    exp = made_up(tmp_path, np.random.default_rng(0).random((60, 3)), ["x", "y", "d"],
                  np.ones(60, dtype=bool), raw)
    with pytest.raises(ValueError, match="two different"):
        Match(tolerances=("x", "x"))
    with pytest.raises(ExperimentError, match="too few different values"):
        behind_gates(exp, [], [Match(tolerances=("x", "d"), classes=3)])
    with pytest.raises(ExperimentError, match="not a tolerance"):
        behind_gates(exp, [], [Match(tolerances=("x", "nothing"))])
    with pytest.raises(ExperimentError, match="either gated or matched"):
        behind_gates(exp, [Gate(tolerance="x", high=0.5)], [Match(tolerances=("x", "y"))])
    with pytest.raises(ExperimentError, match="one other only"):
        behind_gates(exp, [], [Match(tolerances=("x", "y")), Match(tolerances=("y", "x"))])


def test_fresh_assemblies_of_matched_parts_and_a_poor_gauge(tmp_path: Path) -> None:
    """Two contributions to the backlash, each uniform from 0 to 9 mrad, allowed 12 together:
    7/9 pass at random, all of them when large is mated with small in three classes."""
    from tests.conftest import SINGLE_XML

    raw = single_joint_dict()
    one = raw["tolerances"][0] | {"upper": 0.009,
                                  "distribution": {"type": "uniform", "low": 0.0, "high": 0.009}}
    raw["tolerances"] = [one | {"id": n} for n in ("a", "b")]
    raw["effects"] = [{"tolerance": n, "joint": "j", "target": "backlash"} for n in ("a", "b")]
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    config = ExperimentConfig.model_validate({
        "name": "match", "task": {"type": "static_hold", "pose": {"j": 0.0}, "duration": 0.05},
        "sampling": {"samples": 90, "seed": 4},
        "constraints": [{"name": "play", "metric": "backlash", "op": "<=", "limit": 0.012}]})
    exp = Experiment.create(MechanicalModel.from_dict(raw, tmp_path), config, tmp_path / "exp")
    exp.run(workers=1)
    pair = [Match(tolerances=("a", "b"), opposed=True)]
    assert behind_gates(exp, [], pair)["pass_fraction"] == 1.0
    fresh = verify(exp, [], 40, 1, pair)
    assert fresh["passed"] == fresh["scenarios"] == 40 and fresh["matches"][0]["opposed"]
    # a gauge as wide as the zone sorts nothing: about as many pass as without a gate
    blind = verify(exp, [Gate(tolerance="a", high=0.003, uncertainty=10.0)], 90, 1)
    sharp = verify(exp, [Gate(tolerance="a", high=0.003)], 90, 1)
    assert sharp["pass_fraction"] == 1.0 and blind["interval"][0] < 7 / 9 < blind["interval"][1]
