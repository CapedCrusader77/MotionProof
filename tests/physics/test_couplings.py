"""Mimic joints and closed linkages: joints that nothing drives follow the ones that are.

References: virtual work, written out by hand. The motor of a linkage carries the weight of every
part times how far that part rises per radian of the crank.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from motionproof import services
from motionproof.fidelity.static import static_pose
from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import PointToPoint, StaticHold
from motionproof.transmissions.sizing import requirements, suggest_drive
from tests.physics.test_two_joints import RATIO, STIFFNESS, G, _drive

# the second link stays level: k = -j
MIMIC = """<mujoco><compiler angle="radian"/><worldbody>
<body name="first"><joint name="j" axis="0 -1 0"/>
 <inertial pos="0.15 0 0" mass="0.5" diaginertia="1e-3 1e-3 1e-3"/>
 <body name="second" pos="0.3 0 0"><joint name="k" axis="0 -1 0"/>
  <inertial pos="0.1 0 0" mass="0.2" diaginertia="1e-4 1e-4 1e-4"/></body></body></worldbody>
<equality><joint joint1="k" joint2="j" polycoef="0 -1 0 0 0"/></equality></mujoco>"""
# a parallelogram: crank and rocker 0.2 m long, 0.3 m apart; the coupler never turns
FOUR_BAR = """<mujoco><compiler angle="radian"/><worldbody>
<body name="crank"><joint name="j" axis="0 -1 0"/>
 <inertial pos="0 0 0.1" mass="0.4" diaginertia="1e-3 1e-3 1e-3"/>
 <body name="coupler" pos="0 0 0.2"><joint name="p" axis="0 -1 0"/>
  <inertial pos="0.15 0 0" mass="0.6" diaginertia="1e-3 1e-3 1e-3"/></body></body>
<body name="rocker" pos="0.3 0 0"><joint name="q" axis="0 -1 0"/>
 <inertial pos="0 0 0.1" mass="0.4" diaginertia="1e-3 1e-3 1e-3"/></body></worldbody>
<equality><connect body1="coupler" body2="rocker" anchor="0.3 0 0"/></equality></mujoco>"""


def machine(tmp_path: Path, xml: str, body: str, offset: list[float]) -> MechanicalModel:
    (tmp_path / "m.xml").write_text(xml, encoding="utf-8")
    return MechanicalModel.from_dict({
        "schema": "motionproof.model/1", "name": "m", "synthetic": True,
        "source": {"kind": "mjcf", "file": "m.xml"}, "drives": {"j": _drive()},
        "end_effector": {"body": body, "offset": offset}}, tmp_path)


def cases(tmp_path: Path) -> list[tuple[MechanicalModel, float, float, tuple[float, float]]]:
    """Machine, angle, load of the motor in N*m, place of the reported point."""
    a, b = 0.5, 0.7
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    return [
        (machine(tmp_path / "a", MIMIC, "second", [0.2, 0, 0]), a,
         G * math.cos(a) * (0.5 * 0.15 + 0.2 * 0.3), (0.3 * math.cos(a) + 0.2, 0.3 * math.sin(a))),
        (machine(tmp_path / "b", FOUR_BAR, "coupler", [0.3, 0, 0]), b,
         G * math.sin(b) * (0.4 * 0.1 + 0.6 * 0.2 + 0.4 * 0.1),
         (0.3 - 0.2 * math.sin(b), 0.2 * math.cos(b)))]


def test_the_motor_carries_the_whole_linkage(tmp_path: Path) -> None:
    for m, angle, load, (x, z) in cases(tmp_path):
        assert m.engine.reference_ee({"j": angle}) == pytest.approx([x, 0.0, z], abs=1e-9)
        hold = StaticHold(pose={"j": angle}, duration=0.3)
        r = m.simulate(hold)
        assert r.valid and r.message == ""  # the followers do not "move freely"
        level1 = static_pose(m, m.nominal_variant(), {"j": angle})["metrics"]
        for found in (r.metrics, level1):
            assert found["torque_utilisation_peak"] == pytest.approx(load / RATIO / 3.0, rel=2e-3)
            assert found["angle_error_final"] == pytest.approx(load / STIFFNESS, rel=2e-3)
        assert requirements(m, hold)["joints"][0]["load_hold"] == pytest.approx(load, rel=1e-9)
        assert not any("no drive" in c["message"] for c in services.readiness(m)["checks"])


def test_the_picture_shows_the_linkage_closed(tmp_path: Path) -> None:
    m = cases(tmp_path)[1][0]
    # the viewer sends a value for every joint, zero for those nobody has moved
    bodies = m.body_poses({"j": 0.7, "p": 0.0, "q": 0.0})["bodies"]
    assert bodies["coupler"]["pos"] == pytest.approx([-0.2 * math.sin(0.7), 0, 0.2 * math.cos(0.7)])
    assert bodies["coupler"]["quat"] == pytest.approx([1, 0, 0, 0], abs=1e-9)
    assert bodies["rocker"]["quat"] == pytest.approx(bodies["crank"]["quat"], abs=1e-9)


def test_a_linkage_in_motion(tmp_path: Path) -> None:
    """Inertia of the four-bar at the crank: two arms about their pivots and the coupler, which only
    moves along: 2 (I + m r^2) + m L^2, at every angle. The move starts away from zero, where the
    linkage used to snap together."""
    m = cases(tmp_path)[1][0]
    task = PointToPoint(start={"j": -0.7}, target={"j": 0.9}, duration=0.5)
    row = requirements(m, task)["joints"][0]
    inertia = 2 * (1e-3 + 0.4 * 0.1**2) + 0.6 * 0.2**2
    assert row["inertia_min"] == pytest.approx(inertia, rel=1e-6)
    assert row["inertia_max"] == pytest.approx(inertia, rel=1e-6)
    t = np.linspace(0, 1, 2001)
    angle = -0.7 + 1.6 * t**3 * (10 - 15 * t + 6 * t**2)
    acceleration = 1.6 / 0.5**2 * (60 * t - 180 * t**2 + 120 * t**3)
    torque = inertia * acceleration - G * 0.2 * np.sin(angle)
    assert row["load_peak"] == pytest.approx(float(np.abs(torque).max()), rel=1e-3)
    r = m.simulate(task)
    assert r.valid
    assert r.metrics["torque_utilisation_peak"] == pytest.approx(row["drive"]["torque_share"],
                                                                 rel=0.05)
    assert r.metrics["ee_error_final"] < 3e-4


def test_a_drive_is_sized_for_the_linkage(tmp_path: Path) -> None:
    m = cases(tmp_path)[1][0].with_drives({})
    d = suggest_drive(m, "j")
    out = d["motor"]["peak_torque"] * d["gearbox"]["ratio"] * d["gearbox"]["efficiency"]
    assert out > 1.5 * G * 0.2 * 1.0  # straight out sideways, all parts together
    r = m.with_drives({"j": d}).simulate(PointToPoint(start={"j": 0.0}, target={"j": 1.2},
                                                      duration=1.0))
    assert r.valid and r.metrics["saturated_fraction"] == 0.0
