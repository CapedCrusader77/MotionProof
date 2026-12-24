"""Where the cylindrical features of a part really are, and what that does to a joint (Level B).

Pure geometry on feature axes, without the CAD kernel, so every scenario of an experiment can
use it. The same ``CylinderState`` tells ``motionproof.cad.modify`` how to change the solid;
tests check that the axis measured on the changed solid is the one used here.

Lengths are millimetres and angles radians, in the coordinates of the component.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from motionproof.core.schema import Feature, GeometryEffect, JointAxis, MechanicalModelSpec
from motionproof.core.transforms import axis_angle_matrix, axis_frame, normalize
from motionproof.core.units import ANGLE_TO_RAD, angle_factor, length_factor

Arr = NDArray[np.float64]

MIN_CHANGE = 1e-7     # mm: the CAD kernel's point tolerance; smaller changes are no change
COAXIAL_MM = 0.02     # features that carry one joint must share an axis on the drawing
COAXIAL_RAD = 1e-3
MIN_SPAN = 1.0        # mm between feature centres before two of them define a direction


@dataclass(frozen=True)
class CylinderState:
    """The actual state of one cylindrical feature next to its nominal one."""

    feature: str
    centre: Arr      # nominal axis point at mid-length
    axis: Arr        # nominal unit direction
    radius: float
    length: float
    new_radius: float
    offset: Arr      # displacement of the axis at mid-length, perpendicular to the axis
    rotation: Arr    # rotation vector of the axis about its mid-length point

    @property
    def new_centre(self) -> Arr:
        return self.centre + self.offset

    @property
    def new_axis(self) -> Arr:
        return rotation_matrix(self.rotation) @ self.axis

    @property
    def concentric(self) -> bool:
        """True when only the diameter changes."""
        return float(np.linalg.norm(self.offset)) < MIN_CHANGE and \
            float(np.linalg.norm(self.rotation)) * self.length / 2 < MIN_CHANGE

    def reach(self, beyond: float = 0.0) -> float:
        """Largest distance the surface moves, up to ``beyond`` past the ends of the feature."""
        return abs(self.new_radius - self.radius) + float(np.linalg.norm(self.offset)) \
            + float(np.linalg.norm(self.rotation)) * (self.length / 2 + beyond)

    @property
    def is_change(self) -> bool:
        return self.reach() >= MIN_CHANGE

    def magnified(self, factor: float) -> CylinderState:
        """The same deviations made ``factor`` times larger (for display only)."""
        return CylinderState(self.feature, self.centre, self.axis, self.radius, self.length,
                             self.radius + factor * (self.new_radius - self.radius),
                             factor * self.offset, factor * self.rotation)


@dataclass(frozen=True)
class AxisMotion:
    """How an axis moved: rotated about ``point``, then shifted by ``offset`` (mm, rad)."""

    point: Arr
    offset: Arr
    rotation: Arr


@dataclass
class AxisShift:
    """Displacement of a joint axis from the features that carry it (metres, radians).

    ``seat`` is the motion of the axis in the parent's frame; ``journal`` the motion of the
    axis in the moving part's own frame. Each is (point, offset, rotation vector).
    """

    seat: tuple[Arr, Arr, Arr] | None = None
    journal: tuple[Arr, Arr, Arr] | None = None

    def size(self) -> tuple[float, float]:
        """(largest offset in m, largest tilt in rad) when both sides add up."""
        sides = [s for s in (self.seat, self.journal) if s is not None]
        return (float(sum(np.linalg.norm(s[1]) for s in sides)),
                float(sum(np.linalg.norm(s[2]) for s in sides)))

    def to_dict(self) -> dict[str, Any]:
        def side(s: tuple[Arr, Arr, Arr] | None) -> dict[str, Any] | None:
            return None if s is None else {
                "point": s[0].tolist(), "offset": s[1].tolist(), "rotation": s[2].tolist()}

        offset, tilt = self.size()
        return {"seat": side(self.seat), "journal": side(self.journal), "offset": offset,
                "tilt": tilt}


def rotation_matrix(rotation: Arr) -> Arr:
    angle = float(np.linalg.norm(rotation))
    if angle == 0.0:
        return np.eye(3)
    return np.asarray(axis_angle_matrix(rotation / angle, angle))


def nominal_cylinder(f: Feature) -> tuple[Arr, Arr, float, float]:
    """(centre at mid-length, unit axis, radius, length) of a registered cylinder."""
    g = f.geometry
    if g.kind != "cylinder" or g.point is None or g.direction is None or not g.radius \
            or not g.length:
        raise ValueError(f"feature {f.id!r} has no cylinder on the geometry; pick a detected "
                         "cylinder for it under Features and datums")
    axis = normalize(g.direction)
    return np.asarray(g.point, dtype=float) + axis * g.length / 2, axis, g.radius, g.length


def has_cylinder(f: Feature) -> bool:
    try:
        nominal_cylinder(f)
    except ValueError:
        return False
    return True


def geometry_effects(spec: MechanicalModelSpec) -> list[GeometryEffect]:
    """The tolerances that change a solid: those listed, plus every diameter tolerance on a
    feature with a registered cylinder, whose meaning needs no further statement."""
    out = list(spec.geometry_effects)
    listed = {e.tolerance for e in out}
    sized = {e.feature for e in out if e.parameter == "diameter"}
    features = {f.id: f for f in spec.features}
    for t in spec.tolerances:
        if t.characteristic != "diameter" or t.feature is None or t.id in listed \
                or t.feature in sized or not has_cylinder(features[t.feature]):
            continue
        out.append(GeometryEffect(tolerance=t.id, feature=t.feature, parameter="diameter"))
        sized.add(t.feature)
    return out


def _angle(value: float, unit: str, length: float) -> float:
    """A tilt in rad. A length is the deviation over the feature's own length."""
    if unit.strip().lower() in ANGLE_TO_RAD:
        return value * angle_factor(unit)
    return float(np.arctan2(value * length_factor(unit) * 1e3, length))


def feature_states(spec: MechanicalModelSpec, values: dict[str, float]
                   ) -> dict[str, CylinderState]:
    """Actual state of every feature that a tolerance changes."""
    features = {f.id: f for f in spec.features}
    grouped: dict[str, list[GeometryEffect]] = {}
    for e in geometry_effects(spec):
        grouped.setdefault(e.feature, []).append(e)
    out = {}
    for fid, effects in grouped.items():
        centre, axis, radius, length = nominal_cylinder(features[fid])
        e1, e2 = axis_frame(axis)
        new_radius, offset, rotation = radius, np.zeros(3), np.zeros(3)
        for e in effects:
            t = spec.tolerance(e.tolerance)
            if e.parameter == "diameter":
                new_radius = values[t.id] * length_factor(t.unit) * 1e3 / 2
                continue
            direction = e1 if e.parameter.endswith("_x") else e2
            deviation = values[t.id] - t.nominal
            if e.parameter.startswith("offset"):
                offset = offset + direction * deviation * length_factor(t.unit) * 1e3
            else:
                rotation = rotation + direction * _angle(deviation, t.unit, length)
        out[fid] = CylinderState(fid, centre, axis, radius, length, new_radius, offset, rotation)
    return out


def _nominal_state(f: Feature) -> CylinderState:
    centre, axis, radius, length = nominal_cylinder(f)
    return CylinderState(f.id, centre, axis, radius, length, radius, np.zeros(3), np.zeros(3))


def carried_axis(states: Iterable[CylinderState]) -> AxisMotion:
    """Motion of the axis carried by one or more coaxial features.

    One feature carries its own axis. Two or more act like bearings: the axis is the best line
    through their actual centres, whatever the tilt of each seat.
    """
    items = list(states)
    if len(items) == 1:
        s = items[0]
        return AxisMotion(s.centre, s.offset, s.rotation)
    axis = items[0].axis
    centres = np.array([s.centre for s in items])
    moved = np.array([s.offset for s in items])
    middle = centres.mean(axis=0)
    along = (centres - middle) @ axis
    slope = along @ moved / float(along @ along)
    size = float(np.linalg.norm(slope))
    rotation = np.zeros(3) if size == 0 else \
        np.cross(axis, slope) / size * float(np.arctan(size))
    return AxisMotion(middle, moved.mean(axis=0), rotation)


def axis_problems(features: list[Feature], what: str) -> list[str]:
    """Why these features cannot carry one joint axis (empty when they can)."""
    out = []
    lines = []
    for f in features:
        try:
            centre, axis, _, _ = nominal_cylinder(f)
        except ValueError as exc:
            out.append(str(exc))
            continue
        lines.append((f.id, centre, axis))
    if out or not lines:
        return out
    _, c0, a0 = lines[0]
    for fid, c, a in lines[1:]:
        d = c - c0
        off = float(np.linalg.norm(d - a0 * float(d @ a0)))
        angle = float(np.linalg.norm(np.cross(a, a0)))
        if off > COAXIAL_MM or angle > COAXIAL_RAD:
            out.append(f"{what}: {fid!r} is {off:.3g} mm and {np.degrees(angle):.3g} degrees off "
                       f"the axis of {lines[0][0]!r}; features that carry one joint must share "
                       "an axis on the drawing")
    return out


def _span_problem(features: list[Feature], what: str) -> str | None:
    if len(features) < 2:
        return None
    along = [float(nominal_cylinder(f)[0] @ nominal_cylinder(features[0])[1]) for f in features]
    if max(along) - min(along) >= MIN_SPAN:
        return None
    return (f"{what}: the features sit at the same place along the axis, so together they do not "
            "define a direction; use one of them")


def joint_axis_problems(spec: MechanicalModelSpec, ja: JointAxis) -> list[str]:
    features = {f.id: f for f in spec.features}
    seats, journals = ([features[i] for i in ids] for ids in (ja.seats, ja.journals))
    problems = axis_problems([*seats, *journals], f"joint {ja.joint!r}")
    if not problems:
        for side, name in ((seats, "seats"), (journals, "journals")):
            p = _span_problem(side, f"joint {ja.joint!r}, {name}")
            if p:
                problems.append(p)
    return problems


def _side_states(spec: MechanicalModelSpec, states: dict[str, CylinderState], ids: list[str]
                 ) -> list[CylinderState]:
    if all(i in states for i in ids):
        return [states[i] for i in ids]
    features = {f.id: f for f in spec.features}
    return [states.get(i) or _nominal_state(features[i]) for i in ids]


def joint_shifts(spec: MechanicalModelSpec, states: dict[str, CylinderState]
                 ) -> dict[str, AxisShift]:
    """Displacement of every joint axis that is carried by registered features."""
    def side(ids: list[str]) -> tuple[Arr, Arr, Arr] | None:
        if not ids:
            return None
        m = carried_axis(_side_states(spec, states, ids))
        return m.point * 1e-3, m.offset * 1e-3, m.rotation

    return {ja.joint: AxisShift(side(ja.seats), side(ja.journals)) for ja in spec.joint_axes}


@dataclass(frozen=True)
class RunningGap:
    """Room left for a journal to move in its seat, once both are where they really are (mm)."""

    fit: str
    joint: str
    clearance: float      # diametral, from the actual diameters
    misalignment: float   # largest distance between the two axes over the engaged length
    engaged: float        # engaged length

    @property
    def gap(self) -> float:
        """Smallest radial gap (of a joint that turns: during a full turn); negative: it binds."""
        return self.clearance / 2 - self.misalignment

    def to_dict(self) -> dict[str, Any]:
        return {"fit": self.fit, "joint": self.joint, "clearance_mm": self.clearance,
                "misalignment_mm": self.misalignment, "engaged_mm": self.engaged,
                "gap_mm": self.gap}


def _lateral(centre: Arr, offset: Arr, rotation: Arr, axis: Arr, z: float) -> Arr:
    """Sideways displacement of a moved axis from its nominal line, at axial position z."""
    direction = rotation_matrix(rotation) @ axis
    slope = direction / float(direction @ axis) - axis
    return np.asarray(offset + slope * (z - float(centre @ axis)))


def running_gaps(spec: MechanicalModelSpec, states: dict[str, CylinderState],
                 clearances: dict[str, float]) -> list[RunningGap]:
    """Whether each journal can still turn in its seat, given diametral clearances in mm.

    A seat that is off the common axis of all seats takes up part of the clearance, and so does
    a journal that is off the common axis of all journals. The journal's share turns with the
    joint, so over a full turn the two add up; on a joint that slides both keep their direction
    and only their difference counts. Only fits that put a journal directly into a seat are
    considered; rolling bearings in between accept some misalignment.
    """
    out = []
    owner = {t.id: t.feature for t in spec.tolerances}
    for ja in spec.joint_axes:
        if not ja.seats or not ja.journals:
            continue
        sides = [_side_states(spec, states, ids) for ids in (ja.seats, ja.journals)]
        axis = sides[0][0].axis
        lines = [carried_axis(side) for side in sides]
        by_id = [{s.feature: s for s in side} for side in sides]
        for fit in spec.fits:
            pair = (owner[fit.bore], owner[fit.shaft])
            if pair[0] in by_id[1] and pair[1] in by_id[0]:
                pair = (pair[1], pair[0])   # the shaft is fixed and the bore turns on it
            if fit.id not in clearances or pair[0] not in by_id[0] or pair[1] not in by_id[1]:
                continue
            two = (by_id[0][str(pair[0])], by_id[1][str(pair[1])])
            lo = max(float(s.centre @ axis) - s.length / 2 for s in two)
            hi = min(float(s.centre @ axis) + s.length / 2 for s in two)
            if hi <= lo:
                continue
            slides = spec.slides(ja.joint)
            worst = 0.0
            for z in (lo, hi):
                off = [_lateral(s.centre, s.offset, s.rotation, axis, z)
                       - _lateral(m.point, m.offset, m.rotation, axis, z)
                       for s, m in zip(two, lines, strict=True)]
                worst = max(worst, float(np.linalg.norm(off[0] - off[1])) if slides else
                            sum(float(np.linalg.norm(o)) for o in off))
            out.append(RunningGap(fit.id, ja.joint, clearances[fit.id], worst, hi - lo))
    return out
