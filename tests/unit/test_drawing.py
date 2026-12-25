"""The drawing of the machine, against shapes whose lines can be worked out by hand."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.reporting import drawing, report

trimesh = pytest.importorskip("trimesh")

SIDE = np.array([[1.0, 0, 0], [0, 0, 1.0], [0, -1.0, 0]])  # right, up, towards the eye
ABOVE = np.eye(3)


def box(low: tuple[float, float, float], high: tuple[float, float, float]) -> drawing.Shape:
    size = np.subtract(high, low)
    m = trimesh.creation.box(size)
    return np.asarray(m.vertices) + np.asarray(low) + size / 2, np.asarray(m.faces, dtype=np.int64)


def total(lines: np.ndarray) -> float:
    return float(np.linalg.norm(lines[:, 1] - lines[:, 0], axis=1).sum())


def test_a_box_is_its_rectangle() -> None:
    contours, creases = drawing.lines([box((0, 0, 0), (40, 20, 10))], SIDE)
    assert len(contours) == 4 and len(creases) == 0
    assert total(contours) == pytest.approx(2 * (40 + 10), rel=1e-6)
    assert contours.reshape(-1, 2).min(axis=0) == pytest.approx([0, 0], abs=1e-6)
    assert contours.reshape(-1, 2).max(axis=0) == pytest.approx([40, 10], abs=1e-6)


def test_what_lies_behind_is_left_out() -> None:
    front = box((0, -10, 0), (40, 0, 20))  # the eye looks along +y
    hidden, half = box((5, 5, 5), (30, 9, 15)), box((30, 5, 5), (60, 9, 15))
    alone, _ = drawing.lines([front], SIDE)
    both, creases = drawing.lines([front, hidden], SIDE)
    assert total(both) == pytest.approx(total(alone)) == pytest.approx(120)
    assert len(creases) == 0
    cell = 60 / drawing.CELLS
    # of the box that is half covered two sides show from x = 40 to 60, and its end
    contours, _ = drawing.lines([front, half], SIDE)
    assert total(contours) == pytest.approx(120 + 2 * 20 + 10, abs=4 * cell)
    # in front instead of behind it is seen whole, and covers part of the edge at x = 40
    contours, _ = drawing.lines([front, box((30, -20, 5), (60, -15, 15))], SIDE)
    assert total(contours) == pytest.approx(120 - 10 + 2 * (30 + 10), abs=6 * cell)


def test_a_cylinder_shows_no_facets() -> None:
    m = trimesh.creation.cylinder(radius=10, height=50, sections=64)
    lying = np.asarray(m.vertices)[:, [2, 0, 1]], np.asarray(m.faces, dtype=np.int64)
    contours, creases = drawing.lines([lying], SIDE)
    assert len(contours) == 4 and len(creases) == 0
    assert total(contours) == pytest.approx(2 * (50 + 20), rel=2e-3)
    ends = np.array([[0.0, 1, 0], [0, 0, 1.0], [1.0, 0, 0]])
    contours, creases = drawing.lines([lying], ends)
    assert total(contours) == pytest.approx(64 * 2 * 10 * math.sin(math.pi / 64), rel=1e-3)
    assert np.linalg.norm(contours.reshape(-1, 2), axis=1) == pytest.approx(10, abs=0.05)


def test_an_edge_between_two_seen_faces_is_a_crease() -> None:
    # a roof 30 long and 20 wide, seen from above: a rectangle and its ridge
    p = np.array([[0.0, 0, 0], [30, 0, 0], [30, 20, 0], [0, 20, 0], [0, 10, 8], [30, 10, 8]])
    f = np.array([[0, 2, 1], [0, 3, 2], [0, 1, 5], [0, 5, 4], [2, 3, 4], [2, 4, 5], [0, 4, 3],
                  [1, 2, 5]])
    contours, creases = drawing.lines([(p, f)], ABOVE)
    assert total(contours) == pytest.approx(2 * (30 + 20)) and len(contours) == 4
    assert len(creases) == 1
    assert np.sort(creases[0], axis=0) == pytest.approx(np.array([[0, 10], [30, 10]]))
    # with slopes of 10 degrees the ridge is no edge any more
    p[4:, 2] = 10 * math.tan(math.radians(10))
    assert len(drawing.lines([(p, f)], ABOVE)[1]) == 0


def test_the_map_of_heights_follows_the_surface() -> None:
    corners = np.array([[[1.0, 1, 5], [31, 3, 9], [6, 27, -4]]])
    top = drawing.heights(corners, (40, 30))
    a, b, c = corners[0]
    n = np.cross(b - a, c - a)
    i, j = np.nonzero(np.isfinite(top))
    x, y = i + 0.5, j + 0.5
    assert top[i, j] == pytest.approx(a[2] - (n[0] * (x - a[0]) + n[1] * (y - a[1])) / n[2])
    assert len(i) == pytest.approx(abs(n[2]) / 2, rel=0.02)  # as many cells as it covers
    nearer = corners.copy()
    nearer[..., 2] += 3
    assert np.nanmax(drawing.heights(np.concatenate([corners, nearer]), (40, 30))[i, j]
                     - top[i, j]) == pytest.approx(3)


def test_lines_on_one_straight_line_become_one() -> None:
    given = np.array([[[0.0, 0], [10, 0]], [[30, 0], [8, 0]], [[50, 0], [60, 0]],
                      [[0, 1], [10, 1]], [[2, 5], [2, 9]], [[2, 9], [2, 7]]])
    out, into = drawing.joined(given)
    assert len(out) == 4 and into[0] == into[1] and into[4] == into[5]
    assert len(set(into.tolist())) == 4
    assert np.sort(out[into[0]][:, 0]) == pytest.approx([0, 30])
    assert np.sort(out[into[4]][:, 1]) == pytest.approx([5, 9])


def test_the_reference_machine_from_the_side_and_from_above(reference_model: MechanicalModel) -> None:
    side, above = drawing.views(reference_model)
    assert (side.name, above.name) == ("From the side", "From above")
    assert side.low[0] == above.low[0] and side.high[0] == above.high[0]  # one below the other
    at = {j["name"]: j for j in side.joints}
    poses = reference_model.body_poses({})
    want = {j["name"]: 1e3 * np.asarray(j["anchor"]) for j in poses["joints"]}
    for name, j in at.items():
        assert j["at"] == pytest.approx([want[name][0], want[name][2]])
        assert j["along"] is None  # both turn about the line of sight
    assert all(j["along"] == pytest.approx([0, 1], abs=1e-9) or
               j["along"] == pytest.approx([0, -1], abs=1e-9) for j in above.joints)
    for v in (side, above):
        ends = np.concatenate([v.contours, v.creases]).reshape(-1, 2)
        assert ends.min(axis=0) == pytest.approx(v.low, abs=0.05)
        assert ends.max(axis=0) == pytest.approx(v.high, abs=0.05)
        assert v.tool is not None and np.all(v.tool > v.low) and np.all(v.tool < v.high)


def test_a_machine_too_large_to_draw_is_left_out(
        reference_model: MechanicalModel, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drawing, "MAX_FACES", 10)
    assert drawing.views(reference_model) == []


def test_a_report_does_without_the_drawing(single_joint, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    """A model without shapes, or whose files are gone, still gets its report."""
    exp = Experiment.create(single_joint(), ExperimentConfig.model_validate({
        "name": "No shapes", "task": {"type": "reversal", "target": {"j": 1.0}, "joint": "j"},
        "sampling": {"method": "monte_carlo", "samples": 2, "seed": 1}}), tmp_path / "EXP_001")
    exp.run()
    assert report.machine(exp) == []
    assert report.to_pdf(report.build(exp), exp, tmp_path / "r.pdf").read_bytes()[:4] == b"%PDF"
