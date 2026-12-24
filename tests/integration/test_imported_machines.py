"""URDF and MJCF imports with several joints: what is drawn, driven, held and reported."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from motionproof import services
from motionproof.api.app import create_app
from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import StaticHold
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


def test_a_complete_machine_has_no_findings(machine: MechanicalModel) -> None:
    assert [s for s, _ in dynamics(configured(machine))] == ["ok"]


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
