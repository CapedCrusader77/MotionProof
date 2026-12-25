"""The machine as a line drawing, seen from the side and from above.

The parts are projected from their display meshes, with every joint where the model has its zero.
Drawn are the contours of the parts and the edges in which two faces meet at an angle, as far as
nothing lies in front of them. That is enough to recognise a machine and not a drawing to measure
from.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from motionproof.model import MechanicalModel

Arr = NDArray[np.float64]
Faces = NDArray[np.int64]
Shape = tuple[Arr, Faces]  # corners in millimetres, triangles

MAX_FACES = 200_000  # above that it takes longer than the rest of the report together
CELLS = 420  # the longer side of a view in cells of the map that tells what is hidden
STEP = 0.012  # a surface that falls back by this share of the view ends in a contour
SHARP = math.cos(math.radians(30))  # faces that meet at a larger angle meet in an edge


@dataclass(frozen=True)
class View:
    name: str
    contours: Arr  # n x 2 x 2: where a surface ends or something lies well behind it
    creases: Arr  # n x 2 x 2: where two faces meet at an angle
    joints: list[dict[str, Any]]  # name, at, along (None when the axis points at the eye), slides
    tool: Arr | None
    low: Arr  # corners of the box around all parts
    high: Arr


def _turned(quat: Any) -> Arr:
    w, x, y, z = (float(v) for v in quat)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def _spread(count: NDArray[np.int64]) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """``count[i]`` entries for every i: which i each belongs to, and its number within that."""
    who = np.repeat(np.arange(len(count)), count)
    return who, np.arange(len(who)) - np.repeat(np.cumsum(count) - count, count)


def heights(triangles: Arr, size: tuple[int, int]) -> Arr:
    """How far the surface reaches towards the eye over the centre of every cell, ``-inf`` where
    there is none. ``triangles`` (n x 3 x 3) are in cells, the third coordinate towards the eye."""
    top = np.full(size, -np.inf)
    a, b, c = triangles[:, 0], triangles[:, 1], triangles[:, 2]
    u, v = b - a, c - a
    area = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    keep = np.abs(area) > 1e-9  # the others are seen edge on
    t, u, v, area = triangles[keep], u[keep], v[keep], area[keep]
    along = (u[:, 2] * v[:, 1] - v[:, 2] * u[:, 1]) / area
    across = (v[:, 2] * u[:, 0] - u[:, 2] * v[:, 0]) / area
    first = np.ceil(t[:, :, 1].min(axis=1) - 0.5).astype(np.int64)
    last = np.floor(t[:, :, 1].max(axis=1) - 0.5).astype(np.int64)
    who, row = _spread(np.maximum(last - first + 1, 0))
    row += first[who]
    low, high = np.full(len(who), np.inf), np.full(len(who), -np.inf)
    for k in range(3):  # where the row crosses the sides of its triangle
        p, q = t[who, k], t[who, (k + 1) % 3]
        rise = q[:, 1] - p[:, 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (row + 0.5 - p[:, 1]) / rise
        hit = np.isfinite(s) & (s >= 0) & (s <= 1)
        x = p[hit, 0] + s[hit] * (q[hit, 0] - p[hit, 0])
        low[hit], high[hit] = np.minimum(low[hit], x), np.maximum(high[hit], x)
    met = high >= low
    who, row, low, high = who[met], row[met], low[met], high[met]
    first = np.ceil(low - 0.5).astype(np.int64)
    strip, column = _spread(np.maximum(np.floor(high - 0.5).astype(np.int64) - first + 1, 0))
    column += first[strip]
    who, row = who[strip], row[strip]
    p = t[who, 0]
    np.maximum.at(top, (column, row), p[:, 2] + along[who] * (column + 0.5 - p[:, 0])
                  + across[who] * (row + 0.5 - p[:, 1]))
    return top


def _candidates(points: Arr, faces: Faces, toward: Arr) -> tuple[Faces, NDArray[np.bool_]]:
    """Edges (pairs of corners) that may be seen as lines, and whether two faces meet at an angle
    there. The rest are those behind which the surface turns away, or where it ends."""
    p = points[faces]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    size = np.linalg.norm(n, axis=1)
    good = size > 1e-12
    n[good] /= size[good][:, None]
    faces, n = faces[good], n[good]
    seen = n @ toward > 1e-6
    sides = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(len(faces)), 3)
    order = np.lexsort((sides[:, 1], sides[:, 0]))
    sides, owner = sides[order], owner[order]
    same = np.all(sides[1:] == sides[:-1], axis=1)
    twin = np.flatnonzero(same)
    a, b = owner[twin], owner[twin + 1]
    bent = (np.einsum("ij,ij->i", n[a], n[b]) < SHARP) & (seen[a] | seen[b])
    take = bent | (seen[a] != seen[b])
    alone = ~(np.append(same, False) | np.insert(same, 0, False)) if len(sides) else same
    return (np.concatenate([sides[twin[take]], sides[alone]]),
            np.concatenate([bent[take], np.zeros(int(alone.sum()), dtype=bool)]))


def joined(lines: Arr, gap: float = 0.6) -> tuple[Arr, NDArray[np.int64]]:
    """Lines (n x 2 x 2) that lie on one another or follow each other on one straight line, as one,
    and which of these each of them went into."""
    way = lines[:, 1] - lines[:, 0]
    length = np.linalg.norm(way, axis=1)
    way /= length[:, None]
    back = (way[:, 0] < -1e-6) | ((np.abs(way[:, 0]) <= 1e-6) & (way[:, 1] < 0))
    a = np.where(back[:, None], lines[:, 1], lines[:, 0])
    way = np.where(back[:, None], -way, way)
    # what is equal must not fall on two sides of a rounding step: hence the odd shifts
    turn = np.round(np.arctan2(way[:, 1], way[:, 0]) / 1e-3 + 0.137)
    off = np.round((way[:, 0] * a[:, 1] - way[:, 1] * a[:, 0]) / 0.25 + 0.137)
    start = np.einsum("ij,ij->i", way, a)
    order = np.lexsort((start, off, turn))
    turn, off = turn[order], off[order]
    line = np.cumsum(np.insert((turn[1:] != turn[:-1]) | (off[1:] != off[:-1]), 0, False))
    apart = line * (4.0 * float(np.abs(lines).max()) + 10.0)  # one straight line after the other
    begin = start[order] + apart
    end = begin + length[order]
    new = np.insert(begin[1:] > np.maximum.accumulate(end)[:-1] + gap, 0, True)
    which = np.cumsum(new) - 1
    first = np.flatnonzero(new)
    low, high = begin[first], np.maximum.reduceat(end, first)
    # the longest gives the direction
    best = np.lexsort((-length[order], which))[first]
    at, along = a[order][best], way[order][best]
    s = begin[best]
    out = np.stack([at + (low - s)[:, None] * along, at + (high - s)[:, None] * along], axis=1)
    into = np.empty(len(lines), dtype=np.int64)
    into[order] = which
    return out, into


def lines(shapes: Sequence[Shape], frame: Arr) -> tuple[Arr, Arr]:
    """Contours and creases (n x 2 x 2 each) that nothing hides. The rows of ``frame`` point to the
    right, up, and towards the eye."""
    placed = [p @ frame.T for p, _ in shapes]
    every = np.concatenate([p[f.ravel()] for p, (_, f) in zip(placed, shapes, strict=True)])
    low = every[:, :2].min(axis=0)
    span = float(np.ptp(every[:, :2], axis=0).max())
    empty = np.zeros((0, 2, 2))
    if span <= 0:
        return empty, empty
    cell = span / CELLS
    shift = np.array([*(low - 3 * cell), 0.0])  # a rim of three empty cells
    size = np.ceil(np.ptp(every[:, :2], axis=0) / cell).astype(int) + 6
    top = np.full((int(size[0]), int(size[1])), -np.inf)
    owner = np.full(top.shape, -1)
    ends, bent, of = [], [], []
    for k, (p, (points, faces)) in enumerate(zip(placed, shapes, strict=True)):
        mine = heights((p[faces] - shift) / cell, top.shape)
        owner[mine > top] = k
        top = np.maximum(top, mine)
        pairs, angle = _candidates(points, faces, frame[2])
        ends.append((p[pairs] - shift) / cell)
        bent.append(angle)
        of.append(np.full(len(pairs), k))
    edge, angle, part = np.concatenate(ends), np.concatenate(bent), np.concatenate(of)
    run = edge[:, 1, :2] - edge[:, 0, :2]
    length = np.linalg.norm(run, axis=1)
    keep = length > 1e-3  # the others point at the eye
    edge, angle, part, run, length = edge[keep], angle[keep], part[keep], run[keep], length[keep]
    if not len(edge):
        return empty, empty
    # every edge in pieces of a cell; a piece is seen when the surface beside it is not nearer
    pieces = np.ceil(length).astype(np.int64)
    who, i = _spread(pieces)
    at = edge[who, 0] + ((i + 0.5) / pieces[who])[:, None] * (edge[who, 1] - edge[who, 0])
    side = np.stack([-run[:, 1], run[:, 0]], axis=1)[who] / length[who][:, None]
    beside = np.inf * np.ones(len(who))
    for sign in (1.0, -1.0):
        spot = np.floor(at[:, :2] + sign * side).astype(np.int64)
        beside = np.minimum(beside, top[spot[:, 0], spot[:, 1]])
    here = np.floor(at[:, :2]).astype(np.int64)
    # just inside the contour of another part one side is free and the piece is hidden all the same
    under = (owner[here[:, 0], here[:, 1]] != part[who]) & (
        at[:, 2] < top[here[:, 0], here[:, 1]] - 1.0)
    kind = np.where((at[:, 2] < beside - 1.0) | under, 0, np.where(
        at[:, 2] > beside + STEP * CELLS, 2, np.where(angle[who], 1, 0)))
    # neighbouring pieces of one kind are one line
    new = np.ones(len(who) + 1, dtype=bool)
    new[1:-1] = (who[1:] != who[:-1]) | (kind[1:] != kind[:-1])
    s, e = np.flatnonzero(new[:-1]), np.flatnonzero(new[1:])
    s, e = s[kind[s] > 0], e[kind[s] > 0]
    if not len(s):
        return empty, empty
    w = who[s]
    a, b = (i[s] / pieces[w])[:, None], ((i[e] + 1) / pieces[w])[:, None]
    way = edge[w, 1, :2] - edge[w, 0, :2]
    found = np.stack([edge[w, 0, :2] + a * way, edge[w, 0, :2] + b * way], axis=1)
    contour = kind[s] == 2
    whole, into = joined(found)
    # a line is drawn in one weight: as a contour when that is what most of it is
    share = np.zeros(len(whole))
    if contour.any():
        outer, went = joined(found[contour])
        home = np.empty(len(outer), dtype=np.int64)
        home[went] = into[contour]
        np.add.at(share, home, np.linalg.norm(outer[:, 1] - outer[:, 0], axis=1))
    most = share >= 0.5 * np.linalg.norm(whole[:, 1] - whole[:, 0], axis=1)
    whole = whole * cell + shift[:2]
    return whole[most], whole[~most]


def _shapes(model: MechanicalModel, bodies: dict[str, Any]) -> list[Shape]:
    import trimesh

    out: list[Shape] = []
    for c in model.inventory.get("components", []):
        path = model.geometry_dir / c["mesh"] if c.get("mesh") else None
        if path is None or not path.is_file():
            continue
        mesh = trimesh.load(path, force="mesh")
        if not isinstance(mesh, trimesh.Trimesh) or not len(mesh.faces):
            continue
        points = np.asarray(mesh.vertices, dtype=float)
        # corners in one place are one corner, whatever the file says
        _, first, back = np.unique(np.round(points, 4), axis=0, return_index=True,
                                   return_inverse=True)
        points, faces = points[first], back.reshape(-1)[np.asarray(mesh.faces)]
        at = bodies.get(c.get("body") or "world")
        if at is not None:  # meshes are in millimetres, poses in metres
            points = points @ _turned(at["quat"]).T + 1e3 * np.asarray(at["pos"])
        out.append((points, np.asarray(faces, dtype=np.int64)))
    return out


def views(model: MechanicalModel) -> list[View]:
    """The machine from the side and from above, the longer way to the right; ``[]`` when it has
    no shapes to draw or too many."""
    poses = model.body_poses({})
    shapes = _shapes(model, poses["bodies"])
    if not shapes or sum(len(f) for _, f in shapes) > MAX_FACES:
        return []
    size = np.ptp(np.concatenate([p for p, _ in shapes]), axis=0)
    x, y, z = np.eye(3)
    right, toward = (x, -y) if size[0] >= size[1] else (y, x)
    out = []
    for name, frame in (("From the side", np.array([right, z, toward])),
                        ("From above", np.array([right, -toward, z]))):
        contours, creases = lines(shapes, frame)
        flat = np.concatenate([(p @ frame.T)[:, :2] for p, _ in shapes])
        joints = []
        for j in poses.get("joints", []):
            axis = frame[:2] @ np.asarray(j["axis"])
            length = float(np.linalg.norm(axis))
            joints.append({"name": j["name"], "at": 1e3 * (frame[:2] @ np.asarray(j["anchor"])),
                           "along": axis / length if length > 0.2 else None,
                           "slides": j["type"] == "prismatic"})
        tool = None
        end = model.spec.end_effector
        if end is not None and end.body in poses["bodies"]:
            at = poses["bodies"][end.body]
            tool = 1e3 * (frame[:2] @ (np.asarray(at["pos"])
                                       + _turned(at["quat"]) @ np.asarray(end.offset)))
        out.append(View(name, contours, creases, joints, tool, flat.min(axis=0), flat.max(axis=0)))
    return out
