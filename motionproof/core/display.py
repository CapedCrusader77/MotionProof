"""How metrics, names and units are written for people. What is stored or sent stays in SI units
and keeps its identifiers.

The web app has the same tables (``UNITS`` and ``LABEL_PREFIX`` in ``components/ui.tsx``, the
others in ``lib/names.ts``); a test keeps them equal.
"""

from __future__ import annotations

import math
import re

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


# (pattern, replacement), one after the other
METRIC_LABELS: list[tuple[str, str]] = [
    (r"_mm$", ""), (r"^ee_", "end-effector "), (r"_ee$", " at the end effector"),
    (r"^frf_", "FRF "), (r"^travel_error", "position_error"),
    (r"^travel_(backlash|lost_motion|tracking_error|deflection)", r"\1"),
]
WHOLE_NAMES: dict[str, str] = {
    "op.payload_mass": "payload", "op.speed_scale": "speed of the move",
    "op.supply_voltage_scale": "supply voltage", "op.temperature_change": "temperature",
    "payload_mass": "payload", "speed_scale": "speed of the move",
    "supply_voltage_scale": "supply voltage", "temperature_change": "temperature",
    "F1_geometry_kinematics": "geometry and kinematics",
    "F2_reduced_order_dynamics": "reduced-order dynamics",
}
NAME_PARTS: list[tuple[str, str]] = [
    (r"^op\.", ""), (r"^[sS](\d+)_", r"stage \1 "), (r"^stage(\d+)(?=_|$)", r"stage \1"),
    (r"_sp$", ", sun to planet"), (r"_pr$", ", planet to ring"), (r"_d([xyz])$", r", \1"),
    (r"_([xyz])$", r", \1"), (r"_", " "),
]
UNIT_TEXT: dict[str, str] = {
    "N*m": "N·m", "N*m/rad": "N·m/rad", "N*m*s/rad": "N·m·s/rad", "N*s/m": "N·s/m", "um": "µm",
    "um/m": "µm/m", "um/mm": "µm/mm", "1": "", "-": "",
}


SMALLER = {"mm": "µm", "mrad": "µrad"}  # a thousandth of the unit


def metric_label(metric: str) -> str:
    """``metric_label("direction_error_ee")`` is ``"direction error at the end effector"``."""
    for pattern, new in METRIC_LABELS:
        metric = re.sub(pattern, new, metric)
    return metric.replace("_", " ")


def plain_name(identifier: str) -> str:
    """``plain_name("s2_backlash_pr")`` is ``"stage 2 backlash, planet to ring"``."""
    if identifier in WHOLE_NAMES:
        return WHOLE_NAMES[identifier]
    for pattern, new in NAME_PARTS:
        identifier = re.sub(pattern, new, identifier)
    return identifier


def sentence(text: str) -> str:
    """The text with a capital at the start."""
    return text[:1].upper() + text[1:]


def unit_text(unit: str | None) -> str:
    """A unit of a model file with its proper signs: ``N*m`` is ``N·m``."""
    if unit is None:
        return ""
    return UNIT_TEXT.get(unit.strip(), unit.replace("^2", "²").replace("^3", "³"))


def number(value: float | None, digits: int = 4) -> str:
    """A number as the screens show it: no trailing zeros, no needless powers of ten."""
    if value is None or not math.isfinite(value):
        return "–"
    if value == 0:
        return "0"
    if abs(value) >= 1e5 or abs(value) < 1e-4:
        return f"{value:.2e}"
    return f"{value:.{digits}g}" if abs(value) < 10 ** digits else f"{value:.0f}"


def metric_value(metric: str, value: float | None) -> str:
    """``metric_text`` for a person: rounded, and tiny lengths and angles in a smaller unit."""
    if value is None or not math.isfinite(value):
        return "–"
    factor, unit = metric_unit(metric)
    small = SMALLER.get(unit)
    if unit in ("mm", "µm", "mrad") and abs(value) < 1e-10:
        return f"0 {unit}"
    if small and 0 < abs(value * factor) < 1e-2:
        return f"{number(value * factor * 1e3, 3)} {small}"
    return number(value * factor) + (f" {unit}" if unit else "")
