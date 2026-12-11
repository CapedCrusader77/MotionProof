"""Optional drive physics through the REST API: configure, simulate, reject bad input."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from motionproof.api.app import create_app
from tests.conftest import signed_in

API = "/api/v1"


@pytest.fixture(scope="module")
def setup(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str, dict[str, Any]]:
    client = signed_in(TestClient(create_app(tmp_path_factory.mktemp("workspace"))))
    pid = client.post(f"{API}/projects", json={"name": "drives"}).json()["id"]
    mid = client.post(f"{API}/models/reference", json={"project_id": pid}).json()["id"]
    drives = client.get(f"{API}/models/{mid}").json()["spec"]["drives"]
    return client, mid, drives


def configure(client: TestClient, mid: str, drives: dict[str, Any], **changes: Any) -> Any:
    shoulder = {**drives["shoulder"], **changes}
    return client.post(f"{API}/mechanics/configure",
                       json={"model_id": mid, "drives": {**drives, "shoulder": shoulder}})


def test_stepper_with_end_stops_and_electrical_motor(setup) -> None:  # type: ignore[no-untyped-def]
    client, mid, drives = setup
    motor = {**drives["shoulder"]["motor"], "torque_constant": 0.3, "winding_resistance": 1.6,
             "supply_voltage": 24.0, "thermal_resistance": 5.0}
    r = configure(client, mid, drives, motor=motor, limits=[0.5, 2.6], static_friction=0.08,
                  controller={"kind": "stepper", "pole_pairs": 50})
    assert r.status_code == 200, r.text
    saved = r.json()["spec"]["drives"]["shoulder"]
    assert saved["controller"]["kind"] == "stepper" and saved["limits"] == [0.5, 2.6]
    task = {"type": "reversal", "target": {"shoulder": 1.5708}, "joint": "shoulder",
            "payload_mass": 0.2}
    res = client.post(f"{API}/tasks", json={"model_id": mid, "task": task}).json()
    assert res["valid"], res["message"]
    m = res["metrics"]
    assert m["steps_lost"] == 0.0 and 0 < m["stepper_load_angle_peak"] < 1
    assert m["end_stop_hits"] == 0.0
    assert m["current_peak"] > 0 and m["winding_temperature_rise"] == pytest.approx(
        5.0 * m["copper_loss_mean"])
    assert "load_angle" in res["trace"]


def test_frequency_response_task(setup) -> None:  # type: ignore[no-untyped-def]
    client, mid, drives = setup
    assert configure(client, mid, drives).status_code == 200  # back to the saved servo
    task = {"type": "frequency_response", "pose": {"shoulder": 0.0}, "joint": "shoulder",
            "amplitude": 0.002, "frequencies": [1, 4, 16], "cycles": 8}
    # arm horizontal: gravity keeps one tooth flank loaded, the output follows the command
    res = client.post(f"{API}/tasks", json={"model_id": mid, "task": task}).json()
    assert res["valid"], res["message"]
    assert len(res["trace"]["frf_gain"]) == 3
    assert res["trace"]["frf_gain"][0] == pytest.approx(1.0, abs=0.05)
    assert {"frf_bandwidth", "frf_gain_peak", "frf_peak_frequency"} <= set(res["metrics"])
    # arm vertical: no preload, and 2 mrad is inside the ~7 mrad backlash: the output stays put
    vertical = {**task, "pose": {"shoulder": 1.5708}}
    res = client.post(f"{API}/tasks", json={"model_id": mid, "task": vertical}).json()
    assert res["valid"] and res["trace"]["frf_gain"][0] < 0.05


def test_bad_drive_input_is_refused(setup) -> None:  # type: ignore[no-untyped-def]
    client, mid, drives = setup
    r = configure(client, mid, drives, limits=[1.0, -1.0])
    assert 400 <= r.status_code < 500
    assert "lower < upper" in r.text
    r = configure(client, mid, drives, controller={"kind": "hydraulic"})
    assert 400 <= r.status_code < 500


def test_new_metrics_have_failure_categories() -> None:
    from motionproof.experiments.runner import Constraint

    def cat(metric: str) -> str:
        return Constraint(name="c", metric=metric, op="<=", limit=1.0).category

    assert cat("steps_lost") == "step_loss"
    assert cat("end_stop_hits") == "end_stop"
    assert cat("winding_temperature_rise") == "thermal"
    assert cat("frf_gain_peak") == "dynamics"
    assert cat("lost_motion") == "backlash"  # unchanged


def test_cli_model_simulate_runs_a_frequency_response(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import json

    from typer.testing import CliRunner

    from motionproof.cli.main import app
    from motionproof.reference.nema17_arm import write_reference_project

    model = write_reference_project(tmp_path / "ref")
    task = tmp_path / "task.json"
    task.write_text(json.dumps({"type": "frequency_response", "pose": {"shoulder": 0.0},
                                "joint": "shoulder", "amplitude": 0.002,
                                "frequencies": [1, 4], "cycles": 6}), encoding="utf-8")
    res = CliRunner().invoke(app, ["model", "simulate", str(model), str(task), "--json"])
    assert res.exit_code == 0, res.output
    out = json.loads(res.output)
    assert out["valid"] and len(out["frf_gain"]) == 2
    assert out["frf_gain"][0] == pytest.approx(1.0, abs=0.05)


def test_what_if_run_uses_the_given_drives_and_saves_nothing(setup) -> None:  # type: ignore[no-untyped-def]
    client, mid, drives = setup
    assert configure(client, mid, drives).status_code == 200
    before = client.get(f"{API}/models/{mid}").json()["spec"]["drives"]
    stepper = {**drives, "shoulder": {**drives["shoulder"], "controller": {"kind": "stepper"}}}
    task = {"type": "reversal", "target": {"shoulder": 1.5708}, "joint": "shoulder",
            "payload_mass": 0.2}
    what_if = client.post(f"{API}/tasks", json={"model_id": mid, "task": task,
                                                "drives": stepper}).json()
    saved = client.post(f"{API}/tasks", json={"model_id": mid, "task": task}).json()
    assert "steps_lost" in what_if["metrics"] and "steps_lost" not in saved["metrics"]
    assert client.get(f"{API}/models/{mid}").json()["spec"]["drives"] == before
    bad = client.post(f"{API}/tasks", json={"model_id": mid, "task": task, "drives": {
        "shoulder": {**drives["shoulder"], "limits": [1.0, 0.0]}}})
    assert bad.status_code == 422 and "lower < upper" in bad.text


def test_readiness_says_which_drive_settings_are_ignored() -> None:
    from motionproof.core.schema import JointDrive
    from motionproof.services import drive_findings

    base = {"motor": {"continuous_torque": 1, "peak_torque": 2, "max_speed": 100,
                      "rotor_inertia": 1e-5, "source": "t", "confidence": "assumed"},
            "gearbox": {"ratio": 10, "efficiency": 0.9, "stiffness": 1e3, "source": "t",
                        "confidence": "assumed"}}
    assert drive_findings("j", JointDrive.model_validate(base)) == []
    odd = JointDrive.model_validate(base | {
        "friction": 0.2, "static_friction": 0.1,
        "motor": base["motor"] | {"supply_voltage": 24.0, "winding_inductance": 1e-3},
        "controller": {"kind": "stepper", "encoder_counts": 1000}})
    text = " | ".join(m for _, m in drive_findings("j", odd))
    assert "raised to it" in text and "supply voltage" in text
    assert "needs the winding resistance" in text and "uses no encoder" in text


def test_cli_model_simulate_what_if_drives(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import json

    from typer.testing import CliRunner

    from motionproof.cli.main import app
    from motionproof.reference.nema17_arm import write_reference_project

    model = write_reference_project(tmp_path / "ref")
    before = model.read_text(encoding="utf-8")
    task = tmp_path / "task.json"
    task.write_text(json.dumps({"type": "reversal", "target": {"shoulder": 1.5708},
                                "joint": "shoulder", "payload_mass": 0.2}), encoding="utf-8")
    patch = tmp_path / "patch.yaml"
    patch.write_text("shoulder: {controller: {kind: stepper, microsteps: 16}}\n",
                     encoding="utf-8")
    res = CliRunner().invoke(app, ["model", "simulate", str(model), str(task), "--json",
                                   "--drives", str(patch)])
    assert res.exit_code == 0, res.output
    assert "steps_lost" in json.loads(res.output)["metrics"]
    assert model.read_text(encoding="utf-8") == before  # a what-if changes no file
    patch.write_text("elbow: {friction: 0.1}\n", encoding="utf-8")
    bad = CliRunner().invoke(app, ["model", "simulate", str(model), str(task),
                                   "--drives", str(patch)])
    assert bad.exit_code != 0
