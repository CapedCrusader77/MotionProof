"""Application services shared by the REST API and the CLI (no web or terminal code here)."""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import mujoco
import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field

from motionproof.cad.importers import detect_format, import_file
from motionproof.core.files import write_atomic
from motionproof.core.schema import Confidence, EffectTarget, JointAxis, MechanicalModelSpec
from motionproof.core.transforms import quat_to_matrix
from motionproof.core.units import length_factor
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.manufacturing.features import (
    COAXIAL_MM,
    COAXIAL_RAD,
    geometry_effects,
    joint_axis_problems,
    nominal_cylinder,
)
from motionproof.manufacturing.variants import fit_range, nominal_values
from motionproof.model import MechanicalModel, ModelError
from motionproof.persistence import history
from motionproof.persistence.store import Store
from motionproof.simulation.couplings import fighting, loose_joints, moved_by
from motionproof.statistics.robustness import summarise
from motionproof.tolerances import distributions as D
from motionproof.tolerances.capability import capability, review_tolerances
from motionproof.tolerances.sampling import SamplingMethod, VariableSpace, design_value
from motionproof.transmissions.sizing import undriven


def create_reference_model(store: Store, project_id: str) -> dict[str, Any]:
    from motionproof.reference.nema17_arm import write_reference_project

    mid, directory = store.new_model_dir(project_id)
    write_reference_project(directory)
    model = MechanicalModel.load(directory)
    return store.register_model(mid, project_id, model.spec.name, "reference_design", True,
                                directory)


def run_experiment(store: Store, experiment_id: str, exp: Experiment, **options: Any
                   ) -> dict[str, Any]:
    """Run an experiment and record its status and headline numbers in the workspace."""
    store.update_experiment(experiment_id, "running")
    try:
        out = exp.run(**options)
    except Exception:
        store.update_experiment(experiment_id, "failed")
        raise
    record_summary(store, experiment_id, exp, out["status"])
    return out


def record_summary(store: Store, experiment_id: str, exp: Experiment, status: str) -> None:
    """The headline numbers of the stored results, for the lists of experiments."""
    summary = summarise(exp.manifest, exp.results())
    store.update_experiment(experiment_id, status, {
        key: summary[key] for key in ("scenarios", "all_constraints", "failure_categories")})


# the shape of examples/experiment_reversal_1000.yaml, small enough to finish in under a minute;
# the limits are example values for the synthetic reference design
DEMO_EXPERIMENT: dict[str, Any] = {
    "task": {"type": "reversal", "joint": "shoulder", "target": {"shoulder": 1.5708},
             "excursion": 0.2, "payload_mass": 0.2},
    "operating": {"payload_mass": {"type": "uniform", "low": 0.0, "high": 0.5}},
    "constraints": [
        {"name": "bidirectional_positioning", "metric": "direction_error_ee", "op": "<=",
         "limit": 0.002},
        {"name": "lost_motion", "metric": "lost_motion", "op": "<=", "limit": 0.0065},
        {"name": "torque_margin", "metric": "torque_utilisation_peak", "op": "<=",
         "limit": 0.8},
        {"name": "mesh_clearance", "metric": "min_mesh_backlash_mm", "op": ">=", "limit": 0.0},
    ],
}


def seed_demo(store: Store, samples: int = 64) -> bool:
    """Give a brand-new workspace one project: the synthetic reference design and a finished
    robustness experiment on it, computed here and now.

    Done once: a marker file stops it coming back after the user deletes the project. Returns
    whether a project was created."""
    marker = store.home / ".demo-seeded"
    if marker.exists():
        return False
    marker.write_text("", encoding="utf-8")
    if store.projects():
        return False
    project = store.create_project(
        "Demo", "The synthetic NEMA 17 planetary joint with a small finished experiment: open "
        "Robustness to see which virtual assemblies fail.", demo=True)
    model_id = create_reference_model(store, project["id"])["id"]
    config = ExperimentConfig.model_validate(DEMO_EXPERIMENT | {
        "name": f"Demo: reversal robustness, {samples} scenarios",
        "sampling": {"method": "monte_carlo", "samples": samples, "seed": 42}})
    eid, directory = store.new_experiment_dir(project["id"])
    exp = Experiment.create(load_model(store, model_id), config, directory, eid)
    store.register_experiment(eid, project["id"], model_id, config.name, directory)
    run_experiment(store, eid, exp, workers=1)
    return True


def import_to_directory(file: Path, directory: Path, name: str | None = None,
                        mesh_units: str | None = None, root: Path | None = None,
                        ) -> tuple[MechanicalModel, dict[str, Any]]:
    """Import a CAD/model file into an empty model directory and write its ``model.yaml``."""
    fmt = detect_format(file.name)
    inventory = import_file(file, directory, mesh_units, root)
    spec: dict[str, Any] = {
        "schema": "motionproof.model/1",
        "name": name or (inventory.get("dynamics") or {}).get("model")
        or Path(inventory["source_file"]).stem,
        "description": f"Imported from {inventory['source_file']}",
        "synthetic": False,
        "source": {"kind": "geometry"},
        "fidelity": "F1_geometry_kinematics",
        "assumptions": [],
    }
    if fmt in ("mjcf", "urdf"):
        spec["source"] = {"kind": fmt, "file": f"geometry/{inventory['dynamics']['file']}"}
        spec["fidelity"] = "F2_reduced_order_dynamics"
    (directory / "model.yaml").write_text(yaml.safe_dump(spec, sort_keys=False),
                                          encoding="utf-8")
    return MechanicalModel.load(directory), inventory


def import_model(store: Store, project_id: str, file: Path, name: str | None = None,
                 mesh_units: str | None = None, root: Path | None = None) -> dict[str, Any]:
    """Import a CAD/model file as a new model. ``root`` holds the files that came with it."""
    fmt = detect_format(file.name)
    mid, directory = store.new_model_dir(project_id)
    try:
        model, inventory = import_to_directory(file, directory, name, mesh_units, root)
    except Exception:
        shutil.rmtree(directory, ignore_errors=True)
        raise
    row = store.register_model(mid, project_id, model.spec.name, fmt, False, directory)
    return row | {"inventory": inventory}


def apply_mechanism(model: MechanicalModel, request: Any,
                    save: Callable[[dict[str, Any]], MechanicalModel]) -> MechanicalModel:
    """Build the dynamics of a STEP import and save the model through ``save``.

    The model on disk is left as it was when anything fails.
    """
    from motionproof.cad import mechanism as mech

    features, mechanism = mech.resolve(model, request)
    raw, xml, inventory = mech.build(model, features, mechanism, request.tip)
    path = model.directory / raw["source"]["file"]
    inv_path = model.geometry_dir / "inventory.json"
    before = inv_path.read_text(encoding="utf-8")
    try:
        # building the same mechanism again leaves its file alone: experiments replay from it
        if not path.is_file() or path.read_text(encoding="utf-8") != xml:
            write_atomic(path, xml)
        write_atomic(inv_path, json.dumps(inventory, indent=1))
        return save(raw)
    except Exception:
        write_atomic(inv_path, before)
        raise


def build_mechanism(store: Store, model_id: str, request: Any) -> MechanicalModel:
    with _editing(store, model_id):
        model = apply_mechanism(load_model(store, model_id), request,
                                lambda raw: save_spec(store, model_id, raw))
    store.audit("model.mechanism", {"id": model_id, "bodies": [b.id for b in request.bodies]})
    return model


AS_MADE_KEPT = 24  # regenerated variants kept per model
_SOLIDS = threading.Lock()


def as_made_directory(model: MechanicalModel, key: str) -> Path:
    return model.geometry_dir / "as-made" / key


def as_made(model: MechanicalModel, values: dict[str, float], magnify: float = 1.0,
            step: bool = False) -> dict[str, Any]:
    """Level B: the changed solids of one variant, measured and written for the viewer.

    The result is kept under a key of the model revision, the values and the magnification, so
    asking again is immediate.
    """
    from motionproof.cad import as_made as level_b

    full = {**nominal_values(model.spec), **values}
    known = {t.id for t in model.spec.tolerances}
    unknown = sorted(set(values) - known)
    if unknown:
        raise ModelError(f"the model has no tolerance {unknown[0]!r}")
    text = json.dumps([model.fingerprint, sorted(full.items()), magnify, step])
    key = hashlib.sha256(text.encode()).hexdigest()[:16]
    folder = as_made_directory(model, key)
    report = folder / "report.json"
    # one at a time: a large part takes seconds and a few hundred MB
    if not _SOLIDS.acquire(timeout=60):
        raise ModelError("other solids are being changed right now; try again in a minute")
    try:
        if not report.is_file():
            made = level_b.regenerate(model, full, magnify)
            # written next to its place and renamed, so a reader never sees half a result
            work = folder.with_name(f"{key}.{uuid.uuid4().hex[:8]}.part")
            level_b.export_parts(made, work, step=step)
            data = made.report | {"key": key, "parts": sorted(made.solids), "step": step}
            (work / "report.json").write_text(json.dumps(data), encoding="utf-8")
            shutil.rmtree(folder, ignore_errors=True)
            work.rename(folder)
            kept = sorted(folder.parent.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in kept[AS_MADE_KEPT:]:
                shutil.rmtree(old, ignore_errors=True)
        out: dict[str, Any] = json.loads(report.read_text(encoding="utf-8"))
        return out
    finally:
        _SOLIDS.release()


_EDITING: dict[Path, threading.RLock] = {}
_EDITING_LOCK = threading.Lock()


def _editing(store: Store, model_id: str) -> threading.RLock:
    """One lock per model: an edit reads the file, changes it and writes it back, and two at the
    same time would lose one of the changes. Requests are served by several threads."""
    directory = Path(store.model(model_id)["directory"]).resolve()
    with _EDITING_LOCK:
        return _EDITING.setdefault(directory, threading.RLock())


def load_model(store: Store, model_id: str) -> MechanicalModel:
    return MechanicalModel.load(Path(store.model(model_id)["directory"]))


def save_spec(store: Store, model_id: str, raw: dict[str, Any]) -> MechanicalModel:
    """Validate and persist an edited specification (the file it replaces goes to the history)."""
    directory = Path(store.model(model_id)["directory"])
    with _editing(store, model_id):
        model = MechanicalModel.from_dict(raw, directory)  # validates, compiles dynamics
        if model.mj_model is not None and model.spec.drives:
            _ = model.engine  # checks joint and end-effector references
        history.keep(directory, model.spec)
        model.save()
    store.audit("model.update", {"id": model_id, "fingerprint": model.fingerprint})
    return model


def restore_spec(store: Store, model_id: str, number: int) -> MechanicalModel:
    """Make an earlier version of a model the current one. The one it replaces is kept."""
    with _editing(store, model_id):
        model = load_model(store, model_id)
        raw = history.read(model.directory, number)
        before = MechanicalModelSpec.model_validate(raw).model_dump(mode="json", by_alias=True)
        if not history.moves_alike(before, model.spec.model_dump(mode="json", by_alias=True)):
            raise ModelError("the moving parts were set up anew since that version; it no longer "
                             "fits the parts of this model")
        return save_spec(store, model_id, raw)


def model_detail(store: Store, model_id: str) -> dict[str, Any]:
    row = store.model(model_id)
    model = load_model(store, model_id)
    inv = model.inventory
    return {
        **row,
        "fingerprint": model.fingerprint,
        "geometry_fingerprint": model.geometry_fingerprint(),
        "spec": model.spec.model_dump(mode="json", by_alias=True),
        "components": inv.get("components", []),
        "units": inv.get("units", {}),
        "import_warnings": inv.get("warnings", []),
        "dynamics": inv.get("dynamics"),
        "joints": model.joint_names(),
        "free_joints": undriven(model) if model.mj_model is not None else [],
        "has_dynamics": model.mj_model is not None,
        "source_file": inv.get("source_file"),
        "format": inv.get("format"),
    }


def readiness(model: MechanicalModel) -> dict[str, Any]:
    """Model-readiness report: what is in place and what blocks a trustworthy experiment."""
    spec = model.spec
    checks: list[dict[str, str]] = []

    def add(area: str, status: str, message: str) -> None:
        checks.append({"area": area, "status": status, "message": message})

    comps = model.inventory.get("components", [])
    if not comps:
        add("geometry", "error", "no components: the model has no geometry")
    else:
        bad = [c["id"] for c in comps if c.get("valid") is False]
        add("geometry", "warning" if bad else "ok",
            f"{len(comps)} components" + (f"; invalid solids: {bad}" if bad else ", all valid"))
        unknown = [c["id"] for c in comps if c.get("mesh_units") == "unknown"]
        if unknown:
            add("units", "error", f"length unit not stated for {unknown}")
    for w in model.inventory.get("warnings", []):
        add("import", "warning", w)
    if spec.synthetic:
        add("provenance", "info", "synthetic reference design, not measured hardware")
    confirmed = [f for f in spec.features if f.status == "confirmed"]
    open_ = len(spec.features) - len(confirmed)
    if spec.features:
        add("features", "ok" if confirmed else "warning",
            f"{len(confirmed)} confirmed features, {open_} unconfirmed suggestions")
    else:  # a robot file has none, and needs none
        add("features", "info", "no features: tolerances can act on the joints and drives, but not "
                                "on the shape of a part")
    comp_ids = {c["id"] for c in comps}
    orphan = sorted({f.component for f in spec.features if comp_ids
                     and f.component not in comp_ids})
    if orphan:
        add("features", "warning", f"features refer to components not in the geometry: {orphan}")
    findings = review_tolerances(spec)
    errors = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] == "warning"]
    add("tolerances", "error" if errors else "warning" if warns else "ok",
        f"{len(spec.tolerances)} tolerances; {len(errors)} errors, {len(warns)} warnings")
    assumed = [t.id for t in spec.tolerances if t.confidence == Confidence.ASSUMED]
    if assumed:
        add("tolerances", "warning",
            f"{len(assumed)} of {len(spec.tolerances)} tolerances are assumed values")
    _solid_checks(model, add)
    if model.mj_model is None:
        step = model.inventory.get("format") == "step"
        add("dynamics", "warning", "geometry only: no dynamics model, simulation unavailable"
            + ("; state the moving parts under Mechanical model to build one" if step else ""))
    elif not spec.drives:
        add("dynamics", "error", "no drive defined: configure a motor and gearbox for a joint")
    else:
        try:
            _ = model.engine
            add("dynamics", "ok", f"drives on {', '.join(sorted(spec.drives))}; model compiles")
        except Exception as exc:
            add("dynamics", "error", str(exc))
        for status_, message in _chain_findings(model):
            add("dynamics", status_, message)
        for name, d in spec.drives.items():
            for status_, message in drive_findings(name, d):
                add("mechanics", status_, message)
        for part in ("motor", "gearbox"):
            names = [n for n, d in spec.drives.items()
                     if getattr(d, part).confidence == Confidence.ASSUMED]
            if names:
                add("mechanics", "warning", f"{part} data of {', '.join(names)} are assumed values")
    status = ("blocked" if any(c["status"] == "error" for c in checks)
              else "ready_with_warnings" if any(c["status"] == "warning" for c in checks)
              else "ready")
    return {"status": status, "checks": checks, "tolerance_findings": findings,
            "fidelity": spec.fidelity.value}


def _chain_findings(model: MechanicalModel) -> list[tuple[str, str]]:
    """Joints nobody holds, and a reported point that no drive can move."""
    m, spec = model.mj_model, model.spec
    assert m is not None
    out: list[tuple[str, str]] = []
    names = model.joint_names()
    given = [i for i, j in enumerate(names) if j in spec.drives or j in spec.held_joints]
    free = [str(names[i]) for i in loose_joints(m, given)]
    if fighting(m, given):
        out.append(("warning", "the file ties driven or held joints to each other (a mimic joint "
                               "or a closed linkage): they work against the coupling. Drive or "
                               "hold only one joint of each coupling"))
    if model.floating:
        out.append(("info", f"{', '.join(model.floating)} can float in the file: held in place "
                            "here, because contacts with the ground are not simulated"))
    if free:
        verbs = ("has", "is") if len(free) == 1 else ("have", "are")
        out.append(("warning", f"{', '.join(free)} {verbs[0]} no drive and {verbs[1]} not held: "
                               "free to swing or slide in every simulation"))
    own = [what for what, there in (
        (f"{m.nu} actuator{'s' if m.nu != 1 else ''}", m.nu > 0),
        ("gravity compensation", bool(np.any(m.body_gravcomp != 0))),
        ("armature of driven joints", any(
            m.dof_armature[m.jnt_dofadr[names.index(j)]] != 0 for j in spec.drives if j in names)),
    ) if there]
    if own:
        out.append(("info", f"the file brings its own {', '.join(own)}: not used, because the "
                            "drives defined here move the joints and carry the load"))
    if m.ngeom and np.any((m.geom_contype != 0) | (m.geom_conaffinity != 0)):
        out.append(("info", "contacts between parts are not simulated: the collision shapes of the "
                            "file only serve for display"))
    ee = spec.end_effector
    body = -1 if ee is None else mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, ee.body)
    if ee is not None and body >= 0:
        chain = set()
        while body > 0:
            first = int(m.body_jntadr[body])
            chain |= {names[j] for j in range(first, first + int(m.body_jntnum[body]))}
            body = int(m.body_parentid[body])
        idle = sorted(j for j in spec.drives if j in names and not chain & {
            names[i] for i in moved_by(m, given, names.index(j))})
        if len(idle) == len(spec.drives):
            out.append(("error", f"the reported point is on {ee.body!r}, which no driven joint "
                                 "moves: its error would always be zero"))
        elif idle:
            out.append(("warning", f"the reported point is on {ee.body!r}; errors of "
                                   f"{', '.join(idle)}, further along the chain, do not show "
                                   "in it"))
    return out


def _off_the_joint(model: MechanicalModel, ja: JointAxis) -> list[str]:
    """Features edited after the mechanism was built no longer sit on the joint they carry."""
    m = model.mj_model
    if m is None:
        return []
    jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, ja.joint)
    if jid < 0:
        return [f"joint axis {ja.joint!r} does not exist in the dynamics model"]
    body = int(m.jnt_bodyid[jid])
    turn = quat_to_matrix(m.body_quat[body])
    own = (m.jnt_pos[jid] * 1e3, m.jnt_axis[jid])
    parent = (m.body_pos[body] * 1e3 + turn @ own[0], turn @ own[1])
    features = {f.id: f for f in model.spec.features}
    out = []
    for ids, (point, axis) in ((ja.seats, parent), (ja.journals, own)):
        for i in ids:
            centre, direction, _, _ = nominal_cylinder(features[i])
            d = centre - point
            off = float(np.linalg.norm(d - axis * float(d @ axis)))
            angle = float(np.linalg.norm(np.cross(direction, axis)))
            if off > COAXIAL_MM or angle > COAXIAL_RAD:
                out.append(f"{i!r} is {off:.3g} mm and {np.degrees(angle):.3g} degrees off joint "
                           f"{ja.joint!r}, which it carries; build the moving model again")
    return out


def _solid_checks(model: MechanicalModel, add: Callable[[str, str, str], None]) -> None:
    """Level B: do the tolerances fit the solids they change, and do joints sit on features?"""
    spec = model.spec
    effects = geometry_effects(spec)
    if model.inventory.get("format") == "step" and effects:
        features = {f.id: f for f in spec.features}
        add("solids", "ok", f"{len(effects)} tolerances change {len({e.feature for e in effects})} "
                            "features of the imported solids")
        for e in effects:
            if e.parameter != "diameter":
                continue
            t = spec.tolerance(e.tolerance)
            drawn = 2 * nominal_cylinder(features[e.feature])[2] * 1e-3 / length_factor(t.unit)
            room = 1e-6 * abs(drawn)
            if not t.lower_limit - room <= drawn <= t.upper_limit + room:
                add("solids", "warning",
                    f"{t.id}: the CAD part measures {drawn:.6g} {t.unit}, outside the limits "
                    f"{t.lower_limit:.6g} to {t.upper_limit:.6g} {t.unit}; the solid is resized "
                    "to the tolerance")
    for ja in spec.joint_axes:
        problems = joint_axis_problems(spec, ja) or _off_the_joint(model, ja)
        for problem in problems:
            add("solids", "error", problem)
    if spec.joint_axes:
        moved = {e.feature for e in effects if e.parameter != "diameter"}
        used = {f for ja in spec.joint_axes for f in (*ja.seats, *ja.journals)}
        add("solids", "ok" if moved & used else "info",
            f"{len(used)} features carry {len(spec.joint_axes)} joint "
            f"{'axis' if len(spec.joint_axes) == 1 else 'axes'}"
            + ("" if moved & used else "; no tolerance moves one of them yet, so the axes stay "
                                       "nominal"))


def drive_findings(name: str, d: Any) -> list[tuple[str, str]]:
    """Drive settings that are ignored, clamped or idealised: said, not silently applied."""
    out: list[tuple[str, str]] = []
    m, c = d.motor, d.controller
    load = "N" if d.slides else "N*m"
    stepper = c.kind == "stepper"
    if d.static_friction is not None and d.static_friction < d.friction:
        out.append(("warning", f"{name}: breakaway friction {d.static_friction:g} {load} is below "
                               f"Coulomb friction {d.friction:g} {load} and is raised to it"))
    if d.slides and not 1e-4 <= (d.gearbox.travel_per_rev or 0.0) <= 1.0:
        out.append(("warning", f"{name}: {d.gearbox.travel_per_rev:g} m of travel per turn is "
                               "unusual; travel_per_rev is in metres (a 5 mm lead is 0.005)"))
    if (d.gearbox.thermal_expansion or 0.0) > 1e-3:
        out.append(("warning", f"{name}: a thermal expansion of {d.gearbox.thermal_expansion:g} "
                               "per K is unusual; steel is 0.0000117"))
    if d.slides and d.bearing_friction_arm > 1.0:
        out.append(("warning", f"{name}: a guide friction coefficient of "
                               f"{d.bearing_friction_arm:g} is unusual"))
    if m.supply_voltage is not None and (m.torque_constant is None
                                         or m.winding_resistance is None):
        out.append(("warning", f"{name}: supply voltage needs the torque constant and the "
                               "winding resistance; without both it is ignored"))
    if m.thermal_resistance is not None and not m.electrical:
        out.append(("warning", f"{name}: thermal resistance needs the torque constant and the "
                               "winding resistance (copper loss); it is ignored"))
    r1, tw = m.winding_housing_resistance, m.winding_time_constant
    if m.thermal_resistance is None and (m.thermal_time_constant or r1 or tw):
        out.append(("warning", f"{name}: the thermal time constants need the thermal resistance "
                               "from winding to surroundings; they are ignored"))
    elif (r1 is None) != (tw is None):
        out.append(("warning", f"{name}: the winding warms up on its own only with both its "
                               "thermal resistance to the housing and its time constant; motor "
                               "and winding are taken as one body"))
    elif r1 is not None and m.thermal_resistance is not None and r1 >= m.thermal_resistance:
        out.append(("error", f"{name}: the thermal resistance from winding to housing must be "
                             "smaller than the one from winding to surroundings, which "
                             "contains it"))
    if m.winding_inductance is not None and not stepper:
        out.append(("info", f"{name}: winding inductance is used for steppers only; a servo's "
                            "current loop is taken as ideal"))
    if m.winding_inductance is not None and stepper and m.winding_resistance is None:
        out.append(("warning", f"{name}: winding inductance needs the winding resistance; "
                               "it is ignored"))
    if stepper and (c.feedback == "output" or c.encoder_counts is not None):
        out.append(("info", f"{name}: an open-loop stepper uses no encoder; the feedback and "
                            "encoder settings are ignored"))
    if not stepper and c.detent_torque > 0:
        out.append(("info", f"{name}: detent torque applies to steppers only; it is ignored"))
    if c.feedback == "output" and not stepper and c.encoder_counts is None:
        out.append(("info", f"{name}: output encoder with ideal resolution (no encoder_counts)"))
    return out


def tolerance_review(model: MechanicalModel) -> dict[str, Any]:
    spec = model.spec
    rows = []
    for t in spec.tolerances:
        mean, std = D.mean_std(t.distribution)
        cap = capability(t)
        rows.append({
            "id": t.id, "design_value": design_value(t), "lower_limit": t.lower_limit,
            "upper_limit": t.upper_limit, "mean": mean, "std": std,
            "fraction_out_of_spec": D.fraction_outside(t.distribution, t.lower_limit,
                                                       t.upper_limit),
            "curve": D.density_curve(t.distribution),
            "capability": cap.to_dict() if cap else None,
        })
    return {"review": rows, "findings": review_tolerances(spec),
            "fits": [fit_range(f, spec) for f in spec.fits]}


def generate_variants(model: MechanicalModel, method: SamplingMethod, samples: int,
                      seed: int) -> dict[str, Any]:
    if samples > 500:
        raise ModelError("at most 500 variants can be generated interactively; use an "
                         "experiment for larger sets")
    space = VariableSpace.from_model(model.spec)
    design = space.design(method, samples, seed)
    out = []
    for i, row in enumerate(design.values):
        v = model.variant(dict(zip(design.names, row.tolist(), strict=True)))
        out.append({"id": f"V{i + 1:04d}", **v.to_dict()})
    nominal = model.nominal_variant().to_dict()
    return {"method": design.method, "seed": seed, "note": design.note, "nominal": nominal,
            "variants": out}


def deviations(model: MechanicalModel, values: dict[str, float]) -> list[dict[str, Any]]:
    """Every dimension of one assembly that is not at its design value, the furthest out first."""
    actuals, nominal = model.variant(values).values, model.nominal_variant().values
    out = []
    for t in model.spec.tolerances:
        actual, base = actuals[t.id], nominal[t.id]
        if abs(actual - base) > 0:
            span = (t.upper - t.lower) or 1.0
            out.append({
                "tolerance": t.id, "component": t.component, "feature": t.feature,
                "parameter": t.parameter, "unit": t.unit, "nominal": base, "actual": actual,
                "deviation": actual - base, "zone_fraction": (actual - t.lower_limit) / span,
                "in_spec": t.lower_limit - 1e-12 <= actual <= t.upper_limit + 1e-12})
    return sorted(out, key=lambda d: -abs(d["zone_fraction"] - 0.5))


def variant_detail(model: MechanicalModel, values: dict[str, float]) -> dict[str, Any]:
    """One manufactured variant: derived quantities plus its real geometry where available."""
    variant = model.variant(values)
    nominal = model.nominal_variant()
    geometry = None
    if model.spec.source.kind == "reference_design":
        from motionproof.reference.nema17_arm import measure_variant_geometry

        try:
            geometry = measure_variant_geometry(variant.values)
        except Exception as exc:  # OpenCascade has error types of its own
            raise ModelError(f"the parts cannot be built with these dimensions: {exc}") from exc
    elif model.inventory.get("format") == "step" and geometry_effects(model.spec):
        geometry = as_made(model, values)
    return {"variant": variant.to_dict(), "nominal": nominal.to_dict(),
            "deviations": deviations(model, values),
            "geometry": geometry,
            "levels_note": "A = regenerated parametric geometry measured with OpenCascade; "
                           "B = real features of the imported solids, changed and measured; "
                           "C = reduced-order relation (geometry not regenerated)"}


# which characteristic a tolerance has when it acts on a drive parameter; the rest are "other"
_CHARACTERISTIC = {
    "backlash": "backlash", "stiffness": "stiffness", "friction": "friction",
    "static_friction": "friction", "efficiency": "efficiency", "torque_scale": "torque_scale",
    "lead_error": "lead", "tilt_x": "angular_misalignment", "tilt_y": "angular_misalignment",
    "offset_x": "offset", "offset_y": "offset", "offset_z": "offset",
    "radial_play": "radial_clearance"}
_DEVIATIONS = {"tilt_x", "tilt_y", "offset_x", "offset_y", "offset_z", "zero_offset", "radial_play"}


class JointTolerances(BaseModel):
    """One tolerance of the same size on the same drive parameter of several joints."""

    model_config = ConfigDict(extra="forbid")
    joints: list[str] = Field(min_length=1)
    target: EffectTarget
    nominal: float
    lower: float = Field(description="lower deviation from nominal (signed)")
    upper: float = Field(description="upper deviation from nominal (signed)")
    unit: str
    distribution: Literal["uniform", "normal"] = Field(
        "uniform", description="uniform between the limits, or normal with the limits at 3 sigma")
    source: str = Field(min_length=1)
    confidence: Confidence


def add_joint_tolerances(store: Store, model_id: str, want: JointTolerances) -> MechanicalModel:
    """Adds ``<joint>_<parameter>`` for every joint: a tolerance and its effect on the drive. All of
    them or, when one is refused, none."""
    if not want.lower < want.upper:
        raise ModelError("the upper deviation has to lie above the lower one")
    with _editing(store, model_id):
        model = load_model(store, model_id)
        missing = [j for j in want.joints if j not in model.spec.drives]
        if missing:
            raise ModelError(f"no drive on {', '.join(missing)}: a tolerance can only act on the "
                             "drive of a joint that has one")
        m, parts = model.mj_model, model.inventory.get("components", [])
        low, high = want.nominal + want.lower, want.nominal + want.upper
        spread = {"type": "uniform", "low": low, "high": high} if want.distribution == "uniform" \
            else {"type": "normal", "mean": (low + high) / 2, "std": (high - low) / 6}
        added, effects = [], []
        for joint in dict.fromkeys(want.joints):
            tid = f"{joint}_{want.target}"
            if any(t.id == tid for t in model.spec.tolerances):
                raise ModelError(f"tolerance {tid!r} already exists")
            body = "" if m is None else str(m.body(int(m.joint(joint).bodyid[0])).name)
            part = next((c for c in parts if c["body"] == body), parts[0] if parts else {})
            added.append({
                "id": tid, "component": part.get("id", joint),
                "parameter": want.target.replace("_", " "),
                "characteristic": _CHARACTERISTIC.get(want.target, "other"),
                "category": "mechanical", "nominal": want.nominal, "lower": want.lower,
                "upper": want.upper, "unit": want.unit, "distribution": spread,
                "source": want.source, "confidence": want.confidence.value})
            effects.append({"tolerance": tid, "joint": joint, "target": want.target,
                            "mode": "add" if want.target in _DEVIATIONS else "set"})
        raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
        raw["tolerances"] = [*raw.get("tolerances", []), *added]
        raw["effects"] = [*raw.get("effects", []), *effects]
        # a unit that does not suit the parameter shows here, before anything is stored
        MechanicalModel.from_dict(raw, model.directory).nominal_variant()
        return save_spec(store, model_id, raw)


def edit_spec(store: Store, model_id: str, mutate: Any) -> MechanicalModel:
    with _editing(store, model_id):
        model = load_model(store, model_id)
        raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
        mutate(raw)
        MechanicalModelSpec.model_validate(raw)
        return save_spec(store, model_id, raw)
