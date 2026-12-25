"""Two experiments side by side: published intervals, coverage, and a change with a known effect."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.experiments.runner import Experiment, ExperimentConfig, ExperimentError
from motionproof.model import MechanicalModel
from motionproof.statistics.versus import (
    changes,
    compare,
    independent_difference,
    paired_difference,
    same_assemblies,
)
from tests.conftest import ARM_LENGTH, ARM_MASS, SINGLE_XML, single_joint_dict

G, K = 9.81, 2000.0
SAG = ARM_MASS * G * ARM_LENGTH / K  # rad, windup of the gearbox under the weight of the arm


def test_independent_shares_agree_with_the_published_examples() -> None:
    """Newcombe, Statistics in Medicine 17 (1998) 873, table II, method 10."""
    lo, hi = independent_difference(48, 80, 56, 70)
    assert (round(lo, 4), round(hi, 4)) == (0.0524, 0.3339)
    lo, hi = independent_difference(3, 10, 9, 10)
    assert (round(lo, 4), round(hi, 4)) == (0.1705, 0.8090)
    lo, hi = independent_difference(56, 70, 48, 80)  # the other way round
    assert (round(lo, 4), round(hi, 4)) == (-0.3339, -0.0524)


def test_paired_shares_cover_the_truth_and_gain_from_the_pairing() -> None:
    """Verdicts that go together: the interval must hold the true difference in about 95 of 100
    samples, and be narrower than the one that forgets the pairing."""
    rng = np.random.default_rng(4)
    cells = [0.70, 0.02, 0.10, 0.18]  # both, only the first, only the second, neither
    truth, n = cells[2] - cells[1], 200
    held, narrower = 0, 0
    for _ in range(1500):
        both, only1, only2, neither = rng.multinomial(n, cells)
        lo, hi = paired_difference(both, only1, only2, neither)
        held += lo <= truth <= hi
        a, b = independent_difference(both + only1, n, both + only2, n)
        narrower += hi - lo < b - a
    assert 0.935 <= held / 1500 <= 0.985
    assert narrower == 1500
    # nobody changed sides, and all alike: no difference, and no division by zero
    lo, hi = paired_difference(50, 0, 0, 0)
    assert lo < 0 < hi and lo == pytest.approx(-hi)


# ------------------------------------------------------------ a change with a known effect


def _model(folder: Path, widest: float, **over: Any) -> MechanicalModel:
    """One arm held level. Its tool is off by L (b/2 + SAG) for a backlash b, uniform to
    ``widest``."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    raw = single_joint_dict() | over
    raw = copy.deepcopy(raw)
    raw["tolerances"][0] |= {"upper": widest, "distribution": {
        "type": "uniform", "low": 0.0, "high": widest}}
    return MechanicalModel.from_dict(raw, folder)


def _run(model: MechanicalModel, folder: Path, limit: float = 0.010, seed: int = 3,
         samples: int = 60, method: str = "monte_carlo", **config: Any) -> Experiment:
    exp = Experiment.create(model, ExperimentConfig.model_validate({
        "name": folder.name, "task": {"type": "static_hold", "pose": {"j": 0.0}, "duration": 0.2},
        "sampling": {"method": method, "samples": samples, "seed": seed},
        "constraints": [{"name": "hold", "metric": "ee_error_final", "op": "<=",
                         "limit": ARM_LENGTH * (limit / 2 + SAG)}]} | config), folder, folder.name)
    exp.run(workers=1)
    return exp


@pytest.fixture(scope="module")
def pair(tmp_path_factory: pytest.TempPathFactory) -> tuple[Experiment, Experiment]:
    root = tmp_path_factory.mktemp("versus")
    return (_run(_model(root / "wide", 0.020), root / "EXP_001"),
            _run(_model(root / "narrow", 0.0125), root / "EXP_002"))


def test_the_same_assemblies_are_counted_one_by_one(pair: tuple[Experiment, Experiment]) -> None:
    """A backlash of up to 10 mrad passes. Narrowing the zone from 20 to 12.5 mrad shrinks every
    draw by 5/8, so exactly those between 10 and 16 mrad pass now that failed."""
    before, after = pair
    b = np.array([before.row(i)["backlash_tol"] for i in range(60)])
    assert np.allclose([after.row(i)["backlash_tol"] for i in range(60)], b * 0.625)
    out = compare(before, after)
    won = int(np.sum((b > 0.010) & (b * 0.625 <= 0.010)))
    assert out["paired"] and out["pairs"] == 60
    for part in (out["all"], out["requirements"][0]):
        assert part["before"]["passed"] == int(np.sum(b <= 0.010))
        assert part["after"]["passed"] == int(np.sum(b * 0.625 <= 0.010))
        assert (part["now_pass"], part["now_fail"]) == (won, 0)
        assert part["difference"] == pytest.approx(won / 60)
        assert part["interval"][0] < won / 60 < part["interval"][1]
    assert out["all"]["interval"][0] > 0
    assert out["all"]["p_value"] == pytest.approx(2 * 0.5**won)  # all changes the same way
    assert [m["median"] for m in out["metrics"]["ee_error_final"]] == pytest.approx(
        [ARM_LENGTH * (np.median(b) * s / 2 + SAG) for s in (1.0, 0.625)], rel=2e-3)
    # the other way round it is the same change with the opposite sign
    back = compare(after, before)["all"]
    assert back["difference"] == pytest.approx(-won / 60)
    assert back["interval"] == pytest.approx([-v for v in out["all"]["interval"][::-1]])


def test_what_was_changed_is_listed(pair: tuple[Experiment, Experiment], tmp_path: Path) -> None:
    row, = changes(*pair)
    assert (row["kind"], row["name"]) == ("tolerance", "backlash_tol")
    assert [(t["upper"], t["distribution"]["high"]) for t in (row["before"], row["after"])] == [
        (0.020, 0.020), (0.0125, 0.0125)]
    model = _model(tmp_path / "m", 0.020)
    drive = model.spec.drives["j"].model_dump(mode="json", exclude_none=True)
    drive["gearbox"] |= {"stiffness": 4000.0, "source": "another data sheet"}
    other = _run(model.with_drives({"j": drive}), tmp_path / "EXP_003", limit=0.012, samples=5)
    found = {(c["kind"], c["name"], c["field"]) for c in changes(pair[0], other)}
    assert ("drive", "j", "gearbox.stiffness") in found
    assert ("requirement", "hold", "limit") in found
    assert not any(kind == "drive" and "source" in field for kind, _, field in found)
    # judged by the requirement of the second one: up to 12 mrad pass, with twice the stiffness more
    judged = compare(pair[0], other)
    b = np.array([pair[0].row(i)["backlash_tol"] for i in range(60)])
    assert judged["pairs"] == 5  # the first five of both are the same assemblies
    assert judged["all"]["before"]["passed"] == int(np.sum(b[:5] <= 0.012))
    assert judged["notes"] == ["compared on the 5 assemblies that both have"]


def test_other_seeds_and_other_designs(pair: tuple[Experiment, Experiment], tmp_path: Path) -> None:
    wide = _model(tmp_path / "m", 0.020)
    seed = _run(wide, tmp_path / "EXP_004", seed=4)
    assert not same_assemblies(pair[0], seed)
    out = compare(pair[0], seed)["all"]
    assert "p_value" not in out and out["interval"][0] < 0 < out["interval"][1]
    k = [out[s]["passed"] for s in ("before", "after")]
    assert out["interval"] == pytest.approx(independent_difference(k[0], 60, k[1], 60))
    lhs = _run(wide, tmp_path / "EXP_005", method="latin_hypercube")
    got = compare(pair[0], lhs)
    assert got["all"]["interval"] is None and "depend on each other" in got["notes"][0]


def test_what_cannot_be_compared_is_refused(pair: tuple[Experiment, Experiment], tmp_path: Path) -> None:
    model = _model(tmp_path / "m", 0.020)
    turn = _run(model, tmp_path / "EXP_006", samples=5, task={
        "type": "reversal", "target": {"j": 0.0}, "joint": "j"}, constraints=[
            {"name": "lost", "metric": "lost_motion", "op": "<=", "limit": 0.01}])
    with pytest.raises(ExperimentError, match="lost_motion.*different tasks"):
        compare(pair[0], turn)
    free = _run(model, tmp_path / "EXP_007", samples=5, constraints=[])
    with pytest.raises(ExperimentError, match="no requirement"):
        compare(pair[0], free)
