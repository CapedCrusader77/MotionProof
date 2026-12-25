"""The error budget by mechanism, against machines whose budget can be written down.

One arm on one gearbox. Held level, its load W = m g L rests on one flank of the backlash b and
winds up the spring k, so the tool is off by L (b/2 + W/k). Reversed without gravity, its lost
motion is b + 2 fc/k. A joint axis tilted by t about the vertical moves the tool by L t.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.sensitivity.mechanisms import PACES, RIGID, error_budget, over_population
from motionproof.simulation.tasks import Reversal, StaticHold
from tests.conftest import ARM_LENGTH, ARM_MASS, SINGLE_XML, single_joint_dict

G, K = 9.81, 2000.0
W = ARM_MASS * G * ARM_LENGTH


def rows(budget: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {m["key"]: m for m in budget["mechanisms"]}


def test_backlash_and_windup_of_a_held_load_add_up(single_joint) -> None:  # type: ignore[no-untyped-def]
    b = 0.01
    out = error_budget(single_joint(backlash=b), StaticHold(pose={"j": 0.0}, duration=0.3))
    got = rows(out)
    assert out["status"] == "completed" and set(got) == {"backlash", "windup"}
    e = "ee_error_final"
    assert out["metrics"][e] == pytest.approx(ARM_LENGTH * (b / 2 + W / K), rel=2e-3)
    assert got["backlash"]["without"][e] == pytest.approx(ARM_LENGTH * W / K, rel=2e-3)
    rigid = ARM_LENGTH * (b / 2 + W / (RIGID * K))
    assert got["windup"]["without"][e] == pytest.approx(rigid, rel=2e-3)
    # nothing acts together here: each alone is the whole without the other
    assert got["backlash"]["alone"][e] == pytest.approx(rigid, rel=2e-3)
    assert got["windup"]["alone"][e] == pytest.approx(ARM_LENGTH * W / K, rel=2e-3)
    assert out["ideal"][e] == pytest.approx(ARM_LENGTH * W / (RIGID * K), rel=0.02)
    assert got["backlash"]["joints"]["j"] == [{"name": "dead band", "value": b, "unit": "rad"}]
    assert out["joints"] == []  # one joint: a budget by joint says nothing


def test_friction_needs_the_spring_to_make_lost_motion(single_joint) -> None:  # type: ignore[no-untyped-def]
    b, fc = 0.004, 2.0
    model = single_joint(gravity=False, friction=fc, backlash=b)
    got = rows(error_budget(model, Reversal(target={"j": 0.5}, joint="j")))
    lost = {k: (m["without"]["lost_motion"], m["alone"]["lost_motion"]) for k, m in got.items()}
    assert lost["backlash"][0] == pytest.approx(2 * fc / K, rel=0.06)
    # without friction and weight the arm floats in the dead band: it only stays inside
    assert -5e-5 <= lost["friction"][0] <= b + 5e-5
    assert -5e-5 <= lost["backlash"][1] <= b + 5e-5
    # either cure takes the friction windup away, so its share appears twice ...
    assert lost["windup"][0] == pytest.approx(b + 2 * fc / (RIGID * K), rel=0.03)
    # ... and neither makes any alone (a tenth of the windup is left with the stiffer gearbox)
    assert 0.0 <= lost["friction"][1] <= 1.05 * 2 * fc / (RIGID * K)
    assert lost["windup"][1] == pytest.approx(0.0, abs=5e-5)


def test_a_result_that_hangs_on_the_pace_says_so(single_joint) -> None:  # type: ignore[no-untyped-def]
    """Held level, the weight keeps the gears on one flank and a reversal is over in the same place
    at every pace. Upright, the weight has no lever: where the arm stops in the dead band of 20 mrad
    is decided by how it arrives, and only curing the backlash gives a sure result."""
    model = single_joint(friction=0.1, backlash=0.02)
    level, upright = (error_budget(model, Reversal(target={"j": t}, joint="j", payload_mass=0.0))
                      for t in (0.0, math.pi / 2))
    k = "lost_motion"
    assert level["runs"] == upright["runs"] == len(PACES)
    lo, hi = level["range"]["metrics"][k]
    assert hi - lo < 2e-4 and hi < 0.02 * 0.02 + 2 * 0.1 / K + 1e-4
    lo, hi = upright["range"]["metrics"][k]
    assert lo <= upright["metrics"][k] <= hi and hi - lo > 0.002
    lo, hi = rows(upright)["backlash"]["range"]["without"][k]
    assert hi <= 2 * 0.1 / K + 1e-4  # what friction and windup leave, at every pace


def tilted(tmp_path: Path, tilt: float) -> MechanicalModel:
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    raw = single_joint_dict()
    raw["tolerances"].append(raw["tolerances"][0] | {
        "id": "tilt", "parameter": "tilt", "characteristic": "other", "nominal": tilt,
        "lower": -tilt, "upper": tilt,
        "distribution": {"type": "uniform", "low": 0.0, "high": 2 * tilt}})
    raw["effects"].append({"tolerance": "tilt", "joint": "j", "target": "tilt_y", "mode": "set"})
    raw["simulation"]["gravity"] = [0.0, 0.0, 0.0]
    return MechanicalModel.from_dict(raw, tmp_path)


def test_a_tilted_axis_is_a_mechanism_of_its_own(tmp_path: Path) -> None:
    tilt = 0.003
    out = error_budget(tilted(tmp_path, tilt), StaticHold(pose={"j": 0.0}, duration=0.2))
    axis = rows(out)["axis"]
    assert out["metrics"]["ee_error_final"] == pytest.approx(ARM_LENGTH * tilt, rel=1e-3)
    assert axis["alone"]["ee_error_final"] == pytest.approx(ARM_LENGTH * tilt, rel=1e-3)
    assert axis["without"]["ee_error_final"] == pytest.approx(0.0, abs=1e-7)
    assert axis["joints"]["j"][0]["name"] == "tilt"
    # another machine of the same design: the budget follows its values
    half = error_budget(tilted(tmp_path, tilt), StaticHold(pose={"j": 0.0}, duration=0.2),
                        {"tilt": tilt / 2})
    assert half["metrics"]["ee_error_final"] == pytest.approx(ARM_LENGTH * tilt / 2, rel=1e-3)


def test_how_many_assemblies_would_pass_without_a_mechanism(tmp_path: Path,
                                                            single_joint) -> None:  # type: ignore[no-untyped-def]
    """The tool may be off by L (5 mrad + W/k), so a backlash of up to 10 mrad passes. Without
    windup there is room for 2 W/k more of it, and without backlash everything passes."""
    model = single_joint()
    config = ExperimentConfig.model_validate({
        "name": "t", "task": {"type": "static_hold", "pose": {"j": 0.0}, "duration": 0.2},
        "sampling": {"method": "monte_carlo", "samples": 60, "seed": 3},
        "constraints": [{"name": "hold", "metric": "ee_error_final", "op": "<=",
                         "limit": ARM_LENGTH * (0.005 + W / K)}]})
    exp = Experiment.create(model, config, tmp_path / "exp", "EXP_T")
    exp.run(workers=1)
    b = [exp.row(i)["backlash_tol"] for i in range(50)]
    out = over_population(exp, 50)
    assert out["scenarios"] == 50 and out["passed"] == sum(x <= 0.010 for x in b)
    got = rows(out)
    assert set(got) == {"backlash", "windup"}
    assert got["backlash"]["passed"] == 50 and got["backlash"]["fixed"] == 50 - out["passed"]
    assert got["backlash"]["broken"] == 0 and got["backlash"]["p_value"] < 1e-3
    more = sum(x <= 0.010 + 2 * (1 - 1 / RIGID) * W / K for x in b)
    assert got["windup"]["passed"] == more > out["passed"]
    assert got["windup"]["fixed"] == more - out["passed"]
    assert got["windup"]["interval"][0] < got["windup"]["pass_fraction"]
    assert got["windup"]["metrics"]["ee_error_final"]["p95"] < \
        out["metrics"]["ee_error_final"]["p95"]
    assert over_population(exp, 5)["scenarios"] == 5
    # worker processes change the time it takes, not the result
    assert over_population(exp, 50, workers=2) == out
