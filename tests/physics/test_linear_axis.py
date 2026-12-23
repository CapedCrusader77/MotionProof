"""Joints that slide: a carriage on a screw or belt, checked against hand calculations.

One carriage of mass M on a screw of lead p. The motor turns 2 pi / p rad per metre of travel.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.fidelity.static import discrepancy, static_pose
from motionproof.model import MechanicalModel
from motionproof.reference.nema17_arm import write_reference_project
from motionproof.simulation.engine import SimulationError
from motionproof.simulation.tasks import (
    FrequencyResponse,
    PointToPoint,
    RepeatCycles,
    Reversal,
    StaticHold,
    WorkspaceSweep,
)

G = 9.81
M, LEAD, STIFFNESS = 5.0, 5e-3, 2e7  # kg, m/rev, N/m
HEIGHT = 0.1                          # the tool sits this far above the guide, m
PER_METRE = 2 * math.pi / LEAD


def drive(**over: Any) -> dict[str, Any]:
    gearbox = {"ratio": 1.0, "travel_per_rev": LEAD, "efficiency": 1.0, "stiffness": STIFFNESS,
               "damping_ratio": 0.2, "source": "test", "confidence": "assumed"}
    return {"motor": {"continuous_torque": 1.0, "peak_torque": 2.0, "max_speed": 400.0,
                      "rotor_inertia": 3e-5, "source": "test", "confidence": "assumed"},
            "gearbox": gearbox | over.pop("gearbox", {}), "controller": {"bandwidth": 60.0} | over.pop(
                "controller", {})} | over


def axis(tmp_path: Path, direction: str = "1 0 0", effects: dict[str, tuple[str, str]] | None = None,
         **over: Any) -> MechanicalModel:
    """A carriage; ``effects`` maps a target to (unit, nominal value)."""
    (tmp_path / "slide.xml").write_text(f"""<mujoco><compiler angle="radian"/>
<option timestep="0.0005" integrator="implicitfast"/><worldbody>
<body name="carriage"><joint name="x" type="slide" axis="{direction}"/>
<inertial pos="0 0 0" mass="{M}" diaginertia="0.01 0.01 0.01"/></body></worldbody></mujoco>""",
                                       encoding="utf-8")
    raw: dict[str, Any] = {
        "schema": "motionproof.model/1", "name": "slide", "synthetic": True,
        "source": {"kind": "mjcf", "file": "slide.xml"}, "drives": {"x": drive(**over)},
        "end_effector": {"body": "carriage", "offset": [0.0, 0.0, HEIGHT]},
        "simulation": {"timestep": 5e-4}, "tolerances": [], "effects": []}
    for target, (unit, joint) in (effects or {}).items():
        raw["tolerances"].append({
            "id": target, "component": "screw", "parameter": target, "category": "mechanical",
            "nominal": 0.0, "lower": -1.0, "upper": 1.0, "unit": unit,
            "distribution": {"type": "uniform", "low": -1.0, "high": 1.0},
            "source": "test", "confidence": "assumed"})
        raw["effects"].append({"tolerance": target, "joint": joint, "target": target})
    return MechanicalModel.from_dict(raw, tmp_path)


def test_a_vertical_axis_holds_its_weight(tmp_path: Path) -> None:
    """Motor torque M g p / 2 pi; the screw gives way by M g / k."""
    r = axis(tmp_path, "0 0 1").simulate(StaticHold(pose={"x": 0.1}, duration=0.5)).metrics
    assert r["torque_utilisation_peak"] == pytest.approx(M * G / PER_METRE / 2.0, rel=5e-3)
    assert r["travel_error_final"] == pytest.approx(M * G / STIFFNESS, rel=5e-3)
    assert r["ee_error_final"] == pytest.approx(M * G / STIFFNESS, rel=5e-3)


def test_lengths_and_angles_never_share_a_metric(tmp_path: Path) -> None:
    r = axis(tmp_path, gearbox={"backlash": 2e-5}).simulate(
        Reversal(target={"x": 0.1}, joint="x", excursion=0.02))
    assert r.joints == {"x": "prismatic"} and r.focus == "x"
    assert r.metrics["travel_backlash"] == 2e-5
    for name in ("backlash", "lost_motion", "angle_error_max", "tracking_error_max",
                 "output_velocity_max", "settling_speed_final"):
        assert name not in r.metrics


def test_lost_motion_of_a_reversal(tmp_path: Path) -> None:
    """Friction keeps the carriage on the flank that pushed it: b < lost <= b + 2 fc / k."""
    b, fc = 2e-5, 40.0
    r = axis(tmp_path, gearbox={"backlash": b}, friction=fc).simulate(
        Reversal(target={"x": 0.1}, joint="x", excursion=0.02)).metrics
    assert b < r["travel_lost_motion"] <= b + 2 * fc / STIFFNESS + 1e-8
    assert r["direction_error_ee"] == pytest.approx(r["travel_lost_motion"], rel=1e-6)


@pytest.mark.parametrize("friction,stiffness", [(4.9, 2e7), (100.0, 2e7), (100.0, 5e6)])
def test_friction_windup_is_resolved_on_a_stiff_screw(tmp_path: Path, friction: float,
                                                      stiffness: float) -> None:
    """Without backlash a reversal loses 2 fc / k: the screw winds up until the carriage slips.
    Never more, and a little less where the carriage is still moving when it sticks. With the
    time step as given (0.5 ms) the second case came out at 30 %."""
    r = axis(tmp_path, gearbox={"stiffness": stiffness}, friction=friction).simulate(
        Reversal(target={"x": 0.1}, joint="x", excursion=0.02)).metrics
    assert 0.85 < r["travel_lost_motion"] / (2 * friction / stiffness) <= 1.0


def test_a_motor_above_its_top_speed_can_still_brake(tmp_path: Path) -> None:
    """The move asks for 0.94 m/s, the motor drives up to 400 rad/s = 0.32 m/s. It falls behind,
    but stops at the target; without braking torque the carriage would coast on for ever."""
    r = axis(tmp_path).simulate(PointToPoint(start={"x": 0.0}, target={"x": 0.2}, duration=0.4,
                                             settle=2.0)).metrics
    assert r["saturated_fraction"] > 0
    assert r["travel_error_final"] < 1e-4 and r["travel_settling_speed_final"] < 1e-3


def test_speed_and_acceleration_reach_the_motor_through_the_lead(tmp_path: Path) -> None:
    """A rest-to-rest quintic peaks at 15/8 of its mean speed and 10/sqrt(3) d/T^2."""
    d, t = 0.2, 1.4
    r = axis(tmp_path).simulate(PointToPoint(start={"x": 0.0}, target={"x": d}, duration=t)).metrics
    peak = 1.875 * d / t
    assert r["travel_speed_max"] == pytest.approx(peak, rel=5e-3)
    assert r["motor_speed_ratio_peak"] == pytest.approx(peak * PER_METRE / 400.0, rel=5e-3)
    assert r["travel_acceleration_max"] == pytest.approx(10 / math.sqrt(3) * d / t**2, rel=0.03)


@pytest.mark.parametrize("unit,value", [("mm/m", 0.2), ("um/m", 200.0), ("ppm", 200.0)])
def test_a_lead_error_grows_with_travel(tmp_path: Path, unit: str, value: float) -> None:
    m = axis(tmp_path, effects={"lead_error": (unit, "x")})
    for x in (0.1, 0.3):
        r = m.simulate(StaticHold(pose={"x": x}, duration=0.3), {"lead_error": value}).metrics
        assert r["travel_error_final"] == pytest.approx(2e-4 * x, rel=1e-3)


def test_a_linear_scale_removes_the_lead_error_and_the_backlash(tmp_path: Path) -> None:
    kw: dict[str, Any] = {"gearbox": {"backlash": 2e-5}, "friction": 40.0}
    task = Reversal(target={"x": 0.3}, joint="x", excursion=0.02, settle=0.8)
    motor = axis(tmp_path, effects={"lead_error": ("mm/m", "x")}, **kw).simulate(
        task, {"lead_error": 0.2}).metrics
    scale = axis(tmp_path, effects={"lead_error": ("mm/m", "x")}, **kw, controller={
        "feedback": "output"}).simulate(task, {"lead_error": 0.2}).metrics
    assert motor["ee_error_max"] > 5e-5
    assert scale["ee_error_max"] < 1e-6 and scale["travel_lost_motion"] < 1e-6


def test_scale_resolution_is_per_metre(tmp_path: Path) -> None:
    """A 1 um linear scale: the carriage settles within one count of the command."""
    r = axis(tmp_path, controller={"feedback": "output", "encoder_counts": 1_000_000},
             gearbox={"backlash": 2e-5}, friction=40.0).simulate(
        Reversal(target={"x": 0.1003}, joint="x", excursion=0.02, settle=0.8)).metrics
    assert 0 < r["travel_error_max"] <= 1.05e-6


def test_the_periodic_error_repeats_with_every_turn_of_the_screw(tmp_path: Path) -> None:
    m = axis(tmp_path, effects={"periodic_error": ("um", "x")})
    a = 8e-6
    for turns, sign in ((0.25, 1), (0.5, 0), (0.75, -1), (1.0, 0), (7.25, 1)):
        r = m.simulate(StaticHold(pose={"x": turns * LEAD}, duration=0.3),
                       {"periodic_error": a * 1e6})
        # ahead of the command where the wave is positive
        assert r.measurements[-1]["angle_error"]["x"] == pytest.approx(-sign * a, abs=2e-9)


def test_an_open_loop_stepper_on_a_screw(tmp_path: Path) -> None:
    """Load angle asin(tau / T) / pole pairs at the motor, turned into travel by the lead."""
    r = axis(tmp_path, "0 0 1", controller={"kind": "stepper"}).simulate(
        StaticHold(pose={"x": 0.0}, duration=0.8, payload_mass=20.0)).metrics
    load = (M + 20.0) * G
    lag = math.asin(load / PER_METRE / 2.0) / 50 / PER_METRE
    assert r["travel_error_final"] == pytest.approx(lag + load / STIFFNESS, rel=0.01)
    assert r["steps_lost"] == 0


def test_a_gear_stage_before_the_screw(tmp_path: Path) -> None:
    """Stage backlash is an angle at the screw; the lead turns it into travel."""
    turning = axis(tmp_path)
    raw = turning.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["drives"]["x"]["gearbox"]["ratio"] = 5.0
    raw["tolerances"] = [{
        "id": "jt", "component": "sun", "parameter": "backlash", "characteristic": "backlash",
        "category": "assembly", "nominal": 0.05, "lower": 0.0, "upper": 0.0, "unit": "mm",
        "distribution": {"type": "uniform", "low": 0.049, "high": 0.051}, "source": "test",
        "confidence": "assumed"}]
    raw["gear_stages"] = [{"id": "s1", "joint": "x", "order": 1, "sun_teeth": 15,
                           "planet_teeth": 22, "ring_teeth": 59, "planets": 2, "module": 1.0,
                           "inputs": {"design_backlash_sun_planet": "jt",
                                      "design_backlash_planet_ring": "jt"}}]
    raw["gear_stages"][0] |= {"sun_teeth": 12, "planet_teeth": 18, "ring_teeth": 48, "planets": 3}
    v = MechanicalModel.from_dict(raw, tmp_path).nominal_variant()
    angle = 0.05 / 15.0  # both meshes: j over the 15 mm centre distance
    assert v.stages[0].backlash_angle == pytest.approx(angle, rel=1e-9)
    assert v.joints["x"].backlash == pytest.approx(angle / PER_METRE, rel=1e-9)
    assert v.joints["x"].ratio == pytest.approx(5.0 * PER_METRE, rel=1e-12)


def test_play_leans_the_carriage_but_not_its_travel(tmp_path: Path) -> None:
    """Play P over a span S leans the carriage by P / S: the tool, HEIGHT above the guide, moves
    by HEIGHT P / S along the travel and the carriage drops by P / 2, the same at both ends."""
    play, span = 40e-6, 0.08
    m = axis(tmp_path, effects={"radial_play": ("um", "x")})
    raw = m.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["radial_supports"] = [{"joint": "x", "bearing_span": span}]
    m = MechanicalModel.from_dict(raw, tmp_path)
    ends = []
    for x in (0.0, 0.5):
        r = m.simulate(StaticHold(pose={"x": x}, duration=0.2), {"radial_play": play * 1e6})
        got = np.array(r.measurements[-1]["ee"]) - r.measurements[-1]["ee_reference"]
        ends.append(got)
        assert abs(got[0]) == pytest.approx(HEIGHT * play / span, rel=1e-3)
        assert got[2] == pytest.approx(-play / 2, rel=1e-2)
    assert ends[0] == pytest.approx(ends[1], abs=1e-9)


def test_a_guide_out_of_square_turns_the_travel(tmp_path: Path) -> None:
    m = axis(tmp_path, effects={"tilt_x": ("rad", "x")})
    start, end = (np.array(m.simulate(StaticHold(pose={"x": x}, duration=0.2), {"tilt_x": 1e-4}
                                      ).measurements[-1]["ee"]) for x in (0.0, 0.5))
    error = end - start - [0.5, 0, 0]
    assert float(np.linalg.norm(error)) == pytest.approx(0.5 * 1e-4, rel=1e-3)


def test_guide_friction_grows_with_the_load_across_it(tmp_path: Path) -> None:
    """Coefficient mu: a horizontal carriage reverses against mu M g."""
    mu = 0.1
    r = axis(tmp_path, bearing_friction_arm=mu).simulate(
        Reversal(target={"x": 0.1}, joint="x", excursion=0.02)).metrics
    assert r["bearing_radial_load_max"] == pytest.approx(M * G, rel=1e-3)
    assert r["travel_lost_motion"] == pytest.approx(2 * mu * M * G / STIFFNESS, rel=0.1)


def test_end_stops_are_lengths(tmp_path: Path) -> None:
    r = axis(tmp_path, limits=[-0.05, 0.05]).simulate(
        PointToPoint(start={"x": 0.0}, target={"x": 0.06}, duration=0.5)).metrics
    assert r["end_stop_hits"] >= 1 and 0 < r["travel_impact_speed"] < 0.3
    assert r["travel_error_final"] == pytest.approx(0.01, abs=2e-4)


def test_frequency_response_and_cycles_run_on_a_slide(tmp_path: Path) -> None:
    m = axis(tmp_path)
    r = m.simulate(FrequencyResponse(pose={"x": 0.1}, joint="x", amplitude=5e-4,
                                     frequencies=[1.0, 4.0, 40.0], cycles=6))
    assert r.trace["frf_gain"][0] == pytest.approx(1.0, abs=0.02)
    assert r.trace["frf_gain"][-1] < 0.6
    c = m.simulate(RepeatCycles(a={"x": 0.0}, b={"x": 0.05}, cycles=2, move_time=0.4)).metrics
    assert c["repeatability"] < 1e-7
    w = m.simulate(WorkspaceSweep(poses=[{"x": 0.0}, {"x": 0.1}, {"x": 0.3}])).metrics
    assert w["ee_error_max"] < 1e-6


def test_a_turning_joint_on_a_sliding_one(tmp_path: Path) -> None:
    """Units stay apart: the slide reports metres, the arm radians."""
    (tmp_path / "both.xml").write_text("""<mujoco><compiler angle="radian"/>
<option timestep="0.0005" integrator="implicitfast"/><worldbody>
<body name="carriage"><joint name="x" type="slide" axis="1 0 0"/>
 <inertial pos="0 0 0" mass="5" diaginertia="0.01 0.01 0.01"/>
 <body name="arm"><joint name="c" type="hinge" axis="0 0 1"/>
  <inertial pos="0.1 0 0" mass="0.5" diaginertia="0.001 0.001 0.001"/></body></body>
</worldbody></mujoco>""", encoding="utf-8")
    turning = drive(gearbox={"ratio": 50.0, "travel_per_rev": None, "stiffness": 2000.0,
                             "backlash": 0.01}, friction=0.2)
    raw = {"schema": "motionproof.model/1", "name": "both", "synthetic": True,
           "source": {"kind": "mjcf", "file": "both.xml"},
           "drives": {"x": drive(gearbox={"backlash": 3e-5}, friction=20.0), "c": turning},
           "end_effector": {"body": "arm", "offset": [0.2, 0.0, 0.0]}}
    m = MechanicalModel.from_dict(raw, tmp_path)
    r = m.simulate(Reversal(target={"x": 0.1, "c": 0.3}, joint="c", excursion=0.2))
    assert r.joints == {"x": "prismatic", "c": "revolute"} and r.focus == "c"
    assert (r.metrics["backlash"], r.metrics["travel_backlash"]) == (0.01, 3e-5)
    assert 0.009 < r.metrics["lost_motion"] < 0.0105 and "travel_lost_motion" not in r.metrics
    other = m.simulate(Reversal(target={"x": 0.1, "c": 0.3}, joint="x", excursion=0.02)).metrics
    assert 2.5e-5 < other["travel_lost_motion"] < 3.3e-5 and "lost_motion" not in other


def test_level_1_agrees_with_level_2_on_a_slide(tmp_path: Path) -> None:
    m = axis(tmp_path, "0 0 1", effects={"lead_error": ("mm/m", "x")}, gearbox={"backlash": 2e-5})
    low = static_pose(m, m.variant({"lead_error": 0.3}), {"x": 0.2})["metrics"]
    # up by the lead error, down by half the backlash and by the sag
    expected = abs(3e-4 * 0.2 - 1e-5 - M * G / STIFFNESS)
    assert low["travel_error_final"] == pytest.approx(expected, rel=1e-3)
    d = discrepancy(m, [{"lead_error": 0.3}, {"lead_error": -0.1}], {"x": 0.2})["metrics"]
    assert set(d) == {"ee_error_final", "travel_error_final", "torque_utilisation_peak"}
    assert d["travel_error_final"]["max_abs_difference"] < 5e-8


def test_a_drive_must_fit_its_joint(tmp_path: Path) -> None:
    with pytest.raises(SimulationError, match="needs travel_per_rev"):
        axis(tmp_path, gearbox={"travel_per_rev": None}).simulate(StaticHold(pose={"x": 0.0}))
    m = axis(tmp_path)
    (tmp_path / "slide.xml").write_text((tmp_path / "slide.xml").read_text().replace(
        "slide\" axis", "hinge\" axis"), encoding="utf-8")
    with pytest.raises(SimulationError, match="turns, but its gearbox has a travel_per_rev"):
        MechanicalModel(m.spec, tmp_path).simulate(StaticHold(pose={"x": 0.0}))
    with pytest.raises(ValueError, match="belongs to a sliding joint"):
        axis(tmp_path, effects={"lead_error": ("mm/m", "x")}, gearbox={"travel_per_rev": None})


def test_models_that_turn_keep_their_fingerprint(tmp_path: Path) -> None:
    """Experiments made before joints could slide still belong to their models."""
    m = MechanicalModel.load(write_reference_project(tmp_path / "ref"))
    data = m.spec.model_dump(mode="json", by_alias=True)
    assert "travel_per_rev" in data["drives"]["shoulder"]["gearbox"]
    assert "slides" not in m.nominal_variant().to_dict()["joints"]["shoulder"]
    m.spec.drives["shoulder"].gearbox.travel_per_rev = None
    before = m.fingerprint
    m.spec.drives["shoulder"].gearbox.travel_per_rev = 1.0
    assert m.fingerprint != before
