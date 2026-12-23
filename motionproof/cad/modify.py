"""Change cylindrical features of an existing solid (Level B: imported CAD).

STEP carries no feature history, so a bore or a journal of an imported part cannot be given a
new size by replaying the model. The skin of the feature is replaced instead, on the B-rep:

* material is added by growing the feature's own faces into the empty side, so keyways, flats
  and cross holes stay open;
* material is removed with the exact new cylinder, over the length of the feature.

A larger shaft needs only the first step and a larger bore only the second. A moved or tilted
axis needs both: the skin is grown past the new surface everywhere and then cut back to it. The
old and the new surface therefore never meet in one boolean operation. Two cylinders a few
micrometres apart are nearly tangent, and that is where boolean operations break down.

Where a chamfer or a rounded edge borders the feature, the cut runs on until that surface has
fallen clear of the new one. Otherwise a ridge of the old diameter would stay behind and spoil
the fit.

Nothing is trusted because OpenCascade returned it. Every result is measured again and compared
with what was asked for (axis, radius, area, change of volume); a mismatch raises ``ModifyError``.

Lengths are millimetres and angles radians, in the coordinates of the solid.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import cadquery as cq
import numpy as np
from numpy.typing import NDArray
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Cylinder
from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape

from motionproof.core.transforms import normalize
from motionproof.manufacturing.features import CylinderState

Arr = NDArray[np.float64]

AXIS_TOL = 1e-3      # mm: how far a face's axis may be from the registered feature axis
ANGLE_TOL = 1e-4     # rad
MEASURE_TOL = 1e-5   # mm: requested against measured, on the exact surfaces of the result


class ModifyError(ValueError):
    """A feature could not be changed, or the result did not measure as requested."""


class UnsupportedShape(ModifyError):
    """The surroundings of the feature rule the change out; trying again would not help."""


@dataclass(frozen=True)
class _Patch:
    """One cylindrical face: r0, its parametric extent and which side the material is on."""

    face: cq.Face
    origin: Arr
    x: Arr
    y: Arr
    z: Arr
    r: float
    u0: float
    u1: float
    v0: float
    v1: float
    external: bool

    @property
    def full(self) -> bool:
        return self.u1 - self.u0 > 2 * math.pi - 1e-6

    @property
    def rectangular(self) -> bool:
        """True when nothing cuts into the face: it is the whole sector it spans."""
        whole = self.r * (self.u1 - self.u0) * (self.v1 - self.v0)
        return abs(self.face.Area() - whole) <= 1e-6 * whole


def _patch(face: cq.Face) -> _Patch | None:
    surf = BRepAdaptor_Surface(face.wrapped)
    if surf.GetType() != GeomAbs_Cylinder:
        return None
    cyl = surf.Cylinder()
    pos = cyl.Position()
    loc, xd, yd, zd = pos.Location(), pos.XDirection(), pos.YDirection(), pos.Direction()
    o = np.array([loc.X(), loc.Y(), loc.Z()])
    x, y, z = (np.array([d.X(), d.Y(), d.Z()]) for d in (xd, yd, zd))
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    um, vm = (u0 + u1) / 2, (v0 + v1) / 2
    radial = math.cos(um) * x + math.sin(um) * y
    n = face.normalAt(cq.Vector(*(o + cyl.Radius() * radial + vm * z)))
    return _Patch(face, o, x, y, z, float(cyl.Radius()), u0, u1, v0, v1,
                  bool(np.array([n.x, n.y, n.z]) @ radial > 0))


def find_patches(solid: cq.Shape, centre: Arr, axis: Arr, radius: float, length: float,
                 tol: float = AXIS_TOL, radius_tol: float = 1e-4) -> list[_Patch]:
    """The faces of ``solid`` that belong to a cylindrical feature, found by geometry."""
    out = []
    a = normalize(np.asarray(axis, dtype=float))
    c = np.asarray(centre, dtype=float)
    for face in solid.Faces():
        p = _patch(face)
        if p is None or abs(p.r - radius) > radius_tol \
                or float(np.linalg.norm(np.cross(p.z, a))) > ANGLE_TOL:
            continue
        d = p.origin - c
        if float(np.linalg.norm(d - a * float(d @ a))) > tol:
            continue
        ends = [float((p.origin + v * p.z - c) @ a) for v in (p.v0, p.v1)]
        overlap = min(max(ends), length / 2) - max(min(ends), -length / 2)
        if overlap > 1e-3 * length:
            out.append(p)
    return out


# --------------------------------------------------------------------------- tool solids


def _sector(p: _Patch, r_in: float, r_out: float, v0: float, v1: float,
            full: bool = False) -> cq.Shape:
    """The solid between two radii about the patch's axis, over the patch's own angular range
    or all the way round. ``r_in = 0`` gives a solid cylinder or wedge."""
    if (full or p.full) and r_in <= 0:
        start = p.origin + v0 * p.z
        return cq.Solid.makeCylinder(r_out, v1 - v0, cq.Vector(*start), cq.Vector(*p.z))
    e = math.cos(p.u0) * p.x + math.sin(p.u0) * p.y
    poly = BRepBuilderAPI_MakePolygon()
    for r, v in ((r_in, v0), (r_out, v0), (r_out, v1), (r_in, v1)):
        poly.Add(gp_Pnt(*(float(c) for c in p.origin + r * e + v * p.z)))
    poly.Close()
    sign = 1.0 if float(np.cross(p.x, p.y) @ p.z) > 0 else -1.0
    ax = gp_Ax1(gp_Pnt(*(float(c) for c in p.origin)),
                gp_Dir(*(float(c) for c in sign * p.z)))
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()
    if full or p.full:
        return cq.Shape.cast(BRepPrimAPI_MakeRevol(face, ax).Shape())
    return cq.Shape.cast(BRepPrimAPI_MakeRevol(face, ax, p.u1 - p.u0).Shape())


def _grown(p: _Patch, thickness: float) -> cq.Shape:
    """A layer of ``thickness`` on the empty side of the face, with the face's own outline."""
    if p.rectangular:
        r = p.r + thickness if p.external else max(p.r - thickness, 0.0)
        return _sector(p, min(p.r, r), max(p.r, r), p.v0, p.v1)
    # something is cut into the face: grow it along its own normals so the opening stays open
    return p.face.thicken(thickness)


@dataclass(frozen=True)
class _Border:
    """What the faces next to a cylindrical face do beyond its edges."""

    run0: float      # how far to cut past the v0 and v1 ends
    run1: float
    slanted: bool    # a wall rises from an edge that runs neither along nor across the axis
    length: float    # total length of the edges


def _border(solid: cq.Shape, p: _Patch, reach: float) -> _Border:
    """Look past every edge of the face.

    At a shoulder or a flat end the cut stops at the edge. Past a chamfer or a rounded edge the
    old surface is gone but material still stands between it and the new one: the cut runs on
    until the neighbouring surface has fallen ``reach`` below the old one, or to its far end.
    """
    owners = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(solid.wrapped, TopAbs_EDGE, TopAbs_FACE, owners)
    side = 1.0 if p.external else -1.0
    run, slanted, total = [0.0, 0.0], False, 0.0
    for edge in p.face.Edges():
        others = [cq.Face(f) for f in owners.FindFromKey(edge.wrapped)
                  if not f.IsSame(p.face.wrapped)]
        if len(others) != 1:
            continue  # the seam of the cylinder itself
        total += float(edge.Length())
        rel = np.array([list(edge.positionAt(t).toTuple()) for t in np.linspace(0, 1, 9)]
                       ) - p.origin
        v = rel @ p.z
        verts, _ = others[0].tessellate(0.05, 0.3)
        q = np.array([w.toTuple() for w in verts]) - p.origin
        radial = np.linalg.norm(q - np.outer(q @ p.z, p.z), axis=1)
        above = side * (radial - p.r)      # > 0: material rises above the extended surface
        if float(np.ptp(v)) > 1e-6:
            across = rel - np.outer(v, p.z)
            straight = float(np.linalg.norm(np.ptp(across, axis=0))) < 1e-6
            slanted |= not straight and bool((above > 1e-6).any())
            continue
        end = 1 if v[0] > (p.v0 + p.v1) / 2 else 0
        along = (q @ p.z - v[0]) * (1.0 if end else -1.0)
        beyond = along > 1e-6
        if not beyond.any() or (above[beyond] > 1e-6).any():
            continue
        cleared = along[beyond & (above <= -reach)]
        run[end] = max(run[end], float(cleared.min() if len(cleared) else along.max()))
    return _Border(run[0], run[1], slanted, total)


def _is_clear(solid: cq.Shape, p: _Patch, depth: float) -> bool:
    """True when nothing stands on the empty side of the surface, all the way round."""
    gap, trim = 0.05 * depth, 1e-3 * (p.v1 - p.v0)
    lo, hi = (p.r + gap, p.r + depth) if p.external else (max(p.r - depth, 0.0), p.r - gap)
    ring = _sector(p, lo, hi, p.v0 + trim, p.v1 - trim, full=True)
    return volume(solid.intersect(ring)) <= 1e-6 * volume(ring)


# --------------------------------------------------------------------------- the change


def volume(shape: cq.Shape) -> float:
    """Volume in mm^3, integrated adaptively. The kernel's default integration is off by about
    2e-5 of the volume on trimmed faces, more than a tolerance changes."""
    return float(shape.Volume(1e-6))


def mass_moments(shape: cq.Shape) -> tuple[float, Arr, Arr]:
    """(volume in mm^3, centroid in mm, inertia about the centroid for unit density in mm^5)."""
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, g, 1e-6, True)
    c, m = g.CentreOfMass(), g.MatrixOfInertia()
    return (float(g.Mass()), np.array([c.X(), c.Y(), c.Z()]),
            np.array([[m.Value(i, j) for j in (1, 2, 3)] for i in (1, 2, 3)]))


def _solid(shape: cq.Shape, feature: str) -> cq.Shape:
    solids = shape.Solids()
    if len(solids) != 1:
        raise ModifyError(f"{feature}: the change would leave {len(solids)} separate solids")
    return solids[0]


def _cut_tools(solid: cq.Shape, patches: list[_Patch], borders: list[_Border],
               ch: CylinderState, margin: float) -> list[cq.Shape]:
    """Everything on the empty side of the new surface, within ``margin`` of the old one."""
    external = patches[0].external
    long = 2 * ch.length + 2 * max(max(b.run0, b.run1) for b in borders) + 8 * margin
    new = None
    if not ch.concentric:
        axis = ch.new_axis
        new = cq.Solid.makeCylinder(ch.new_radius, 2 * long,
                                    cq.Vector(*(ch.new_centre - long * axis)), cq.Vector(*axis))
    if external:
        r_in = ch.new_radius if new is None else max(ch.radius - margin, 0.0)
        r_out = ch.radius + 2 * margin
    else:
        r_in = max(ch.radius - 2 * margin, 0.0)
        r_out = ch.new_radius if new is None else ch.radius + margin
    regions: list[cq.Shape] = []
    done: set[tuple[float, float]] = set()
    for p, b in zip(patches, borders, strict=True):
        clear = (p.full and p.rectangular) or _is_clear(solid, p, 2 * margin)
        if b.slanted or not (clear or p.rectangular):
            # the cut must keep to the outline of the face itself
            if new is not None:
                raise UnsupportedShape(
                    f"{ch.feature}: the axis cannot be moved, because "
                    + ("a slanted wall rises from the face" if b.slanted else
                       "material stands out of a face that is itself cut into")
                    + "; a change of diameter alone is possible")
            regions.append(p.face.thicken(-abs(ch.new_radius - ch.radius)))
            regions += [_sector(p, r_in, r_out, *ends, full=clear) for run, ends in (
                (b.run0, (p.v0 - b.run0, p.v0)), (b.run1, (p.v1, p.v1 + b.run1))) if run]
            continue
        v0, v1 = p.v0 - b.run0, p.v1 + b.run1
        if clear:  # the halves of one bore share one tool
            key = sorted(round(float((p.origin + v * p.z) @ ch.axis), 6) for v in (v0, v1))
            if (key[0], key[1]) in done:
                continue
            done.add((key[0], key[1]))
        regions.append(_sector(p, r_in, r_out, v0, v1, full=clear))
    if new is None:
        return regions
    return [r.cut(new) if external else r.intersect(new) for r in regions]


def _apply(solid: cq.Shape, patches: list[_Patch], borders: list[_Border], ch: CylinderState,
           widen: float) -> cq.Shape:
    external = patches[0].external
    growth = (ch.new_radius - ch.radius) * (1.0 if external else -1.0)
    grow_only = ch.concentric and growth > 0
    if grow_only and widen == 1.0:
        return solid.fuse(*(_grown(p, growth) for p in patches))
    margin = max(1.5 * ch.reach(ch.length), 0.02) * widen
    if external and margin > 0.8 * ch.radius:
        raise UnsupportedShape(f"{ch.feature}: a deviation of {ch.reach():.3g} mm is too large "
                               f"for a shaft of {2 * ch.radius:.4g} mm")
    tools = _cut_tools(solid, patches, borders, ch, margin)
    if grow_only or not ch.concentric:
        solid = solid.fuse(*(_grown(p, margin) for p in patches))
    return solid.cut(*tools)


def _expected_volume_change(p: _Patch, ch: CylinderState) -> float:
    """Volume between the old and the new surface over the face, by integration on the face."""
    verts, tris = p.face.tessellate(0.02 * p.r, 0.1)
    pts = np.array([v.toTuple() for v in verts])
    tri = pts[np.array(tris)]
    area = np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) / 2
    area *= p.face.Area() / area.sum()
    mid = tri.mean(axis=1) - ch.centre
    s = mid @ ch.axis
    n = mid - np.outer(s, ch.axis)
    n /= np.linalg.norm(n, axis=1)[:, None]
    slope = ch.new_axis - ch.axis
    d = ch.offset + np.outer(s, slope)
    along = np.einsum("ij,ij->i", d, n)
    across2 = np.einsum("ij,ij->i", d, d) - along**2
    rho = along + np.sqrt(np.maximum(ch.new_radius**2 - across2, 0.0))
    dv = float(np.sum(area * (rho**2 - p.r**2)) / (2 * p.r))
    return dv if p.external else -dv


def change_cylinder(solid: cq.Shape, ch: CylinderState) -> tuple[cq.Shape, dict[str, Any]]:
    """``solid`` with one cylindrical feature in its actual state, and its measurement.

    Raises ``ModifyError`` when the feature is not on the solid, or when the result is not a
    valid single solid that measures as requested.
    """
    patches = find_patches(solid, ch.centre, ch.axis, ch.radius, ch.length)
    if not patches:
        raise ModifyError(f"{ch.feature}: no cylindrical face of radius {ch.radius:.6g} mm on "
                          "the registered axis")
    if len({p.external for p in patches}) != 1:
        raise ModifyError(f"{ch.feature}: the axis carries both a bore and a shaft of this "
                          "diameter; register them with their own length")
    if ch.new_radius <= 0:
        raise ModifyError(f"{ch.feature}: the diameter would be {2 * ch.new_radius:.4g} mm")
    if not ch.is_change:
        m = measure_cylinder(solid, ch)
        assert m is not None  # the patches above are this cylinder
        return solid, m | {"volume_change_mm3": 0.0, "expected_volume_change_mm3": 0.0}
    borders = [_border(solid, p, ch.reach(ch.length)) for p in patches]
    problem: ModifyError | None = None
    # a boolean operation that fails on one skin thickness usually works on another
    for widen in (1.0, 2.5, 6.0):
        try:
            out = _solid(_apply(solid, patches, borders, ch, widen).clean(), ch.feature)
            if not out.isValid():
                out = _solid(out.fix(), ch.feature)
                if not out.isValid():
                    raise ModifyError(f"{ch.feature}: the changed solid is not valid")
            dv = volume(out) - volume(solid)
            return out, _verify(out, ch, patches, borders, dv)
        except UnsupportedShape:
            raise
        except ModifyError as exc:
            problem = problem or exc
        except Exception as exc:  # OpenCascade raises many types
            problem = problem or ModifyError(
                f"{ch.feature}: OpenCascade could not apply the change ({exc})")
    assert problem is not None
    raise problem


def measure_cylinder(solid: cq.Shape, ch: CylinderState) -> dict[str, Any] | None:
    """Measure a feature in its actual state on a solid; ``None`` when it is not there.

    The numbers come from the exact surfaces of the solid, not from the request.
    """
    found = find_patches(solid, ch.new_centre, ch.new_axis, ch.new_radius, ch.length,
                         tol=MEASURE_TOL + 1e-9 * float(np.linalg.norm(ch.centre)),
                         radius_tol=MEASURE_TOL)
    if not found:
        return None
    p = found[0]
    z = p.z if float(p.z @ ch.new_axis) > 0 else -p.z
    at_mid = p.origin + z * float((ch.centre - p.origin) @ ch.axis) / float(z @ ch.axis)
    turn = np.cross(ch.axis, z)
    size = float(np.linalg.norm(turn))
    rotation = np.zeros(3) if size == 0 else \
        turn / size * math.atan2(size, float(z @ ch.axis))
    return {"diameter_mm": 2 * p.r, "axis_point_mm": at_mid.tolist(),
            "axis_direction": z.tolist(), "offset_mm": (at_mid - ch.centre).tolist(),
            "rotation_rad": rotation.tolist(), "external": p.external,
            "area_mm2": sum(q.face.Area() for q in found)}


def _verify(solid: cq.Shape, ch: CylinderState, before: list[_Patch], borders: list[_Border],
            dv: float) -> dict[str, Any]:
    """Measure the feature on the result and compare it with the request."""
    m = measure_cylinder(solid, ch)
    if m is None:
        raise ModifyError(f"{ch.feature}: the requested surface is missing from the result")
    area0 = sum(p.face.Area() for p in before)
    scale = ch.new_radius / ch.radius
    reach = ch.reach()
    # the ends of the face may move along a chamfer or a slanted wall by a few times the change
    slack = 0.02 + 8.0 * reach / min(ch.length, 2 * ch.radius)
    if abs(m["area_mm2"] / (area0 * scale) - 1.0) > slack:
        raise ModifyError(f"{ch.feature}: {m['area_mm2']:.4g} mm² of the new surface was built "
                          f"where {area0 * scale:.4g} mm² was expected")
    want = sum(_expected_volume_change(p, ch) for p in before)
    # integration error, plus what lies past the edges: the run-out along chamfers and rounds,
    # and an end that moves by a few times the change where the neighbouring wall is slanted
    allowed = 0.005 * area0 * reach + 1e-6 + sum(
        b.length * reach * (max(b.run0, b.run1) + 4.0 * reach) for b in borders)
    if abs(dv - want) > allowed:
        raise ModifyError(f"{ch.feature}: the volume changed by {dv:.5g} mm³ where "
                          f"{want:.5g} mm³ was expected")
    return m | {"volume_change_mm3": dv, "expected_volume_change_mm3": want}
