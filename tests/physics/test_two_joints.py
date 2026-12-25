"""Models with more than one drive: every figure belongs to the right joint.

Two arms in series. The expected values are statics written out by hand; joint 2 always differs
from joint 1, so a figure taken from the wrong joint cannot pass.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.calibration.fit import CalibrationConfig, CalibrationError, _simulate, calibrate
from motionproof.fidelity.static import static_pose
from motionproof.hardware.device import HardwareTest, SimulatedDevice
from motionproof.model import MechanicalModel
from motionproof.simulation import engine
from motionproof.simulation.engine import Engine
from motionproof.simulation.tasks import (
    FrequencyResponse,
    PointToPoint,
    Reversal,
    StaticHold,
)

G = 9.81
L1, L2, M2 = 0.3, 0.2, 1.0  # link lengths, m; all mass at the end of link 2, kg
RATIO, STIFFNESS = 50.0, 2000.0


def _drive(continuous: float = 1.0, peak: float = 3.0, **gearbox: Any) -> dict[str, Any]:
    return {
        "motor": {"continuous_torque": continuous, "peak_torque": peak, "max_speed": 600.0,
                  "rotor_inertia": 2e-5, "source": "test", "confidence": "assumed"},
        "gearbox": {"ratio": RATIO, "efficiency": 1.0, "stiffness": STIFFNESS,
                    "damping_ratio": 0.3, "source": "test", "confidence": "assumed"} | gearbox}


def _arm(tmp_path: Path, first: dict[str, Any], second: dict[str, Any], *,
         upright: bool = True, upper: float = 3e-3, step: float = 5e-4) -> MechanicalModel:
    """Both axes horizontal (gravity bends the arm) or vertical (it never loads the joints)."""
    axis = "0 -1 0" if upright else "0 0 1"
    (tmp_path / "two.xml").write_text(f"""<mujoco><compiler angle="radian"/>
<option timestep="0.0005" integrator="implicitfast"/><worldbody>
<body name="upper"><joint name="j1" type="hinge" axis="{axis}"/>
 <inertial pos="0.15 0 0" mass="1e-6" diaginertia="{upper} {upper} {upper}"/>
 <body name="fore" pos="{L1} 0 0"><joint name="j2" type="hinge" axis="{axis}"/>
  <inertial pos="{L2} 0 0" mass="{M2}" diaginertia="1e-4 1e-4 1e-4"/></body></body>
</worldbody></mujoco>""", encoding="utf-8")
    return MechanicalModel.from_dict({
        "schema": "motionproof.model/1", "name": "two joints", "synthetic": True,
        "source": {"kind": "mjcf", "file": "two.xml"},
        "drives": {"j1": first, "j2": second},
        "end_effector": {"body": "fore", "offset": [L2, 0.0, 0.0]},
        "simulation": {"timestep": step}}, tmp_path)


def test_lost_motion_is_that_of_the_joint_that_reverses(tmp_path: Path) -> None:
    """Joint 1 has no backlash, joint 2 has 20 mrad. Friction holds the output on the flank it
    was pushed by, so a reversal of joint 2 loses the backlash and up to 2 fc / k = 2 mrad."""
    b, fc = 0.02, 2.0
    m = _arm(tmp_path, _drive() | {"friction": fc}, _drive(backlash=b) | {"friction": fc},
             upright=False)
    second = m.simulate(Reversal(target={"j1": 0.0, "j2": 0.5}, joint="j2")).metrics
    first = m.simulate(Reversal(target={"j1": 0.0, "j2": 0.5}, joint="j1")).metrics
    assert b < second["lost_motion"] <= b + 2 * fc / STIFFNESS + 1e-6
    assert first["lost_motion"] <= 2 * fc / STIFFNESS + 1e-6


def test_an_overloaded_motor_is_not_averaged_away(tmp_path: Path) -> None:
    """Straight out: joint 1 holds M2 g (L1 + L2), joint 2 holds M2 g L2. The first motor is
    rated below its load; averaging it with the second would report it as fine."""
    load1, load2 = M2 * G * (L1 + L2) / RATIO, M2 * G * L2 / RATIO
    rated1 = 0.9 * load1
    m = _arm(tmp_path, _drive(continuous=rated1), _drive(continuous=10.0))
    r = m.simulate(StaticHold(pose={"j1": 0.0, "j2": 0.0}, duration=0.5)).metrics
    assert r["torque_rms_ratio"] == pytest.approx(load1 / rated1, rel=2e-3)
    assert r["torque_rms_ratio"] > 1 > math.sqrt((load1**2 + load2**2) / 2) / rated1


def test_a_motor_at_its_limit_all_the_time_reads_one(tmp_path: Path) -> None:
    load1 = M2 * G * (L1 + L2) / RATIO
    m = _arm(tmp_path, _drive(continuous=0.4 * load1, peak=0.5 * load1), _drive())
    r = m.simulate(StaticHold(pose={"j1": 0.0, "j2": 0.0}, duration=0.05)).metrics
    assert r["saturated_fraction"] > 0.95  # half of it if the second motor were averaged in


def test_every_joint_is_traced_and_the_tasks_own_joint_comes_first(tmp_path: Path) -> None:
    m = _arm(tmp_path, _drive(), _drive(), upright=False)
    trace = m.simulate(Reversal(target={"j1": 0.1, "j2": 0.5}, joint="j2")).trace
    assert trace["q_out"] == trace["q_out@j2"] != trace["q_out@j1"]
    assert np.ptp(trace["q_cmd@j1"]) == 0 and np.ptp(trace["q_cmd@j2"]) == pytest.approx(0.4)
    assert {len(v) for v in trace.values()} == {len(trace["t"])}
    # no joint named: the first that moves
    trace = m.simulate(PointToPoint(start={"j2": 0.0}, target={"j2": 0.4}, duration=0.3)).trace
    assert trace["q_cmd"][-1] == pytest.approx(0.4)
    trace = m.simulate(FrequencyResponse(pose={"j1": 0.0}, joint="j2", frequencies=[5, 10],
                                         cycles=4)).trace
    assert np.ptp(trace["q_cmd"]) > 0 and "frf_gain" in trace


def test_a_light_link_between_two_gearboxes_is_integrated_stably(tmp_path: Path) -> None:
    """The upper link alone weighs next to nothing, but joint 1's own inertia includes the mass
    it carries behind the elbow, so looking at each joint by itself sees no fast motion. The
    coupled mode, about sqrt(2 k / I) = 3200 rad/s and strongly damped, is too fast for 0.5 ms."""
    task = PointToPoint(start={"j1": 0.0, "j2": 0.0}, target={"j1": 0.3, "j2": 0.6},
                        duration=0.2, settle=0.1, pre_settle=0.02)
    results = [_arm(tmp_path, _drive(), _drive(), upper=4e-4, step=h).simulate(task)
               for h in (5e-4, 2e-5)]
    coarse, fine = results
    assert coarse.valid and "time step cut" in coarse.message
    assert fine.valid and fine.message == ""
    for name in ("ee_error_final", "tracking_error_max", "torque_rms_ratio"):
        assert coarse.metrics[name] == pytest.approx(fine.metrics[name], rel=0.02), name


def test_static_model_loads_each_joint_at_the_commanded_pose(tmp_path: Path) -> None:
    """Forearm straight up: its weight acts at the elbow, so joint 1 carries M2 g L1 (not
    M2 g (L1 + L2), the load with the forearm still at zero) and joint 2 nothing."""
    m = _arm(tmp_path, _drive(), _drive())
    pose = {"j1": 0.0, "j2": math.pi / 2}
    low = static_pose(m, m.nominal_variant(), pose)["metrics"]
    sag = M2 * G * L1 / STIFFNESS
    assert low["torque_utilisation_peak"] == pytest.approx(M2 * G * L1 / RATIO / 3.0, rel=2e-3)
    assert low["angle_error_max"] == pytest.approx(sag, rel=2e-3)
    high = m.simulate(StaticHold(pose=pose, duration=1.0)).metrics
    for name in ("ee_error_final", "angle_error_max", "torque_utilisation_peak"):
        assert low[name] == pytest.approx(high[name], rel=2e-3), name


def test_static_model_takes_the_worst_of_all_flank_combinations(tmp_path: Path) -> None:
    """No load on either joint: both may rest on either flank, and both errors add at the tip."""
    b1, b2 = 0.004, 0.006
    m = _arm(tmp_path, _drive(backlash=b1), _drive(backlash=b2), upright=False)
    out = static_pose(m, m.nominal_variant(), {"j1": 0.0, "j2": 0.0})
    assert out["flank_ambiguous"]
    # small angles, straight arm: joint 1 moves the tip by (L1 + L2) b1/2, joint 2 by L2 b2/2
    expected = (L1 + L2) * b1 / 2 + L2 * b2 / 2
    assert out["metrics"]["ee_error_final"] == pytest.approx(expected, rel=1e-3)


def test_calibration_reads_the_joint_that_was_recorded(tmp_path: Path) -> None:
    m = _arm(tmp_path, _drive(), _drive(), upright=False)
    task = PointToPoint(start={"j1": 0.0, "j2": 0.0}, target={"j1": 0.2, "j2": 0.5},
                        duration=0.3)
    base = {"task": task, "signals": {"output_angle": {"column": "a", "unit": "rad"}},
            "parameters": [{"joint": "j2", "name": "backlash", "lower": 0, "upper": 0.01}]}
    end = {}
    for joint in (None, "j1", "j2"):
        trace = _simulate(m, CalibrationConfig.model_validate(base | {"joint": joint}),
                          np.array([0.0]))
        assert trace is not None
        end[joint] = trace["q_out"][-1]
    assert end["j2"] == pytest.approx(0.5, abs=1e-3)
    assert end["j1"] == end[None] == pytest.approx(0.2, abs=1e-3)
    with pytest.raises(CalibrationError, match="no drive"):
        calibrate(m, CalibrationConfig.model_validate(base | {"joint": "elbow"}), None)  # type: ignore[arg-type]


def test_simulated_rig_counts_motor_turns_with_its_own_gear_ratio(tmp_path: Path) -> None:
    m = _arm(tmp_path, _drive(), _drive(ratio=20.0), upright=False)
    dev = SimulatedDevice(m, sample_hz=100.0)
    dev.open()
    dev.send({"cmd": "arm"})
    test = HardwareTest(joint="j2", centre=0.5, excursion=0.1, move_time=0.2)
    dev.send({"cmd": "move", "test": test.model_dump()})
    assert dev.ratio == 20.0


def test_the_time_step_follows_the_whole_path(tmp_path: Path) -> None:
    """Between the start and the target the second joint passes through zero. With all mass at the
    end of a straight arm, the first link is all that resists folding there, and the arm swings nine
    times faster than at either end. The step used to be judged at the ends only: such a run fell
    apart, and some ended as valid with a motor at 16 times its top speed."""
    drive = _drive(stiffness=2e4) | {"controller": {"bandwidth": 80.0}}
    move = PointToPoint(start={"j1": -0.3, "j2": 0.4}, target={"j1": 0.9, "j2": -0.8}, duration=0.6)
    runs = [_arm(tmp_path, drive, drive, step=step).simulate(move) for step in (5e-4, 5e-5)]
    assert all(r.valid for r in runs)
    assert "time step cut" in runs[0].message and "'j2'" in runs[0].message
    for name in ("torque_utilisation_peak", "ee_error_max", "motor_speed_ratio_peak"):
        assert runs[0].metrics[name] == pytest.approx(runs[1].metrics[name], rel=2e-3)


def test_a_solution_that_gains_energy_is_not_valid(tmp_path: Path,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the check of the coupled modes these runs come loose; MuJoCo notices some of them
    itself, the energy balance the others. Done again with a finer step, they give what the engine
    gives with the check, or stay invalid: never something else."""
    move = PointToPoint(start={"j1": -0.3, "j2": 0.4}, target={"j1": 0.9, "j2": -0.8}, duration=0.6,
                        settle=0.3, payload_mass=0.3)
    models = []
    for stiffness, bandwidth, damping, friction in ((1e3, 80.0, 0.3, 1.5), (5e3, 20.0, 0.05, 5.0),
                                                    (5e3, 150.0, 0.05, 0.0)):
        d = _drive(stiffness=stiffness, damping_ratio=damping) | {
            "friction": friction, "controller": {"bandwidth": bandwidth}}
        models.append(_arm(tmp_path, d, d))
    right = [m.simulate(move) for m in models]
    assert all(r.valid for r in right)
    monkeypatch.setattr(Engine, "_couple", lambda *_: None)
    again = [m.simulate(move) for m in models]
    assert any(r.valid for r in again)
    for r, want in zip(again, right, strict=True):
        if r.valid:
            assert "came loose" in r.message
            for name in ("ee_error_final", "ee_error_max", "torque_utilisation_peak"):
                assert r.metrics[name] == pytest.approx(want.metrics[name], rel=0.03), name
    monkeypatch.setattr(engine, "SECOND_TRY", 1)  # the same step again: nothing is repaired
    said = [m.simulate(move) for m in models]
    assert not any(r.valid for r in said)
    assert any("gained energy that no motor supplied" in r.message for r in said)


def test_the_direction_of_the_tool(tmp_path: Path) -> None:
    """In a plane the tool turns by the sum of what the joints are off: M g x / k each, with x the
    distance of the mass from the joint. One joint alone reports its own angle and nothing more."""
    m = _arm(tmp_path, _drive(), _drive())
    pose = {"j1": 0.0, "j2": 0.5}
    second = M2 * G * L2 * math.cos(0.5) / STIFFNESS
    first = M2 * G * (L1 + L2 * math.cos(0.5)) / STIFFNESS
    r = m.simulate(StaticHold(pose=pose, duration=0.4)).metrics
    level1 = static_pose(m, m.nominal_variant(), pose)["metrics"]
    for found in (r, level1):
        assert found["ee_rotation_error_final"] == pytest.approx(first + second, rel=0.01)
    assert r["ee_rotation_error_max"] >= r["ee_rotation_error_final"]
    raw = m.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw |= {"drives": {"j1": _drive()}, "held_joints": {"j2": 0.5}}
    one = MechanicalModel.from_dict(raw, tmp_path).simulate(
        StaticHold(pose={"j1": 0.0}, duration=0.2)).metrics
    assert "ee_rotation_error_final" not in one


@pytest.mark.parametrize("payload", [1e6, 1e12, 1e18])
def test_an_absurd_payload_is_an_invalid_run(tmp_path: Path, payload: float) -> None:
    """One such scenario must not end a whole experiment. Its result says what is wrong."""
    m = _arm(tmp_path, _drive(), _drive())
    r = m.simulate(StaticHold(pose={"j1": 1.5, "j2": 3.0}, duration=0.05, payload_mass=payload))
    assert not r.valid and r.message
