"""As-manufactured solids of an imported STEP assembly (Level B).

``regenerate`` applies one variant's tolerance values to the real solids of the parts and
measures the result: the features, the fits between them, and what changed in volume, mass and
centre of mass. A feature that cannot be changed is reported with the reason; it never passes
silently as nominal.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cadquery as cq
import numpy as np

from motionproof.cad.features import solids_of
from motionproof.cad.importers import stored_name
from motionproof.cad.modify import (
    Arr,
    ModifyError,
    change_cylinder,
    mass_moments,
    measure_cylinder,
    volume,
)
from motionproof.core.transforms import axis_frame, quat_to_matrix
from motionproof.manufacturing.features import CylinderState, feature_states, geometry_effects

if TYPE_CHECKING:
    from motionproof.model import MechanicalModel

BREP_DIR = "brep"


class GeometryUnavailable(ValueError):
    """The model has no solids that tolerances could change."""


def is_step_import(model: MechanicalModel) -> bool:
    return model.inventory.get("format") == "step"


def write_brep(solid: cq.Shape, geometry_dir: Path, component: str) -> None:
    """Keep the exact solid of one part, so later work need not read the whole assembly."""
    path = geometry_dir / BREP_DIR / f"{component}.brep"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    solid.exportBin(str(part))
    part.replace(path)


def load_solids(model: MechanicalModel, components: Iterable[str]) -> dict[str, cq.Shape]:
    """The exact solids of the given parts of a STEP import."""
    if not is_step_import(model):
        raise GeometryUnavailable("only parts imported from STEP have solids that can be changed; "
                                  "meshes and MJCF or URDF models do not")
    wanted = list(dict.fromkeys(components))
    known = {c["id"]: c for c in model.inventory.get("components", [])}
    unknown = [c for c in wanted if c not in known]
    if unknown:
        raise GeometryUnavailable(f"the import has no component {unknown[0]!r}")
    folder = model.geometry_dir / BREP_DIR
    if any(not (folder / f"{c}.brep").is_file() for c in wanted):
        original = model.directory / "original" / stored_name(str(model.inventory["source_file"]))
        if not original.is_file():
            raise GeometryUnavailable(f"the original file {original.name} is missing from the "
                                      "model, so its solids cannot be rebuilt")
        solids = solids_of(cq.importers.importStep(str(original)))
        for i, solid in enumerate(solids):  # numbered as the import numbered them
            write_brep(solid, model.geometry_dir, f"solid_{i + 1:03d}")
    out: dict[str, cq.Shape] = {}
    for c in wanted:
        solid = cq.Shape.importBin(str(folder / f"{c}.brep")).Solids()[0]
        stated = known[c].get("volume_mm3")
        if stated and abs(volume(solid) / stated - 1.0) > 1e-3:
            raise GeometryUnavailable(f"the stored solid of {c!r} does not match the import; "
                                      "import the file again")
        out[c] = solid
    return out


@dataclass
class AsMade:
    solids: dict[str, cq.Shape]   # only the parts that changed
    report: dict[str, Any]


def _components_xy(vector: Any, axis: Arr) -> list[float]:
    e1, e2 = axis_frame(axis)
    v = np.asarray(vector, dtype=float)
    return [float(v @ e1), float(v @ e2)]


def _state_numbers(diameter: float, offset: Any, rotation: Any, axis: Arr) -> dict[str, Any]:
    return {"diameter_mm": diameter, "offset_mm": _components_xy(offset, axis),
            "tilt_rad": _components_xy(rotation, axis)}


def _axis_line(measured: dict[str, Any], placement: tuple[Arr, Arr]) -> tuple[Arr, Arr]:
    r, t = placement
    return (r @ np.asarray(measured["axis_point_mm"]) + t,
            r @ np.asarray(measured["axis_direction"]))


def _distance_between(a: tuple[Arr, Arr], b: tuple[Arr, Arr], z0: float, z1: float, axis: Arr
                      ) -> float:
    """Largest sideways distance of two nearly parallel lines between two axial positions."""
    def at(line: tuple[Arr, Arr], z: float) -> Arr:
        p, d = line
        return np.asarray(p + d * (z - float(p @ axis)) / float(d @ axis))
    return max(float(np.linalg.norm(at(a, z) - at(b, z))) for z in (z0, z1))


def _placements(model: MechanicalModel, values: dict[str, float]) -> dict[str, tuple[Arr, Arr]]:
    """Where each body sits in the assembled variant (joints at zero), in mm."""
    if model.mj_model is None:
        return {}
    bodies = model.body_poses(None, values)["bodies"]
    return {k: (quat_to_matrix(b["quat"]), np.asarray(b["pos"]) * 1e3)
            for k, b in bodies.items()}


def regenerate(model: MechanicalModel, values: dict[str, float] | None = None,
               magnify: float = 1.0) -> AsMade:
    """Apply a variant to the solids. Missing values are taken at their design value.

    ``magnify`` multiplies every deviation, which makes a change of a few micrometres visible.
    Magnified solids are for display: their numbers are labelled with the factor.
    """
    spec = model.spec
    if not geometry_effects(spec):
        raise GeometryUnavailable("no tolerance changes a feature of a part: link a tolerance to "
                                  "a feature with a detected cylinder")
    if not (math.isfinite(magnify) and magnify > 0):
        raise ValueError("magnify must be a positive number")
    from motionproof.manufacturing.variants import nominal_values

    actual = {**nominal_values(spec), **(values or {})}
    odd = sorted(k for k, v in actual.items() if not math.isfinite(v))
    if odd:
        raise ValueError(f"{odd[0]}: the value must be a finite number")
    states = feature_states(spec, actual)
    features = {f.id: f for f in spec.features}
    parts: dict[str, list[CylinderState]] = {}
    for fid, state in states.items():
        parts.setdefault(features[fid].component, []).append(
            state if magnify == 1.0 else state.magnified(magnify))
    nominal = load_solids(model, parts)
    known = {c["id"]: c for c in model.inventory.get("components", [])}

    solids: dict[str, cq.Shape] = {}
    rows: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    measured: dict[str, dict[str, Any]] = {}
    for component, changes in parts.items():
        solid = nominal[component]
        applied: list[CylinderState] = []
        reasons: dict[str, str] = {}
        for state in changes:
            try:
                solid, _ = change_cylinder(solid, state)
                applied.append(state)
            except ModifyError as exc:
                reasons[state.feature] = str(exc).removeprefix(f"{state.feature}: ")
        for state in changes:
            # measured on the finished part, after every other change to it
            m = measure_cylinder(solid, state) if state in applied else None
            if m is None and state in applied:
                reasons[state.feature] = "a later change to the same part removed it"
            if m is not None:
                measured[state.feature] = m
            rows.append({
                "feature": state.feature, "component": component, "applied": m is not None,
                "changed": state.is_change, "reason": reasons.get(state.feature),
                "nominal_diameter_mm": 2 * state.radius,
                "requested": _state_numbers(2 * state.new_radius, state.offset, state.rotation,
                                            state.axis),
                "measured": None if m is None else _state_numbers(
                    m["diameter_mm"], m["offset_mm"], m["rotation_rad"], state.axis)})
        if any(s.is_change for s in applied):
            solids[component] = solid
            v0, c0, _ = mass_moments(nominal[component])
            v1, c1, _ = mass_moments(solid)
            info = known[component]
            density = info.get("density_kg_m3")
            fill = info.get("fill", 1.0)
            changed.append({
                "component": component, "name": info.get("name", component),
                "volume_change_mm3": v1 - v0,
                "mass_change_kg": None if density is None else (v1 - v0) * density * fill * 1e-9,
                "com_shift_mm": float(np.linalg.norm(c1 - c0))})

    fits = _measured_fits(model, actual, states, measured) if magnify == 1.0 else []
    return AsMade(solids, {
        "level": "B", "magnify": magnify, "features": rows, "changed_components": changed,
        "fits": fits, "not_applied": [r["feature"] for r in rows if not r["applied"]],
        "note": "cylindrical features of the imported solids were resized and moved, then "
                "measured on the result"
                + ("" if magnify == 1.0 else f"; deviations are drawn {magnify:g} times larger")})


def _measured_fits(model: MechanicalModel, values: dict[str, float],
                   states: dict[str, CylinderState], measured: dict[str, dict[str, Any]]
                   ) -> list[dict[str, Any]]:
    """Clearance and smallest gap of every fit, from the axes measured on the solids."""
    spec = model.spec
    owner = {t.id: t.feature for t in spec.tolerances}
    features = {f.id: f for f in spec.features}
    body = {c["id"]: c.get("body", "world") for c in model.inventory.get("components", [])}
    places = _placements(model, values)
    still = (np.eye(3), np.zeros(3))
    out = []
    for fit in spec.fits:
        sf, bf = owner[fit.shaft], owner[fit.bore]
        if sf not in measured or bf not in measured:
            continue
        s, b = states[str(sf)], states[str(bf)]
        axis = b.axis
        lines = [_axis_line(measured[str(f)], places.get(body.get(features[str(f)].component,
                                                                 "world"), still))
                 for f in (sf, bf)]
        lo = max(float(x.centre @ axis) - x.length / 2 for x in (s, b))
        hi = min(float(x.centre @ axis) + x.length / 2 for x in (s, b))
        clearance = measured[str(bf)]["diameter_mm"] - measured[str(sf)]["diameter_mm"]
        row: dict[str, Any] = {"fit": fit.id, "shaft_mm": measured[str(sf)]["diameter_mm"],
                               "bore_mm": measured[str(bf)]["diameter_mm"],
                               "clearance_mm": clearance, "engaged_mm": max(hi - lo, 0.0)}
        if hi > lo:
            apart = _distance_between(lines[0], lines[1], lo, hi, axis)
            row |= {"axis_distance_mm": apart, "gap_mm": clearance / 2 - apart}
        out.append(row)
    return out


def export_parts(made: AsMade, directory: Path, step: bool = True, tolerance: float = 0.02
                 ) -> list[Path]:
    """Write every changed part as STL (for the viewer) and STEP (for other CAD tools)."""
    directory.mkdir(parents=True, exist_ok=True)
    files = []
    for component, solid in made.solids.items():
        stl = directory / f"{component}.stl"
        solid.exportStl(str(stl), tolerance, 0.2)
        files.append(stl)
        if step:
            path = directory / f"{component}.step"
            solid.exportStep(str(path))
            files.append(path)
    return files
