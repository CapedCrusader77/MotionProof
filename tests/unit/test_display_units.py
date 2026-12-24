"""Metrics are shown in the same units everywhere: on the screens, in reports and in texts."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from motionproof.core.display import METRIC_UNITS, metric_text, metric_unit

UI = Path(__file__).parents[2] / "frontend" / "src" / "components" / "ui.tsx"


def test_backend_and_web_app_use_the_same_units() -> None:
    table = re.search(r"const UNITS[^=]*= \{(.*?)\n\};", UI.read_text(encoding="utf-8"), re.S)
    assert table
    entry = re.compile(r"(\w+): \[([^,]+), \"([^\"]*)\"\]")
    web = {k: (180 / math.pi if "PI" in f else float(f), u)
           for k, f, u in entry.findall(table.group(1))}
    assert list(web) == list(METRIC_UNITS)  # the order counts: the first prefix that fits is used
    assert web == {k: (pytest.approx(f), u) for k, (f, u) in METRIC_UNITS.items()}


def test_metric_text() -> None:
    assert metric_text("ee_error_final", 0.0015) == "1.5 mm"
    assert metric_text("travel_error_max", 12.3e-6) == "12.3 µm"
    assert metric_text("torque_rms_ratio", 1.18) == "118 %"
    assert metric_text("something_else", 0.25) == "0.25"
    assert metric_text("max_fit_interference", -0.0) == "0 µm"
    assert metric_unit("ee_rotation_error_max") == (1e3, "mrad")
