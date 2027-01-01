"""A project goes out as one file and comes back as another project that says the same."""

from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof import advanced, services
from motionproof.api.app import create_app
from motionproof.cli.main import app as cli
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.persistence import archive
from motionproof.persistence.archive import ArchiveError
from motionproof.persistence.store import Store
from motionproof.reference.hinge import write_hinge_step
from tests.conftest import signed_in

API = "/api/v1"


@pytest.fixture(scope="module")
def packed(tmp_path_factory: pytest.TempPathFactory) -> tuple[Store, str, Path]:
    """A project with a machine, an experiment, an analysis of it, an imported part and a file of
    measurements."""
    root = tmp_path_factory.mktemp("out")
    store = Store(root / "ws")
    store.create_project("another")  # so that ids do not start at the same numbers
    pid = store.create_project("Elbow / 2", "of the arm")["id"]
    mid = services.create_reference_model(store, pid)["id"]
    services.edit_spec(store, mid, lambda raw: raw["held_joints"].update(elbow=0.2))
    config = ExperimentConfig.model_validate(services.DEMO_EXPERIMENT | {
        "name": "run", "sampling": {"samples": 12, "seed": 2},
        "constraints": [{"name": "direction", "metric": "direction_error_ee", "op": "<=",
                         "limit": 0.0005}]})
    eid, directory = store.new_experiment_dir(pid)
    exp = Experiment.create(services.load_model(store, mid), config, directory, eid)
    store.register_experiment(eid, pid, mid, "run", directory)
    services.run_experiment(store, eid, exp, workers=1)
    store.describe("experiments", eid, note="the first")
    longer, there = store.new_experiment_dir(pid)
    exp.extend(14, there, longer)
    store.register_experiment(longer, pid, mid, "longer", there)
    failed = next(r["id"] for r in exp.results() if not r["passed"])
    advanced.rootcause_run(store, eid, failed)
    services.import_model(store, pid, write_hinge_step(root / "hinge.step"), "hinge")
    folder = store.home / "projects" / pid / "measurements"
    folder.mkdir()
    (folder / "shaft.csv").write_text("t,q\n0,0\n")
    target = root / "elbow.zip"
    archive.write(store, pid, target)
    return store, pid, target


def test_a_project_survives_the_way_to_another_workspace(packed: tuple[Store, str, Path],
                                                         tmp_path: Path) -> None:
    old, pid, file = packed
    new = Store(tmp_path / "ws")
    for name in ("mine", "too"):
        new.create_project(name)
    row = archive.read(new, file)
    assert (row["name"], row["description"]) == ("Elbow / 2", "of the arm") and row["id"] != pid
    a, b = ({e["name"]: e for e in s.experiments(p)} for s, p in ((old, pid), (new, row["id"])))
    assert b["run"]["note"] == "the first" and b["run"]["summary"] == a["run"]["summary"]
    was, now = (Experiment.open(e["run"]["directory"]) for e in (a, b))
    assert now.results() == was.results()
    assert now.manifest["design"] == was.manifest["design"]  # to the last bit
    # it runs from its own copy of the model and can go on
    assert Path(now.manifest["model"]["directory"]).is_relative_to(new.home)
    assert now.replay("S000003")["reproduced"]
    longer = Experiment.open(b["longer"]["directory"])
    assert longer.manifest["extends"] == {"id": b["run"]["id"], "scenarios": 12}
    assert longer.run(workers=1)["done"] == 14
    models = {m["name"]: m["id"] for m in new.models(row["id"])}
    assert set(models) == {m["name"] for m in old.models(pid)}
    machine = models[next(n for n in models if n != "hinge")]
    services.restore_spec(new, machine, 1)  # the history came along
    assert services.load_model(new, models["hinge"]).inventory["components"]
    (cause,) = new.artifacts("rootcause", row["id"])
    assert cause["experiment_id"] == b["run"]["id"] and cause["model_id"] == machine
    assert new.load_json(cause["id"], "rootcause")["experiment"] == b["run"]["id"]
    assert (new.home / "projects" / row["id"] / "measurements" / "shaft.csv").is_file()
    # read once more it is another project
    again = archive.read(new, file)
    assert again["id"] != row["id"] and len(new.projects()) == 4


def altered(file: Path, target: Path, change: Callable[[str, bytes], bytes | None],
            extra: dict[str, bytes] | None = None) -> Path:
    with zipfile.ZipFile(file) as src, zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as out:
        for e in src.infolist():
            data = change(e.filename, src.read(e))
            if data is not None:
                out.writestr(e.filename, data)
        for name, data in (extra or {}).items():
            out.writestr(name, data)
    return target


def same(_: str, data: bytes) -> bytes:
    return data


def swap(ending: str, old: str, new: str) -> Callable[[str, bytes], bytes]:
    def change(name: str, data: bytes) -> bytes:
        if name.endswith(ending):
            assert old.encode() in data
            return data.replace(old.encode(), new.encode())
        return data
    return change


def test_what_must_not_be_read(packed: tuple[Store, str, Path], tmp_path: Path) -> None:
    file = packed[2]
    store = Store(tmp_path / "ws")
    secret = tmp_path / "secret.stl"
    secret.write_text("solid mine")
    link = zipfile.ZipInfo("models/MDL_001/geometry/link.stl")
    link.external_attr = 0o120777 << 16
    outside = "outside"
    mesh = f'<mujoco><asset><mesh name="m" file="{secret.as_posix()}"/></asset></mujoco>'
    up = '<mujoco><include file="../../../../secret.xml"/></mujoco>'
    folder = '<mujoco><compiler meshdir="/etc"/></mujoco>'
    entity = '<!DOCTYPE a [<!ENTITY e SYSTEM "file:///etc/passwd">]><mujoco>&e;</mujoco>'

    def xml(text: str) -> Callable[[str, bytes], bytes]:
        return lambda n, d: text.encode() if n.endswith("geometry/model.xml") else d

    cases: list[tuple[str, Callable[[str, bytes], bytes | None], dict[str, bytes]]] = [
        (outside, same, {"../evil.txt": b"x"}),
        (outside, same, {"/tmp/evil.txt": b"x"}),
        (outside, same, {"models/MDL_001/../../../evil.txt": b"x"}),
        (outside, same, {"models\\..\\..\\evil.txt": b"x"}),
        (outside, xml(mesh), {}), (outside, xml(up), {}), (outside, xml(folder), {}),
        ("entities", xml(entity), {}),
        (outside, swap("MDL_001/geometry/inventory.json", '"mesh": "meshes/housing.stl"',
                       f'"mesh": "{secret.as_posix()}"'), {}),
        (outside, lambda n, d: d.replace(b"kind: reference_design",
                                         b"kind: mjcf\n  file: ../../x.xml")
         if n.endswith("model.yaml") else d, {}),
        # the original robot files are kept unread: no machine may be read from there
        (outside, lambda n, d: d.replace(b"kind: reference_design",
                                         b"kind: mjcf\n  file: original/evil.xml")
         if n.endswith("MDL_001/model.yaml") else d,
         {"models/MDL_001/original/evil.xml": mesh.encode()}),
        (outside, xml('<mujoco><include file="notes.txt"/></mujoco>'),
         {"models/MDL_001/geometry/notes.txt": mesh.encode()}),
        (outside, xml('<mujoco><include file="../original/evil.xml"/></mujoco>'), {}),
        ("packed too tightly", same, {"measurements/zeros.csv": b"0" * 60_000_000}),
        ("list of contents", lambda n, d: b"{" if n == "project.json" else d, {}),
        ("not a project file", lambda n, d: None if n == "project.json" else d, {}),
        ("another format", swap("project.json", archive.FORMAT, "motionproof.project/9"), {}),
        ("no manifest", lambda n, d: None if n.endswith("manifest.json") else d, {}),
        ("damaged", lambda n, d: b"[" if n.endswith("manifest.json") else d, {}),
    ]
    for i, (why, change, extra) in enumerate(cases):
        bad = altered(file, tmp_path / f"{i}.zip", change, extra)
        with pytest.raises(ArchiveError, match=why):
            archive.read(store, bad)
    with zipfile.ZipFile(file) as src, zipfile.ZipFile(tmp_path / "l.zip", "w") as out:
        for e in src.infolist():
            out.writestr(e, src.read(e))
        out.writestr(link, str(secret))
    with pytest.raises(ArchiveError, match="is a link"):
        archive.read(store, tmp_path / "l.zip")
    with pytest.raises(ArchiveError, match="not a project file"):
        archive.read(store, secret)
    # nothing is left of any of them
    assert store.projects() == [] and not any((store.home / "projects").iterdir())
    assert not list(tmp_path.rglob("evil.txt"))


def test_only_the_files_of_a_model_are_packed(tmp_path: Path) -> None:
    """The command line registers a model where it lies, perhaps among other things."""
    from motionproof.reference.nema17_arm import write_reference_project

    store = Store(tmp_path / "ws")
    pid = store.create_project("p")["id"]
    mine = tmp_path / "home"
    write_reference_project(mine)
    (mine / "passwords.txt").write_text("secret")
    (mine / "photos").mkdir()
    (mine / "photos" / "a.xml").write_text("private")
    store.register_model("MDL_009", pid, "m", "reference_design", True, mine)
    archive.write(store, pid, tmp_path / "p.zip")
    with zipfile.ZipFile(tmp_path / "p.zip") as z:
        names = z.namelist()
        assert str(tmp_path) not in z.read("project.json").decode()
    assert "models/MDL_009/model.yaml" in names and "models/MDL_009/geometry/model.xml" in names
    assert not [n for n in names if "passwords" in n or "photos" in n]


ROBOT = """<!DOCTYPE mujoco>
<mujoco model="hand made"><compiler meshdir="shapes" angle="radian"/>
<asset><mesh name="m" file="link.stl"/></asset><include file="parts/rest.xml"/></mujoco>"""
REST = """<mujoco><worldbody><body name="arm"><joint name="j" axis="0 1 0"/>
<geom type="mesh" mesh="m" mass="1"/></body></worldbody></mujoco>"""


def by_hand(folder: Path) -> Path:
    import trimesh

    (folder / "shapes").mkdir(parents=True)
    (folder / "parts").mkdir()
    trimesh.creation.box((0.1, 0.1, 0.4)).export(folder / "shapes" / "link.stl")
    (folder / "robot.xml").write_text(ROBOT)
    (folder / "parts" / "rest.xml").write_text(REST)
    (folder / "notes.txt").write_text("not part of it")
    (folder / "model.yaml").write_text(json.dumps({
        "schema": "motionproof.model/1", "name": "hand made", "synthetic": True,
        "source": {"kind": "mjcf", "file": "robot.xml"}}))
    return folder


def test_a_model_made_by_hand_takes_along_what_it_refers_to(tmp_path: Path) -> None:
    store = Store(tmp_path / "ws")
    pid = store.create_project("p")["id"]
    mine = by_hand(tmp_path / "arm")
    store.register_model("MDL_009", pid, "arm", "mjcf", True, mine)
    archive.write(store, pid, tmp_path / "p.zip")
    with zipfile.ZipFile(tmp_path / "p.zip") as z:
        assert len(z.namelist()) == len(set(z.namelist()))
    row = archive.read(store, tmp_path / "p.zip")
    (copy,) = store.models(row["id"])
    model = services.load_model(store, copy["id"])
    assert model.mj_model is not None and model.mj_model.nmesh == 1
    assert not (model.directory / "notes.txt").exists()
    # what cannot be packed whole is not packed, and says why
    (mine / "shapes" / "link.stl").rename(tmp_path / "link.stl")
    with pytest.raises(ArchiveError, match="'link.stl', which was not found"):
        archive.write(store, pid, tmp_path / "q.zip")
    mine.rename(tmp_path / "elsewhere")
    with pytest.raises(ArchiveError, match="the files of the model 'arm' are not at"):
        archive.write(store, pid, tmp_path / "q.zip")
    assert not [p.name for p in tmp_path.iterdir() if "q.zip" in p.name]


def test_what_could_not_be_opened_again_is_not_saved(packed: tuple[Store, str, Path],
                                                     tmp_path: Path,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    store, pid, _ = packed
    monkeypatch.setattr(archive, "MAX_BYTES", 100_000)
    with pytest.raises(ArchiveError, match="larger than a project file can be"):
        archive.write(store, pid, tmp_path / "p.zip")
    monkeypatch.undo()
    monkeypatch.setattr(archive, "MAX_PACKED", 1000)
    with pytest.raises(ArchiveError, match="can be opened again"):
        archive.write(store, pid, tmp_path / "p.zip")
    assert list(tmp_path.iterdir()) == []


def test_through_the_api_and_the_command_line(packed: tuple[Store, str, Path], tmp_path: Path
                                              ) -> None:
    client = signed_in(TestClient(create_app(tmp_path / "api")))
    with packed[2].open("rb") as f:
        r = client.post(f"{API}/projects/import", files={"file": ("e.zip", f)})
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    got = client.get(f"{API}/projects/{pid}/archive")
    assert got.status_code == 200 and "Elbow_2.motionproof.zip" in got.headers[
        "content-disposition"]
    (tmp_path / "back.zip").write_bytes(got.content)
    with zipfile.ZipFile(tmp_path / "back.zip") as z:
        assert len(json.loads(z.read("project.json"))["experiments"]) == 2
    bad = client.post(f"{API}/projects/import", files={"file": ("e.zip", b"nonsense")})
    assert bad.status_code == 422 and "not a project file" in bad.json()["error"]
    run, home = CliRunner().invoke, ["--home", str(tmp_path / "cli")]
    assert "PRJ_001" in run(cli, ["project", "import", str(tmp_path / "back.zip"), *home]).output
    out = tmp_path / "x.zip"
    said = run(cli, ["project", "export", "PRJ_001", str(out), *home]).output.replace("\n", " ")
    assert out.is_file() and "2 experiments" in said
    assert run(cli, ["project", "export", "PRJ_001", str(out), *home]).exit_code == 2
    assert "Elbow / 2" in run(cli, ["project", "list", *home]).output
