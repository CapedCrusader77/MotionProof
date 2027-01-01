"""The PDF report: nothing runs off a sheet, bars respect the limit, and nothing is left out."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from motionproof.core.display import metric_label, plain_name, sentence
from motionproof.experiments.runner import Experiment, ExperimentConfig
from motionproof.reporting import pdf, report
from motionproof.reporting.sheets import (
    LEFT,
    RIGHT,
    H,
    Sheets,
    T,
    W,
    balanced,
    bins,
    ticks,
    width,
    wrap,
)


def test_text_is_measured_and_broken_to_fit() -> None:
    assert width("", 9) == 0 and width("mm", 18) == pytest.approx(2 * width("mm", 9))
    assert width("11111", 9) == pytest.approx(width("00000", 9))  # columns of figures line up
    assert width("Limit", 9, True) > width("Limit", 9)
    text = "Backlash is a lost-motion relation derived from centre distance and clearance"
    lines = wrap(text, 9, 40)
    assert " ".join(lines) == text and all(width(x, 9) <= 40 for x in lines)
    name = "output_shaft_diameter_of_the_long_bracket_on_the_left_side"
    parts = wrap(name, 9, 30)
    assert "".join(parts) == name and all(width(x, 9) <= 30 for x in parts)
    assert all(x.endswith("_") for x in parts[:-1])  # broken after a sign, not in a word
    assert wrap("", 9, 40) == [""]


def test_headings_have_no_lone_last_word() -> None:
    text = "None of the 1,000 simulated assemblies meets every single requirement"
    plain, even = wrap(text, 22, 150, True), balanced(text, 22, 150)
    assert len(even) == len(plain) and " ".join(even) == text
    assert width(even[-1], 22, True) > 0.6 * width(even[0], 22, True)


@pytest.mark.parametrize(("lo", "hi", "count"), [(0, 53, 4), (2.3, 16.4, 3), (-0.02, 2.7, 8),
                                                 (7.986, 7.995, 5), (0, 1e-7, 4)])
def test_ticks_are_round_and_inside(lo: float, hi: float, count: int) -> None:
    out = ticks(lo, hi, count)
    assert 2 <= len(out) <= 2 * count + 1
    assert all(lo - 1e-9 * hi <= t <= hi * (1 + 1e-9) for t in out)
    step = out[1] - out[0]
    assert f"{step:.6e}".rstrip("0")[:3].strip(".e") in {"1", "2", "2.5", "5"} or (
        f"{step:.0e}"[0] in "125")


@pytest.mark.parametrize("above", [True, False])
def test_no_bar_stands_on_both_sides_of_the_limit(above: bool) -> None:
    values = [*np.random.default_rng(1).normal(2.0, 0.4, 500), 2.0, 2.0]
    drawn = bins([float(v) for v in values], 30, 2.0, above)
    assert sum(n for _, _, n, _ in drawn) == 502
    missed = sum(v > 2.0 if above else v < 2.0 for v in values)
    assert sum(n for _, _, n, beyond in drawn if beyond) == missed
    for a, b, _, beyond in drawn:
        assert (a >= 2.0 - 1e-12) == (beyond if above else not beyond)
        assert b <= 2.0 + 1e-12 or a >= 2.0 - 1e-12
    assert sum(n for _, _, n, _ in bins([1.0, 2.0, 3.0], 2)) == 3
    assert bins([4.0, 4.0], 5)[0][2] == 2  # all alike


def test_limits_are_written_as_on_a_drawing() -> None:
    assert pdf.limits(-0.015, 0.015) == "±0.015"
    assert pdf.limits(-0.014, -0.005) == "−0.005 / −0.014"
    assert pdf.limits(0.0, 0.021) == "+0.021 / 0"
    assert pdf.limits(0.0, 0.0) == "0"
    assert pdf.minus("-0.05 to 0.05") == "−0.05 to 0.05"
    assert pdf.minus("dual-loop S-8.0") == "dual-loop S-8.0"


# -------------------------------------------------------------------------- a whole report


TASK = {"type": "reversal", "target": {"shoulder": 1.5708}, "joint": "shoulder",
        "payload_mass": 0.2}


@pytest.fixture(scope="module")
def experiment(reference_model, tmp_path_factory: pytest.TempPathFactory) -> Experiment:  # type: ignore[no-untyped-def]
    exp = Experiment.create(reference_model, ExperimentConfig.model_validate({
        "name": "Reversal $x_1$", "task": TASK,  # signs that must not be read as mathematics
        "sampling": {"method": "monte_carlo", "samples": 16, "seed": 3},
        "operating": {"payload_mass": {"type": "uniform", "low": 0.0, "high": 0.5}},
        "constraints": [
            {"name": "bidirectional_positioning", "metric": "direction_error_ee", "op": "<=", "limit": 0.0015},
            {"name": "mesh_clearance", "metric": "min_mesh_backlash_mm", "op": ">=", "limit": 0.0}]}),
        tmp_path_factory.mktemp("report") / "EXP_001")
    exp.run()
    return exp


def _texts(sheets: Sheets) -> list[tuple[float, float, float, str]]:
    """(left end, right end, baseline, text) of everything written, in millimetres."""
    out = []
    for page in sheets.pages:
        for t in page.texts:
            x, y = t.get_position()
            w = width(t.get_text(), t.get_fontsize(), t.get_weight() == "bold")
            left = x * W - {"left": 0.0, "center": w / 2, "right": w}[t.get_ha()]
            out.append((left, left + w, (1 - y) * H, t.get_text()))
    return out


def test_everything_is_on_the_sheets_and_inside_their_margins(experiment: Experiment) -> None:
    rep = report.build(experiment)
    sheets = pdf.compose(rep, experiment.manifest, experiment.results())
    texts = _texts(sheets)
    for left, right, y, text in texts:
        assert left > LEFT - 0.6 and right < RIGHT + 0.6 and 10 < y < H - 8, text
    said = " ".join(t for *_, t in texts).replace("\u00a0", " ")
    s = rep["summary"]["scenarios"]
    assert pdf.finding(rep).replace("\u00a0", " ") in said
    assert f"{s['passed']} meet every requirement, {s['failed']} do not" in said
    for t in rep["tolerances"]:
        assert sentence(plain_name(t["id"])) in said
    for m in rep["summary"]["metrics"]:
        assert sentence(metric_label(m)) in said
    for sentence_ in (*rep["assumptions"], *rep["limitations"]):
        assert sentence_.split(";")[0].split("^")[0][:30] in said
    assert "Nothing here was measured on hardware" in said
    b = rep["outlook"]["batch"]
    assert f"Of 20 machines that are built, {b['failures'][0]} to {b['failures'][1]} will" in said
    assert "takes 59 assemblies" in said  # 16 are too few to promise anything for 95 %
    text = report.to_markdown(rep)
    assert "## What could be promised" in text and "too few assemblies" in text
    assert f"{len(sheets.pages)} of {len(sheets.pages)}" in said and "Reversal $x_1$" in said


def test_the_report_is_written_as_text_not_as_a_picture(experiment: Experiment, tmp_path: Path) -> None:
    out = report.to_pdf(report.build(experiment), experiment, tmp_path / "r.pdf")
    raw = out.read_bytes()
    assert raw[:4] == b"%PDF" and b"/Subtype /CIDFontType2" in raw and b"/Subtype /Type3" not in raw
    assert b"SofiaSans" in raw and len(raw) < 400_000


@pytest.mark.parametrize("change", ["no requirement", "all pass", "none pass", "at the limits", "no valid run"])
def test_the_finding_fits_every_kind_of_result(experiment: Experiment, change: str) -> None:
    rep = report.build(experiment)
    results: list[dict[str, Any]] = experiment.results()
    s = rep["summary"]
    n = s["scenarios"]["valid"]
    if change == "no requirement":
        rep["constraints"], s["constraints"], rep["sensitivity"] = [], {}, None
        expect = f"{n} simulated assemblies, no requirement set"
    elif change == "all pass":
        s["scenarios"] |= {"passed": n, "failed": 0}
        expect = f"All {n} simulated assemblies meet every requirement"
    elif change == "none pass":
        s["scenarios"] |= {"passed": 0, "failed": n}
        expect = f"None of the {n} simulated assemblies meets every requirement"
    elif change == "at the limits":
        s["all_constraints"] |= {"pass_fraction": None, "interval": None}
        for c in s["constraints"].values():
            c |= {"pass_fraction": None, "interval": None}
        expect = f"{s['scenarios']['passed']} of {n} assemblies at the limits meet every requirement"
    else:
        s["scenarios"] |= {"valid": 0, "passed": 0, "invalid": n}
        s["metrics"], rep["sensitivity"] = {}, None
        for c in s["constraints"].values():
            c |= {"n": 0, "passed": 0, "failed": 0, "pass_fraction": None, "interval": None}
        results = [r | {"valid": False} for r in results]
        expect = "No run gave a valid result"
    assert pdf.finding(rep) == expect
    texts = _texts(pdf.compose(rep, experiment.manifest, results))
    assert expect in " ".join(t for *_, t in texts)


def test_long_tables_repeat_their_head() -> None:
    from motionproof.reporting.sheets import Col

    s = Sheets()
    s.table([Col("Name", 100), Col("Value", 74, "right")],
            [[T(f"row {i}", "with a second line"), str(i)] for i in range(80)])
    assert len(s.pages) > 1
    for page in s.pages:
        assert sum(t.get_text() == "Name" for t in page.texts) == 1
        assert sum(t.get_text().startswith("row") for t in page.texts) >= 2
