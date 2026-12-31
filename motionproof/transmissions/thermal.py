"""How warm the winding of a motor gets when a task is repeated for hours.

The metric ``winding_temperature_rise`` of a run says where the winding would settle if the task
were repeated for ever without a pause, with the resistance it has when cold. Real use has pauses,
takes time to warm up, and copper resists more the warmer it is. This module
follows the temperature.

**Model.** The winding, and if its data are given the housing, are bodies of one temperature each::

    C_w dT_w/dt = P(t) (1 + a (T_w - 25)) - (T_w - T_h) / R_1
    C_h dT_h/dt = (T_w - T_h) / R_1 - (T_h - T_amb) / R_2

``P(t) = R I^2`` is the copper loss at 25 degC, from the current of the simulated run, ``a`` the
temperature coefficient of copper. ``R_1 + R_2`` is the thermal resistance of the motor, and as in
motor data sheets the time constants are ``C_w R_1`` of the winding and ``C_h R_2`` of the motor.
Without the data of the winding, motor and winding are one body with ``C (R_1 + R_2)`` as its time
constant; short peaks of the winding are then missed, and the result says so.

**Solution.** The loss grows linearly with the temperature, so with a constant current the equations
are linear. A cycle is a chain of such stretches, and each of them, and so the whole cycle, maps the
temperatures at its start to those at its end by ``x -> M x + v``, exactly, by matrix exponentials.
Repeating a cycle ``n`` times is a power of that map; the state it settles in solves
``x = M x + v``. If the largest eigenvalue of ``M`` is 1 or more there is none: the copper heats
itself faster than the motor can cool.

Iron losses, the heat of a gearbox, a motor cooled by the frame it is bolted to and a torque
constant that falls with the temperature of the magnets are not modelled.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.linalg import expm

from motionproof.core.schema import Motor
from motionproof.model import MechanicalModel
from motionproof.simulation.tasks import _Task

COPPER = 0.00393   # 1/K, of the resistance of copper, referred to 25 degC
REFERENCE = 25.0   # degC, at which data sheets give the resistance
MAX_PIECES = 240   # stretches of constant current in one cycle
CURVE = 160        # points of the curve that is returned
Arr = NDArray[np.float64]


class ThermalError(ValueError):
    pass


class _Body:
    """The thermal network of one motor."""

    def __init__(self, motor: Motor, ambient: float):
        if not motor.electrical or motor.thermal_resistance is None:
            raise ThermalError("this needs the torque constant, the winding resistance and the "
                               "thermal resistance of the motor")
        if motor.thermal_time_constant is None:
            raise ThermalError("this needs the thermal time constant of the motor")
        total = motor.thermal_resistance
        r1, tau_w = motor.winding_housing_resistance, motor.winding_time_constant
        self.two = r1 is not None and tau_w is not None
        self.ambient = ambient
        if r1 is not None and tau_w is not None:
            if r1 >= total:
                raise ThermalError("the thermal resistance from winding to housing must be smaller "
                                   "than the one from winding to surroundings")
            r2 = total - r1
            c_w, c_h = tau_w / r1, motor.thermal_time_constant / r2
            self.a = np.array([[-1 / (r1 * c_w), 1 / (r1 * c_w)],
                               [1 / (r1 * c_h), -(1 / r1 + 1 / r2) / c_h]])
            self.b = np.array([0.0, ambient / (r2 * c_h)])
        else:
            c_w = motor.thermal_time_constant / total
            self.a = np.array([[-1 / (total * c_w)]])
            self.b = np.array([ambient / (total * c_w)])
        self.c_w = c_w
        self.start = np.full(len(self.b), ambient)

    def step(self, loss: float, dt: float) -> Arr:
        """The map of a stretch with constant current, as an affine matrix."""
        n = len(self.b)
        m = np.zeros((n + 1, n + 1))
        m[:n, :n], m[:n, n] = self.a, self.b
        m[0, 0] += loss * COPPER / self.c_w
        m[0, n] += loss * (1 - COPPER * REFERENCE) / self.c_w
        out: Arr = expm(m * dt)
        return out


def _pieces(times: list[float], loss: list[float]) -> list[tuple[float, float]]:
    """(duration, mean loss) of at most ``MAX_PIECES`` stretches; the energy stays the same."""
    dt = np.diff(np.asarray(times, dtype=float))
    p = np.asarray(loss, dtype=float)[1:]  # each value covers the time since the one before
    group = max(1, math.ceil(len(dt) / MAX_PIECES))
    out = []
    for i in range(0, len(dt), group):
        t = float(dt[i:i + group].sum())
        if t > 0:
            out.append((t, float((dt[i:i + group] * p[i:i + group]).sum() / t)))
    return out


class _Cycle:
    """The task and the pause after it, over and over."""

    def __init__(self, body: _Body, pieces: list[tuple[float, float]], pause: float,
                 pause_loss: float):
        self.body = body
        steps = [body.step(p, t) for t, p in pieces]
        self.durations = [t for t, _ in pieces] + ([pause] if pause > 0 else [])
        self.length = sum(self.durations)
        if pause > 0:
            steps.append(body.step(pause_loss, pause))
        self.steps = steps
        whole = np.eye(len(body.b) + 1)
        for s in steps:
            whole = s @ whole
        self.whole = whole

    def after(self, cycles: int) -> Arr:
        """The temperatures at the start of a cycle, that many cycles from cold."""
        x = np.append(self.body.start, 1.0)
        out: Arr = np.linalg.matrix_power(self.whole, cycles) @ x
        return out

    def peak(self, start: Arr) -> float:
        """The highest winding temperature during a cycle that begins with these temperatures."""
        x, top = start, float(start[0])
        for s in self.steps:
            x = s @ x
            top = max(top, float(x[0]))
        return top

    def settled(self) -> Arr | None:
        n = len(self.body.b)
        m, v = self.whole[:n, :n], self.whole[:n, n]
        if max(abs(np.linalg.eigvals(m))) >= 1.0 - 1e-12:
            return None
        return np.append(np.linalg.solve(np.eye(n) - m, v), 1.0)


def heating(motor: Motor, times: list[float], current: list[float], pause: float = 0.0,
            pause_current: float = 0.0, ambient: float = 25.0, hours: float = 8.0
            ) -> dict[str, Any]:
    """The winding temperature of a motor that repeats a task.

    ``current[i]`` is the RMS current between ``times[i - 1]`` and ``times[i]``, as in the trace
    ``current_rms`` of a run. ``pause`` seconds pass between two runs, with ``pause_current`` in the
    winding (a motor that holds a load goes on heating).
    """
    if pause < 0 or not 0 < hours <= 1000 or not -100 <= ambient <= 200:
        raise ThermalError("the pause must not be negative, the time 0 to 1000 h and the "
                           "surroundings between -100 and 200 degC")
    if len(times) != len(current) or len(times) < 2:
        raise ThermalError("a run with a current is needed")
    body = _Body(motor, ambient)
    r = motor.winding_resistance or 0.0
    pieces = _pieces(times, [r * i * i for i in current])
    pause_loss = r * pause_current**2
    limit = motor.max_winding_temperature
    if limit is not None and limit <= ambient:
        raise ThermalError("the highest winding temperature lies below that of the surroundings")
    cycle = _Cycle(body, pieces, pause, pause_loss)
    end = cycle.settled()
    peak = None if end is None else cycle.peak(end)
    count = max(1, math.ceil(hours * 3600 / cycle.length))

    # one point per so many cycles: the highest winding temperature reached in the cycle
    at = sorted({round(count * i / CURVE) for i in range(CURVE + 1)})
    curve: dict[str, list[float]] = {"t": [], "winding": [], "housing": []}
    for n in at:
        x = cycle.after(n)
        top = cycle.peak(x)
        if not math.isfinite(top) or top > 2000:
            break  # it ran away long before
        curve["t"].append(n * cycle.length)
        curve["winding"].append(top)
        if body.two:
            curve["housing"].append(float(x[1]))
    if not body.two:
        del curve["housing"]

    over = limit is not None and (peak is None or peak > limit)
    out: dict[str, Any] = {
        "ambient": ambient, "pause": pause, "cycle": cycle.length, "hours": hours,
        "loss": sum(t * p for t, p in pieces) / sum(t for t, _ in pieces),
        "settled_peak": peak, "runs_away": end is None, "limit": limit, "curve": curve,
        "within_limit": None if limit is None else not over,
        "two_bodies": body.two,
        "method": "lumped thermal model, copper loss growing with the temperature; exact for "
                  "a current that is constant over each stretch of the run",
    }
    if limit is not None and over:
        out["time_to_limit"] = _until(cycle, limit)
        out["pause_needed"] = _pause_for(body, pieces, pause, pause_loss, limit)
    return out


def _until(cycle: _Cycle, limit: float) -> float:
    """Seconds of use, from cold, until the winding first passes the limit."""
    hi = 1
    while cycle.peak(cycle.after(hi - 1)) <= limit:
        hi *= 2
    lo = hi // 2  # lo cycles are fine, the hi-th is not
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if cycle.peak(cycle.after(mid - 1)) > limit else (mid, hi)
    x, t = cycle.after(hi - 1), (hi - 1) * cycle.length
    for s, dt in zip(cycle.steps, cycle.durations, strict=True):
        x, t = s @ x, t + dt
        if x[0] > limit:
            break
    return float(t)


def _pause_for(body: _Body, pieces: list[tuple[float, float]], pause: float, pause_loss: float,
               limit: float) -> float | None:
    """The shortest pause between two runs that keeps the winding below its limit for ever, or
    nothing if none does: a single run may be too much, or holding the load in the pause."""

    def fine(p: float) -> bool:
        c = _Cycle(body, pieces, p, pause_loss)
        end = c.settled()
        return end is not None and c.peak(end) <= limit

    hi = max(pause, 1.0)
    while not fine(hi):
        hi *= 2
        if hi > 1e6:
            return None
    lo = pause
    while hi - lo > 1e-3 * hi:
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if fine(mid) else (mid, hi)
    return hi


def of_task(model: MechanicalModel, task: _Task, values: dict[str, float] | None = None,
            pause: float = 0.0, hold: bool = False, ambient: float = 25.0, hours: float = 8.0
            ) -> dict[str, Any]:
    """The motors of a machine that repeats a task. ``hold`` keeps the current of the end of the
    run in the winding during the pause; otherwise the motors are switched off."""
    res = model.simulate(task, values or {}, keep_trace=True)
    if not res.valid:
        raise ThermalError(f"the run is not valid: {res.message}")
    joints: dict[str, Any] = {}
    for name, drive in model.spec.drives.items():
        amps = res.trace.get(f"current_rms@{name}", res.trace.get("current_rms"))
        try:
            if not drive.motor.electrical or not amps:
                raise ThermalError("this needs the torque constant and the winding resistance of "
                                   "the motor")
            joints[name] = heating(drive.motor, res.trace["t"], amps, pause,
                                   amps[-1] if hold else 0.0, ambient, hours)
        except ThermalError as exc:
            joints[name] = {"missing": str(exc)}
    if all("missing" in j for j in joints.values()):
        raise ThermalError("; ".join(sorted({f"{n}: {j['missing']}" for n, j in joints.items()})))
    return {"joints": joints, "hold": hold, "task_duration": res.metrics["task_duration"]}
