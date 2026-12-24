"""How metrics are written for people. Everything stored or sent stays in SI units.

The web app has the same table (``UNITS`` in ``frontend/src/components/ui.tsx``); a test keeps
the two equal.
"""

from __future__ import annotations

import math

# prefix of the metric name: (multiplier from the stored value, unit); the first match counts
METRIC_UNITS: dict[str, tuple[float, str]] = {
    "travel_error": (1e6, "µm"), "travel_lost_motion": (1e6, "µm"),
    "travel_backlash": (1e6, "µm"), "travel_tracking_error": (1e6, "µm"),
    "travel_deflection": (1e6, "µm"), "travel_speed": (1e3, "mm/s"),
    "travel_acceleration": (1, "m/s²"), "travel_settling_speed": (1e3, "mm/s"),
    "travel_impact_speed": (1e3, "mm/s"),
    "axis_offset": (1e6, "µm"), "axis_tilt": (1e3, "mrad"), "min_running_gap": (1e6, "µm"),
    "ee_error": (1e3, "mm"), "ee_rotation_error": (1e3, "mrad"),
    "direction_error_ee": (1e3, "mm"), "repeatability": (1e3, "mm"), "radial_play": (1e6, "µm"),
    "angle_error": (1e3, "mrad"), "lost_motion": (1e3, "mrad"), "backlash": (1e3, "mrad"),
    "tracking_error": (1e3, "mrad"),
    "transmission_deflection": (1e3, "mrad"), "torque_utilisation": (100, "%"),
    "torque_rms": (100, "%"),
    "motor_speed_ratio": (100, "%"), "saturated_fraction": (100, "%"),
    "min_mesh_backlash_mm": (1, "mm"),
    "min_fit_clearance": (1e3, "µm"), "max_fit_interference": (1e3, "µm"),
    "output_velocity": (1, "rad/s"),
    "output_acceleration": (1, "rad/s²"), "task_duration": (1, "s"),
    "settling_speed": (1e3, "mrad/s"),
    "stepper_load_angle": (100, "%"), "steps_lost": (1, "full steps"),
    "end_stop_hits": (1, "hits"),
    "end_stop_impact_speed": (1, "rad/s"), "current_peak": (1, "A"), "copper_loss": (1, "W"),
    "winding_temperature": (1, "K"),
    "bearing_radial_load": (1, "N"), "frf_bandwidth": (1, "Hz"), "frf_peak_frequency": (1, "Hz"),
    "frf_gain_peak": (1, "×"), "frf_phase": (180 / math.pi, "°"), "frf_distortion": (100, "%"),
}


def metric_unit(metric: str) -> tuple[float, str]:
    """(multiplier, unit) in which ``metric`` is shown; (1, "") when it has none."""
    return next((u for prefix, u in METRIC_UNITS.items() if metric.startswith(prefix)), (1.0, ""))


def metric_text(metric: str, value: float, digits: int = 5) -> str:
    """``metric_text("ee_error_final", 0.0015)`` is ``"1.5 mm"``."""
    factor, unit = metric_unit(metric)
    return f"{value * factor + 0.0:.{digits}g}" + (f" {unit}" if unit else "")
