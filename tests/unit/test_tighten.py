"""Closer tolerances judged from stored assemblies, against shares that can be written down and
against assemblies that are drawn from the closer tolerances."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.core.schema import MechanicalModelSpec
from motionproof.experiments.runner import ExperimentError
from motionproof.optimisation.allocation import scaled_spec
from motionproof.statistics.tighten import rank, tighter
from motionproof.tolerances.sampling import VariableSpace
from tests.conftest import single_joint_dict
from tests.unit.test_population import made_up, tolerance


def spec_of(*tolerances: dict[str, Any], **more: Any) -> dict[str, Any]:
    return single_joint_dict() | {"effects": [], "tolerances": list(tolerances)} | more


def drawn(spec: dict[str, Any], n: int, seed: int, scales: dict[str, float] | None = None
          ) -> np.ndarray:
    model = MechanicalModelSpec.model_validate(spec)
    space = VariableSpace.from_model(scaled_spec(model, scales) if scales else model)
    return space.transform(np.random.default_rng(seed).random((n, space.dim)))


def test_a_uniform_zone_by_geometry(tmp_path: Path) -> None:
    """Good below 0.7 of the zone. Closed to half its width it reaches from 0.25 to 0.75: 90 %."""
    spec = spec_of(tolerance("x", 0.0, 1.0), tolerance("y", 0.0, 1.0))
    x = drawn(spec, 20_000, 1)
    out = tighter(made_up(tmp_path, x, ["x", "y"], x[:, 0] <= 0.7, spec), {"x": 0.5})
    assert out["pass_fraction"] == pytest.approx(0.9, abs=0.01)
    assert out["interval"][0] < 0.9 < out["interval"][1]
    assert out["effective"] == pytest.approx(10_000, rel=0.03)  # half of them lie inside
    assert out["without"]["pass_fraction"] == pytest.approx(0.7, abs=0.01)
    assert out["requirements"][0]["after"]["pass_fraction"] == out["pass_fraction"]


def test_a_normal_spread_by_formula(tmp_path: Path) -> None:
    """Good within one standard deviation: 68.3 %. With half the spread, within two: 95.4 %."""
    spec = spec_of(tolerance("x", -3.0, 3.0, {"type": "normal", "mean": 0.0, "std": 1.0}))
    x = drawn(spec, 20_000, 2)
    out = tighter(made_up(tmp_path, x, ["x"], np.abs(x[:, 0]) <= 1, spec), {"x": 0.5})
    assert out["pass_fraction"] == pytest.approx(math.erf(2 / math.sqrt(2)), abs=0.005)
    # integral of g^2 / f for normals: (sum w)^2 / sum w^2 -> k sqrt(2 - k^2) of the sample
    assert out["effective"] == pytest.approx(20_000 * 0.5 * math.sqrt(2 - 0.25), rel=0.03)


def test_correlated_and_cut_distributions_against_new_draws(tmp_path: Path) -> None:
    """Two correlated dimensions of different kinds and a third one, two of them closed. The
    stored assemblies must say the same as assemblies drawn from the closer tolerances."""
    cut = {"type": "truncated_normal", "mean": 0.4, "std": 0.3, "low": 0.0, "high": 1.0}
    spec = spec_of(tolerance("x", 0.0, 1.0), tolerance("y", 0.0, 1.0, cut),
                   tolerance("z", 0.0, 1.0),
                   correlations=[{"parameters": ["x", "y"], "coefficient": 0.7,
                                  "basis": "assumed"}])

    def good(v: np.ndarray) -> np.ndarray:
        return np.asarray(v[:, 0] + v[:, 1] + 0.3 * v[:, 2] <= 1.25)
    x = drawn(spec, 60_000, 3)
    scales = {"x": 0.6, "y": 0.7}
    out = tighter(made_up(tmp_path, x, ["x", "y", "z"], good(x), spec), scales)
    truth = good(drawn(spec, 400_000, 4, scales)).mean()
    assert abs(truth - out["without"]["pass_fraction"]) > 0.05  # there is something to find
    assert out["pass_fraction"] == pytest.approx(truth, abs=0.012)
    assert out["interval"][0] < truth < out["interval"][1]


def test_a_partner_that_is_lognormal_or_discrete(tmp_path: Path) -> None:
    """The partner of a closed dimension is not closed itself, but its place in its distribution
    belongs to the weight. A discrete value stands for a range of places, so that is refused."""
    log = {"type": "lognormal", "mu": -1.0, "sigma": 0.5}
    tied = {"correlations": [{"parameters": ["x", "y"], "coefficient": 0.8, "basis": "assumed"}]}
    spec = spec_of(tolerance("x", 0.0, 1.0), tolerance("y", 0.0, 2.0, log), **tied)

    def good(v: np.ndarray) -> np.ndarray:
        return np.asarray(v[:, 1] + v[:, 0] <= 0.9)
    x = drawn(spec, 60_000, 8)
    out = tighter(made_up(tmp_path, x, ["x", "y"], good(x), spec), {"x": 0.5})
    truth = good(drawn(spec, 400_000, 9, {"x": 0.5})).mean()
    assert abs(truth - out["without"]["pass_fraction"]) > 0.01
    assert out["interval"][0] < truth < out["interval"][1]
    assert out["pass_fraction"] == pytest.approx(truth, abs=0.01)
    steps = spec_of(tolerance("x", 0.0, 1.0), tolerance("z", 0.0, 1.0),
                    tolerance("y", 0.0, 1.0, {"type": "discrete", "values": [0.2, 0.8]}), **tied)
    (tmp_path / "d").mkdir()
    v = drawn(steps, 200, 10)
    exp = made_up(tmp_path / "d", v, ["x", "z", "y"], v[:, 0] < 0.7, steps)
    with pytest.raises(ExperimentError, match="correlated with a discrete"):
        tighter(exp, {"x": 0.5})
    assert [r["tolerance"] for r in rank(exp)["tolerances"]] == ["z"]


def test_the_intervals_keep_their_promise(tmp_path: Path) -> None:
    """300 experiments of 150 assemblies: the true pass rate, 90 %, and the true gain of closing
    the zone to 80 %, from 70 to 75 %, lie inside the intervals about as often as they say."""
    spec = spec_of(tolerance("x", 0.0, 1.0), tolerance("y", 0.0, 1.0))
    rate = gain = idle = 0
    for i in range(300):
        x = drawn(spec, 150, 100 + i)
        exp = made_up(tmp_path, x, ["x", "y"], x[:, 0] <= 0.7, spec)
        lo, hi = tighter(exp, {"x": 0.5})["interval"]
        rate += lo <= 0.9 <= hi
        rows = {r["tolerance"]: r for r in rank(exp, 0.8)["tolerances"]}
        gain += rows["x"]["interval"][0] <= 0.05 <= rows["x"]["interval"][1]
        idle += rows["y"]["interval"][0] <= 0.0 <= rows["y"]["interval"][1]
    assert min(rate, gain, idle) >= 0.92 * 300


def test_the_dimension_that_decides_comes_first(tmp_path: Path) -> None:
    spec = spec_of(*(tolerance(n, 0.0, 1.0) for n in "xyz"))
    x = drawn(spec, 5000, 5)
    out = rank(made_up(tmp_path, x, list("xyz"), x[:, 1] <= 0.7, spec), 0.8)
    best, *others = out["tolerances"]
    assert best["tolerance"] == "y" and best["gain"] == pytest.approx(0.05, abs=0.01)
    assert best["interval"][0] > 0
    assert all(abs(r["gain"]) < 0.01 for r in others)
    assert best["sure"] and not any(r["sure"] for r in others)


def test_luck_among_many_dimensions_is_not_called_sure(tmp_path: Path) -> None:
    """Thirty dimensions that have nothing to do with the result: in most experiments some interval
    lies beside zero, but hardly ever is one called sure."""
    names = [f"t{i}" for i in range(30)]
    spec = spec_of(*(tolerance(n, 0.0, 1.0) for n in names))
    beside = called = 0
    for i in range(60):
        rng = np.random.default_rng(i)
        exp = made_up(tmp_path, rng.random((200, 30)), names, rng.random(200) < 0.7, spec)
        rows = rank(exp)["tolerances"]
        beside += any(r["interval"][0] * r["interval"][1] > 0 for r in rows)
        called += any(r["sure"] for r in rows)
    assert beside > 30 and called <= 8  # 5 % of 60 are 3; 8 or more would be 1 in 100


def test_what_the_stored_assemblies_cannot_say(tmp_path: Path) -> None:
    spec = spec_of(tolerance("x", 0.0, 1.0),
                   tolerance("d", 0.0, 1.0, {"type": "discrete", "values": [0.0, 1.0]}))
    x = drawn(spec, 100, 6)
    exp = made_up(tmp_path, x, ["x", "d"], x[:, 0] <= 0.7, spec)
    with pytest.raises(ExperimentError, match="nothing was simulated outside"):
        tighter(exp, {"x": 1.2})
    with pytest.raises(ExperimentError, match="no width"):
        tighter(exp, {"d": 0.5})
    with pytest.raises(ExperimentError, match="no width"):
        tighter(exp, {"op.payload_mass": 0.5})
    assert "only as sure as" in tighter(exp, {"x": 0.1})["notes"][0]
    assert tighter(exp, {"x": 1.0})["pass_fraction"] == pytest.approx(float((x[:, 0] <= 0.7).mean()))
    (tmp_path / "l").mkdir()
    lhs = made_up(tmp_path / "l", x, ["x", "d"], x[:, 0] <= 0.7, spec, "latin_hypercube")
    with pytest.raises(ExperimentError, match="not independent draws"):
        rank(lhs)
