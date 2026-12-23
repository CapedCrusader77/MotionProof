"""Motor torque availability."""

from __future__ import annotations

import math

from motionproof.core.schema import Motor


def available_torque(motor: Motor, speed: float, scale: float = 1.0,
                     voltage_scale: float = 1.0) -> float:
    """Torque (N*m) the motor can deliver at shaft ``speed`` (rad/s).

    Uses the user-supplied torque-speed curve with linear interpolation; without a curve the
    peak torque is assumed available up to ``max_speed``. Beyond the last point torque is zero.
    With an electrical model (torque constant, resistance and supply voltage) the torque is
    also limited by back EMF: ``kt * (V - kt * w) / R``, with ``V`` scaled by
    ``voltage_scale`` (an operating condition such as a sagging battery).
    """
    base = _mechanical_limit(motor, speed, scale)
    kt, r, v = motor.torque_constant, motor.winding_resistance, motor.supply_voltage
    if kt is None or r is None or v is None:
        return base
    v *= voltage_scale
    return min(base, max(kt * (v - kt * abs(speed)) / r, 0.0) * scale)


def _mechanical_limit(motor: Motor, speed: float, scale: float) -> float:
    w = abs(speed)
    curve = motor.torque_speed
    if not curve:
        return (motor.peak_torque if w <= motor.max_speed else 0.0) * scale
    if w <= curve[0][0]:
        return curve[0][1] * scale
    for (w0, t0), (w1, t1) in zip(curve, curve[1:], strict=False):
        if w <= w1:
            return (t0 + (t1 - t0) * (w - w0) / (w1 - w0)) * scale
    return 0.0


def stepper_torque_factor(motor: Motor, pole_pairs: int, speed: float) -> float:
    """Share of the stepper's torque left at shaft ``speed`` (rad/s).

    The phase current lags the commanded microstep current through the winding's time
    constant ``L / R``; at electrical frequency ``p * w`` its amplitude, and the torque, fall to
    ``1 / sqrt(1 + (p w L / R)^2)``. Without inductance and resistance the factor is 1.
    """
    if motor.winding_inductance is None or motor.winding_resistance is None:
        return 1.0
    x = pole_pairs * abs(speed) * motor.winding_inductance / motor.winding_resistance
    return float(1.0 / math.sqrt(1.0 + x * x))


def stepper_current_lag(motor: Motor, pole_pairs: int, speed: float) -> float:
    """Electrical angle (rad) by which the phase current, and so the field, lags the commanded
    microstep at shaft ``speed``: ``atan(p w L / R)``, signed with the speed."""
    if motor.winding_inductance is None or motor.winding_resistance is None:
        return 0.0
    return math.atan(pole_pairs * speed * motor.winding_inductance / motor.winding_resistance)
