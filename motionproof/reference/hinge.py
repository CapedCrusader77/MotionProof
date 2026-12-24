"""Synthetic three-part hinge as a STEP assembly: the worked example for imported CAD.

THIS IS NOT USER HARDWARE. A base with one cheek, a second cheek bolted to it, and an arm that
turns on two trunnions in the cheeks. The second bearing seat is on a separate part, so its
position error tilts the joint axis; that is the effect the example shows.

Coordinates: millimetres, joint axis along +Y, arm along +X, Z up.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path

import cadquery as cq

AXIS_HEIGHT = 40.0
SEAT_CENTRES = (-25.0, 25.0)   # y of the two bearing seats
CHEEK = 10.0                   # cheek thickness = seat length
BORE = 10.0
TRUNNION = 9.99
ARM_LENGTH = 200.0


def hinge_parts() -> dict[str, cq.Shape]:
    from motionproof.cad.features import as_shape

    def cheek(y: float) -> cq.Workplane:
        plate = (cq.Workplane("XZ", origin=(0, y + CHEEK / 2, 0))
                 .moveTo(-18, 0).lineTo(18, 0).lineTo(18, AXIS_HEIGHT)
                 .threePointArc((0, AXIS_HEIGHT + 18), (-18, AXIS_HEIGHT)).close()
                 .extrude(CHEEK))
        bore = (cq.Workplane("XZ", origin=(0, y + CHEEK / 2 + 1, AXIS_HEIGHT))
                .circle(BORE / 2).extrude(CHEEK + 2))
        return plate.cut(bore)

    a, b = SEAT_CENTRES
    base = cheek(a).union(cq.Workplane("XY").box(70, 80, 8).translate((0, 0, -4)))
    base = base.faces("<Z").workplane(centerOption="ProjectedOrigin", origin=(0, 0, 0)).pushPoints(
        [(-28, -32), (28, -32), (-28, 32), (28, 32)]).hole(5.5)
    inner = b - a - CHEEK
    hub = cq.Workplane("XZ", origin=(0, inner / 2 - 0.5, AXIS_HEIGHT)).circle(12).extrude(inner - 1)
    arm = hub.union(cq.Workplane("XY").box(ARM_LENGTH - 6, 20, 10)
                    .translate((6 + (ARM_LENGTH - 6) / 2, 0, AXIS_HEIGHT)))
    for y0, y1 in ((a - CHEEK / 2 - 1, a + CHEEK / 2 + 0.5), (b - CHEEK / 2 - 0.5,
                                                             b + CHEEK / 2 + 1)):
        trunnion = (cq.Workplane("XZ", origin=(0, y1, AXIS_HEIGHT)).circle(TRUNNION / 2)
                    .extrude(y1 - y0))
        end = "<Y" if y0 < 0 else ">Y"
        arm = arm.union(trunnion.faces(end).chamfer(0.5))
    return {"base_and_cheek_A": as_shape(base), "cheek_B": as_shape(cheek(b)),
            "arm": as_shape(arm)}


def write_hinge_step(path: str | Path) -> Path:
    return write_parts_step("hinge", hinge_parts(), path)


def write_parts_step(name: str, parts: dict[str, cq.Shape], path: str | Path) -> Path:
    """Write an assembly as one STEP file with named parts (byte-identical on every call)."""
    out = Path(path)
    assembly = cq.Assembly(name=name)
    for part, solid in parts.items():
        assembly.add(solid, name=part)
    assembly.export(str(out))
    text = out.read_text(encoding="utf-8")
    # the kernel numbers the parts of all assemblies written by one process; count from 1 instead
    number = itertools.count(1)
    text = re.sub(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('\d+'([^;]*);", lambda m: (
        f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('{next(number)}'" + re.sub(r"\s*\n\s*", "", m[1]) + ";"),
        text)
    out.write_text(re.sub(r"(FILE_NAME\('[^']*',')[^']*(')", r"\g<1>2000-01-01T00:00:00\g<2>",
                          text, count=1), encoding="utf-8")
    return out
