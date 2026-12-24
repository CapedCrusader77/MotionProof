"""Mimic joints and closed linkages: joints that nothing drives follow the ones that are.

References: virtual work, written out by hand. The motor of a linkage carries the weight of every
part times how far that part rises per radian of the crank.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from motionproof import services
from motionproof.fidelity.static import static_pose
from motionproof.model import MechanicalModel
from motionproof.simulation.couplings import CouplingError
from motionproof.simulation.tasks import PointToPoint, StaticHold
from motionproof.transmissions.sizing import requirements, suggest_drive, undriven
from motionproof.workspace.maps import reliability_map, verify_pose
from tests.physics.test_linear_axis import drive as slide_drive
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
        moved = m.with_drives(m.spec.model_dump(mode="json", by_alias=True)["drives"])
        assert moved.spec.end_effector is not None  # on a part that only follows, it still moves
        moved.spec.end_effector.body = "rocker" if "rocker" in m.body_poses()["bodies"] else "second"
        assert not any("which no driven joint moves" in c["message"]
                       for c in services.readiness(moved)["checks"])
        joints = {j["name"]: j["follows"] for j in m.body_poses()["joints"]}
        assert joints.pop("j") is False and all(joints.values())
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


R, L = 0.05, 0.2  # crank and rod of a slider-crank, m
PISTON, ROD = 0.6, 0.05  # kg
SLIDER_CRANK = f"""<mujoco><compiler angle="radian"/><worldbody>
<body name="crank"><joint name="j" axis="0 -1 0"/>
 <inertial pos="0 0 0" mass="0.2" diaginertia="1e-4 1e-4 1e-4"/>
 <body name="rod" pos="0 0 {R}"><joint name="p" axis="0 -1 0"/>
  <inertial pos="0 0 {L / 2}" mass="{ROD}" diaginertia="2e-4 2e-4 2e-4"/></body></body>
<body name="piston" pos="0 0 {R + L}"><joint name="x" type="slide" axis="0 0 1"/>
 <inertial pos="0 0 0" mass="{PISTON}" diaginertia="1e-4 1e-4 1e-4"/></body></worldbody>
<equality><connect body1="rod" body2="piston" anchor="0 0 {L}"/></equality></mujoco>"""


def height(q: float) -> float:
    return R * math.cos(q) + math.sqrt(L**2 - (R * math.sin(q)) ** 2)


def test_a_linkage_keeps_to_its_side(tmp_path: Path) -> None:
    """A slider-crank fits together with the piston on either side of the crank. Two turns of the
    crank, and jumps between far poses, never change the side; the load is that of the textbook,
    F dx/dq. A direct solution ended on the wrong side for every second angle."""
    m = machine(tmp_path, SLIDER_CRANK, "piston", [0, 0, 0])
    for q in [*np.linspace(-6.2, 6.2, 25), 1.2, -3.0, 5.9, 0.1]:
        assert m.engine.reference_ee({"j": float(q)}) == pytest.approx([0, 0, height(float(q))],
                                                                       abs=1e-8)
    q = 1.2

    def energy(q: float) -> float:
        return G * (PISTON * height(q) + ROD * (R * math.cos(q) + height(q)) / 2)

    load = abs(energy(q + 1e-6) - energy(q - 1e-6)) / 2e-6
    hold = StaticHold(pose={"j": q}, duration=0.3)
    r = m.simulate(hold, keep_trace=True)
    assert r.valid and r.metrics["ee_error_final"] < 1e-4 and r.trace is not None
    assert abs(r.trace["tau_motor"][-1]) * RATIO == pytest.approx(load, rel=5e-3)
    assert requirements(m, hold)["joints"][0]["load_hold"] == pytest.approx(load, rel=2e-3)
    r = m.simulate(PointToPoint(start={"j": 0.0}, target={"j": 1.5}, duration=0.5))
    assert r.valid and r.metrics["ee_error_final"] < 2e-4


def test_a_pose_beyond_the_linkage_is_refused(tmp_path: Path) -> None:
    """Driven by the piston, which starts 0.23 m from the crank and gets no further than 0.25 m."""
    q = 0.8
    x, z = -R * math.sin(q), R * math.cos(q)
    (tmp_path / "m.xml").write_text(f"""<mujoco><compiler angle="radian"/><worldbody>
<body name="crank"><joint name="j" axis="0 -1 0"/>
 <inertial pos="0 0 0" mass="0.2" diaginertia="1e-4 1e-4 1e-4"/>
 <body name="rod" pos="{x} 0 {z}"><joint name="p" axis="0 -1 0"/>
  <inertial pos="0 0 0" mass="{ROD}" diaginertia="2e-4 2e-4 2e-4"/></body></body>
<body name="piston" pos="0 0 {height(q)}"><joint name="x" type="slide" axis="0 0 1"/>
 <inertial pos="0 0 0" mass="{PISTON}" diaginertia="1e-4 1e-4 1e-4"/></body></worldbody>
<equality><connect body1="rod" body2="piston" anchor="{-x} 0 {height(q) - z}"/></equality>
</mujoco>""", encoding="utf-8")
    model = MechanicalModel.from_dict({
        "schema": "motionproof.model/1", "name": "m", "synthetic": True,
        "source": {"kind": "mjcf", "file": "m.xml"},
        "drives": {"x": slide_drive()}, "end_effector": {"body": "piston", "offset": [0, 0, 0]}},
        tmp_path)
    down = model.simulate(PointToPoint(start={"x": 0.0}, target={"x": -0.02}, duration=0.5))
    assert down.valid and down.metrics["travel_error_final"] < 1e-5
    up = model.simulate(PointToPoint(start={"x": 0.0}, target={"x": 0.03}, duration=0.5))
    assert not up.valid and "the linkage does not reach the pose x = 0.0" in up.message
    with pytest.raises(CouplingError, match=r"x = 0\.03"):
        static_pose(model, model.nominal_variant(), {"x": 0.03})


GRIPPER = """<mujoco><compiler angle="radian"/><worldbody>
<body name="upper"><joint name="shoulder" axis="0 -1 0"/>
 <inertial pos="0.2 0 0" mass="2" diaginertia="0.01 0.01 0.01"/>
 <body name="fore" pos="0.4 0 0"><joint name="elbow" axis="0 -1 0"/>
  <inertial pos="0.2 0 0" mass="2" diaginertia="0.01 0.01 0.01"/>
  <body name="crank" pos="0.4 0 0"><joint name="j" axis="0 -1 0"/>
   <inertial pos="0 0 0.02" mass="0.05" diaginertia="1e-5 1e-5 1e-5"/>
   <body name="coupler" pos="0 0 0.04"><joint name="p" axis="0 -1 0"/>
    <inertial pos="0.03 0 0" mass="0.05" diaginertia="1e-5 1e-5 1e-5"/></body></body>
  <body name="rocker" pos="0.46 0 0"><joint name="q" axis="0 -1 0"/>
   <inertial pos="0 0 0.02" mass="0.05" diaginertia="1e-5 1e-5 1e-5"/></body></body></body>
</worldbody>
<equality><connect body1="coupler" body2="rocker" anchor="0.06 0 0"/></equality></mujoco>"""


def test_what_follows_what_swings_and_what_to_drive(tmp_path: Path) -> None:
    """A small linkage at the end of an arm ties only its own joints, not those that carry it."""
    m = machine(tmp_path, GRIPPER, "coupler", [0, 0, 0])
    r = m.simulate(StaticHold(pose={"j": 0.2}, duration=0.05))
    assert "shoulder, elbow are neither driven nor held and move freely" in r.message
    assert undriven(m) == ["shoulder", "elbow"] and undriven(m.with_drives({})) == [
        "shoulder", "elbow", "j"]
    # stretched out, the elbow carries the forearm at 0.2 m and the gripper at 0.4 m or more
    source = suggest_drive(m.with_drives({}), "elbow")["motor"]["source"]
    need = float(source.split("1.5 times the ")[1].split(" ")[0])
    assert need > G * (2 * 0.2 + 0.15 * 0.4 + 0.2 * 0.4)

    three = m.with_drives({j: suggest_drive(m, j) for j in ("shoulder", "elbow", "j")})
    move = PointToPoint(start={"shoulder": 0.0, "elbow": 0.0, "j": 0.0},
                        target={"shoulder": 0.6, "elbow": 0.4, "j": 0.5}, duration=0.8)
    r = three.simulate(move)
    assert r.valid and r.message == "" and r.metrics["angle_error_final"] < 5e-3

    both = m.with_drives({j: suggest_drive(m, j) for j in ("shoulder", "elbow", "j", "q")})
    assert "work against the coupling" in both.simulate(move).message
    assert any("only one joint of each coupling" in c["message"]
               for c in services.readiness(both)["checks"])


def test_a_mimic_pair_that_nothing_drives_is_reported(tmp_path: Path) -> None:
    """And the joint that leads is the one to drive."""
    xml = MIMIC.replace("<worldbody>", '<worldbody><body name="other" pos="0 1 0"><joint name="o" '
                        'axis="0 0 1"/><inertial pos="0 0 0" mass="1" diaginertia="0.01 0.01 0.01"/>'
                        '</body>')
    (tmp_path / "m.xml").write_text(xml, encoding="utf-8")
    m = MechanicalModel.from_dict({
        "schema": "motionproof.model/1", "name": "m", "synthetic": True,
        "source": {"kind": "mjcf", "file": "m.xml"}, "drives": {"o": _drive()},
        "end_effector": {"body": "second", "offset": [0, 0, 0]}}, tmp_path)
    r = m.simulate(StaticHold(pose={"o": 0.0}, duration=0.05))
    assert "j, k are neither driven nor held and move freely" in r.message
    assert undriven(m) == ["j"]


def test_the_light_half_of_a_coupling_does_not_cut_the_step(tmp_path: Path) -> None:
    """A pinion of 1e-6 kg m2 drives an arm through a coupling. It moves the arm with it, so the
    time step belongs to the arm, also when a second joint has a drive."""
    xml = """<mujoco><compiler angle="radian"/><worldbody>
<body name="pinion"><joint name="j" axis="0 -1 0"/>
 <inertial pos="0 0 0" mass="0.01" diaginertia="1e-6 1e-6 1e-6"/></body>
<body name="arm"><joint name="a" axis="0 -1 0"/>
 <inertial pos="0.2 0 0" mass="2" diaginertia="0.01 0.01 0.01"/></body>
<body name="other" pos="0 1 0"><joint name="o" axis="0 -1 0"/>
 <inertial pos="0.2 0 0" mass="2" diaginertia="0.01 0.01 0.01"/></body></worldbody>
<equality><joint joint1="a" joint2="j" polycoef="0 1 0 0 0"/></equality></mujoco>"""
    m = machine(tmp_path, xml, "arm", [0.2, 0, 0]).with_drives({"j": _drive(), "o": _drive()})
    r = m.simulate(StaticHold(pose={"j": 0.3, "o": 0.0}, duration=0.2))
    assert r.valid and r.message == ""
    assert r.metrics["angle_error_final"] == pytest.approx(2 * G * 0.2 / STIFFNESS, rel=0.02)


def place(angle: float) -> list[float]:
    """Of the reported point of the four-bar."""
    return [0.3 - 0.2 * math.sin(angle), 0.0, 0.2 * math.cos(angle)]


def test_a_linkage_goes_straight_on_through_a_change_point(tmp_path: Path) -> None:
    """A parallelogram folds flat at 90 degrees and could go on crossed. The place of a pose must not
    depend on which poses were asked for before: 0.7 rad came out 0.2 m off after 2 rad."""
    m = cases(tmp_path)[1][0]
    for q in (0.7, 2.0, 0.7, math.pi / 2, math.pi / 2 - 1e-4, 2.5, 0.7):
        assert m.engine.reference_ee({"j": q}) == pytest.approx(place(q), abs=1e-7)
    for grid in ([0.2, 0.7, 2.0], [2.0, 0.2, 0.7]):
        for cell in reliability_map(m, {"j": grid}, [{}])["cells"]:
            assert cell["position"] == pytest.approx(place(cell["pose"]["j"]), abs=1e-7)
    r = m.simulate(PointToPoint(start={"j": 0.0}, target={"j": 2.5}, duration=0.6))
    assert r.valid and r.metrics["ee_error_final"] < 3e-4
    assert "passes a change point near j = 1.6" in r.message
    assert m.simulate(StaticHold(pose={"j": 0.7}, duration=0.05)).message == ""


@pytest.mark.parametrize("tilt", [1e-5, 1e-3, 5e-3])
def test_a_tilted_axis_does_not_jam_a_planar_linkage(tmp_path: Path, tilt: float) -> None:
    """No joint can close the gap that a tilt leaves across the plane; play and bending do. The
    motor feels nothing of it, and the point moves aside by the tilt times its height: a rigid loop
    needed six times the torque at 0.1 mrad, and gave no result at all at 1 mrad."""
    m = cases(tmp_path)[1][0]
    made = m.nominal_variant()
    made.joints["j"].tilt_x = tilt
    for task in (StaticHold(pose={"j": 0.7}, duration=0.3),
                 PointToPoint(start={"j": -0.7}, target={"j": 0.9}, duration=0.5)):
        right, r = m.simulate(task), m.engine.run(made, task)
        assert r.valid and r.message == ""
        assert r.metrics["torque_utilisation_peak"] == pytest.approx(
            right.metrics["torque_utilisation_peak"], rel=0.01)
        angle = 0.7 if isinstance(task, StaticHold) else 0.9
        moved = math.hypot(right.metrics["ee_error_final"], tilt * 0.2 * math.cos(angle))
        assert r.metrics["ee_error_final"] == pytest.approx(moved, rel=0.03)
        level1 = static_pose(m, made, {"j": angle})["metrics"]["ee_error_final"]
        assert r.metrics["ee_error_final"] == pytest.approx(level1, abs=5e-7)


def test_axes_rounded_in_the_file(tmp_path: Path) -> None:
    """They are not joints that work against each other."""
    m = machine(tmp_path, FOUR_BAR.replace('name="q" axis="0 -1 0"', 'name="q" axis="1e-5 -1 0"'),
                "coupler", [0.3, 0, 0])
    r = m.simulate(StaticHold(pose={"j": 0.7}, duration=0.3))
    assert r.valid and r.message == ""
    assert r.metrics["ee_error_final"] == pytest.approx(
        G * math.sin(0.7) * 0.2 / STIFFNESS * 0.2, rel=0.01)


def test_a_linkage_drawn_flat_on_a_driven_arm(tmp_path: Path) -> None:
    """At the pose of the file one motion more is free than everywhere else."""
    xml = """<mujoco><compiler angle="radian"/><worldbody>
<body name="arm"><joint name="s" axis="0 -1 0"/>
 <inertial pos="0.2 0 0" mass="2" diaginertia="0.01 0.01 0.01"/>
 <body name="crank" pos="0.4 0 0"><joint name="j" axis="0 -1 0"/>
  <inertial pos="0.1 0 0" mass="0.4" diaginertia="1e-3 1e-3 1e-3"/>
  <body name="coupler" pos="0.2 0 0"><joint name="p" axis="0 -1 0"/>
   <inertial pos="0.15 0 0" mass="0.6" diaginertia="1e-3 1e-3 1e-3"/></body></body>
 <body name="rocker" pos="0.7 0 0"><joint name="q" axis="0 -1 0"/>
  <inertial pos="0.1 0 0" mass="0.4" diaginertia="1e-3 1e-3 1e-3"/></body></body></worldbody>
<equality><connect body1="coupler" body2="rocker" anchor="0.3 0 0"/></equality></mujoco>"""
    m = machine(tmp_path, xml, "coupler", [0.3, 0, 0]).with_drives({"s": _drive(), "j": _drive()})
    pose = {"s": 0.1, "j": 0.5}
    r = m.simulate(StaticHold(pose=pose, duration=0.3))
    assert r.valid and r.message == ""
    level1 = static_pose(m, m.nominal_variant(), pose)["metrics"]
    assert r.metrics["ee_error_final"] == pytest.approx(level1["ee_error_final"], rel=0.01)


def test_a_light_linkage_with_one_drive_gets_its_step_along_the_way(tmp_path: Path) -> None:
    """At 0 the piston stands still for a moment and only a light crank and rod are left. A move that
    starts elsewhere was given a time step for the heavy piston and fell apart on the way."""
    xml = SLIDER_CRANK.replace('mass="0.2" diaginertia', 'mass="0.02" diaginertia').replace(
        f'mass="{ROD}" diaginertia="2e-4 2e-4 2e-4"', 'mass="0.005" diaginertia="2e-6 2e-6 2e-6"')
    m = machine(tmp_path, xml, "piston", [0, 0, 0])
    r = m.simulate(PointToPoint(start={"j": 0.6}, target={"j": -0.6}, duration=0.2))
    assert r.valid and "time step cut" in r.message
    level1 = static_pose(m, m.nominal_variant(), {"j": -0.6})["metrics"]["ee_error_final"]
    assert r.metrics["ee_error_final"] == pytest.approx(level1, rel=0.02)


def test_far_and_impossible_poses(tmp_path: Path) -> None:
    pair, bar = (m for m, *_ in cases(tmp_path))
    # a mimic joint has one place only, however far away
    joints = {j["name"]: j["value"] for j in pair.body_poses({"j": 1e7})["joints"]}
    assert joints["k"] == pytest.approx(-1e7)
    with pytest.raises(CouplingError, match="too many turns away"):
        bar.engine.reference_ee({"j": 1e7})
    with pytest.raises(ValidationError, match="finite"):
        StaticHold(pose={"j": math.inf})


def test_a_map_counts_the_variants_that_do_not_get_there(tmp_path: Path,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    m = cases(tmp_path)[1][0]
    calls = iter([None, CouplingError("does not reach"), None])

    def some(*args: object) -> dict[str, object]:
        if error := next(calls):
            raise error
        return {"metrics": {"ee_error_final": 1e-4}}

    monkeypatch.setattr("motionproof.workspace.maps.static_pose", some)
    cell = reliability_map(m, {"j": [0.5]}, [{}, {}, {}], position_tolerance=1e-3)["cells"][0]
    assert cell["samples"] == 2 and cell["not_reached"] == 1
    assert cell["within_tolerance"] == pytest.approx(2 / 3)
    with pytest.raises(ValueError, match="no variant gives a valid simulation.*too many turns"):
        verify_pose(m, {"j": 1e7}, [{}])
