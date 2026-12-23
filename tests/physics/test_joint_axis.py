"""A joint axis moved by the features that carry it, against rigid-body geometry by hand."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import mujoco
import numpy as np
import pytest

from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import StaticHold
from tests.conftest import ARM_LENGTH, SINGLE_XML, single_joint_dict

# the single joint turns about -Y through the origin; the arm points along +X at zero
SPAN = 50.0


def cylinder(fid: str, component: str, y: float, kind: str) -> dict[str, Any]:
    return {"id": fid, "component": component, "type": kind,
            "geometry": {"kind": "cylinder", "point": [0, y - 5, 0], "direction": [0, 1, 0],
                         "radius": 5.0, "length": 10.0}}


def make(tmp_path: Path, seats: list[str], journals: list[str]) -> MechanicalModel:
    """Every feature can move along x and z (y of an axis along +Y is -Z) and tilt."""
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    raw = single_joint_dict()
    raw["simulation"]["gravity"] = [0.0, 0.0, 0.0]
    raw["features"] = [cylinder("sa", "base", -SPAN / 2, "bore"),
                       cylinder("sb", "base", SPAN / 2, "bore"),
                       cylinder("ja", "arm", -SPAN / 2, "shaft"),
                       cylinder("jb", "arm", SPAN / 2, "shaft")]
    raw["tolerances"], raw["geometry_effects"] = [], []
    for f in raw["features"]:
        for p, unit in (("offset_x", "mm"), ("offset_y", "mm"), ("tilt_x", "rad"),
                        ("tilt_y", "rad")):
            tid = f"{f['id']}_{p}"
            raw["tolerances"].append({
                "id": tid, "component": f["component"], "feature": f["id"], "parameter": p,
                "characteristic": "other", "category": "geometric", "nominal": 0.0, "lower": -1,
                "upper": 1, "unit": unit, "source": "test", "confidence": "assumed",
                "distribution": {"type": "uniform", "low": -1, "high": 1}})
            raw["geometry_effects"].append({"tolerance": tid, "feature": f["id"], "parameter": p})
    raw["effects"] = []
    raw["joint_axes"] = [{"joint": "j", "seats": seats, "journals": journals}]
    return MechanicalModel.from_dict(raw, tmp_path)


def tip(model: MechanicalModel, values: dict[str, float], angle: float) -> np.ndarray:
    """End-effector position in mm at a joint angle, straight from the kinematics."""
    m = model.engine.build_model(model.variant(values), 0.0)
    d = mujoco.MjData(m)
    d.qpos[0] = angle
    mujoco.mj_kinematics(m, d)
    return np.asarray(model.engine._ee(d)) * 1e3


def turn(angle: float) -> np.ndarray:
    """Rotation about -Y, the joint's own direction."""
    c, s = math.cos(angle), math.sin(angle)
    return np.array([[c, 0, -s], [0, 1, 0], [s, 0, c]])


R = np.array([ARM_LENGTH * 1e3, 0.0, 0.0])


def test_two_seats_shift_and_tilt_the_joint(tmp_path: Path) -> None:
    """Seat B off by (0.1, 0, -0.05) mm: the axis moves by half of it and tilts by it / span."""
    model = make(tmp_path, ["sa", "sb"], [])
    values = {"sb_offset_x": 0.1, "sb_offset_y": 0.05}
    slope = np.array([0.1, 0.0, -0.05]) / SPAN
    omega = np.cross([0, 1, 0], slope)
    for angle in (0.0, 0.7, -1.2):
        want = np.array([0.05, 0, -0.025]) + turn(angle) @ R + np.cross(omega, turn(angle) @ R)
        # first order in a tilt of 2 mrad: the second-order part is 300 mm * (2e-3)^2 / 2
        assert np.allclose(tip(model, values, angle), want, atol=1e-3)


def test_static_error_is_the_displacement_of_the_tip(tmp_path: Path) -> None:
    model = make(tmp_path, ["sa", "sb"], [])
    values = {"sb_offset_x": 0.1}
    res = model.simulate(StaticHold(pose={"j": 0.0}), values, keep_trace=False)
    # 0.05 mm along x, and 0.1 / 50 rad about z swings the 300 mm arm sideways
    want = math.hypot(0.05, 300 * math.sin(math.atan(0.1 / SPAN)))
    assert res.metrics["ee_error_final"] * 1e3 == pytest.approx(want, rel=2e-3)
    assert res.metrics["axis_offset"] == pytest.approx(0.05e-3)
    assert res.metrics["axis_tilt"] == pytest.approx(math.atan(0.1 / SPAN))


def test_an_eccentric_journal_turns_with_the_joint(tmp_path: Path) -> None:
    """Both journals off by t in the arm: the arm sits at -t from the axis, whatever way it
    points, so the tip error turns with the joint and keeps its size."""
    model = make(tmp_path, [], ["ja", "jb"])
    values = {"ja_offset_x": 0.08, "jb_offset_x": 0.08}
    for angle in (0.0, math.pi / 2, math.pi):
        want = turn(angle) @ (R - np.array([0.08, 0, 0]))
        assert np.allclose(tip(model, values, angle), want, atol=1e-9)


def test_seat_and_journal_errors_cancel_at_zero_and_double_at_half_a_turn(tmp_path: Path) -> None:
    model = make(tmp_path, ["sa", "sb"], ["ja", "jb"])
    values = {f"{f}_offset_x": 0.08 for f in ("sa", "sb", "ja", "jb")}
    assert np.allclose(tip(model, values, 0.0), R, atol=1e-9)
    assert np.allclose(tip(model, values, math.pi), turn(math.pi) @ R + [0.16, 0, 0], atol=1e-9)


def test_equal_tilts_of_seat_and_journal_cancel_at_zero(tmp_path: Path) -> None:
    model = make(tmp_path, ["sa"], ["ja"])
    values = {"sa_tilt_x": 2e-3, "ja_tilt_x": 2e-3, "sa_tilt_y": -1e-3, "ja_tilt_y": -1e-3}
    assert np.allclose(tip(model, values, 0.0), R, atol=1e-9)
    # half a turn later the arm carries both tilts: about the x axis it stays, about z it swings
    off = tip(model, {"sa_tilt_y": 2e-3}, 0.0) - R
    assert np.linalg.norm(off) == pytest.approx(300 * 2e-3, rel=0.02)


def test_one_seat_tilts_about_its_own_centre(tmp_path: Path) -> None:
    """The seat sits 25 mm along the axis from the arm, so a tilt also shifts the arm."""
    model = make(tmp_path, ["sb"], [])
    centre = np.array([0, SPAN / 2, 0])
    omega = np.array([1e-3, 0, 0])  # tilt x of an axis along +Y is about +X
    want = R + np.cross(omega, R - centre)
    assert np.allclose(tip(model, {"sb_tilt_x": 1e-3}, 0.0), want, atol=2e-5)


def test_a_model_without_joint_axes_is_untouched(tmp_path: Path) -> None:
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    model = MechanicalModel.from_dict(single_joint_dict(), tmp_path)
    v = model.variant({"backlash_tol": 0.01})
    assert "axes" not in v.to_dict() and "running_gaps" not in v.to_dict()
    m = model.engine.build_model(v, 0.0)
    for name in ("body_pos", "body_quat", "jnt_pos", "jnt_axis"):
        assert np.array_equal(getattr(m, name), getattr(model.mj_model, name))
    res = model.simulate(StaticHold(pose={"j": 0.0}), keep_trace=False)
    assert not {"axis_offset", "axis_tilt", "min_running_gap"} & set(res.metrics)


def test_posing_a_variant_needs_no_drive(tmp_path: Path) -> None:
    model = make(tmp_path, ["sa", "sb"], [])
    raw = model.spec.model_dump(mode="json", by_alias=True, exclude_none=True)
    raw["drives"] = {}
    bare = MechanicalModel.from_dict(raw, tmp_path)
    pos = np.array(bare.body_poses(None, {"sa_offset_x": 0.1, "sb_offset_x": 0.1})
                   ["bodies"]["arm"]["pos"])
    assert np.allclose(pos, [1e-4, 0, 0], atol=1e-15)
