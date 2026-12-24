"""Loads of the joints along a task, and whether a drive covers them.

References: the equations of motion of a two-link arm as in any textbook, a weight on a screw, and
the simulation, which computes the motor torque in a different way (from the spring between rotor
and link).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.model import MechanicalModel, ModelError
from motionproof.simulation.tasks import PointToPoint, Reversal, StaticHold
from motionproof.transmissions.sizing import joint_loads, requirements, suggest_drive
from tests.physics.test_linear_axis import HEIGHT, LEAD, M, axis
from tests.physics.test_linear_axis import drive as slide_drive
from tests.physics.test_two_joints import L1, L2, M2, G, _arm, _drive

UPPER, TIP = 3e-3, 1e-4  # inertia of the first link and of the mass at the end, kg*m2
MOVE = PointToPoint(start={"j1": -0.3, "j2": 0.4}, target={"j1": 0.9, "j2": -0.8}, duration=0.6,
                    settle=0.3, payload_mass=0.3)


def test_a_two_link_arm_follows_the_textbook(tmp_path: Path) -> None:
    """tau = M(q) a + C(q, w) + g(q), with the inertia coupling and the centrifugal and Coriolis
    terms; payload and arm are point masses at the end of the second link."""
    found = joint_loads(_arm(tmp_path, _drive(), _drive()), MOVE)
    one, two = found["j1"], found["j2"]
    m, (q1, q2) = M2 + 0.3, (one.position, two.position)
    (w1, w2), (a1, a2) = (one.speed, two.speed), (one.acceleration, two.acceleration)
    c = L1 * L2 * np.cos(q2)
    m11 = UPPER + TIP + m * (L1**2 + L2**2 + 2 * c)
    m12, m22 = TIP + m * (L2**2 + c), TIP + m * L2**2
    h = m * L1 * L2 * np.sin(q2)
    g2 = m * G * L2 * np.cos(q1 + q2)
    g1 = g2 + m * G * L1 * np.cos(q1)
    assert np.abs(h * w2**2).max() > 0.3  # the fast terms count
    np.testing.assert_allclose(one.load, m11 * a1 + m12 * a2 - h * (2 * w1 * w2 + w2**2) + g1,
                               atol=2e-5)
    np.testing.assert_allclose(two.load, m12 * a1 + m22 * a2 + h * w1**2 + g2, atol=2e-5)
    np.testing.assert_allclose(one.inertia, m11, rtol=1e-4)
    # the quintic: 1.875 d / T and 5.7735 d / T^2
    row = one.summary()
    assert row["speed_peak"] == pytest.approx(1.875 * 1.2 / 0.6, rel=1e-4)
    assert row["acceleration_peak"] == pytest.approx(5.7735 * 1.2 / 0.6**2, rel=1e-4)
    assert row["load_hold"] == pytest.approx(max(abs(g1[0]), abs(g1[-1])), rel=1e-6)


@pytest.mark.parametrize("efficiency,friction", [(1.0, 0.0), (0.8, 1.5)])
def test_the_simulation_asks_the_motor_for_the_same(tmp_path: Path, efficiency: float,
                                                    friction: float) -> None:
    """Stiff gearboxes: the simulated motor does what the rigid calculation says."""
    def one(**more: Any) -> dict[str, Any]:
        d = _drive(efficiency=efficiency, stiffness=5e4, **more) | {
            "friction": friction, "damping": 0.2, "controller": {"bandwidth": 150.0}}
        d["motor"]["friction_torque"] = 0.004
        return d

    m = _arm(tmp_path, one(), one())
    rows = [r["drive"] for r in requirements(m, MOVE)["joints"]]
    r = m.simulate(MOVE).metrics
    assert max(x["torque_share"] for x in rows) == pytest.approx(r["torque_utilisation_peak"],
                                                                 rel=0.03)
    assert max(x["continuous_share"] for x in rows) == pytest.approx(r["torque_rms_ratio"],
                                                                     rel=0.03)
    assert max(x["speed_share"] for x in rows) == pytest.approx(r["motor_speed_ratio_peak"],
                                                                rel=0.02)


def test_the_range_of_ratios_is_where_the_simulation_stops_saturating(tmp_path: Path) -> None:
    """Too low a ratio lacks torque, too high a ratio lacks speed."""
    def arm(ratio: float) -> MechanicalModel:
        first = _drive(ratio=ratio, stiffness=3e4)
        first["motor"] |= {"peak_torque": 0.5, "continuous_torque": 0.45, "max_speed": 300.0}
        first["controller"] = {"bandwidth": 150.0}
        return _arm(tmp_path, first, _drive(stiffness=3e4))

    row = requirements(arm(50.0), MOVE)["joints"][0]["drive"]
    low, high = row["ratio_range"]
    assert low < row["ratio_best"] < high
    assert high == pytest.approx(300.0 / (1.875 * 1.2 / 0.6), rel=0.06)
    for ratio, fine in ((0.88 * low, False), (1.12 * low, True), (0.92 * high, True),
                        (1.1 * high, False)):
        r = arm(ratio).simulate(MOVE).metrics
        overloaded = r["saturated_fraction"] > 1e-3 or r["torque_rms_ratio"] > 1.0
        assert overloaded is not fine, ratio


def test_a_weight_on_a_screw(tmp_path: Path) -> None:
    """Force M (g + a); at the motor times p / 2 pi, plus the rotor's own inertia."""
    m = axis(tmp_path, "0 0 1")
    move = PointToPoint(start={"x": 0.0}, target={"x": 0.2}, duration=0.5)
    row = requirements(m, move)["joints"][0]
    a = 5.7735 * 0.2 / 0.5**2
    assert row["slides"] and row["load_peak"] == pytest.approx(M * (G + a), rel=1e-4)
    per_metre = 2 * math.pi / LEAD
    assert row["drive"]["torque_peak"] == pytest.approx(
        M * (G + a) / per_metre + 3e-5 * per_metre * a, rel=1e-4)
    assert row["drive"]["speed_peak"] == pytest.approx(1.875 * 0.2 / 0.5 * per_metre, rel=1e-4)
    assert row["drive"]["inertia_ratio"] == pytest.approx(M / (3e-5 * per_metre**2), rel=1e-6)


def test_power_flows_backwards_through_the_gearbox_when_a_load_is_lowered(tmp_path: Path) -> None:
    """At constant speed eta helps the motor on the way down: F / (2 - eta), and costs F / eta on
    the way up, as in the simulation."""
    m = axis(tmp_path, "0 0 1", gearbox={"efficiency": 0.6})
    slow = Reversal(target={"x": 0.1}, joint="x", excursion=0.05, move_time=3.0, settle=0.2)
    found = joint_loads(m, slow)["x"]
    from motionproof.transmissions.sizing import _through_gearbox

    at = _through_gearbox(found, m.nominal_variant().joints["x"])
    up, down = found.speed > 0.01, found.speed < -0.01
    np.testing.assert_allclose(at[up], M * G / 0.6, rtol=0.01)
    np.testing.assert_allclose(at[down], M * G / 1.4, rtol=0.01)
    r = m.simulate(slow, keep_trace=True).trace
    speed, tau = np.array(r["w_out"]), np.array(r["tau_motor"]) * 2 * math.pi / LEAD
    assert np.median(tau[speed > 0.01]) == pytest.approx(M * G / 0.6, rel=0.02)
    assert np.median(tau[speed < -0.01]) == pytest.approx(M * G / 1.4, rel=0.02)


def test_a_suggested_drive_moves_the_joint(tmp_path: Path) -> None:
    """The invented values are marked as such and good enough for a first run."""
    arm = _arm(tmp_path, _drive(), _drive())
    drives = {j: suggest_drive(arm, j) for j in ("j1", "j2")}
    for d in drives.values():
        assert d["motor"]["confidence"] == d["gearbox"]["confidence"] == "assumed"
        assert "placeholder" in d["motor"]["source"]
    r = arm.with_drives(drives).simulate(PointToPoint(
        start={"j1": 0.0, "j2": 0.0}, target={"j1": 1.2, "j2": -1.2}, duration=1.0))
    assert r.valid and r.metrics["saturated_fraction"] == 0.0
    assert r.metrics["angle_error_final"] < 5e-3
    # a vertical and a horizontal carriage
    for name, direction in (("v", "0 0 1"), ("h", "1 0 0")):
        (tmp_path / name).mkdir()
        slide = axis(tmp_path / name, direction)
        d = suggest_drive(slide, "x")
        assert d["gearbox"]["travel_per_rev"] in (0.005, 0.01, 0.02, 0.04)
        r = slide.with_drives({"x": d}).simulate(PointToPoint(start={"x": 0.0}, target={"x": 0.4},
                                                             duration=1.0))
        assert r.valid and r.metrics["saturated_fraction"] == 0.0
        assert r.metrics["travel_error_final"] < 1e-4


def test_loads_before_any_drive_exists(tmp_path: Path) -> None:
    m = axis(tmp_path, "0 0 1")
    raw = m.spec.model_dump(mode="json", by_alias=True, exclude_none=True) | {"drives": {}}
    bare = MechanicalModel.from_dict(raw, m.directory)
    hold = StaticHold(pose={"x": 0.1}, duration=0.3, payload_mass=2.0)
    row = requirements(bare, hold, ["x"])["joints"][0]
    assert row["load_hold"] == pytest.approx((M + 2.0) * G) and "drive" not in row
    with pytest.raises(ModelError, match="no joint is driven"):
        requirements(bare, hold)
    with pytest.raises(ModelError, match="does not exist"):
        requirements(bare, hold, ["y"])
    assert HEIGHT > 0 and slide_drive()["gearbox"]["travel_per_rev"] == LEAD
