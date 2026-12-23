"""Parts choice: combinations, option effects on the model, verdicts and the no-qualifier case.

Simulations run on the reference model with a handful of scenarios; costs are synthetic."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from motionproof.experiments.runner import ExperimentConfig
from motionproof.model import MechanicalModel
from motionproof.optimisation import procurement as pc
from motionproof.reference.nema17_arm import write_reference_project
from motionproof.services import DEMO_EXPERIMENT


def _cfg(**kw: Any) -> pc.ProcurementConfig:
    base: dict[str, Any] = {
        "name": "t", "costs_are_synthetic": True, "samples": 12, "seed": 3,
        "slots": {"bearings": [{"name": "CN", "cost": 4},
                               {"name": "C2", "cost": 8, "distributions": {
                                   "bearing_internal_clearance":
                                       {"type": "uniform", "low": 0.001, "high": 0.009}}}],
                  "gearbox": [{"name": "A", "cost": 20},
                              {"name": "B", "cost": 40, "scales": {"s1_backlash_sp": 0.5}}]}}
    return pc.ProcurementConfig.model_validate(base | kw)


@pytest.fixture(scope="module")
def model(tmp_path_factory: pytest.TempPathFactory) -> MechanicalModel:
    return MechanicalModel.load(write_reference_project(tmp_path_factory.mktemp("ref")))


def _experiment(samples: int = 12) -> ExperimentConfig:
    return ExperimentConfig.model_validate(DEMO_EXPERIMENT | {
        "name": "t", "sampling": {"method": "monte_carlo", "samples": samples, "seed": 3}})


def test_costs_must_be_declared_and_slots_non_empty() -> None:
    with pytest.raises(ValueError):
        pc.ProcurementConfig.model_validate({"name": "t", "slots": {"a": [{"name": "x",
                                                                          "cost": 1}]}})
    with pytest.raises(ValueError):
        _cfg(slots={"a": []})


def test_every_combination_once() -> None:
    combos = pc.combinations(_cfg())
    assert len(combos) == 4
    assert {(c["bearings"].name, c["gearbox"].name) for c in combos} == {
        ("CN", "A"), ("CN", "B"), ("C2", "A"), ("C2", "B")}


def test_options_change_only_their_tolerances(model: MechanicalModel, tmp_path: Path) -> None:
    combo = {o: next(x for x in _cfg().slots[o] if x.name == n)
             for o, n in (("bearings", "C2"), ("gearbox", "B"))}
    spec = pc.combo_spec(model.spec, combo, tmp_path)
    d = spec.tolerance("bearing_internal_clearance").distribution
    assert (d.low, d.high) == (0.001, 0.009)  # type: ignore[union-attr]
    assert spec.tolerance("s1_backlash_sp").distribution.std == pytest.approx(  # type: ignore[union-attr]
        model.spec.tolerance("s1_backlash_sp").distribution.std * 0.5)  # type: ignore[union-attr]
    assert spec.tolerance("output_friction") == model.spec.tolerance("output_friction")


def test_one_tolerance_cannot_be_set_by_two_options(model: MechanicalModel,
                                                   tmp_path: Path) -> None:
    a = pc.PartOption(name="a", cost=1, scales={"output_friction": 0.5})
    b = pc.PartOption(name="b", cost=1, distributions={
        "output_friction": {"type": "uniform", "low": 0.02, "high": 0.04}})
    with pytest.raises(ValueError, match="more than one"):
        pc.combo_spec(model.spec, {"x": a, "y": b}, tmp_path)


def test_measured_batch_replaces_the_assumed_distribution(model: MechanicalModel,
                                                         tmp_path: Path) -> None:
    rows = ["part_id,tolerance,value,unit"] + [
        f"P{i},output_friction,{v},N*m" for i, v in enumerate((0.07, 0.08, 0.09))]
    (tmp_path / "batch.csv").write_text("\n".join(rows), encoding="utf-8")
    opt = pc.PartOption(name="B", cost=1, measurements="batch.csv")
    spec = pc.combo_spec(model.spec, {"gearbox": opt}, tmp_path)
    t = spec.tolerance("output_friction")
    assert t.distribution.mean == pytest.approx(0.08)  # type: ignore[union-attr]
    assert t.confidence == "measured"


def test_run_is_reproducible_and_never_recommends_a_non_qualifier(
        model: MechanicalModel, tmp_path: Path) -> None:
    cfg = _cfg(budget=30, target={"min_pass": 0.99})
    a = pc.run(cfg, model, _experiment(), tmp_path)
    b = pc.run(cfg, model, _experiment(), tmp_path)
    assert [r.get("passed") for r in a["options"]] == [r.get("passed") for r in b["options"]]
    over = [r for r in a["options"] if r["verdict"] == "OVER BUDGET"]
    assert {r["parts"]["gearbox"] for r in over} == {"B"} and "pass_rate" not in over[0]
    # 12 scenarios cannot show a 99 % pass rate: nothing may be recommended
    assert a["recommended"] is None
    assert a["decision"].startswith("No option meets the target")
    for r in a["options"]:
        if "interval" in r:
            lo, hi = r["interval"]
            assert r["verdict"] == ("FAILS" if hi < 0.99 else "UNDECIDED")


def test_verdict_rule_uses_the_interval() -> None:
    from motionproof.statistics.robustness import wilson_interval

    lo, _ = wilson_interval(300, 300)
    assert lo > 0.95          # 300 of 300 is enough to show >= 95 %
    lo, _ = wilson_interval(60, 60)
    assert lo < 0.95          # 60 of 60 is not, on a two-sided 95 % Wilson interval


def test_slot_effects_compare_options_over_the_same_partner_parts() -> None:
    cfg = _cfg()
    rows = [{"parts": {"bearings": "CN", "gearbox": "A"}, "pass_rate": 0.6},
            {"parts": {"bearings": "C2", "gearbox": "A"}, "pass_rate": 0.8},
            {"parts": {"bearings": "CN", "gearbox": "B"}, "pass_rate": 0.9},
            {"parts": {"bearings": "C2", "gearbox": "B"}, "verdict": "OVER BUDGET"}]
    e = pc.slot_effects(cfg, rows)
    # only gearbox A has both bearing options simulated: CN+B must not inflate CN
    assert e["bearings"]["mean_pass_rate"] == {"CN": 0.6, "C2": 0.8}
    assert e["bearings"]["compared_over"] == 1
    assert e["gearbox"]["mean_pass_rate"] == {"A": 0.6, "B": 0.9}


def test_parallel_run_reports_progress_and_matches_serial(model: MechanicalModel,
                                                          tmp_path: Path) -> None:
    cfg = _cfg(samples=10)
    seen: list[str] = []
    par = pc.run(cfg, model, _experiment(10), tmp_path, workers=2, progress=seen.append)
    ser = pc.run(cfg, model, _experiment(10), tmp_path)
    assert len(seen) == 4 and par["status"] == "completed"
    assert [r["passed"] for r in par["options"]] == [r["passed"] for r in ser["options"]]


def test_cancel_returns_no_decision(model: MechanicalModel, tmp_path: Path) -> None:
    import threading

    stop = threading.Event()
    stop.set()
    out = pc.run(_cfg(), model, _experiment(), tmp_path, cancel=stop)
    assert out["status"] == "cancelled" and out["recommended"] is None


def test_an_option_can_change_the_drive_train(model: MechanicalModel, tmp_path: Path) -> None:
    """A sensor upgrade competes with part grades: the patch merges into the drive only."""
    cfg = _cfg(slots={"sensor": [
        {"name": "motor encoder", "cost": 0},
        {"name": "output encoder", "cost": 15,
         "drives": {"shoulder": {"controller": {"feedback": "output", "encoder_counts": 4096}}}}]})
    plain, upgraded = (pc.combo_spec(model.spec, {"sensor": o}, tmp_path)
                       for o in cfg.slots["sensor"])
    assert plain.drives["shoulder"].controller.feedback == "motor"
    ctl = upgraded.drives["shoulder"].controller
    assert ctl.feedback == "output" and ctl.encoder_counts == 4096
    assert ctl.bandwidth == model.spec.drives["shoulder"].controller.bandwidth  # kept
    assert upgraded.tolerances == model.spec.tolerances

    clash = _cfg(slots={"a": [{"name": "x", "cost": 1, "drives": {
        "shoulder": {"controller": {"feedback": "output"}}}}], "b": [{"name": "y", "cost": 1,
        "drives": {"shoulder": {"controller": {"feedback": "motor"}}}}]})
    with pytest.raises(ValueError, match="more than one option"):
        pc.combo_spec(model.spec, {"a": clash.slots["a"][0], "b": clash.slots["b"][0]},
                      tmp_path)
    with pytest.raises(ValueError, match="has no drive"):
        pc.combo_spec(model.spec, {"a": pc.PartOption(name="z", cost=0, drives={
            "elbow": {"friction": 0.1}})}, tmp_path)


def test_output_encoder_option_raises_the_pass_rate(model: MechanicalModel,
                                                     tmp_path: Path) -> None:
    cfg = _cfg(samples=16, slots={"sensor": [
        {"name": "motor encoder", "cost": 0},
        {"name": "output encoder", "cost": 15,
         "drives": {"shoulder": {"controller": {"feedback": "output"}}}}]})
    rec = pc.run(cfg, model, _experiment(16), tmp_path)
    rates = {r["parts"]["sensor"]: r["pass_rate"] for r in rec["options"]}
    assert rates["output encoder"] > rates["motor encoder"]
