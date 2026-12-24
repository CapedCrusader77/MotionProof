"""Metrics are shown in the same units everywhere: on the screens, in reports and in texts."""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from motionproof.core.display import (
    METRIC_LABELS,
    METRIC_UNITS,
    NAME_PARTS,
    UNIT_TEXT,
    WHOLE_NAMES,
    metric_label,
    metric_text,
    metric_unit,
    metric_value,
    number,
    plain_name,
    unit_text,
)

SRC = Path(__file__).parents[2] / "frontend" / "src"
UI, NAMES = SRC / "components" / "ui.tsx", SRC / "lib" / "names.ts"


def _rules(text: str) -> list[tuple[str, str]]:
    """``[/^op\\./, ""], ...`` of the web app as pairs of a pattern and its replacement."""
    found = re.findall(r"\[/(.+?)/g?, \"([^\"]*)\"\]", text)
    return [(pattern, re.sub(r"\$(\d)", r"\\\1", new)) for pattern, new in found]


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


def test_backend_and_web_app_use_the_same_names() -> None:
    ui, names = UI.read_text(encoding="utf-8"), NAMES.read_text(encoding="utf-8")
    labels = re.search(r"const LABEL_PREFIX[^=]*= (.*);", ui)
    assert labels and _rules(labels.group(1)) == METRIC_LABELS
    parts = re.search(r"const PARTS[^=]*= \[(.*?)\n\];", names, re.S)
    assert parts and _rules(parts.group(1)) == NAME_PARTS
    whole = re.search(r"const WHOLE[^=]*= \{(.*?)\n\};", names, re.S)
    assert whole and dict(re.findall(r"\"?([\w.]+)\"?: \"([^\"]*)\"", whole.group(1))) == WHOLE_NAMES
    units = re.search(r"const UNIT:[^=]*= \{(.*?)\};", names)
    assert units and dict(re.findall(r"\"?([\w*/-]+)\"?: \"([^\"]*)\"", units.group(1))) == UNIT_TEXT


def test_names_and_numbers_for_people() -> None:
    assert plain_name("s2_backlash_pr") == "stage 2 backlash, planet to ring"
    assert plain_name("op.payload_mass") == "payload"
    assert plain_name("ring_offset_x") == "ring offset, x"
    assert metric_label("direction_error_ee") == "direction error at the end effector"
    assert metric_label("travel_lost_motion_x") == "lost motion x"
    assert unit_text("N*m") == "N·m" and unit_text("kg/m^3") == "kg/m³" and unit_text(None) == ""
    assert [number(v) for v in (0.0, 0.0123456, 12345.6, 123456.0, 1.5, None)] == [
        "0", "0.01235", "12346", "1.23e+05", "1.5", "–"]
    assert metric_value("direction_error_ee", 0.00261044) == "2.61 mm"
    assert metric_value("direction_error_ee", 2.5e-7) == "0.25 µm"
    assert metric_value("lost_motion", 3e-12) == "0 mrad"
    assert metric_value("ee_error_max", float("inf")) == "–"
