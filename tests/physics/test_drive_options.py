"""Optional drive-train physics against closed-form references.

Same analytic model as test_engine_analytic.py: point mass m = 1 kg on a massless arm of
L = 0.30 m, gearbox ratio 20, motor peak torque 2 N*m, gearbox stiffness 2000 N*m/rad.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import PointToPoint, Reversal, StaticHold
from tests.conftest import ARM_LENGTH, ARM_MASS, SINGLE_XML, single_joint_dict

G = 9.81
LOAD = ARM_MASS * G * ARM_LENGTH  # N*m with the arm horizontal
RATIO, PEAK, STIFFNESS, POLE_PAIRS = 20.0, 2.0, 2000.0, 50
REVERSAL = Reversal(target={"j": 0.3}, joint="j", excursion=0.2, move_time=0.8, settle=1.0)


@pytest.fixture
def drive(tmp_path: Path):  # type: ignore[no-untyped-def]
    def make(gravity: bool = True, drive: dict[str, Any] | None = None,
             controller: dict[str, Any] | None = None, **gearbox: Any) -> MechanicalModel:
        (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
        raw = single_joint_dict(**gearbox)
        raw["drives"]["j"].update(drive or {})
        raw["drives"]["j"]["controller"].update(controller or {})
        if not gravity:
            raw["simulation"]["gravity"] = [0.0, 0.0, 0.0]
        return MechanicalModel.from_dict(raw, tmp_path)

    return make


def test_defaults_leave_existing_results_unchanged(drive) -> None:  # type: ignore[no-untyped-def]
    """Explicit defaults (motor sensor, no Stribeck, no stops) give bit-identical results."""
    plain = drive(gravity=False, drive={"friction": 0.4}, backlash=0.006).simulate(REVERSAL)
    explicit = drive(gravity=False, drive={"friction": 0.4, "static_friction": 0.4},
                     controller={"kind": "servo", "feedback": "motor"},
                     backlash=0.006).simulate(REVERSAL)
    assert plain.metrics == explicit.metrics
    assert "steps_lost" not in plain.metrics and "end_stop_hits" not in plain.metrics


def test_stepper_holds_at_its_load_angle(drive) -> None:  # type: ignore[no-untyped-def]
    """Open-loop stepper holding a horizontal arm: N T sin(p N e) = m g L.

    The rotor lags by e = asin(mgL / (N T)) / (p N) and the gearbox winds up by mgL / k.
    """
    res = drive(controller={"kind": "stepper"}).simulate(StaticHold(pose={"j": 0.0},
                                                                     duration=1.0))
    assert res.valid
    lag = math.asin(LOAD / (RATIO * PEAK)) / (POLE_PAIRS * RATIO)
    expected = lag + LOAD / STIFFNESS
    assert res.measurements[-1]["angle_error"]["j"] == pytest.approx(expected, rel=1e-3)
    assert res.metrics["steps_lost"] == 0.0
    # the load is picked up suddenly at t = 0, so the peak overshoots the static load angle,
    # but stays well inside pull-out (1.0)
    load_angle = math.asin(LOAD / (RATIO * PEAK)) / (0.5 * math.pi)
    assert load_angle < res.metrics["stepper_load_angle_peak"] < 0.5


def test_overloaded_stepper_loses_whole_electrical_cycles(drive) -> None:  # type: ignore[no-untyped-def]
    """A load above the pull-out torque N T makes the rotor slip in steps of 4 full steps."""
    payload = 1.5 * RATIO * PEAK / (G * ARM_LENGTH)
    res = drive(controller={"kind": "stepper"}).simulate(
        StaticHold(pose={"j": 0.0}, duration=0.8, payload_mass=payload))
    assert res.valid
    assert res.metrics["steps_lost"] >= 4 and res.metrics["steps_lost"] % 4 == 0
    assert res.metrics["stepper_load_angle_peak"] > 1.0


def test_stribeck_breakaway_traps_more_windup(drive) -> None:  # type: ignore[no-untyped-def]
    """With breakaway friction fs > fc the output sticks at a deflection up to fs / k, so lost
    motion grows from about 2 fc / k towards 2 fs / k, never beyond."""
    fc, fs = 0.4, 0.8
    coulomb = drive(gravity=False, drive={"friction": fc}).simulate(REVERSAL)
    stribeck = drive(gravity=False, drive={"friction": fc, "static_friction": fs}
                     ).simulate(REVERSAL)
    assert coulomb.valid and stribeck.valid
    assert stribeck.metrics["lost_motion"] > 1.3 * coulomb.metrics["lost_motion"]
    assert stribeck.metrics["lost_motion"] <= 2 * fs / STIFFNESS + 2e-5


def test_end_stop_limits_travel(drive) -> None:  # type: ignore[no-untyped-def]
    res = drive(drive={"limits": [-0.5, 0.2]}).simulate(
        PointToPoint(start={"j": 0.0}, target={"j": 0.4}, duration=0.5))
    assert res.valid
    assert res.measurements[-1]["output"]["j"] == pytest.approx(0.2, abs=5e-4)
    assert res.metrics["end_stop_hits"] >= 1
    assert res.metrics["end_stop_impact_speed"] > 0


def test_end_stop_limits_must_be_ordered(drive) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match="lower < upper"):
        drive(drive={"limits": [0.2, -0.5]})


def test_output_encoder_closes_the_loop_around_backlash(drive) -> None:  # type: ignore[no-untyped-def]
    """Motor sensor: lost motion is at least the backlash. Output sensor (dual loop): the outer
    loop trims the set point until the output reads the command, from either side."""
    backlash = 0.01
    motor = drive(gravity=False, drive={"friction": 0.4}, backlash=backlash).simulate(REVERSAL)
    output = drive(gravity=False, drive={"friction": 0.4}, controller={"feedback": "output"},
                   backlash=backlash).simulate(REVERSAL)
    assert motor.metrics["lost_motion"] >= backlash
    assert output.metrics["lost_motion"] < 0.01 * backlash


def test_output_encoder_removes_gravity_windup(drive) -> None:  # type: ignore[no-untyped-def]
    """Under a steady load the motor-sensed drive sags by b/2 + mgL/k; the output-sensed one
    does not."""
    res = drive(controller={"feedback": "output"}, backlash=0.01).simulate(
        StaticHold(pose={"j": 0.0}, duration=2.0))
    assert abs(res.measurements[-1]["angle_error"]["j"]) < 1e-5


def test_encoder_resolution_bounds_the_settled_error(drive) -> None:  # type: ignore[no-untyped-def]
    """A motor encoder of c counts per motor revolution resolves 2 pi / (c N) at the output:
    the rotor settles within one quantum of the command, not exactly on it."""
    counts = 200
    quantum = 2 * math.pi / (counts * RATIO)
    res = drive(gravity=False, controller={"encoder_counts": counts}).simulate(
        StaticHold(pose={"j": 0.3}, duration=1.0))
    err = abs(res.measurements[-1]["motor"]["j"] - 0.3)
    assert 1e-6 < err <= quantum


def test_back_emf_limits_torque_at_speed() -> None:
    """kt (V - kt w) / R: full torque at standstill falls linearly to zero at V / kt."""
    from motionproof.core.schema import Motor
    from motionproof.transmissions.motor import available_torque

    motor = Motor(continuous_torque=0.4, peak_torque=0.5, max_speed=500.0, rotor_inertia=1e-5,
                  torque_constant=0.3, winding_resistance=2.0, supply_voltage=12.0,
                  source="test", confidence="assumed")
    assert available_torque(motor, 0.0) == pytest.approx(0.5)  # peak below kt V / R = 1.8
    assert available_torque(motor, 30.0) == pytest.approx(0.3 * (12.0 - 9.0) / 2.0)
    assert available_torque(motor, 40.0) == 0.0  # no-load speed V / kt


def test_current_and_copper_loss_of_a_static_hold(drive) -> None:  # type: ignore[no-untyped-def]
    """Holding mgL through ratio N: I = mgL / (N kt), copper loss R I^2."""
    kt, r = 0.25, 1.5
    res = drive(drive={"motor": {"continuous_torque": 1.0, "peak_torque": 2.0,
                                 "max_speed": 300.0, "rotor_inertia": 1e-5,
                                 "torque_constant": kt, "winding_resistance": r,
                                 "thermal_resistance": 4.0, "source": "test", "confidence": "assumed"}}).simulate(
        StaticHold(pose={"j": 0.0}, duration=1.0))
    current = LOAD / RATIO / kt
    assert res.metrics["current_peak"] == pytest.approx(current, rel=0.5)  # start-up transient
    assert res.metrics["copper_loss_mean"] == pytest.approx(r * current**2, rel=0.05)
    # repeated without a pause, the winding settles R_th * P above ambient
    assert res.metrics["winding_temperature_rise"] == pytest.approx(
        4.0 * res.metrics["copper_loss_mean"], rel=1e-12)


def test_frequency_response_matches_the_two_mass_transfer_function(drive) -> None:  # type: ignore[no-untyped-def]
    """No gravity, no friction, no backlash, small amplitude: the drive is linear.

    Rotor loop (feedforward cancels the coupling): (kd s + kp) / (Jr s^2 + kd s + kp).
    Output on the gearbox spring: (c s + k) / (JL s^2 + c s + k). The stepped-sine gain must
    match their product; the peak sits at the gearbox resonance sqrt(k / JL) / 2 pi = 23.7 Hz.
    """
    from motionproof.simulation.tasks import FrequencyResponse

    freqs = [1.0, 4.0, 8.0, 16.0, 24.0, 32.0]
    res = drive(gravity=False).simulate(FrequencyResponse(
        pose={"j": 0.0}, joint="j", amplitude=0.002, frequencies=freqs, cycles=30),
        keep_trace=True)
    assert res.valid
    jr, jl, k = 1e-5 * RATIO**2, 0.09 + 1e-5, STIFFNESS
    c = 2 * 0.3 * math.sqrt(k * jr)
    jt, w = jr + jl, 40.0
    kp, kd = jt * w * w, 1.8 * jt * w
    for f, gain in zip(res.trace["frf_frequency"], res.trace["frf_gain"], strict=True):
        s = 2j * math.pi * f
        h = (kd * s + kp) / (jr * s * s + kd * s + kp) * (c * s + k) / (jl * s * s + c * s + k)
        assert gain == pytest.approx(abs(h), rel=0.06 if f == 24.0 else 0.03), f
    assert res.metrics["frf_peak_frequency"] == 24.0
    assert abs(res.metrics["frf_phase_low"]) < 1e-3


def test_frequency_response_rejects_unordered_frequencies(drive) -> None:  # type: ignore[no-untyped-def]
    from motionproof.simulation.tasks import FrequencyResponse

    task = FrequencyResponse(pose={"j": 0.0}, joint="j", frequencies=[4.0, 2.0])
    with pytest.raises(ValueError, match="increasing"):
        drive(gravity=False).simulate(task)


def test_stepper_detent_torque_pulls_microsteps_towards_full_steps(drive) -> None:  # type: ignore[no-untyped-def]
    """No gravity, no friction. Commanded an eighth of an electrical cycle past a detent, the
    rotor settles where the field torque balances cogging:
    N T sin(pN (q - th)) = N Td sin(4 pN th)."""
    from scipy.optimize import brentq

    detent = 0.2  # N*m at the motor, a tenth of the holding torque
    elec = POLE_PAIRS * RATIO
    q = math.pi / (8 * elec)  # where cogging torque is largest
    res = drive(gravity=False, controller={"kind": "stepper", "detent_torque": detent}).simulate(
        StaticHold(pose={"j": q}, duration=1.0))
    assert res.valid
    th = brentq(lambda x: PEAK * math.sin(elec * (q - x)) - detent * math.sin(4 * elec * x),
                0.0, q)
    assert res.measurements[-1]["motor"]["j"] == pytest.approx(th, rel=1e-3)
    ideal = drive(gravity=False, controller={"kind": "stepper"}).simulate(
        StaticHold(pose={"j": q}, duration=1.0))
    assert ideal.measurements[-1]["motor"]["j"] == pytest.approx(q, rel=1e-6)


def test_stepper_torque_rolls_off_with_the_electrical_time_constant() -> None:
    """At electrical frequency p w = R / L the current, and so the torque, is 1/sqrt(2)."""
    from motionproof.core.schema import Motor
    from motionproof.transmissions.motor import stepper_torque_factor

    motor = Motor(continuous_torque=0.4, peak_torque=0.5, max_speed=500.0, rotor_inertia=1e-5,
                  winding_resistance=2.0, winding_inductance=4e-3, source="test",
                  confidence="assumed")
    corner = 2.0 / 4e-3 / 50  # shaft speed where p w L / R = 1
    assert stepper_torque_factor(motor, 50, 0.0) == 1.0
    assert stepper_torque_factor(motor, 50, corner) == pytest.approx(1 / math.sqrt(2))
    assert stepper_torque_factor(motor, 50, -3 * corner) == pytest.approx(1 / math.sqrt(10))


def test_fast_stepper_move_loses_steps_only_with_inductance(drive) -> None:  # type: ignore[no-untyped-def]
    """A 1 rad move in 0.25 s needs about 9 N*m at the output; 40 N*m are available at rest but
    at 150 rad/s motor speed an L/R of 2 ms leaves about 7 % of it, and the current lags the
    field by 86 degrees, so the rotor falls behind the field and slips."""
    motor = {"continuous_torque": 1.0, "peak_torque": 2.0, "max_speed": 300.0,
             "rotor_inertia": 1e-5, "winding_resistance": 1.0, "source": "test",
             "confidence": "assumed"}
    task = PointToPoint(start={"j": 0.0}, target={"j": 1.0}, duration=0.25)
    plain = drive(gravity=False, drive={"motor": motor},
                  controller={"kind": "stepper"}).simulate(task)
    slow = drive(gravity=False, drive={"motor": {**motor, "winding_inductance": 2e-3}},
                 controller={"kind": "stepper"}).simulate(task)
    assert plain.valid and slow.valid
    assert plain.metrics["steps_lost"] == 0
    assert slow.metrics["steps_lost"] >= 4


def test_bearing_friction_follows_the_radial_load(drive) -> None:  # type: ignore[no-untyped-def]
    """Friction arm a (coefficient x bore radius): torque a * |F_radial|. With gravity
    perpendicular to the axis the radial load is m g at any pose, so reversing about the
    vertical (gravity torque changes sign, the flanks separate) loses b + 2 a m g / k."""
    arm, backlash = 0.05, 0.01
    hold = drive(drive={"bearing_friction_arm": arm}).simulate(
        StaticHold(pose={"j": math.pi / 2}, duration=0.5))
    assert hold.metrics["bearing_radial_load_max"] == pytest.approx(ARM_MASS * G, rel=1e-6)
    rev = Reversal(target={"j": math.pi / 2}, joint="j", excursion=0.2, move_time=0.8,
                   settle=0.6)
    res = drive(drive={"bearing_friction_arm": arm}, backlash=backlash).simulate(rev)
    expected = backlash + 2 * arm * ARM_MASS * G / STIFFNESS
    assert res.metrics["lost_motion"] == pytest.approx(expected, rel=0.01)


def test_a_tolerance_can_drive_the_bearing_friction_arm(tmp_path: Path) -> None:
    """Effect target ``bearing_friction_arm`` in a length unit (here mm, set mode)."""
    (tmp_path / "single.xml").write_text(SINGLE_XML, encoding="utf-8")
    raw = single_joint_dict()
    raw["tolerances"].append({
        "id": "brg", "component": "bearing", "parameter": "friction arm",
        "characteristic": "other", "category": "assembly", "nominal": 0.05, "lower": -0.03,
        "upper": 0.03, "unit": "mm", "distribution": {"type": "uniform", "low": 0.02,
                                                       "high": 0.08},
        "source": "test", "confidence": "assumed"})
    raw["effects"].append({"tolerance": "brg", "joint": "j", "target": "bearing_friction_arm",
                           "mode": "set"})
    model = MechanicalModel.from_dict(raw, tmp_path)
    assert model.variant({"brg": 0.08}).joints["j"].bearing_friction_arm == pytest.approx(8e-5)
    assert "bearing_friction_arm" not in single_variant_dict(tmp_path)
    res = model.simulate(StaticHold(pose={"j": 0.0}, duration=0.3), {"brg": 0.08})
    assert res.metrics["bearing_radial_load_max"] == pytest.approx(ARM_MASS * G, rel=1e-6)


def single_variant_dict(tmp_path: Path) -> dict[str, Any]:
    """Variant record of a model without the option: its keys are unchanged."""
    raw = single_joint_dict()
    model = MechanicalModel.from_dict(raw, tmp_path)
    return dict(model.nominal_variant().to_dict()["joints"]["j"])


def test_microsteps_quantise_the_stepper_position(drive) -> None:  # type: ignore[no-untyped-def]
    """No load, no cogging: with m microsteps the field, and so the rotor, settles on the
    microstep nearest the command, pi / (2 p N m) apart at the output."""
    elec = POLE_PAIRS * RATIO
    step = 0.5 * math.pi / (elec * 4)
    q = 10.3 * step
    res = drive(gravity=False, controller={"kind": "stepper", "microsteps": 4}).simulate(
        StaticHold(pose={"j": q}, duration=0.6))
    assert res.measurements[-1]["motor"]["j"] == pytest.approx(10 * step, rel=1e-5)


def test_output_loop_does_not_wind_up_into_the_torque_limit(drive) -> None:  # type: ignore[no-untyped-def]
    """A heavy payload keeps the motor at its torque limit for most of a fast move. Without
    anti-windup the output loop's trim keeps integrating and the arm runs away (2.7 rad
    overshoot); with conditional integration it settles near the target."""
    res = drive(drive={}, controller={"feedback": "output", "outer_bandwidth": 20.0},
                backlash=0.01).simulate(PointToPoint(start={"j": -0.5}, target={"j": 0.5},
                                                     duration=0.3, settle=1.0,
                                                     payload_mass=9.0))
    assert res.valid and res.metrics["saturated_fraction"] > 0.5
    assert max(res.trace["q_out"]) - 0.5 < 0.2
    assert abs(res.measurements[-1]["angle_error"]["j"]) < 0.05


def test_supply_voltage_scale_limits_a_fast_move(drive) -> None:  # type: ignore[no-untyped-def]
    """kt 0.1 N*m/A, R 1 ohm, 12 V: no-load motor speed 120 rad/s (6 rad/s at the output). A
    1 rad move in 0.4 s peaks near 4.7 rad/s at the output; at half the voltage the no-load
    speed (3 rad/s) is below that, so the drive saturates and falls behind."""
    from motionproof.experiments.runner import ExperimentError, apply_conditions

    motor = {"continuous_torque": 1.0, "peak_torque": 2.0, "max_speed": 300.0,
             "rotor_inertia": 1e-5, "torque_constant": 0.1, "winding_resistance": 1.0,
             "supply_voltage": 12.0, "source": "test", "confidence": "assumed"}
    model = drive(gravity=False, drive={"motor": motor})
    task = PointToPoint(start={"j": 0.0}, target={"j": 1.0}, duration=0.4)
    results = {}
    for scale in (1.0, 0.5):
        variant = model.variant({})
        apply_conditions(model.spec, variant, {"supply_voltage_scale": scale})
        results[scale] = model.engine.run(variant, task, keep_trace=False).metrics
    assert results[0.5]["saturated_fraction"] > results[1.0]["saturated_fraction"]
    assert results[0.5]["tracking_error_max"] > 3 * results[1.0]["tracking_error_max"]
    with pytest.raises(ExperimentError, match="positive"):
        apply_conditions(model.spec, model.variant({}), {"supply_voltage_scale": 0.0})


def test_stepper_rotor_trails_by_the_current_lag_at_speed(drive) -> None:  # type: ignore[no-untyped-def]
    """No load, no friction. At mid-move of a quintic the acceleration is zero, so the angle
    between commanded field and rotor is the current lag atan(p w L / R), up to the residual
    swing of the rotor against the arm through the gearbox (within 8 %)."""
    L_over_R = 1e-3
    motor = {"continuous_torque": 1.0, "peak_torque": 2.0, "max_speed": 300.0,
             "rotor_inertia": 1e-5, "winding_resistance": 1.0, "winding_inductance": L_over_R,
             "source": "test", "confidence": "assumed"}
    res = drive(gravity=False, drive={"motor": motor},
                controller={"kind": "stepper", "stepper_damping_ratio": 0.7}).simulate(
        PointToPoint(start={"j": 0.0}, target={"j": 1.0}, duration=2.0, pre_settle=0.2))
    t = res.trace["t"]
    i = min(range(len(t)), key=lambda k: abs(t[k] - 1.2))  # mid-move
    motor_speed = 1.875 * 1.0 / 2.0 * RATIO  # peak quintic speed, at the motor
    lag = math.atan(POLE_PAIRS * motor_speed * L_over_R)
    assert res.trace["load_angle"][i] == pytest.approx(lag, rel=0.08)
    assert res.metrics["steps_lost"] == 0


def test_frequency_response_reports_distortion(drive) -> None:  # type: ignore[no-untyped-def]
    """A linear drive answers a sine with a sine (distortion near 0); backlash wider than the
    amplitude, with no load to hold a flank, does not."""
    from motionproof.simulation.tasks import FrequencyResponse

    task = FrequencyResponse(pose={"j": 0.0}, joint="j", amplitude=0.004,
                             frequencies=[2.0, 4.0], cycles=8)
    linear = drive(gravity=False).simulate(task)
    loose = drive(gravity=False, drive={"friction": 0.3}, backlash=0.02).simulate(task)
    assert linear.metrics["frf_distortion_max"] < 0.01
    assert loose.metrics["frf_distortion_max"] > 0.1
    assert len(linear.trace["frf_distortion"]) == 2
