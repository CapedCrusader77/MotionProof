"""Names, notes, deletion and longer versions of what is in a workspace."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof.api.app import create_app
from motionproof.cli.main import app as cli
from motionproof.experiments.runner import (
    Experiment,
    ExperimentConfig,
    ExperimentError,
    longer_name,
)
from motionproof.model import MechanicalModel
from motionproof.persistence.store import NotFound, Store
from tests.conftest import signed_in

API = "/api/v1"
CONFIG: dict[str, Any] = {
    "name": "reversal, 12 assemblies",
    "task": {"type": "reversal", "target": {"shoulder": 1.5708}, "joint": "shoulder"},
    "sampling": {"method": "monte_carlo", "samples": 12, "seed": 3},
    "operating": {"payload_mass": {"type": "uniform", "low": 0.0, "high": 0.5}},
    "constraints": [{"name": "direction", "metric": "direction_error_ee", "op": "<=",
                     "limit": 0.0018}]}


def wait(client: TestClient, job: dict[str, Any]) -> None:
    for _ in range(1200):
        now = client.get(f"{API}/jobs/{job['id']}").json()
        if now["status"] not in ("queued", "running"):
            assert now["status"] == "completed", now
            return
        threading.Event().wait(0.05)
    raise AssertionError("the job did not end")


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return signed_in(TestClient(create_app(tmp_path_factory.mktemp("workspace"))))


@pytest.fixture(scope="module")
def study(client: TestClient) -> tuple[str, str, str]:
    pid = client.post(f"{API}/projects", json={"name": "p"}).json()["id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    eid = client.post(f"{API}/experiments", json={"model_id": mid, "config": CONFIG}).json()["id"]
    wait(client, client.post(f"{API}/experiments/{eid}/run").json())
    return pid, mid, eid


def test_names_and_notes(client: TestClient, study: tuple[str, str, str]) -> None:
    pid, mid, eid = study
    r = client.patch(f"{API}/experiments/{eid}", json={"name": "  First try ", "note": "0.5 kg"})
    assert r.status_code == 200 and r.json()["name"] == "First try" and r.json()["note"] == "0.5 kg"
    # the report carries the new name; a note alone leaves it
    assert client.get(f"{API}/reports/{eid}").json()["experiment"]["name"] == "First try"
    assert client.patch(f"{API}/experiments/{eid}", json={"note": ""}).json()["name"] == "First try"
    assert client.patch(f"{API}/models/{mid}", json={"name": "Elbow"}).json()["name"] == "Elbow"
    assert client.get(f"{API}/models/{mid}").json()["name"] == "Elbow"
    p = client.patch(f"{API}/projects/{pid}", json={"description": "the arm"}).json()
    assert (p["name"], p["description"]) == ("p", "the arm")
    for url in (f"experiments/{eid}", f"models/{mid}", f"projects/{pid}"):
        assert client.patch(f"{API}/{url}", json={"name": "   "}).status_code == 422
        assert client.patch(f"{API}/{url}", json={"status": "x"}).status_code == 422
    assert client.patch(f"{API}/experiments/EXP_999", json={"name": "x"}).status_code == 404
    client.patch(f"{API}/experiments/{eid}", json={"name": CONFIG["name"]})


def test_a_longer_experiment_keeps_what_is_simulated(client: TestClient,
                                                     study: tuple[str, str, str]) -> None:
    pid, _, eid = study
    row = client.post(f"{API}/experiments/{eid}/extend", json={"samples": 20}).json()
    assert row["name"] == "reversal, 20 assemblies"
    before = client.get(f"{API}/experiments/{row['id']}/progress").json()
    assert (before["done"], before["total"]) == (12, 20)
    wait(client, client.post(f"{API}/experiments/{row['id']}/run").json())
    # it is the experiment one would have got by asking for 20 at once
    mid = study[1]
    whole = client.post(f"{API}/experiments", json={"model_id": mid, "config": CONFIG | {
        "sampling": CONFIG["sampling"] | {"samples": 20}}}).json()
    wait(client, client.post(f"{API}/experiments/{whole['id']}/run").json())
    a, b = (client.get(f"{API}/experiments/{x}/results").json()["results"]
            for x in (row["id"], whole["id"]))
    assert len(a) == 20 and a == b
    # and the first one is as it was
    assert client.get(f"{API}/experiments/{eid}/progress").json()["total"] == 12
    for bad in (12, 5):
        r = client.post(f"{API}/experiments/{eid}/extend", json={"samples": bad})
        assert r.status_code == 422 and "already has 12" in r.json()["error"]
    # nothing is left behind by a refusal
    assert len(client.get(f"{API}/projects/{pid}").json()["experiments"]) == 3


def test_a_batch_is_predicted(client: TestClient, study: tuple[str, str, str]) -> None:
    eid = study[2]
    r = client.get(f"{API}/experiments/{eid}/batch?size=10&good=5").json()
    assert r["size"] == 10 and r["of"] == 12 and 0 <= r["failures"][0] <= r["failures"][1] <= 10
    assert r["to_build"] >= 5
    assert client.get(f"{API}/experiments/{eid}/batch?size=0").status_code == 422


@pytest.fixture()
def simple_model(single_joint: Any) -> MechanicalModel:
    model: MechanicalModel = single_joint()
    return model


@pytest.fixture()
def finished(simple_model: MechanicalModel, tmp_path: Path) -> Experiment:
    config = ExperimentConfig.model_validate({
        "name": "e", "task": {"type": "static_hold", "pose": {}},
        "sampling": {"samples": 6, "seed": 1}})
    exp = Experiment.create(simple_model, config, tmp_path / "e")
    exp.run(workers=1)
    return exp


def test_what_does_not_belong_together_is_not_joined(finished: Experiment, tmp_path: Path,
                                                     simple_model: MechanicalModel) -> None:
    # a stored result that this installation does not reproduce
    rows = finished.results()
    key = next(k for k, v in rows[-1]["metrics"].items() if v)
    rows[-1]["metrics"][key] *= 1.01
    finished.results_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    with pytest.raises(ExperimentError, match="does not give its stored result"):
        finished.extend(9, tmp_path / "x")
    # a Latin hypercube is laid out anew for every size
    config = ExperimentConfig.model_validate({
        "name": "l", "task": {"type": "static_hold", "pose": {}},
        "sampling": {"method": "latin_hypercube", "samples": 6}})
    lhs = Experiment.create(simple_model, config, tmp_path / "l")
    with pytest.raises(ExperimentError, match="none of them can be kept"):
        lhs.extend(9, tmp_path / "y")
    twice = Experiment.create(simple_model, config.model_copy(update={
        "sampling": config.sampling.model_copy(update={"replicates": 2})}), tmp_path / "r")
    with pytest.raises(ExperimentError, match="replicates"):
        twice.extend(9, tmp_path / "z")
    assert not any((tmp_path / d).exists() for d in "xyz")


def test_an_unfinished_experiment_can_grow(finished: Experiment, tmp_path: Path) -> None:
    rows = finished.results()[:4]
    finished.results_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    longer = finished.extend(8, tmp_path / "x", name="more")
    assert longer.manifest["extends"] == {"id": finished.manifest["id"], "scenarios": 4}
    out = longer.run(workers=1)
    assert out["done"] == 8 and [r["index"] for r in longer.results()] == list(range(8))


def test_the_number_in_a_name() -> None:
    assert longer_name("Demo: reversal, 64 scenarios", 64, 500) == "Demo: reversal, 500 scenarios"
    assert longer_name("payload 0.64 kg", 64, 500) == "payload 0.64 kg, 500 assemblies"
    assert longer_name("M640 test", 64, 500) == "M640 test, 500 assemblies"


def test_deletion(client: TestClient) -> None:
    pid = client.post(f"{API}/projects", json={"name": "d"}).json()["id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    ids = [client.post(f"{API}/experiments", json={"model_id": mid, "config": CONFIG}).json()["id"]
           for _ in range(2)]
    assert client.delete(f"{API}/experiments/{ids[0]}?confirm=no").status_code == 400
    assert client.delete(f"{API}/experiments/{ids[0]}?confirm={ids[0]}").status_code == 200
    assert client.get(f"{API}/experiments/{ids[0]}").status_code == 404
    assert client.get(f"{API}/experiments/{ids[1]}").status_code == 200
    assert client.delete(f"{API}/models/{mid}?confirm={ids[1]}").status_code == 400
    gone = client.delete(f"{API}/models/{mid}?confirm={mid}").json()
    assert gone["experiments"] == [ids[1]]
    left = client.get(f"{API}/projects/{pid}").json()
    assert left["models"] == [] and left["experiments"] == []


def test_a_model_that_lies_elsewhere_is_forgotten_but_not_deleted(tmp_path: Path) -> None:
    store = Store(tmp_path / "home")
    pid = store.create_project("p")["id"]
    mine = tmp_path / "my_model"
    mine.mkdir()
    (mine / "model.yaml").write_text("mine")
    store.register_model("MDL_1", pid, "m", "step", False, mine)
    mid, inside = store.new_model_dir(pid)
    store.register_model(mid, pid, "n", "step", False, inside)
    aid, scan = store.new_artifact("scan", pid, "s", mid)
    store.delete_model("MDL_1")
    store.delete_model(mid)
    assert (mine / "model.yaml").read_text() == "mine"
    assert not inside.exists() and not scan.exists()
    with pytest.raises(NotFound):
        store.artifact(aid)


def test_a_model_in_two_projects_keeps_its_files_until_the_last(tmp_path: Path) -> None:
    """`experiment run` registers a model of one project in the default project as well."""
    store = Store(tmp_path)
    one, two = (store.create_project(n)["id"] for n in "ab")
    mid, folder = store.new_model_dir(one)
    (folder / "model.yaml").write_text("x")
    store.register_model(mid, one, "m", "step", False, folder)
    store.register_model("MDL_900", two, "m", "step", False, folder)
    store.delete_model("MDL_900")
    assert (folder / "model.yaml").is_file()
    store.delete_model(mid)
    assert not folder.exists()


def test_a_workspace_from_before_notes(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    with sqlite3.connect(home / "motionproof.db") as c:
        c.executescript("""
CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT,
    demo INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE models (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, name TEXT NOT NULL,
    kind TEXT NOT NULL, synthetic INTEGER NOT NULL, directory TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE experiments (id TEXT PRIMARY KEY, project_id TEXT NOT NULL, model_id TEXT NOT NULL,
    name TEXT NOT NULL, status TEXT NOT NULL, directory TEXT NOT NULL, summary TEXT,
    created TEXT NOT NULL);
INSERT INTO projects VALUES('PRJ_001', 'p', '', 0, 'x');
INSERT INTO models VALUES('MDL_001', 'PRJ_001', 'm', 'step', 0, 'd', 'x');
INSERT INTO experiments VALUES('EXP_001', 'PRJ_001', 'MDL_001', 'old', 'completed', 'd', NULL, 'x');
""")
    for _ in range(2):  # and once more, as at every start
        store = Store(home)
    assert store.experiment("EXP_001")["note"] == "" and store.model("MDL_001")["name"] == "m"
    store.describe("experiments", "EXP_001", note="kept")
    assert store.experiment("EXP_001")["note"] == "kept"
    assert store.register_experiment("EXP_002", "PRJ_001", "MDL_001", "new", tmp_path)["note"] == ""


def test_on_the_command_line(tmp_path: Path) -> None:
    run = CliRunner().invoke
    home = ["--home", str(tmp_path / "ws")]
    assert run(cli, ["reference", "create", str(tmp_path / "ref")]).exit_code == 0
    model = next((tmp_path / "ref").rglob("model.yaml"))
    file = tmp_path / "e.yaml"
    file.write_text(json.dumps({"model": str(model)} | CONFIG))
    assert run(cli, ["experiment", "run", str(file), *home]).exit_code in (0, 1)
    out = run(cli, ["experiment", "extend", "EXP_001", "14", *home])
    assert "12 taken over from EXP_001, 2 to run" in out.output.replace("\n", " ")
    assert run(cli, ["experiment", "extend", "EXP_001", *home]).exit_code == 2
    sure = run(cli, ["experiment", "extend", "EXP_001", "--within", "49", *home])
    assert "already is that precise" in sure.output.replace("\n", " ")
    said = run(cli, ["experiment", "batch", "EXP_002", "10", "--good", "5", *home]).output
    assert "of 10 machines" in said and "for 5 good ones build" in said
    assert run(cli, ["experiment", "describe", "EXP_002", "--note", "why", *home]).exit_code == 0
    assert run(cli, ["experiment", "describe", "EXP_002", *home]).exit_code == 2
    assert "why" in run(cli, ["experiment", "list", *home]).output
    assert run(cli, ["experiment", "delete", "EXP_001", *home], input="n\n").exit_code == 1
    assert run(cli, ["experiment", "delete", "EXP_001", "--yes", *home]).exit_code == 0
    assert "EXP_001" not in run(cli, ["experiment", "list", *home]).output
