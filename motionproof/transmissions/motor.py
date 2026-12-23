"""Motor torque availability."""

from __future__ import annotations

import math
from collections.abc import Callable

from motionproof.core.schema import Motor


def torque_limit(motor: Motor, scale: float = 1.0, voltage_scale: float = 1.0
                 ) -> Callable[[float], float]:
    """The torque (N*m) the motor can deliver, as a function of shaft speed (rad/s).

    Uses the user-supplied torque-speed curve with linear interpolation; without a curve the
    peak torque is assumed available up to ``max_speed``. Beyond the last point torque is zero.
    With an electrical model (torque constant, resistance and supply voltage) the torque is
    also limited by back EMF: ``kt * (V - kt * w) / R``, with ``V`` scaled by
    ``voltage_scale`` (an operating condition such as a sagging battery).

    The simulation asks at every step, so everything that does not depend on speed is worked
    out once.
    """
    curve = motor.torque_speed
    if curve:
        first_speed, first_torque = curve[0][0], curve[0][1] * scale
        parts = [(w1, t0, t1 - t0, w0, w1 - w0)
                 for (w0, t0), (w1, t1) in zip(curve, curve[1:], strict=False)]
    else:
        first_speed, first_torque, parts = motor.max_speed, motor.peak_torque * scale, []

    def mechanical(w: float) -> float:
        if w <= first_speed:
            return first_torque
        for end, torque, rise, start, width in parts:
            if w <= end:
                return (torque + rise * (w - start) / width) * scale
        return 0.0

    kt, r, v = motor.torque_constant, motor.winding_resistance, motor.supply_voltage
    if kt is None or r is None or v is None:
        return lambda speed: mechanical(abs(speed))
    volts = v * voltage_scale

    def limited(speed: float) -> float:
        w = abs(speed)
        return min(mechanical(w), max(kt * (volts - kt * w) / r, 0.0) * scale)

    return limited


def available_torque(motor: Motor, speed: float, scale: float = 1.0,
                     voltage_scale: float = 1.0) -> float:
    """Torque (N*m) the motor can deliver at one shaft ``speed`` (see ``torque_limit``)."""
    return torque_limit(motor, scale, voltage_scale)(speed)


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
