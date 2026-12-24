"""Synthetic linear axis as a STEP assembly: a ram that slides in two bushings.

THIS IS NOT USER HARDWARE. A base with one bushing block, a second block bolted to it, and a ram
with a tool plate at its end. The second bushing is in a separate part, so its position error
points the ram elsewhere: the tool's error grows with the stroke and with its distance from the ram
(the Abbe error). A key that keeps the ram from turning is not drawn.

Coordinates: millimetres, travel along +X, Z up, the ram retracted.
"""

from __future__ import annotations

from pathlib import Path

import cadquery as cq

from motionproof.reference.hinge import write_parts_step

AXIS_HEIGHT = 70.0
BUSH_CENTRES = (-45.0, 45.0)   # x of the two bushings
BLOCK = 20.0                   # block thickness = bushing length
BORE = 16.02
RAM = 15.99
RAM_ENDS = (-160.0, 70.0)
STROKE = 100.0
TOOL_DROP = 55.0               # how far the tool plate reaches below the axis


def slide_parts() -> dict[str, cq.Shape]:
    from motionproof.cad.features import as_shape

    def block(x: float) -> cq.Workplane:
        body = cq.Workplane("XY").box(BLOCK, 50, AXIS_HEIGHT + 20, centered=(True, True, False)
                                      ).translate((x, 0, 0))
        bore = (cq.Workplane("YZ", origin=(x - BLOCK / 2 - 1, 0, AXIS_HEIGHT))
                .circle(BORE / 2).extrude(BLOCK + 2))
        return body.cut(bore)

    a, b = BUSH_CENTRES
    base = block(a).union(cq.Workplane("XY").box(150, 70, 10).translate((0, 0, -5)))
    ram = (cq.Workplane("YZ", origin=(RAM_ENDS[0], 0, AXIS_HEIGHT)).circle(RAM / 2)
           .extrude(RAM_ENDS[1] - RAM_ENDS[0]).faces("<X").chamfer(1.0))
    plate = cq.Workplane("XY").box(12, 40, TOOL_DROP + 15, centered=(False, True, False)
                                   ).translate((RAM_ENDS[1], 0, AXIS_HEIGHT - TOOL_DROP))
    return {"base_and_block_A": as_shape(base), "block_B": as_shape(block(b)),
            "ram": as_shape(ram.union(plate))}


def write_slide_step(path: str | Path) -> Path:
    return write_parts_step("slide", slide_parts(), path)
