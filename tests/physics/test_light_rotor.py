"""Drives whose rotor is light for the joint it moves.

The position loop is sized for the whole joint but acts on the rotor. Integrated explicitly it is
unstable once ``kd dt / J_rotor`` reaches 2: the motor then chatters at its torque limit and the
results are wrong by a factor, without any sign of it. Low gear ratios and heavy payloads get
there; so did the first drive added to a small imported mechanism.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from motionproof.model import MechanicalModel
from motionproof.simulation.engine import STEP_LIMIT, _Drive
from motionproof.simulation.tasks import PointToPoint, Reversal, StaticHold
from tests.conftest import ARM_LENGTH, ARM_MASS, SINGLE_XML, single_joint_dict

G = 9.81


def make(tmp_path: Path, timestep: float = 5e-4, peak: float = 20.0, inertia: float = 1e-5,
         **gearbox: float) -> MechanicalModel:
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    raw = single_joint_dict(**gearbox)
    raw["drives"]["j"]["motor"] |= {"peak_torque": peak, "continuous_torque": peak,
                                    "rotor_inertia": inertia}
    raw["simulation"]["timestep"] = timestep
    return MechanicalModel.from_dict(raw, tmp_path)


@pytest.mark.parametrize(("ratio", "payload"), [(1.0, 0.0), (3.0, 0.5), (12.0, 0.0),
                                                (20.0, 6.0)])
def test_a_light_rotor_holds_its_load_without_chatter(tmp_path: Path, ratio: float,
                                                      payload: float) -> None:
    """Holding a horizontal arm: torque m g L / N at the motor, windup m g L / k."""
    load = (ARM_MASS + payload) * G * ARM_LENGTH
    res = make(tmp_path, ratio=ratio, peak=40.0 / ratio).simulate(
        StaticHold(pose={"j": 0.0}, duration=0.5, payload_mass=payload), keep_trace=False)
    assert res.valid and res.metrics["saturated_fraction"] == 0.0
    assert res.metrics["torque_utilisation_peak"] == pytest.approx(load / 40.0, rel=1e-3)
    assert res.measurements[-1]["angle_error"]["j"] == pytest.approx(load / 2000.0, rel=1e-3)


@pytest.mark.parametrize("task", [
    Reversal(target={"j": 1.2}, joint="j"),
    PointToPoint(start={"j": -0.3}, target={"j": 0.6}, duration=0.5)], ids=lambda t: t.type)
def test_a_moving_light_rotor_agrees_with_a_step_twenty_times_finer(tmp_path: Path, task) -> None:  # type: ignore[no-untyped-def]
    """Ratio 12: the loop gain is 2.3. The old result was a saturated motor and 5.5 mm of error
    where the converged one is 9 % torque and 0.74 mm."""
    coarse = make(tmp_path, peak=2.0, ratio=12.0, backlash=0.004).simulate(task, keep_trace=False)
    fine = make(tmp_path, 2.5e-5, peak=2.0, ratio=12.0, backlash=0.004).simulate(
        task, keep_trace=False)
    assert coarse.metrics["saturated_fraction"] == fine.metrics["saturated_fraction"] == 0.0
    assert coarse.metrics["ee_error_final"] == pytest.approx(fine.metrics["ee_error_final"],
                                                             rel=0.02)
    assert coarse.metrics["torque_utilisation_peak"] == pytest.approx(
        fine.metrics["torque_utilisation_peak"], rel=0.02)


def test_the_step_is_cut_for_a_fast_rotor_and_said_so(tmp_path: Path) -> None:
    """Direct drive: a 1e-5 kg m2 rotor on 2000 N m/rad swings at 14 000 rad/s."""
    task = StaticHold(pose={"j": 0.0}, duration=0.1)
    res = make(tmp_path, ratio=1.0, peak=40.0).simulate(task, keep_trace=False)
    assert res.valid and "time step cut to 5e-05 s" in res.message and "'j'" in res.message
    assert make(tmp_path).simulate(task, keep_trace=False).message == ""
    stiff = make(tmp_path, ratio=1.0, peak=40.0, stiffness=1e9).simulate(task, keep_trace=False)
    assert not stiff.valid and "Check the rotor inertia" in stiff.message


@pytest.mark.parametrize("payload", [0.5, 1.0, 2.0])
def test_a_solution_that_comes_loose_is_done_again_with_a_finer_step(
        reference_model: MechanicalModel, payload: float) -> None:
    """A stiff gearbox holding a heavy load: the spring step is below the limit, and the solution
    came loose all the same. Done again, the torque in the spring (settled angle error times
    stiffness) is the load, give or take what friction can hold: fc + (1 - eta) * load."""
    joint = next(iter(reference_model.spec.drives))
    task = StaticHold(pose={joint: 0.0}, duration=0.3, payload_mass=payload)

    def held(factor: float, **changes: float) -> tuple[float, str]:
        variant = reference_model.variant({})
        jv = variant.joints[joint]
        variant.joints[joint] = replace(jv, backlash=0.0, stiffness=jv.stiffness * factor,
                                        **changes)
        res = reference_model.engine.run(variant, task)
        assert res.valid, res.message
        return res.measurements[-1]["angle_error"][joint] * jv.stiffness * factor, res.message

    load, _ = held(1.0, friction=0.0, efficiency=1.0)
    assert load > payload * G * 0.3  # the tool is more than 0.3 m out
    jv = reference_model.variant({}).joints[joint]
    band = jv.friction + (1.0 - jv.efficiency) * load
    for factor in (30.0, 100.0):
        torque, said = held(factor)
        assert "time step cut" in said
        assert abs(torque - load) <= band * 1.01
    assert "came loose" in held(30.0)[1]


def test_ordinary_drives_are_integrated_as_before(tmp_path: Path,
                                                  reference_model: MechanicalModel) -> None:
    """Neither remedy is active below the limit, so existing results do not change."""
    for model, inertia in ((make(tmp_path), 0.09), (reference_model, 0.05)):
        engine = model.engine
        variant = model.nominal_variant()
        mj = engine.build_model(variant, 0.0)
        for name in model.spec.drives:
            d = _Drive(name, variant.joints[name], model.spec, mj, inertia)
            assert not d.implicit and d.mode_step < STEP_LIMIT
