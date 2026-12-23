"""From a STEP file to a moving joint: import, mechanism, tolerances on real features, motion."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from typing import Any

import cadquery as cq
import mujoco
import numpy as np
import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from motionproof import services
from motionproof.api.app import create_app
from motionproof.cad import as_made
from motionproof.cad import mechanism as X
from motionproof.cad.features import interference_volume
from motionproof.cad.modify import volume
from motionproof.cli.main import app as cli_app
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.reference.hinge import write_hinge_step
from tests.conftest import signed_in

API = "/api/v1"
TIP = [200.0, 0.0, 40.0]
ALU = {"density": 2700.0, "source": "test", "confidence": "specified"}


def request(model: MechanicalModel, density: float = 2700.0, **body: Any) -> X.MechanismRequest:
    pairs = [p["id"] for p in X.find_pairs(model.inventory)]
    return X.MechanismRequest.model_validate({
        "bodies": [{"id": "arm", "joint": "elbow", "components": ["arm"], "pairs": pairs,
                    "range": [-1.5, 1.5]} | body],
        "materials": {"arm": ALU | {"density": density}},
        "tip": {"body": "arm", "point_mm": TIP}})


def rebuild(model: MechanicalModel, req: X.MechanismRequest) -> MechanicalModel:
    def save(raw: dict[str, Any]) -> MechanicalModel:
        new = MechanicalModel.from_dict(raw, model.directory)
        new.save()
        return new
    return services.apply_mechanism(model, req, save)


def tolerance(tid: str, feature: str, characteristic: str, nominal: float, lower: float,
              upper: float) -> dict[str, Any]:
    return {"id": tid, "component": feature.rsplit("_", 2)[0], "feature": feature,
            "parameter": tid, "characteristic": characteristic,
            "category": "dimensional" if characteristic == "diameter" else "geometric",
            "nominal": nominal, "lower": lower, "upper": upper, "unit": "mm", "source": "test",
            "confidence": "assumed", "distribution": {
                "type": "uniform", "low": nominal + lower, "high": nominal + upper}}


SEAT_A, SEAT_B = "solid_001_seat_1", "solid_002_seat_1"
JOURNAL_A, JOURNAL_B = "solid_003_journal_1", "solid_003_journal_2"
TOLERANCES = [
    tolerance("bore_a", SEAT_A, "diameter", 10.0, 0.0, 0.015),
    tolerance("bore_b", SEAT_B, "diameter", 10.0, 0.0, 0.015),
    tolerance("journal_a", JOURNAL_A, "diameter", 9.99, -0.009, 0.0),
    tolerance("journal_b", JOURNAL_B, "diameter", 9.99, -0.009, 0.0),
    tolerance("cheek_x", SEAT_B, "position_x", 0.0, -0.1, 0.1),
    tolerance("cheek_z", SEAT_B, "position_y", 0.0, -0.1, 0.1)]
EFFECTS = [{"tolerance": "cheek_x", "feature": SEAT_B, "parameter": "offset_x"},
           {"tolerance": "cheek_z", "feature": SEAT_B, "parameter": "offset_y"}]
FITS = [{"id": "fit_a", "shaft": "journal_a", "bore": "bore_a"},
        {"id": "fit_b", "shaft": "journal_b", "bore": "bore_b"}]
DRIVE = {"motor": {"continuous_torque": 1.0, "peak_torque": 2.0, "max_speed": 300.0,
                   "rotor_inertia": 1e-5, "source": "test", "confidence": "assumed"},
         "gearbox": {"ratio": 20.0, "efficiency": 1.0, "stiffness": 5000.0, "source": "test",
                     "confidence": "assumed"}}


@pytest.fixture(scope="module")
def imported(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("hinge")
    services.import_to_directory(write_hinge_step(root / "hinge.step"), root / "model", "Hinge")
    return root / "model"


@pytest.fixture
def geometry(imported: Path, tmp_path: Path) -> MechanicalModel:
    shutil.copytree(imported, tmp_path / "model")
    return MechanicalModel.load(tmp_path / "model")


@pytest.fixture
def hinge(geometry: MechanicalModel) -> MechanicalModel:
    """The finished model: a joint on real seats, toleranced, with a drive and no gravity."""
    built = rebuild(geometry, request(geometry))
    raw = built.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw |= {"tolerances": TOLERANCES, "geometry_effects": EFFECTS, "fits": FITS,
            "drives": {"elbow": DRIVE},
            "simulation": {"timestep": 5e-4, "gravity": [0.0, 0.0, 0.0]}}
    model = MechanicalModel.from_dict(raw, built.directory)
    model.save()
    return model


# ---- import and pairs ----------------------------------------------------------------------


def test_import_keeps_every_exact_solid(geometry: MechanicalModel) -> None:
    comps = geometry.inventory["components"]
    assert [c["name"] for c in comps] == ["base_and_cheek_A", "cheek_B", "arm"]
    solids = as_made.load_solids(geometry, [c["id"] for c in comps])
    for c in comps:
        assert volume(solids[c["id"]]) == pytest.approx(c["volume_mm3"], rel=1e-4)
    # models imported before the solids were kept rebuild them from the original file
    shutil.rmtree(geometry.geometry_dir / "brep")
    again = as_made.load_solids(geometry, ["solid_003"])
    assert volume(again["solid_003"]) == pytest.approx(volume(solids["solid_003"]), rel=1e-12)


def test_shafts_in_bores_are_found_and_screw_holes_are_not(geometry: MechanicalModel) -> None:
    pairs = X.find_pairs(geometry.inventory)
    assert [(p["bore"]["name"], p["shaft"]["name"]) for p in pairs] == [
        ("base_and_cheek_A", "arm"), ("cheek_B", "arm")]
    assert [p["clearance_mm"] for p in pairs] == pytest.approx([0.01, 0.01], abs=1e-9)
    assert np.allclose([p["centre"] for p in pairs], [[0, -25, 40], [0, 25, 40]], atol=1e-9)
    assert X.find_pairs({"feature_suggestions": {}}) == []


# ---- mechanism -----------------------------------------------------------------------------


def test_mass_and_inertia_of_a_moving_pin_are_exact(tmp_path: Path) -> None:
    """A 10 mm steel pin, 60 mm long, turning about its own axis in a block."""
    assembly = cq.Assembly(name="a")
    block = cq.Workplane("XY").box(30, 30, 20).faces(">Z").workplane().hole(10.02)
    assembly.add(block, name="block")
    assembly.add(cq.Workplane("XY").workplane(offset=-20).circle(5).extrude(60), name="pin")
    assembly.export(str(tmp_path / "a.step"))
    model, _ = services.import_to_directory(tmp_path / "a.step", tmp_path / "m")
    (pair,) = X.find_pairs(model.inventory)
    built = rebuild(model, X.MechanismRequest.model_validate({
        "bodies": [{"id": "pin", "joint": "spin", "components": ["pin"], "pairs": [pair["id"]]}],
        "materials": {"pin": ALU | {"density": 7850.0, "fill": 0.5}}}))
    m = built.mj_model
    assert m is not None
    mass = 7850 * 0.5 * math.pi * 0.005**2 * 0.06
    assert m.body_mass[1] == pytest.approx(mass, rel=1e-8)
    assert np.allclose(m.body_ipos[1], [0, 0, 0.010], atol=1e-9)
    along, across = mass * 0.005**2 / 2, mass * (3 * 0.005**2 + 0.06**2) / 12
    assert sorted(m.body_inertia[1]) == pytest.approx([along, across, across], rel=1e-6)
    assert np.allclose(m.jnt_axis[0], [0, 0, 1]) and np.allclose(m.jnt_pos[0][:2], 0, atol=1e-12)
    # no point was given: the farthest one from the axis is reported, and said so
    offset = np.array(built.spec.end_effector.offset)  # type: ignore[union-attr]
    assert math.hypot(offset[0], offset[1]) == pytest.approx(0.005, abs=1e-6)
    assert any("no other point was given" in a for a in built.spec.assumptions)


def test_the_joint_sits_on_the_seats_and_gravity_acts_on_the_mass(geometry: MechanicalModel
                                                                  ) -> None:
    built = rebuild(geometry, request(geometry))
    m = built.mj_model
    assert m is not None and built.joint_names() == ["elbow"]
    assert np.allclose(m.jnt_pos[0], [0, 0, 0.04], atol=1e-12)
    assert np.allclose(m.jnt_axis[0], [0, 1, 0])
    arm = next(c for c in built.inventory["components"] if c["name"] == "arm")
    assert (arm["body"], arm["group"]) == ("arm", "arm (moving)")
    assert m.body_mass[1] == pytest.approx(2700e-9 * arm["volume_mm3"], rel=1e-4)
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)
    # with +Y as the axis, gravity on an arm along +X turns it the positive way
    assert d.qfrc_bias[0] == pytest.approx(-m.body_mass[1] * 9.81 * m.body_ipos[1][0], rel=1e-9)
    assert [(j.joint, j.seats, j.journals) for j in built.spec.joint_axes] == [
        ("elbow", [SEAT_A, SEAT_B], [JOURNAL_A, JOURNAL_B])]


def test_a_mechanism_that_cannot_be_right_is_refused(geometry: MechanicalModel) -> None:
    pairs = [p["id"] for p in X.find_pairs(geometry.inventory)]
    cases: list[tuple[dict[str, Any], str]] = [
        ({"materials": {}}, "no material for solid_003"),
        ({"bodies": [{"id": "arm", "joint": "e", "components": ["arm"]}]}, "at least one cylinder"),
        ({"bodies": [{"id": "arm", "joint": "e", "components": ["leg"], "pairs": pairs}]},
         "no part 'leg'"),
        ({"bodies": [{"id": "arm", "joint": "e", "components": ["arm"], "pairs": ["x"]}]},
         "no shaft-in-bore pair 'x'"),
        ({"bodies": [{"id": "arm", "joint": "e", "pairs": pairs,
                      "components": ["arm", "cheek_B"]}]}, "do not move relative to each other"),
        ({"bodies": [{"id": "world", "joint": "e", "components": ["arm"], "pairs": pairs}]},
         "fixed part of the assembly"),
        ({"bodies": [{"id": "arm", "joint": "e", "components": ["arm"], "pairs": pairs,
                      "parent": "other"}]}, "not a moving body"),
        ({"tip": {"body": "leg", "point_mm": TIP}}, "not a moving body"),
        ({"bodies": [{"id": "arm", "joint": "e", "components": ["arm"], "pairs": pairs},
                     {"id": "two", "joint": "e", "components": ["cheek_B"],
                      "pairs": pairs[1:]}]},
         "used twice")]
    base = request(geometry).model_dump(mode="json", exclude_none=True)
    before = (geometry.geometry_dir / "inventory.json").read_bytes()
    for change, message in cases:
        with pytest.raises(X.MechanismError, match=message):
            rebuild(geometry, X.MechanismRequest.model_validate(base | change))
    assert (geometry.geometry_dir / "inventory.json").read_bytes() == before
    assert MechanicalModel.load(geometry.directory).mj_model is None


def test_a_later_build_leaves_earlier_experiments_as_they_were(hinge: MechanicalModel,
                                                               tmp_path: Path) -> None:
    config = ExperimentConfig.model_validate({
        "name": "first", "task": {"type": "static_hold", "pose": {"elbow": 0.0}},
        "sampling": {"samples": 2, "seed": 1}})
    exp = Experiment.create(hinge, config, tmp_path / "exp")
    exp.run(workers=1)
    heavier = rebuild(hinge, request(hinge, density=7850.0))
    assert heavier.fingerprint != hinge.fingerprint
    assert len(heavier.spec.features) == len(hinge.spec.features)  # reused, not doubled
    replay = Experiment.open(tmp_path / "exp").replay("S000001")
    assert replay["reproduced"] and replay["model_fingerprint_matches"]


def test_a_joint_in_use_cannot_vanish(hinge: MechanicalModel) -> None:
    with pytest.raises(X.MechanismError, match="'elbow' has a drive"):
        rebuild(hinge, request(hinge, joint="shoulder"))


# ---- tolerances on real features -------------------------------------------------------------


def test_every_scenario_moves_the_tip_as_geometry_says(hinge: MechanicalModel, tmp_path: Path
                                                       ) -> None:
    """Seat B off by (x, z): the axis shifts by half and tilts by the offset over 50 mm, which
    swings the 200 mm arm sideways. No gravity, so nothing else moves the tip."""
    exp = Experiment.create(hinge, ExperimentConfig.model_validate({
        "name": "tip", "task": {"type": "static_hold", "pose": {"elbow": 0.0}},
        "sampling": {"samples": 12, "seed": 3},
        "constraints": [{"name": "free", "metric": "min_running_gap", "op": ">=",
                         "limit": 0.0}]}), tmp_path / "exp")
    exp.run(workers=1)
    results = exp.results()
    assert len({r["passed"] for r in results}) == 2  # some bind and some run
    for r in results:
        x, down = r["values"]["cheek_x"], r["values"]["cheek_z"]
        swing = 200 * math.sin(math.atan(x / 50))
        want = math.sqrt((x / 2) ** 2 + (down / 2) ** 2 + swing**2)
        assert r["metrics"]["ee_error_final"] * 1e3 == pytest.approx(want, rel=5e-3, abs=2e-4)
        gap = min(r["values"][f"bore_{s}"] - r["values"][f"journal_{s}"] for s in "ab") / 2 \
            - math.hypot(x, down) / 50 * 5
        assert r["metrics"]["min_running_gap"] * 1e3 == pytest.approx(gap, abs=1e-6)
        binds = [f for f in r["failures"] if f["category"] == "alignment"
                 and f["severity"] == "assembly_violation"]
        assert bool(binds) is (gap < 0)


def test_the_solids_agree_with_the_scenario(hinge: MechanicalModel, tmp_path: Path) -> None:
    values = {"cheek_x": 0.1, "cheek_z": -0.04, "bore_b": 10.015, "journal_a": 9.981}
    made = as_made.regenerate(hinge, values)
    assert made.report["not_applied"] == [] and sorted(made.solids) == ["solid_002", "solid_003"]
    rows = {r["feature"]: r for r in made.report["features"]}
    assert rows[SEAT_B]["measured"]["offset_mm"] == pytest.approx([0.1, -0.04], abs=1e-9)
    assert rows[SEAT_B]["measured"]["diameter_mm"] == pytest.approx(10.015, abs=1e-9)
    assert rows[SEAT_A]["changed"] is False
    gaps = {g.fit: g for g in hinge.variant(values).gaps}
    for f in made.report["fits"]:
        # the same number from the solids and from the closed form used in experiments
        assert f["gap_mm"] == pytest.approx(gaps[f["fit"]].gap, abs=1e-7)
        assert f["clearance_mm"] == pytest.approx(gaps[f["fit"]].clearance, abs=1e-9)
    arm = next(c for c in made.report["changed_components"] if c["component"] == "solid_003")
    # journal A is 11.5 mm long up to its chamfer; the chamfer keeps its own surface
    ring = math.pi / 4 * (9.981**2 - 9.99**2) * 11.0
    assert arm["volume_change_mm3"] == pytest.approx(ring, rel=0.06)
    assert arm["mass_change_kg"] == pytest.approx(arm["volume_change_mm3"] * 2700e-9)
    files = as_made.export_parts(made, tmp_path / "out")
    assert {f.suffix for f in files} == {".stl", ".step"} and len(files) == 4
    back = cq.importers.importStep(str(tmp_path / "out" / "solid_002.step")).val()
    assert volume(back) == pytest.approx(volume(made.solids["solid_002"]), rel=1e-9)


def test_a_binding_variant_cuts_into_its_seat_on_the_solids(hinge: MechanicalModel) -> None:
    """Assemble the real parts of one variant and look for common volume."""
    for x, binds in ((0.12, True), (0.04, False)):  # 12 and 4 um against 10 um
        values = {"cheek_x": x, "bore_a": 10.01, "journal_a": 9.99}
        gap = next(g for g in hinge.variant(values).gaps if g.fit == "fit_a").gap
        assert (gap < 0) is binds
        made = as_made.regenerate(hinge, values)
        solids = as_made.load_solids(hinge, ["solid_001", "solid_003"]) | made.solids
        pose = hinge.body_poses(None, values)["bodies"]["arm"]
        w, q = pose["quat"][0], np.array(pose["quat"][1:])
        angle = 2 * math.atan2(float(np.linalg.norm(q)), w)
        axis = q / np.linalg.norm(q)
        arm = solids["solid_003"].rotate(cq.Vector(0, 0, 0), cq.Vector(*axis),
                                         math.degrees(angle)).translate(
            cq.Vector(*(1e3 * np.array(pose["pos"]))))
        assert (interference_volume(solids["solid_001"], arm) > 1e-9) is binds


def test_magnified_solids_are_for_display(hinge: MechanicalModel) -> None:
    made = as_made.regenerate(hinge, {"cheek_x": 0.05}, magnify=20)
    row = next(r for r in made.report["features"] if r["feature"] == SEAT_B)
    assert row["measured"]["offset_mm"] == pytest.approx([1.0, 0.0], abs=1e-9)
    assert made.report["fits"] == [] and "20 times larger" in made.report["note"]


def test_a_feature_that_cannot_change_is_named(hinge: MechanicalModel) -> None:
    raw = hinge.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    seat = next(f for f in raw["features"] if f["id"] == SEAT_A)
    seat["geometry"]["radius"] = 7.0  # no such cylinder on the part
    model = MechanicalModel.from_dict(raw, hinge.directory)
    made = as_made.regenerate(model, {"cheek_x": 0.05})
    assert made.report["not_applied"] == [SEAT_A]
    row = next(r for r in made.report["features"] if r["feature"] == SEAT_A)
    assert row["measured"] is None and "no cylindrical face" in row["reason"]
    assert "solid_002" in made.solids  # the other features are still changed


def test_readiness_compares_the_drawing_with_the_tolerances(hinge: MechanicalModel) -> None:
    text = json.dumps(services.readiness(hinge)["checks"])
    assert "6 tolerances change 4 features" in text and "outside the limits" not in text
    assert "4 features carry 1 joint axis" in text and "mass is undefined" not in text
    raw = hinge.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["tolerances"][0] |= {"nominal": 10.1, "distribution": {
        "type": "uniform", "low": 10.1, "high": 10.122}}
    raw["tolerances"][5]["id"] = "loose"
    raw["geometry_effects"] = raw["geometry_effects"][:1]
    model = MechanicalModel.from_dict(raw, hinge.directory)
    checks = [c["message"] for c in services.readiness(model)["checks"]]
    assert any("bore_a: the CAD part measures 10 mm, outside the limits" in c for c in checks)
    findings = {f["tolerance"]: f["message"] for f in services.tolerance_review(model)["findings"]
                if "bound" in f["message"] or "influence" in f["message"]}
    assert set(findings) == {"loose"}  # a position tolerance that nothing uses


def test_a_feature_edited_after_the_build_is_noticed(hinge: MechanicalModel) -> None:
    raw = hinge.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    for f in raw["features"]:
        f["geometry"]["point"][0] += 2.0  # still coaxial with each other, but not with the joint
    moved = MechanicalModel.from_dict(raw, hinge.directory)
    errors = [c["message"] for c in services.readiness(moved)["checks"] if c["status"] == "error"]
    assert any("2 mm" in e and "build the moving model again" in e for e in errors)
    raw["joint_axes"][0]["joint"] = "knee"
    with pytest.raises(RuntimeError, match="'knee' does not exist"):
        _ = MechanicalModel.from_dict(raw, hinge.directory).engine


def test_level_b_needs_step_solids(reference_model: MechanicalModel) -> None:
    with pytest.raises(as_made.GeometryUnavailable, match="imported from STEP"):
        as_made.load_solids(reference_model, ["housing"])
    with pytest.raises(X.MechanismError, match="STEP import"):
        X.build(reference_model, [], X.Mechanism.model_validate(
            {"bodies": [{"id": "a", "components": ["x"], "joint": "j"}]}))


# ---- API ------------------------------------------------------------------------------------


def test_the_whole_path_through_the_api(tmp_path: Path) -> None:
    client = signed_in(TestClient(create_app(tmp_path / "ws")))
    project = client.post(f"{API}/projects", json={"name": "p"}).json()["id"]
    step = write_hinge_step(tmp_path / "hinge.step")
    with step.open("rb") as f:
        r = client.post(f"{API}/models/import", data={"project_id": project},
                        files=[("files", ("hinge.step", f))])
    assert r.status_code == 201, r.text
    mid = r.json()["id"]
    pairs = client.get(f"{API}/models/{mid}/shaft-bore-pairs").json()
    body = {"bodies": [{"id": "arm", "joint": "elbow", "components": ["solid_003"],
                        "pairs": [p["id"] for p in pairs]}],
            "materials": {"solid_003": ALU}, "tip": {"body": "arm", "point_mm": TIP}}
    r = client.post(f"{API}/models/{mid}/mechanism", json=body | {"materials": {}})
    assert r.status_code == 422 and "no material" in r.json()["error"]
    detail = client.post(f"{API}/models/{mid}/mechanism", json=body).json()
    assert detail["has_dynamics"] and detail["joints"] == ["elbow"]
    for t in TOLERANCES:
        assert client.post(f"{API}/tolerances?model_id={mid}", json=t).status_code == 201
    r = client.post(f"{API}/mechanics/configure", json={
        "model_id": mid, "drives": {"elbow": DRIVE}, "fits": FITS, "geometry_effects": EFFECTS})
    assert r.status_code == 200, r.text
    values = {"cheek_x": 0.1}
    v = client.post(f"{API}/assemblies/validate", json={"model_id": mid, "values": values}).json()
    assert v["geometry"]["level"] == "B" and v["variant"]["levels"]["elbow.axis"] == "B"
    assert v["variant"]["axes"]["elbow"]["tilt"] == pytest.approx(math.atan(0.1 / 50))
    assert [x["subject"] for x in v["variant"]["violations"]] == ["fit_a", "fit_b"] \
        or v["variant"]["violations"] == []
    made = client.post(f"{API}/assemblies/as-made", json={
        "model_id": mid, "values": values, "magnify": 10, "step": True}).json()
    assert made["parts"] == ["solid_002"] and made["magnify"] == 10
    base = f"{API}/models/{mid}/as-made/{made['key']}"
    assert client.get(f"{base}/solid_002.stl").status_code == 200
    assert client.get(f"{base}/solid_002.step").text.startswith("ISO-10303-21")
    for bad in (f"{base}/report.json", f"{base}/solid_009.stl", f"{base}/..%2F..%2Fmodel.yaml",
                f"{API}/models/{mid}/as-made/nope/solid_002.stl"):
        assert client.get(bad).status_code == 404
    r = client.post(f"{API}/assemblies/as-made", json={"model_id": mid, "values": {"nope": 1}})
    assert r.status_code == 422
    for bad in ("NaN", "Infinity"):
        r = client.post(f"{API}/assemblies/as-made", content=json.dumps(
            {"model_id": mid, "values": {"cheek_x": 0}}).replace("0}", f"{bad}}}"))
        assert r.status_code == 422, r.text
    # what a tolerance does to a solid goes when the tolerance goes
    assert client.delete(f"{API}/tolerances/cheek_x?model_id={mid}").status_code == 200
    spec = client.get(f"{API}/models/{mid}").json()["spec"]
    assert [e["tolerance"] for e in spec["geometry_effects"]] == ["cheek_z"]


def test_regenerated_variants_are_kept_and_bounded(hinge: MechanicalModel,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    real = as_made.regenerate
    monkeypatch.setattr(as_made, "regenerate", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    monkeypatch.setattr(services, "AS_MADE_KEPT", 2)
    before = hinge.geometry_fingerprint()
    first = services.as_made(hinge, {"cheek_x": 0.01})
    assert services.as_made(hinge, {"cheek_x": 0.01}) == first and len(calls) == 1
    for x in (0.02, 0.03):
        services.as_made(hinge, {"cheek_x": x})
    folders = list((hinge.geometry_dir / "as-made").iterdir())
    assert len(folders) == 2 and all((f / "report.json").is_file() for f in folders)
    assert hinge.geometry_fingerprint() == before  # they are made from the model, not part of it


# ---- CLI ------------------------------------------------------------------------------------


def test_the_whole_path_on_the_command_line(tmp_path: Path) -> None:
    run = CliRunner().invoke
    step, model = write_hinge_step(tmp_path / "hinge.step"), str(tmp_path / "m")
    r = run(cli_app, ["model", "import", str(step), model, "--name", "Hinge"])
    assert r.exit_code == 0 and "3 components" in r.output
    assert run(cli_app, ["model", "import", str(step), model]).exit_code == 2  # not overwritten
    pairs = json.loads(run(cli_app, ["model", "pairs", model, "--json"]).output)
    (tmp_path / "mech.yaml").write_text(yaml.safe_dump({
        "bodies": [{"id": "arm", "joint": "elbow", "components": ["arm"],
                    "pairs": [p["id"] for p in pairs]}],
        "materials": {"arm": ALU}, "tip": {"body": "arm", "point_mm": TIP}}))
    r = run(cli_app, ["model", "mechanism", model, str(tmp_path / "mech.yaml")])
    assert r.exit_code == 0, r.output
    spec = yaml.safe_load((tmp_path / "m" / "model.yaml").read_text(encoding="utf-8"))
    spec |= {"tolerances": TOLERANCES, "geometry_effects": EFFECTS, "fits": FITS}
    (tmp_path / "m" / "model.yaml").write_text(yaml.safe_dump(spec), encoding="utf-8")
    out = tmp_path / "out"
    r = run(cli_app, ["assembly", "regenerate", model, "--set", "cheek_x=0.1", "-o", str(out)])
    assert r.exit_code == 0, r.output
    assert (out / "solid_002.step").is_file() and (out / "report.json").is_file()
    assert run(cli_app, ["assembly", "regenerate", model, "--sample", "2", "-o", str(out)]
               ).exit_code == 0
    for bad in ("cheek_x", "nope=1"):
        assert run(cli_app, ["assembly", "regenerate", model, "--set", bad, "-o", str(out)]
                   ).exit_code == 2
