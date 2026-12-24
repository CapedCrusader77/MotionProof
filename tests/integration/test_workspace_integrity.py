"""Nothing the user did is lost: edits at the same time, crashes, restarts and deletions."""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof.api.app import create_app
from motionproof.api.jobs import MAX_FINISHED, JobManager
from motionproof.cli.main import app as cli
from motionproof.core import files
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.persistence.store import Store
from motionproof.sensitivity.analysis import analyse
from motionproof.statistics.robustness import histogram, summarise
from tests.conftest import signed_in, single_joint_dict

A = "/api/v1"
CONFIG = {"name": "hold", "task": {"type": "static_hold", "pose": {"j": 1.0}, "duration": 0.05,
                                   "pre_settle": 0.05},
          "sampling": {"samples": 12, "seed": 1},
          "constraints": [{"name": "tip", "metric": "ee_error_final", "op": "<=",
                           "limit": 0.002}]}


def _model_in(store: Store, single_joint: Any) -> tuple[str, str, MechanicalModel]:
    """(project id, model id, model) of the analytic arm inside a workspace."""
    pid = store.create_project("arm")["id"]
    mid, directory = store.new_model_dir(pid)
    made = single_joint()
    (directory / "single.xml").write_bytes((made.directory / "single.xml").read_bytes())
    model = MechanicalModel.from_dict(single_joint_dict(), directory)
    model.save()
    store.register_model(mid, pid, "arm", "mjcf", True, directory)
    return pid, mid, model


@pytest.fixture
def server(tmp_path: Path, single_joint: Any) -> tuple[TestClient, Store, str, str]:
    home = tmp_path / "home"
    client = signed_in(TestClient(create_app(home)))
    store = Store(home)
    pid, mid, _ = _model_in(store, single_joint)
    return client, store, pid, mid


def _experiment(store: Store, pid: str, mid: str) -> tuple[str, Experiment]:
    model = MechanicalModel.load(store.model(mid)["directory"])
    eid, directory = store.new_experiment_dir(pid)
    exp = Experiment.create(model, ExperimentConfig.model_validate(CONFIG), directory, eid)
    store.register_experiment(eid, pid, mid, "hold", directory)
    return eid, exp


def test_edits_at_the_same_time_are_all_kept(server: tuple[TestClient, Store, str, str]) -> None:
    client, _, _, mid = server

    def add(i: int) -> int:
        return client.post(f"{A}/models/{mid}/features", json={
            "id": f"f{i}", "component": "arm", "type": "bore"}).status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(add, range(16))) == {201}
    kept = {f["id"] for f in client.get(f"{A}/models/{mid}/features").json()}
    assert kept == {f"f{i}" for i in range(16)}


def test_a_reader_never_sees_half_a_model(server: tuple[TestClient, Store, str, str]) -> None:
    _, store, _, mid = server
    directory = Path(store.model(mid)["directory"])
    model = MechanicalModel.load(directory)
    stop = threading.Event()

    def write() -> None:
        while not stop.is_set():
            model.save()

    writer = threading.Thread(target=write)
    writer.start()
    try:
        for _ in range(150):
            assert MechanicalModel.load(directory).fingerprint == model.fingerprint
    finally:
        stop.set()
        writer.join()
    assert not list(directory.glob(".*.tmp"))


def test_a_failed_write_leaves_the_old_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch
                                            ) -> None:
    path = files.write_atomic(tmp_path / "a.json", "old")

    def refuse(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(files.os, "replace", refuse)
    with pytest.raises(OSError, match="disk full"):
        files.write_atomic(path, "new")
    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


def test_a_write_waits_for_a_reader_that_holds_the_file(tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows refuses to replace a file that is open; the write is tried again."""
    real, calls = files.os.replace, []

    def busy(src: Any, dst: Any) -> None:
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("in use")
        real(src, dst)

    monkeypatch.setattr(files.os, "replace", busy)
    assert files.write_atomic(tmp_path / "a", "x").read_text(encoding="utf-8") == "x"
    assert len(calls) == 3


@pytest.mark.parametrize("tail", ['{"id": "S0000', "no newline"])
def test_resuming_after_a_crash_keeps_every_complete_scenario(
        tmp_path: Path, single_joint: Any, tail: str) -> None:
    whole = Experiment.create(single_joint(), ExperimentConfig.model_validate(CONFIG),
                              tmp_path / "whole")
    whole.run(workers=1)
    lines = whole.results_path.read_text(encoding="utf-8").splitlines()
    cut = Experiment.create(single_joint(), ExperimentConfig.model_validate(CONFIG),
                            tmp_path / "cut")
    # the crash left five records, then half of one, or a whole one without its line end
    last = lines[4] if tail == "no newline" else lines[4] + "\n" + tail
    cut.results_path.write_text("\n".join([*lines[:4], last]), encoding="utf-8")
    assert len(cut.results()) == 5
    out = cut.run(workers=1)
    assert out["done"] == 12
    assert cut.results() == whole.results()


def test_a_complete_results_file_is_not_rewritten(tmp_path: Path, single_joint: Any,
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """Rewriting it on every start would risk all results for nothing."""
    exp = Experiment.create(single_joint(), ExperimentConfig.model_validate(CONFIG),
                            tmp_path / "e")
    stop = threading.Event()
    exp.run(workers=1, cancel=stop, progress=lambda p: stop.set() if p["done"] == 5 else None)
    before = exp.results_path.read_bytes()

    def fail(*_: Any) -> None:
        raise AssertionError("the results were rewritten")

    monkeypatch.setattr("motionproof.experiments.runner.write_atomic", fail)
    exp.run(workers=1)
    assert exp.results_path.read_bytes().startswith(before) and len(exp.results()) == 12


def test_what_a_crash_left_running_is_marked_and_resumes(
        server: tuple[TestClient, Store, str, str]) -> None:
    _, store, pid, mid = server
    eid, exp = _experiment(store, pid, mid)
    stop = threading.Event()
    exp.run(workers=1, cancel=stop, progress=lambda p: stop.set() if p["done"] == 5 else None)
    store.update_experiment(eid, "running")  # and then the server dies

    client = signed_in(TestClient(create_app(store.home)))
    state = client.get(f"{A}/experiments/{eid}/progress").json()
    assert (state["status"], state["done"], state["total"]) == ("interrupted", 5, 12)
    client.post(f"{A}/experiments/{eid}/run")
    for _ in range(200):
        state = client.get(f"{A}/experiments/{eid}/progress").json()
        if state["status"] == "completed":
            break
        time.sleep(0.05)
    assert (state["status"], state["done"]) == ("completed", 12)


def test_resume_from_the_command_line(server: tuple[TestClient, Store, str, str]) -> None:
    _, store, pid, mid = server
    eid, exp = _experiment(store, pid, mid)
    stop = threading.Event()
    exp.run(workers=1, cancel=stop, progress=lambda p: stop.set() if p["done"] == 5 else None)
    out = CliRunner().invoke(cli, ["experiment", "resume", eid, "--home", str(store.home)])
    assert out.exit_code in (0, 1) and "7 to run" in out.stdout.replace("\n", " ")
    assert len(exp.results()) == 12 and store.experiment(eid)["status"] == "completed"
    # stopped after the last scenario, before its summary was stored
    store.update_experiment(eid, "interrupted", {})
    again = CliRunner().invoke(cli, ["experiment", "resume", eid, "--home", str(store.home)])
    assert again.exit_code == out.exit_code and "is complete" in again.stdout
    row = store.experiment(eid)
    assert row["status"] == "completed" and row["summary"]["scenarios"]["completed"] == 12


def test_deleting_a_project_removes_everything_of_it(
        server: tuple[TestClient, Store, str, str]) -> None:
    client, store, pid, mid = server
    store.new_artifact("fidelity", pid, "x", mid)
    assert client.delete(f"{A}/projects/{pid}", params={"confirm": pid}).status_code == 200
    assert client.get(f"{A}/artifacts").json() == []
    assert not (store.home / "projects" / pid).exists()


def test_a_project_with_a_running_job_is_not_deleted(
        server: tuple[TestClient, Store, str, str]) -> None:
    client, store, pid, mid = server
    release = threading.Event()
    jobs: JobManager = client.app.state.jobs  # type: ignore[attr-defined]
    jobs.submit("workspace", mid, lambda p, c: release.wait(10))
    user = client.get(f"{A}/auth/me").json()
    jobs._all()[0]["owner"] = user["user"]["id"]
    refused = client.delete(f"{A}/projects/{pid}", params={"confirm": pid})
    release.set()
    assert refused.status_code == 409 and "still running" in refused.json()["detail"]
    assert store.project(pid)["id"] == pid


def test_unknown_tolerance_is_not_deleted_quietly(server: tuple[TestClient, Store, str, str]
                                                  ) -> None:
    client, _, _, mid = server
    assert client.delete(f"{A}/tolerances/nope", params={"model_id": mid}).status_code == 404


def test_one_infinite_value_does_not_take_the_analysis_down(tmp_path: Path, single_joint: Any
                                                            ) -> None:
    exp = Experiment.create(single_joint(), ExperimentConfig.model_validate(CONFIG),
                            tmp_path / "e")
    exp.run(workers=1)
    rows = exp.results()
    rows[0]["metrics"]["torque_utilisation_peak"] = float("inf")
    exp.results_path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    m = summarise(exp.manifest, exp.results())["metrics"]["torque_utilisation_peak"]
    assert m["not_finite"] == 1 and m["max"] < 1
    x, metrics, _ = exp.metric_matrix()
    assert sum(histogram(metrics["torque_utilisation_peak"].tolist())["count"]) == 11
    assert analyse(exp.names, x, metrics, "torque_utilisation_peak")["scenarios"] == 11


def test_the_job_list_stays_small_and_survives_submits_from_many_threads() -> None:
    jobs = JobManager(workers=4)
    with ThreadPoolExecutor(8) as pool:
        made = list(pool.map(lambda i: (jobs.active(), jobs.submit("k", "s", lambda p, c: i))[1],
                             range(MAX_FINISHED + 100)))
    for _ in range(200):
        if not jobs.active():
            break
        time.sleep(0.02)
    last = jobs.submit("k", "last", lambda p, c: 1)
    assert len(jobs._all()) <= MAX_FINISHED + 1
    assert jobs.get(last["id"])["kind"] == "k"
    with pytest.raises(KeyError):
        jobs.get(made[0]["id"])
