"""Build the dynamics model of an imported STEP assembly.

STEP says nothing about motion or material. The engineer states which parts move together, which
cylinders carry each joint and what the parts are made of; everything else is computed from the
solids: masses, centres of mass, inertias and the joint axes.

``find_pairs`` helps with the second point. It lists the shafts that sit in bores of other
parts, which is where joints are: a shaft turns in its bearings, a bushing slides on its rod.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

import numpy as np
from pydantic import ConfigDict, Field
from scipy.spatial import cKDTree

from motionproof.cad.as_made import is_step_import, load_solids
from motionproof.cad.modify import Arr, mass_moments
from motionproof.core.schema import (
    Feature,
    GeometryReference,
    JointAxis,
    MechanicalModelSpec,
    Mechanism,
    MovingBody,
    PartMaterial,
    Vec3,
    _Model,
)
from motionproof.core.transforms import combine_inertias
from motionproof.manufacturing.features import joint_axis_problems, nominal_cylinder

if TYPE_CHECKING:
    from motionproof.model import MechanicalModel

PAIR_AXIS_MM = 0.05     # how far apart two axes may be drawn and still count as one
PAIR_ANGLE = 1e-3       # rad
PAIR_CLEARANCE = 0.1    # bore larger than the shaft by up to this fraction of the diameter
PAIR_OVERLAP = 0.2      # shared length, as a fraction of the shorter cylinder


class MechanismError(ValueError):
    """The mechanism cannot be built from these parts, features and materials."""


class BodyRequest(MovingBody):
    """A moving body whose joint may be given by detected shaft-in-bore pairs."""

    pairs: list[str] = Field(default_factory=list, description="ids from find_pairs")


class Tip(_Model):
    """The point whose position error is reported, in assembly coordinates."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    body: str
    point_mm: Vec3


class MechanismRequest(_Model):
    """What the engineer states about an imported assembly. Parts may be given by name."""

    bodies: list[BodyRequest] = Field(min_length=1)
    materials: dict[str, PartMaterial] = Field(default_factory=dict)
    tip: Tip | None = None


# --------------------------------------------------------------------------- shaft-in-bore pairs


def _cylinders(inventory: dict[str, Any]) -> list[dict[str, Any]]:
    """Every stretch of every detected cylinder, as one flat list."""
    out = []
    for component, found in inventory.get("feature_suggestions", {}).items():
        for c in found:
            whole = {"axis_start": c["axis_start"], "length": c["length"], "faces": c["faces"]}
            for seg in c.get("segments") or [whole]:
                out.append({"component": component, "external": c["external"],
                            "radius": c["radius"], "direction": c["axis_direction"],
                            "axis_point": c["axis_point"], **seg})
    return out


def find_pairs(inventory: dict[str, Any]) -> list[dict[str, Any]]:
    """Shafts that sit in a bore of another part, widest contact first."""
    items = _cylinders(inventory)
    if len(items) < 2:
        return []
    names = {c["id"]: c.get("name", c["id"]) for c in inventory.get("components", [])}
    # one point per axis: its foot point and direction, scaled so that the search radius is 1
    points = np.array([[*(np.array(c["axis_point"]) / PAIR_AXIS_MM),
                        *(np.array(c["direction"]) / PAIR_ANGLE)] for c in items])
    out = []
    for i, j in cKDTree(points).query_pairs(1.0):
        a, b = items[i], items[j]
        if a["component"] == b["component"] or a["external"] == b["external"]:
            continue
        shaft, bore = (a, b) if a["external"] else (b, a)
        clearance = 2 * (bore["radius"] - shaft["radius"])
        if not -1e-3 <= clearance <= 2 * PAIR_CLEARANCE * bore["radius"]:
            continue
        axis = np.array(bore["direction"])
        spans = [(float(np.array(c["axis_start"]) @ axis),
                  float(np.array(c["axis_start"]) @ axis) + c["length"]) for c in (shaft, bore)]
        lo, hi = max(s[0] for s in spans), min(s[1] for s in spans)
        if hi - lo < PAIR_OVERLAP * min(shaft["length"], bore["length"]):
            continue
        middle = np.array(bore["axis_start"]) + axis * ((lo + hi) / 2 - spans[1][0])

        def side(c: dict[str, Any]) -> dict[str, Any]:
            return {"component": c["component"], "name": names.get(c["component"]),
                    "diameter": 2 * c["radius"], "length": c["length"],
                    "geometry": {"kind": "cylinder", "point": list(c["axis_start"]),
                                 "direction": list(c["direction"]), "radius": c["radius"],
                                 "length": c["length"], "face_index": c["faces"][0]}}

        out.append({"id": f"{bore['component']}/{bore['faces'][0]}-"
                          f"{shaft['component']}/{shaft['faces'][0]}",
                    "shaft": side(shaft), "bore": side(bore), "clearance_mm": clearance,
                    "engaged_mm": hi - lo, "centre": middle.tolist(),
                    "direction": axis.tolist()})
    return sorted(out, key=lambda p: (-p["bore"]["diameter"] * p["engaged_mm"],
                                      p["bore"]["component"], p["shaft"]["component"],
                                      p["centre"]))


def _same_cylinder(f: Feature, component: str, g: GeometryReference) -> bool:
    a = f.geometry
    if f.component != component or a.kind != "cylinder" or a.point is None \
            or a.direction is None or a.radius is None or a.length is None:
        return False
    return bool(np.allclose([*a.point, *a.direction, a.radius, a.length],
                            [*(g.point or ()), *(g.direction or ()), g.radius or 0.0,
                             g.length or 0.0], rtol=0, atol=1e-6))


def pair_features(pair: dict[str, Any], moving: set[str], existing: list[Feature]
                  ) -> tuple[list[Feature], str, str]:
    """Register both cylinders of a pair; returns (new features, seat id, journal id).

    The seat is the cylinder on the part that stays, whichever of the two is the bore. A
    cylinder that is already registered keeps its feature.
    """
    sides = [pair["bore"], pair["shaft"]]
    on_mover = [s["component"] in moving for s in sides]
    if on_mover[0] == on_mover[1]:
        raise MechanismError(f"{sides[0]['name']} and {sides[1]['name']} do not move relative to "
                             "each other: one of them must be on the moving body")
    seat, journal = (sides[1], sides[0]) if on_mover[0] else (sides[0], sides[1])
    out: list[Feature] = []
    ids: list[str] = []
    taken = {f.id for f in existing}
    for role, s in (("seat", seat), ("journal", journal)):
        geometry = GeometryReference.model_validate(s["geometry"])
        known = next((f for f in existing if _same_cylinder(f, s["component"], geometry)), None)
        if known is not None:
            ids.append(known.id)
            continue
        n = 1
        while (fid := f"{s['component']}_{role}_{n}") in taken:
            n += 1
        ids.append(fid)
        out.append(Feature(
            id=fid, component=s["component"], type="bore" if s is pair["bore"] else "shaft",
            nominal={"diameter": round(s["diameter"], 6)}, unit="mm", geometry=geometry,
            source="detected cylinder, chosen for a joint", status="confirmed"))
    for f in out:
        f.mates_with = ids[1] if f.id == ids[0] else ids[0]
    return out, ids[0], ids[1]


def resolve(model: MechanicalModel, request: MechanismRequest
            ) -> tuple[list[Feature], Mechanism]:
    """Turn a request into registered features and a complete mechanism.

    Part names are replaced by component ids, and chosen pairs by the features they stand for.
    """
    components = model.inventory.get("components", [])
    ids = {c["id"] for c in components}
    named: dict[str, list[str]] = {}
    for c in components:
        named.setdefault(str(c.get("name")), []).append(c["id"])

    def component(ref: str) -> str:
        if ref in ids:
            return ref
        found = named.get(ref, [])
        if len(found) != 1:
            raise MechanismError(f"the import has no part {ref!r}" if not found else
                                 f"{len(found)} parts are called {ref!r}; use the component id")
        return found[0]

    pairs = {p["id"]: p for p in find_pairs(model.inventory)}
    features = list(model.spec.features)
    bodies = []
    for b in request.bodies:
        parts = [component(c) for c in b.components]
        seats, journals = list(b.seats), list(b.journals)
        for pid in b.pairs:
            if pid not in pairs:
                raise MechanismError(f"joint {b.joint!r}: no shaft-in-bore pair {pid!r}")
            new, seat, journal = pair_features(pairs[pid], set(parts), features)
            features += new
            seats += [seat] if seat not in seats else []
            journals += [journal] if journal not in journals else []
        bodies.append(MovingBody(**b.model_dump(exclude={"pairs", "components", "seats",
                                                          "journals"}),
                                 components=parts, seats=seats, journals=journals))
    materials = {component(c): m for c, m in request.materials.items()}
    return features, Mechanism(bodies=bodies, materials=materials)


# --------------------------------------------------------------------------- the model


def _ordered(bodies: list[MovingBody]) -> list[MovingBody]:
    """Parents before children; refuses unknown parents, loops and shared names."""
    ids = [b.id for b in bodies]
    for what, names in (("moving body", ids), ("joint", [b.joint for b in bodies])):
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            raise MechanismError(f"the {what} name {twice[0]!r} is used twice")
    if "world" in ids:
        raise MechanismError("'world' is the fixed part of the assembly; name the body otherwise")
    out: list[MovingBody] = []
    left = list(bodies)
    while left:
        ready = [b for b in left if b.parent is None or b.parent in {o.id for o in out}]
        if not ready:
            b = left[0]
            raise MechanismError(f"body {b.id!r} is mounted on {b.parent!r}, which "
                                 + ("is mounted on it in turn" if b.parent in ids else
                                    "is not a moving body"))
        out += ready
        left = [b for b in left if b not in ready]
    return out


def _check_parts(spec: MechanicalModelSpec, mechanism: Mechanism, bodies: list[MovingBody],
                 known: dict[str, dict[str, Any]]) -> None:
    owner: dict[str, str] = {}
    for b in bodies:
        for c in b.components:
            if c not in known:
                raise MechanismError(f"body {b.id!r}: the import has no component {c!r}")
            if c in owner:
                raise MechanismError(f"component {c!r} is in {owner[c]!r} and in {b.id!r}")
            owner[c] = b.id
    bare = sorted(c for c in owner if c not in mechanism.materials)
    if bare:
        raise MechanismError("no material for " + ", ".join(bare[:6])
                             + (f" and {len(bare) - 6} more" if len(bare) > 6 else "")
                             + ": a moving part needs a density, and STEP does not carry one")
    features = {f.id: f for f in spec.features}
    for b in bodies:
        if not b.seats and not b.journals:
            raise MechanismError(f"joint {b.joint!r}: name at least one cylinder that carries it")
        for role, ids, home in (("seat", b.seats, b.parent), ("journal", b.journals, b.id)):
            for i in ids:
                if i not in features:
                    raise MechanismError(f"joint {b.joint!r}: unknown feature {i!r}")
                there = owner.get(features[i].component)
                if there != home:
                    raise MechanismError(
                        f"joint {b.joint!r}: {role} {i!r} is on "
                        f"{'the fixed part' if there is None else repr(there)}, but a {role} "
                        f"must be on {'the fixed part' if home is None else repr(home)}")
        problems = joint_axis_problems(spec, JointAxis(joint=b.joint, seats=b.seats,
                                                       journals=b.journals))
        if problems:
            raise MechanismError(problems[0])


def _axis_of(spec: MechanicalModelSpec, b: MovingBody) -> tuple[Arr, Arr]:
    """Anchor (mm) and direction of a joint, from the features that carry it."""
    features = {f.id: f for f in spec.features}
    lines = [nominal_cylinder(features[i]) for i in (b.seats or b.journals)]
    anchor = np.mean([c for c, _, _, _ in lines], axis=0)
    return anchor, lines[0][1] * (-1.0 if b.reverse else 1.0)


def farthest_point(solids: list[Any], anchor: Arr, axis: Arr) -> Arr:
    """The vertex farthest from a joint axis: where an error at the joint shows most."""
    pts = np.array([[v.X, v.Y, v.Z] for s in solids for v in s.Vertices()])
    rel = pts - anchor
    away = np.linalg.norm(rel - np.outer(rel @ axis, axis), axis=1)
    return np.asarray(pts[int(np.argmax(away))])


def _num(values: Any) -> str:
    return " ".join(f"{float(v):.10g}" for v in np.ravel(values))


def _mjcf(name: str, bodies: list[MovingBody], inertials: dict[str, tuple[float, Arr, Arr]],
          axes: dict[str, tuple[Arr, Arr]]) -> str:
    """MJCF in SI units. Every body frame is the assembly frame, so CAD coordinates carry over."""
    from xml.sax.saxutils import quoteattr

    def body(b: MovingBody, indent: str) -> list[str]:
        mass, com, i = inertials[b.id]
        anchor, axis = axes[b.id]
        limits = "" if b.range is None else f' range="{_num(b.range)}"'
        full = [i[0, 0], i[1, 1], i[2, 2], i[0, 1], i[0, 2], i[1, 2]]
        out = [f"{indent}<body name={quoteattr(b.id)}>",
               f'{indent}  <joint name={quoteattr(b.joint)} '
               f'type="{"slide" if b.motion == "prismatic" else "hinge"}" '
               f'pos="{_num(anchor * 1e-3)}" axis="{_num(axis)}"{limits}/>',
               f'{indent}  <inertial pos="{_num(com)}" mass="{_num(mass)}" '
               f'fullinertia="{_num(full)}"/>']
        for child in bodies:
            if child.parent == b.id:
                out += body(child, indent + "  ")
        return [*out, f"{indent}</body>"]

    lines = [f"<mujoco model={quoteattr(name)}>",
             '  <compiler angle="radian" autolimits="true"/>',
             '  <option gravity="0 0 -9.81" timestep="0.0005" integrator="implicitfast"/>',
             "  <worldbody>"]
    for b in bodies:
        if b.parent is None:
            lines += body(b, "    ")
    return "\n".join([*lines, "  </worldbody>", "</mujoco>", ""])


def build(model: MechanicalModel, features: list[Feature], mechanism: Mechanism,
          tip: Tip | None = None) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """(new specification, MJCF text, new inventory) of a STEP import that moves.

    Without a ``tip``, the point of the last body farthest from its joint axis is reported and
    named in the assumptions. Nothing is written.
    """
    spec = model.spec.model_copy(update={"features": features})
    if not is_step_import(model):
        raise MechanismError("a mechanism can be built from a STEP import; this model has no "
                             "solids, or already comes with its own dynamics")
    inventory = dict(model.inventory)
    known = {c["id"]: c for c in inventory["components"]}
    bodies = _ordered(mechanism.bodies)
    _check_parts(spec, mechanism, bodies, known)
    joints = [b.joint for b in bodies]
    for b in bodies:
        drive = spec.drives.get(b.joint)
        if drive is not None and drive.slides != (b.motion == "prismatic"):
            raise MechanismError(f"joint {b.joint!r} is to {'turn' if drive.slides else 'slide'}, "
                                 f"but its drive is for a joint that "
                                 f"{'slides' if drive.slides else 'turns'}; remove the drive first")
    left = sorted((set(spec.drives) | set(spec.held_joints)) - set(joints))
    if left:
        raise MechanismError(f"joint {left[0]!r} has a drive or is held, but is not in the "
                             "mechanism; keep its name or remove the drive first")

    solids = load_solids(model, [c for b in bodies for c in b.components])
    axes = {b.id: _axis_of(spec, b) for b in bodies}
    inertials: dict[str, tuple[float, Arr, Arr]] = {}
    masses: dict[str, float] = {}
    for b in bodies:
        parts = []
        for c in b.components:
            mat = mechanism.materials[c]
            vol, com, inertia = mass_moments(solids[c])
            rho = mat.density * mat.fill
            masses[c] = rho * vol * 1e-9
            parts.append((masses[c], com * 1e-3, inertia * rho * 1e-15))
        inertials[b.id] = combine_inertias(parts)

    assumptions = [a for a in spec.assumptions if not a.startswith("Mechanism: ")]
    if tip is None:
        last = bodies[-1]
        point = farthest_point([solids[c] for c in last.components], *axes[last.id])
        tip = Tip(body=last.id, point_mm=(float(point[0]), float(point[1]), float(point[2])))
        assumptions.append(
            f"Mechanism: position errors are reported at ({_num(np.round(point, 3))}) mm on "
            f"{last.id!r}, the point farthest from its joint axis; no other point was given.")
    if tip.body not in inertials:
        raise MechanismError(f"the reported point is on {tip.body!r}, which is not a moving body")
    total = sum(m for m, _, _ in inertials.values())
    assumed = sorted({mechanism.materials[c].confidence.value for c in masses}
                     - {"specified", "measured"})
    assumptions.append(
        f"Mechanism: moving mass {total:.4g} kg from the volume of {len(masses)} "
        f"{'solid' if len(masses) == 1 else 'solids'} and the stated densities"
        + (f" ({', '.join(assumed)})" if assumed else "")
        + "; every part not listed as moving is fixed.")

    owner = {c: b.id for b in bodies for c in b.components}
    components = []
    for old in inventory["components"]:
        info = {k: v for k, v in old.items() if k not in ("density_kg_m3", "fill", "mass_kg")}
        cid = info["id"]
        info["body"] = owner.get(cid, "world")
        info["group"] = f"{owner[cid]} (moving)" if cid in owner else "fixed"
        stated = mechanism.materials.get(cid)
        info["density_kg_m3"] = None if stated is None else stated.density
        info["mass_kg"] = masses.get(cid)
        if stated is not None:
            info["fill"] = stated.fill
        components.append(info)
    inventory["components"] = components
    inventory["warnings"] = [w for w in inventory.get("warnings", [])
                             if not w.startswith("mass is undefined")]  # it is stated now
    xml = _mjcf(spec.name, bodies, inertials, axes)
    # a new file for every build: experiments made with an earlier one keep replaying it
    file = f"geometry/mechanism-{hashlib.sha256(xml.encode()).hexdigest()[:8]}.xml"
    inventory["dynamics"] = {
        "file": file, "bodies": len(bodies), "total_mass_kg": total,
        "joints": [{"name": b.joint, "type": b.motion, "body": b.id,
                    "axis": axes[b.id][1].tolist(), "pos": (axes[b.id][0] * 1e-3).tolist(),
                    "limited": b.range is not None,
                    "range": list(b.range) if b.range is not None else [0.0, 0.0]}
                   for b in bodies]}

    raw = spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw |= {
        "source": {"kind": "mjcf", "file": file},
        "fidelity": "F2_reduced_order_dynamics",
        "mechanism": mechanism.model_dump(mode="json", exclude_none=True),
        "joint_axes": [{"joint": b.joint, "seats": b.seats, "journals": b.journals}
                       for b in bodies],
        "end_effector": {"body": tip.body, "offset": [float(v) * 1e-3 for v in tip.point_mm]},
        "assumptions": assumptions}
    return raw, xml, inventory
