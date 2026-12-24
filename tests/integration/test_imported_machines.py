"""URDF and MJCF imports with several joints: what is drawn, driven, held and reported."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient

from motionproof import services
from motionproof.api.app import create_app
from motionproof.fidelity.static import static_pose
from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import PointToPoint, StaticHold
from tests.conftest import signed_in
from tests.physics.test_linear_axis import drive as slide_drive

A = "/api/v1"
URDF = """<robot name="arm">
<link name="base"><visual><geometry><box size="0.1 0.1 0.05"/></geometry></visual>
 <collision><geometry><box size="0.1 0.1 0.05"/></geometry></collision>
 <inertial><mass value="1"/><inertia ixx="0.01" iyy="0.01" izz="0.01" ixy="0" ixz="0" iyz="0"/></inertial></link>
<link name="lift"><collision><geometry><box size="0.05 0.05 0.1"/></geometry></collision>
 <inertial><mass value="1"/><inertia ixx="0.01" iyy="0.01" izz="0.01" ixy="0" ixz="0" iyz="0"/></inertial></link>
<link name="tool"><collision><geometry><cylinder radius="0.01" length="0.1"/></geometry></collision>
 <inertial><origin xyz="0.1 0 0"/><mass value="0.5"/><inertia ixx="0.001" iyy="0.001" izz="0.001" ixy="0" ixz="0" iyz="0"/></inertial></link>
<joint name="z" type="prismatic"><parent link="base"/><child link="lift"/><axis xyz="0 0 1"/>
 <limit lower="0" upper="0.3" effort="100" velocity="1"/></joint>
<joint name="swing" type="revolute"><parent link="lift"/><child link="tool"/><axis xyz="0 1 0"/>
 <limit lower="-1.5" upper="1.5" effort="10" velocity="1"/></joint></robot>"""


@pytest.fixture
def machine(tmp_path: Path) -> MechanicalModel:
    (tmp_path / "arm.urdf").write_text(URDF, encoding="utf-8")
    model, _ = services.import_to_directory(tmp_path / "arm.urdf", tmp_path / "model")
    return model


def configured(model: MechanicalModel, **change: Any) -> MechanicalModel:
    raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw |= {"drives": {"z": slide_drive()}, "held_joints": {"swing": 0.0},
            "end_effector": {"body": "tool", "offset": [0.2, 0, 0]}} | change
    return MechanicalModel.from_dict(raw, model.directory)


def dynamics(model: MechanicalModel) -> list[tuple[str, str]]:
    return [(c["status"], c["message"]) for c in services.readiness(model)["checks"]
            if c["area"] == "dynamics"]


def test_the_base_of_a_robot_is_drawn(machine: MechanicalModel) -> None:
    """MuJoCo merges a URDF's base link into the world, which the import used to leave out."""
    first = machine.inventory["components"][0]
    assert (first["id"], first["name"], first["group"]) == ("world", "fixed parts", "fixed")
    assert (machine.geometry_dir / first["mesh"]).stat().st_size > 0
    assert machine.body_poses()["bodies"]["world"]["pos"] == [0, 0, 0]
    assert [c["id"] for c in machine.inventory["components"][1:]] == ["lift", "tool"]
    assert [(j["name"], j["type"]) for j in machine.inventory["dynamics"]["joints"]] == [
        ("z", "prismatic"), ("swing", "revolute")]


def test_overlapping_collision_shapes_do_not_push_the_links_apart(machine: MechanicalModel
                                                                  ) -> None:
    """The boxes and the cylinder of this robot overlap at its zero pose, as they do in most URDF
    files. The screw carries 1.5 kg: M g p / 2 pi at the motor, M g / k of sag. With contacts the
    motor sat at its limit and the tool was 69 mm away."""
    r = configured(machine).simulate(StaticHold(pose={"z": 0.0}, duration=0.3), keep_trace=True)
    load, trace = 1.5 * 9.81, r.trace
    assert trace is not None
    assert abs(trace["tau_motor"][-1]) == pytest.approx(load * 5e-3 / (2 * math.pi), rel=0.005)
    assert r.metrics["torque_utilisation_peak"] < 1.05 * load * 5e-3 / (2 * math.pi) / 2.0
    assert r.metrics["travel_error_final"] == pytest.approx(load / 2e7, rel=0.02)


@pytest.mark.parametrize("joint,body,extra,said", [
    ("", "", '<actuator><position joint="j" kp="500"/></actuator>', "1 actuator"),
    ("", 'gravcomp="1"', "", "gravity compensation"),
    ('armature="0.1"', "", "", "armature of driven joints"),
    ("", "", '<option integrator="RK4"><flag limit="disable" frictionloss="disable" '
     'gravity="disable"/></option>', "")])
def test_what_a_file_says_about_actuation_does_not_act(tmp_path: Path, joint: str, body: str,
                                                       extra: str, said: str) -> None:
    """A 1 kg arm at 0.8 rad: the motor carries m g L cos(q) / N and the gearbox winds up by
    m g L cos(q) / k, whatever actuator, compensation or armature the file brings. The move after
    it takes the torque of the same file without them."""
    def arm(joint: str, body: str, extra: str) -> MechanicalModel:
        (tmp_path / "m.xml").write_text(
            '<mujoco><compiler angle="radian"/><worldbody>'
            f'<body name="arm" {body}><joint name="j" type="hinge" axis="0 -1 0" {joint}/>'
            '<inertial pos="0.3 0 0" mass="1" diaginertia="1e-4 1e-4 1e-4"/></body></worldbody>'
            f'{extra}</mujoco>', encoding="utf-8")
        turning = slide_drive(gearbox={"travel_per_rev": None, "ratio": 20.0, "stiffness": 2000.0})
        return MechanicalModel.from_dict({
            "schema": "motionproof.model/1", "name": "m", "synthetic": True,
            "source": {"kind": "mjcf", "file": "m.xml"}, "drives": {"j": turning},
            "end_effector": {"body": "arm", "offset": [0.3, 0, 0]}}, tmp_path)

    model = arm(joint, body, extra)
    r = model.simulate(StaticHold(pose={"j": 0.8}, duration=0.4)).metrics
    load = 9.81 * 0.3 * math.cos(0.8)
    assert r["torque_utilisation_peak"] == pytest.approx(load / 20 / 2, rel=0.01)
    assert r["angle_error_final"] == pytest.approx(load / 2000, rel=0.01)
    assert not said or any(s == "info" and said in m for s, m in dynamics(model))
    move = PointToPoint(start={"j": 0.0}, target={"j": 1.0}, duration=0.3)
    plain = arm("", "", '<option integrator="implicitfast"/>') if "option" in extra else \
        arm("", "", "")
    assert model.simulate(move).metrics == plain.simulate(move).metrics


def test_a_counterbalance_spring_carries_its_share(tmp_path: Path) -> None:
    """Spring at rest at 1.2 rad with 4 N m/rad: at 0.8 rad it lifts with 1.6 N m of the
    2.05 N m. The run starts in equilibrium, both levels agree, and friction holds what is left."""
    (tmp_path / "m.xml").write_text(
        '<mujoco><compiler angle="radian"/><worldbody><body name="arm">'
        '<joint name="j" type="hinge" axis="0 -1 0" stiffness="4" springref="1.2"/>'
        '<inertial pos="0.3 0 0" mass="1" diaginertia="1e-4 1e-4 1e-4"/></body></worldbody>'
        '</mujoco>', encoding="utf-8")
    model = MechanicalModel.from_dict({
        "schema": "motionproof.model/1", "name": "m", "synthetic": True,
        "source": {"kind": "mjcf", "file": "m.xml"}, "end_effector": {"body": "arm",
                                                                      "offset": [0.3, 0, 0]},
        "drives": {"j": slide_drive(friction=0.2, gearbox={"travel_per_rev": None, "ratio": 20.0,
                                                          "stiffness": 2000.0})}}, tmp_path)
    left = 9.81 * 0.3 * math.cos(0.8) - 4 * (1.2 - 0.8)
    r = model.simulate(StaticHold(pose={"j": 0.8}, duration=0.3))
    assert r.trace["q_out"][0] == pytest.approx(0.8 - left / 2000, abs=1e-6)
    assert np.ptp(r.trace["q_out"]) < 1e-6
    low = static_pose(model, model.nominal_variant(), {"j": 0.8})["metrics"]
    for metrics in (r.metrics, low):
        assert metrics["angle_error_final"] == pytest.approx(left / 2000, rel=0.01)
        assert metrics["torque_utilisation_peak"] == pytest.approx(left / 20 / 2, rel=0.01)


def test_a_complete_machine_has_no_findings(machine: MechanicalModel) -> None:
    found = dynamics(configured(machine))
    assert [s for s, _ in found] == ["ok", "info"]
    assert "contacts between parts are not simulated" in found[1][1]


def test_a_joint_that_nobody_holds_is_named(machine: MechanicalModel) -> None:
    found = dynamics(configured(machine, held_joints={}))
    assert ("warning", "swing has no drive and is not held: free to swing or slide in every "
                       "simulation") in found


def test_a_reported_point_that_no_drive_moves_is_an_error(machine: MechanicalModel) -> None:
    """Its error is zero whatever the tolerances do, so every scenario would pass."""
    turning = slide_drive(gearbox={"travel_per_rev": None, "ratio": 50.0, "stiffness": 2000.0,
                                   "backlash": 0.01})
    model = configured(machine, drives={"swing": turning},
                       held_joints={"z": 0.0}, end_effector={"body": "lift"})
    r = model.simulate(StaticHold(pose={"swing": 0.3}, duration=0.1)).metrics
    assert r["ee_error_max"] < 1e-6 < 1e-3 < r["angle_error_max"]
    assert any(s == "error" and "its error would always be zero" in m for s, m in dynamics(model))


def test_joints_past_the_reported_point_are_named(machine: MechanicalModel) -> None:
    turning = slide_drive(gearbox={"travel_per_rev": None})
    model = configured(machine, drives={"z": slide_drive(), "swing": turning}, held_joints={},
                       end_effector={"body": "lift"})
    assert any(s == "warning" and "errors of swing" in m for s, m in dynamics(model))


def test_deleting_a_tolerance_takes_its_effects_along(tmp_path: Path) -> None:
    client = signed_in(TestClient(create_app(tmp_path)))
    pid = client.post(f"{A}/projects", json={"name": "p"}).json()["id"]
    mid = client.post(f"{A}/models/import", data={"project_id": pid},
                      files=[("files", ("arm.urdf", URDF.encode()))]).json()["id"]
    assert client.post(f"{A}/mechanics/configure", json={
        "model_id": mid, "drives": {"z": slide_drive()}, "held_joints": {"swing": 0.0},
        "end_effector": {"body": "tool"}}).status_code == 200
    tol = {"id": "lead", "component": "screw", "parameter": "lead", "category": "mechanical",
           "characteristic": "lead", "nominal": 0, "lower": -0.1, "upper": 0.1, "unit": "mm/m",
           "distribution": {"type": "uniform", "low": -0.1, "high": 0.1}, "source": "test",
           "confidence": "assumed"}
    assert client.post(f"{A}/tolerances", params={"model_id": mid}, json=tol).status_code == 201
    effect = {"tolerance": "lead", "joint": "z", "target": "lead_error", "mode": "set", "gain": 1}
    spec = client.post(f"{A}/mechanics/configure",
                       json={"model_id": mid, "effects": [effect]}).json()["spec"]
    assert spec["effects"] == [effect]
    findings = client.get(f"{A}/tolerances", params={"model_id": mid}).json()["findings"]
    assert not any("cannot influence" in f["message"] for f in findings)
    assert client.delete(f"{A}/tolerances/lead", params={"model_id": mid}).status_code == 200
    assert client.get(f"{A}/models/{mid}").json()["spec"]["effects"] == []
