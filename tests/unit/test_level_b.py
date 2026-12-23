"""Level B: cylindrical features of real solids, resized and moved, against closed formulas."""

from __future__ import annotations

import math
from typing import Any

import cadquery as cq
import numpy as np
import pytest

from motionproof.cad import modify as M
from motionproof.cad.features import cylindrical_features, interference_volume, min_distance
from motionproof.core.schema import Feature, GeometryReference, MechanicalModelSpec
from motionproof.core.transforms import axis_frame
from motionproof.manufacturing import features as F
from motionproof.manufacturing.features import CylinderState

X, Y, Z = np.eye(3)


def state(solid: cq.Shape, diameter: float, external: bool, change: float = 0.0,
          offset: tuple[float, float] = (0.0, 0.0), tilt: tuple[float, float] = (0.0, 0.0)
          ) -> CylinderState:
    """The named cylinder of a solid, with a change of diameter, an offset and a tilt."""
    c = next(c for c in cylindrical_features(solid)
             if c["external"] is external and abs(c["diameter"] - diameter) < 1e-6)
    axis = np.array(c["axis_direction"])
    e1, e2 = axis_frame(axis)
    return CylinderState("f", np.array(c["axis_start"]) + axis * c["length"] / 2, axis,
                         c["radius"], c["length"], c["radius"] + change / 2,
                         offset[0] * e1 + offset[1] * e2, tilt[0] * e1 + tilt[1] * e2)


def block(height: float = 10.0, bore: float = 8.0) -> cq.Workplane:
    return cq.Workplane("XY").box(40, 40, height).faces(">Z").workplane().hole(bore)


def shaft() -> cq.Workplane:
    """12 mm for 20 mm, then 8 mm for 20 mm, along Z."""
    return cq.Workplane("XY").circle(6).extrude(20).faces(">Z").workplane().circle(4).extrude(20)


# ---- size ---------------------------------------------------------------------------------


@pytest.mark.parametrize("change", [0.02, -0.02, 0.001])
def test_a_new_diameter_changes_the_volume_by_exactly_the_shell(change: float) -> None:
    solid = block().val()
    out, m = M.change_cylinder(solid, state(solid, 8.0, False, change))
    shell = math.pi / 4 * ((8.0 + change) ** 2 - 8.0**2) * 10.0
    assert M.volume(out) - M.volume(solid) == pytest.approx(-shell, rel=1e-6)
    assert m["diameter_mm"] == pytest.approx(8.0 + change, abs=1e-9)
    journal = shaft().val()
    out, _ = M.change_cylinder(journal, state(journal, 8.0, True, change))
    shell = math.pi / 4 * ((8.0 + change) ** 2 - 8.0**2) * 20.0
    assert M.volume(out) - M.volume(journal) == pytest.approx(shell, rel=1e-6)


def test_no_change_returns_the_same_solid() -> None:
    solid = block().val()
    out, m = M.change_cylinder(solid, state(solid, 8.0, False))
    assert out is solid and m["volume_change_mm3"] == 0.0


# ---- position and direction -------------------------------------------------------------------


def test_a_moved_and_tilted_bore_measures_as_requested() -> None:
    solid = block(height=30.0).val()
    s = state(solid, 8.0, False, 0.01, offset=(0.03, -0.02), tilt=(1e-3, 5e-4))
    out, m = M.change_cylinder(solid, s)
    assert m["diameter_mm"] == pytest.approx(8.01, abs=1e-9)
    assert np.allclose(m["offset_mm"], s.offset, atol=1e-9)
    assert np.allclose(m["rotation_rad"], s.rotation, atol=1e-12)
    # an oblique cylinder between two faces square to the old axis: its cross-section there is
    # an ellipse of area pi r^2 / cos(tilt)
    angle = math.hypot(1e-3, 5e-4)
    void = math.pi * 4.005**2 / math.cos(angle) * 30.0
    assert M.volume(out) == pytest.approx(40 * 40 * 30 - void, rel=1e-9)


@pytest.mark.parametrize("offset", [0.002, 0.02, 0.3])
def test_an_eccentric_journal_keeps_its_size_and_its_shoulder(offset: float) -> None:
    solid = shaft().val()
    out, m = M.change_cylinder(solid, state(solid, 8.0, True, offset=(offset, 0.0)))
    assert M.volume(out) == pytest.approx(M.volume(solid), rel=1e-7)
    assert np.linalg.norm(m["offset_mm"]) == pytest.approx(offset, abs=1e-9)
    # the 12 mm step next to it has not moved
    step = next(c for c in cylindrical_features(out) if abs(c["diameter"] - 12) < 1e-6)
    assert np.allclose(step["axis_point"], 0.0, atol=1e-9)
    assert step["length"] == pytest.approx(20.0, abs=1e-6)


# ---- what borders the feature ----------------------------------------------------------------


@pytest.mark.parametrize("edge", ["chamfer", "fillet"])
@pytest.mark.parametrize("offset", [0.0, 0.015])
def test_no_ridge_of_the_old_diameter_stays_at_a_broken_edge(edge: str, offset: float) -> None:
    """A pin 1 um smaller than the new bore must pass with exactly 1 um around it."""
    wp = block().edges("%CIRCLE")
    solid = (wp.chamfer(0.5) if edge == "chamfer" else wp.fillet(0.5)).val()
    s = state(solid, 8.0, False, 0.02, offset=(offset, 0.0))
    out, _ = M.change_cylinder(solid, s)
    pin = cq.Solid.makeCylinder(8.02 / 2 - 0.001, 30.0, cq.Vector(*(s.new_centre - 15 * Z)))
    assert interference_volume(out, pin) == 0.0
    assert min_distance(out, pin) == pytest.approx(0.001, abs=2e-6)


def test_a_smaller_journal_leaves_no_ridge_at_its_chamfer_or_flat() -> None:
    solid = (shaft().faces(">Z").edges().chamfer(0.5)
             .cut(cq.Workplane("XY").workplane(offset=25).center(0, 5.5).rect(10, 4).extrude(15))
             .val())
    out, _ = M.change_cylinder(solid, state(solid, 8.0, True, -0.02))
    ring = (cq.Workplane("XY").workplane(offset=20.001).circle(6).circle(7.98 / 2 + 0.001)
            .extrude(25).val())
    assert interference_volume(out, ring) == 0.0
    assert min_distance(out, ring) == pytest.approx(0.001, abs=2e-6)


def test_keyways_and_cross_holes_stay_open() -> None:
    key = cq.Workplane("XY").workplane(offset=25).center(0, 4).rect(2, 2.4).extrude(15)
    cross = cq.Workplane("XZ").center(0, 22.5).circle(1).extrude(20, both=True)
    for change, offset in ((0.02, 0.0), (-0.02, 0.0), (0.0, 0.02)):
        solid = shaft().cut(key).cut(cross).val()
        out, _ = M.change_cylinder(solid, state(solid, 8.0, True, change, (offset, 0.0)))
        probe = cq.Workplane("XY").workplane(offset=25.5).center(0, 4.6).rect(1.9, 3.4).extrude(20)
        drill = cq.Workplane("XZ").center(0, 22.5).circle(0.98).extrude(20, both=True)
        assert interference_volume(out, probe.val()) == 0.0
        assert interference_volume(out, drill.val()) == 0.0


# ---- refusals ------------------------------------------------------------------------------


def test_what_cannot_be_done_is_refused_with_a_reason() -> None:
    slope = cq.Workplane("XZ").polyline([(-20, 0), (20, 0), (20, 14), (-20, 6)]).close()
    boss = slope.extrude(20, both=True).union(cq.Workplane("XY").circle(5).extrude(30)).val()
    with pytest.raises(M.UnsupportedShape, match="slanted wall"):
        M.change_cylinder(boss, state(boss, 10.0, True, offset=(0.02, 0.0)))
    out, m = M.change_cylinder(boss, state(boss, 10.0, True, 0.02))  # its diameter can change
    assert m["diameter_mm"] == pytest.approx(10.02, abs=1e-9)
    # a groove 0.3 mm wide has no room for a wall that moves by 0.3 mm
    groove = cq.Workplane("XY").circle(15).extrude(20).cut(
        cq.Workplane("XY").workplane(offset=10).circle(10).circle(9.7).extrude(10)).val()
    with pytest.raises(M.ModifyError):
        M.change_cylinder(groove, state(groove, 20.0, False, offset=(0.3, 0.0)))
    plate = block().val()
    s = state(plate, 8.0, False)
    with pytest.raises(M.ModifyError, match="no cylindrical face"):
        M.change_cylinder(plate, CylinderState("f", s.centre + 1.0 * X, s.axis, 4.0, 10.0, 4.01,
                                               0 * X, 0 * X))
    with pytest.raises(M.ModifyError, match="diameter would be"):
        M.change_cylinder(plate, state(plate, 8.0, False, -9.0))


@pytest.mark.parametrize("wrong", ["unchanged", "extra cut", "shallow", "two pieces"])
def test_a_wrong_result_of_the_cad_kernel_is_not_accepted(
        wrong: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """OpenCascade calls all of these valid solids; the measurement has to notice."""
    solid = block().val()
    s = state(solid, 8.0, False, 0.02)
    right, _ = M.change_cylinder(solid, s)
    nick = cq.Workplane("XY").box(1, 1, 1).translate((19.5, 0, 0)).val()
    lower = cq.Workplane("XY").circle(4.01).extrude(-10).val()
    slit = cq.Workplane("XY").box(1, 50, 50).translate((10, 0, 0)).val()
    fake = {"unchanged": solid, "extra cut": right.cut(nick), "shallow": solid.cut(lower),
            "two pieces": right.cut(slit)}[wrong]
    monkeypatch.setattr(M, "_apply", lambda *a: fake)
    with pytest.raises(M.ModifyError):
        M.change_cylinder(solid, s)


# ---- detection -------------------------------------------------------------------------------


def test_length_of_a_cylinder_at_an_angle() -> None:
    rod = cq.Solid.makeCylinder(5, 20, cq.Vector(1, 2, 3), cq.Vector(1, 1, 0))
    (c,) = cylindrical_features(rod)
    assert c["length"] == pytest.approx(20.0, abs=1e-9)
    assert np.allclose(c["axis_start"], [1, 2, 3], atol=1e-9)


def test_two_seats_on_one_axis_are_listed_separately() -> None:
    housing = (cq.Workplane("XZ").circle(15).extrude(60).faces("<Y").workplane().hole(10)
               .faces("<Y").workplane().hole(22, 7).faces(">Y").workplane().hole(22, 9).val())
    seat = next(c for c in cylindrical_features(housing) if abs(c["diameter"] - 22) < 1e-6)
    assert [round(s["length"], 6) for s in seat["segments"]] == [7.0, 9.0]
    assert [round(s["axis_start"][1], 6) for s in seat["segments"]] == [-60.0, -9.0]
    assert sorted(f for s in seat["segments"] for f in s["faces"]) == sorted(seat["faces"])


# ---- the axis a joint gets ---------------------------------------------------------------------


def _spec(features: list[dict[str, Any]], tolerances: list[dict[str, Any]], **extra: Any
          ) -> MechanicalModelSpec:
    base = {"component": "p", "category": "geometric", "lower": -1, "upper": 1, "unit": "mm",
            "distribution": {"type": "uniform", "low": -1, "high": 1}, "source": "test",
            "confidence": "assumed", "nominal": 0.0}
    return MechanicalModelSpec.model_validate({
        "name": "t", "synthetic": True, "source": {"kind": "geometry"}, "features": features,
        "tolerances": [base | {"parameter": t["id"]} | t for t in tolerances], **extra})


def _seat(fid: str, y: float, length: float = 10.0, kind: str = "bore") -> dict[str, Any]:
    return {"id": fid, "component": "p", "type": kind,
            "geometry": {"kind": "cylinder", "point": [0, y - length / 2, 40],
                         "direction": [0, 1, 0], "radius": 5.0, "length": length}}


def test_two_seats_carry_the_line_through_their_actual_centres() -> None:
    spec = _spec([_seat("a", -25), _seat("b", 25)],
                 [{"id": "bx", "feature": "b"}, {"id": "by", "feature": "b"},
                  {"id": "ax", "feature": "a"}],
                 geometry_effects=[{"tolerance": "bx", "feature": "b", "parameter": "offset_x"},
                                   {"tolerance": "by", "feature": "b", "parameter": "offset_y"},
                                   {"tolerance": "ax", "feature": "a", "parameter": "offset_x"}])
    s = F.feature_states(spec, {"bx": 0.1, "by": 0.05, "ax": -0.02})
    # for an axis along +Y, x is +X and y is -Z
    assert np.allclose(s["b"].offset, [0.1, 0, -0.05]) and np.allclose(s["a"].offset, [-0.02, 0, 0])
    m = F.carried_axis([s["a"], s["b"]])
    assert np.allclose(m.point, [0, 0, 40]) and np.allclose(m.offset, [0.04, 0, -0.025])
    direction = F.rotation_matrix(m.rotation) @ Y
    want = np.array([0.12, 50.0, -0.05])
    assert np.allclose(direction, want / np.linalg.norm(want), atol=1e-12)


def test_the_axis_on_the_changed_solid_is_the_one_the_simulation_uses() -> None:
    """Two seats in one real housing: measure both bores after the change and join them."""
    solid = (cq.Workplane("XZ", origin=(0, 30, 40)).circle(12).circle(7).extrude(60)
             .union(cq.Workplane("XZ", origin=(0, 30, 40)).circle(8).circle(5).extrude(10))
             .union(cq.Workplane("XZ", origin=(0, -20, 40)).circle(8).circle(5).extrude(10)).val())
    spec = _spec([_seat("a", -25), _seat("b", 25)],
                 [{"id": "bx", "feature": "b"}, {"id": "ay", "feature": "a"},
                  {"id": "bt", "feature": "b", "unit": "rad"}],
                 geometry_effects=[{"tolerance": "bx", "feature": "b", "parameter": "offset_x"},
                                   {"tolerance": "ay", "feature": "a", "parameter": "offset_y"},
                                   {"tolerance": "bt", "feature": "b", "parameter": "tilt_x"}])
    states = F.feature_states(spec, {"bx": 0.08, "ay": -0.03, "bt": 1e-3})
    for s in states.values():
        solid, _ = M.change_cylinder(solid, s)
    measured = {k: M.measure_cylinder(solid, s) for k, s in states.items()}
    a, b = (np.array(measured[k]["axis_point_mm"]) for k in "ab")
    motion = F.carried_axis([states["a"], states["b"]])
    assert np.allclose((a + b) / 2, motion.point + motion.offset, atol=1e-9)
    assert np.allclose((b - a) / np.linalg.norm(b - a), F.rotation_matrix(motion.rotation) @ Y,
                       atol=1e-12)


def test_one_seat_carries_its_own_tilt_and_lengths_become_angles() -> None:
    spec = _spec([_seat("a", 0, length=20.0)],
                 [{"id": "t", "feature": "a"}],  # 0.02 mm over the 20 mm of the feature
                 geometry_effects=[{"tolerance": "t", "feature": "a", "parameter": "tilt_y"}])
    m = F.carried_axis(F.feature_states(spec, {"t": 0.02}).values())
    assert np.linalg.norm(m.rotation) == pytest.approx(math.atan(0.001), rel=1e-12)
    assert np.allclose(m.offset, 0.0)


def test_a_diameter_tolerance_on_a_mapped_cylinder_needs_no_entry() -> None:
    size = {"characteristic": "diameter", "category": "dimensional", "nominal": 10.0,
            "distribution": {"type": "uniform", "low": 9, "high": 11}}
    plain = {"id": "c", "component": "p", "type": "bore"}  # registered by hand, no cylinder
    spec = _spec([_seat("a", 0), plain], [{"id": "d", "feature": "a"} | size,
                                          {"id": "second", "feature": "a"} | size,
                                          {"id": "none", "feature": "c"} | size])
    assert [(e.tolerance, e.feature) for e in F.geometry_effects(spec)] == [("d", "a")]
    s = F.feature_states(spec, {"d": 10.03, "second": 0, "none": 0})["a"]
    assert s.new_radius == pytest.approx(5.015) and s.concentric


def test_features_that_do_not_share_an_axis_cannot_carry_one_joint() -> None:
    off = _seat("b", 25)
    off["geometry"]["point"][0] = 0.5
    spec = _spec([_seat("a", -25), off, _seat("near", -24.6)], [],
                 joint_axes=[{"joint": "j", "seats": ["a", "b"]},
                             {"joint": "k", "seats": ["a", "near"]}])
    assert "0.5 mm" in F.joint_axis_problems(spec, spec.joint_axes[0])[0]
    assert "same place along the axis" in F.joint_axis_problems(spec, spec.joint_axes[1])[0]


def test_the_binding_check_matches_the_solids() -> None:
    """A journal binds exactly when it cuts into its seat on the solids.

    Two seats 50 mm apart, the second 0.1 mm off: the line through them leaves each seat's own
    axis by 0.1 / 50 * 5 mm = 10 um at its ends.
    """
    features = [_seat("a", -25), _seat("b", 25), _seat("ja", -25, 12.0, "shaft"),
                _seat("jb", 25, 12.0, "shaft")]
    size = {"characteristic": "diameter", "category": "dimensional", "nominal": 10.0,
            "distribution": {"type": "uniform", "low": 9, "high": 11}}
    spec = _spec(features, [{"id": "bx", "feature": "b"}, {"id": "da", "feature": "a"} | size,
                            {"id": "dja", "feature": "ja"} | size],
                 geometry_effects=[{"tolerance": "bx", "feature": "b", "parameter": "offset_x"}],
                 joint_axes=[{"joint": "j", "seats": ["a", "b"], "journals": ["ja", "jb"]}],
                 fits=[{"id": "fit", "shaft": "dja", "bore": "da"}])
    for clearance, binds in ((0.019, True), (0.021, False)):
        states = F.feature_states(spec, {"bx": 0.1, "da": 10.0, "dja": 10.0 - clearance})
        (gap,) = F.running_gaps(spec, states, {"fit": clearance})
        assert gap.misalignment == pytest.approx(0.010, rel=1e-6)
        assert gap.engaged == pytest.approx(10.0) and (gap.gap < 0) is binds
        motion = F.carried_axis([states["a"], states["b"]])
        axis = F.rotation_matrix(motion.rotation) @ Y
        start = motion.point + motion.offset - 60 * axis
        journal = cq.Solid.makeCylinder(5 - clearance / 2, 120, cq.Vector(*start),
                                        cq.Vector(*axis))
        seat = (cq.Workplane("XZ", origin=(0, -20, 40)).circle(15).circle(5).extrude(10).val())
        assert (interference_volume(seat, journal) > 0) is binds


def test_magnified_deviations_keep_their_direction() -> None:
    s = CylinderState("f", 0 * X, Y, 5.0, 10.0, 5.01, 0.02 * X, 1e-3 * Z)
    m = s.magnified(10)
    assert (m.new_radius, m.offset[0], m.rotation[2]) == pytest.approx((5.1, 0.2, 1e-2))


def test_feature_geometry_is_required_for_level_b() -> None:
    f = Feature(id="x", component="p", type="bore",
                geometry=GeometryReference(kind="axis", point=(0, 0, 0), direction=(0, 0, 1)))
    with pytest.raises(ValueError, match="no cylinder"):
        F.nominal_cylinder(f)
