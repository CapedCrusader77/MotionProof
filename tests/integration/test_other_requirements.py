"""A finished run held against other requirements, and closer tolerances, through every door."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof.api.app import create_app
from motionproof.cli.main import app as cli
from motionproof.experiments.runner import (
    Constraint,
    Experiment,
    ExperimentConfig,
    ExperimentError,
)
from motionproof.model import MechanicalModel
from tests.conftest import signed_in

API = "/api/v1"
TASK = {"type": "reversal", "target": {"shoulder": 1.5708}, "joint": "shoulder"}
DIRECTION = {"name": "direction", "metric": "direction_error_ee", "op": "<=", "limit": 0.0018}
LOST = {"name": "lost", "metric": "lost_motion", "op": "<=", "limit": 0.0045}


def test_it_is_the_run_one_would_have_got(reference_model: MechanicalModel, tmp_path: Path) -> None:
    def config(*constraints: dict[str, Any]) -> ExperimentConfig:
        return ExperimentConfig.model_validate({
            "name": "e", "task": TASK, "sampling": {"samples": 16, "seed": 3},
            "constraints": list(constraints)})
    a = Experiment.create(reference_model, config(DIRECTION), tmp_path / "a")
    a.run(workers=1)
    b = Experiment.create(reference_model, config(DIRECTION | {"limit": 0.001}, LOST),
                          tmp_path / "b")
    b.run(workers=1)
    new = a.judged_by([Constraint.model_validate(c) for c in (DIRECTION | {"limit": 0.001}, LOST)],
                      tmp_path / "c", name="stricter")
    assert new.results() == b.results()
    assert [r["passed"] for r in new.results()] != [r["passed"] for r in a.results()]
    assert new.manifest["judged_from"] == {"id": "a", "scenarios": 16}
    assert Experiment.open(tmp_path / "c").replay("S000005")["reproduced"]
    # one that was stopped goes on under the new requirements
    a.results_path.write_text("".join(json.dumps(r) + "\n" for r in a.results()[:10]))
    rest = a.judged_by([Constraint.model_validate(LOST)], tmp_path / "d")
    assert rest.run(workers=1)["done"] == 16
    with pytest.raises(ExperimentError, match="not produced by task"):
        a.judged_by([Constraint(name="x", metric="nothing", op="<=", limit=1)], tmp_path / "e")
    with pytest.raises(ExperimentError, match="same name"):
        a.judged_by([Constraint.model_validate(LOST)] * 2, tmp_path / "e")
    assert not (tmp_path / "e").exists()


def test_a_part_that_does_not_fit_still_fails(single_joint: Any, tmp_path: Path) -> None:
    exp = Experiment.create(single_joint(), ExperimentConfig.model_validate({
        "name": "e", "task": {"type": "static_hold", "pose": {}}, "sampling": {"samples": 3}}),
        tmp_path / "a")
    exp.run(workers=1)
    rows = exp.results()
    rows[1] |= {"passed": False, "failures": [{
        "category": "fit", "severity": "assembly_violation", "constraint": "it binds",
        "name": "f", "evidence": "model_predicted"}]}
    exp.results_path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    new = exp.judged_by([], tmp_path / "b").results()
    assert [r["passed"] for r in new] == [True, False, True] and new[1]["failures"][0]["name"] == "f"


def test_through_the_api_and_the_command_line(tmp_path: Path) -> None:
    client = signed_in(TestClient(create_app(tmp_path / "ws")))
    pid = client.post(f"{API}/projects", json={"name": "p"}).json()["id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    eid = client.post(f"{API}/experiments", json={"model_id": mid, "config": {
        "name": "run", "task": TASK, "sampling": {"samples": 40, "seed": 5},
        "constraints": [DIRECTION]}}).json()["id"]
    job = client.post(f"{API}/experiments/{eid}/run").json()
    while client.get(f"{API}/jobs/{job['id']}").json()["status"] in ("queued", "running"):
        time.sleep(0.05)
    row = client.post(f"{API}/experiments/{eid}/judge", json={"constraints": [
        DIRECTION | {"limit": 1.0}], "name": "loose"}).json()
    assert row["status"] == "completed" and row["summary"]["scenarios"]["passed"] == 40
    assert client.post(f"{API}/experiments/{eid}/judge", json={"constraints": [
        DIRECTION | {"metric": "nothing"}]}).status_code == 422
    r = client.post(f"{API}/experiments/{eid}/tighter", json={
        "scales": {"output_friction": 0.5, "s2_backlash_pr": 0.5}}).json()
    assert 0 <= r["interval"][0] <= r["pass_fraction"] <= r["interval"][1] <= 1
    assert 0 < r["effective"] < 40
    ranked = client.get(f"{API}/experiments/{eid}/tighter/rank?factor=0.7").json()
    assert len(ranked["tolerances"]) > 20
    assert client.post(f"{API}/experiments/{eid}/tighter",
                       json={"scales": {"output_friction": 2.0}}).status_code == 422
    home = next(p.parent for p in (tmp_path / "ws").rglob("motionproof.db")
                if (p.parent / "projects" / pid).is_dir())

    def run(*args: str) -> Any:
        return CliRunner().invoke(cli, ["experiment", *args, "--home", str(home)])
    said = run("judge", eid, "--limit", "direction=1.0", "--require", "lost_motion<=0.0045")
    assert said.exit_code == 0 and "the 40 assemblies of" in said.output, said.output
    assert run("judge", eid, "--limit", "nothing=1.0").exit_code == 2
    assert run("judge", eid, "--drop", "direction").exit_code == 0
    both = run("judge", eid, "--require", "lost_motion>=0", "--require", "lost_motion<=0.0001",
               "--require", "direction_error_ee<=1")
    assert "lost_motion 2" in both.output and "0 passed" in both.output  # both of them count

    # fresh assemblies for closer zones: others than the stored ones, beside a comparison
    def analysis(kind: str, **more: Any) -> Any:
        job = client.post(f"{API}/experiments/{eid}/optimise", json={
            "kind": kind, "samples": 40, "variants": {"current": {}, "v": {"output_friction": 0.5}}}
            | more).json()
        while (now := client.get(f"{API}/jobs/{job['id']}").json())["status"] in (
                "queued", "running"):
            if more.get("budget") == 11:  # a mark for: stop it
                client.post(f"{API}/jobs/{job['id']}/cancel")
            time.sleep(0.02)
        return now, client.get(f"{API}/experiments/{eid}/analyses/{kind}").json().get("result")
    _, compared = analysis("comparison", seed=5)
    done, fresh = analysis("closer")
    assert done["progress"] == {"done": 80, "total": 80}
    stored = client.get(f"{API}/experiments/{eid}").json()["summary"]["scenarios"]["passed"]
    assert compared["variants"]["current"]["passed"] == stored  # the seed of the experiment
    assert fresh["seed"] != 5 and fresh["variants"]["current"]["metrics"] != compared[
        "variants"]["current"]["metrics"]
    assert client.get(f"{API}/experiments/{eid}/analyses/comparison").json()["result"] == compared
    stopped, after = analysis("closer", samples=5000, budget=11)
    assert stopped["status"] == "cancelled" and after == fresh
    assert "one zone closed to 80%" in run("tighter", eid).output
    assert "would pass" in run("tighter", eid, "--scale", "output_friction=0.6").output
