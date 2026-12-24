"""URDF and MJCF files as they are published: a folder with meshes, includes and package paths.

The parts are boxes of known size and density, so that masses and holding torques are known in
closed form."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import mujoco
import pytest
import trimesh
from fastapi.testclient import TestClient

from motionproof import services
from motionproof.api.app import create_app
from motionproof.cad.importers import ImportFailure
from motionproof.cad.robots import differences
from motionproof.model import MechanicalModel
from motionproof.reference import EXAMPLE_ARM
from motionproof.simulation.tasks import PointToPoint, StaticHold
from motionproof.transmissions.sizing import requirements, undriven
from tests.conftest import signed_in
from tests.physics.test_linear_axis import drive as slide_drive

A = "/api/v1"
G = 9.81


def box(path: Path, size: tuple[float, float, float], centre: tuple[float, float, float],
        text: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mesh = trimesh.creation.box(extents=size)
    mesh.apply_translation(centre)
    data: Any = mesh.export(file_type="stl_ascii" if text else path.suffix[1:])
    path.write_bytes(data.encode() if isinstance(data, str) else data)


def urdf(inertial: str = "", visual: str = "visual/part.stl", collision: str = "collision/part.stl",
         ) -> str:
    mesh = '<{0}><geometry><mesh filename="package://arm_description/meshes/{1}"/></geometry></{0}>'
    return f"""<robot name="arm"><link name="base"/><link name="arm">{inertial}
{mesh.format("visual", visual)}{mesh.format("collision", collision)}</link>
<joint name="shoulder" type="revolute"><parent link="base"/><child link="arm"/>
<axis xyz="0 -1 0"/><limit lower="-1.5" upper="1.5" effort="10" velocity="1"/></joint></robot>"""


def package(root: Path, model: str, text: bool = False) -> Path:
    """arm_description/urdf/arm.urdf with two different meshes that are both called part.stl: the
    collision box of 0.4 x 0.05 x 0.05 m that starts at the joint, and a finer visual shape."""
    folder = root / "arm_description"
    (folder / "urdf").mkdir(parents=True)
    (folder / "urdf" / "arm.urdf").write_text(model, encoding="utf-8")
    box(folder / "meshes/collision/part.stl", (0.4, 0.05, 0.05), (0.2, 0, 0), text)
    box(folder / "meshes/visual/part.stl", (0.4, 0.01, 0.03), (0.2, 0, 0))
    return folder / "urdf" / "arm.urdf"


def turning(model: MechanicalModel, joint: str, body: str, reach: float) -> MechanicalModel:
    raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw |= {"drives": {joint: slide_drive(gearbox={"travel_per_rev": None, "ratio": 20.0,
                                                   "stiffness": 2000.0})},
            "end_effector": {"body": body, "offset": [reach, 0, 0]}}
    return MechanicalModel.from_dict(raw, model.directory)


def extent(model: MechanicalModel, component: str) -> list[float]:
    c = next(c for c in model.inventory["components"] if c["id"] == component)
    drawn: Any = trimesh.load(model.geometry_dir / c["mesh"], force="mesh")
    return [round(float(v), 3) for v in drawn.extents]


@pytest.mark.parametrize("text", [False, True])
def test_a_ros_package_is_read_where_it_lies(tmp_path: Path, text: bool) -> None:
    """The URDF states no mass: it follows from the collision box, 1 kg at 1000 kg/m3, and not from
    the visual file of the same name. The picture shows the visual one."""
    model, inv = services.import_to_directory(package(tmp_path, urdf(), text), tmp_path / "m")
    assert inv["dynamics"]["total_mass_kg"] == pytest.approx(1.0, rel=1e-6)
    assert extent(model, "arm") == [400.0, 10.0, 30.0]
    assert inv["warnings"] == []
    r = turning(model, "shoulder", "arm", 0.4).simulate(
        StaticHold(pose={"shoulder": 0.6}, duration=0.4)).metrics
    assert r["angle_error_final"] == pytest.approx(G * 0.2 * math.cos(0.6) / 2000, rel=0.01)
    # the model stands alone, and what it was made from lies next to it
    assert "mesh" not in (model.directory / model.spec.source.file).read_text(encoding="utf-8")
    kept = {p.relative_to(model.directory / "original").as_posix() for p in
            (model.directory / "original").rglob("*") if p.is_file()}
    assert kept == {"urdf/arm.urdf", "meshes/visual/part.stl", "meshes/collision/part.stl"}


def test_meshes_that_are_missing_are_not_needed_for_stated_masses(tmp_path: Path) -> None:
    stated = ('<inertial><origin xyz="0.3 0 0"/><mass value="2"/><inertia ixx="0.01" iyy="0.01" '
              'izz="0.01" ixy="0" ixz="0" iyz="0"/></inertial>')
    path = tmp_path / "arm.urdf"
    path.write_text(urdf(stated, "arm.dae", "gone.stl"), encoding="utf-8")
    model, inv = services.import_to_directory(path, tmp_path / "m")
    assert inv["dynamics"]["total_mass_kg"] == 2.0
    said = " ".join(inv["warnings"])
    assert "gone.stl" in said and "arm.dae" in said and "arm: no shape to draw" in said
    r = turning(model, "shoulder", "arm", 0.4).simulate(
        StaticHold(pose={"shoulder": 0.0}, duration=0.4)).metrics
    assert r["angle_error_final"] == pytest.approx(2 * G * 0.3 / 2000, rel=0.01)
    # a mass that follows from a shape cannot be guessed
    path.write_text(urdf("", "arm.dae", "gone.stl"), encoding="utf-8")
    with pytest.raises(ImportFailure, match=r"mass of 'arm' follows from the mesh .*gone\.stl"):
        services.import_to_directory(path, tmp_path / "m2")


MAIN = """<mujoco model="lift"><include file="../robot/shared.xml"/>
<compiler meshdir="../robot/assets"/>
<worldbody><body name="base"><freejoint/><inertial pos="0 0 0" mass="5" diaginertia="0.1 0.1 0.1"/>
<body name="arm" euler="0 0 0.12345678901234567"><joint axis="0 -1 0" range="-1.2 1.3333333333333333"/>
<geom class="look" mesh="arm"/><geom class="look" type="box" pos="0.1 0 0" size="0.01 0.01 0.01"/>
<geom mesh="arm" type="mesh" density="800"/>
<geom type="sphere" size="0.02" pos="0.4 0 0" mass="0.25"/>
<body name="tool" pos="0.4 0 0"/></body></body></worldbody>
<actuator><adhesion name="m" body="tool" ctrlrange="0 1"/></actuator></mujoco>"""
SHARED = """<mujocoinclude><compiler angle="radian" autolimits="true"/>
<asset><texture name="t" type="2d" file="wood.png"/><material name="wood" texture="t"/>
<mesh file="arm.obj" scale="0.001 0.001 0.001"/></asset>
<default><default class="look"><geom type="mesh" contype="0" conaffinity="0" mass="0"
material="wood"/></default></default></mujocoinclude>"""


def scene(root: Path) -> Path:
    (root / "scenes").mkdir(parents=True)
    (root / "scenes" / "scene.xml").write_text(MAIN, encoding="utf-8")
    box(root / "robot" / "assets" / "arm.obj", (400.0, 50.0, 50.0), (200.0, 0, 0))
    (root / "robot" / "shared.xml").write_text(SHARED, encoding="utf-8")
    return root / "scenes" / "scene.xml"


def test_a_model_of_several_files_becomes_one_with_the_same_numbers(tmp_path: Path) -> None:
    """Includes, a mesh folder, a missing texture, a body turned by an angle with 17 digits, a joint
    without a name, a base that floats and is held in place."""
    model, inv = services.import_to_directory(scene(tmp_path / "in"), tmp_path / "m")
    m = model.mj_model
    assert m is not None
    assert [(j["name"], j["type"]) for j in inv["dynamics"]["joints"]] == [("joint_1", "revolute")]
    assert any("base floats in the file and is held in place" in w for w in inv["warnings"])
    assert m.jnt_range[0].tolist() == [-1.2, 1.3333333333333333]
    assert m.body("arm").quat[3] == pytest.approx(math.sin(0.12345678901234567 / 2), abs=1e-15)
    mass, load = 0.8 + 0.25, 0.8 * G * 0.2 + 0.25 * G * 0.4
    assert m.body("arm").mass[0] == pytest.approx(mass, rel=1e-6)
    # 0.8 kg box and 0.25 kg ball about their common centre of mass at 0.2476 m
    com = load / G / mass
    about_y = 0.8 * (0.4**2 + 0.05**2) / 12 + 0.8 * (com - 0.2) ** 2 \
        + 0.25 * 0.4 * 0.02**2 + 0.25 * (0.4 - com) ** 2
    assert sorted(m.body("arm").inertia)[1] == pytest.approx(about_y, rel=1e-5)
    assert extent(model, "arm") == [400.0, 50.0, 50.0]  # without the ball, a collision shape

    ready = turning(model, "joint_1", "tool", 0.0)
    r = ready.simulate(StaticHold(pose={"joint_1": 0.0}, duration=0.4)).metrics
    assert r["angle_error_final"] == pytest.approx(load / 2000, rel=0.01)
    said = [c["message"] for c in services.readiness(ready)["checks"] if c["area"] == "dynamics"]
    assert not any("free to swing" in s for s in said)


def test_a_floating_base_of_an_older_import_is_held_in_place(tmp_path: Path) -> None:
    """The file in the model directory still has the free joint, a key frame for it and a sensor."""
    (tmp_path / "m.xml").write_text(
        '<mujoco><compiler angle="radian"/><worldbody><body name="base" pos="0 0 1"><freejoint '
        'name="root"/><inertial pos="0 0 0" mass="3" diaginertia="0.1 0.1 0.1"/><body name="arm">'
        '<joint name="j" axis="0 -1 0"/><inertial pos="0.3 0 0" mass="1" diaginertia="1e-4 1e-4 1e-4"/>'
        '</body></body></worldbody><keyframe><key qpos="0 0 1 1 0 0 0 0.5"/></keyframe></mujoco>',
        encoding="utf-8")
    model = turning(MechanicalModel.from_dict({
        "schema": "motionproof.model/1", "name": "m", "synthetic": True,
        "source": {"kind": "mjcf", "file": "m.xml"}}, tmp_path), "j", "arm", 0.3)
    assert model.joint_names() == ["j"] and model.floating == ["base"]
    r = model.simulate(StaticHold(pose={"j": 0.0}, duration=0.4))
    assert r.valid and r.message == ""
    assert r.metrics["angle_error_final"] == pytest.approx(G * 0.3 / 2000, rel=0.01)
    assert any("base can float in the file" in c["message"]
               for c in services.readiness(model)["checks"])


def test_the_comparison_of_two_models_sees_what_matters() -> None:
    def arm(change: tuple[str, str] = ("", "")) -> mujoco.MjModel:
        text = ('<mujoco><compiler angle="radian"/><worldbody><body name="a" pos="0 0 1"><joint '
                'range="-1 1" limited="true" stiffness="2" damping="0.1"/><inertial pos="0.1 0 0" '
                'mass="1" diaginertia="0.01 0.02 0.025"/></body></worldbody></mujoco>')
        assert change[0] in text
        return mujoco.MjModel.from_xml_string(text.replace(*change))

    assert differences(arm(), arm()) == []
    for change, name in ((('mass="1"', 'mass="1.000001"'), "body_mass"),
                         (('0.02 0.025"', '0.02 0.0250001"'), "body_inertia"),
                         (('range="-1 1"', 'range="-1 1.00001"'), "jnt_range"),
                         (('pos="0 0 1"', 'pos="0 1e-8 1"'), "body_pos"),
                         (('stiffness="2"', 'stiffness="2.001"'), "jnt_stiffness")):
        assert name in differences(arm(), arm(change)), name


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return signed_in(TestClient(create_app(tmp_path / "home")))


def send(client: TestClient, folder: Path, **form: str) -> Any:
    project = client.post(f"{A}/projects", json={"name": "p"}).json()["id"]
    files = [("files", (p.relative_to(folder.parent).as_posix(), p.read_bytes()))
             for p in sorted(folder.rglob("*")) if p.is_file()]
    return client.post(f"{A}/models/import", data={"project_id": project, **form}, files=files)


def test_a_folder_is_uploaded_with_its_paths(tmp_path: Path, client: TestClient) -> None:
    folder = package(tmp_path, urdf()).parent.parent
    r = send(client, folder, main="arm_description/urdf/arm.urdf")
    assert r.status_code == 201, r.text
    assert r.json()["inventory"]["dynamics"]["total_mass_kg"] == pytest.approx(1.0, rel=1e-6)
    assert client.get(f"{A}/models/{r.json()['id']}/meshes/arm").status_code == 200
    r = send(client, folder, main="arm.urdf")
    assert r.status_code == 422 and "not among the uploaded files" in r.text


def test_single_files_find_each_other_by_name(tmp_path: Path, client: TestClient) -> None:
    """A browser that is given files instead of a folder sends bare names."""
    source = package(tmp_path, urdf(visual="collision/part.stl"))
    project = client.post(f"{A}/projects", json={"name": "p"}).json()["id"]
    mesh = source.parent.parent / "meshes/collision/part.stl"
    r = client.post(f"{A}/models/import", data={"project_id": project}, files=[
        ("files", ("arm.urdf", source.read_bytes())), ("files", ("part.stl", mesh.read_bytes()))])
    assert r.status_code == 201, r.text
    assert r.json()["inventory"]["dynamics"]["total_mass_kg"] == pytest.approx(1.0, rel=1e-6)


@pytest.mark.parametrize("path", ["{outside}/secret.xml", "../../../../../../../../{outside}/secret.xml",
                                  "file://{outside}/secret.xml", "package://x/../../secret.xml"])
def test_an_upload_cannot_name_files_of_the_server(tmp_path: Path, client: TestClient, path: str
                                                   ) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.xml").write_text("<mujocoinclude><worldbody><body name='secret'/>"
                                        "</worldbody></mujocoinclude>", encoding="utf-8")
    box(outside / "secret.stl", (1, 1, 1), (0, 0, 0))
    folder = tmp_path / "up"
    folder.mkdir()
    name = path.format(outside=outside)
    (folder / "a.xml").write_text(f'<mujoco><include file="{name}"/></mujoco>', encoding="utf-8")
    r = send(client, folder)
    assert r.status_code == 422 and "was not found" in r.text
    (folder / "a.xml").write_text(
        f'<mujoco><asset><mesh name="s" file="{name.replace(".xml", ".stl")}"/></asset><worldbody>'
        '<body name="b"><joint/><geom type="mesh" mesh="s"/></body></worldbody></mujoco>',
        encoding="utf-8")
    r = send(client, folder)
    assert r.status_code == 422 and "was not found" in r.text


def test_messages_for_files_that_cannot_work(tmp_path: Path) -> None:
    path = tmp_path / "arm.urdf"
    path.write_text('<robot xmlns:xacro="http://ros.org/wiki/xacro" name="a"><xacro:include '
                    'filename="x"/></robot>', encoding="utf-8")
    with pytest.raises(ImportFailure, match="xacro template"):
        services.import_to_directory(path, tmp_path / "m")
    path.write_text("<robot name='a'><link", encoding="utf-8")
    with pytest.raises(ImportFailure, match="not valid XML"):
        services.import_to_directory(path, tmp_path / "m")
    # two different files of the same name, and nothing that tells which one is meant
    for folder in ("left", "right"):
        box(tmp_path / folder / "part.stl", (0.1, 0.1, 0.1 if folder == "left" else 0.2), (0, 0, 0))
    path.write_text(urdf(), encoding="utf-8")
    with pytest.raises(ImportFailure, match="2 different files of that name"):
        services.import_to_directory(path, tmp_path / "m")


def test_a_task_past_the_end_of_the_travel_says_so(tmp_path: Path) -> None:
    model, _ = services.import_to_directory(package(tmp_path, urdf()), tmp_path / "m")
    ready = turning(model, "shoulder", "arm", 0.4)
    far = PointToPoint(start={"shoulder": 0.0}, target={"shoulder": 1.6}, duration=0.4)
    r = ready.simulate(far)
    assert "sends 'shoulder' to 1.6 rad, past the end of its travel at 1.5 rad" in r.message
    assert r.metrics["angle_error_final"] > 0.05
    r = ready.simulate(far.model_copy(update={"target": {"shoulder": 1.4}}))
    assert "past the end" not in r.message and r.metrics["angle_error_final"] < 0.01
    raw = ready.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["drives"]["shoulder"]["limits"] = [-1.0, 1.55]  # a mechanical stop is stiff
    r = MechanicalModel.from_dict(raw, model.directory).simulate(far)
    assert "past the end of its travel at 1.55 rad" in r.message
    assert r.metrics["angle_error_final"] == pytest.approx(0.05, rel=0.05)


def test_from_a_folder_to_a_moving_robot(tmp_path: Path, client: TestClient) -> None:
    """Import, suggested drive, loads and a run over the API. The URDF allows 10 N*m and 1 rad/s;
    the arm of 1 kg and 0.4 m needs m g L / 2 = 1.96 N*m to be held straight out."""
    folder = package(tmp_path, urdf()).parent.parent
    mid = send(client, folder, main="arm_description/urdf/arm.urdf").json()["id"]
    task = {"type": "point_to_point", "start": {"shoulder": 0.0}, "target": {"shoulder": 0.8},
            "duration": 1.6}
    assert client.post(f"{A}/tasks/loads", json={"model_id": mid, "task": task}).status_code == 422
    drives = client.post(f"{A}/mechanics/suggest", json={
        "model_id": mid, "joints": ["shoulder"]}).json()
    d = drives["shoulder"]
    out = d["motor"]["peak_torque"] * d["gearbox"]["ratio"] * d["gearbox"]["efficiency"]
    assert 10.0 <= out < 11.5 and "10 N*m the model file allows" in d["motor"]["source"]
    assert d["motor"]["max_speed"] >= d["gearbox"]["ratio"] * 1.0
    r = client.post(f"{A}/mechanics/configure", json={
        "model_id": mid, "drives": drives, "end_effector": {"body": "arm", "offset": [0.4, 0, 0]}})
    assert r.status_code == 200, r.text
    row = client.post(f"{A}/tasks/loads", json={"model_id": mid, "task": task}).json()["joints"][0]
    assert row["load_hold"] == pytest.approx(G * 0.2, rel=1e-6)
    run = client.post(f"{A}/tasks", json={"model_id": mid, "task": task}).json()
    assert run["valid"] and run["metrics"]["angle_error_final"] < 2e-3
    assert run["metrics"]["torque_utilisation_peak"] == pytest.approx(
        row["drive"]["torque_share"], rel=0.05)
    r = client.post(f"{A}/mechanics/suggest", json={"model_id": mid, "joints": ["elbow"]})
    assert r.status_code == 422 and "does not exist" in r.text


def test_the_command_line_does_the_same(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from motionproof.cli.main import app

    run = CliRunner().invoke
    assert run(app, ["reference", "arm", str(tmp_path / "arm.urdf")]).exit_code == 0
    assert (tmp_path / "arm.urdf").read_bytes() == EXAMPLE_ARM.read_bytes()
    source, folder = package(tmp_path, urdf()), tmp_path / "m"
    r = run(app, ["model", "import", str(source), str(folder)])
    assert r.exit_code == 0 and "model drives" in r.output
    task = tmp_path / "task.yaml"
    task.write_text("{type: static_hold, pose: {shoulder: 0.0}, duration: 0.3}", encoding="utf-8")
    r = run(app, ["model", "loads", str(folder), str(task), "--joint", "shoulder"])
    assert r.exit_code == 0 and "1.962 N*m" in r.output
    r = run(app, ["model", "drives", str(folder), "--save"])
    assert r.exit_code == 0 and "1 drives added" in " ".join(r.output.split())
    r = run(app, ["model", "loads", str(folder), str(task), "--json"])
    assert '"torque_share"' in r.output
    r = run(app, ["model", "simulate", str(folder), str(task)])
    assert r.exit_code == 0 and "torque_utilisation_peak" in r.output
    r = run(app, ["model", "drives", str(folder)])
    assert r.exit_code == 2 and "every joint is driven or held" in r.output
    before = (folder / "model.yaml").read_bytes()
    r = run(app, ["model", "drives", str(folder), "shoulder", "--save"])  # not over real data
    assert r.exit_code == 2 and "already driven" in r.output
    assert (folder / "model.yaml").read_bytes() == before


def test_limits_of_the_actuators_in_a_file_size_the_drive(tmp_path: Path) -> None:
    """An MJCF motor of 2 N*m with a gear of 4, limited to 6 N*m at the joint."""
    (tmp_path / "a.xml").write_text(
        '<mujoco><compiler angle="radian"/><worldbody><body name="arm"><joint name="j" axis="0 -1 0" '
        'actuatorfrcrange="-6 6" actuatorfrclimited="true"/><inertial pos="0.2 0 0" mass="1" '
        'diaginertia="0.01 0.01 0.01"/><body name="hand" pos="0.4 0 0"><joint name="k" axis="0 -1 0"/>'
        '<inertial pos="0.05 0 0" mass="0.1" diaginertia="1e-4 1e-4 1e-4"/></body></body></worldbody>'
        '<actuator><motor joint="j" gear="4" ctrlrange="-2 2" ctrllimited="true"/>'
        '<position joint="k" kp="100" forcerange="-3 3" forcelimited="true"/></actuator></mujoco>',
        encoding="utf-8")
    model, inv = services.import_to_directory(tmp_path / "a.xml", tmp_path / "m")
    assert {j["name"]: j.get("effort") for j in inv["dynamics"]["joints"]} == {"j": 6.0, "k": 3.0}
    alone = turning(model, "j", "hand", 0.1).simulate(StaticHold(pose={"j": 0.0}, duration=0.3))
    assert "k is neither driven nor held and moves freely" in alone.message


def test_robots_do_not_get_each_others_meshes(tmp_path: Path) -> None:
    """MuJoCo keeps meshes under their name for the whole process. Two files, one mesh each."""
    for name, size in (("large", 0.4), ("small", 0.1)):
        box(tmp_path / name / "part.stl", (size, size, size), (0, 0, 0))
        (tmp_path / name / "m.xml").write_text(
            '<mujoco><asset><mesh name="part" file="part.stl"/></asset><worldbody><body name="b">'
            '<joint name="j"/><geom type="mesh" mesh="part"/></body></worldbody></mujoco>',
            encoding="utf-8")
        model, inv = services.import_to_directory(tmp_path / name / "m.xml", tmp_path / f"{name}-m")
        assert inv["dynamics"]["total_mass_kg"] == pytest.approx(1000 * size**3, rel=1e-6)
        assert extent(model, "b") == [size * 1000] * 3


def test_file_names_with_spaces_and_other_scripts(tmp_path: Path, client: TestClient) -> None:
    """Names that differ only in what a safe file name leaves out stay two files."""
    folder = tmp_path / "机器人"
    box(folder / "左arm.stl", (0.4, 0.05, 0.05), (0.2, 0, 0))
    box(folder / "右arm.stl", (0.2, 0.05, 0.05), (0.1, 0, 0))
    box(folder / "图" / "my link.stl", (0.1, 0.1, 0.1), (0, 0, 0))
    (folder / "机.xml").write_text(
        '<mujoco><compiler meshdir="."/><asset><mesh file="左arm.stl"/><mesh file="右arm.stl"/>'
        '<mesh file="图/my link.stl"/></asset><worldbody><body name="left"><joint name="l"/>'
        '<geom type="mesh" mesh="左arm"/></body><body name="right"><joint name="r"/>'
        '<geom type="mesh" mesh="右arm"/></body><body name="tool"><joint name="t"/>'
        '<geom type="mesh" mesh="my link"/></body></worldbody></mujoco>', encoding="utf-8")
    r = send(client, folder, main="机器人/机.xml")
    assert r.status_code == 201, r.text
    masses = {c["id"]: c["mass_kg"] for c in r.json()["inventory"]["components"]}
    assert masses == pytest.approx({"left": 1.0, "right": 0.5, "tool": 1.0}, rel=1e-6)
    assert r.json()["name"] == "机"
    # the same from the disk, with a difference in capitals
    text = (folder / "机.xml").read_text(encoding="utf-8")
    (folder / "机.xml").write_text(text.replace('file="左arm.stl"', 'file="左ARM.STL" name="左arm"'),
                                  encoding="utf-8")
    model, inv = services.import_to_directory(folder / "机.xml", tmp_path / "m")
    assert inv["dynamics"]["total_mass_kg"] == pytest.approx(2.5, rel=1e-6)
    assert len([p for p in (model.directory / "original").rglob("*.*") if p.is_file()]) == 4


def test_bodies_inside_frames_keep_their_place(tmp_path: Path) -> None:
    box(tmp_path / "part.stl", (0.1, 0.1, 0.1), (0, 0, 0))
    (tmp_path / "m.xml").write_text(
        '<mujoco><compiler angle="radian"/><asset><mesh name="part" file="part.stl"/></asset>'
        '<default><default class="stiff"><joint stiffness="7"/></default></default><worldbody>'
        '<frame pos="1 0 0" euler="0 0 0.5"><frame pos="0 0 2" childclass="stiff"><body name="a" '
        'pos="0 0.1 0"><joint name="j" pos="0.02 0 0"/><geom type="mesh" mesh="part"/>'
        '<frame pos="0 0 0.3"><site name="tip"/><geom type="box" size="0.01 0.01 0.01"/></frame>'
        '</body></frame></frame></worldbody></mujoco>', encoding="utf-8")
    model, inv = services.import_to_directory(tmp_path / "m.xml", tmp_path / "m")
    m = model.mj_model
    assert m is not None and "frame" not in (
        model.directory / model.spec.source.file).read_text(encoding="utf-8")
    assert m.body("a").pos == pytest.approx([1 - 0.1 * math.sin(0.5), 0.1 * math.cos(0.5), 2.0])
    assert m.site("tip").pos == pytest.approx([0, 0, 0.3])
    assert m.joint("j").stiffness == pytest.approx(7) and inv["dynamics"]["joints"][0]["pos"] == [
        0.02, 0, 0]


def test_a_start_outside_the_travel_names_the_cause(tmp_path: Path) -> None:
    model, _ = services.import_to_directory(package(tmp_path, urdf()), tmp_path / "m")
    r = turning(model, "shoulder", "arm", 0.4).simulate(
        PointToPoint(start={"shoulder": 1.9}, target={"shoulder": 0.0}, duration=0.4))
    assert "sends 'shoulder' to 1.9 rad, past the end of its travel at 1.5 rad" in r.message


def link(name: str, mass: str = "", inertia: tuple[float, ...] | None = None) -> str:
    keys = ("ixx", "iyy", "izz", "ixy", "ixz", "iyz")
    tensor = "" if inertia is None else "<inertia " + " ".join(
        f'{k}="{v}"' for k, v in zip(keys, (*inertia, 0, 0, 0)[:6], strict=True)) + "/>"
    body = f'<inertial><origin xyz="0.2 0 0"/><mass value="{mass}"/>{tensor}</inertial>'
    return f'<link name="{name}">{body if mass else ""}</link>'


def test_untidy_urdf_files_are_put_right_and_say_so(tmp_path: Path) -> None:
    """What published files contain and other programs overlook."""
    joints = "".join(
        f'<joint name="{j}" type="revolute"><parent link="{a}"/><child link="{b}"/>'
        f'<origin {o}/><axis xyz="0 -1 0"/>{extra}<limit lower="-3" upper="3" effort="9" '
        'velocity="2"/></joint>' for j, a, b, o, extra in (
            ("one", "base", "bent", 'xyz="0, 0, 1"', '<axis xyz="0 -1 0"/>'),
            ("two", "bent", "ball", 'xyz="0.4 0 0" rpy="0 0 0 0"', ""),
            ("three", "ball", "frame", 'xyz="0.4 0 0"', ""),
            ("four", "frame", "tool", 'xyz="0 0 0"', "")))
    (tmp_path / "r.urdf").write_text(
        '\n<!-- made by hand -->\n<?xml version="1.0"?>\n<robot name="r"><link name="base"/>'
        + link("bent", "2", (0.001, 0.002, 0.01)) + link("ball", "1", (0, 0, 0)) + link("frame")
        + link("tool", "0.5", (0.001, 0.001, 0.001)) + joints + "</robot>", encoding="utf-8")
    model, inv = services.import_to_directory(tmp_path / "r.urdf", tmp_path / "m")
    m = model.mj_model
    assert m is not None
    said = " ".join(inv["warnings"])
    assert "inertia stated for bent" in said and "ball: a mass without an inertia" in said
    assert "frame: moves but has no mass" in said and "1 vectors have more than three" in said
    low, mid, high = sorted(m.body("bent").inertia)
    assert high == pytest.approx(0.01) and low + mid == pytest.approx(high, rel=1e-4)
    assert mid - low == pytest.approx(0.001)  # both raised by the same amount
    radius = (3 * 1 / (4 * math.pi * 2700)) ** (1 / 3)
    assert m.body("ball").inertia == pytest.approx([0.4 * radius**2] * 3, rel=1e-6)
    assert m.body("frame").mass[0] == pytest.approx(1e-6)
    assert m.body("bent").pos == pytest.approx([0, 0, 1])
    # no mass was changed: the first joint holds 2 kg, 1 kg and 0.5 kg
    row = requirements(model, StaticHold(pose={"one": 0.0}, duration=0.2), ["one"])["joints"][0]
    assert row["load_hold"] == pytest.approx(G * (2 * 0.2 + 1 * 0.6 + 0.5 * 1.0), rel=1e-4)


def test_a_urdf_with_unresolved_expressions_is_refused(tmp_path: Path) -> None:
    text = urdf().replace('<axis xyz="0 -1 0"/>', '<axis xyz="0 -1 0"/><origin xyz="${a} 0 0"/>')
    with pytest.raises(ImportFailure, match="expand the file first"):
        services.import_to_directory(package(tmp_path, text), tmp_path / "m")


def test_an_impossible_inertia_in_mjcf(tmp_path: Path) -> None:
    (tmp_path / "a.xml").write_text(
        '<mujoco><worldbody><body name="b"><joint name="j"/><inertial pos="0 0 0" mass="1" '
        'diaginertia="0.01 0.001 0.001"/></body></worldbody></mujoco>', encoding="utf-8")
    _, inv = services.import_to_directory(tmp_path / "a.xml", tmp_path / "m")
    assert any("evened its moments out" in w for w in inv["warnings"])


def test_the_example_arm(tmp_path: Path) -> None:
    """examples/robot_arm/arm.urdf, stretched out: the shoulder holds every part at its distance."""
    source = Path(__file__).parents[2] / "examples" / "robot_arm" / "arm.urdf"
    assert source.read_text(encoding="utf-8") == EXAMPLE_ARM.read_text(encoding="utf-8")
    model, inv = services.import_to_directory(source, tmp_path / "m")
    assert inv["warnings"] == [] and len(inv["dynamics"]["joints"]) == 6
    straight = StaticHold(pose={"shoulder_pitch": 0.0}, duration=0.2)
    row = requirements(model, straight, ["shoulder_pitch"])["joints"][0]
    held = 4 * 0.18 + 2.2 * (0.4 + 0.14) + 0.8 * 0.75 + 0.6 * 0.815 + 0.2 * 0.86
    assert row["load_hold"] == pytest.approx(G * held, rel=1e-9)


@pytest.mark.parametrize("part", [
    '<asset><model name="m" file="{file}"/></asset><worldbody><frame><attach model="m" body="arm" '
    'prefix="x"/></frame></worldbody>',
    '<worldbody><body name="b"><flexcomp name="f" type="mesh" file="{file}"/></body></worldbody>'])
def test_an_upload_cannot_read_the_model_of_someone_else(tmp_path: Path, client: TestClient,
                                                         part: str) -> None:
    """MuJoCo opens the files of these elements itself, from anywhere on the disk."""
    project = client.post(f"{A}/projects", json={"name": "victim"}).json()["id"]
    source = (Path(__file__).parents[2] / "examples" / "robot_arm" / "arm.urdf").read_bytes()
    row = client.post(f"{A}/models/import", data={"project_id": project},
                      files=[("files", ("arm.urdf", source))]).json()
    victim = Path(row["directory"]) / "geometry" / "arm.urdf"
    assert victim.is_file()
    for i, name in enumerate((victim, tmp_path / "no-such-file.xml", "own.xml")):
        folder = tmp_path / f"up{i}"
        folder.mkdir()
        (folder / "own.xml").write_text("<mujoco/>", encoding="utf-8")
        (folder / "a.xml").write_text(f"<mujoco>{part.format(file=name)}</mujoco>",
                                      encoding="utf-8")
        r = send(client, folder, main=f"up{i}/a.xml")
        # the same answer whether the file exists or not
        assert r.status_code == 422 and "in a way that is not supported" in r.text


def test_a_file_is_included_once(tmp_path: Path) -> None:
    """Ten small files that include each other ten times would keep a server busy for ever."""
    for i in range(8):
        (tmp_path / f"i{i}.xml").write_text(
            "<mujocoinclude>" + f'<include file="i{i + 1}.xml"/>' * 10 + "</mujocoinclude>",
            encoding="utf-8")
    (tmp_path / "i8.xml").write_text("<mujocoinclude/>", encoding="utf-8")
    (tmp_path / "m.xml").write_text('<mujoco><include file="i0.xml"/></mujoco>', encoding="utf-8")
    with pytest.raises(ImportFailure, match="more than once"):
        services.import_to_directory(tmp_path / "m.xml", tmp_path / "m")


def test_long_names_and_names_that_look_alike(tmp_path: Path, client: TestClient) -> None:
    project = client.post(f"{A}/projects", json={"name": "p"}).json()["id"]
    name = "robot_arm_Сборка манипулятора с редуктором и двигателем"
    box(tmp_path / "b.stl", (1, 1, 1), (0, 0, 0))
    r = client.post(f"{A}/models/import", data={"project_id": project}, files=[
        ("files", (f"{name}.stl", (tmp_path / "b.stl").read_bytes()))])
    assert r.status_code == 201 and r.json()["name"] == name

    shapes = "".join(
        f'<link name="{n}"><inertial><mass value="1"/><inertia ixx="1" iyy="1" izz="1" ixy="0" '
        f'ixz="0" iyz="0"/></inertial><collision><geometry><box size="{s} {s} {s}"/></geometry>'
        f'</collision></link><joint name="j{i}" type="continuous"><parent link="base"/>'
        f'<child link="{n}"/></joint>' for i, (n, s) in enumerate(
            (("link 1", 0.1), ("link_1", 0.2), ("Звено", 0.3))))
    (tmp_path / "r.urdf").write_text(f'<robot name="r"><link name="base"/>{shapes}</robot>',
                                     encoding="utf-8")
    model, _ = services.import_to_directory(tmp_path / "r.urdf", tmp_path / "m")
    assert extent(model, "link 1") == [100.0] * 3 and extent(model, "link_1") == [200.0] * 3
    assert extent(model, "Звено") == [300.0] * 3


def test_text_where_a_number_belongs(tmp_path: Path) -> None:
    text = urdf('<inertial><mass value="1 kg"/></inertial>')
    with pytest.raises(ImportFailure, match="mass of link 'arm' has value='1 kg'"):
        services.import_to_directory(package(tmp_path, text), tmp_path / "m")


def test_a_mimic_joint_of_a_urdf_follows(tmp_path: Path) -> None:
    """A gripper finger that mirrors the other one, as ROS writes it."""
    finger = ('<inertial><origin xyz="0 0 0.05"/><mass value="0.1"/><inertia ixx="1e-4" iyy="1e-4" '
              'izz="1e-4" ixy="0" ixz="0" iyz="0"/></inertial>')
    joint = ('<joint name="{0}" type="revolute"><parent link="palm"/><child link="{0}"/>'
             '<axis xyz="0 -1 0"/><limit lower="-1" upper="1" effort="5" velocity="2"/>{1}</joint>')
    (tmp_path / "g.urdf").write_text(
        f'<robot name="g"><link name="palm"/><link name="left">{finger}</link>'
        f'<link name="right">{finger}</link>{joint.format("left", "")}'
        f'{joint.format("right", "<mimic joint=\'left\' multiplier=\'-1\' offset=\'0\'/>")}</robot>',
        encoding="utf-8")
    model, _ = services.import_to_directory(tmp_path / "g.urdf", tmp_path / "m")
    assert undriven(model) == ["left"]
    ready = turning(model, "left", "right", 0.0)
    r = ready.simulate(StaticHold(pose={"left": 0.5}, duration=0.2), keep_trace=True)
    assert r.valid and r.message == ""
    # both fingers lean outwards by the same angle: twice the load of one
    assert r.trace is not None
    assert abs(r.trace["tau_out"][-1]) == pytest.approx(2 * 0.1 * G * 0.05 * math.sin(0.5), rel=0.01)
    poses = ready.body_poses({"left": 0.5, "right": 0.0})["bodies"]
    assert poses["right"]["quat"][2] == pytest.approx(-poses["left"]["quat"][2], abs=1e-9)


def test_one_tolerance_for_several_joints(tmp_path: Path, client: TestClient) -> None:
    """Six gearboxes with up to 3 arcmin of backlash in one request; all or none."""
    folder = tmp_path / "arm"
    folder.mkdir()
    (folder / "arm.urdf").write_bytes(EXAMPLE_ARM.read_bytes())
    mid = send(client, folder).json()["id"]
    joints = [j["name"] for j in client.get(f"{A}/models/{mid}").json()["dynamics"]["joints"]]
    want = {"joints": joints, "target": "backlash", "nominal": 0.0, "lower": 0.0, "upper": 3.0,
            "unit": "arcmin", "source": "catalogue", "confidence": "specified"}
    url = f"{A}/tolerances/joints?model_id={mid}"
    r = client.post(url, json=want)
    assert r.status_code == 422 and "no drive on base_yaw" in r.text
    drives = client.post(f"{A}/mechanics/suggest", json={"model_id": mid, "joints": joints}).json()
    r = client.post(f"{A}/mechanics/configure", json={
        "model_id": mid, "drives": drives, "end_effector": {"body": "flange", "offset": [0, 0, 0]}})
    assert r.status_code == 200, r.text
    for wrong, said in (({"unit": "mm"}, "angle"), ({"upper": 0.0}, "above the lower"),
                        ({"joints": ["base_yaw", "nose"]}, "no drive on nose")):
        r = client.post(url, json=want | wrong)
        assert r.status_code == 422 and said in r.text
    assert client.get(f"{A}/models/{mid}").json()["spec"]["tolerances"] == []

    assert client.post(url, json=want).status_code == 201
    spec = client.get(f"{A}/models/{mid}").json()["spec"]
    assert [t["id"] for t in spec["tolerances"]] == [f"{j}_backlash" for j in joints]
    assert spec["tolerances"][1]["component"] == "upper_arm"  # the part that this joint carries
    variant = client.post(f"{A}/assemblies/generate-variants", json={
        "model_id": mid, "samples": 400, "seed": 1}).json()["variants"]
    seen = [v["joints"]["elbow_pitch"]["backlash"] for v in variant]
    most = math.radians(3 / 60)
    assert 0 <= min(seen) < 0.1 * most and 0.9 * most < max(seen) <= most
    again = client.post(url, json=want | {"joints": ["elbow_pitch"]})
    assert again.status_code == 422 and "already exists" in again.text
    r = client.post(url, json=want | {"target": "tilt_x", "lower": -1.0, "upper": 1.0,
                                      "distribution": "normal", "joints": ["base_yaw"]})
    last = r.json()["tolerances"][-1]
    assert last["distribution"] == {"type": "normal", "mean": 0.0, "std": pytest.approx(1 / 3)}
