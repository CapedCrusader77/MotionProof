"""A linear axis through the whole tool: STEP file, mechanism, tolerances, calibration, API, CLI."""

from __future__ import annotations

import csv
import math
import shutil
from pathlib import Path
from typing import Any

import mujoco
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof import services
from motionproof.api.app import create_app
from motionproof.cad import mechanism as X
from motionproof.calibration.fit import CalibrationConfig, CalibrationError, calibrate, read_csv
from motionproof.cli.main import app as cli_app
from motionproof.experiments.runner import Constraint, Experiment, ExperimentConfig
from motionproof.hardware.device import HardwareError, HardwareTest, SimulatedDevice
from motionproof.hardware.prediction import predict
from motionproof.manufacturing.features import feature_states, running_gaps
from motionproof.model import MechanicalModel
from motionproof.reference import slide as S
from motionproof.reporting.report import drive_summary
from motionproof.simulation.tasks import Reversal, StaticHold
from tests.conftest import signed_in

API = "/api/v1"
STEEL = {"density": 7850.0, "source": "test", "confidence": "specified"}
TIP = [S.RAM_ENDS[1] + 12.0, 0.0, S.AXIS_HEIGHT - S.TOOL_DROP]  # lower end of the tool plate
SPAN = S.BUSH_CENTRES[1] - S.BUSH_CENTRES[0]
SEAT_B = "solid_002_seat_1"
DRIVE = {"motor": {"continuous_torque": 0.5, "peak_torque": 1.0, "max_speed": 400.0,
                   "rotor_inertia": 2e-5, "source": "test", "confidence": "assumed"},
         "gearbox": {"ratio": 1.0, "travel_per_rev": 0.005, "efficiency": 0.9, "stiffness": 1e7,
                     "source": "test", "confidence": "assumed"}}


def tolerance(tid: str, feature: str | None, unit: str, half: float, **over: Any) -> dict[str, Any]:
    return {"id": tid, "component": "solid_002" if feature else "screw", "parameter": tid,
            "feature": feature, "category": "geometric", "nominal": 0.0, "lower": -half,
            "upper": half, "unit": unit, "source": "test", "confidence": "assumed",
            "distribution": {"type": "uniform", "low": -half, "high": half}} | over


@pytest.fixture(scope="module")
def imported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("slide")
    services.import_to_directory(S.write_slide_step(root / "slide.step"), root / "model", "Slide")
    return root / "model"


@pytest.fixture
def geometry(imported: Path, tmp_path: Path) -> MechanicalModel:
    shutil.copytree(imported, tmp_path / "model")
    return MechanicalModel.load(tmp_path / "model")


def request(model: MechanicalModel, **body: Any) -> X.MechanismRequest:
    return X.MechanismRequest.model_validate({
        "bodies": [{"id": "ram", "joint": "x", "motion": "prismatic", "components": ["ram"],
                    "pairs": [p["id"] for p in X.find_pairs(model.inventory)],
                    "range": [0.0, S.STROKE * 1e-3]} | body],
        "materials": {"ram": STEEL}, "tip": {"body": "ram", "point_mm": TIP}})


def build(model: MechanicalModel, **body: Any) -> MechanicalModel:
    def save(raw: dict[str, Any]) -> MechanicalModel:
        new = MechanicalModel.from_dict(raw, model.directory)
        new.save()
        return new
    return services.apply_mechanism(model, request(model, **body), save)


@pytest.fixture
def ram(geometry: MechanicalModel) -> MechanicalModel:
    """Driven by a 5 mm screw, with position errors of the second bushing block; no gravity."""
    built = build(geometry)
    raw = built.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw |= {"drives": {"x": DRIVE},
            "tolerances": [tolerance("side", SEAT_B, "mm", 0.1), tolerance("up", SEAT_B, "mm", 0.1),
                           tolerance("lead", None, "um/m", 200.0, category="mechanical",
                                     characteristic="lead")],
            "geometry_effects": [{"tolerance": "side", "feature": SEAT_B, "parameter": "offset_x"},
                                 {"tolerance": "up", "feature": SEAT_B, "parameter": "offset_y"}],
            "effects": [{"tolerance": "lead", "joint": "x", "target": "lead_error"}],
            "simulation": {"timestep": 5e-4, "gravity": [0.0, 0.0, 0.0]}}
    model = MechanicalModel.from_dict(raw, built.directory)
    model.save()
    return model


def test_the_example_files_are_byte_identical_every_time(tmp_path: Path) -> None:
    a, b = (S.write_slide_step(tmp_path / f"{n}.step").read_bytes() for n in "ab")
    assert a == b


def test_a_ram_in_two_bushings_becomes_a_sliding_joint(geometry: MechanicalModel) -> None:
    built = build(geometry)
    m = built.mj_model
    assert m is not None and m.jnt_type[0] == mujoco.mjtJoint.mjJNT_SLIDE
    assert np.allclose(m.jnt_axis[0], [1, 0, 0])
    assert np.allclose(m.jnt_range[0], [0, 0.1])
    assert built.spec.slides("x") and not built.spec.slides("other")
    # ram: a cylinder with a 1 mm chamfer at one end, and the plate
    r, length = S.RAM / 2, S.RAM_ENDS[1] - S.RAM_ENDS[0]
    cone = math.pi / 3 * (r**2 + r * (r - 1) + (r - 1) ** 2)
    volume = math.pi * r**2 * (length - 1) + cone + 12 * 40 * (S.TOOL_DROP + 15)
    assert m.body_mass[1] == pytest.approx(7850e-9 * volume, rel=1e-6)
    out = built.body_poses({"x": 0.05})
    assert out["bodies"]["ram"]["pos"] == pytest.approx([0.05, 0, 0], abs=1e-12)
    assert out["joints"][0]["type"] == "prismatic"
    assert built.inventory["dynamics"]["joints"][0]["type"] == "prismatic"


def test_tool_error_from_a_misplaced_bushing_grows_with_the_stroke(ram: MechanicalModel) -> None:
    """The ram follows the line through both bushing centres. At stroke q the tool is
    127 mm + q from bushing A, so it is off by (127 + q) / 90 of block B's error; tipped up, the
    tool, 55 mm below the ram, also moves back by 55 / 90 of it (Abbe)."""
    e = 0.06
    lever = TIP[0] - S.BUSH_CENTRES[0]
    for q in (0.0, 0.1):
        task = StaticHold(pose={"x": q}, duration=0.05)
        got = {}
        for name in ("side", "up"):
            m = ram.simulate(task, {name: e}).measurements[-1]
            got[name] = (np.array(m["ee"]) - m["ee_reference"]) * 1e3
        across = e * (lever + q * 1e3) / SPAN
        # x of the axis +X is -Y, y is -Z (core.transforms.axis_frame)
        assert got["side"] == pytest.approx([0, -across, 0], abs=1e-4)
        assert got["up"] == pytest.approx([-e * S.TOOL_DROP / SPAN, 0, -across], abs=1e-4)


def test_errors_of_parts_in_series_add_up(ram: MechanicalModel) -> None:
    """The plate under block B is 40 um high and the block itself 25 um low: two tolerances of two
    parts that act on the same bushing."""
    raw = ram.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["tolerances"].append(tolerance("plate", SEAT_B, "mm", 0.1, component="solid_001"))
    raw["geometry_effects"].append({"tolerance": "plate", "feature": SEAT_B,
                                    "parameter": "offset_y"})
    both = MechanicalModel.from_dict(raw, ram.directory)
    task = StaticHold(pose={"x": 0.0}, duration=0.05)
    stacked = both.simulate(task, {"plate": 0.040, "up": -0.025}).measurements[-1]["ee"]
    single = ram.simulate(task, {"up": 0.015}).measurements[-1]["ee"]
    assert stacked == pytest.approx(single, abs=1e-12)


def test_every_scenario_moves_the_tool_as_the_formula_says(ram: MechanicalModel, tmp_path: Path
                                                           ) -> None:
    exp = Experiment.create(ram, ExperimentConfig.model_validate({
        "name": "slide", "task": {"type": "static_hold", "pose": {"x": 0.1}, "duration": 0.05},
        "sampling": {"samples": 25, "seed": 4},
        "constraints": [{"name": "tool", "metric": "ee_error_final", "op": "<=", "limit": 1e-4},
                        {"name": "travel", "metric": "travel_error_max", "op": "<=",
                         "limit": 1e-5}]}), tmp_path / "exp")
    exp.run(workers=1)
    k = (TIP[0] - S.BUSH_CENTRES[0] + 100.0) / SPAN
    for r in exp.results():
        v = r["values"]
        along = -v["up"] * S.TOOL_DROP / SPAN + v["lead"] * 1e-6 * 100.0
        expected = math.sqrt((k * v["side"]) ** 2 + (k * v["up"]) ** 2 + along**2)
        assert r["metrics"]["ee_error_final"] * 1e3 == pytest.approx(expected, rel=2e-3)
        assert r["metrics"]["travel_error_max"] == pytest.approx(abs(v["lead"]) * 1e-7, rel=5e-3)
    assert {f["category"] for r in exp.results() for f in r["failures"]} == {"positioning"}
    replay = exp.replay("S000003")
    assert replay["reproduced"] and replay["replayed"]["trace_joints"] == {"x": "prismatic"}


def test_a_warm_screw_grows(ram: MechanicalModel, tmp_path: Path) -> None:
    """11.7 um/m/K over 100 mm: 1.17 um per kelvin, on top of the screw's own lead error."""
    ram.spec.drives["x"].gearbox.thermal_expansion = 11.7e-6
    config = ExperimentConfig.model_validate({
        "name": "warm", "task": {"type": "static_hold", "pose": {"x": 0.1}, "duration": 0.05},
        "sampling": {"samples": 8, "seed": 1}, "fixed": {"lead": 30.0, "side": 0.0, "up": 0.0},
        "operating": {"temperature_change": {"type": "uniform", "low": 0.0, "high": 15.0}}})
    exp = Experiment.create(ram, config, tmp_path / "warm")
    exp.run(workers=1)
    for r in exp.results():
        grown = (30e-6 + 11.7e-6 * r["operating"]["temperature_change"]) * 0.1
        assert r["metrics"]["travel_error_max"] == pytest.approx(grown, rel=5e-3)
    with pytest.raises(ValueError, match="belongs to a sliding joint"):
        type(ram.spec.drives["x"].gearbox)(ratio=1, efficiency=1, stiffness=1, source="t",
                                           confidence="assumed", thermal_expansion=1e-5)


def test_a_challenge_searched_at_level_1_knows_the_temperature(ram: MechanicalModel) -> None:
    """The quasi-static search used to leave the warm screw out: every specification looked fine."""
    from motionproof.challenge.engine import Challenge, ChallengeConfig

    ram.spec.drives["x"].gearbox.thermal_expansion = 11.7e-6
    found = {}
    for level in ("L1", "L2"):
        challenge = Challenge(ram, ChallengeConfig.model_validate({
            "name": "warm", "search_fidelity": level, "l1_pose": {"x": 0.1},
            "experiment": {
                "name": "hold", "task": {"type": "static_hold", "pose": {"x": 0.1}, "duration": 0.05},
                "operating": {"temperature_change": {"type": "uniform", "low": 400, "high": 500}},
                "constraints": [{"name": "travel", "metric": "travel_error_final", "op": "<=",
                                 "limit": 1e-3}]},
            "variables": [{"tolerance": "lead", "kind": "scale", "lower": 0.2, "upper": 1.0}],
            "costs": {"lead": {"coefficient": 1.0}}, "cost_source": "invented",
            "reliability": {"target": 0.9, "confidence": 0.9}}))
        out = challenge.evaluate({"scale:lead": 0.2}, 10, 3, level)
        found[level] = out["metrics"]["travel_error_final"]["mean"]
    # about 450 K on 11.7 um/m/K over 0.1 m, give or take a lead error of 40 um/m
    assert found["L1"] == pytest.approx(450 * 11.7e-7, rel=0.08)
    assert found["L1"] == pytest.approx(found["L2"], rel=5e-3)  # the simulation has friction


def test_errors_that_turn_with_a_joint_add_up_and_those_that_slide_do_not(
        geometry: MechanicalModel) -> None:
    """Bushing A and the ram lean the same way by 2 mrad. On a sliding joint they stay parallel and
    all clearance is left; on a turning one the ram's lean comes round to the other side."""
    raw = build(geometry).spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    for f in raw["features"]:
        if f["id"] == "solid_003_journal_1":  # two short journals instead of one long ram
            f["geometry"] |= {"point": [-55.0, 0.0, 70.0], "length": 20.0}
            second = f | {"id": "journal_2", "geometry": f["geometry"] | {
                "point": [35.0, 0.0, 70.0]}}
    raw["features"].append(second)
    raw["joint_axes"][0]["journals"] = ["solid_003_journal_1", "journal_2"]
    raw["mechanism"]["bodies"][0]["journals"] = ["solid_003_journal_1", "journal_2"]
    size = {"category": "dimensional", "characteristic": "diameter"}
    raw["tolerances"] = [
        tolerance("bore", "solid_001_seat_1", "mm", 0.0, **size) | {"nominal": S.BORE},
        tolerance("shaft", "solid_003_journal_1", "mm", 0.0, **size) | {"nominal": S.RAM},
        tolerance("lean_bore", "solid_001_seat_1", "rad", 0.01),
        tolerance("lean_shaft", "solid_003_journal_1", "rad", 0.01)]
    raw["geometry_effects"] = [
        {"tolerance": "lean_bore", "feature": "solid_001_seat_1", "parameter": "tilt_x"},
        {"tolerance": "lean_shaft", "feature": "solid_003_journal_1", "parameter": "tilt_x"}]
    raw["fits"] = [{"id": "f", "shaft": "shaft", "bore": "bore"}]
    values = {"bore": S.BORE, "shaft": S.RAM, "lean_bore": 2e-3, "lean_shaft": 2e-3}
    gap = {}
    for motion in ("prismatic", "revolute"):
        raw["mechanism"]["bodies"][0]["motion"] = motion
        spec = MechanicalModel.from_dict(raw, geometry.directory).spec
        (g,) = running_gaps(spec, feature_states(spec, values), {"f": S.BORE - S.RAM})
        gap[motion] = g.gap
    half = (S.BORE - S.RAM) / 2
    assert gap["prismatic"] == pytest.approx(half, abs=1e-6)
    assert gap["revolute"] == pytest.approx(half - 2 * 2e-3 * S.BLOCK / 2, rel=1e-4)


def test_the_drive_must_match_the_way_the_part_moves(ram: MechanicalModel) -> None:
    with pytest.raises(X.MechanismError, match="is to turn, but its drive is for a joint that slides"):
        build(ram, motion="revolute")


def test_calibration_finds_the_lead_error_in_a_position_recording(ram: MechanicalModel,
                                                                  tmp_path: Path) -> None:
    task = {"type": "point_to_point", "start": {"x": 0.0}, "target": {"x": 0.1}, "duration": 0.6,
            "settle": 0.2}
    config = {"task": task, "signals": {"output_position": {"column": "mm", "unit": "mm"}},
              "parameters": [{"joint": "x", "name": "lead_error", "lower": -1e-3, "upper": 1e-3}]}
    trace = ram.simulate(ExperimentConfig.model_validate({"name": "x", "task": task}).task,
                         {"lead": 137.0}).trace
    path = tmp_path / "rec.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([["time", "mm"], *[[t, q * 1e3] for t, q in zip(
            trace["t"], trace["q_out"], strict=True)]])
    cfg = CalibrationConfig.model_validate(config)
    out = calibrate(ram, cfg, read_csv(path, cfg))
    assert out["parameters"][0]["estimate"] == pytest.approx(137e-6, rel=0.02)
    wrong = CalibrationConfig.model_validate(config | {
        "signals": {"output_angle": {"column": "mm", "unit": "rad"}}})
    with pytest.raises(CalibrationError, match="does not fit joint 'x', which slides"):
        calibrate(ram, wrong, read_csv(path, wrong))


def test_the_rig_protocol_refuses_a_joint_that_slides(ram: MechanicalModel) -> None:
    test = HardwareTest(joint="x", centre=0.05, excursion=0.01, move_time=0.3)
    with pytest.raises(HardwareError, match="slides, and the rig protocol measures angles"):
        predict(ram, test, samples=20)
    dev = SimulatedDevice(ram)
    dev.send({"cmd": "arm"})
    with pytest.raises(HardwareError, match="slides"):
        dev.send({"cmd": "move", "test": test.model_dump()})


def test_reports_and_readiness_speak_of_metres_and_newtons(ram: MechanicalModel) -> None:
    d = drive_summary("x", ram.spec.drives["x"].model_copy(update={
        "friction": 12.0, "limits": (0.0, 0.1), "bearing_friction_arm": 0.05}).model_dump())
    assert "5 mm of travel per turn" in d["gearbox"] and "N/m" in d["gearbox"]
    assert d["friction"] == "Coulomb 12 N, guide friction coefficient 0.05"
    assert d["end_stops"] == "0 to 0.1 m"
    odd = ram.spec.drives["x"].model_copy(deep=True)
    odd.gearbox.travel_per_rev = 5.0  # typed in millimetres
    assert any("travel_per_rev is in metres" in m for _, m in services.drive_findings("x", odd))


@pytest.mark.parametrize("metric,category", [
    ("travel_error_max", "positioning"), ("travel_lost_motion", "backlash"),
    ("travel_tracking_error_max", "trajectory"), ("travel_speed_max", "velocity"),
    ("travel_impact_speed", "end_stop"), ("travel_deflection_max", "transmission")])
def test_failure_categories(metric: str, category: str) -> None:
    assert Constraint(name="c", metric=metric, op="<=", limit=1).category == category


def test_from_step_to_motion_over_the_api(tmp_path: Path) -> None:
    client = signed_in(TestClient(create_app(tmp_path)))
    assert client.get(f"{API}/reference/anvil.step").status_code == 422
    step = client.get(f"{API}/reference/slide.step")
    assert step.status_code == 200 and step.content.startswith(b"ISO-10303-21")
    pid = client.post(f"{API}/projects", json={"name": "slide"}).json()["id"]
    mid = client.post(f"{API}/models/import", data={"project_id": pid},
                      files=[("files", ("slide.step", step.content))]).json()["id"]
    pairs = client.get(f"{API}/models/{mid}/shaft-bore-pairs").json()
    built = client.post(f"{API}/models/{mid}/mechanism", json={
        "bodies": [{"id": "ram", "joint": "x", "motion": "prismatic", "components": ["ram"],
                    "pairs": [p["id"] for p in pairs], "range": [0, 0.1]}],
        "materials": {"ram": STEEL}, "tip": {"body": "ram", "point_mm": TIP}})
    assert built.status_code == 200, built.text
    turning = {**DRIVE, "gearbox": {k: v for k, v in DRIVE["gearbox"].items()
                                    if k != "travel_per_rev"}}
    refused = client.post(f"{API}/mechanics/configure",
                          json={"model_id": mid, "drives": {"x": turning}})
    assert refused.status_code == 422 and "travel_per_rev" in refused.json()["error"]
    assert client.post(f"{API}/mechanics/configure",
                       json={"model_id": mid, "drives": {"x": DRIVE}}).status_code == 200
    r = client.post(f"{API}/tasks", json={"model_id": mid, "task": {
        "type": "reversal", "joint": "x", "target": {"x": 0.05}, "excursion": 0.01}}).json()
    assert r["valid"] and r["joints"] == {"x": "prismatic"} and r["focus"] == "x"
    assert "travel_lost_motion" in r["metrics"] and "lost_motion" not in r["metrics"]


def test_from_step_to_motion_on_the_command_line(tmp_path: Path) -> None:
    run = CliRunner()

    def ok(*args: str) -> str:
        out = run.invoke(cli_app, [*args])
        assert out.exit_code in (0, 1), out.output
        return out.output

    step, folder = str(tmp_path / "slide.step"), str(tmp_path / "slide")
    ok("reference", "slide", step)
    ok("model", "import", step, folder)
    model = MechanicalModel.load(folder)
    (tmp_path / "m.yaml").write_text(yaml.safe_dump(
        request(model).model_dump(mode="json", exclude_none=True)), encoding="utf-8")
    assert "x" in ok("model", "mechanism", folder, str(tmp_path / "m.yaml"))
    raw = yaml.safe_load((Path(folder) / "model.yaml").read_text(encoding="utf-8"))
    assert raw["mechanism"]["bodies"][0]["motion"] == "prismatic"
    raw["drives"] = {"x": DRIVE}
    (Path(folder) / "model.yaml").write_text(yaml.safe_dump(raw), encoding="utf-8")
    (tmp_path / "t.yaml").write_text(yaml.safe_dump(Reversal(
        target={"x": 0.05}, joint="x", excursion=0.01).model_dump(mode="json")), encoding="utf-8")
    text = ok("model", "simulate", folder, str(tmp_path / "t.yaml"))
    assert "travel_lost_motion" in text
